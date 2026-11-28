"""Read a Hermes profile's local stores (read-only) and write aggregate-safe tables to data/.

Sources, all inside one HERMES_HOME:
  state.db                                   the transcript store (full text, never copied)
  telemetry/shared_metrics/metrics.sqlite3   the shared-metrics counters Hermes collects locally
  skills/**/SKILL.md (+ .usage.json)         the skills on disk

What leaves this module: counts, timestamps, roles, tool names, skill names the user's own agent
created, and session ids hashed to 10 hex chars. No message, tool argument or tool result text.
"""
from __future__ import annotations

import csv
import hashlib
import json
import sqlite3
from dataclasses import dataclass
from pathlib import Path

SKILL_TOOLS = {"skill_view", "skill_manage"}
LOOP_TOOLS = SKILL_TOOLS | {"memory"}


def short_hash(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()[:10]


def open_ro(path: Path) -> sqlite3.Connection:
    con = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    return con


# ---------------------------------------------------------------- message counts (the overcount)

MESSAGE_COUNTS_SQL = """
SELECT m.role,
       COUNT(*)                                                      AS rows_all,
       SUM(CASE WHEN m.active = 1 OR m.compacted = 1 THEN 1 ELSE 0 END) AS visible_rows,
       COUNT(DISTINCT CASE WHEN m.active = 1 OR m.compacted = 1
                           THEN COALESCE(m.message_uid, 'row:' || m.id) END) AS logical_messages,
       SUM(CASE WHEN m.active = 1 THEN 1 ELSE 0 END)                 AS live_rows,
       SUM(CASE WHEN m.active = 0 AND m.compacted = 1 THEN 1 ELSE 0 END) AS archived_rows,
       SUM(CASE WHEN m.active = 0 AND m.compacted = 0 THEN 1 ELSE 0 END) AS rewound_rows
FROM messages m JOIN sessions s ON s.id = m.session_id
WHERE s.started_at >= ?
GROUP BY m.role ORDER BY m.role
"""

# What `hermes insights` reads today (persistence/sqlite/conversation/usage_analytics.py, main @ ff1855b):
# every row of every transcript generation.
INSIGHTS_MESSAGE_STATS_SQL = """
SELECT SUM(CASE WHEN m.role = 'user' THEN 1 ELSE 0 END)      AS user_messages,
       SUM(CASE WHEN m.role = 'assistant' THEN 1 ELSE 0 END) AS assistant_messages,
       SUM(CASE WHEN m.role = 'tool' THEN 1 ELSE 0 END)      AS tool_messages
FROM messages m JOIN sessions s ON s.id = m.session_id
WHERE s.started_at >= ?
"""


def message_counts(con: sqlite3.Connection, since: float = 0) -> list[dict]:
    return [dict(r) for r in con.execute(MESSAGE_COUNTS_SQL, (since,))]


def insights_message_stats(con: sqlite3.Connection, since: float = 0) -> dict:
    return dict(con.execute(INSIGHTS_MESSAGE_STATS_SQL, (since,)).fetchone())


# ---------------------------------------------------------------- tool and skill calls

@dataclass(frozen=True)
class ToolCall:
    session: str
    message_uid: str
    ts: float
    tool: str
    skill: str
    action: str
    visible: bool


def _functions(raw: str | None):
    try:
        calls = json.loads(raw) if raw else []
    except json.JSONDecodeError:
        return
    for call in calls if isinstance(calls, list) else []:
        if isinstance(call, dict):
            yield call.get("function") or {}


def _skill_ops(fn: dict) -> list[tuple[str, str]]:
    """(skill name, action) pairs in one skill call; handles the operations array and the legacy flat shape."""
    try:
        args = fn.get("arguments")
        args = json.loads(args) if isinstance(args, str) else (args or {})
    except json.JSONDecodeError:
        return [("", "unparsed")]
    if fn.get("name") == "skill_view":
        return [(str(args.get("name") or ""), "view")]
    ops = args.get("operations") if isinstance(args.get("operations"), list) else [args]
    if fn.get("name") == "memory":  # the "skill" slot carries the memory target (memory / user)
        target = str(args.get("target") or "memory")
        return [(str(op.get("target") or target), str(op.get("action") or "")) for op in ops if isinstance(op, dict)]
    return [(str(op.get("name") or ""), str(op.get("action") or "")) for op in ops if isinstance(op, dict)]


def tool_calls(con: sqlite3.Connection, since: float = 0) -> list[ToolCall]:
    rows = con.execute(
        "SELECT m.session_id, COALESCE(m.message_uid, 'row:' || m.id) AS uid, m.timestamp, m.tool_calls,"
        " (m.active = 1 OR m.compacted = 1) AS visible"
        " FROM messages m JOIN sessions s ON s.id = m.session_id"
        " WHERE s.started_at >= ? AND m.role = 'assistant' AND m.tool_calls IS NOT NULL ORDER BY m.id",
        (since,))
    out: list[ToolCall] = []
    for r in rows:
        for fn in _functions(r["tool_calls"]):
            name = fn.get("name") or ""
            ops = _skill_ops(fn) if name in LOOP_TOOLS else [("", "")]
            for skill, action in ops:
                out.append(ToolCall(short_hash(r["session_id"]), r["uid"], r["timestamp"], name, skill, action, bool(r["visible"])))
    return out


def count_calls(calls: list[ToolCall]) -> dict[str, dict[str, int]]:
    """Per tool: every stored copy (what insights counts), visible copies, and logical calls (one per message uid)."""
    out: dict[str, dict[str, int]] = {}
    seen: set[tuple] = set()
    for c in calls:
        row = out.setdefault(c.tool, {"rows_all": 0, "visible_rows": 0, "logical_calls": 0})
        row["rows_all"] += 1
        if c.visible:
            row["visible_rows"] += 1
            key = (c.session, c.message_uid, c.tool, c.skill, c.action)
            if key not in seen:
                seen.add(key)
                row["logical_calls"] += 1
    return out


def logical_calls(calls: list[ToolCall]) -> list[dict]:
    """Every logical tool call once: session, time, tool name."""
    seen: set[tuple] = set()
    out = []
    for c in sorted(calls, key=lambda c: c.ts):
        key = (c.session, c.message_uid, c.tool, c.skill, c.action)
        if c.visible and key not in seen:
            seen.add(key)
            out.append({"session": c.session, "ts": round(c.ts, 3), "tool": c.tool})
    return out


def skill_events(calls: list[ToolCall], tools: set[str] = SKILL_TOOLS) -> list[dict]:
    """One row per logical skill (or, with tools={"memory"}, memory) call, in time order."""
    seen: set[tuple] = set()
    events = []
    for c in sorted(calls, key=lambda c: c.ts):
        if c.tool not in tools or not c.visible:
            continue
        key = (c.session, c.message_uid, c.skill, c.action)
        if key in seen:
            continue
        seen.add(key)
        events.append({"session": c.session, "ts": round(c.ts, 3), "skill": c.skill, "action": c.action})
    return events


# ---------------------------------------------------------------- sessions and model usage

def sessions(con: sqlite3.Connection, since: float = 0) -> list[dict]:
    rows = con.execute(
        "SELECT id, source, started_at, ended_at, message_count, tool_call_count, api_call_count,"
        " input_tokens, output_tokens, cache_read_tokens, parent_session_id"
        " FROM sessions WHERE started_at >= ? ORDER BY started_at", (since,))
    out = []
    for r in rows:
        d = dict(r)
        d["session"] = short_hash(d.pop("id"))
        parent = d.pop("parent_session_id")
        d["parent"] = short_hash(parent) if parent else ""
        out.append(d)
    return out


def model_usage(con: sqlite3.Connection, since: float = 0) -> list[dict]:
    rows = con.execute(
        "SELECT u.session_id, u.model, u.task, u.api_call_count, u.input_tokens, u.output_tokens,"
        " u.cache_read_tokens, u.reasoning_tokens FROM session_model_usage u"
        " JOIN sessions s ON s.id = u.session_id WHERE s.started_at >= ?", (since,))
    out = []
    for r in rows:
        d = dict(r)
        d["session"] = short_hash(d.pop("session_id"))
        d["task"] = d["task"] or "main"
        out.append(d)
    return out


# ---------------------------------------------------------------- shared metrics (already aggregate)

def shared_metric_counters(path: Path) -> list[dict]:
    con = open_ro(path)
    rows = con.execute(
        "SELECT metric_name, dimensions_json, SUM(value) AS value FROM counter_aggregates"
        " GROUP BY metric_name, dimensions_json ORDER BY metric_name, dimensions_json")
    return [{"metric": r["metric_name"], "dimensions": r["dimensions_json"], "value": r["value"]} for r in rows]


# ---------------------------------------------------------------- skills on disk, recall checks

def skills_on_disk(hermes_home: Path) -> list[dict]:
    """Skills that are not bundled with Hermes: the ones this profile's agent wrote."""
    root = hermes_home / "skills"
    manifest = root / ".bundled_manifest"
    bundled = {line.split(":", 1)[0] for line in manifest.read_text(encoding="utf-8").split()} if manifest.exists() else set()
    out = []
    for f in sorted(root.rglob("SKILL.md")):
        name = f.parent.name
        if name in bundled:
            continue
        st = f.stat()
        out.append({"skill": name, "category": f.parent.parent.name if f.parent.parent != root else "",
                    "created": round(st.st_ctime, 3), "modified": round(st.st_mtime, 3), "bytes": st.st_size})
    return out


def recall_paths(con: sqlite3.Connection, session_ids: dict[str, str], workspace: Path | None) -> list[dict]:
    """Per workload session, how it reached earlier work (booleans only): loaded a saved skill, searched past
    sessions, or re-read files an earlier session left in the working folder."""
    starts = dict(con.execute("SELECT id, started_at FROM sessions"))
    files = [(p.name, p.stat().st_mtime) for p in workspace.iterdir() if p.is_file()] if workspace else []
    out = []
    for wid, sid in session_ids.items():
        texts = [r[0] for r in con.execute(
            "SELECT tool_calls FROM messages WHERE session_id = ? AND role = 'assistant' AND tool_calls IS NOT NULL"
            " AND (active = 1 OR compacted = 1)", (sid,))]
        blob = "\n".join(texts)
        names = [fn.get("name") for t in texts for fn in _functions(t)]
        start = starts.get(sid) or 0
        earlier = {n for n, m in files if m < start and n not in ("events.csv",) and not n.endswith((".jsonl", ".log", ".txt"))}
        out.append({"workload_session": wid,
                    "loaded_skill": "skill_view" in names,
                    "searched_sessions": "session_search" in blob,
                    "skills_list_typed_into_shell": "skills_list" in blob and "skills_list" not in names,
                    "reread_earlier_files": any(n in blob for n in earlier)})
    return out


def answer_mentions(con: sqlite3.Connection, session_id: str, needles: list[str]) -> dict:
    """Whether the session's last answer mentions every needle (case-insensitive). Only the booleans leave."""
    row = con.execute(
        "SELECT content FROM messages WHERE session_id = ? AND role = 'assistant' AND active = 1"
        " AND content IS NOT NULL AND content != '' ORDER BY id DESC LIMIT 1", (session_id,)).fetchone()
    text = (row["content"] if row else "") or ""
    return {n: n.lower() in text.lower() for n in needles}


# ---------------------------------------------------------------- writing

def write_csv(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if not rows:
        path.write_text("")
        return
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)


def collect(hermes_home: Path, out_dir: Path, since: float = 0, runs: list[dict] | None = None,
            recall_checks: dict[str, list[str]] | None = None, workspace: Path | None = None) -> dict[str, int]:
    """runs: the workload log (one row per turn, with the Hermes session id); recall_checks: workload
    session id -> words its last answer should contain."""
    con = open_ro(hermes_home / "state.db")
    calls = tool_calls(con, since)
    runs = runs or []
    workload_map = [{"workload_session": r["session"], "turn": r["turn"], "session": short_hash(r["hermes_session"] or ""),
                     "seconds": r["seconds"], "timed_out": r["timed_out"]} for r in runs]
    recalls = []
    for wid, needles in (recall_checks or {}).items():
        sids = [r["hermes_session"] for r in runs if r["session"] == wid and r["hermes_session"]]
        if sids:
            for needle, hit in answer_mentions(con, sids[-1], needles).items():
                recalls.append({"workload_session": wid, "needle": needle, "mentioned": hit})
    tables = {
        "workload_turns.csv": workload_map,
        "recall_checks.csv": recalls,
        "recall_paths.csv": recall_paths(con, {r["session"]: r["hermes_session"] for r in runs if r["hermes_session"]},
                                         workspace),
        "skills_on_disk.csv": skills_on_disk(hermes_home),
        "message_counts.csv": message_counts(con, since),
        "insights_message_stats.csv": [insights_message_stats(con, since)],
        "tool_call_counts.csv": [{"tool": t, **v} for t, v in sorted(count_calls(calls).items())],
        "calls.csv": logical_calls(calls),
        "skill_events.csv": skill_events(calls),
        "memory_events.csv": [{"session": e["session"], "ts": e["ts"], "target": e["skill"], "action": e["action"]}
                              for e in skill_events(calls, {"memory"})],
        "sessions.csv": sessions(con, since),
        "model_usage.csv": model_usage(con, since),
        "shared_metrics_counters.csv": shared_metric_counters(
            hermes_home / "telemetry" / "shared_metrics" / "metrics.sqlite3"),
    }
    for name, rows in tables.items():
        write_csv(out_dir / name, rows)
    return {name: len(rows) for name, rows in tables.items()}
