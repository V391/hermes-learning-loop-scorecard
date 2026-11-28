"""Step 2: build results/scorecard.json from data/."""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent / "src"))
from scorecard.score import build  # noqa: E402

root = Path(__file__).parent
p = argparse.ArgumentParser()
p.add_argument("--data", type=Path, default=root / "data")
p.add_argument("--runs", type=Path, default=root / "workload" / "runs.jsonl")
p.add_argument("--out", type=Path, default=root / "results" / "scorecard.json")
a = p.parse_args()
runs = [json.loads(line) for line in a.runs.read_text(encoding="utf-8").splitlines() if line.strip()]
card = build(a.data, runs)
a.out.parent.mkdir(parents=True, exist_ok=True)
a.out.write_text(json.dumps(card, indent=2), encoding="utf-8")
print(json.dumps({k: card[k] for k in ("workload", "loop", "recall", "review_cost")}, indent=1)[:3000])
