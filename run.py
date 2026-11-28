"""One command: data -> scorecard -> rendered results -> tests.

    python run.py                       # rebuild results from the committed data/
    python run.py --collect HERMES_HOME --workspace DIR --since EPOCH
                                        # re-read a Hermes profile first (your own runs)
"""
import argparse
import subprocess
import sys
from pathlib import Path

root = Path(__file__).parent
p = argparse.ArgumentParser()
p.add_argument("--collect", type=Path, help="a HERMES_HOME to collect from before scoring")
p.add_argument("--workspace", type=Path)
p.add_argument("--since", type=float, default=0)
a = p.parse_args()

steps = []
if a.collect:
    steps.append([sys.executable, "run_collect.py", str(a.collect), "--runs", "workload/runs.jsonl", "--since", str(a.since)]
                 + (["--workspace", str(a.workspace)] if a.workspace else []))
steps += [[sys.executable, "run_score.py"], [sys.executable, "run_render.py"], [sys.executable, "-m", "pytest", "-q", "tests"]]
for cmd in steps:
    print("$", " ".join(cmd[1:]))
    if subprocess.call(cmd, cwd=root):
        sys.exit(1)
