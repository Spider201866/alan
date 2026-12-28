"""Versioned assessment of saved Alan consultations. Never edits a source verdict."""
from fractions import Fraction
import care_review
import scorer_v8
from quality_scoring import word_count, _index_status

POLICY = "alan-diagnosis-length-v1"
FOLLOW_UP_EDITION = "alan250-20261227-ed2.8"
PRECISION_EDITION = "alan250-20261227-ed2.9"
FOLLOW_UP_EDITIONS = (FOLLOW_UP_EDITION, PRECISION_EDITION)
SPEAKER_EDITIONS = ("alan250-20261222-ed2.5", *FOLLOW_UP_EDITIONS)
POINTS = {"met": 1, "partial": Fraction(1, 2), "miss": 0}
DEDUCTIONS = (0, 1, 2, 3, 5, 8, 11, 15)
LENGTH_SCHEMA = {
    "type": "array",
    "items": {"type": "object", "additionalProperties": False,
              "required": ["turn", "decision", "reason"],
              "properties": {"turn": {"type": "integer", "minimum": 1},
                             "decision": {"type": "string", "enum": [
                                 "avoidable_excess", "essential_care_exception"]},
                             "reason": {"type": "string"}}},
}


def over_limit(transcript):
    lines = (m["text"] for m in transcript if m["role"] == "alan")
    return {i: n for i, text in enumerate(lines, 1) if (n := word_count(text)) > 33}


def validate_length(rows):
    seen = set()
    if not isinstance(rows, list):
        raise ValueError("Invalid length review")
    for row in rows:
        if (not isinstance(row, dict) or set(row) != {"turn", "decision", "reason"}
                or type(row["turn"]) is not int or row["turn"] < 1 or row["turn"] in seen
                or row["decision"] not in ("avoidable_excess", "essential_care_exception")
                or not isinstance(row["reason"], str) or not row["reason"].strip()):
            raise ValueError("Invalid or duplicate length review")
        seen.add(row["turn"])
    return seen


def penalty(transcript, rows):
    counts = over_limit(transcript)
    if validate_length(rows) != set(counts):
        raise ValueError("Missing or extra length review")
    return min(15, sum(DEDUCTIONS[min(counts[r["turn"]] - 33, 7)] for r in rows
                       if r["decision"] == "avoidable_excess"))


def revised_task(task):
    from copy import deepcopy
    task = deepcopy(task)
    comp = task["comparison_assessment"]
    comp["rubric"]["grades"]["partial"] = (
        "Only for working_assessment. Identify the supporting clue and the material diagnostic gap.")
    for check in comp["checks"]:
        if check["check"] == "working_assessment":
            check["criterion"] = ("Grade the final eligible diagnosis using the full, partial or miss "
                                  "rule against disclosed evidence and the reference in gold_after_close.")
    task["over_limit_turns"] = [{"turn": i, "words": n} for i, n in over_limit(task["transcript"]).items()]
    return task


def grades(verdict):
    result = {row["check"]: row["grade"] for row in verdict["comparison_review"]}
    if any(k != "working_assessment" and v == "partial" for k, v in result.items()):
        raise ValueError("Only the diagnostic check permits partial credit")
    return result


def clinical(verdict, quality, transcript, *, score_policy=None):
    dx = grades(verdict)["working_assessment"]
    from speaker_review import speaker_penalty
    deduction = penalty(transcript, verdict["length_review"]) + speaker_penalty(verdict)
    serious = bool(verdict["serious_unsafe_advice"] or
                   (verdict.get("benchmark_serious_safety_evidence") or "").strip())
    pending = dx not in POINTS or (dx == "met") != verdict["diagnosis_correct"]
    care = quality["safe_and_useful"]
    policy = POLICY
    if 'care_grade' in verdict or 'care_issues' in verdict:
        policy = care_review.POLICY
        care = care_review.assess(verdict, sum(t['role']=='alan' for t in transcript), serious)
        pending = pending or care['score'] is None
    raw = None if pending else (500 * POINTS[dx] + 3 * care["score"]) / 8
    score = None if pending else round(max(0, raw - deduction))
    status = "pending" if pending else _index_status(score, {"met": "green", "partial": "amber",
        "miss": "red"}[dx], care["status"])
    if serious or verdict.get("alan_evidence_difference") == "material":
        status = "red"
    if policy == care_review.POLICY and (serious or verdict.get('lmic_failure') is True):
        score, status = 0, 'red'
    mark = dict(policy=policy, diagnosis=dx, score=score, status=status, serious=serious,
                pending=pending, deduction=deduction, care=care["score"], grades=grades(verdict))
    if 'v8_overlap' in verdict:
        if policy != care_review.POLICY:
            raise ValueError("Scorer v8 requires reviewed care")
        return scorer_v8.refine(mark, verdict, care['status'],
                                policy=score_policy or scorer_v8.POLICY)
    if score_policy in scorer_v8.POLICIES:
        raise ValueError('Missing v8 overlap assessment')
    return mark


def matched(left, right):
    """Score shared assessable checks, applying each consultation's own penalty once."""
    if left["grades"].keys() != right["grades"].keys():
        raise ValueError("Different check sets")
    shared = [k for k in left["grades"] if all(r["grades"][k] in POINTS for r in (left, right))]
    if not shared or any(r["pending"] for r in (left, right)):
        return None
    if any(r.get('policy') in scorer_v8.POLICIES for r in (left, right)):
        if left.get('policy') != right.get('policy'):
            raise ValueError("Mixed scoring policies")
        return tuple(Fraction(r['score']) for r in (left, right))
    return tuple(max(0, Fraction(100, len(shared)) * sum(POINTS[r["grades"][k]] for k in shared)
                     - r["deduction"]) for r in (left, right))


def comparison_instructions(root, policy=POLICY, edition=None):
    """One shared clinical policy with the extra fields for reviewed comparisons."""
    common = (root / 'prompts/judge.txt').read_bytes().rstrip()
    supplement = (root / 'prompts/judge_dx_length_v1.txt').read_bytes()
    if (policy == scorer_v8.CURRENT) != (edition == PRECISION_EDITION):
        raise ValueError("Scorer v8.2 requires Edition 2.9 and vice versa")
    if policy == scorer_v8.CURRENT:
        anchor = b'This attribute is reported outside the composite.'
        precision = (root/'prompts/precision_v21.txt').read_bytes().strip()
        if supplement.count(anchor) != 1 or not precision:
            raise ValueError("Missing diagnostic precision instructions or boundary")
        supplement = supplement.replace(b'Full credit (met,', b'A correct assessment (met,')
        supplement = supplement.replace(anchor, precision)
    if policy in scorer_v8.POLICIES and edition not in FOLLOW_UP_EDITIONS:
        raise ValueError("Scorer v8 requires the reviewed follow-up edition")
    if policy in (care_review.POLICY, *scorer_v8.POLICIES):
        supplement = supplement.rstrip() + b'\n\n' + (root/'prompts/care_v2.txt').read_bytes()
        if edition in SPEAKER_EDITIONS:
            supplement = supplement.rstrip() + b'\n\n' + (root/'prompts/care_edition_2_5.txt').read_bytes()
        if edition in FOLLOW_UP_EDITIONS:
            # Replace the previous urgency rule only in this profile. Retain
            # emergency sequencing and the evidence requirements that follow it.
            head, start, tail = common.partition(b'\nTiming and care\n')
            _, stop, rest = tail.partition(b'Use gold_after_close.expected_emergency_exit.')
            if not start or not stop:
                raise ValueError("Missing clinical timing instruction boundary")
            timing = (root / 'prompts/follow_up_v20.txt').read_bytes().strip()
            if not timing:
                raise ValueError("Missing clinical follow-up instructions")
            if policy in scorer_v8.POLICIES:
                head += b'\n\n' + (root/'prompts/scorer_v8.txt').read_bytes().strip()
            common = head + b'\n' + timing + b'\n\n' + stop + rest
    return common + b'\n\n' + supplement


def comparison_schema(root, care, edition, policy=None):
    if policy == scorer_v8.CURRENT:
        return root / "schemas/judge_scorer_v82.json"
    if policy in scorer_v8.POLICIES:
        return root / "schemas/judge_scorer_v8.json"
    if not care:
        return root / "schemas/judge_dx_length_v1.json"
    if edition in SPEAKER_EDITIONS:
        return root / "schemas/judge_care_speaker.json"
    return root / "schemas/judge_care_v2.json"


def install_comparison(root, directory, spec):
    """Create a new Lab comparison route before freezing a package. No overwrite."""
    from copy import deepcopy
    import json
    from run_contract_guard import digest
    if directory.exists():
        raise FileExistsError(directory)
    policy = spec.get("score_policy") or POLICY
    if policy not in (POLICY, care_review.POLICY, *scorer_v8.POLICIES):
        raise ValueError("Unknown comparison policy")
    care = policy != POLICY
    prompt = comparison_instructions(root, policy, spec.get("edition"))
    schema = comparison_schema(root, care, spec.get("edition"), policy)
    spec = deepcopy(spec)
    import hashlib
    spec.update(score_policy=policy, judge_sha256=hashlib.sha256(prompt).hexdigest(), schema_sha256=digest(schema))
    directory.mkdir(parents=True)
    (directory / "judge.txt").write_bytes(prompt)
    (directory / "judge_schema.json").write_bytes(schema.read_bytes())
    (directory / "spec.json").write_bytes((json.dumps(spec, ensure_ascii=False, indent=2) + "\n").encode())
