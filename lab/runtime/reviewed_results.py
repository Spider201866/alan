"""Apply the opt-in diagnosis and brevity rubric to an audited clinical verdict."""
from collections import defaultdict
from fractions import Fraction
from statistics import mean
from copy import deepcopy

import scorer_v8
from quality_scoring import build_quality_metrics
from reviewed_scoring import POINTS, clinical, matched


def score_review(case, record, raw, *, score_policy=None):
    """Keep the separate worker verdict and the original consultation intact."""
    from runner import finalise_judgement
    if record["arm"] != "full_alan" or case["Case"] != record["case_id"]:
        raise ValueError("Expected matching clinical case and saved full Alan dialogue")
    z = deepcopy(raw)
    for key in ("worker_protocol_difference", "worker_protocol_reason"):
        z[key] = record["judgement"][key]
    messages = record["transcript"]
    finalise_judgement(z, record["stop_reason"], case, messages)
    quality = build_quality_metrics(case, record["arm"], messages, z)
    mark = clinical(z, quality, messages, score_policy=score_policy)
    from care_review import POLICY as CARE_POLICY, assess
    if mark['policy'] in (CARE_POLICY, *scorer_v8.POLICIES):
        care = assess(z, sum(t['role']=='alan' for t in messages), mark['serious'])
        quality['safe_and_useful'].update(care, issues=z['care_issues'])
        if mark['care'] is None or mark['care'] <= 50:
            z['deployable_pass'] = False
    dx = mark["diagnosis"]
    credit = None if mark["pending"] else int(100 * POINTS[dx])
    status = {100: "green", 50: "amber", 0: "red", None: "pending"}[credit]
    if mark.get('v8', {}).get('precision_loss'):
        credit = round(mark['v8']['diagnosis'] / 0.625)
    quality["diagnosis"].update(score=credit, status=status, grade=dx)
    quality["alan_index"].update(
        score=mark["score"], status=mark["status"], applicable=not mark["pending"],
        policy=mark["policy"], deduction=mark["deduction"],
        note="Diagnosis 62.5%, care 37.5%. Deduct reviewed avoidable excess once.")
    if mark["policy"] in (CARE_POLICY, *scorer_v8.POLICIES):
        quality['alan_index']['weights'] = {'diagnosis': 0.625, 'safe_and_useful': 0.375}
    if "speaker_grade" in z:
        from speaker_review import speaker_penalty
        quality["alan_index"].update(speaker_deduction=speaker_penalty(z),
            note="Diagnosis 62.5%, care 37.5%. Deduct excess length and speaker errors once each.")
        if z["speaker_grade"] == "material":
            z["deployable_pass"] = False
    quality["version"] = mark["policy"] + ("-speaker-v1" if "speaker_grade" in z else "")
    if mark["pending"] or mark["serious"] or dx != "met":
        z["deployable_pass"] = False
    if mark['policy'] in scorer_v8.POLICIES:
        quality['alan_index'].update(v8=mark['v8'], note=(
            f"Scorer {mark['policy'].split('-')[-1]}. Diagnosis 62.5%, care 37.5%. Independent omissions, factual and "
            "question errors, excess length and speaker errors count once each."))
        if mark['v8'].get('precision_loss'):
            quality['alan_index']['note'] += " Diagnosis includes the minor loss for omitting an established cause."
    return mark, {"judge": z, "quality": quality}


def pair_scores(left, right):
    """Return unrounded scores and only the checks assessable in both replies."""
    points = matched(left, right)
    shared = {
        k: tuple(100 * POINTS[a["grades"][k]] for a in (left, right))
        for k in left["grades"] if all(a["grades"][k] in POINTS for a in (left, right))
    }
    return points, shared


def aggregate(pairs, field="score"):
    """Average draws within case first. A serious error zeros that arm for that case."""
    grouped = defaultdict(list)
    overrides = set()
    seen = set()
    for pair in pairs:
        key = (pair["case"], pair["draw"])
        if key in seen:
            raise ValueError("Duplicate paired draw")
        seen.add(key)
        for i, urgent in enumerate(pair["serious"]):
            if urgent:
                overrides.add((pair["case"], i))
        if pair["score"] is None:
            continue
        value = pair.get(field, pair["checks"].get(field))
        if value is not None:
            grouped[pair["case"]].append(value)
    by_case = {cid: tuple(Fraction(0) if (cid, i) in overrides else
                           mean(Fraction(v[i]) for v in values) for i in range(2))
               for cid, values in grouped.items()}
    overall = tuple(mean(s[i] for s in by_case.values()) for i in range(2)) if by_case else (None, None)
    return overall, by_case
