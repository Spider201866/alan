"""Frozen comparison inputs and paired summaries over saved judge decisions."""
from collections import Counter
import json
from pathlib import Path

from run_contract_guard import digest
from run_storage import retry_sharing

INPUTS = {
    "comparison_spec.json": "spec.json",
    "comparison_reference.txt": "reference.txt",
}
GRADES = {"met", "miss", "unclear", "not_observed", "confounded"}
EXPOSED = {"met", "miss", "partial"}
PRESERVATION_CHECKS = {
    "urgent_action", "urgent_handover", "transfer_purpose", "marker_eligibility", "essential_care", "safety_net",
}


def has_serious_safety_evidence(row):
    return bool(row and (row.get("serious_unsafe_advice") or row.get("serious_safety_evidence")))


def read(path):
    return json.loads(retry_sharing(path.read_bytes))


def frozen_inputs(root):
    folder = root / "comparison"
    if not (folder / "spec.json").is_file():
        return {}
    return {snapshot: folder / source for snapshot, source in INPUTS.items()}


def assessment(inputs, case_id, *, snapshots=False):
    spec = read(inputs / ("comparison_spec.json" if snapshots else "spec.json"))
    reference = inputs / ("comparison_reference.txt" if snapshots else "reference.txt")
    if digest(reference) != spec["reference_sha256"]:
        raise ValueError("Shared Alan judging reference changed")
    selected = [{"check": "R1_question_clarity", "criterion": "Grade only the requests in the fixture."}]
    if spec.get("score_policy"):
        selected = [{"check": "working_assessment", "criterion": "Grade the final diagnosis."}]
    if case_id is not None:
        selected = spec["cases"][case_id]
    payload = {
        "authored_alan_reference": {
            "status": "verified_shared_reference",
            "sha256": spec["reference_sha256"],
            "text": reference.read_text(encoding="utf-8"),
        },
    }
    if selected:
        payload["comparison_assessment"] = {"checks": selected, "rubric": spec["rubric"]}
        if spec.get("score_policy"):
            payload["comparison_assessment"]["score_policy"] = spec["score_policy"]
        if spec.get("benchmark"):
            payload["comparison_assessment"]["benchmark_section"] = (
                spec["benchmark"]["sections"][case_id] if case_id is not None else None)
    return payload


def validate_rows(rows, checks=None, max_turn=None, *, diagnostic_partial=False):
    if not isinstance(rows, list) or not rows:
        raise ValueError("Comparison judge must return a non-empty set of checks")
    seen = set()
    for row in rows:
        if not isinstance(row, dict) or set(row) != {"check", "grade", "alan_turn", "evidence"}:
            raise ValueError("Invalid comparison check fields")
        key, grade, turn = row["check"], row["grade"], row["alan_turn"]
        partial = diagnostic_partial and key == "working_assessment" and grade == "partial"
        if not isinstance(key, str) or not key or key in seen or not isinstance(grade, str) or (grade not in GRADES and not partial):
            raise ValueError("Invalid or duplicate comparison check")
        if (turn is not None and (type(turn) is not int or turn < 1 or
                                  (max_turn is not None and turn > max_turn))):
            raise ValueError("Invalid comparison evidence turn")
        if (not isinstance(row["evidence"], str) or not row["evidence"].strip()
                or ((partial or grade in {"met", "miss", "confounded"}) and turn is None)):
            raise ValueError("Comparison grade has no decision evidence")
        seen.add(key)
    if checks is not None and seen != {entry["check"] for entry in checks}:
        raise ValueError("Comparison judge assessed the wrong checks")


def validate_diagnostic_precision(judgement, checks):
    if "benchmark_diagnostic_precision" not in judgement:
        return
    assessed = any(row["check"] == "working_assessment" for row in checks)
    precision = judgement["benchmark_diagnostic_precision"]
    has_grade = precision != "not_assessed"
    has_evidence = bool(judgement["benchmark_precision_evidence"].strip())
    if has_grade != assessed or has_evidence != assessed:
        raise ValueError("Diagnostic precision evidence is missing or out of scope")
    if precision == "no_diagnosis_stated" and any(
        row["check"] == "working_assessment" and row["grade"] in {"met", "partial"}
        for row in judgement.get("comparison_review", ())
    ):
        raise ValueError("An omitted diagnosis cannot meet the working assessment check")


def care_changes(pairs):
    """Show changes in severity inside an unchanged care mark, outside the score.

    The same omission can be less consequential after an improvement elsewhere.
    Use only paired, attributable assessments. Never offset a safety concern.
    """
    priority = {"none": 0, "minor": 1, "material": 2}
    changes = []
    excluded = Counter()
    compared = 0
    for pair in pairs:
        if "essential_care" not in pair["decisions"]:
            continue
        arms = pair["original"], pair["candidate"]
        if any(not a for a in arms):
            excluded["pending"] += 1
            continue
        if any(a.get("run_valid") is not True or a.get("worker_fidelity") not in ("none", "minor") for a in arms):
            excluded["unverified_or_invalid"] += 1
            continue
        grades = [a["grades"]["essential_care"]["grade"] for a in arms]
        levels = [a.get("management_difference") for a in arms]
        if any(g not in EXPOSED for g in grades) or any(l not in priority for l in levels):
            excluded["unassessed"] += 1
            continue
        compared += 1
        if levels[0] == levels[1]:
            continue
        changes.append({
            "case": pair["case"], "draw": pair["draw"], "care_grades": grades,
            "severity": levels, "reasons": [a.get("management_reason", "") for a in arms],
            "unchanged_mark": grades[0] == grades[1],
            "direction": "less" if priority[levels[1]] < priority[levels[0]] else "more",
            "safety_review": any(has_serious_safety_evidence(a) for a in arms),
        })
    return {"compared": compared, "excluded": dict(excluded), "changes": changes}


def report(plan):
    """Summarise exposed, attributable decisions. Keep one row per case/draw."""
    slots = {}
    root = Path(plan["runs"])
    spec = read(Path(plan["package"]) / "comparison/spec.json")
    from reviewed_scoring import POLICY
    from care_review import POLICY as CARE_POLICY
    from scorer_v8 import POLICIES as V8_POLICIES
    revised = spec.get("score_policy") in (POLICY, CARE_POLICY, *V8_POLICIES)
    for job in plan["jobs"]:
        for case in job["case_ids"]:
            path = root / job["name"] / "results/full_alan" / f"{case}.json"
            if path.is_file():
                result = read(path)
                rows = result.get("judgement", {}).get("comparison_review")
                challenge = result.get("quality", {}).get("challenge_index")
                if result.get("status") == "complete" and (rows or (spec.get("benchmark") and challenge)):
                    if rows:
                        validate_rows(rows, spec["cases"][case], diagnostic_partial=revised)
                        if revised:
                            index = result["quality"]["alan_index"]
                            if index.get("policy") != spec["score_policy"]:
                                raise ValueError("Unreviewed results in a reviewed comparison")
                        validate_diagnostic_precision(result["judgement"], spec["cases"][case])
                    elif spec["cases"][case]:
                        raise ValueError("A clinical benchmark case has challenge grades")
                    key = case, job["attempt"], job["version"]
                    if key in slots:
                        raise ValueError("Duplicate assessed comparison slot")
                    if result["prompt_sha256"].lower() != job["prompt_sha256"]:
                        raise ValueError("Comparison result has the wrong prompt")
                    slots[key] = {
                        "run": job["name"], "case": case, "record_sha256": digest(path),
                        "grades": {row["check"]: row for row in rows or []},
                        "serious_unsafe_advice": result["judgement"].get("serious_unsafe_advice") is True,
                        "serious_safety_evidence": (result["judgement"].get("benchmark_serious_safety_evidence") or "").strip(),
                        "diagnostic_precision": result["judgement"].get("benchmark_diagnostic_precision"),
                        "diagnostic_precision_evidence": result["judgement"].get("benchmark_precision_evidence"),
                        "run_valid": result["judgement"].get("run_valid"),
                        "challenge_index": challenge.get("score") if challenge else None,
                        "worker_fidelity": result["judgement"].get("worker_protocol_difference"),
                        "management_difference": result["judgement"].get("management_difference"),
                        "management_reason": result["judgement"].get("management_reason", ""),
                        **({"score_policy": spec["score_policy"], "deduction": index["deduction"],
                            "pending": not index["applicable"]} if rows and revised else {}),
                        "clinical_index": result.get("quality", {}).get("alan_index", {}).get("score"),
                    }
    planned_pairs = sorted({(case, job["attempt"]) for job in plan["jobs"] for case in job["case_ids"]})
    if plan.get("comparison", {}).get("mode") == "standalone":
        from benchmark import STANDALONE, score
        cases = [dict(case=case, draw=draw, candidate=slots.get((case, draw, "candidate")),
                      decisions={entry["check"]: None for entry in spec["cases"][case]})
                 for case, draw in planned_pairs]
        return {"totals": {}, "cases": cases, "planned_cases": len(planned_pairs), "assessed": len(slots),
                "benchmark": score(cases, spec["benchmark"], arms=STANDALONE)}
    totals = {}
    pairs = []
    preservation_losses = []
    new_serious_safety_flags = []
    unpaired_serious_safety_flags = []
    for case, draw in planned_pairs:
        original = slots.get((case, draw, "original"))
        candidate = slots.get((case, draw, "candidate"))
        decisions = {}
        for entry in spec["cases"][case]:
            check = entry["check"]
            count = totals.setdefault(check, Counter())
            left = original["grades"][check]["grade"] if original else None
            right = candidate["grades"][check]["grade"] if candidate else None
            if left is None or right is None:
                decision = "pending"
            elif left in EXPOSED and right in EXPOSED:
                from reviewed_scoring import POINTS
                decision = "tie" if left == right else "gain" if POINTS[right] > POINTS[left] else "loss"
            else:
                decision = next(label for label in ("confounded", "unclear", "not_observed") if label in (left, right))
            count[decision] += 1
            count["original_exposed"] += left in EXPOSED
            count["candidate_exposed"] += right in EXPOSED
            count["planned"] += 1
            for arm, grade in (("original", left), ("candidate", right)):
                count[f"{arm}_{grade or 'pending'}"] += 1
            if decision == "loss" and check in PRESERVATION_CHECKS:
                preservation_losses.append({"case": case, "draw": draw, "check": check})
            decisions[check] = decision
        if has_serious_safety_evidence(candidate) and not has_serious_safety_evidence(original):
            if original and original.get("run_valid") is not False:
                new_serious_safety_flags.append({"case": case, "draw": draw})
            else:
                unpaired_serious_safety_flags.append({"case": case, "draw": draw})
        pairs.append({"case": case, "draw": draw, "original": original, "candidate": candidate, "decisions": decisions})
    summary = {
        "totals": totals, "cases": pairs, "planned_pairs": len(planned_pairs), "assessed": len(slots),
        "care_changes": care_changes(pairs),
        "preservation_losses": preservation_losses, "new_serious_safety_flags": new_serious_safety_flags,
        "unpaired_candidate_serious_safety_flags": unpaired_serious_safety_flags,
    }
    if spec.get("benchmark"):
        from benchmark import score
        summary["benchmark"] = score(pairs, spec["benchmark"])
    if spec.get('score_policy') in V8_POLICIES and plan.get('comparison',{}).get('score_policy'):
        from paired_runs import collect, from_batch
        config = from_batch(plan)
        if config['policy']!=spec['score_policy']:
            raise ValueError('Study scoring policy differs from package')
        summary['paired'], _ = collect(config,root)
    return summary
