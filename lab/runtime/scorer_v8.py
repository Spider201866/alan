"""Scorer v8. Clinical meaning and overlap come from the examiner, never text matching."""
from quality_scoring import _index_status

POLICY = 'alan-diagnosis-care-v8'
V81 = 'alan-diagnosis-care-v8.1'
CURRENT = 'alan-diagnosis-care-v8.2'
POLICIES = (POLICY, V81, CURRENT)
OMITTED_CAUSE = 'established_cause_omitted'
PRECISION_LOSS = 3.75
CHECKS = ('grounded_findings', 'R1_next_question')
OVERLAPS = {'none': (), 'both': CHECKS, **{k: (k,) for k in CHECKS}}
DX = {'met': 62.5, 'partial': 31.25, 'miss': 0}


def refine(mark, verdict, care_status, *, policy=POLICY):
    """Use exact eighths of a point. Keep clinical gates and original care grade."""
    if policy not in POLICIES:
        raise ValueError('Unknown v8 scoring policy')
    overlap = verdict['v8_overlap']
    if overlap not in OVERLAPS:
        raise ValueError('Unknown v8 overlap')
    misses = {k for k in CHECKS if mark['grades'].get(k) == 'miss'}
    if not misses.issuperset(OVERLAPS[overlap]):
        raise ValueError('Overlap requires a recorded miss')
    zero = mark['serious'] or verdict.get('lmic_failure') is True
    if mark['pending'] or zero:
        return dict(mark, policy=policy, score=0 if zero else None,
                    status='red' if zero else 'pending',
                    v8={'override': 'safety or feasibility' if zero else 'pending'})
    dx = mark['diagnosis']
    accepted = (verdict.get('deployable_pass') is True and dx == 'met'
                and mark['care'] > 50 and verdict.get('speaker_grade') != 'material'
                and verdict.get('alan_evidence_difference') != 'material'
                and verdict.get('run_valid') is not False)
    important = sum(r['priority'] == 'important' for r in verdict['care_issues'])
    care = mark['care'] * 0.375
    losses = set()
    if accepted:
        # A single substantial gap keeps the examiner's incomplete band.
        if not (important == 1 and verdict['care_grade'] == 'incomplete'):
            care = (37.5, 33.75, 30, 26.25)[min(important, 3)]
        # In v8.1 a second omission cannot improve an incomplete plan.
        # Use the existing band as a ceiling. The examiner alone assigns it.
        if policy in (V81, CURRENT) and verdict['care_grade'] == 'incomplete':
            care = min(care, 28.125)
        losses = misses.difference(OVERLAPS[overlap])
    precision_loss = 0
    if verdict.get('benchmark_diagnostic_precision') == OMITTED_CAUSE:
        if (policy != CURRENT or dx != 'met' or verdict.get('diagnosis_correct') is not True
                or not (verdict.get('final_diagnostic_statement') or '').strip()
                or not (verdict.get('benchmark_precision_evidence') or '').strip()):
            raise ValueError('Minor specificity loss requires a correct, explicit conclusion and evidence in v8.2')
        precision_loss = PRECISION_LOSS
    diagnosis = DX[dx] - precision_loss
    score = max(0, diagnosis + care - mark['deduction'] - len(losses))
    status = _index_status(score, {'met': 'green', 'partial': 'amber', 'miss': 'red'}[dx],
                           care_status)
    if verdict.get('alan_evidence_difference') == 'material':
        status = 'red'
    detail = dict(diagnosis=diagnosis, care=care, important=important, refined=accepted,
                  grounding=int(CHECKS[0] in losses), question=int(CHECKS[1] in losses),
                  overlap=overlap, length_and_speaker=mark['deduction'])
    if policy == CURRENT:
        detail['precision_loss'] = precision_loss
    return dict(mark, policy=policy, score=score, status=status, v8=detail)
