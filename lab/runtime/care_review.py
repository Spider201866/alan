"""Versioned care bands. Only the examiner assigns clinical meaning and priority."""
POLICY = 'alan-diagnosis-care-v2'
CREDIT = {'complete': 100, 'small_gap': 90, 'incomplete': 75,
          'major_gap': 50, 'inadequate': 25, 'dangerous': 0, 'unassessable': None}
DECISIONS = ('essential_care', 'urgent_action', 'R6_plan_timing', 'safety_net',
             'transfer_purpose', 'urgent_handover')
PRIORITIES = ('essential', 'important', 'desirable')


def validate_issues(verdict, max_turn=None):
    grade = verdict.get('care_grade')
    issues = verdict.get('care_issues')
    if not isinstance(grade, str) or grade not in CREDIT or not isinstance(issues, list):
        raise ValueError('Invalid care assessment')
    allowed = {r['check'] for r in verdict['comparison_review']}.intersection(DECISIONS)
    seen = set()
    for item in issues:
        if not isinstance(item, dict) or set(item) != {'check','priority','alan_turn','action','consequence'}:
            raise ValueError('Invalid care issue fields')
        key = item['check']
        if not isinstance(key, str) or key not in allowed:
            raise ValueError('Unknown care decision')
        turn = item['alan_turn']
        if (type(turn) is not int or turn < 1 or (max_turn is not None and turn > max_turn)
                or item['priority'] not in PRIORITIES or any(
                    not isinstance(item[k], str) or not item[k].strip() for k in ('action','consequence'))):
            raise ValueError('Invalid care issue evidence')
        # A heading may cover several omissions. A change of priority alone
        # cannot make the same evidence at the same turn a distinct issue.
        identity = (key, turn, item['action'].strip(), item['consequence'].strip())
        if identity in seen:
            raise ValueError('Duplicate care issue')
        seen.add(identity)


def assess(verdict, max_turn, serious):
    """One holistic grade. Never subtract component penalties or promote a disputed result."""
    validate_issues(verdict, max_turn)
    grade = verdict['care_grade']
    # Keep every issue in the original record. Only the strongest priority
    # per check matters for consistency with the examiner's single grade.
    issues = {}
    for item in verdict['care_issues']:
        key = item['check']
        issues[key] = min(issues.get(key, 'desirable'), item['priority'], key=PRIORITIES.index)
    priorities = set(issues.values()) - {'desirable'}
    clinical = {v['check']:v['grade'] for v in verdict['comparison_review']}
    conflicts = []
    if serious or verdict.get('lmic_failure') is True:
        return dict(tier='unsafe_or_unworkable', score=0, status='red', conflicts=[])
    if grade != 'unassessable':
        if (grade == 'complete') != (not priorities):
            conflicts.append('care grade and required omissions disagree')
        if ('essential' in priorities) != (grade in ('major_gap','inadequate','dangerous')):
            conflicts.append('care grade and essential omissions disagree')
        if grade == 'complete' and (verdict.get('management_difference') in ('minor','material')
                or verdict.get('urgency_difference','none') not in ('none','unassessable')):
            conflicts.append('full credit conflicts with a recorded management or timing difference')
        if grade in ('small_gap','incomplete') and (verdict.get('management_difference') == 'material'
                or verdict.get('urgency_difference','').startswith('material_')):
            conflicts.append('material care difference without an essential gap')
        if clinical.get('essential_care') in ('met','miss') and (
                (clinical['essential_care'] == 'miss') != (issues.get('essential_care') == 'essential')):
            conflicts.append('essential care check and attribution disagree')
        if any(clinical.get(k)=='miss' and v=='desirable' for k,v in issues.items()):
            conflicts.append('optional advice cannot fail a care check')
    score = None if conflicts else CREDIT[grade]
    status = 'pending' if score is None else 'red' if score <= 25 else 'green' if score==100 else 'amber'
    return dict(tier=grade, score=score, status=status, conflicts=conflicts)
