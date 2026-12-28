"""Shared optional call spacing, inherited by supervised child processes."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import math
import subprocess
import time
from overnight import exclusive_lock, read_json
from run_storage import write_json

ENVIRONMENT = 'ALAN_EVALUATION_PACING'
DEFAULT_ADAPTIVE = {'enabled': False, 'minimum_seconds': 1, 'maximum_seconds': 30,
                    'healthy_calls_before_decrease': 3}


def validate_adaptive(policy, initial_seconds):
    if policy is None:
        return
    if set(policy) != set(DEFAULT_ADAPTIVE) or type(policy['enabled']) is not bool:
        raise ValueError('Invalid adaptive pacing policy')
    lo, hi, count = policy['minimum_seconds'], policy['maximum_seconds'], policy['healthy_calls_before_decrease']
    if (any(type(v) not in (int, float) or not math.isfinite(v) for v in (lo, hi))
            or not 1 <= lo <= hi <= 300 or type(count) is not int or not 1 <= count <= 100):
        raise ValueError('Invalid adaptive pacing bounds')
    if policy['enabled'] and not lo <= initial_seconds <= hi:
        raise ValueError('Initial call spacing must lie within adaptive pacing bounds')


def configure(config):
    seconds = config.get('call_spacing_seconds', 0)
    adaptive = config.get('adaptive_call_pacing')
    validate_adaptive(adaptive, seconds)
    if seconds:
        setting = {'directory': str(Path(config['_runs'])/'.pacing'), 'seconds': seconds}
        if adaptive and adaptive['enabled']:
            setting['adaptive'] = adaptive
        os.environ[ENVIRONMENT] = json.dumps(setting)
    else:
        os.environ.pop(ENVIRONMENT, None)


def stop_requested(call_dir):
    # Include the benchmark stop when this is a follow-up call.
    for parent in (Path(call_dir), *Path(call_dir).parents):
        if (parent/'run_manifest.json').is_file():
            return ((parent/'STOP_REQUESTED').exists()
                    or any((parent.parent/parent.name.rsplit(f'_repeat{n}',1)[0]/'STOP_REQUESTED').exists()
                           for n in (2,3) if parent.name.endswith(f'_repeat{n}')))
    return False


@contextmanager
def slot(call_dir, *, setting=None, clock=time.time, sleep=time.sleep):
    setting = setting if setting is not None else json.loads(os.environ.get(ENVIRONMENT, '{}'))
    if not setting:
        yield None
        return
    adaptive = setting.get('adaptive')
    validate_adaptive(adaptive, setting['seconds'])
    directory = Path(setting['directory'])
    directory.mkdir(parents=True, exist_ok=True)
    lock = exclusive_lock(directory/'calls.lock')
    while True:
        if stop_requested(call_dir):
            raise InterruptedError('Run stopped before the next model call')
        try:
            lock.__enter__()
            break
        except RuntimeError:
            lock = exclusive_lock(directory/'calls.lock')
            sleep(.1)
    try:
        previous = read_json(directory/'pacing_state.json', {}) or {}
        active = bool(adaptive and adaptive['enabled'])
        same_policy = active and previous.get('adaptive_policy') == adaptive
        delay = previous.get('next_seconds', setting['seconds']) if same_policy else setting['seconds']
        if active:
            delay = max(adaptive['minimum_seconds'], min(adaptive['maximum_seconds'], delay))
        waiting_started = clock()
        ready_at = previous.get('last_finished_epoch', clock()-delay) + delay
        while previous and clock() < ready_at:
            if stop_requested(call_dir):
                raise InterruptedError('Run stopped while waiting between model calls')
            sleep(min(1, ready_at-clock()))
        if stop_requested(call_dir):
            raise InterruptedError('Run stopped before the next model call')
        feedback = {'outcome': 'unknown'}
        started = clock()
        try:
            yield feedback
        except (subprocess.TimeoutExpired, TimeoutError):
            feedback['outcome'] = 'timeout'
            raise
        finally:
            finished = clock()
            state = {'last_finished_epoch': finished, 'pid': os.getpid()}
            if active:
                streak = previous.get('healthy_calls', 0) if same_policy else 0
                outcome = feedback.get('outcome', 'unknown')
                next_delay = delay
                if outcome == 'success':
                    streak += 1
                    if streak >= adaptive['healthy_calls_before_decrease']:
                        next_delay = max(adaptive['minimum_seconds'], round(delay*.7, 3))
                        streak = 0
                else:
                    streak = 0
                    if outcome in {'capacity', 'service', 'connection', 'timeout'}:
                        next_delay = min(adaptive['maximum_seconds'], max(setting['seconds'], delay*2))
                state.update(adaptive_policy=adaptive, next_seconds=next_delay, healthy_calls=streak,
                             last_outcome=outcome)
                write_json(Path(call_dir)/'pacing.json', {
                    'policy': 'adaptive-pacing-v1', 'gap_seconds': delay,
                    'wait_seconds': round(started-waiting_started, 3),
                    'model_call_seconds': round(finished-started, 3), 'outcome': outcome,
                    'next_gap_seconds': next_delay, 'healthy_calls': streak})
            write_json(directory/'pacing_state.json', state)
    finally:
        lock.__exit__(None, None, None)
