"""Local author-source verification and explicit live-stop enforcement.

Standalone distributed packages without the local project contract retain their
normal behaviour. This module makes no model calls and never changes inputs.
"""
from pathlib import Path
import ast
import hashlib
import json
import re
from run_storage import read_json, retry_sharing


def digest(path):
    return hashlib.sha256(retry_sharing(Path(path).read_bytes)).hexdigest()


def find_contract(package):
    package = Path(package).resolve()
    return next((parent / 'EVALUATION_RUN_CONTRACT.json' for parent in (package, *package.parents)
                 if (parent / 'EVALUATION_RUN_CONTRACT.json').is_file()), None)


def example_hashes(data):
    # These physical lines are the author's complete, compact H:/A: exchanges.
    return [hashlib.sha256(line).hexdigest() for line in data.splitlines() if line.startswith(b'H: ')]

def package_revision(contract_path, contract, package, recorded_worker_sha256=None):
    if recorded_worker_sha256 == contract['health_worker']['sha256']:
        return {}
    package = Path(package).resolve()
    for relative, revision in contract.get('package_revisions', {}).items():
        if (contract_path.parent / relative).resolve() == package:
            # Snapshot verification only. New packages must use the current source.
            if recorded_worker_sha256:
                for source in revision.get('previous_worker_sources', []):
                    if recorded_worker_sha256 == source['sha256']:
                        return {**revision, 'health_worker': source}
            return revision
    return {}


def check_worker(package, *, worker_prompt=None, worker_schema=None, models=None, contract_path=None,
                 recorded_worker_sha256=None):
    package = Path(package).resolve()
    selected = Path(contract_path) if contract_path else find_contract(package)
    if selected is None:
        return None
    contract = read_json(selected)
    if contract.get('version') != 1:
        raise ValueError('Unsupported local evaluation run contract')
    revision = package_revision(selected, contract, package, recorded_worker_sha256)
    worker = revision.get('health_worker', contract['health_worker'])
    source = (selected.parent / worker['source_path']).resolve()
    if not source.is_relative_to(selected.parent.resolve()):
        raise ValueError('Approved worker source leaves the project')
    if digest(source) != worker['sha256']:
        raise ValueError('Approved author source changed; review it rather than silently updating its hash')
    source_examples = example_hashes(source.read_bytes())
    if len(source_examples) != 5 or source_examples != worker['full_example_sha256']:
        raise ValueError('The five author-edited H:/A: blocks differ from their approved baseline')
    prompt = Path(worker_prompt or package / 'prompts/health_worker.txt').resolve()
    if digest(prompt) != worker['sha256']:
        raise ValueError('Wrong health-worker prompt: actual input is not the approved author-edited source; '
                         'do not launch, change the approved hash or rewrite historical results')
    if example_hashes(prompt.read_bytes()) != source_examples:
        raise ValueError('Actual worker input does not preserve all five example blocks')
    schema = Path(worker_schema or package / 'schemas/health_worker.json')
    if digest(schema) != worker['schema_sha256']:
        raise ValueError('Worker response schema differs from the approved contract')
    constants = {}
    for node in ast.parse((package / 'runtime/runner.py').read_text(encoding='utf-8')).body:
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id in {'MAX_WORKER_WORDS', 'MAX_WORKER_FACTS'}:
                    constants[target.id] = ast.literal_eval(node.value)
    if constants != {'MAX_WORKER_WORDS': worker['limits']['words'], 'MAX_WORKER_FACTS': worker['limits']['findings']}:
        raise ValueError('Worker word/finding limits differ from the approved contract')
    if models is not None and models != revision.get('models', contract['models']):
        raise ValueError('Role models differ from the recorded evaluation configuration')
    return {'status': 'PASS', 'source': str(source), 'actual_worker_prompt': str(prompt),
            'worker_sha256': worker['sha256'], 'full_examples_verified': len(source_examples),
            'limits': worker['limits'], 'live_runs_authorised': contract['live_runs']['authorised'],
            'scope': 'Source identity and limits only; generated worker realism is not qualified by this check.'}


def live_scope(selected, package):
    scope = read_json(selected)['live_runs']
    if scope.get('authorised') is True and 'study_sha256' in scope:
        from lab_study import block_scope
        return block_scope(selected, scope, package)
    return scope


def assert_live_allowed(package, *, case_count=None, run_name=None, **kwargs):
    selected = find_contract(package)
    if selected is None:
        return
    scope = live_scope(selected, package)
    if scope['authorised'] is not True:
        raise ValueError('Live evaluation is stopped by the user. Do not clear this control or launch models '
                         'without a new instruction to run them. See EVALUATION_HANDOFF.md.')
    if scope.get('package_path') and Path(package).resolve() != (selected.parent / scope['package_path']).resolve():
        raise ValueError('This package is outside the authorised trial scope')
    if case_count is not None and scope.get('maximum_cases') is not None and case_count > scope['maximum_cases']:
        raise ValueError('Case count exceeds the authorised trial scope')
    if 'run_names' in scope:
        names = scope['run_names']
        if (not isinstance(names, list) or not names
                or any(not isinstance(name, str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_-]{0,99}', name) for name in names)
                or len(set(names)) != len(names) or scope.get('run_name')):
            raise ValueError('Invalid explicit run-name scope')
        if run_name is not None and run_name not in names:
            raise ValueError('Run name is outside the authorised trial scope')
    elif run_name is not None and scope.get('run_name'):
        allowed = {scope['run_name']}
        if scope.get('additional_followup_attempts') == 2 or scope.get('complete_passes') == 3:
            allowed.update(scope['run_name'] + f'_repeat{n}' for n in (2,3))
        if run_name not in allowed:
            raise ValueError('Run name is outside the authorised trial scope')
    check_worker(package, contract_path=selected, **kwargs)


def check_run(package, run):
    run = Path(run).resolve()
    manifest = json.loads((run / 'run_manifest.json').read_text(encoding='utf-8'))
    snapshot = run / 'inputs/health_worker_system.txt'
    worker_sha256 = manifest['worker_prompt_sha256'].lower()
    report = check_worker(package, worker_prompt=snapshot, recorded_worker_sha256=worker_sha256)
    if report is None:
        raise ValueError('Recorded-run verification requires an explicit local contract')
    if worker_sha256 != report['worker_sha256']:
        raise ValueError('Run manifest does not identify the approved worker source')
    return report


def check_invocation(package, invocation):
    invocation = Path(invocation)
    data = json.loads(invocation.read_text(encoding='utf-8'))
    settings = []
    arguments = data['arguments']
    for index, value in enumerate(arguments[:-1]):
        if value in ('--config', '-c'):
            match = re.fullmatch(r'model_instructions_file="(.+)"', arguments[index + 1])
            if match:
                settings.append(Path(match.group(1)))
    if len(settings) != 1 or not settings[0].is_absolute():
        raise ValueError('Invocation must identify one absolute instructions file')
    if '--output-schema' not in arguments:
        raise ValueError('Worker invocation must identify its response schema')
    schema = Path(arguments[arguments.index('--output-schema') + 1])
    worker_sha256 = digest(settings[0])
    report = check_worker(package, worker_prompt=settings[0], worker_schema=schema,
                          recorded_worker_sha256=worker_sha256)
    if report is None:
        raise ValueError('Invocation verification requires an explicit local contract')
    selected = find_contract(package)
    contract = json.loads(selected.read_text(encoding='utf-8'))
    current_revision = package_revision(selected, contract, package)
    expected = current_revision.get('models', contract['models'])['health_worker']
    snapshot = settings[0].resolve()
    run = snapshot.parent.parent
    manifest_path = run / 'run_manifest.json'
    if snapshot.parent.name == 'inputs' and manifest_path.is_file():
        manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
        if ((run / manifest.get('worker_prompt_snapshot', '')).resolve() != snapshot
                or str(manifest.get('worker_prompt_sha256', '')).lower() != worker_sha256):
            raise ValueError('Worker invocation differs from its recorded prompt snapshot')
        recorded = {'name': manifest.get('worker_model'), 'reasoning': manifest.get('worker_reasoning_effort')}
        historical = worker_sha256 == contract['health_worker']['sha256'] and recorded == contract['models']['health_worker']
        if recorded != expected and not historical:
            raise ValueError('Recorded worker model is outside the approved configurations')
        expected = recorded
    if '--model' not in arguments or arguments[arguments.index('--model') + 1] != expected['name']:
        raise ValueError('Actual worker invocation uses a different model')
    if f'model_reasoning_effort="{expected["reasoning"]}"' not in arguments:
        raise ValueError('Actual worker invocation uses a different reasoning setting')
    report['invocation'] = str(invocation.resolve())
    return report
