"""Opt-in contextual length assessment after technical recovery, before repeats.

Clinical verdicts and original unadjusted scores are retained. Review failures
leave the workflow incomplete and resumable without regenerating consultations.
"""
from copy import deepcopy
import json
from pathlib import Path
import time

from codex_transport import CodexInvoker
from response_length_scoring import POLICY, apply_length_review, reply_digest
from quality_scoring import word_count
from run_storage import write_json, utc_now
import runner


def validate_policy(policy):
    if policy is None:
        return
    if set(policy) != {'enabled', 'policy', 'maximum_deduction'}:
        raise ValueError('Unsupported automatic length-review configuration')
    if type(policy['enabled']) is not bool or policy['policy'] != POLICY or policy['maximum_deduction'] != 3:
        raise ValueError('Use the agreed contextual three-point length policy')


def refresh_replay(run, result):
    replay=run/'calls'/result['arm']/result['case_id']/'replay.jsonl'
    if replay.exists():
        events=[json.loads(line) for line in replay.read_text(encoding='utf-8').splitlines()]
        for event in events:
            if event.get('phase')=='complete': event['quality']=result['quality']
        replay.write_text(''.join(json.dumps(e,ensure_ascii=False)+'\n' for e in events),encoding='utf-8',newline='\n')


def validate_response(value):
    if not isinstance(value,dict) or set(value)!={'turns'} or not isinstance(value['turns'],list):
        raise ValueError('Length response must contain only a turns array')
    decisions={'avoidable_excess','essential_care_exception','appropriate_brief','inadequately_brief','already_penalised'}
    for row in value['turns']:
        if not isinstance(row,dict) or set(row)!={'turn','decision','reason','existing_penalty'}:
            raise ValueError('Invalid length-review row fields')
        if type(row['turn']) is not int or row['turn']<1 or row['decision'] not in decisions:
            raise ValueError('Invalid length-review turn or decision')
        if not isinstance(row['reason'],str) or not row['reason'].strip():
            raise ValueError('Length decision needs a reason')
        if row['existing_penalty'] is not None and not isinstance(row['existing_penalty'],str):
            raise ValueError('Existing penalty must be text or null')


def review_run(package, run, config, *, invoker=None, deadline=None):
    policy=config.get('response_length_review')
    validate_policy(policy)
    if not policy or not policy['enabled']:
        return 0
    package,run=Path(package),Path(run)
    spec = run / 'inputs/comparison_spec.json'
    if spec.exists() and json.loads(spec.read_bytes()).get('score_policy'):
        raise ValueError('The comparison judge already grades length')
    manifest_path=run/'run_manifest.json'
    manifest=json.loads(manifest_path.read_text(encoding='utf-8'))
    snapshots={
        'response_length_prompt':package/'prompts/length_review.txt',
        'response_length_schema':package/'schemas/length_review.json',
        'response_length_scorer':package/'runtime/response_length_scoring.py',
        'automatic_length_runtime':package/'runtime/automatic_length_review.py',
    }
    for prefix,source in snapshots.items():
        destination=run/'inputs'/source.name
        if destination.exists() and destination.read_bytes()!=source.read_bytes():
            raise ValueError('Length-review input changed: '+source.name)
        destination.write_bytes(source.read_bytes())
        digest=runner.sha256_file(destination)
        if manifest.get(prefix+'_sha256',digest)!=digest:
            raise ValueError('Frozen length-review hash changed: '+source.name)
        manifest[prefix+'_snapshot']=str(destination.relative_to(run))
        manifest[prefix+'_sha256']=digest
    manifest['response_length_policy']=POLICY
    manifest['response_length_review_status']='running'
    write_json(manifest_path,manifest)
    prompt=run/manifest['response_length_prompt_snapshot']
    schema=run/manifest['response_length_schema_snapshot']
    if invoker is None:
        model=config['models']['judge']
        invoker=CodexInvoker(model['name'],model['reasoning'],config['timeouts']['judge'],0,
                            capacity_retries=config.get('recovery',{}).get('capacity_retries',3),worker_drafts=1)
    calls=0
    for path in sorted((run/'results').glob('*/*.json')):
        if (run/'STOP_REQUESTED').exists(): raise InterruptedError('Stopped before length review')
        if deadline is not None and time.time()>=deadline: raise TimeoutError('Length-review deadline reached')
        result=json.loads(path.read_text(encoding='utf-8'))
        if result.get('status')!='complete': raise ValueError('Recover incomplete conversations before length review')
        if result.get('response_length_review'):
            base=result['pre_length_quality']
            if apply_length_review(base,result['transcript'],result['response_length_review'])!=result['quality']:
                raise ValueError('Existing length review is stale')
            refresh_replay(run,result)
            continue
        texts=[m['text'] for m in result['transcript'] if m['role']=='alan']
        rows=[{'turn':i,'words':word_count(t),'reply_sha256':reply_digest(t),
               'decision':'within_target','reason':'Within the agreed 20-33 word target.'}
              for i,t in enumerate(texts,1)]
        selected=[r for r in rows if not 20<=r['words']<=33]
        rescore_calls=[]
        if selected:
            payload=json.dumps({'transcript':result['transcript'],'review_turns':selected,
                'authored_alan_reference':runner.authored_reference_for_review(run),
                'clinical_judgement':result['judgement'],'base_quality':result['quality'],
                'instruction':'Assess only listed out-of-band turns. Do not revise clinical judgements.'},ensure_ascii=False)
            folder=run/'calls'/result['arm']/result['case_id']/'length_review'
            success=None
            for attempt in range(1,4):
                call_dir=folder/f'attempt_{attempt}'
                last=call_dir/'last.txt'
                receipt=call_dir/'call_receipt.json'
                try:
                    if last.exists():
                        saved=json.loads((call_dir/'invocation.json').read_text(encoding='utf-8'))
                        if saved['user_message']!=payload: raise ValueError('Cached length input changed')
                        call=json.loads(receipt.read_text(encoding='utf-8')) if receipt.exists() else {
                            'reply':last.read_text(encoding='utf-8'),'recovered_from_saved_output':True,
                            'usage':None,'duration_ms':None}
                    else:
                        if call_dir.exists(): continue  # Preserve incomplete transport evidence.
                        call=invoker.new_session(prompt,payload,call_dir,output_schema=schema,ephemeral=True)
                        calls+=1
                        write_json(receipt,call)
                    parsed=json.loads(call['reply'])
                    validate_response(parsed)
                    answers=parsed['turns']
                    if len(answers)!=len(selected) or {r['turn'] for r in answers}!={r['turn'] for r in selected}:
                        raise ValueError('Length review did not cover the exact selected turns')
                    candidate=deepcopy(rows)
                    for answer in answers: candidate[answer['turn']-1].update(answer)
                    settings=config.get('models',{}).get('judge',{})
                    label=f"{settings.get('name','Configured judge')} {settings.get('reasoning','')}".strip()
                    review={'policy':POLICY,'reviewer':f"{label} contextual length reviewer",
                            'turns':candidate,'reviewed_at':utc_now()}
                    quality=apply_length_review(result['quality'],result['transcript'],review)
                    success=(review,quality)
                    break
                except (ValueError,runner.CodexError) as exc:
                    write_json(call_dir/'review_error.json',{'error':str(exc),'at':utc_now()})
                    if getattr(exc,'failure_kind',None) in {'quota','authentication'}:
                        manifest['response_length_review_status']='account_blocked'
                        manifest['response_length_review_error']={'failure_kind':exc.failure_kind,'error':str(exc)}
                        write_json(manifest_path,manifest)
                        raise
                finally:
                    completed=any('"type": "turn.completed"' in p.read_text(encoding='utf-8') or
                                  '"type":"turn.completed"' in p.read_text(encoding='utf-8')
                                  for p in call_dir.glob('events_attempt_*.jsonl'))
                    if completed:
                        rescore_calls.append({'call_dir':str(call_dir.relative_to(run)),
                                              'assessment':'contextual_response_length','prompt_sha256':runner.sha256_file(prompt)})
            if success is None: raise ValueError('Length review unresolved after three attempts: '+result['case_id'])
            review,quality=success
        else:
            review={'policy':POLICY,'reviewer':'Exact word-count check; all replies within target','turns':rows}
            quality=apply_length_review(result['quality'],result['transcript'],review)
        result['pre_length_quality']=deepcopy(result['quality'])
        result['response_length_review']=review
        result['quality']=quality
        result.setdefault('rescore_calls',[]).extend(rescore_calls)
        write_json(path,result)
        refresh_replay(run,result)
    summary=runner.build_summary(run)
    write_json(run/'summary.json',summary)
    runner.write_summary_markdown(run/'SUMMARY.md',summary)
    manifest['response_length_review_status']='complete'
    write_json(manifest_path,manifest)
    return calls
