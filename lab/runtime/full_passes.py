"""Three complete, separate passes using the existing supervised runner."""
from __future__ import annotations
import hashlib
import time
from pathlib import Path
from overnight import completed_records, exclusive_lock, keep_awake, read_json
from followup_repeats import attempt_summary, input_hashes
from run_storage import utc_now, write_json

DEFAULT_FULL_PASSES = {'enabled': False, 'passes': 3}


def validate_full_passes(policy, followups=None):
    if (set(policy) != set(DEFAULT_FULL_PASSES) or type(policy['enabled']) is not bool
            or type(policy['passes']) is not int or policy['passes'] != 3):
        raise ValueError('Complete-pass mode requires an explicit enable flag and exactly three passes')
    if policy['enabled'] and (followups or {}).get('enabled'):
        raise ValueError('Complete passes and selective follow-ups cannot both be enabled')


def destination(base, number):
    return base if number == 1 else base.parent / (base.name + f'_repeat{number}')


def freeze_pass(run):
    records = completed_records(run)
    return {'inputs': input_hashes(run),
            'results': {case: digest for (case, arm), (_, digest) in records.items()}}


def preserve_pass(run, snapshot):
    if freeze_pass(run) != snapshot:
        raise ValueError('Completed pass inputs or results changed: ' + run.name)


def write_summary(base, folder, state, plan):
    ids = (plan or {}).get('case_ids', [])
    rows = [{'case_id': case, 'attempts': [attempt_summary(destination(base, n), case, n)
             for n in (1, 2, 3)]} for case in ids]
    for row in rows:
        row['all_three_complete'] = all(a['status'] == 'complete' for a in row['attempts'])
        diagnoses = [a.get('diagnosis_correct') for a in row['attempts']]
        row['diagnosis_correct_three_of_three'] = (all(v is True for v in diagnoses)
            if any(v is not None for v in diagnoses) else None)
    passes = []
    for number in (1, 2, 3):
        run = destination(base, number)
        scores = {'alan_index': [], 'challenge_index': []}
        for path, _ in completed_records(run).values():
            quality = (read_json(path, {}) or {}).get('quality') or {}
            for key, values in scores.items():
                index = quality.get(key) or {}
                if index.get('applicable') and isinstance(index.get('score'), (int, float)):
                    values.append(index['score'])
        passes.append({'pass': number, 'run': run.name,
                       'completed': len(completed_records(run)), 'expected': len(ids),
                       'length_review_status': (read_json(run/'run_manifest.json', {}) or {}).get('response_length_review_status'),
                       'mean_scores': {k: sum(v)/len(v) if v else None for k, v in scores.items()}})
    summary = {'status': state['status'], 'mode': 'three_complete_passes', 'passes': passes,
               'expected_consultations': 3*len(ids),
               'completed_consultations': sum(p['completed'] for p in passes),
               'cases_complete_three_of_three': sum(r['all_three_complete'] for r in rows),
               'cases': rows, 'updated_at': utc_now(),
               'policy': 'Same full case bank and openings in three fresh passes. All attempts retained separately; no score selection, best-of replacement or selective follow-ups.'}
    write_json(folder/'full_pass_summary.json', summary)
    return summary


def run_workflow(base, identity, run_base, run_trial, *, maximum_runtime_hours,
                 clock=time.time, absolute_deadline=None):
    """Callbacks retain the existing recovery and isolated fresh-session routes."""
    base = Path(base)
    folder = base.parent/'.full_passes'/base.name
    folder.mkdir(parents=True, exist_ok=True)
    state_path, plan_path = folder/'workflow_status.json', folder/'pass_plan.json'
    with exclusive_lock(folder/'workflow.lock'), keep_awake():
        state = read_json(state_path)
        if state and state['identity'] != identity:
            raise ValueError('Complete-pass configuration changed')
        state = state or {'identity': identity, 'started_at': utc_now(),
                          'deadline': clock()+maximum_runtime_hours*3600,
                          'status': 'running', 'completed_passes': {}}
        if absolute_deadline is not None:
            state['deadline'] = min(state['deadline'], absolute_deadline)
        plan = read_json(plan_path)
        try:
            if plan and hashlib.sha256((folder/'all_cases.json').read_bytes()).hexdigest() != plan['cases_sha256']:
                raise ValueError('Complete-pass case snapshot changed')
            for number in (1, 2, 3):
                for previous, snapshot in state['completed_passes'].items():
                    preserve_pass(destination(base, int(previous)), snapshot)
                if any((destination(base, n)/'STOP_REQUESTED').exists() for n in (1, 2, 3)):
                    state['status'] = 'stopped'
                    return 1
                if str(number) in state['completed_passes']:
                    continue
                if clock() >= state['deadline']:
                    state['status'] = 'runtime_limit'
                    return 1
                run = destination(base, number)
                state.update(status='running', current_pass=number, updated_at=utc_now())
                write_json(state_path, state)
                if number == 1:
                    run_base(state['deadline'])
                else:
                    source = folder/'all_cases.json'
                    if not plan or hashlib.sha256(source.read_bytes()).hexdigest() != plan['cases_sha256']:
                        raise ValueError('Complete-pass case snapshot changed')
                    run_trial(run, source, number, state['deadline'])
                for previous, snapshot in state['completed_passes'].items():
                    preserve_pass(destination(base, int(previous)), snapshot)
                supervisor = read_json(run/'overnight_status.json', {}) or {}
                if supervisor.get('status') in {'stopped', 'account_blocked', 'runtime_limit', 'launcher_failed'}:
                    state['status'] = supervisor['status']
                    return 1
                manifest = read_json(run/'run_manifest.json', {}) or {}
                expected = {(case, 'full_alan') for case in manifest.get('case_ids', [])}
                if not expected or set(completed_records(run)) != expected:
                    state['status'] = 'incomplete'
                    return 1
                if (identity.get('response_length_review') or {}).get('enabled') and manifest.get('response_length_review_status') != 'complete':
                    state['status'] = 'length_review_incomplete'
                    return 1
                if number == 1:
                    snapshot = base/manifest['cases_snapshot']
                    payload = read_json(snapshot)
                    ids = [c['Case'] for c in payload['cases']]
                    if ids != manifest['case_ids'] or len(set(ids)) != len(ids):
                        raise ValueError('Complete-pass case order or identity changed')
                    source = folder/'all_cases.json'
                    # Copy exact recorded input bytes, including every opening.
                    if source.exists() and source.read_bytes() != snapshot.read_bytes():
                        raise ValueError('Complete-pass case snapshot changed')
                    source.write_bytes(snapshot.read_bytes())
                    new_plan = {'case_ids': ids, 'cases_sha256': hashlib.sha256(source.read_bytes()).hexdigest()}
                    if plan and plan != new_plan:
                        raise ValueError('Complete-pass plan changed')
                    plan = new_plan
                    write_json(plan_path, plan)
                elif manifest['case_ids'] != plan['case_ids']:
                    raise ValueError('Complete pass did not retain every original case in order')
                state['completed_passes'][str(number)] = freeze_pass(run)
                write_json(state_path, state)
                write_summary(base, folder, state, plan)
            state['status'] = 'complete'
            return 0
        except Exception:
            state['status'] = 'workflow_failed'
            raise
        finally:
            state['updated_at'] = utc_now()
            write_json(state_path, state)
            write_summary(base, folder, state, plan)
