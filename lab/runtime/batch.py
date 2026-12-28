"""Frozen multi-job execution with one guardian, stop control and deadline.

Only maintained harness.py overnight runs consultations. Preserved results are
read in place. No transcript, completed result or clinical verdict is replaced.
"""
from __future__ import annotations
import argparse
import hashlib
import math
import os
from pathlib import Path
import subprocess
import sys
import time
import uuid
from overnight import exclusive_lock, keep_awake, latest_activity
from overnight_guardian import WindowsJob, guard, join_job
from run_storage import utc_now, write_json, read_json as read, retry_sharing

PACKAGE=Path(__file__).resolve().parents[1]

def digest(path):return hashlib.sha256(retry_sharing(Path(path).read_bytes)).hexdigest()

def slot(job,cid):return f"{job['test']}:{job['attempt']}:{job['version']}:{cid}"

def validate(plan_path,*,live=True,package=None):
    from run_contract_guard import assert_live_allowed,check_worker
    package = PACKAGE if package is None else package
    from variant_input import read_variant
    from release_config import load_config
    plan_path=Path(plan_path).resolve();plan=read(plan_path)
    if digest(plan_path)!=plan_path.with_suffix('.sha256').read_text().strip():raise ValueError('Batch plan changed')
    if plan.get('format')!='alan-batch-v1' or Path(plan['package']).resolve()!=package:raise ValueError('Wrong batch package')
    if executable := plan.get('codex_executable'):
        from codex_transport import resolve_codex
        selected = resolve_codex()
        if (not selected or Path(selected).resolve() != Path(executable['path']).resolve()
                or digest(selected) != executable['sha256']):
            raise ValueError('Resolved Codex CLI differs from the frozen batch executable')
    if live:
        from run_contract_guard import find_contract, live_scope
        contract_path=find_contract(package)
        if contract_path:
            scope=live_scope(contract_path, package)
            if (scope.get('remaining_consultations')!=plan['new_consultations'] or scope.get('total_consultations')!=plan['total_consultations']
                    or scope.get('preserved_consultations')!=len(plan['preserved']) or scope.get('plan_sha256')!=digest(plan_path)):
                raise ValueError('Batch totals or identity exceed the explicit recovery scope')
            if plan.get('comparison'):
                deadline = scope.get('absolute_deadline_epoch')
                if type(deadline) not in (int, float) or not 0 < deadline < float('inf'):
                    raise ValueError('Authorised comparison requires a fixed absolute deadline')
                plan['deadline_epoch'] = deadline
    if len({j['name'] for j in plan['jobs']})!=len(plan['jobs']):raise ValueError('Duplicate batch job')
    if sum(len(j['case_ids']) for j in plan['jobs'])!=plan['new_consultations']:raise ValueError('Wrong new consultation count')
    all_slots=[slot(j,c) for j in plan['jobs'] for c in j['case_ids']]+[r['slot'] for r in plan['preserved']]
    if len(all_slots)!=plan['total_consultations'] or len(set(all_slots))!=len(all_slots):raise ValueError('Duplicate or missing comparison slot')
    if plan.get('comparison'):
        from matched_comparison import read as read_comparison
        spec = read_comparison(package / 'comparison/spec.json')
        if plan["comparison"].get("score_policy") != spec.get("score_policy"):
            raise ValueError("Lab plan and scoring policy differ")
        if spec.get("score_policy"):
            if not plan.get("call_cap") or not plan.get("codex_executable", {}).get("sha256"):
                raise ValueError("Reviewed Lab comparisons require a call cap and executable pin")
            if "study_draw" in plan and (type(plan["study_draw"]) is not int or plan["study_draw"] < 1):
                raise ValueError("Invalid study draw")
        from benchmark import ARMS, STANDALONE
        mode = plan['comparison'].get('mode', 'paired')
        if mode not in ('paired', 'standalone'):
            raise ValueError('Unsupported benchmark comparison mode')
        if mode == 'standalone' and (plan['comparison']['draws'] != 1 or 'benchmark' not in spec or plan['preserved']):
            raise ValueError('Standalone benchmark requires one new draw of every case')
        arms = STANDALONE if mode == 'standalone' else ARMS
        interruption = plan['comparison'].get('exercise_recovery_after_job')
        if interruption is not None and (
            spec.get('benchmark', {}).get('purpose') != 'rehearsal'
            or len(plan['jobs']) < 2 or interruption != plan['jobs'][0]['name']
        ):
            raise ValueError('Recovery rehearsal must target the first complete block of a rehearsal')
        expected = {(case, draw, arm) for case in spec['cases']
                    for draw in range(1, plan['comparison']['draws'] + 1)
                    for arm in arms}
        actual = {(case, job['attempt'], job['version']) for job in plan['jobs'] for case in job['case_ids']}
        if len(all_slots) != len(actual) or actual != expected:
            raise ValueError('Benchmark requires every case, planned draw and configured version')
        original = {}
        if plan.get('call_cap'):
            if plan_path != package.parent/'PLAN.json' or not plan.get('codex_executable'):
                raise ValueError('Capped Lab job requires its own frozen package and CLI')
            from response_contracts import check_comparison
            grade = package / 'comparison/judge_schema.json'
            # Validate every planned block before even the first live probe.
            check_comparison(package, grade, [case for job in plan['jobs'] for case in read(job['case_bank'])['cases']])
        for job in plan['jobs']:
            for case in read(job['case_bank'])['cases']:
                previous = original.setdefault(case['Case'], case)
                if previous != case:
                    raise ValueError('Matched cases have different inputs')
    for path,sha in {**plan['frozen_files'],**plan['protected_files']}.items():
        if digest(path)!=sha:raise ValueError('Frozen input or preserved evidence changed: '+path)
    for row in plan['preserved']:
        result=read(row['path'])
        if digest(row['path'])!=row['sha256'] or result.get('status')!='complete':raise ValueError('Preserved result is not intact')
    for job in plan['jobs']:
        config=load_config(job['config']);check_worker(package,models=config['models'])
        if Path(config['_runs']) != Path(plan['runs']).resolve():raise ValueError('Run directory changed')
        if config['models']!=plan['models'] or config['call_spacing_seconds']!=5:raise ValueError('Role or pacing drift')
        if config['concurrency']!=1 or config.get('followup_repeats',{}).get('enabled') or config.get('complete_passes',{}).get('enabled'):raise ValueError('Unapproved clinical repeats')
        cases=read(job['case_bank'])['cases']
        if [c['Case'] for c in cases]!=job['case_ids'] or len(set(job['case_ids']))!=len(cases):raise ValueError('Case order changed')
        data,_=read_variant(package/'variants/manifest.json',job['variant'])
        if hashlib.sha256(data).hexdigest()!=job['prompt_sha256']:raise ValueError('Wrong prompt variant')
        if live:assert_live_allowed(package,models=config['models'],case_count=len(cases),run_name=job['name'])
    return plan

def stopped(plan,folder):
    from run_contract_guard import find_contract, live_scope
    package = Path(plan['package'])
    if any((p/'STOP_REQUESTED').exists() for p in (folder, package, Path(plan['runs']))):return True
    if any((Path(plan['runs'])/j['name']/'STOP_REQUESTED').exists() for j in plan['jobs']):return True
    path=find_contract(package)
    if path:
        if (path.parent/'STOP_REQUESTED').exists():return True
        scope=live_scope(path, package)
        if not scope.get('authorised') or scope.get('batch_id')!=plan['batch_id']:return True
    return False

def command(job,*,resume=False):
    values=[sys.executable,'-X','utf8','-u',str(PACKAGE/'harness.py'),'--config',job['config'],'overnight','--name',job['name']]
    return values+(['--resume'] if resume else ['--case-bank',job['case_bank'],'--variant-manifest',str(PACKAGE/'variants/manifest.json'),'--variant-id',job['variant']])

def assessment_complete(result,case,comparison=False):
    from runner import behaviour_case
    if comparison:
        if behaviour_case(case):
            return result.get('status') == 'complete' and bool(result.get('quality', {}).get('challenge_index'))
        return (result.get('status') == 'complete' and bool(result.get('separate_worker_audit'))
                and bool(result.get('judgement', {}).get('comparison_review')))
    return result.get('status')=='complete' and bool(result.get('response_length_review')) and (behaviour_case(case) or bool(result.get('separate_worker_audit')))

def retain_completed(plan,job,state):
    retained=state.setdefault('completed_hashes',{})
    for path,sha in retained.items():
        if digest(path)!=sha:raise ValueError('A completed assessed result changed: '+path)
    run=Path(plan['runs'])/job['name']
    cases={c['Case']:c for c in read(job['case_bank'])['cases']}
    for cid,case in cases.items():
        path=run/f'results/full_alan/{cid}.json'
        if path.exists() and assessment_complete(read(path),case,bool(plan.get('comparison'))):retained[str(path)]=digest(path)

def job_counts(plan,job):
    run=Path(plan['runs'])/job['name'];complete=0;assessed=0
    cases={c['Case']:c for c in read(job['case_bank'])['cases']}
    for cid in job['case_ids']:
        result=read(run/f'results/full_alan/{cid}.json',{})
        if result.get('status')=='complete':
            if result['prompt_sha256'].lower()!=job['prompt_sha256']:raise ValueError('Recorded prompt differs')
            complete+=1;assessed+=bool(assessment_complete(result,cases[cid],bool(plan.get('comparison'))))
        elif plan.get('comparison'):
            checkpoint = read(run / 'calls/full_alan' / cid / 'dialogue.json', {})
            complete += checkpoint.get('dialogue', {}).get('status') == 'dialogue_complete'
    failures=read(run/'failures.json',[]) or []
    failed={f['case_id'] for f in failures if not (read(run/f"results/full_alan/{f['case_id']}.json",{}).get('status')=='complete')}
    return complete,assessed,len(failed)

def _block_counts(plan, job, state, cache):
    # Only memoise sealed results. Keep this process-local and recompute at every boundary.
    if (cache is None or state['status'] != 'running'
            or state['jobs'].get(job['name'], {}).get('status') != 'complete'):
        return job_counts(plan, job)
    run = Path(plan['runs']) / job['name']
    files = [Path(job['case_bank']), run/'failures.json', run/'run_manifest.json']
    files.extend(run/'results/full_alan'/f'{cid}.json' for cid in job['case_ids'])
    def stamp(path):
        try:
            st = path.stat()
            return st.st_mtime_ns, st.st_size, st.st_ino
        except FileNotFoundError:
            return None
    identity = tuple(stamp(f) for f in files)
    previous = cache.get(job['name'])
    if previous and previous[0] == identity:
        return previous[1]
    counts = job_counts(plan, job)
    if counts == (len(job['case_ids']), len(job['case_ids']), 0):
        cache[job['name']] = (identity, counts)
    return counts


def publish(plan,folder,state,cache=None):
    if plan.get('comparison'):
        rows = []
    else:
        rows=[dict(run=plan['preserved_run'],test='T1',version='original · preserved',attempt=1,completed=len(plan['preserved']),total=len(plan['preserved']),status='preserved unchanged; separate zero-deduction length check',available=True)]
    for job in plan['jobs']:
        complete,assessed,failed=_block_counts(plan,job,state,cache);run=Path(plan['runs'])/job['name']
        status=state.get('jobs',{}).get(job['name'],{}).get('status','queued')
        if status=='running':status='consultations' if (run/'run_manifest.json').exists() else 'role preflight'
        supervisor = read(run / 'overnight_status.json', {})
        if status == 'consultations' and supervisor.get('status') == 'waiting_to_recover':
            status = 'recovering'
        elif complete==len(job['case_ids']) and assessed<complete and status == 'consultations':
            status='final assessments'
        rows.append(dict(run=job['name'],test=job['test'],version=job['version'],attempt=job['attempt'],completed=complete,total=len(job['case_ids']),assessed=assessed,failed=failed,status=status,available=(run/'run_manifest.json').exists()))
    state.update(updated_at=utc_now(),rows=rows,completed_consultations=sum(r['completed'] for r in rows),total_consultations=plan['total_consultations'],new_consultations=plan['new_consultations'],preserved_consultations=len(plan['preserved']))
    write_json(folder/'BATCH_STATUS.json',state)
    batch={k:state.get(k) for k in ['status','updated_at','completed_consultations','total_consultations','active_run','error','rows']}
    batch.update(batch_id=plan['batch_id'],preserved_consultations=len(plan['preserved']),new_consultations=plan['new_consultations'],title='Five repair comparisons · nine preserved + 191 consultations',note='Nine original results are preserved byte-for-byte. One failed baseline case and 190 untouched consultations use the same Alan, worker, judge, cases and variants. Invalid worker replies get at most two private format corrections; valid replies are unchanged. Every correction and recovery remains recorded. Scores are provisional until assessments finish.')
    if plan.get('comparison'):
        batch.update(title=plan['comparison']['title'], note='',
                     assessed_consultations=sum(row['assessed'] for row in rows),
                     recovering_jobs=sum(row['status'] == 'recovering' for row in rows))
        finished = state.get('status') in {'complete', 'incomplete', 'stopped', 'runtime_limit', 'blocked'}
        if finished or plan["comparison"].get("score_policy"):
            from matched_comparison import report
            comparison_report = report(plan)
            if 'paired' in comparison_report:
                batch['paired'] = comparison_report['paired']
            if plan["comparison"].get("score_policy"):
                from lab_review import publish_lab
                publish_lab(plan, folder, batch, state, comparison_report)
        if finished:
            write_json(folder / 'COMPARISON_RESULTS.json', comparison_report)
            state['report_sha256'] = digest(folder / 'COMPARISON_RESULTS.json')
            write_json(folder/'BATCH_STATUS.json',state)
            batch['outcomes'] = comparison_report['totals']
            if 'benchmark' in comparison_report:
                batch['benchmark'] = comparison_report['benchmark']
    if plan.get('comparison'):
        # Publish once, away from reviewer-owned notes. Bind each link to the case snapshot.
        progress = Path(plan['runs'])/'progress'
        token = hashlib.sha256(str(folder.resolve()).encode()).hexdigest()
        try:
            write_json(progress/f'{token}.json', batch)
            for row in rows:
                if not row.get('available'):
                    continue
                name = row['run']
                link = progress/'runs'/f'{name}.json'
                manifest = read(Path(plan['runs'])/name/'run_manifest.json', {})
                if not manifest.get('cases_sha256'):
                    continue
                binding = {'progress':token, 'source_cases_sha256':manifest['cases_sha256']}
                if read(link) != binding:
                    write_json(link, binding)
        except OSError as exc:
            state['viewer_warning'] = str(exc)
        return
    names = [j['name'] for j in plan['jobs']]
    if plan.get('preserved_run'):
        names.insert(0, plan['preserved_run'])
    for name in names:
        manifest=read(Path(plan['runs'])/name/'run_manifest.json',{})
        if not manifest:continue
        path=Path(plan['runs'])/'reviews'/f'{name}.json'
        note=read(path) or dict(source_cases_sha256=manifest['cases_sha256'],cases={},overview={},reviewer='Maintained batch progress; no manual comparison verdict')
        if note['source_cases_sha256']!=manifest['cases_sha256']:raise ValueError('Review annotation refers to different cases')
        note['overview'].update(title=batch['title'],batch_progress=batch)
        try:write_json(path,note)
        except OSError as exc:state['viewer_warning']=str(exc)

def close_scope(path, original, status):
    """Only the owner may close the unchanged approval it launched under."""
    contract = read(path)
    if original.get('authorised') is True and contract['live_runs'] == original:
        contract['live_runs'].update(authorised=False, scope_closed_at=utc_now(),
                                     completion_status=status,
                                     reason='The authorised evaluation ended. Preserve all evidence.')
        write_json(path, contract)


def verified_complete(plan, folder):
    state = read(folder/'BATCH_STATUS.json', {})
    if state.get('status') != 'complete':
        return False
    paths = {str(Path(plan['runs'])/j['name']/'results/full_alan'/f'{cid}.json')
             for j in plan['jobs'] for cid in j['case_ids']}
    hashes = state.get('completed_hashes', {})
    if (state.get('deadline') != plan['deadline_epoch']
            or state.get('completed_consultations') != plan['total_consultations']
            or set(hashes) != paths or any(digest(p) != hashes[p] for p in paths)):
        raise ValueError('Completion ledger differs from the planned results')
    for job in plan['jobs']:
        n = len(job['case_ids'])
        if job_counts(plan, job) != (n, n, 0):
            raise ValueError('Completion requires every assessment')
    if plan.get('comparison'):
        report = read(folder/'COMPARISON_RESULTS.json')
        if report is None or not state.get('report_sha256'):  # interrupted during final publication
            return False
        if digest(folder/'COMPARISON_RESULTS.json') != state['report_sha256']:
            raise ValueError('Comparison report changed')
        if report.get('assessed') != plan['new_consultations']:
            raise ValueError('Comparison coverage mismatch')
    return True

def run_batch(plan_path):
    plan=validate(plan_path);folder=Path(plan_path).resolve().parent
    state=read(folder/'BATCH_STATUS.json') or dict(status='starting',started_at=utc_now(),deadline=plan['deadline_epoch'],jobs={})
    if state['status'] in ('blocked','stopped','runtime_limit','incomplete'):
        raise ValueError('Terminal batch cannot be retried automatically')
    if state['deadline']!=plan['deadline_epoch']:raise ValueError('Batch deadline changed')
    for path,sha in state.get('completed_hashes',{}).items():
        if digest(path)!=sha:raise ValueError('Completed result changed before batch resume')
    # A recovered controller and each failed block get a new preflight namespace.
    use_probes = bool(plan.get("call_cap") and plan.get("comparison") and plan.get("codex_executable"))
    from lab_preflight import block_session, study_identity
    session = block_session(plan, folder, (folder/'BATCH_STATUS.json').exists()) if use_probes else None
    scope = study_identity(plan) if use_probes else None
    shared = session if scope and session == scope[:32] else ""
    state.update(status='running',pid=os.getpid());state.pop('finished_at',None)
    prior_error = state.pop('error', None)
    if prior_error:
        state.setdefault('prior_errors', []).append(prior_error)
    poll_cache = {}
    with exclusive_lock(folder/'batch.lock'),keep_awake():
        try:
            for job in plan['jobs']:
                validate(plan_path)
                if stopped(plan,folder):state['status']='stopped';break
                if time.time()>=state['deadline']:state['status']='runtime_limit';break
                complete,assessed,_=job_counts(plan,job)
                if assessed==len(job['case_ids']):
                    retain_completed(plan,job,state)
                    state['jobs'].setdefault(job['name'],{})['status']='complete';continue
                run=Path(plan['runs'])/job['name'];manifest=read(run/'run_manifest.json')
                if run.exists() and not manifest:raise ValueError('Interrupted run initialisation retained for review: '+job['name'])
                record=state['jobs'].setdefault(job['name'],{'attempts':[]})
                if record.get('status')=='incomplete':continue  # exhausted cases are not silently re-budgeted
                state['active_run']=job['name'];record['status']='running'
                for assessment_attempt in range(len(record['attempts'])+1,4):
                    if stopped(plan,folder):
                        state['status']='stopped';break
                    if time.time()>=state['deadline']:
                        state['status']='runtime_limit';break
                    record['attempts'].append(dict(started_at=utc_now(),resume=bool(manifest)))
                    # Charge the attempt before starting its process, even on sudden loss.
                    write_json(folder/'BATCH_STATUS.json',state)
                    logpath=folder/'logs'/f"{job['name']}.{assessment_attempt}.log";logpath.parent.mkdir(exist_ok=True)
                    with WindowsJob() as owned,logpath.open('a',encoding='utf-8') as log:
                        child=subprocess.Popen([sys.executable,'-u',str(Path(__file__).resolve()),'--job-child',str(plan_path),'--job',owned.name,'--name',job['name'],*(['--resume'] if manifest else [])],
                            **({'env':dict(os.environ, ALAN_LAB_SESSION=session, ALAN_LAB_SHARED_PROBES=shared)} if session else {}), stdin=subprocess.DEVNULL,stdout=log,stderr=subprocess.STDOUT,creationflags=subprocess.CREATE_NO_WINDOW)
                        record['entry_pid']=child.pid
                        while child.poll() is None:
                            publish(plan,folder,state,poll_cache)
                            stop = stopped(plan,folder)
                            if stop or time.time()>=state['deadline']:
                                state['status']='stopped' if stop else 'runtime_limit';break
                            time.sleep(3)
                    child.wait(timeout=20);record['attempts'][-1].update(exit_code=child.returncode,finished_at=utc_now())
                    manifest=read(run/'run_manifest.json');complete,assessed,_=job_counts(plan,job)
                    if state['status']!='running':break
                    if session and (child.returncode or assessment_attempt > 1 or manifest and manifest.get('resumed_at')):
                        if shared:
                            write_json(folder.parent/'preflight-sessions'/shared/'retired.json', {"at": time.time()})
                            shared = ""
                        session = uuid.uuid4().hex
                    if assessed==len(job['case_ids']):record['status']='complete';break
                    failures=read(run/'failures.json',[]) or []
                    if manifest and manifest.get('response_length_review_status')=='account_blocked':raise RuntimeError('Account problem during length assessment; batch stopped: '+job['name'])
                    if not manifest or any(f.get('failure_kind') in ['quota','authentication'] for f in failures):raise RuntimeError('Route/account or initialisation failure; batch stopped: '+job['name'])
                    if complete==len(job['case_ids']) and assessment_attempt<3:
                        # Resume assessments only; completed dialogue cannot be regenerated.
                        continue
                    allowed={'worker_contract','timeout','connection','capacity','service'}
                    if failures and all(f.get('failure_kind') in allowed for f in failures):record['status']='incomplete';break
                    raise RuntimeError('Unclassified incomplete job retained for review: '+job['name'])
                else:record['status']='incomplete'
                if state['status']!='running':break
                retain_completed(plan,job,state)
                publish(plan,folder,state)
                if (plan.get('comparison', {}).get('exercise_recovery_after_job') == job['name']
                        and record['status'] == 'complete'
                        and not state.get('rehearsal_interruption')):
                    state['rehearsal_interruption'] = {'after_job': job['name'], 'at': utc_now(),
                                                     'retained_results': len(state['completed_hashes'])}
                    state['active_run'] = None
                    publish(plan, folder, state)
                    # Leave the owned supervisor without a completion receipt.
                    # The guardian recovers with the same deadline and hashes.
                    os._exit(75)
            else:state['status']='complete' if all(job_counts(plan,j)[1]==len(j['case_ids']) for j in plan['jobs']) else 'incomplete'
        except Exception as exc:
            state.update(status='blocked',error=str(exc));raise
        finally:
            state['finished_at']=utc_now()
            if plan.get('call_cap') and (folder/'call-ledger').exists():
                from lab_usage import ledger_usage
                state['usage'] = ledger_usage(folder, plan['codex_executable']['sha256'])
                write_json(folder/'call-usage.json', state['usage'])
            publish(plan,folder,state)
    return 0 if state['status']=='complete' else 1

def run_guarded_batch(plan_path,*,resume=False,package=None):
    from run_contract_guard import find_contract
    package = PACKAGE if package is None else package
    plan_path=Path(plan_path).resolve();plan=validate(plan_path,package=package);folder=plan_path.parent
    if (folder/'BATCH_STATUS.json').exists() and not resume:raise ValueError('Batch ledger exists; use explicit resume without resetting it')
    def command_for(job,receipt,deadline):
        return [sys.executable,'-u',str(package/'runtime/batch.py'),'--batch-child',str(plan_path),'--job',job,'--receipt',str(receipt)]
    deadline = plan['deadline_epoch']
    hours = max(24, math.ceil((deadline - time.time()) / 3600))
    with exclusive_lock(folder/'owner.lock'):
        path = find_contract(package)
        original = read(path)['live_runs'] if path else {}
        status = 'blocked'
        try:
            code = guard(folder/'guardian', command_for, validate=lambda:validate(plan_path,package=package),
                         stopped=lambda:stopped(plan,folder), completed=lambda:verified_complete(plan,folder),
                         activity=lambda:latest_activity(folder,folder/'BATCH_STATUS.json'),
                         maximum_runtime_hours=hours, absolute_deadline=deadline)
            status = read(folder/'guardian/guardian_status.json', {}).get('status', 'blocked')
            return code
        finally:
            if path and original.get('batch_id') == plan['batch_id'] and 'study_sha256' not in original:
                close_scope(path, original, status)

if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--batch-child',type=Path);parser.add_argument('--job-child',type=Path);parser.add_argument('--job',required=True);parser.add_argument('--receipt',type=Path);parser.add_argument('--name');parser.add_argument('--resume',action='store_true');args=parser.parse_args()
    join_job(args.job)
    if args.job_child:
        plan=validate(args.job_child);job=next(j for j in plan['jobs'] if j['name']==args.name)
        raise SystemExit(subprocess.call(command(job,resume=args.resume),cwd=PACKAGE))
    code=1;error=None
    try:code=run_batch(args.batch_child)
    except Exception as exc:error=repr(exc)
    write_json(args.receipt,dict(exit_code=code,error=error,finished_at=utc_now()))
    raise SystemExit(code)
