"""The collector counts each logical message and call once, the way Hermes's own display readers do."""
import json
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from scorecard.collect import (  # noqa: E402
    count_calls, insights_message_stats, message_counts, skill_events, tool_calls)

# The columns these queries read, as in persistence/sqlite/_schema_ddl.py.
DDL = """
CREATE TABLE sessions (id TEXT PRIMARY KEY, source TEXT, started_at REAL, ended_at REAL, message_count INT,
  tool_call_count INT, api_call_count INT, input_tokens INT, output_tokens INT, cache_read_tokens INT,
  parent_session_id TEXT);
CREATE TABLE messages (id INTEGER PRIMARY KEY AUTOINCREMENT, session_id TEXT, role TEXT, content TEXT,
  tool_calls TEXT, tool_name TEXT, timestamp REAL, active INT DEFAULT 1, compacted INT DEFAULT 0, message_uid TEXT);
"""


def _call(name, args):
    return json.dumps([{"id": "c", "type": "function", "function": {"name": name, "arguments": json.dumps(args)}}])


def make_db() -> sqlite3.Connection:
    con = sqlite3.connect(":memory:")
    con.row_factory = sqlite3.Row
    con.executescript(DDL)
    con.execute("INSERT INTO sessions (id, source, started_at) VALUES ('s1', 'cli', 100)")
    create = _call("skill_manage", {"operations": [{"name": "weekly-retention", "action": "create", "content": "x"}]})
    view = _call("skill_view", {"name": "weekly-retention"})
    rows = [
        # uid, role, tool_calls, active, compacted
        ("u1", "user", None, 1, 0),
        ("a1", "assistant", create, 1, 0),
        ("t1", "tool", None, 1, 0),
        # compaction archived a1/t1 and re-inserted carried copies: same uid, new rows
        ("a1", "assistant", create, 0, 1),
        ("t1", "tool", None, 0, 1),
        ("a2", "assistant", view, 1, 0),
        # an undone turn: rewound, invisible
        ("a3", "assistant", view, 0, 0),
    ]
    for i, (uid, role, calls, active, compacted) in enumerate(rows):
        con.execute("INSERT INTO messages (session_id, role, tool_calls, timestamp, active, compacted, message_uid)"
                    " VALUES ('s1', ?, ?, ?, ?, ?, ?)", (role, calls, 100 + i, active, compacted, uid))
    return con


def test_insights_query_counts_every_generation():
    stats = insights_message_stats(make_db())
    assert (stats["user_messages"], stats["assistant_messages"], stats["tool_messages"]) == (1, 4, 2)


def test_logical_count_dedupes_carried_copies_and_drops_rewound_rows():
    by_role = {r["role"]: r for r in message_counts(make_db())}
    assert by_role["assistant"]["rows_all"] == 4
    assert by_role["assistant"]["visible_rows"] == 3
    assert by_role["assistant"]["logical_messages"] == 2
    assert by_role["assistant"]["rewound_rows"] == 1
    assert by_role["tool"]["logical_messages"] == 1


def test_skill_calls_counted_once_per_message():
    counts = count_calls(tool_calls(make_db()))
    assert counts["skill_manage"] == {"rows_all": 2, "visible_rows": 2, "logical_calls": 1}
    assert counts["skill_view"] == {"rows_all": 2, "visible_rows": 1, "logical_calls": 1}


def test_skill_events_are_logical_and_ordered():
    events = skill_events(tool_calls(make_db()))
    assert [(e["skill"], e["action"]) for e in events] == [("weekly-retention", "create"), ("weekly-retention", "view")]


def test_legacy_flat_skill_manage_shape_is_read():
    con = make_db()
    con.execute("INSERT INTO messages (session_id, role, tool_calls, timestamp, message_uid) VALUES ('s1', 'assistant', ?, 200, 'a9')",
                (_call("skill_manage", {"name": "weekly-retention", "action": "patch"}),))
    assert ("weekly-retention", "patch") in [(e["skill"], e["action"]) for e in skill_events(tool_calls(con))]
