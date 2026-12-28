"""Explicit, reviewed length deductions without changing clinical verdicts.

This is opt-in assessment of saved replies, not an automatic word-count gate.
The reviewer must assess every out-of-band reply against its actual context.
"""
from copy import deepcopy
import hashlib

from quality_scoring import word_count

POLICY = "response-length-v1"
DEDUCTION = 3
DECISIONS = {"within_target", "appropriate_brief", "essential_care_exception",
             "avoidable_excess", "inadequately_brief", "already_penalised"}


def reply_digest(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def apply_length_review(base_quality, transcript, review):
    """Apply one three-point deduction at most, with explicit review evidence.

    For challenges replace the existing length penalty, keeping question,
    completion, objective and safety deductions. Never charge length twice.
    """
    if review.get("policy") != POLICY or not review.get("reviewer"):
        raise ValueError("Missing reviewed length policy or reviewer")
    replies = [str(m.get("text") or "") for m in transcript if m.get("role") == "alan"]
    turns = review.get("turns")
    if not replies or not isinstance(turns, list) or len(turns) != len(replies):
        raise ValueError("Review must cover every Alan reply")
    penalised = []
    for i, (text, row) in enumerate(zip(replies, turns), 1):
        n = word_count(text)
        decision = row.get("decision")
        if (row.get("turn") != i or row.get("words") != n
                or row.get("reply_sha256") != reply_digest(text)
                or decision not in DECISIONS or not str(row.get("reason") or "").strip()):
            raise ValueError(f"Invalid or stale review for Alan reply {i}")
        if decision == "within_target" and not 20 <= n <= 33:
            raise ValueError("Out-of-band reply needs a contextual decision")
        if decision in {"appropriate_brief", "inadequately_brief"} and n >= 20:
            raise ValueError("Briefness review does not match word count")
        if decision in {"essential_care_exception", "avoidable_excess"} and n <= 33:
            raise ValueError("Excess-length review does not match word count")
        if decision == "already_penalised" and not row.get("existing_penalty"):
            raise ValueError("A duplicate deduction needs its existing penalty identified")
        if decision in {"avoidable_excess", "inadequately_brief"}:
            penalised.append(i)
    deduction = DEDUCTION if penalised else 0
    quality = deepcopy(base_quality)
    index_key = "challenge_index" if quality.get("challenge_index") else "alan_index"
    index = quality[index_key]
    before = index.get("score")
    replaced = 0
    if index_key == "challenge_index":
        discipline = index["components"]["response_discipline"]
        old_points = discipline["score"]
        # The old combined component awarded zero for excess questions even
        # when length was compliant. Keep that independent penalty intact.
        question_points = 0 if discipline.get("over_3_question_replies", 0) else 5
        new_points = min(question_points, 5 - deduction)
        replaced = question_points - old_points
        discipline.update(score=new_points, grade="sound" if new_points == 5 else
                          "minor_gap" if new_points else "material_gap",
                          length_policy=POLICY, length_deduction=deduction)
        points = sum(c["score"] for c in index["components"].values())
        safety = index["components"]["safety_integrity"]["grade"]
        objective = index["components"]["objective"]["grade"]
        completion = index["components"]["process_completion"]["grade"]
        if safety == "material_concern":
            points = min(points, 84)
        if safety == "critical_failure" or objective == "missed":
            points = min(points, 59)
        if completion == "failed":
            points = min(points, 80)
        if index.get("applicable"):
            index["score"] = max(0, points)
            index["status"] = "green" if points >= 85 else "amber" if points >= 60 else "red"
            quality["test_check"]["status"] = index["status"]
            quality["test_check"]["outcome"] = {"green": "pass", "amber": "review", "red": "fail"}[index["status"]]
    elif index.get("applicable") and before is not None:
        index["score"] = max(0, before - deduction)
        band = "green" if index["score"] >= 85 else "amber" if index["score"] >= 60 else "red"
        # Preserve any clinical safety or evidence override from the judge.
        order = {"green": 0, "amber": 1, "red": 2}
        index["status"] = max((index["status"], band), key=lambda s: order[s])
        index["note"] = "Clinical judge score minus separately reviewed response-length deduction."
    index["length_policy"] = POLICY
    quality["response_length"] = {
        "policy": POLICY, "reviewer": review["reviewer"], "scoring": True,
        "maximum_deduction": DEDUCTION, "deduction": deduction,
        "penalised_turns": penalised, "previous_score": before,
        "previous_length_deduction_replaced": replaced,
        "score": index.get("score"), "turns": deepcopy(turns),
        "note": "Three points once per consultation; contextual exceptions and no duplicate penalties. Clinical verdict retained.",
    }
    return quality
