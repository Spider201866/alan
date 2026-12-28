"""One explicit public configuration shared by the launcher and viewer."""
from __future__ import annotations
import json
import re
from pathlib import Path
ROOT=Path(__file__).resolve().parent.parent
CONFIG_PATH=ROOT/'config.json'
COMPONENTS=('health_worker','runner','clinical_judge_prompt','clinical_scoring','worker_audit','challenge_judge','challenge_scoring','screening_assessment','audit_validator','case_filter','recorder','viewer','spreadsheet')


def load_config(path=None):
    selected=Path(path or CONFIG_PATH).resolve()
    config=json.loads(selected.read_text(encoding='utf-8'))
    if config.get('version')!='2.0.0' or config.get('alan_version')!='0.2.6':
        raise ValueError('Unsupported release configuration')
    if config.get('alan_github_commit') is not None and not re.fullmatch(r'[0-9a-f]{40}',config['alan_github_commit']):
        raise ValueError('Alan GitHub input must be pinned to a full commit SHA')
    for role in ('alan','health_worker','judge'):
        model=config['models'][role]
        if not isinstance(model.get('name'),str) or not model['name'].strip():
            raise ValueError(f'Missing model for {role}')
        if model.get('reasoning') not in {'minimal','low','medium','high','xhigh','max','ultra'}:
            raise ValueError(f'Invalid reasoning setting for {role}')
    for value in [config.get('concurrency'),*config.get('timeouts',{}).values()]:
        if type(value) is not int or value<1: raise ValueError('Concurrency and timeouts must be positive integers')
    if not 1<=config.get('viewer_port',0)<=65535: raise ValueError('Invalid viewer port')
    spacing=config.get('call_spacing_seconds',0)
    if type(spacing) not in (int,float) or not 0<=spacing<=300:
        raise ValueError('Call spacing must be a finite number between 0 and 300 seconds')
    from call_pacing import validate_adaptive
    validate_adaptive(config.get('adaptive_call_pacing'), spacing)
    for name,minimum in (('capacity_retries',0),('worker_drafts',1)):
        value=config.get('recovery',{}).get(name,3 if name=='capacity_retries' else 1)
        if type(value) is not int or value<minimum:
            raise ValueError(f'Invalid recovery setting: {name}')
    format_retries=config.get('recovery',{}).get('worker_format_retries',0)
    if type(format_retries) is not int or not 0<=format_retries<=2:
        raise ValueError('Worker format retries must be between zero and two')
    from overnight import DEFAULT_POLICY, validate_policy
    validate_policy(dict(DEFAULT_POLICY,**config.get('overnight',{})))
    from followup_repeats import DEFAULT_FOLLOWUP, validate_followup
    validate_followup(dict(DEFAULT_FOLLOWUP,**config.get('followup_repeats',{})))
    from full_passes import DEFAULT_FULL_PASSES, validate_full_passes
    validate_full_passes(dict(DEFAULT_FULL_PASSES,**config.get('complete_passes',{})), config.get('followup_repeats'))
    config['_path']=str(selected)
    config['_runs']=str((selected.parent/config['runs_directory']).resolve())
    return config


def display_config(config):
    from run_contract_guard import find_contract
    contract = find_contract(ROOT)
    scope = "No local contract"
    if contract:
        recorded = json.loads(contract.read_bytes())['live_runs']
        scope = "Restricted authorisation" if recorded.get("authorised") is True else "Stopped"
    # A configuration describes choices. It cannot attest to a qualified run.

    versions={'alan':'v0.2.6',**{key:'v1' for key in COMPONENTS}}
    versions.update({key:value for key,value in config.get('display_versions',{}).items() if key in versions})
    return {'id':'Alan Lab v2','versions':versions,'display_versions':versions,
            'models':{role:[settings['name'],settings['reasoning']] for role,settings in config['models'].items()},
            'live_scope':scope, 'ready_for_full_run':False,
            'blockers':['Live scope is closed'] if scope == 'Stopped' else ['Run qualification required'],
            'call_spacing_seconds':config.get('call_spacing_seconds',0),
            'adaptive_call_pacing':config.get('adaptive_call_pacing')}
