"""Recorded, separate Alan and HW assessments without changing saved dialogues."""
from __future__ import annotations
import json
from pathlib import Path
import runner
from lab_usage import executable_digest
HERE = Path(__file__).resolve().parent.parent

def payloads(case, result, authored_reference=None):
    clinical = json.loads(runner.judge_payload(case, result['transcript'],
        result.get('authorised_release_log', []), 'saved-dialogue-audit', []))
    clinical.pop('worker_integrity_visible_fact_log', None)
    clinical['separate_worker_audit'] = True
    if authored_reference is not None:
        clinical['authored_alan_reference'] = authored_reference
    return clinical, worker_payload(result['transcript'], result.get('worker_visible_fact_log', []))

def worker_payload(transcript, visible_fact_log):
    return {'transcript': transcript,
        'worker_visible_fact_log': visible_fact_log,
        'recorded_worker_word_counts': [
            {'after_alan_turn': row['after_alan_turn'], 'words': runner.worker_word_count(row['text'])}
            for row in transcript
            if row['role'] == 'health_worker' and type(row.get('after_alan_turn')) is int
            and not row.get('scripted_challenge')
        ],
        'contract': ('at most eight words and two findings including an optional related observation; supplied results only; '
                     'partial answers permitted; no missed-question queue, perfect recall or clinical prioritisation')}

def opening_only_record(case, row):
    """Require positive, consistent evidence of exactly one authored opening and one answer."""
    transcript = row.get("transcript")
    return (row.get("case_id") == case.get("Case") and row.get("turns") == 1
            and row.get("stop_reason") in ("terminal_emergency_exit", "terminal_closing", "opening_test_complete")
            and isinstance(transcript, list) and len(transcript) == 2
            and transcript[0].get("role") == "health_worker" and transcript[0].get("opening") is True
            and bool(transcript[0].get("text")) and transcript[0]["text"] == case.get("First Line for Alan")
            and transcript[1].get("role") == "alan" and bool(transcript[1].get("text", "").strip())
            and all(row.get(field) == [] for field in
                    ("worker_calls", "worker_reply_word_counts", "worker_visible_fact_log", "authorised_release_log")))


def _worker_key(payload, destination, invoker, prompt, schema):
    binary = getattr(invoker, "codex", None)
    if not isinstance(binary, (str, Path)) or not Path(binary).is_file():
        return None
    attributes = {"request": payload, "location": str(destination.resolve()),
                  "model": invoker.model, "effort": invoker.reasoning,
                  "compact": bool(getattr(invoker, "compact_role_input", False)),
                  "executable": executable_digest(binary),
                  "prompt": runner.sha256_file(prompt), "schema": runner.sha256_file(schema)}
    return runner.sha256_text(json.dumps(attributes, ensure_ascii=False, sort_keys=True))


def check_worker_reply(payload, destination, invoker, prompt, schema):
    checkpoint = destination / "worker-receipt.json"
    key = _worker_key(payload, destination, invoker, prompt, schema)
    if checkpoint.exists():
        prior = json.loads(checkpoint.read_bytes())
        call = prior["call"]
        if not key or prior["key"] != key or not call.get("thread_id"):
            raise ValueError("Worker checkpoint does not match this assessment")
        original = json.loads((destination / "worker-input.json").read_bytes())
        if original != payload or prior["digest"] != runner.sha256_text(json.dumps(call, sort_keys=True)):
            raise ValueError("Worker checkpoint changed")
        _check_evidence(destination, call)
        verdict = json.loads(call["reply"])
        runner.validate_judge_contract(verdict, schema)
        return verdict, {**call, "recovered": True}
    runner.write_json(destination / "worker-input.json", payload)
    call = invoker.new_session(prompt, json.dumps(payload, ensure_ascii=False), destination / "worker",
                               output_schema=schema, ephemeral=True)
    verdict = json.loads(call["reply"])
    runner.validate_judge_contract(verdict, schema)
    if key and call.get("thread_id"):
        _check_evidence(destination, call)
        runner.write_json(checkpoint, {"key": key, "call": call,
                          "digest": runner.sha256_text(json.dumps(call, sort_keys=True))})
    return verdict, call


def _check_evidence(destination, call):
    folder = destination / "worker"
    events = (folder / f"events_attempt_{call['attempts']}.jsonl").read_text(encoding="utf8")
    events = [json.loads(line) for line in events.splitlines() if line.strip()]
    if ([e.get("thread_id") for e in events if e.get("type") == "thread.started"] != [call["thread_id"]]
            or sum(e.get("type") == "turn.completed" for e in events) != 1
            or (folder / "last.txt").read_text(encoding="utf8").strip() != call["reply"]):
        raise ValueError("Inconsistent worker audit evidence")


def worker_summary(verdict):
    # Only pass spoken evidence and its timing to the clinical or challenge judge.
    summary = {'worker_protocol_difference': verdict['worker_protocol_difference']}
    if 'findings' in verdict:
        summary['findings'] = [
            {key: row[key] for key in ('after_alan_turn', 'quote', 'severity')}
            for row in verdict['findings']
        ]
    return summary

def audit(case, result, destination: Path, invoker, paths=None, authored_reference=None, comparison=None, *, recover=False, allow_empty=False):
    if destination.exists() and not (recover and (destination / 'worker-receipt.json').is_file()):
        raise ValueError('Audit destinations are immutable; choose a new directory')
    destination.mkdir(parents=True, exist_ok=True)
    paths = paths or {
        "worker_prompt": HERE / "prompts/worker_audit.txt",
        "worker_schema": HERE / "schemas/worker_audit.json",
        "clinical_prompt": HERE / "prompts/judge.txt",
        "clinical_schema": HERE / "schemas/judge.json",
    }
    clinical, worker = payloads(case, result, authored_reference=authored_reference)
    empty = allow_empty and opening_only_record(case, result)
    if empty:
        if (destination / "worker-receipt.json").exists():
            raise ValueError("Unexpected audit for an opening without follow-up")
        # The existing judge expects a discrepancy field even where no reply exists.
        # No worker grade, event, thread or supporting evidence is manufactured.
        hw = {"worker_protocol_difference": "none", "evidence": [],
              "worker_protocol_reason": "Not applicable. No generated worker follow-up."}
        if "findings" in json.loads(paths["worker_schema"].read_bytes())["properties"]:
            hw["findings"] = []
        hw_call = None
    else:
        hw, hw_call = check_worker_reply(worker, destination, invoker, paths["worker_prompt"], paths["worker_schema"])
    if comparison is not None:
        clinical['comparison_assessment'] = comparison
    if 'findings' in hw or comparison is not None:
        clinical['separate_worker_fidelity_finding'] = worker_summary(hw)
    revised = bool(comparison and comparison.get("score_policy"))
    if revised:
        from reviewed_scoring import revised_task, penalty
        clinical = revised_task(clinical)
    runner.write_json(destination / 'clinical-input.json', clinical)
    alan_call = invoker.new_session(paths['clinical_prompt'],
        json.dumps(clinical, ensure_ascii=False), destination / 'clinical',
        output_schema=paths['clinical_schema'], ephemeral=True)
    judgement = json.loads(alan_call['reply'])
    runner.validate_judge_contract(judgement, paths['clinical_schema'])
    if comparison is not None:
        from matched_comparison import validate_diagnostic_precision, validate_rows
        max_turn = sum(message['role'] == 'alan' for message in result['transcript'])
        validate_rows(judgement['comparison_review'], comparison['checks'], max_turn, diagnostic_partial=revised)
        if revised:
            penalty(result["transcript"], judgement["length_review"])
        validate_diagnostic_precision(judgement, comparison['checks'])
    judgement.update({key: hw[key] for key in ('worker_protocol_difference', 'worker_protocol_reason')})
    judgement = runner.finalise_judgement(judgement, result.get('stop_reason'), case=case)
    record = {'status': 'separate_model_review_requires_adjudication',
        'case_id': case['Case'], 'created_at': runner.utc_now(),
        'original_judgement': result.get('judgement'), 'reviewed_judgement': judgement,
        'worker_evidence': hw['evidence'], 'stop_reason': result.get('stop_reason'),
        'transcript_sha256': runner.sha256_text(json.dumps(result['transcript'], ensure_ascii=False)),
        "worker_audit_status": "not_applicable" if empty else "assessed",
        "calls": {"clinical": alan_call} if empty else {"worker": hw_call, "clinical": alan_call},
        'prompts': {name: runner.sha256_file(path) for name, path in paths.items()}}
    if 'findings' in hw:
        record['worker_findings'] = hw['findings']
    runner.write_json(destination / 'review.json', record)
    return record
