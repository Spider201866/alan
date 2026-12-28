"""Paired Lab reporting. No model access, transcript editing or clinical inference."""
from hashlib import sha256
import json
from pathlib import Path
import re
import secrets

from benchmark import ARMS, matched_draw
from lab_usage import ledger_usage
from reviewed_results import aggregate
from reviewed_scoring import POLICY
from run_storage import write_json, retry_sharing

PRIORITY = {"working_assessment", "essential_care", "urgent_action", "urgent_handover",
            "transfer_purpose", "marker_eligibility", "R6_plan_timing", "safety_net"}


def digest(data):
    return sha256(json.dumps(data, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def paired_rows(report):
    for pair in report["cases"]:
        arms = [pair[arm] for arm in ARMS]
        if not all(arms):
            continue
        score = matched_draw(pair)
        flags = [check for check, value in pair["decisions"].items()
                 if value in ("gain", "loss", "confounded", "unclear")]
        serious = [bool(a["serious_unsafe_advice"] or a["serious_safety_evidence"]) for a in arms]
        if any(serious):
            flags.append("safety")
        if any(a.get("worker_fidelity") == "material" for a in arms):
            flags.append("worker")
        if score is None:
            flags.append("unscored")
        if any(a.get("pending") for a in arms):
            flags.append("unresolved diagnosis")
        yield dict(case=pair["case"], draw=pair["draw"], flags=flags, serious=serious,
                   priority=bool(set(flags) & (PRIORITY | {"worker","safety","unscored"})),
                   score=None if score is None else list(map(float,score)), checks={})


def blind_packet(plan, report):
    """One independently shuffled pair per disagreement. No names, paths or order labels."""
    queue = []
    for pair in report["cases"]:
        row = next(paired_rows({"cases":[pair]}), None)
        if not row or not row["flags"]:
            continue
        sides = []
        for arm in ARMS:
            slot = pair[arm]
            path = Path(plan["runs"]) / slot["run"] / "results/full_alan" / (row["case"]+".json")
            raw = retry_sharing(path.read_bytes)
            if sha256(raw).hexdigest() != slot["record_sha256"]:
                raise ValueError("Result changed during blind review")
            record = json.loads(raw)
            sides.append(dict(dialogue=[{k:m[k] for k in ("role","text")} for m in record["transcript"]],
                              evidence=slot["grades"], worker=slot["worker_fidelity"],
                              worker_reason=record["judgement"].get("worker_protocol_reason",""),
                              serious=slot["serious_safety_evidence"]))
        secrets.SystemRandom().shuffle(sides)
        queue.append(dict(case=row["case"], draw=row["draw"], checks=row["flags"],
                          priority=row["priority"], sides=sides))
    secrets.SystemRandom().shuffle(queue)
    return sorted(queue, key=lambda r:not r["priority"])


def summary(blocks, total, labels):
    """Report partial progress without scoring incomplete pairs as failures."""
    pairs = [pair for block in blocks for pair in block["pairs"]]
    scores, by_case = aggregate(pairs)
    count = sum(b["assessed"] for b in blocks)
    if count > total:
        raise ValueError("More judgements than planned")
    flags = [dict(case=p["case"],draw=p["draw"],checks=p["flags"],priority=p["priority"])
             for p in pairs if p["flags"]]
    usage = [b["usage"] for b in blocks]
    return dict(labels=labels, planned=total, assessed=count, matched=len(by_case),
                pairs=sum(p["score"] is not None for p in pairs),
                scores=[None if x is None else round(float(x),1) for x in scores],
                started=min(b["started"] for b in blocks), updated=max(b["updated"] for b in blocks),
                reviews=sorted(flags,key=lambda f:not f["priority"]),
                attempts=sum(u["attempts"] for u in usage),
                incomplete=sum(u["unknown_attempts"] for u in usage),
                input_tokens=sum(u["input_tokens"] for u in usage),
                cached=sum(u["cached_input_tokens"] for u in usage))


def publish_lab(plan, folder, batch, state, report):
    """Group only blocks explicitly bound to the same study and both prompt hashes."""
    if "benchmark" in report:
        return  # The benchmark keeps its own weighted totals and standalone mode.
    meta = plan["comparison"]
    if "study_draw" in plan and meta.get("draws") == 1:
        report = {**report, "cases": [dict(row, draw=plan["study_draw"]) for row in report["cases"]]}
    token = meta.get("study_id")
    labels = meta.get("labels", ["Original", "Candidate"])
    if not isinstance(labels,list) or len(labels)!=2 or not all(isinstance(s,str) and s for s in labels):
        raise ValueError("Two version labels required")
    usage = state.get("usage") or ledger_usage(folder,plan["codex_executable"]["sha256"])
    total = meta.get("study_total",plan["total_consultations"])
    block = dict(pairs=list(paired_rows(report)), usage=usage, assessed=report["assessed"],
                 started=state["started_at"], updated=batch["updated_at"])
    if 'paired' in report:
        from paired_runs import from_batch
        block['paired_config'] = from_batch(plan)
    blocks = [block]
    if token:
        if not re.fullmatch(r"[a-zA-Z0-9_-]{1,96}",token):
            raise ValueError("Invalid study identity")
        group = folder.parent / "lab-progress" / token
        identity = digest([labels, total, plan["models"], meta.get("score_policy", POLICY),
                           sorted({(j["version"],j["prompt_sha256"]) for j in plan["jobs"]}),
                           json.loads((Path(plan["package"])/"comparison/spec.json").read_bytes())["judge_sha256"]])
        block["identity"] = identity
        write_json(group / (digest(plan["batch_id"])+".json"),block)
        blocks = [json.loads(retry_sharing(p.read_bytes)) for p in group.glob("*.json")]
        if any(b["identity"]!=identity for b in blocks):
            raise ValueError("Mixed study inputs")
    if token and 'paired_config' in block:
        from paired_runs import collect
        combined = dict(block['paired_config'],runs=[
            job for part in blocks for job in part['paired_config']['runs']])
        batch['paired'], _ = collect(combined, Path(plan['runs']))
    batch["lab"] = summary(blocks,total,labels)
    if state["status"] == "complete":
        target = folder/"blind-review.json"
        if not target.exists():
            write_json(target,blind_packet(plan,report))
        html = review_html(json.loads(retry_sharing(target.read_bytes))).encode()
        retry_sharing(lambda: (folder/"blind-review.html").write_bytes(html))


def review_html(packets):
    """Local static review. Reveal grades after reading the shuffled replies."""
    from html import escape
    def column(side):
        text = ''.join('<p class="%s"><b>%s</b> %s</p>' %
                       ('alan' if m['role']=='alan' else 'worker',
                        'Alan' if m['role']=='alan' else 'Worker',escape(m['text']))
                       for m in side["dialogue"])
        evidence = ''.join('<p><b>%s · %s</b> %s</p>' %
                           (escape(k.replace('_',' ')),escape(v['grade']),escape(v['evidence']))
                           for k,v in side['evidence'].items())
        return ('<article>'+text+'<details><summary>Show judge evidence</summary>'+evidence+
                '<p>Worker audit · '+escape(side['worker_reason'] or 'No note')+'</p></details></article>')
    cards = []
    for p in packets:
        cards.append('<details class="pair"><summary>'+escape(p["case"])+' · Draw '+str(p["draw"])+
                     ' &nbsp; '+escape(' / '.join(p['checks']).replace('_',' '))+
                     '</summary><section>'+''.join(map(column,p['sides']))+'</section></details>')
    return """<!doctype html><html lang="en-GB"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Alan Lab | Blind review</title>
<style>body{background:#08131f;color:#eef6ff;max-width:1150px;margin:3em auto;padding:0 20px;font:16px/1.5 system-ui}
h1{font-size:27px}section{display:grid;grid-template-columns:1fr 1fr;gap:24px}
summary{cursor:pointer;color:#80d9fb;font-weight:600;padding:12px 0}
article{min-width:0;overflow-wrap:anywhere}b{font-size:.82em;color:#99dab9}p.worker b{color:#ffc584}
.pair{border-top:1px solid #284259}article details{background:#102638;padding:0 12px}
@media(max-width:700px){section{grid-template-columns:1fr}article+article{border-top:2px solid #527389}}</style>
<h1>Alan Lab · Blind review</h1><p>Read both dialogues first. Which differences justify different marks?
Check the evidence available at the relevant turn. A flag is a request for review, not a failure.
The order changes independently for each pair.</p>""" + ''.join(cards) + '</html>'
