"""The examiner assigns meaning. Deduct once for the full exchange."""
POINTS = {"sound": 0, "slip": 2, "repeated": 10, "material": 20}


def speaker_penalty(verdict):
    if "speaker_grade" not in verdict and "speaker_evidence" not in verdict:
        return 0  # Historical schemas.
    grade = verdict.get("speaker_grade")
    evidence = verdict.get("speaker_evidence")
    if not isinstance(grade, str) or grade not in POINTS or not isinstance(evidence, str) or not evidence.strip():
        raise ValueError("Missing or invalid speaker judgement")
    return POINTS[grade]
