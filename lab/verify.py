"""Offline release integrity check. Requires only the Python standard library."""
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path

from example import examples

LAB = Path(__file__).resolve().parent
ROOT = LAB.parent
BANK = LAB / "data/edition_2_9"


def require(condition, detail):
    if not condition:
        raise SystemExit("Release check failed | " + detail)


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def main():
    manifest = json.loads((LAB / "PROVENANCE.json").read_bytes())
    for name, expected in manifest["sha256"].items():
        path = ROOT / name
        require(path.is_file() and digest(path) == expected, name)
    print("Alan 81 | release files match SHA-256 fingerprints")

    worker = (LAB / "prompts/health_worker.txt").read_bytes()
    blocks = [sha256(line).hexdigest() for line in worker.splitlines() if line.startswith(b"H: ")]
    require(len(blocks) == 5 and blocks == manifest["worker_examples"], "worker examples")
    spec = json.loads((BANK / "comparison/spec.json").read_bytes())
    forms = []
    for suffix in ("", "_A", "_B", "_C"):
        path = BANK / f"cases{suffix}.json"
        require(spec["banks"].get(digest(path)) == path.name, path.name)
        rows = json.loads(path.read_bytes())["cases"]
        cases = {row["Case"]: row for row in rows}
        require(len(rows) == len(cases) == 250 and cases.keys() == spec["benchmark"]["sections"].keys(),
                "case IDs in " + path.name)
        forms.append(cases)
    clinical = Counter(c["domain"] for c in forms[0].values() if not c.get("extra_test"))
    require(clinical == {"Eye": 100, "ENT": 50, "Skin": 50}, "clinical mix")
    counts = Counter()
    for cid in forms[0]:
        rows = [form[cid].copy() for form in forms]
        openings = {row.pop("First Line for Alan") for row in rows}
        require(all(row == rows[0] for row in rows), "case facts in " + cid)
        counts[len(openings)] += 1
    require(counts == {4: 50, 1: 200}, "opening counts")
    print("Edition 2.9 | 200 clinical + 50 challenges | 50 cases with four openings each")

    notebook = json.loads((LAB / "consultations.ipynb").read_bytes())
    sample = next(c for c in notebook["cells"] if c["cell_type"] == "code")
    data = "".join(sample["source"]).split("'''")[1]
    require(json.loads(data) == list(examples()), "notebook differs from public recordings")
    print("Notebook | three extracts match the September replay | no model calls")


if __name__ == "__main__":
    main()
