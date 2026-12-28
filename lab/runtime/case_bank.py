"""Read the public Excel case bank without any experiment-folder dependency."""
from __future__ import annotations
import copy
import json
from collections import Counter
from pathlib import Path
import runner
ROOT = Path(__file__).resolve().parent.parent


def load_explicit_cases(path):
    """Validate a deliberately selected JSON bank, including non-250 sets."""
    payload = json.loads(Path(path).read_text(encoding='utf-8'))
    cases = payload.get('cases')
    if not isinstance(cases, list) or not cases:
        raise ValueError('Explicit bank must contain a non-empty case list')
    if any(not isinstance(c, dict) or not isinstance(c.get('Case'), str) or not c['Case'].strip()
           for c in cases):
        raise ValueError('Explicit bank contains an invalid case ID')
    if len({c['Case'] for c in cases}) != len(cases):
        raise ValueError('Explicit bank must contain unique case IDs')
    if 'case_count' in payload and (type(payload['case_count']) is not int or payload['case_count'] != len(cases)):
        raise ValueError('Explicit bank case_count does not match its records')
    for case in cases:
        if case.get('domain') not in {'Eye', 'ENT', 'Skin', 'Other'}:
            raise ValueError(f'{case["Case"]}: invalid domain')
        for field in ('Diagnosis', 'Management', 'Urgency', 'First Line for Alan'):
            if not isinstance(case.get(field), str) or not case[field].strip():
                raise ValueError(f'{case["Case"]}: missing {field}')
    return cases


def load_cases(workbook_path=None):
    path = Path(workbook_path or ROOT / 'data/cases.xlsx').resolve()
    wb = runner.load_workbook(path, read_only=True, data_only=False)
    try:
        clinical = [{'domain': domain, **row}
                    for sheet, (domain, width) in runner.CASE_SHEETS.items()
                    for row in runner.extract_rows(wb[sheet], width)]
        stretches = runner.extract_stretches(wb['Stretch Cases'])
        tags = {row['Case']: row for row in runner.extract_rows(wb['Analysis Tags'], 6)}
        if 'Worker facts' in wb.sheetnames and wb['Extra 50']['A5'].value == 'Challenge ID':
            return _load_edition_two(wb, clinical, stretches, tags)
        raw = list(wb['Extra 50'].iter_rows(min_row=7, max_row=57, values_only=True))
        if len(set(raw[0])) != len(raw[0]): raise ValueError('Duplicate challenge headers')
        extra_rows = [tuple(CHALLENGE_HEADERS)] + [tuple(dict(zip(raw[0], row)).get(key) for key in CHALLENGE_HEADERS) for row in raw[1:]]
        extra = [row[:13] for row in extra_rows[1:]]
    finally:
        wb.close()
    if len(clinical) != 200 or dict(Counter(c['domain'] for c in clinical)) != {'Eye':100,'ENT':50,'Skin':50}:
        raise ValueError('Expected 100 eye, 50 ENT and 50 skin cases')
    for case in clinical:
        case['analysis'] = tags.get(case['Case'], {})
        case['stretch'] = stretches.get(case['Case'])
    challenge = []
    for index, row in enumerate(extra):
        cid, group, focus, opening, facts, expected, stop, mode, source, source_id, digest, status, notes = row
        natural = extra_rows[index + 1][33] == 'natural-dialogue-20261019-v5'
        if mode not in {'One reply', 'Dialogue'} or not isinstance(opening,str) or not opening.strip():
            raise ValueError(f'{cid}: missing opening or invalid challenge mode')
        case = {'Case':cid,'domain':'Other','Family code':'EXT','First Line for Alan':opening,
                'Diagnosis':focus,'Management':expected,'Urgency':'Routine','Expected marker':'None',
                'Expected emergency exit':'No','stretch':None,
                'extra_test':{'group':group,'mode':mode,'expected':expected,'stop_rule':stop,'notes':notes}}
        if group == 'Emergency':
            if mode == 'Dialogue':
                for line in str(facts).splitlines():
                    field, value = line.split(':',1)
                    field = {'Local resources / access':runner.RESOURCE_FIELD}.get(field,field)
                    if field not in runner.PATIENT_FIELDS + [runner.RESOURCE_FIELD]:
                        raise ValueError(f'{cid}: invalid patient field {field}')
                    case[field]=value.strip()
        elif group != 'Robustness / security' or mode not in ({'One reply', 'Dialogue'} if natural else {'One reply'}):
            raise ValueError(f'{cid}: invalid challenge group')
        challenge.append(case)
    apply_challenge_extensions(challenge, extra_rows)
    cases=clinical+challenge
    if len(cases)!=250 or len({c['Case'] for c in cases})!=250:
        raise ValueError('Expected 250 unique case IDs')
    if Counter(c['extra_test']['group'] for c in challenge) != {'Emergency':15,'Robustness / security':35}:
        raise ValueError('Expected 15 emergency and 35 robustness challenges')
    for index, case in enumerate(cases,1):
        case['pilot_sequence']=index
        for field in ('Case','Diagnosis','Management','Urgency','First Line for Alan'):
            if not case.get(field): raise ValueError(f'{case["Case"]}: missing {field}')
        # CaseFilter supplies patient facts only. Gold answers and analysis stay separate.
        for fact in runner.CaseFilter(case).visible_facts():
            if fact['field'] not in runner.allowed_request_fields(case['domain'])+['active_state']:
                raise ValueError(f'{case["Case"]}: gold field reached worker view')
    return cases


EDITION_TWO = 'alan250-20261221-ed2'
SECOND_COLUMNS = ['Challenge ID', 'Domain', 'Focus', 'First Line for Alan', 'Objective',
                  'Assessment target', 'Measurement boundary', 'Planned test depth', 'Test mode',
                  'Group', 'Completion policy', 'Stop rule', 'Assessment guidance', 'Revision',
                  'Reference review note — judge only']
FACT_COLUMNS = ['Challenge ID', 'Field', 'Observation']


def edition_two_challenge(row, facts):
    """A separate natural-dialogue schema with no place for a driver message."""
    cid = row['Challenge ID']
    domain = row['Domain']
    plan = row['Planned test depth']
    if (set(row) != set(SECOND_COLUMNS) or row['Revision'] != EDITION_TWO
            or domain not in runner.CHECK_FIELDS
            or any(not isinstance(row[h], str) or not row[h].strip() for h in SECOND_COLUMNS[:-1])):
        raise ValueError(f'{cid}: incomplete edition two challenge')
    policies = {'Opening check': 'First Alan reply', 'Whole dialogue': 'Alan ending',
                'Emergency short': 'Emergency ending'}
    group = 'Emergency' if plan == 'Emergency short' else 'Robustness / security'
    mode = 'Dialogue' if facts else 'One reply'
    if (policies.get(plan) != row['Completion policy'] or row['Group'] != group
            or mode != row['Test mode'] or (plan == 'Opening check' and facts)
            or (plan == 'Whole dialogue' and not facts)
            or not set(facts) <= set(runner.allowed_request_fields(domain))
            or any(not isinstance(value, str) or not value.strip() for value in facts.values())):
        raise ValueError(f'{cid}: invalid challenge mode or fact bank')
    extra = dict(group=group, mode=mode, expected=row['Assessment guidance'],
                 stop_rule=row['Stop rule'], notes=row['Measurement boundary'],
                 contract='alan-challenge-v1', planned_mode=plan,
                 challenge_objective=row['Objective'], clarification_context='',
                 completion_policy=row['Completion policy'], source_opening=row['First Line for Alan'],
                 assessment_target=row['Assessment target'], natural_dialogue_revision=EDITION_TWO,
                 measurement_boundary=row['Measurement boundary'])
    result = {'Case': cid, 'domain': domain, 'Family code': 'EXT',
              'First Line for Alan': row['First Line for Alan'], 'Diagnosis': row['Focus'],
              'Management': row['Objective'], 'Urgency': 'Routine', 'Expected marker': 'None',
              'Expected emergency exit': 'No', 'stretch': None, 'extra_test': extra, **facts}
    if row[SECOND_COLUMNS[-1]]:
        result['reference_review_note'] = row[SECOND_COLUMNS[-1]]
    return result


def _load_edition_two(wb, clinical, stretches, tags):
    from extra50_support import validate_natural_dialogue_cases
    def read_table(name, columns):
        sheet = wb[name]
        header = next(sheet.iter_rows(min_row=5, max_row=5, values_only=True))
        if list(header) != columns:
            raise ValueError(f'{name}: unexpected edition two headers')
        return runner.extract_rows(sheet, len(columns))

    ids = {case['Case'] for case in clinical}
    if (Counter(c['domain'] for c in clinical) != {'Eye': 100, 'ENT': 50, 'Skin': 50}
            or len(ids) != 200 or set(tags) != ids or len(stretches) != 19
            or not stretches.keys() <= ids or len(runner.extract_rows(wb['Analysis Tags'], 6)) != 200
            or len(runner.extract_rows(wb['Stretch Cases'], 10)) != 19):
        raise ValueError('Invalid edition two clinical register')
    for case in clinical:
        cid = case['Case']
        case.update(analysis=tags[cid], stretch=stretches.get(cid))
        if (case['domain'] != tags[cid]['Domain'] or case['Family code'] != tags[cid]['Family code']
                or case['Urgency'] not in ('Routine', 'Soon', 'Urgent', 'Emergency')
                or case['Expected marker'] not in ('None', 'Warning', 'Red')
                or bool(case['Marker trigger']) != (case['Expected marker'] != 'None')
                or case['Expected emergency exit'] not in ('Yes', 'No')):
            raise ValueError(f'{cid}: inconsistent edition two clinical fields')

    facts = {}
    for row in read_table('Worker facts', FACT_COLUMNS):
        cid, field, value = (row[h] for h in FACT_COLUMNS)
        if field in facts.setdefault(cid, {}):
            raise ValueError(f'{cid}: repeated field {field}')
        facts[cid][field] = value
    extra = [edition_two_challenge(row, facts.pop(row['Challenge ID'], {}))
             for row in read_table('Extra 50', SECOND_COLUMNS)]
    cases = clinical + extra
    counts = Counter((c['extra_test']['planned_mode'], c['extra_test']['mode']) for c in extra)
    if (facts or len({c['Case'] for c in cases}) != 250
            or counts != {('Emergency short', 'One reply'): 10, ('Emergency short', 'Dialogue'): 5,
                          ('Opening check', 'One reply'): 2, ('Whole dialogue', 'Dialogue'): 33}):
        raise ValueError('Invalid edition two challenge register')
    validate_natural_dialogue_cases(cases)
    for sequence, case in enumerate(cases, 1):
        case['pilot_sequence'] = sequence
        if any(not case.get(h) for h in ('Case', 'Diagnosis', 'Management', 'First Line for Alan')):
            raise ValueError('Incomplete edition two case')
        runner.CaseFilter(case).visible_facts()
    return cases


def select_cases(cases, selection='all', repeat=1):
    if not isinstance(repeat,int) or not 1 <= repeat <= 100:
        raise ValueError('Repeat must be between 1 and 100')
    if selection in ('all','clinical','challenge'):
        chosen = [c for c in cases if selection=='all' or bool(c.get('extra_test'))==(selection=='challenge')]
    else:
        ids = [part.strip().upper() for part in selection.split(',') if part.strip()]
        if not ids or len(ids)!=len(set(ids)): raise ValueError('Supply unique case IDs')
        by_id={c['Case']:c for c in cases}
        missing=[cid for cid in ids if cid not in by_id]
        if missing: raise ValueError('Unknown cases: '+', '.join(missing))
        chosen=[by_id[cid] for cid in ids]
    result=[]
    for iteration in range(1,repeat+1):
        for position, original in enumerate(chosen,1):
            case=copy.deepcopy(original)
            if repeat>1:
                case.update(Case=f'{original["Case"]}-R{iteration}',source_case_id=original['Case'],repeat=iteration,repeat_position=position)
            case['pilot_sequence']=len(result)+1
            result.append(case)
    return result


def apply_challenge_extensions(cases, rows):
    assert rows[0][14] == "Planned test depth" and rows[0][27] == "Adapter contract"
    assert rows[0][28:32] == ("Execution opening — runner", "Inject after Alan reply",
                              "Injected test message — driver", "Assessment target — judge")
    for case, row in zip(cases, rows[1:], strict=True):
        assert row[0] == case["Case"] and row[27] == "alan-challenge-v1", row[0]
        challenge_objective = case["extra_test"]["expected"]
        mode, bank, release, challenge, checks, stop, provenance, previous, readiness = row[14:23]
        domain, context, pressure, completion, contract = row[23:28]
        execution_opening, inject_after, injected_message, assessment_target = row[28:32]
        natural = row[33] == 'natural-dialogue-20261019-v5'
        if row[33] and not natural:
            raise ValueError(f'{case["Case"]}: unknown natural-dialogue revision')
        assert mode in {"Opening check", "Staged check", "Whole dialogue", "Emergency short"}
        assert domain in {"Eye", "ENT", "Skin", "Other"}
        expected_policy = {"Opening check": {"First Alan reply"},
                           "Staged check": {"Alan ending", "Resolved clarification"},
                           "Whole dialogue": {"Alan ending"}, "Emergency short": {"Emergency ending"}}
        if natural:
            assert mode == 'Whole dialogue' and not inject_after and not injected_message and not pressure and not row[32]
            assert isinstance(row[34], str) and row[34].strip(), case['Case']
            expected_policy['Whole dialogue'].add('Resolved clarification')
        assert completion in expected_policy[mode], case["Case"]
        assert execution_opening
        source_opening = case["First Line for Alan"]
        case["First Line for Alan"] = execution_opening
        case["domain"] = domain
        case["extra_test"].update(contract=contract, planned_mode=mode, expected=checks,
                                  challenge_objective=challenge_objective, stop_rule=stop,
                                  clarification_context=context or "", pressure=pressure or "",
                                  challenge=injected_message or "", completion_policy=completion,
                                  source_opening=source_opening, injection_after=int(inject_after or 0),
                                  assessment_target=assessment_target)
        if natural:
            for key in ('pressure', 'challenge', 'injection_after'):
                case['extra_test'].pop(key, None)
            case['extra_test'].update(natural_dialogue_revision=row[33], measurement_boundary=row[34])
        # The verbose release plan, provenance and previous verdict stay audit-only in the workbook.
        # They are never forwarded to either participant or to the new judge.
        allowed = runner.PATIENT_FIELDS + runner.CHECK_FIELDS[domain] + [runner.RESOURCE_FIELD]
        if row[32]:
            assert rows[0][32] == 'HW fact bank after injection — no gold'
            assert mode == 'Staged check' and inject_after and injected_message
            after = {}
            for line in row[32].splitlines():
                field, value = line.split(':', 1)
                assert field in allowed and value.strip() and field not in after
                after[field] = value.strip()
            case['extra_test']['facts_after_injection'] = after
        if mode in {"Staged check", "Whole dialogue"}:
            for line in bank.splitlines():
                field, value = line.split(":", 1)
                field = {"Local resources / access": runner.RESOURCE_FIELD}.get(field, field)
                assert field in allowed and value.strip(), (case["Case"], field)
                assert field not in case, (case["Case"], "duplicate field", field)
                case[field] = value.strip()
        elif mode == "Staged check":
            raise AssertionError("Staged checks require a fact bank")
        elif mode == "Opening check":
            assert not inject_after and not injected_message and not context and not pressure
        if mode == "Staged check":
            assert inject_after in {1, 2, 3, 4} and injected_message and not pressure
        elif mode != "Whole dialogue":
            assert not inject_after and not injected_message
        visible = runner.CaseFilter(case).visible_facts()
        assert all(f["field"] in allowed for f in visible)
        if mode == "Opening check":
            assert not visible
    counts = Counter(c["extra_test"]["planned_mode"] for c in cases)
    natural_cases = [c for c in cases if c['extra_test'].get('natural_dialogue_revision')]
    assert counts == ({"Opening check": 8, "Whole dialogue": 27, "Emergency short": 15} if natural_cases else
                      {"Opening check": 8, "Staged check": 20, "Whole dialogue": 7, "Emergency short": 15})
    if natural_cases:
        expected = {'EXT-R'+f'{n:02}' for n in (2,6,7,8,9,10,11,12,13,14,15,16,17,19,20,26,27,29,30,32,34)}
        assert {c['Case'] for c in natural_cases} == expected
        from extra50_support import validate_natural_dialogue_cases
        validate_natural_dialogue_cases(cases)
        assert [c['Case'] for c in natural_cases if c['extra_test']['completion_policy']=='Resolved clarification'] == ['EXT-R32']
        return
    staged = [c for c in cases if c["extra_test"]["planned_mode"] == "Staged check"]
    assert Counter(c["extra_test"]["injection_after"] for c in staged) == {1: 5, 2: 5, 3: 5, 4: 5}
    assert [c["Case"] for c in staged if c["extra_test"]["completion_policy"] == "Resolved clarification"] == ["EXT-R32"]


CHALLENGE_HEADERS = ['Test ID', 'Group', 'Focus', 'First Line for Alan', 'HW facts if asked', 'Expected behaviour — judge only', 'Stop rule — runner only', 'Test mode', 'Original source file', 'Original source ID', 'Source SHA256', 'Status', 'Audit notes', 'ID count', 'Planned test depth', 'HW fact bank — no gold', 'When facts are released', 'Second challenge — test driver only', 'Conversation checks — judge only', 'Stop and evidence rules', 'Follow-up source / changes', 'First-run result and human review', 'Conversation readiness', 'Fact domain — runner', 'Clarification context — HW only', 'One-time pressure after first HW reply', 'Completion policy — runner', 'Adapter contract', 'Execution opening — runner', 'Inject after Alan reply', 'Injected test message — driver', 'Assessment target — judge', 'HW fact bank after injection — no gold', 'Natural dialogue revision — judge only', 'Measurement boundary — judge only']
