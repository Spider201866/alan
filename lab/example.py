"""Read the public September replay locally. No model, account or extra packages."""
from pathlib import Path
import json
import sys


def examples():
    page = Path(__file__).resolve().parents[1] / "evaluation/docs/demo/index.html"
    data = page.read_text(encoding="utf-8").split('id="recordedData">', 1)[1]
    for item in json.loads(data.split("</script>", 1)[0])["cases"]:
        end = item["events"][-1]
        quality = end["quality"]
        key = "alan_index" if quality["alan_index"]["applicable"] else "challenge_index"
        yield dict(case=item["case_id"], dialogue=end["messages"], turns=end["turns"],
                   index=key, score=quality[key]["score"], reason=end["judge"]["judge_reason"],
                   diagnosis=end["judge"].get("alan_primary_diagnosis"))


if __name__ == "__main__":
    import argparse
    rows = {item["case"]: item for item in examples()}
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("case", choices=rows, nargs="?", default="EYE-001")
    args = parser.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")
    print("September 2026 | Alan v0.2.0 | original marks")
    for row in rows.values():
        print(row["case"], row["turns"], "Alan replies |", row["index"], row["score"])
    chosen = rows[args.case]
    print("\n" + args.case)
    for msg in chosen["dialogue"]:
        print("Alan  " if msg["role"] == "alan" else "Worker", msg["text"])
    print("\nJudge ", chosen["reason"])
