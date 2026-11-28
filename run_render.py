"""Step 3: render results/scorecard.md, results/facts.json and docs/overview.png from results/scorecard.json."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent / "src"))
from scorecard.render import render  # noqa: E402

render(Path(__file__).parent)
print("rendered results/scorecard.md, results/facts.json, docs/overview.png")
