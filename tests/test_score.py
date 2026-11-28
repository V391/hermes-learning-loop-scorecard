"""The scorecard separates what the user's sessions did from what the shared-metrics counters report."""
import csv
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from scorecard.score import foreground_vs_shared, overcount  # noqa: E402


def write(path: Path, rows: list[dict]) -> None:
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)


def test_background_loads_show_up_only_in_shared_metrics(tmp_path):
    write(tmp_path / "skills_on_disk.csv", [{"skill": "weekly-funnel", "category": "x", "created": 1, "modified": 1, "bytes": 1}])
    write(tmp_path / "skill_events.csv", [
        {"session": "s1", "ts": 1, "skill": "weekly-funnel", "action": "create"},
        {"session": "s1", "ts": 2, "skill": "weekly-funnel", "action": "view"},
        {"session": "s1", "ts": 3, "skill": "hermes-agent", "action": "view"},  # bundled: not counted
    ])
    (tmp_path / "memory_events.csv").write_text("")
    load = lambda n, state: {"metric": "hermes.skill.load.count", "value": n, "dimensions": json.dumps(
        {"skill_name": "custom", "post_patch_state": state, "reuse_state": "reused"})}
    write(tmp_path / "shared_metrics_counters.csv", [
        load(3, "no_new_patch"), load(2, "reused_after_patch"),
        {"metric": "hermes.skill.lifecycle.count", "value": 4, "dimensions": json.dumps({"action": "patched"})},
    ])
    out = foreground_vs_shared(tmp_path)
    assert out["custom_skill_loads"] == {"in_user_sessions": 1, "shared_metrics": 5, "outside_user_sessions": 4}
    assert out["custom_skill_reused_after_patch_shared_metrics"] == 2
    assert out["skill_changes"] == {"in_user_sessions_calls": 1, "shared_metrics_successful": 4}
    assert out["memory_ops"] == {"in_user_sessions": 0, "shared_metrics": 0}


def test_overcount_ratio(tmp_path):
    write(tmp_path / "message_counts.csv", [
        {"role": "assistant", "rows_all": 40, "visible_rows": 30, "logical_messages": 20, "live_rows": 10,
         "archived_rows": 20, "rewound_rows": 10}])
    (tmp_path / "tool_call_counts.csv").write_text("")
    out = overcount(tmp_path)
    assert out["ratio"] == 2.0
    assert out["by_role"][0]["insights_counts"] == 40 and out["by_role"][0]["logical"] == 20
