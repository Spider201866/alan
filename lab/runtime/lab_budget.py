"""Reserve each capped Lab attempt before launch. Interruptions never refund slots."""
import hashlib
import json
import os
from pathlib import Path
import time

from run_storage import write_json


def fingerprint(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def count(folder):
    ledger = Path(folder) / 'call-ledger'
    if not ledger.exists():
        return 0
    names = sorted(path.name for path in ledger.glob('*.slot'))
    if names != [f'{i:04d}.slot' for i in range(1, len(names) + 1)]:
        raise ValueError('Gap in the call ledger')
    return len(names)


def record(folder, limit, deadline, job, attempt, *, now=None):
    folder = Path(folder)
    if type(limit) is not int or not 0 < limit <= 96 or type(deadline) not in (int, float) or not 0 < deadline < float('inf'):
        raise ValueError('Bad spending limit')
    when = time.time() if now is None else now
    if (folder / 'STOP_REQUESTED').exists() or when >= deadline:
        raise InterruptedError('Study stopped or deadline reached')
    ledger = folder / 'call-ledger'
    ledger.mkdir(exist_ok=True)
    number = count(folder) + 1
    if number > limit:
        raise RuntimeError('No model calls left')
    entry = {'n': number, 'time': when, 'attempt': attempt, 'location': str(job), 'accounting': 'per-slot-v1'}
    with (ledger / f'{number:04d}.slot').open('x', encoding='utf-8', newline='\n') as f:
        f.write(json.dumps(entry) + '\n')
        f.flush()
        os.fsync(f.fileno())
    return number


def current_plan():
    from run_contract_guard import find_contract, assert_live_allowed, live_scope
    package = Path(__file__).resolve().parents[1]
    folder = package.parent
    control = find_contract(package)
    if not control:
        raise RuntimeError('Missing scope')
    assert_live_allowed(package)
    scope = live_scope(control, package)
    if scope.get('authorised') is not True:
        raise InterruptedError('Study authorisation withdrawn')
    plan_path = folder / 'PLAN.json'
    if fingerprint(plan_path) != scope['plan_sha256']:
        raise ValueError('Different plan')
    plan = json.loads(plan_path.read_bytes())
    if scope.get('batch_id') != plan['batch_id'] or scope.get('maximum_model_calls') != plan['call_cap']:
        raise RuntimeError('Call allowance not bound to this batch')
    deadline = scope['absolute_deadline_epoch']
    if time.time() >= deadline:
        raise InterruptedError('Study deadline reached')
    runs = Path(plan['runs'])
    locations = [folder, package, runs, control.parent] + [runs / job['name'] for job in plan['jobs']]
    if any((p / 'STOP_REQUESTED').exists() for p in locations):
        raise InterruptedError('Stop marker')
    return folder, plan, deadline


def reserve_if_capped(call_dir, attempt):
    package = Path(__file__).resolve().parents[1]
    source = package.parent / 'PLAN.json'
    if not os.environ.get('ALAN_LAB_SESSION') and (not source.exists() or 'call_cap' not in json.loads(source.read_bytes())):
        return None
    folder, plan, deadline = current_plan()
    number = record(folder, plan['call_cap'], deadline, call_dir, attempt)
    return folder / 'call-ledger' / f'{number:04d}.usage'


def finish(reservation, arguments, stdout):
    """Bind counters to the reservation before a retry can archive or reuse its path."""
    if reservation is None:
        return
    events = []
    for line in stdout.splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if isinstance(event, dict):
            events.append(event)
    ids = [e.get('thread_id') for e in events if e.get('type') == 'thread.started']
    counts = [e.get('usage') for e in events if e.get('type') == 'turn.completed']
    if reservation.exists():
        raise ValueError('Duplicate Lab usage receipt')
    write_json(reservation, {'n': int(reservation.stem),
                            'resume': arguments[-1] if arguments[:2] == ['exec', 'resume'] else None,
                            'thread': ids[0] if len(ids) == 1 else None,
                            'usage': counts[0] if len(counts) == 1 else None})
