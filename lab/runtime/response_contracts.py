"""Offline checks for the structured-output contracts used by every model route."""
from __future__ import annotations
import json
from pathlib import Path


def check_schema(path: Path) -> dict:
    schema = json.loads(path.read_text(encoding="utf-8"))
    if schema.get("type") != "object":
        raise ValueError(f"{path.name}: response must be an object")

    def visit(rule: dict, location: str) -> None:
        # This keyword previously stopped a live judge call. Keep uniqueness
        # validation local rather than relying on provider schema support.
        if "uniqueItems" in rule:
            raise ValueError(f"{path.name} {location}: uniqueItems is not supported by this route; validate uniqueness locally")
        if rule.get("type") == "object":
            properties = rule.get("properties", {})
            if rule.get("additionalProperties") is not False or set(rule.get("required", [])) != set(properties):
                raise ValueError(f"{path.name} {location}: require every declared property and disallow extra properties")
            for name, child in properties.items():
                visit(child, location + "." + name)
        if isinstance(rule.get("items"), dict):
            visit(rule["items"], location + "[]")
        for key in ("anyOf", "allOf", "oneOf"):
            for index, child in enumerate(rule.get(key, [])):
                visit(child, f"{location}.{key}[{index}]")

    visit(schema, "response")
    return schema


def check_routes(routes: dict[str, tuple[Path, Path]]) -> dict:
    receipt = {}
    for role, (prompt, schema) in routes.items():
        if not prompt.read_text(encoding="utf-8").strip():
            raise ValueError(f"Empty prompt for {role}")
        check_schema(schema)
        receipt[role] = {"prompt": str(prompt.resolve()), "schema": str(schema.resolve())}
    return receipt



def assessment_root(root, source):
    """Keep explicit Lab packages authoritative and bind local banks by content."""
    from run_contract_guard import digest
    from reviewed_scoring import comparison_instructions, comparison_schema, FOLLOW_UP_EDITION, PRECISION_EDITION
    root = Path(root)
    if (root / 'comparison/spec.json').is_file() or not source:
        return root
    source = Path(source)
    data = json.loads(source.read_bytes())
    # Selected subsets may carry only the source bank hash. Full forms also
    # carry an edition suffix. Never fall through to the generic judge for a
    # labelled, modified copy or for a selection from another edition.
    bank_hash = (data.get('source_case_bank_sha256') or digest(source)).lower()
    label = str(data.get('edition', ''))
    # Editions 2.6 and 2.7 retain the 2.5 assessment.
    for version, bank_edition, edition in (
        ('2.9', PRECISION_EDITION, PRECISION_EDITION),
        ('2.8', FOLLOW_UP_EDITION, FOLLOW_UP_EDITION),
        ('2.7', 'alan250-20261226-ed2.7', 'alan250-20261222-ed2.5'),
        ('2.6', 'alan250-20261224-ed2.6', 'alan250-20261222-ed2.5'),
        ('2.5', 'alan250-20261222-ed2.5', 'alan250-20261222-ed2.5'),
        ('2.4', 'alan250-20261222-ed2.4', 'alan250-20261222-ed2.4'),
    ):
        profile = root / 'data' / ('edition_' + version.replace('.', '_'))
        folder = profile / 'comparison'
        spec_file = folder / 'spec.json'
        labelled = label == bank_edition or label.startswith(bank_edition + '-')
        local = source.parent.resolve() == profile.resolve()
        if not spec_file.is_file():
            if labelled or local:
                raise ValueError(f'Missing Edition {version} marking package')
            continue
        spec = json.loads(spec_file.read_bytes())
        bank = spec['banks'].get(bank_hash)
        if not bank:
            if labelled or local:
                raise ValueError(f'Unrecognised Edition {version} bank fingerprint')
            continue
        if (spec.get('edition') != edition or spec.get('case_edition', edition) != bank_edition
                or (label.startswith(('alan250-20261222-ed', 'alan250-20261224-ed',
                                      'alan250-20261226-ed', 'alan250-20261227-ed')) and not labelled)):
            raise ValueError('Case and marking editions disagree')
        if digest(profile / bank) != bank_hash:
            raise ValueError(f'Edition {version} bank changed')
        break
    else:
        return root
    from care_review import POLICY as CARE_POLICY
    from scorer_v8 import POLICIES as V8_POLICIES
    care = spec.get('score_policy') in (CARE_POLICY, *V8_POLICIES)
    if (folder/'judge.txt').read_bytes() != comparison_instructions(root, spec.get('score_policy'), edition):
        raise ValueError(f'Edition {version} clinical instructions require rebuilding')
    if digest(folder/'judge_schema.json') != digest(comparison_schema(root, care, edition, spec.get('score_policy'))):
        raise ValueError(f'Edition {version} schema requires rebuilding')
    if spec['benchmark'] != json.loads((profile/'benchmark.json').read_bytes()):
        raise ValueError(f'Edition {version} section settings changed')
    originals = {c['Case']: c for c in json.loads((profile / bank).read_bytes())['cases']}
    for case in data['cases']:
        cid = case.get('source_case_id', case['Case'])
        original = originals.get(cid)
        if not original:
            raise ValueError(f'Unknown Edition {version} case')
        expected = dict(original, pilot_sequence=case['pilot_sequence'])
        if 'source_case_id' in case:
            expected.update(Case=f"{cid}-R{case['repeat']}", source_case_id=cid,
                            repeat=case['repeat'], repeat_position=case['repeat_position'])
        if case != expected:
            raise ValueError(f"{cid}: Edition {version} case differs from its declared form")
    return profile


def clinical_route(root: Path, prompt: Path, schema: Path):
    """Choose the same clinical route for offline checks, preflight and recording."""
    directory = root / "comparison"
    if (directory / "spec.json").is_file():
        return directory / "judge.txt", directory / "judge_schema.json"
    return Path(prompt), Path(schema)


def check_comparison(root: Path, schema: Path, cases):
    """Reject incompatible comparison inputs before constructing any invoker."""
    directory = root / "comparison"
    if not (directory / "spec.json").is_file():
        return
    from matched_comparison import assessment, read
    from extra50_support import behaviour_case
    spec = read(directory / "spec.json")
    if spec.get("benchmark"):
        from benchmark import validate_spec
        validate_spec(spec["benchmark"], spec["cases"])
    props = check_schema(schema)["properties"]
    rule = props["comparison_review"]
    from reviewed_scoring import POLICY
    from run_contract_guard import digest
    from care_review import POLICY as CARE_POLICY
    from scorer_v8 import POLICIES as V8_POLICIES
    revised = spec.get("score_policy") in (POLICY, CARE_POLICY, *V8_POLICIES)
    if (spec.get("score_policy") in V8_POLICIES) != ("v8_overlap" in props):
        raise ValueError("Scorer v8 overlap field and policy disagree")
    from scorer_v8 import CURRENT, OMITTED_CAUSE
    from reviewed_scoring import PRECISION_EDITION
    precision = props.get('benchmark_diagnostic_precision', {}).get('enum', ())
    if ((spec.get('score_policy') == CURRENT) != (OMITTED_CAUSE in precision)
            or (spec.get('score_policy') == CURRENT) != (spec.get('edition') == PRECISION_EDITION)):
        raise ValueError("Diagnostic precision schema, edition and scoring policy disagree")
    if (spec.get('score_policy') in (CARE_POLICY, *V8_POLICIES)) != ({'care_grade','care_issues'} <= props.keys()):
        raise ValueError("Care policy and schema disagree")
    if spec.get("score_policy") not in (None, POLICY, CARE_POLICY, *V8_POLICIES) or revised != ("length_review" in props):
        raise ValueError("Comparison schema and scoring policy disagree")
    if revised and (digest(schema) != spec.get("schema_sha256") or
                    digest(directory / "judge.txt") != spec.get("judge_sha256") or
                    "partial" not in rule["items"]["properties"]["grade"]["enum"]):
        raise ValueError("Revised judge, schema or partial grade changed")
    names = rule["items"]["properties"]["check"]
    # This loads and verifies the common reference once, including the probe.
    probe = assessment(directory, None)["comparison_assessment"]["checks"]
    required = {item["check"] for item in probe}
    for case in cases:
        cid = case.get("source_case_id", case["Case"])
        if cid not in spec["cases"]:
            raise ValueError(f"{cid}: missing grade definition")
        checks = spec["cases"][cid]
        if not isinstance(checks, list) or bool(checks) == behaviour_case(case):
            raise ValueError(f"{cid}: wrong assessment route")
        if not checks:
            if not spec.get("benchmark"):
                raise ValueError(f"{cid}: challenge case requires a benchmark")
            continue
        if not rule.get("minItems", 0) <= len(checks) <= rule.get("maxItems", len(checks)):
            raise ValueError(f"{cid}: check count outside judge schema")
        keys = [row["check"] for row in checks]
        if len(keys) != len(set(keys)) or not all(isinstance(k, str) and k.strip() for k in keys):
            raise ValueError(f"{cid}: missing or duplicate check name")
        if revised and "working_assessment" not in keys:
            raise ValueError(f"{cid}: revised clinical comparison requires working_assessment")
        required.update(keys)
    if "enum" in names and (unknown := sorted(required.difference(names["enum"]))):
        raise ValueError("Judge schema is missing checks: " + ", ".join(unknown))
