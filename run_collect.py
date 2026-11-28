"""Step 1: collect aggregate-safe tables from a Hermes home into data/.

    python run_collect.py <HERMES_HOME> --runs <workload runs.jsonl> --since <epoch>
"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent / "src"))
from scorecard.collect import collect  # noqa: E402
from scorecard.workload import RECALL_CHECKS  # noqa: E402

p = argparse.ArgumentParser()
p.add_argument("hermes_home", type=Path)
p.add_argument("--runs", type=Path, required=True)
p.add_argument("--out", type=Path, default=Path(__file__).parent / "data")
p.add_argument("--since", type=float, default=0)
p.add_argument("--workspace", type=Path, help="the folder the sessions worked in")
a = p.parse_args()
runs = [json.loads(line) for line in a.runs.read_text(encoding="utf-8").splitlines() if line.strip()]
for name, n in collect(a.hermes_home, a.out, a.since, runs, RECALL_CHECKS, a.workspace).items():
    print(f"{name}: {n} rows")
