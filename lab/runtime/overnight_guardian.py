"""Bounded Windows watchdog for a lost overnight supervisor, without models.

The guardian owns a kill-on-close job. Its child joins that job before importing
the harness, so a dead supervisor cannot leave model processes behind when the
next attempt begins. Losing the guardian itself stops its job too; it does not
install a service or silently restart after a user stop or a machine restart.
"""
from __future__ import annotations
import argparse
import ctypes
from ctypes import wintypes
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import uuid
from overnight import exclusive_lock, keep_awake, read_json
from run_storage import utc_now, write_json


class WindowsJob:
    def __init__(self):
        if os.name != 'nt':
            raise OSError('The overnight guardian requires Windows job ownership')
        self.name = 'Local\\AlanOvernight_' + uuid.uuid4().hex
        self.kernel = ctypes.WinDLL('kernel32', use_last_error=True)
        self.kernel.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
        self.kernel.CreateJobObjectW.restype = wintypes.HANDLE
        self.kernel.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
        self.kernel.SetInformationJobObject.restype = wintypes.BOOL
        self.kernel.TerminateJobObject.argtypes = [wintypes.HANDLE, wintypes.UINT]
        self.kernel.TerminateJobObject.restype = wintypes.BOOL
        self.kernel.QueryInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD, ctypes.c_void_p]
        self.kernel.QueryInformationJobObject.restype = wintypes.BOOL
        self.kernel.CloseHandle.argtypes = [wintypes.HANDLE]
        self.kernel.CloseHandle.restype = wintypes.BOOL

        class Basic(ctypes.Structure):
            _fields_ = [('times', ctypes.c_longlong * 2), ('flags', wintypes.DWORD),
                        ('minimum', ctypes.c_size_t), ('maximum', ctypes.c_size_t),
                        ('active', wintypes.DWORD), ('affinity', ctypes.c_size_t),
                        ('priority', wintypes.DWORD), ('scheduling', wintypes.DWORD)]
        class Extended(ctypes.Structure):
            _fields_ = [('basic', Basic), ('io', ctypes.c_ulonglong * 6),
                        ('memory', ctypes.c_size_t * 4)]
        self.handle = self.kernel.CreateJobObjectW(None, self.name)
        if not self.handle:
            raise ctypes.WinError(ctypes.get_last_error())
        limits = Extended()
        limits.basic.flags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        if not self.kernel.SetInformationJobObject(self.handle, 9, ctypes.byref(limits), ctypes.sizeof(limits)):
            error = ctypes.get_last_error()
            self.kernel.CloseHandle(self.handle)
            raise ctypes.WinError(error)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        # Wait for owned descendants to die before any replacement is allowed.
        try:
            if not self.kernel.TerminateJobObject(self.handle, 1):
                raise ctypes.WinError(ctypes.get_last_error())
            accounting = (ctypes.c_ulonglong * 4)()
            counts = (wintypes.DWORD * 4)()
            class Accounting(ctypes.Structure):
                _fields_ = [('time', type(accounting)), ('counts', type(counts))]
            value = Accounting()
            end = time.monotonic() + 15
            while True:
                if not self.kernel.QueryInformationJobObject(self.handle, 1, ctypes.byref(value), ctypes.sizeof(value), None):
                    raise ctypes.WinError(ctypes.get_last_error())
                # PageFaultCount, TotalProcesses, ActiveProcesses, TerminatedProcesses
                if value.counts[2] == 0:
                    break
                if time.monotonic() >= end:
                    raise TimeoutError('Owned descendants did not stop; refusing a duplicate launch')
                time.sleep(0.05)
        finally:
            self.kernel.CloseHandle(self.handle)


def join_job(name):
    """Called in the child before any harness/model code can run."""
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.OpenJobObjectW.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR]
    kernel.OpenJobObjectW.restype = wintypes.HANDLE
    kernel.GetCurrentProcess.restype = wintypes.HANDLE
    kernel.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    kernel.AssignProcessToJobObject.restype = wintypes.BOOL
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    handle = kernel.OpenJobObjectW(0x1, False, name)
    if not handle:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        if not kernel.AssignProcessToJobObject(handle, kernel.GetCurrentProcess()):
            raise ctypes.WinError(ctypes.get_last_error())
    finally:
        # Only the guardian retains a handle. Its death therefore closes the job.
        kernel.CloseHandle(handle)


def guard(folder, command_for, *, validate, stopped, activity, maximum_runtime_hours=12,
          maximum_starts=3, stall_seconds=600, restart_delay=5, poll_seconds=2, absolute_deadline=None,
          completed=None):
    """Restart abrupt process loss only; a normal clinical/technical failure ends.

    command_for(job_name, completion_path, deadline) supplies an enrolled child.
    Its completion receipt distinguishes a normal incomplete result from a lost
    process. The same deadline and start allowance survive guardian relaunches.
    """
    folder = Path(folder)
    path = folder / 'guardian_status.json'
    folder.mkdir(parents=True, exist_ok=True)
    with exclusive_lock(folder/'guardian.lock'), keep_awake():
        state = read_json(path) or {'started_at': utc_now(), 'deadline': time.time()+maximum_runtime_hours*3600,
                                   'attempts': [], 'status': 'ready'}
        if absolute_deadline is not None:
            state['deadline'] = min(state['deadline'], absolute_deadline)
        try:
            validate()
            if stopped():
                state['status'] = 'stopped'; return 1
            if (completed and state['status'] in {'incomplete', 'guardian_failed', 'runtime_limit',
                                                 'supervisor_recovery_exhausted', 'stopped'}
                    and not (state['attempts'] and state['attempts'][-1].get('authorised_operational_pause'))):
                return 1
            if state['status'] == 'complete':
                if completed and not completed():
                    raise ValueError('Missing evidence for completed guardian')
                return 0
            if completed and state['attempts']:
                # A lost guardian may have left a receipt before recording its verdict.
                last = read_json(folder / f"child_{len(state['attempts']):02d}.json")
                if last is not None and (last['exit_code'] or last.get('error')):
                    state['status'] = 'incomplete'; return 1
                if completed():
                    state.update(status='complete', reconciled=True)
                    return 0
                if last is not None:
                    raise ValueError('Saved success receipt without verified completion')
            planned_pauses = sum(bool(a.get('authorised_operational_pause')) for a in state['attempts'])
            for number in range(len(state['attempts'])+1, maximum_starts+planned_pauses+1):
                validate()
                if stopped():
                    state['status'] = 'stopped'; return 1
                if time.time() >= state['deadline']:
                    state['status'] = 'runtime_limit'; return 1
                receipt = folder / f'child_{number:02d}.json'
                if receipt.exists():
                    raise ValueError('Guardian completion receipt already exists')
                record = {'attempt': number, 'started_at': utc_now()}
                state['attempts'].append(record)
                state.update(status='running', guardian_pid=os.getpid())
                write_json(path, state)
                with WindowsJob() as job, (folder/f'child_{number:02d}.log').open('w', encoding='utf-8', newline='\n') as log:
                    process = subprocess.Popen(command_for(job.name, receipt, state['deadline']),
                        stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                        creationflags=subprocess.CREATE_NO_WINDOW)
                    record['supervisor_pid'] = process.pid
                    launched = time.time()
                    while process.poll() is None:
                        state['updated_at'] = utc_now()
                        write_json(path, state)
                        stop = stopped()
                        if stop or time.time() >= state['deadline']:
                            state['status'] = 'stopped' if stop else 'runtime_limit'
                            break
                        if time.time() - max(launched, activity()) >= stall_seconds:
                            record['stalled'] = True
                            break
                        time.sleep(poll_seconds)
                # Job closure kills and drains the entire old tree first.
                process.wait(timeout=15)
                record.update(exit_code=process.returncode, finished_at=utc_now())
                finished = read_json(receipt)
                if stopped():
                    state['status'] = 'stopped'; return 1
                if state['status'] in {'stopped', 'runtime_limit'}:
                    return 1
                if finished is not None:
                    if finished['exit_code'] or finished.get('error'):
                        state.update(status='incomplete', error=finished.get('error'))
                        return finished['exit_code'] or 1
                    if completed and not completed():
                        raise ValueError('Success receipt without verified completion')
                    state['status'] = 'complete'
                    return 0
                if completed and completed():
                    state.update(status='complete', reconciled=True)
                    return 0
                record['lost_supervisor'] = True
                state['status'] = 'recovering_supervisor'
                write_json(path, state)
                until = min(time.time()+restart_delay, state['deadline'])
                while time.time() < until and not stopped():
                    time.sleep(max(0, min(poll_seconds, until-time.time())))
            state['status'] = 'supervisor_recovery_exhausted'
            return 1
        except Exception as exc:
            state.update(status='guardian_failed', error=str(exc))
            raise
        finally:
            state['updated_at'] = utc_now()
            write_json(path, state)


def fingerprint(paths):
    return {str(p.resolve()): hashlib.sha256(p.read_bytes()).hexdigest() for p in paths}


def run_guarded(config, args, dest, source=None, variant_prompt=None):
    """Maintained launch route after preflight; no service/task is installed."""
    from run_contract_guard import assert_live_allowed
    root = Path(__file__).resolve().parents[1]
    dest = Path(dest)
    folder = dest.parent/'.guardians'/dest.name
    spec_path = folder/'launch.json'
    spec = read_json(spec_path)
    if spec is None:
        files = [root/'harness.py', Path(config['_path'])]
        files += [p for part in ('runtime','prompts','schemas','comparison') for p in (root/part).rglob('*')
                  if p.is_file() and p.suffix in {'.py','.txt','.json'}]
        files += [Path(p) for p in (source,variant_prompt) if p]
        spec = {'config_path': config['_path'], 'destination': str(dest.resolve()),
                'source': str(source.resolve()) if source else None,
                'variant_prompt': str(variant_prompt.resolve()) if variant_prompt else None,
                'args': {k: str(v) if isinstance(v,Path) else v for k,v in vars(args).items()},
                'fingerprints': fingerprint(files)}
        folder.mkdir(parents=True, exist_ok=True)
        write_json(spec_path, spec)
    elif not args.resume:
        raise ValueError('Guardian already exists; inspect it and explicitly resume')
    if spec['destination'] != str(dest.resolve()) or spec['config_path'] != config['_path']:
        raise ValueError('Guardian launch identity changed')

    def validate():
        if fingerprint(Path(p) for p in spec['fingerprints']) != spec['fingerprints']:
            raise ValueError('Frozen overnight inputs/code changed; refusing automatic restart')
        assert_live_allowed(root, models=config['models'], run_name=dest.name)

    def command_for(job, receipt, deadline):
        return [sys.executable, '-u', str(Path(__file__).resolve()), '--child', str(spec_path),
                '--job', job, '--receipt', str(receipt), '--deadline', str(deadline)]

    def activity():
        from overnight import latest_activity
        return max((latest_activity(p, p/'run_manifest.json') for p in
                    [dest, *(dest.parent/(dest.name+f'_repeat{n}') for n in (2,3))]), default=0)

    policy = config.get('overnight', {})
    return guard(folder, command_for, validate=validate,
                 stopped=lambda: any((p/'STOP_REQUESTED').exists() for p in
                     [dest, *(dest.parent/(dest.name+f'_repeat{n}') for n in (2,3))]),
                 activity=activity, maximum_runtime_hours=policy.get('maximum_runtime_hours',12),
                 stall_seconds=policy.get('stall_seconds',600)+60)


def child(args):
    join_job(args.job)
    code = 1
    error = None
    try:
        spec = read_json(args.child)
        if fingerprint(Path(p) for p in spec['fingerprints']) != spec['fingerprints']:
            raise ValueError('Frozen overnight inputs/code changed')
        sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
        import harness
        config = harness.load_config(spec['config_path'])
        from call_pacing import configure
        configure(config)
        dest = Path(spec['destination'])
        manifest = read_json(dest/'run_manifest.json')
        source = Path(spec['source']) if spec['source'] else None
        count = len(manifest['case_ids']) if manifest else len(read_json(source)['cases'])
        harness.assert_live_allowed(harness.ROOT, models=config['models'], case_count=count, run_name=dest.name)
        values = argparse.Namespace(**spec['args'])
        values.resume = manifest is not None
        values.guardian_deadline = args.deadline
        # Do not discard partially frozen inputs from an interrupted initialisation.
        # That rare case remains explicit for review rather than being overwritten.
        if dest.exists() and not manifest:
            raise ValueError('Initialisation interrupted before manifest; retained for review')
        code = harness.run_overnight(config, values, dest, source,
                    Path(spec['variant_prompt']) if spec['variant_prompt'] else None)
    except Exception as exc:
        error = repr(exc)
    write_json(args.receipt, {'exit_code': code, 'error': error, 'finished_at': utc_now()})
    return code


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--child', type=Path, required=True)
    parser.add_argument('--job', required=True)
    parser.add_argument('--receipt', type=Path, required=True)
    parser.add_argument('--deadline', type=float, required=True)
    raise SystemExit(child(parser.parse_args()))
