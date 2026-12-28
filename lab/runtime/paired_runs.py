"""Bind the comparison to two actual prompt hashes and preserved run snapshots."""
from collections import defaultdict
from hashlib import sha256
import json
from pathlib import Path
import re

from paired_summary import summarise
from scorer_v8 import POLICIES

ROUTE = ('model', 'reasoning_effort', 'model_transport', 'worker_model',
         'worker_reasoning_effort', 'worker_transport', 'judge_model',
         'judge_reasoning_effort', 'judge_transport', 'worker_prompt_sha256')
SETTINGS = (*ROUTE, 'worker_schema_sha256', 'judge_prompt_sha256', 'judge_schema_sha256',
            'clinical_score_policy', 'source_case_bank_sha256', 'runtime_code_sha256',
            'extra_input_sha256', 'role_message_format')


def fingerprint(obj):
    return sha256(json.dumps(obj, sort_keys=True).encode()).hexdigest()


def read(path, pin=None):
    raw = path.read_bytes()
    if pin and sha256(raw).hexdigest() != pin.lower():
        raise ValueError('Changed comparison input '+path.name)
    return json.loads(raw)


def identities(config):
    versions = config['versions']
    prompts = [v['sha256'].lower() for v in versions]
    labels = [v['label'] for v in versions]
    if len(versions)!=2 or not all(re.fullmatch('[a-f0-9]{64}',p) for p in prompts):
        raise ValueError('Two actual prompt SHA-256 hashes required')
    if config['policy'] not in POLICIES:
        raise ValueError('Unknown paired scoring policy')
    return labels,prompts


def overlay(config, base):
    """Optional frozen rescore. Never fall back to the older mark for a missing row."""
    if 'ledger' not in config:
        return None
    ref = config['ledger']
    if not re.fullmatch('[a-f0-9]{64}',ref['sha256']):
        raise ValueError('Missing rescore pin')
    data = read(base/ref['path'],ref['sha256'])
    if data['policy']!=config['policy']:
        raise ValueError('Wrong rescore policy')
    rows = {r['sha256']:r for r in data['results']}
    if len(rows)!=len(data['results']):
        raise ValueError('Repeated rescore record')
    return rows


def collect(config, base):
    labels,prompts = identities(config)
    ledger = overlay(config,base)
    slots, observed = defaultdict(dict), set()
    names, paths, settings, indexes = {}, set(), set(), {}
    for job in config['runs']:
        folder = (base/job['path']).resolve()
        name = folder.name
        if name in names or folder in paths or not re.fullmatch(r'[-_.a-zA-Z0-9]+',name):
            raise ValueError('Duplicate or invalid paired run')
        paths.add(folder)
        draw = job['draw']
        if type(draw) is not int or draw<1:
            raise ValueError('Invalid draw number')
        if (folder/'INVALID_RUN.md').exists():
            raise ValueError('Invalid comparison run '+name)
        if config.get('in_progress') and not (folder/'run_manifest.json').exists():
            continue
        manifest = read(folder/'run_manifest.json', job.get('manifest_sha256'))
        prompt = manifest['alan_prompt_sha256'].lower()
        side = prompts.index(prompt)
        if job.get('side',side)!=side:
            raise ValueError('Unexpected prompt in '+name)
        snapshot = (folder/manifest['alan_prompt_snapshot']).resolve()
        if snapshot.parent != folder/'inputs' or sha256(snapshot.read_bytes()).hexdigest()!=prompt:
            raise ValueError('Unexpected prompt snapshot')
        names[name] = dict(side=side,draw=draw)
        if not all(manifest.get(k) for k in SETTINGS):
            raise ValueError('Incomplete comparison settings')
        settings.add(fingerprint({k:manifest[k] for k in SETTINGS}))
        if len(settings)>1 or (ledger is None and manifest['clinical_score_policy']!=config['policy']):
            raise ValueError('Different evaluation settings or scorer')
        bank = read(folder/'inputs/pilot_cases.json',manifest['cases_sha256'])
        if manifest['case_ids'] != [c['Case'] for c in bank['cases']]:
            raise ValueError('Unexpected case order or coverage')
        if 'case_ids' in job and job['case_ids']!=manifest['case_ids']:
            raise ValueError('Case selection differs from paired plan')
        for case in bank['cases']:
            cid = case['Case']
            if not re.fullmatch('[A-Z]+-[A-Z0-9]+',cid):
                raise ValueError('Invalid case identifier')
            key = cid,draw
            if side in slots[key]:
                raise ValueError('Duplicate prompt, case and draw')
            setup = fingerprint([bank.get('edition'),sorted(settings),
                                 {k:v for k,v in case.items() if k!='pilot_sequence'}])
            slot = dict(run=name,setup=setup,score=None,protected=False,status='unpaired')
            slots[key][side] = slot
            path = folder/'results/full_alan'/(cid+'.json')
            if not path.exists():
                continue
            data = path.read_bytes()
            result = json.loads(data)
            if result['status']!='complete':
                continue
            stamp = sha256(data).hexdigest()
            if (stamp in observed or result['case_id']!=cid or result['arm']!='full_alan'
                    or result['prompt_sha256'].lower()!=prompt
                    or result['opening']!=case['First Line for Alan']
                    or result['transcript'][0]['text']!=result['opening']
                    or any(result[k]!=manifest[k] for k in ROUTE)):
                raise ValueError('Unmatched case, route, prompt or opening for '+cid)
            observed.add(stamp)
            verdict = result['judgement']
            challenge = 'challenge_index' in result['quality']
            index = result['quality']['challenge_index' if challenge else 'alan_index']
            if ledger is not None:
                row = ledger[stamp]
                if (row['case']!=cid or row['attempt']!=draw or row['opening']!=result['opening']
                        or str(row['version'])!=str(config['versions'][side]['version'])
                        or row['original']!=index['score']):
                    raise ValueError('Incorrect rescore mapping')
                index = row['index']
                indexes[name,cid] = index
            if not challenge and index['policy']!=config['policy']:
                raise ValueError('Mixed recorded scoring policies')
            valid = (verdict.get('run_valid') is True and index.get('applicable') is True
                     and verdict.get('worker_protocol_difference')!='material')
            slot.update(score=index['score'] if valid else None, sha256=stamp,
                        status=index['status'] if valid else 'unassessable',
                        protected=bool(index.get('critical_failure') or verdict.get('serious_unsafe_advice') or verdict.get('lmic_failure')
                                       or (verdict.get('benchmark_serious_safety_evidence') or '').strip()))
    if ledger is not None and observed!=set(ledger):
        raise ValueError('Rescore coverage does not match these saved runs')
    draws = []
    for (cid,draw), pair in sorted(slots.items()):
        if len({s['setup'] for s in pair.values()})!=1:
            raise ValueError('Different cases or openings for '+cid)
        scores = [pair.get(i,{}).get('score') for i in range(2)]
        draws.append(dict(case=cid,draw=draw,scores=scores if None not in scores else None,
                         setup=next(iter(pair.values()))['setup'],
                         protected=any(s['protected'] for s in pair.values()),
                         arms=[pair.get(i) for i in range(2)]))
    summary = summarise(draws,labels,prompts,config['policy'])
    summary.update(runs=names, overlay=ledger is not None)
    return summary,indexes


def from_batch(plan):
    """Use the same calculation for ordinary, labelled two-arm harness plans."""
    meta = plan['comparison']
    labels = meta.get('labels',['Original','Candidate'])
    if not isinstance(labels,list) or len(labels)!=2:
        raise ValueError('Expected two version labels')
    hashes = []
    for arm in ('original','candidate'):
        prompt, = {j['prompt_sha256'] for j in plan['jobs'] if j['version']==arm}
        hashes.append(prompt)
    return dict(policy=meta['score_policy'],in_progress=True,
                versions=[dict(label=s,sha256=h) for s,h in zip(labels,hashes)],
                runs=[dict(path=j['name'],draw=plan.get('study_draw',j['attempt']),
                           case_ids=j['case_ids'],side=('original','candidate').index(j['version']))
                      for j in plan['jobs']])


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('study', type=Path, help='Local pair manifest')
    parser.add_argument('report', type=Path, help='New report path. Existing files are protected.')
    args = parser.parse_args()
    summary, _ = collect(read(args.study),args.study.resolve().parent)
    with args.report.open('x', encoding='utf8', newline='\n') as target:
        json.dump(summary,target,indent=2,ensure_ascii=False,allow_nan=False)
        target.write('\n')
    print(summary['matched'],'matched cases.',len(summary['excluded']),'excluded pairs.')
