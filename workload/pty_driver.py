"""Drive real interactive Hermes sessions: the classic CLI in a Windows pseudo-terminal (pywinpty),
one process per workload session, turns typed like a person would type them.

A turn is done when state.db shows a final assistant message (no tool calls) newer than the turn's
send time and the transcript has been quiet for a few seconds. After the last turn the process stays
open for `linger` seconds so Hermes's background memory/skill review can run, then /exit.
Run with the Hermes environment's Python (it has winpty): see run_pty.py.
"""
from __future__ import annotations

import json
import os
import sqlite3
import sys
import threading
import time
from pathlib import Path

from winpty import PtyProcess

REPO = Path(os.environ["HERMES_REPO"])  # your hermes-agent checkout
HOME = Path(os.environ["HERMES_HOME"])
WS = Path(__file__).parent
DB = HOME / "state.db"


def db():
    return sqlite3.connect(f"file:{DB.as_posix()}?mode=ro", uri=True, timeout=30)


def latest_session_after(t: float) -> str | None:
    with db() as con:
        row = con.execute("select id from sessions where started_at >= ? order by started_at desc limit 1", (t,)).fetchone()
    return row[0] if row else None


def turn_done(session_id: str, sent_at: float) -> bool:
    with db() as con:
        last = con.execute("select max(timestamp) from messages where session_id = ?", (session_id,)).fetchone()[0]
        final = con.execute(
            "select count(*) from messages where session_id = ? and role = 'assistant' and timestamp > ?"
            " and (tool_calls is null or tool_calls = '' or tool_calls = '[]') and active = 1",
            (session_id, sent_at)).fetchone()[0]
    return bool(final) and last is not None and time.time() - last > 8


AGENT_LOG = HOME / "logs" / "agent.log"


def wait_for_review(log_offset: int, think: float = 20, cap: float = 300) -> str:
    """Pause like a person reading the answer. If Hermes forked a background review after the turn,
    wait for it to finish (a new user message cancels a running review as 'superseded')."""
    time.sleep(think)
    deadline = time.time() + cap
    while True:
        with AGENT_LOG.open("rb") as f:
            f.seek(log_offset)
            new = f.read().decode("utf-8", "replace")
        if "bg-review" not in new and "background review" not in new.lower():
            return "no_review"
        if "Background review complete" in new:
            return "review_complete"
        if time.time() > deadline:
            return "review_still_running"
        time.sleep(5)


def run_session(s: dict, log: Path) -> None:
    env = dict(os.environ)
    pty = PtyProcess.spawn([sys.executable, "hermes", "chat", "--cli", "--in", str(WS)], cwd=str(REPO), env=env,
                           dimensions=(50, 160))
    screen: list[str] = []
    threading.Thread(target=lambda: [screen.append(pty.read(4096)) for _ in iter(int, 1) if pty.isalive()],
                     daemon=True).start()
    started = time.time()
    time.sleep(25)  # banner, config, first prompt
    sid = None
    for i, turn in enumerate(s["turns"], 1):
        sent = time.time()
        pty.write(turn + "\r")
        deadline = sent + s.get("turn_timeout", 1500)
        while time.time() < deadline:
            time.sleep(5)
            sid = sid or latest_session_after(started - 5)
            if sid and turn_done(sid, sent):
                break
        row = {"session": s["id"], "turn": i, "hermes_session": sid, "seconds": round(time.time() - sent),
               "timed_out": time.time() >= deadline, "finished": time.strftime("%Y-%m-%dT%H:%M:%S")}
        offset = AGENT_LOG.stat().st_size
        row["after_turn"] = wait_for_review(offset)
        with log.open("a", encoding="utf-8") as f:
            f.write(json.dumps(row) + "\n")
        print(json.dumps(row), flush=True)
    time.sleep(s.get("linger", 150))  # background review runs after the turn on its own thread
    pty.write("/exit\r")
    time.sleep(15)
    if pty.isalive():
        pty.terminate(force=True)
    (WS / "screens").mkdir(exist_ok=True)
    (WS / "screens" / f"{s['id']}.txt").write_text("".join(screen), encoding="utf-8", errors="replace")


def main() -> None:
    workload = json.loads((WS / sys.argv[1]).read_text(encoding="utf-8"))
    only = set(sys.argv[2:])
    log = WS / "runs.jsonl"
    done = {json.loads(l)["session"] for l in log.read_text(encoding="utf-8").splitlines()} if log.exists() else set()
    for s in workload:
        if s["id"] in done or (only and s["id"] not in only):
            continue
        run_session(s, log)


if __name__ == "__main__":
    main()
