"""Turn the collected tables into the learning-loop scorecard (results/scorecard.json).

Three parts:
  1. Overcount: what `hermes insights` counts against the logical messages and calls.
  2. The loop, per repeated task: captured (skill or memory written) -> recalled (loaded in the
     repeat session) -> paid off (the repeat's first turn costs fewer tool calls and seconds).
  3. Shared metrics: the same loop as the aggregate counters Nous would receive show it, and what
     those counters cannot answer.
"""
from __future__ import annotations

import csv
import json
from collections import Counter, defaultdict
from pathlib import Path

from .workload import EXPLICIT_SAVE, RECALL_CHECKS, REPEAT_PAIRS

LOOP_METRICS = ("hermes.skill.", "hermes.memory.", "hermes.feature_adoption", "hermes.install.milestone",
                "hermes.curator", "hermes.compression.count", "hermes.session.count")


def read(data: Path, name: str) -> list[dict]:
    path = data / name
    if not path.exists() or path.stat().st_size == 0:
        return []
    with path.open(encoding="utf-8") as f:
        return list(csv.DictReader(f))


def _num(v) -> float:
    try:
        return float(v)
    except (TypeError, ValueError):
        return 0.0


# ---------------------------------------------------------------- 1. overcount

def overcount(data: Path) -> dict:
    roles = []
    for r in read(data, "message_counts.csv"):
        rows_all, logical = int(r["rows_all"]), int(r["logical_messages"])
        roles.append({"role": r["role"], "insights_counts": rows_all, "logical": logical,
                      "archived_copies": int(r["archived_rows"]), "rewound": int(r["rewound_rows"]),
                      "ratio": round(rows_all / logical, 2) if logical else None})
    tools = []
    for r in read(data, "tool_call_counts.csv"):
        rows_all, logical = int(r["rows_all"]), int(r["logical_calls"])
        tools.append({"tool": r["tool"], "insights_counts": rows_all, "logical": logical,
                      "ratio": round(rows_all / logical, 2) if logical else None})
    tools.sort(key=lambda t: -t["insights_counts"])
    total_rows = sum(r["insights_counts"] for r in roles)
    total_logical = sum(r["logical"] for r in roles)
    return {"by_role": roles, "by_tool": tools, "total_insights": total_rows, "total_logical": total_logical,
            "ratio": round(total_rows / total_logical, 2) if total_logical else None}


# ---------------------------------------------------------------- 2. the loop per repeated task

def loop_pairs(data: Path, runs: list[dict]) -> list[dict]:
    turns = read(data, "workload_turns.csv")
    calls = read(data, "calls.csv")
    skills = read(data, "skill_events.csv")
    memory = read(data, "memory_events.csv")
    usage = read(data, "model_usage.csv")
    on_disk = read(data, "skills_on_disk.csv")
    session_of = {t["workload_session"]: t["session"] for t in turns}
    # turn windows from the raw run log (finish time - seconds .. finish time)
    from datetime import datetime
    window: dict[tuple[str, int], tuple[float, float]] = {}
    for r in runs:
        end = datetime.fromisoformat(r["finished"]).timestamp()
        window[(r["session"], r["turn"])] = (end - r["seconds"], end)

    def calls_in(wid: str, turn: int) -> int:
        s = session_of.get(wid)
        lo, hi = window.get((wid, turn), (0, 0))
        return sum(1 for c in calls if c["session"] == s and lo - 2 <= _num(c["ts"]) <= hi + 2)

    def tokens(wid: str, task: str = "main") -> int:
        s = session_of.get(wid)
        return int(sum(_num(u["input_tokens"]) + _num(u["output_tokens"]) for u in usage
                       if u["session"] == s and u["task"] == task))

    def session_span(wid: str) -> tuple[float, float]:
        spans = [v for k, v in window.items() if k[0] == wid]
        return (min(a for a, _ in spans), max(b for _, b in spans)) if spans else (0, 0)

    out = []
    for task, first, repeat in REPEAT_PAIRS:
        s1, s2 = session_of.get(first), session_of.get(repeat)
        lo1, hi1 = session_span(first)
        lo2, _ = session_span(repeat)
        created_in_session = sorted({e["skill"] for e in skills if e["session"] == s1 and e["action"] in ("create", "patch", "edit")})
        # skills that appeared on disk between the first session's start and the repeat (incl. background review)
        appeared = sorted({k["skill"] for k in on_disk if lo1 - 5 <= _num(k["created"]) <= (lo2 or hi1 + 3600)})
        mem_writes = [e for e in memory if e["session"] == s1 and e["action"] in ("add", "replace", "batch")]
        viewed_in_repeat = sorted({e["skill"] for e in skills if e["session"] == s2 and e["action"] == "view"})
        recalled = sorted(set(viewed_in_repeat) & (set(created_in_session) | set(appeared)))
        t1_first, t1_repeat = window.get((first, 1)), window.get((repeat, 1))
        row = {
            "task": task, "first_session": first, "repeat_session": repeat,
            "captured_skills_by_agent": created_in_session,
            "skills_appeared_before_repeat": appeared,
            "memory_writes_in_first": len(mem_writes),
            "explicit_save_asked": first in EXPLICIT_SAVE,
            "skills_loaded_in_repeat": viewed_in_repeat,
            "recalled_saved_skill": bool(recalled),
            "first_turn": {"first": {"tool_calls": calls_in(first, 1),
                                     "seconds": round(t1_first[1] - t1_first[0]) if t1_first else None},
                           "repeat": {"tool_calls": calls_in(repeat, 1),
                                      "seconds": round(t1_repeat[1] - t1_repeat[0]) if t1_repeat else None}},
            "session_tokens": {"first": tokens(first), "repeat": tokens(repeat)},
        }
        f, r = row["first_turn"]["first"], row["first_turn"]["repeat"]
        row["repeat_vs_first_tool_calls"] = (round(r["tool_calls"] / f["tool_calls"], 2)
                                             if f["tool_calls"] and r["seconds"] else None)
        row["repeat_vs_first_seconds"] = round(r["seconds"] / f["seconds"], 2) if f["seconds"] and r["seconds"] else None
        out.append(row)
    return out


def recall(data: Path) -> list[dict]:
    rows = read(data, "recall_checks.csv")
    by = defaultdict(dict)
    for r in rows:
        by[r["workload_session"]][r["needle"]] = r["mentioned"] == "True"
    return [{"session": s, "expected": RECALL_CHECKS.get(s, []), "mentioned": hits, "all": all(hits.values())}
            for s, hits in by.items()]


def background_review_cost(data: Path) -> dict:
    usage = read(data, "model_usage.csv")
    by_task = Counter()
    calls = Counter()
    for u in usage:
        by_task[u["task"]] += int(_num(u["input_tokens"]) + _num(u["output_tokens"]))
        calls[u["task"]] += int(_num(u["api_call_count"]))
    total = sum(by_task.values())
    return {"tokens_by_task": dict(by_task), "api_calls_by_task": dict(calls),
            "share_not_main": round(1 - by_task.get("main", 0) / total, 3) if total else None}


# ---------------------------------------------------------------- 3. the shared-metrics view

def shared_metrics_view(data: Path) -> list[dict]:
    rows = []
    for r in read(data, "shared_metrics_counters.csv"):
        if r["metric"].startswith(LOOP_METRICS):
            rows.append({"metric": r["metric"], "dimensions": json.loads(r["dimensions"]), "value": _num(r["value"])})
    return rows


def foreground_vs_shared(data: Path) -> dict:
    """The same skill and memory activity, counted two ways: in the sessions the user saw (state.db) and in the
    shared-metrics counters (which also count background review and curator work, with no field to separate them
    for skills; memory ops carry `origin`)."""
    skills = read(data, "skill_events.csv")
    custom = {r["skill"] for r in read(data, "skills_on_disk.csv")}
    fg_loads = sum(1 for e in skills if e["action"] == "view" and e["skill"] in custom)
    fg_changes = sum(1 for e in skills if e["action"] in ("create", "patch", "edit") and e["skill"] in custom)
    fg_memory = len(read(data, "memory_events.csv"))
    sm = shared_metrics_view(data)
    sm_loads = sum(r["value"] for r in sm if r["metric"] == "hermes.skill.load.count" and r["dimensions"].get("skill_name") == "custom")
    sm_reuse_after_patch = sum(r["value"] for r in sm if r["metric"] == "hermes.skill.load.count"
                               and r["dimensions"].get("post_patch_state") == "reused_after_patch")
    sm_changes = sum(r["value"] for r in sm if r["metric"] == "hermes.skill.lifecycle.count")
    sm_memory = sum(r["value"] for r in sm if r["metric"] == "hermes.memory.op.count")
    return {"custom_skill_loads": {"in_user_sessions": fg_loads, "shared_metrics": int(sm_loads),
                                   "outside_user_sessions": int(sm_loads - fg_loads)},
            "custom_skill_reused_after_patch_shared_metrics": int(sm_reuse_after_patch),
            "skill_changes": {"in_user_sessions_calls": fg_changes, "shared_metrics_successful": int(sm_changes)},
            "memory_ops": {"in_user_sessions": fg_memory, "shared_metrics": int(sm_memory)}}


def recall_paths(data: Path) -> list[dict]:
    return [{k: (v == "True" if v in ("True", "False") else v) for k, v in r.items()}
            for r in read(data, "recall_paths.csv")]


def build(data: Path, runs: list[dict]) -> dict:
    sessions = read(data, "sessions.csv")
    turns = read(data, "workload_turns.csv")
    return {
        "workload": {"sessions": len({t["workload_session"] for t in turns}), "turns": len(turns),
                     "timed_out_turns": sum(t["timed_out"] == "True" for t in turns),
                     "hermes_sessions_in_window": len(sessions)},
        "overcount": overcount(data),
        "loop": loop_pairs(data, runs),
        "recall": recall(data),
        "recall_paths": recall_paths(data),
        "foreground_vs_shared": foreground_vs_shared(data),
        "review_cost": background_review_cost(data),
        "skills_on_disk": [r["skill"] for r in read(data, "skills_on_disk.csv")],
        "shared_metrics": shared_metrics_view(data),
    }
