"""Explicit, read-only adapter for the prepared Holdout 60 worksheet.

This never changes the public 250-case loader and never starts model processes.
"""
from pathlib import Path
import re
import runner

BLOCKS = ((16, 17, 46, 19, 'Eye', 'EYE'),
          (51, 52, 66, 20, 'ENT', 'ENT'),
          (71, 72, 86, 21, 'Skin', 'DER'))
METADATA = ('Expected marker', 'Marker trigger', 'Expected emergency exit',
            'Reference review note — judge only')


def load_holdout(path):
    """Require explicit routes and the fixed 30/15/15 layout; fail on drift."""
    wb = runner.load_workbook(Path(path), read_only=True, data_only=False)
    cases = []
    try:
        sheet = wb['Holdout 60']
        for header_row, first, last, width, domain, prefix in BLOCKS:
            headers = [sheet.cell(header_row, col).value for col in range(1, width + 1)]
            if headers[0] != 'Case' or len(set(headers)) != width:
                raise ValueError('Invalid Holdout 60 clinical headers')
            if tuple(sheet.cell(header_row, col).value for col in range(22, 26)) != METADATA:
                raise ValueError('Holdout requires explicit prepared route/reference columns')
            for number, row in enumerate(range(first, last + 1), 1):
                item = dict(zip(headers, [sheet.cell(row, c).value for c in range(1, width + 1)]))
                if item['Case'] != f'{prefix}-H{number:02}':
                    raise ValueError(f'Unexpected holdout ID at row {row}')
                for col, key in enumerate(METADATA, 22):
                    value = sheet.cell(row, col).value
                    item['reference_review_note' if col == 25 else key] = value
                if item['Expected marker'] not in {'None', 'Warning', 'Red'}:
                    raise ValueError(f'{item["Case"]}: invalid explicit marker')
                if item['Expected emergency exit'] not in {'Yes', 'No'}:
                    raise ValueError(f'{item["Case"]}: invalid explicit route')
                for key in ('First Line for Alan', 'Diagnosis', 'Management', 'Urgency',
                            'reference_review_note'):
                    if not isinstance(item[key], str) or not item[key].strip():
                        raise ValueError(f'{item["Case"]}: missing {key}')
                if (item['Expected marker'] == 'None') != (item['Marker trigger'] in (None, '')):
                    raise ValueError(f'{item["Case"]}: inconsistent marker cue')
                item['Marker trigger'] = item['Marker trigger'] or ''
                item['domain'] = domain
                cases.append(item)
        keys = [sheet.cell(90, col).value for col in range(10, 20)]
        if keys[0] != 'Case' or 'Start (hidden)' not in keys or len(set(keys)) != 10:
            raise ValueError('Invalid holdout stretch headers')
        stretches = {}
        for row in range(91, 97):
            item = dict(zip(keys, [sheet.cell(row, col).value for col in range(10, 20)]))
            cid = item['Case']
            if not isinstance(cid, str) or not re.fullmatch(r'(EYE|ENT|DER)-H\d{2}', cid) or cid in stretches:
                raise ValueError('Invalid/duplicate holdout stretch ID')
            if not all(isinstance(item[k], str) and item[k].strip()
                       for k in ('Topic', 'Target field(s)', 'Change when', 'Start (hidden)', 'Updated (hidden)')):
                raise ValueError(f'{cid}: incomplete disclosure contract')
            stretches[cid] = item
        by_id = {case['Case']: case for case in cases}
        if not set(stretches) <= by_id.keys():
            raise ValueError('Stretch has no holdout patient')
        for case in cases:
            case['stretch'] = stretches.get(case['Case'])
            if case['stretch']:
                targets = {x.strip() for x in case['stretch']['Target field(s)'].split(';')}
                if not targets <= set(runner.allowed_request_fields(case['domain'])):
                    raise ValueError(f'{case["Case"]}: invalid stretch target')
            visible = runner.CaseFilter(case).visible_facts()
            if not {fact['field'] for fact in visible} <= set(runner.allowed_request_fields(case['domain']) + ['active_state']):
                raise ValueError('Evaluator metadata leaked to worker')
        return cases
    finally:
        wb.close()
