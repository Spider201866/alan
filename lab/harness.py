#!/usr/bin/env python3
"""Alan Lab: check, run, resume and view recorded evaluations."""
from __future__ import annotations
import argparse
import hashlib
import json
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
ROOT=Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT/'runtime'))
from response_contracts import assessment_root, check_routes, clinical_route, check_comparison
from codex_transport import resolve_codex
from run_contract_guard import check_worker, assert_live_allowed
try:
    import runner
    from case_bank import load_cases, load_explicit_cases, select_cases
    from release_config import load_config, display_config
except ModuleNotFoundError as exc:
    raise SystemExit('Missing dependency. Run: python -m pip install -r lab/requirements.txt') from exc


def run_path(config, name):
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_-]{0,99}', name):
        raise ValueError('Use letters, digits, hyphens or underscores for the run name')
    parent=Path(config['_runs']).resolve()
    dest=(parent/name).resolve()
    if not dest.is_relative_to(parent): raise ValueError('Run path leaves the configured runs folder')
    return dest


def check(config, require_codex=False, *, bank_path=None, variant_bytes=None):
    from run_contract_guard import digest
    if bank_path is None and config.get('case_bank'):
        bank_path = Path(config['_path']).parent / config['case_bank']
    profile = assessment_root(ROOT, bank_path)
    from automatic_length_review import validate_policy
    validate_policy(config.get('response_length_review'))
    if (config.get('response_length_review') or {}).get('enabled'):
        spec = profile / 'comparison/spec.json'
        if spec.exists() and json.loads(spec.read_bytes()).get('score_policy'):
            raise ValueError('Disable the second length review for a revised Lab comparison')
        check_routes({'length_review':(ROOT/'prompts/length_review.txt',ROOT/'schemas/length_review.json')})
    worker_check = check_worker(ROOT, models=config['models'])
    cases=load_explicit_cases(bank_path) if bank_path else load_cases()
    from extra50_support import validate_natural_dialogue_cases
    validate_natural_dialogue_cases(cases)
    if not bank_path and (len(cases)!=250 or len({case['Case'] for case in cases})!=250):
        raise ValueError('Case bank must contain 250 unique cases')
    routes={name: (ROOT/'prompts'/f'{name}.txt', ROOT/'schemas'/f'{name}.json')
            for name in ('health_worker','judge','worker_audit','challenge_judge')}
    routes['judge']=clinical_route(profile,*routes['judge'])
    check_routes(routes)
    check_comparison(profile,routes['judge'][1],cases)
    if not ((ROOT.parent/'alan_compiled.txt')).read_text(encoding='utf-8').strip(): raise ValueError('Empty Alan prompt')
    challenges=sum(bool(case.get('extra_test')) for case in cases)
    print(f'Case bank: {len(cases)} unique cases ({len(cases)-challenges} clinical + {challenges} challenge)')
    if bank_path:
        print(f'Bank: {bank_path.name} · {digest(bank_path)[:12]}')
    declared = profile / 'comparison/spec.json'
    spec = json.loads(declared.read_bytes()) if declared.exists() else {}
    if spec.get('case_edition'):
        print('Case edition:', spec['case_edition'])
    print('Scoring:', spec.get('score_policy', runner.QUALITY_SCORING_VERSION),
          spec.get('edition', ''), (spec.get('benchmark') or {}).get('weights', ''))
    if bank_path and spec.get('banks'):
        print('Opening form:', spec['banks'].get(digest(bank_path), 'selected subset'))
    if spec.get('reference_sha256'):
        print('Marking reference:', spec['reference_sha256'][:12])
    if worker_check:
        print('Worker source:', worker_check['source'])
    print('Alan model:', config['models']['alan']['name'], config['models']['alan']['reasoning'])
    print('Role messages:', config.get('role_message_format', 'original'),
          '| call spacing (seconds):', config.get('call_spacing_seconds', 0))
    if variant_bytes is not None:
        print('Selected Alan variant:', hashlib.sha256(variant_bytes).hexdigest()[:12])
    elif config.get('alan_github_commit'):
        print('Pinned Alan commit:', config['alan_github_commit'])
    else:
        print('Bundled Alan:', digest((ROOT.parent/'alan_compiled.txt'))[:12])
    for role, (prompt, schema) in routes.items():
        model = config['models']['health_worker' if role=='health_worker' else 'judge']
        print(role, model['name'], model['reasoning'], 'prompt', digest(prompt)[:12], 'schema', digest(schema)[:12])
    print('Scope:', display_config(config)['live_scope'], '· offline checks do not qualify model behaviour')
    variants = ROOT/'variants/manifest.json'
    if variants.is_file():
        from variant_input import read_variant
        bundle = json.loads(variants.read_bytes())
        names = []
        for item in [bundle['baseline'], *bundle['variants']]:
            _, receipt = read_variant(variants, item['id'])
            names.append(f"{item['id']} ({receipt['prompt_sha256'][:10]})")
        label = 'Available variants · ' + ' / '.join(names)
    else:
        label = (config.get('run_metadata') or {}).get('alan_version') or config['display_versions']['alan']
    print(f'{label} · recording enabled')
    if not require_codex: return
    codex=resolve_codex()
    if not codex:
        if require_codex: raise ValueError('Codex CLI is missing. Install it and sign in before running cases.')
        print('Codex CLI: not installed; offline viewer and local tests remain available')
        return
    # Help and sign-in checks do not invoke a model or read credentials.
    version=subprocess.run([codex,'--version'],capture_output=True,text=True,timeout=20)
    help_result=subprocess.run([codex,'exec','--help'],capture_output=True,text=True,timeout=20)
    required=('--ignore-user-config','--ignore-rules','--output-schema','--ephemeral')
    missing=[flag for flag in required if flag not in help_result.stdout]
    if missing: raise ValueError('This Codex CLI lacks required isolation features: '+', '.join(missing)+'. Update Codex; do not disable the checks.')
    print('Codex CLI: '+version.stdout.strip())
    auth=subprocess.run([codex,'login','status'],capture_output=True,text=True,timeout=20)
    if auth.returncode:
        if require_codex: raise ValueError('Codex is not signed in. Run codex login first.')
        print('Codex sign-in: needed before a live run')
    else: print('Codex sign-in: available')
    print('Model access is checked by a live preflight, not inferred from sign-in.')


def engine_arguments(config, command, cases_path=None, dest=None, alan_prompt=None):
    pinned_commit=config.get('alan_github_commit')
    prompt_args=['--alan-git-ref',pinned_commit] if pinned_commit and alan_prompt is None else ['--alan-prompt',str(alan_prompt or (ROOT.parent/'alan_compiled.txt'))]
    args=[command,*prompt_args,'--no-alan-github-refresh',
          '--worker-prompt',str(ROOT/'prompts/health_worker.txt'),
          '--worker-schema',str(ROOT/'schemas/health_worker.json'),
          '--judge-prompt',str(ROOT/'prompts/judge.txt'),'--judge-schema',str(ROOT/'schemas/judge.json'),
          '--challenge-judge-prompt',str(ROOT/'prompts/challenge_judge.txt'),
          '--challenge-judge-schema',str(ROOT/'schemas/challenge_judge.json'),
          '--raw-prompt',str(ROOT/'prompts/raw.txt')]
    for role,model_flag,reason_flag in [('alan','--model','--reasoning'),('health_worker','--worker-model','--worker-reasoning'),('judge','--judge-model','--judge-reasoning')]:
        settings=config['models'][role]
        args += [model_flag, settings['name'], reason_flag, settings['reasoning']]
    if config.get('_path'):
        args += ['--release-config-file',str(config['_path'])]
    if cases_path: args += ['--cases',str(cases_path)]
    if dest: args += ['--run-dir' if command=='run' else '--output-dir',str(dest)]
    args += ['--worker-format-retries', str(config.get('recovery',{}).get('worker_format_retries',0))]
    args += ['--timeout',str(config['timeouts']['alan']),'--worker-timeout',str(config['timeouts']['health_worker'])]
    args += ['--judge-timeout',str(config['timeouts']['judge'])]
    if command=='run':
        args += ['--concurrency',str(config['concurrency']),'--separate-worker-audit']
    return args


def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--config',type=Path,default=ROOT/'config.json')
    sub=p.add_subparsers(dest='command',required=True)
    offline=sub.add_parser('check',help='Check files and case bank offline')
    offline.add_argument('--case-bank',type=Path)
    pre=sub.add_parser('preflight',help='Check the configured model routes using live calls')
    variant_check=sub.add_parser('variant-check',help='Verify an exported prompt variant without model calls')
    r=sub.add_parser('run',help='Start a new recorded run')
    night=sub.add_parser('overnight',help='Run with bounded infrastructure recovery and a final coverage receipt')
    night.add_argument('--resume',action='store_true',help='Recover only incomplete infrastructure failures')
    for command in (r, night):
        command.add_argument('--cases',help='all, clinical, challenge or comma-separated case IDs')
        command.add_argument('--repeat',type=int,default=1)
        command.add_argument('--name',help='New run name; an existing run is never overwritten')
    for command in (r, night, pre):
        command.add_argument('--capacity-retries', type=int, default=None)
        command.add_argument('--worker-drafts', type=int, default=None)
        command.add_argument('--case-bank',type=Path,help='Explicit accepted JSON bank; otherwise use configured bank')
    for command in (r, night, pre, variant_check):
        command.add_argument('--variant-manifest', type=Path, help='Frozen workbench bundle manifest')
        command.add_argument('--variant-id', help='Explicit variant ID, or baseline')
    resume=sub.add_parser('resume',help='Continue unfinished cases using their frozen inputs')
    resume.add_argument('name')
    stop=sub.add_parser('stop',help='Stop after the current model reply')
    stop.add_argument('name')
    v=sub.add_parser('view',help='Start the local viewer')
    v.add_argument('--port',type=int)
    v.add_argument('--run',help='Print a link for this saved run, with Follow latest on')
    validate=sub.add_parser('validate',help='Audit one recorded run without calling models')
    validate.add_argument('name')
    args=p.parse_args(argv)
    if args.command in ('run','overnight') and not getattr(args,'resume',False) and not args.cases:
        p.error('Choose --cases explicitly, for example --cases EYE-001')
    variant_bytes=variant_receipt=None
    if args.command in ('run','overnight','preflight','variant-check'):
        if bool(args.variant_manifest) != bool(args.variant_id):
            raise ValueError('Supply both --variant-manifest and --variant-id')
        if args.variant_manifest:
            from variant_input import read_variant
            variant_bytes,variant_receipt=read_variant(args.variant_manifest,args.variant_id)
        if args.command=='variant-check':
            if variant_receipt is None: raise ValueError('Choose a variant manifest and ID')
            print(json.dumps(variant_receipt,indent=2)); return 0
    config=load_config(args.config)
    from call_pacing import configure
    configure(config)
    if args.command in ('preflight','run','resume','overnight'):
        assert_live_allowed(ROOT, models=config['models'])
    if hasattr(args,'case_bank') and args.case_bank is None and not getattr(args,'resume',False) and config.get('case_bank'):
        args.case_bank=Path(config['_path']).parent/config['case_bank']
    for option, fallback in (('capacity_retries', 3), ('worker_drafts', 1)):
        if hasattr(args, option) and getattr(args, option) is None:
            setattr(args, option, config.get('recovery', {}).get(option, fallback))
    if args.command=='check': check(config,bank_path=args.case_bank);return 0
    if args.command=='view':
        import release_config
        release_config.CONFIG_PATH=args.config.resolve()
        sys.path.insert(0,str(ROOT/'viewer'))
        import monitor_server
        monitor_server.RUNS=Path(config['_runs'])
        monitor_server.CURRENT_RUNNER_ROUTE.update({key:value for key,value in {
            'model':config['models']['alan']['name'],'reasoning_effort':config['models']['alan']['reasoning'],
            'worker_model':config['models']['health_worker']['name'],'worker_reasoning_effort':config['models']['health_worker']['reasoning'],
            'judge_model':config['models']['judge']['name'],'judge_reasoning_effort':config['models']['judge']['reasoning']}.items()})
        port=args.port or config['viewer_port']
        suffix='?run='+run_path(config,args.run).name if args.run else ''
        print(f'Alan viewer: http://127.0.0.1:{port}/{suffix}',flush=True)
        server=monitor_server.ThreadingHTTPServer(('127.0.0.1',port),monitor_server.MonitorHandler)
        try: server.serve_forever()
        except KeyboardInterrupt: pass
        finally: server.server_close()
        return 0
    if args.command in ('stop','validate'):
        dest=run_path(config,args.name)
        if not (dest/'run_manifest.json').is_file(): raise ValueError('Run not found')
        if args.command=='stop':
            manifest=json.loads((dest/'run_manifest.json').read_text(encoding='utf-8'))
            if manifest.get('finished_at'): raise ValueError('This run has already finished')
            (dest/'STOP_REQUESTED').write_text(runner.utc_now()+'\n',encoding='utf-8')
            print('Stop requested after the current model reply.');return 0
        import validate_run
        report=validate_run.validate(dest)
        print(json.dumps(report,ensure_ascii=False,indent=2));return 0 if report.get('status')=='PASS' else 1
    if not __debug__: raise ValueError("Run without Python optimisation so input checks stay enabled")
    check(config,require_codex=True,bank_path=getattr(args,'case_bank',None),variant_bytes=variant_bytes)
    if args.command=='overnight' and args.resume:
        if not args.name or args.variant_manifest or args.case_bank:
            raise ValueError('Overnight resume needs a run name and uses its original frozen inputs')
        from overnight_guardian import run_guarded
        return run_guarded(config,args,run_path(config,args.name))
    if args.command=='resume':
        dest=run_path(config,args.name)
        parsed=runner.make_parser().parse_args(engine_arguments(config,'run',dest=dest)+['--resume'])
        return runner.command_run(parsed)
    stamp=datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S_%f')
    work=ROOT/'work'/stamp
    work.mkdir(parents=True,exist_ok=False)
    variant_prompt=None
    if variant_bytes is not None:
        variant_prompt=work/'alan_variant.txt'
        variant_prompt.write_bytes(variant_bytes)
        runner.write_json(work/'variant_input.json',variant_receipt)
    selection=getattr(args,'cases','EYE-001,EXT-E01')
    if args.case_bank:
        bank=load_explicit_cases(args.case_bank)
    else:
        bank=load_cases()
    cases=select_cases(bank,selection,getattr(args,'repeat',1))
    from extra50_support import validate_natural_dialogue_cases
    validate_natural_dialogue_cases(cases)
    if args.command in ('run','overnight','preflight'):
        assert_live_allowed(ROOT, models=config['models'], case_count=len(cases), run_name=getattr(args,'name',None))
    source=work/'cases.json'
    runner.write_json(source,{'format':'alan-case-bank-v1','case_count':len(cases),'cases':cases,
                              'source_workbook_sha256':None if args.case_bank else runner.sha256_file(ROOT/'data/cases.xlsx'),
                              'source_case_bank_sha256':runner.sha256_file(args.case_bank) if args.case_bank else None,
                              'edition':json.loads(args.case_bank.read_bytes()).get('edition') if args.case_bank else None})
    if args.command=='preflight':
        parsed=runner.make_parser().parse_args(engine_arguments(config,'preflight',source,work/'preflight',variant_prompt))
        parsed.capacity_retries = args.capacity_retries
        parsed.worker_drafts = args.worker_drafts
        return runner.command_preflight(parsed)
    name=args.name or f'alan_{len(cases)}_{stamp}'
    dest=run_path(config,name)
    if dest.exists(): raise ValueError('Run already exists. Choose a new name or use resume.')
    if args.command=='overnight':
        if config.get('followup_repeats',{}).get('enabled') or config.get('complete_passes',{}).get('enabled'):
            for attempt in (2,3): run_path(config,name+f'_repeat{attempt}')
        # Qualification uses the exact selected inputs and all structured routes.
        parsed=runner.make_parser().parse_args(engine_arguments(config,'preflight',source,work/'preflight',variant_prompt))
        parsed.capacity_retries,parsed.worker_drafts=args.capacity_retries,args.worker_drafts
        runner.command_preflight(parsed)
        from overnight_guardian import run_guarded
        return run_guarded(config,args,dest,source,variant_prompt)
    parsed=runner.make_parser().parse_args(engine_arguments(config,'run',source,dest,variant_prompt))
    parsed.capacity_retries = args.capacity_retries
    parsed.worker_drafts = args.worker_drafts
    parsed.release_configuration=display_config(config)
    parsed.release_configuration['sha256']=hashlib.sha256(Path(config['_path']).read_bytes()).hexdigest()
    if variant_receipt is not None:
        parsed.release_configuration['variant_input']=variant_receipt
    print(f'Recording {len(cases)} cases to {dest}\nViewer: http://127.0.0.1:{config["viewer_port"]}/?run={name}',flush=True)
    return runner.command_run(parsed)


def run_overnight(config,args,dest,source=None,variant_prompt=None):
    from overnight import DEFAULT_POLICY, completed_records, supervise
    from followup_repeats import DEFAULT_FOLLOWUP, run_workflow
    from full_passes import DEFAULT_FULL_PASSES, validate_full_passes
    full_passes=dict(DEFAULT_FULL_PASSES,**config.get('complete_passes',{}))
    validate_full_passes(full_passes, config.get('followup_repeats'))
    policy=dict(DEFAULT_POLICY,**config.get('overnight',{}))
    def launch_supervised(selected_config,destination,case_source,resume,deadline=None):
        if resume:
            manifest=json.loads((destination/'run_manifest.json').read_text(encoding='utf-8'))
            expected={(case,arm) for case in manifest['case_ids'] for arm in manifest['arms']}
        else:
            expected={(case['Case'],'full_alan') for case in json.loads(case_source.read_text(encoding='utf-8'))['cases']}
        if resume and set(completed_records(destination))==expected:
            from automatic_length_review import review_run
            review_run(ROOT,destination,selected_config,deadline=deadline)
            return 0
        def command_for(action,selected):
            values=engine_arguments(selected_config,'run',case_source,destination,variant_prompt)
            values += ['--capacity-retries',str(args.capacity_retries),'--worker-drafts',str(args.worker_drafts),
                       '--retries','0','--worker-retries','0','--judge-retries','0',
                       '--infrastructure-failure-limit',str(policy['consecutive_transport_failure_limit']), '--supervised']
            if action=='resume':
                values += ['--resume']
                for case in selected: values += ['--recovery-case-id',case]
            return [sys.executable,str(ROOT/'runtime/runner.py'),*values]
        print(f'Overnight recording: {destination}\nViewer: http://127.0.0.1:{config["viewer_port"]}/?run={destination.name}',flush=True)
        code=supervise(destination,expected,command_for,policy=policy,resume=resume,absolute_deadline=deadline)
        if set(completed_records(destination))==expected and not (destination/'STOP_REQUESTED').exists():
            from automatic_length_review import review_run
            review_run(ROOT,destination,selected_config,deadline=deadline)
        return code
    followup=dict(DEFAULT_FOLLOWUP,**config.get('followup_repeats',{}))
    if not followup['enabled'] and not full_passes['enabled']:
        return launch_supervised(config,dest,source,args.resume,getattr(args,'guardian_deadline',None))
    if getattr(args,'repeat',1)!=1:
        raise ValueError('Separate pass workflows require one initial attempt per case')
    identity={key:config.get(key) for key in ('models','alan_github_commit','recovery','timeouts','overnight','followup_repeats','response_length_review')}
    identity['config_sha256']=hashlib.sha256(Path(config['_path']).read_bytes()).hexdigest()
    if full_passes['enabled']:
        identity['complete_passes']=full_passes
    def launch_trial(destination,case_source,attempt,deadline):
        # Only the case subset and display metadata change. Prompt/schema bytes
        # must still match the benchmark snapshots before a fresh trial starts.
        manifest=json.loads((dest/'run_manifest.json').read_text(encoding='utf-8'))
        pairs=[('worker_prompt',ROOT/'prompts/health_worker.txt'),('worker_schema',ROOT/'schemas/health_worker.json'),
               ('judge_prompt',ROOT/'prompts/judge.txt'),('judge_schema',ROOT/'schemas/judge.json'),
               ('raw_prompt',ROOT/'prompts/raw.txt')]
        for prefix,path in pairs:
            if runner.sha256_file(path)!=manifest[prefix+'_sha256']:
                raise ValueError('Follow-up input differs from the benchmark: '+prefix)
        for filename,sha in (manifest.get('extra_input_sha256') or {}).items():
            paths={'worker_audit.txt':ROOT/'prompts/worker_audit.txt',
                   'worker_audit_schema.json':ROOT/'schemas/worker_audit.json',
                   'extra50_behaviour_judge.txt':ROOT/'prompts/challenge_judge.txt',
                   'extra50_judge_schema.json':ROOT/'schemas/challenge_judge.json'}
            if filename not in paths or runner.sha256_file(paths[filename])!=sha:
                raise ValueError('Follow-up audit/challenge input changed: '+filename)
        if config.get('alan_github_commit'):
            if manifest.get('alan_git_commit')!=config['alan_github_commit']:
                raise ValueError('Follow-up Alan commit differs from the benchmark')
        elif runner.sha256_file(variant_prompt or (ROOT.parent/'alan_compiled.txt'))!=manifest['alan_prompt_sha256']:
            raise ValueError('Follow-up Alan prompt differs from the benchmark')
        trial_config={key:value for key,value in config.items() if not key.startswith('_')}
        trial_config['runs_directory']=str(dest.parent)
        trial_config['case_bank']=str(case_source)
        trial_config['followup_repeats']={'enabled':False,'additional_attempts':2}
        if full_passes['enabled']:
            trial_config['complete_passes']={'enabled':False,'passes':3}
            trial_config['run_metadata']=dict(config.get('run_metadata',{}),
                complete_pass_benchmark_run=dest.name,complete_pass_number=attempt,
                evaluation_profile=f'Complete pass {attempt} of 3 of the same full bank. Fresh dialogues with unchanged inputs; every pass retained separately. No selective follow-ups.')
        else:
            trial_config['run_metadata']=dict(config.get('run_metadata',{}),
                followup_benchmark_run=dest.name,followup_attempt=attempt,
                evaluation_profile=f'Follow-up attempt {attempt} of 3 for cases flagged by the first benchmark. Fresh dialogue with unchanged inputs; original 250 results retained separately.')
        path=case_source.parent/f'config_repeat{attempt}.json'
        if path.exists():
            if json.loads(path.read_text(encoding='utf-8'))!=trial_config:
                raise ValueError('Follow-up release configuration changed')
        else: runner.write_json(path,trial_config)
        run_path(config,destination.name)  # Validate the derived run name.
        trial=load_config(path)
        existing=(destination/'run_manifest.json').is_file()
        return launch_supervised(trial,destination,case_source,existing,deadline)
    if full_passes['enabled']:
        from full_passes import run_workflow
    return run_workflow(dest,identity,
        lambda deadline:launch_supervised(config,dest,source,args.resume,deadline),
        launch_trial,maximum_runtime_hours=policy['maximum_runtime_hours'],
        absolute_deadline=getattr(args,'guardian_deadline',None))


if __name__=='__main__':
    try: raise SystemExit(main())
    except (ValueError,OSError,AssertionError,runner.CodexError) as exc:
        print('Error: '+str(exc),file=sys.stderr)
        raise SystemExit(1)
