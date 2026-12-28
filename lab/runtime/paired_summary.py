"""Equal-case research comparison, separate from clinical marks and benchmark gates."""
from collections import defaultdict
from math import copysign, isfinite
from statistics import fmean, median, variance

METHOD = 'paired-variability-v1'
REPEATS = 'paired-influence-v1'


def _direction(value):
    return (value > 1e-10) - (value < -1e-10)


def _case(draws):
    scores = list(zip(*(d['scores'] for d in draws)))
    left, right = map(fmean, scores)
    delta = right - left
    noise = None
    weight = 1.
    if any(d['protected'] for d in draws):
        reason = 'protected'
    elif len(draws) == 1:
        reason = 'insufficient repeats'
    else:
        a, b = scores
        noise = (variance(a) + variance(b)) / len(draws)
        if max(a) > min(b) and max(b) > min(a):
            reason = 'crossing'
            weight = delta**2 / (delta**2 + noise)
        else:
            reason = 'no reversal'
    return dict(actual=[left, right], raw=delta, weight=weight, variance=noise,
                repeat_only=delta*weight, reason=reason, draws=draws)


def summarise(draws, labels, prompts, policy):
    """One exact setup per case. Different opening forms require separate comparisons."""
    if any(len(pair) != 2 or any(not isinstance(x,str) or not x.strip() for x in pair)
           or pair[0].strip().casefold() == pair[1].strip().casefold() for pair in (labels, prompts)):
        raise ValueError('Two distinct named prompts required')
    if not policy:
        raise ValueError('Missing paired scoring policy')
    grouped = defaultdict(list)
    excluded, protected, setups, seen = [], set(), {}, set()
    for d in draws:
        cid, draw = d['case'], d['draw']
        if not cid or type(draw) is not int or draw < 1 or (cid, draw) in seen:
            raise ValueError('Invalid or duplicate paired draw')
        seen.add((cid, draw))
        if type(d['protected']) is not bool:
            raise ValueError('Missing protection status')
        if d['protected']:
            protected.add(cid)
        if d['scores'] is None:
            excluded.append(d)
            continue
        if not d['setup'] or setups.setdefault(cid,d['setup']) != d['setup']:
            raise ValueError('Changed setup or opening for '+cid)
        if len(d['scores']) != 2 or any(type(v) not in (int,float) or not isfinite(v)
                                      or not 0 <= v <= 100 for v in d['scores']):
            raise ValueError('Invalid comparison score')
        grouped[cid].append(d)
    cases = {}
    for cid, rows in sorted(grouped.items()):
        rows.sort(key=lambda d:d['draw'])
        if [d['draw'] for d in rows] != list(range(1,len(rows)+1)):
            # Never substitute a later success for a missing earlier attempt.
            end = next(i for i,d in enumerate(rows) if d['draw'] != i+1)
            excluded.extend(dict(d,reason='missing earlier pair') for d in rows[end:])
            rows = rows[:end]
        if rows:
            cases[cid] = _case(rows)
            if cid in protected:
                case = cases[cid]
                case.update(reason='protected', weight=1., repeat_only=case['raw'])
    result = dict(method=METHOD, repeat_policy=REPEATS, labels=labels, prompts=prompts,
                  policy=policy, cases=cases, matched=len(cases), excluded=excluded,
                  protected=sorted(protected), review=[], actual=None, adjusted=None,
                  wins=[0,0], ties=0, first_pass=None)
    if not cases:
        return result
    items = list(cases.values())
    gaps = [abs(c['raw']) for c in items if c['raw']]
    limit = 2*median(gaps) if len(items)>=5 and len(gaps)>=3 else None
    first = [fmean(c['draws'][0]['scores'][i] for c in items) for i in range(2)]
    actual = [fmean(c['actual'][i] for c in items) for i in range(2)]
    raw = fmean(c["raw"] for c in items)
    for cid,c in cases.items():
        change = c['repeat_only']
        if limit is not None and c['reason'] in ('insufficient repeats','crossing'):
            change = copysign(min(limit,abs(change)),change)
        c['effect'] = change
        direction = _direction(c['raw'])
        if direction:
            result['wins'][int(direction>0)] += 1
        else:
            result['ties'] += 1
        # Predeclare on the first pass. A repeat cannot trigger another round.
        a,b = c['draws'][0]['scores']
        total = (first[1]-first[0])*len(items)
        reasons = []
        if len(items)>1 and _direction(total) != _direction(total-(b-a)):
            reasons.append('changes first-pass winner')
        if abs(b-a)>=25:
            reasons.append('first-pass gap of at least 25 points')
        if cid in protected:
            reasons.append('safety or feasibility review')
        c['without_case'] = (raw*len(items)-c['raw'])/(len(items)-1) if len(items)>1 else None
        if reasons:
            result['review'].append(dict(case=cid, reasons=reasons, observed=len(c['draws']),
                additional_pairs=max(0,3-len(c['draws'])) if cid not in protected else 0))
    # Do not offer a replacement for a technical failure or an invalid pair.
    blocked = {d['case'] for d in excluded}
    for request in result['review']:
        if request['case'] in blocked:
            request.update(additional_pairs=0, blocked=True)
    gap = fmean(c['effect'] for c in items)
    mid = fmean(actual)
    result.update(first_pass=first, actual=actual, raw=raw, limit=limit, change=gap,
                  repeat_only=fmean(c['repeat_only'] for c in items),
                  adjusted=[mid-gap/2,mid+gap/2])
    return result
