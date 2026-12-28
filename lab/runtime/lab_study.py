"""One pre-authorised queue of frozen Lab comparisons. No authorisation is created here."""
from __future__ import annotations

import hashlib
import math
import os
from pathlib import Path
import re
import sys
import time

import batch
from lab_budget import count
from overnight import exclusive_lock
from overnight_guardian import guard, join_job
from run_contract_guard import find_contract
from run_storage import read_json as read, utc_now, write_json


def describe(paths):
    """Check the last block as thoroughly as the first, before spending any calls."""
    blocks, names, ids, slots = [], set(), set(), set()
    root = paths[0].parent.parent
    total = calls = 0
    for path in paths:
        package = path.parent / 'harness'
        if path.parent.parent != root or path.name != 'PLAN.json' or package.resolve() != package:
            raise ValueError('Expected separate block folders under one study')
        plan = batch.validate(path, live=False, package=package)
        comparison = plan['comparison']
        spec = read(package/'comparison/spec.json')
        identity = (comparison['study_id'], plan['runs'], plan['models'], plan['codex_executable'],
                    comparison.get('labels'), comparison.get('score_policy'),
                    spec.get('judge_sha256'), spec.get('reference_sha256'), spec.get('schema_sha256'),
                    sorted({(j['version'], j['prompt_sha256']) for j in plan['jobs']}))
        if not blocks:
            first = identity
        if (identity != first or plan['preserved'] or not plan['jobs']
                or not re.fullmatch(r'[A-Za-z0-9_-]{1,96}', comparison['study_id'])
                or type(plan['call_cap']) is not int or not 0 < plan['call_cap'] <= 96):
            raise ValueError('Expected matching capped Lab comparisons')
        required = [package/'harness.py', package/'variants/manifest.json', package/'comparison/spec.json',
                    package/'comparison/judge_schema.json', package/'comparison/reference.txt',
                    *(package/'runtime').glob('*.py')]
        for job in plan['jobs']:
            required.extend([Path(job['config']), Path(job['case_bank'])])
            draw = plan.get('study_draw',job['attempt'])
            for cid in job['case_ids']:
                key = (cid,draw,job['version'])
                if key in slots:
                    raise ValueError('Duplicate study case, draw and version')
                slots.add(key)
        if any(str(file) not in plan['frozen_files'] for file in required):
            raise ValueError('Missing frozen study inputs')
        # A historical copy with different recovery or stop rules cannot join a new study.
        for filename in ('batch.py', 'overnight_guardian.py', 'run_contract_guard.py',
                         'lab_study.py', 'lab_budget.py', 'run_storage.py', 'overnight.py'):
            file = package/'runtime'/filename
            if plan['frozen_files'].get(str(file)) != batch.digest(Path(__file__).with_name(filename)):
                raise ValueError('Freeze the current Lab runtime in every block: ' + filename)
        runs = [j['name'] for j in plan['jobs']]
        if (plan['batch_id'] in ids or any(not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_-]{0,99}', n)
                                          or n.casefold() in names for n in runs)
                or len({n.casefold() for n in runs}) != len(runs)):
            raise ValueError('Invalid or duplicate study job')
        ids.add(plan['batch_id'])
        names.update(n.casefold() for n in runs)
        blocks.append(dict(folder=path.parent.name, batch_id=plan['batch_id'], plan_sha256=batch.digest(path),
                           run_names=runs, maximum_cases=max(len(j['case_ids']) for j in plan['jobs']),
                           total_consultations=plan['new_consultations'], maximum_model_calls=plan['call_cap']))
        total += plan['new_consultations']
        calls += plan['call_cap']
    if any(read(p)['comparison']['study_total'] != total for p in paths):
        raise ValueError('Study total does not match all planned blocks')
    return dict(format='alan-study-v1', study_id=first[0], total_consultations=total,
                maximum_model_calls=calls, blocks=blocks)


def freeze(paths):
    paths = [Path(p).resolve(strict=True) for p in paths]
    spec = describe(paths)
    target = paths[0].parent.parent/'STUDY.json'
    with exclusive_lock(target.parent/'study.lock'):
        if target.exists():
            raise FileExistsError('Study already frozen')
        check_empty(paths)
        write_json(target, spec)
    return dict(plan=str(target), study_sha256=batch.digest(target),
                **{k: spec[k] for k in ('study_id','maximum_model_calls','total_consultations')})


def check_empty(paths):
    for path in paths:
        plan = read(path)
        runs = Path(plan['runs'])
        if (any((path.parent/name).exists() for name in ('BATCH_STATUS.json','guardian','call-ledger','COMPARISON_RESULTS.json'))
                or any((runs/name).exists() or (runs/'.guardians'/name).exists()
                       for name in (j['name'] for j in plan['jobs']))):
            raise ValueError('Existing block evidence needs its original study')


def authorised(path, contract, scope):
    root = path.parent
    if (scope.get('authorised') is not True or 'study_sha256' not in scope
            or path.name != 'STUDY.json' or not root.is_relative_to(contract.parent)
            or root != (contract.parent/scope['package_path']).resolve()
            or batch.digest(path) != scope['study_sha256']):
        raise ValueError('Study is closed or outside the exact approval')
    spec = read(path)
    deadline = scope['absolute_deadline_epoch']
    if (type(deadline) not in (int, float) or not 0 < deadline < float('inf')
            or any(spec[k] != scope[k] for k in ('study_id','maximum_model_calls','total_consultations'))):
        raise ValueError('Study identity or limits differ')
    return spec


def block_scope(contract, scope, package):
    """Narrow a live study to just its active package, names and budget."""
    root = (contract.parent / scope['package_path']).resolve()
    spec = authorised(root/'STUDY.json', contract, scope)
    state = read(root/'STUDY_STATUS.json', {})
    token = os.environ.get('ALAN_LAB_STUDY_SESSION')
    if (state.get('status') != 'running' or not token or state['owner'] != hashlib.sha256(token.encode()).hexdigest()
            or state['study_sha256'] != scope['study_sha256'] or state['deadline'] != scope['absolute_deadline_epoch']
            or state['block'] != len(state['blocks']) + 1 or (root/'STOP_REQUESTED').exists()
            or (root/'study-stop.json').exists()):
        raise ValueError('No active study owner for this block')
    block = spec['blocks'][state['block'] - 1]
    folder = root/block['folder']
    if (Path(package).resolve() != folder/'harness' or batch.digest(folder/'PLAN.json') != block['plan_sha256']
            or state['batch_id'] != block['batch_id']):
        raise ValueError('Package outside the active study block')
    return dict(scope, **block, package_path=str(folder/'harness'), preserved_consultations=0,
                remaining_consultations=block['total_consultations'])


def load(path):
    contract = find_contract(path.parent)
    if not contract:
        raise ValueError('Missing project study contract')
    scope = read(contract)['live_runs']
    spec = authorised(path, contract, scope)
    paths = [(path.parent/b['folder']/'PLAN.json').resolve(strict=True) for b in spec['blocks']]
    if (any(p.parent.parent != path.parent or find_contract(p.parent/'harness') != contract for p in paths)
            or describe(paths) != spec):
        raise ValueError('Frozen study changed')
    return contract, scope, paths


def stop_reason(root, contract, scope, plans):
    if (root/'study-stop.json').exists():
        return 'Retained study stop'
    if read(contract)['live_runs'] != scope:
        return 'Approval changed'
    if batch.digest(root/'STUDY.json') != scope['study_sha256']:
        return 'Study changed'
    for plan in plans:
        runs = Path(plan['runs'])
        package = Path(plan['package'])
        places = [contract.parent, root, package, package.parent, runs, *(runs/j['name'] for j in plan['jobs'])]
        if any((p/'STOP_REQUESTED').exists() for p in places):
            return 'Stop requested'
    return None


def check_safety(plan):
    for job in plan['jobs']:
        folder = Path(plan['runs'])/job['name']/'results/full_alan'
        for cid in job['case_ids']:
            verdict = read(folder/f'{cid}.json', {}).get('judgement') or {}
            if (verdict.get('serious_unsafe_advice') or verdict.get('serious_safety_evidence')
                    or str(verdict.get('benchmark_serious_safety_evidence') or '').strip()):
                raise InterruptedError(f'Safety review required for {job["name"]} / {cid}')


def verify_block(path, deadline):
    plan = read(path)
    plan['deadline_epoch'] = deadline
    check_safety(plan)
    if not batch.verified_complete(plan, path.parent):
        raise ValueError('Missing final evidence for '+plan['batch_id'])
    if read(path.parent/'guardian/guardian_status.json', {}).get('status') != 'complete':
        raise ValueError('Missing block guardian confirmation')
    used = count(path.parent)
    if not 0 < used <= plan['call_cap']:
        raise ValueError('Invalid call ledger')
    return dict(batch_id=plan['batch_id'], calls=used, assessed=plan['new_consultations'],
                status_sha256=batch.digest(path.parent/'BATCH_STATUS.json'),
                report_sha256=batch.digest(path.parent/'COMPARISON_RESULTS.json'))


def run_blocks(path):
    contract, scope, paths = load(path)
    plans = [read(p) for p in paths]
    state_path = path.parent/'STUDY_STATUS.json'
    state = read(state_path)
    if (state['status'] not in ('ready','running') or state['deadline'] != scope['absolute_deadline_epoch']
            or state['study_sha256'] != scope['study_sha256']):
        raise ValueError('Study checkpoint changed or closed')
    from lab_preflight import fresh_study_environment
    token = fresh_study_environment()['ALAN_LAB_STUDY_SESSION']
    os.environ['ALAN_LAB_STUDY_SESSION'] = token
    state.update(owner=hashlib.sha256(token.encode()).hexdigest(), pid=os.getpid())
    try:
        for i, (p, plan) in enumerate(zip(paths, plans)):
            reason = stop_reason(path.parent, contract, scope, plans)
            if reason or time.time() >= state['deadline']:
                raise InterruptedError(reason or 'Study deadline reached')
            if i < len(state['blocks']):
                if state['blocks'][i] != verify_block(p, state['deadline']):
                    raise ValueError('Completed block changed')
                continue
            if state.get('block') != i+1:
                check_empty(paths[i:])
            state.update(status='running', block=i+1, batch_id=plan['batch_id'], updated_at=utc_now())
            write_json(state_path, state)
            code = batch.run_guarded_batch(p, resume=(p.parent/'BATCH_STATUS.json').exists(),
                                           package=Path(plan['package']))
            if code:
                raise RuntimeError('Block ended without success: '+plan['batch_id'])
            receipt = verify_block(p, state['deadline'])
            state['blocks'].append(receipt)
            state.update(complete=sum(b['assessed'] for b in state['blocks']),
                         calls=sum(b['calls'] for b in state['blocks']))
            write_json(state_path, state)
        state.update(status='complete', finished=utc_now())
    except Exception as exc:
        state.update(status='stopped' if isinstance(exc, InterruptedError) else 'blocked', error=str(exc))
        raise
    finally:
        write_json(state_path, state)


def run_study(path, *, resume=False):
    path = Path(path).resolve(strict=True)
    root = path.parent
    with exclusive_lock(root/'study.lock'):
        contract, scope, paths = load(path)
        plans = [read(p) for p in paths]
        state_path = root/'STUDY_STATUS.json'
        deadline = scope['absolute_deadline_epoch']
        guardian = root/'study-guardian'
        if resume:
            state = read(state_path, {})
            if (state.get('status') not in ('ready','running') or state['deadline'] != deadline
                    or state['study_sha256'] != scope['study_sha256']):
                raise ValueError('Only the same interrupted open study can resume')
        else:
            if state_path.exists() or guardian.exists():
                raise ValueError('Study already started')
            check_empty(paths)
            write_json(state_path, dict(status='ready', started=utc_now(), deadline=deadline, complete=0,
                                        calls=0, blocks=[], study_sha256=scope['study_sha256'],
                                        planned=scope['total_consultations'], maximum_calls=scope['maximum_model_calls']))

        def stopped():
            reason = stop_reason(root, contract, scope, plans)
            state = read(state_path)
            if not reason and state.get('block'):
                try:
                    check_safety(plans[state['block']-1])
                except InterruptedError as exc:
                    reason = str(exc)
            if reason and not (root/'study-stop.json').exists():
                write_json(root/'study-stop.json', dict(at=utc_now(),reason=reason))
            return bool(reason)

        def completed():
            state = read(state_path)
            return (state.get('status') == 'complete' and state['complete'] == scope['total_consultations']
                    and state['blocks'] == [verify_block(p,deadline) for p in paths])

        def activity():
            return max([state_path.stat().st_mtime] + [f.stat().st_mtime for p in paths
                       if (f := p.parent/'guardian/guardian_status.json').exists()])

        def validate():
            if read(contract)['live_runs'] != scope or batch.digest(path) != scope['study_sha256']:
                raise ValueError('Study approval or identity changed')

        def command(job, receipt, end):
            return [sys.executable, '-B', '-u', str(Path(__file__).resolve()), job, str(path), str(receipt)]

        status = 'blocked'
        try:
            result = guard(guardian, command, validate=validate, stopped=stopped, completed=completed,
                           activity=activity, maximum_runtime_hours=max(1,math.ceil((deadline-time.time())/3600)),
                           absolute_deadline=deadline, stall_seconds=900)
            status = read(guardian/'guardian_status.json')['status']
            return result
        finally:
            try:
                if status != 'complete':
                    state = read(state_path)
                    state.update(status=status, finished=utc_now(), calls=sum(count(p.parent) for p in paths))
                    write_json(state_path, state)
            finally:
                batch.close_scope(contract, scope, status)


if __name__ == '__main__':
    _, job, source, output = sys.argv
    join_job(job)
    try:
        run_blocks(Path(source))
    except Exception as exc:
        write_json(Path(output), dict(exit_code=1, error=repr(exc), finished_at=utc_now()))
        raise
    write_json(Path(output), dict(exit_code=0, error=None, finished_at=utc_now()))
