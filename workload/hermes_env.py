"""The Hermes environment for the workload drivers (`hermes_env()`), plus the ACP client tried first.

The sessions in runs.jsonl were driven by pty_driver.py (the interactive CLI in a pseudo-terminal).
The ACP client below (`Acp`, `main`) was the first attempt: on this Windows install `session/new`
never answered after the agent was built, so it was not used for any recorded session. It stays
here because `hermes_env()` is shared.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

REPO = Path(os.environ["HERMES_REPO"])  # your hermes-agent checkout
HERMES_HOME = Path(os.environ["HERMES_HOME"])
BOOT_PY = Path(os.environ["HERMES_BOOT_PYTHON"])  # the pm-managed python under HERMES_HOME/tools
WS = Path(__file__).parent


def hermes_env() -> dict[str, str]:
    env = dict(os.environ, HERMES_HOME=str(HERMES_HOME), HERMES_RUNTIME_DIR=str(HERMES_HOME / "tools"),
               PYTHONPATH=str(REPO),
               PYTHONIOENCODING="utf-8")
    composed = json.loads(subprocess.check_output([str(BOOT_PY), "-m", "pm.environments"], cwd=REPO, env=env))
    env.pop("PYTHONPATH", None)
    env.update({k: str(v) for k, v in composed.items()})
    # Popen resolves a bare "python" against the PARENT's PATH on Windows, which finds the system
    # interpreter; resolve it against the Hermes environment's PATH instead.
    import shutil
    env["PYTHON"] = env.get("PYTHON") or shutil.which("python", path=env["PATH"]) or "python"
    return env


class Acp:
    def __init__(self, env: dict[str, str]):
        py = env.get("PYTHON") or "python"
        self.proc = subprocess.Popen([py, "hermes", "acp", "--accept-hooks"], cwd=REPO, env=env,
                                     stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                     text=True, encoding="utf-8", bufsize=1)
        self.next_id = 0
        self.pending: dict[int, dict] = {}
        self.cv = threading.Condition()
        self.text: list[str] = []
        self.tools: list[str] = []
        threading.Thread(target=self._read, daemon=True).start()

    def _send(self, msg: dict) -> None:
        self.proc.stdin.write(json.dumps(msg) + "\n")
        self.proc.stdin.flush()

    def _read(self) -> None:
        for line in self.proc.stdout:
            try:
                msg = json.loads(line)
            except json.JSONDecodeError:
                continue
            if "method" in msg and "id" in msg:  # a request from the agent
                self._answer(msg)
            elif "method" in msg:  # a notification
                self._note(msg)
            else:
                with self.cv:
                    self.pending[msg["id"]] = msg
                    self.cv.notify_all()

    def _answer(self, msg: dict) -> None:
        if msg["method"] == "session/request_permission":
            opts = msg["params"].get("options") or []
            allow = next((o for o in opts if str(o.get("kind", "")).startswith("allow")), opts[0] if opts else None)
            result = {"outcome": {"outcome": "selected", "optionId": allow["optionId"]}} if allow else \
                {"outcome": {"outcome": "cancelled"}}
            self._send({"jsonrpc": "2.0", "id": msg["id"], "result": result})
        else:
            self._send({"jsonrpc": "2.0", "id": msg["id"], "error": {"code": -32601, "message": "not supported"}})

    def _note(self, msg: dict) -> None:
        upd = (msg.get("params") or {}).get("update") or {}
        kind = upd.get("sessionUpdate")
        if kind == "agent_message_chunk":
            content = upd.get("content") or {}
            if content.get("type") == "text":
                self.text.append(content.get("text", ""))
        elif kind == "tool_call":
            self.tools.append(str(upd.get("title") or upd.get("kind") or "tool"))

    def call(self, method: str, params: dict, timeout: float = 3600) -> dict:
        self.next_id += 1
        rid = self.next_id
        self._send({"jsonrpc": "2.0", "id": rid, "method": method, "params": params})
        deadline = time.time() + timeout
        with self.cv:
            while rid not in self.pending:
                if not self.cv.wait(timeout=max(0.1, deadline - time.time())) and time.time() >= deadline:
                    raise TimeoutError(method)
            msg = self.pending.pop(rid)
        if "error" in msg:
            raise RuntimeError(f"{method}: {msg['error']}")
        return msg["result"]

    def close(self, linger: float) -> None:
        time.sleep(linger)  # let a forked background review finish before the process ends
        self.proc.stdin.close()
        try:
            self.proc.wait(timeout=120)
        except subprocess.TimeoutExpired:
            self.proc.kill()


def main(workload_path: Path, only: set[str] | None = None) -> None:
    sessions = json.loads(workload_path.read_text(encoding="utf-8"))
    log = WS / "runs.jsonl"
    done = {json.loads(l)["session"] for l in log.read_text(encoding="utf-8").splitlines()} if log.exists() else set()
    env = hermes_env()
    for s in sessions:
        if s["id"] in done or (only and s["id"] not in only):
            continue
        acp = Acp(env)
        acp.call("initialize", {"protocolVersion": 1, "clientCapabilities": {}}, timeout=300)
        sid = acp.call("session/new", {"cwd": str(WS), "mcpServers": []}, timeout=300)["sessionId"]
        for i, turn in enumerate(s["turns"]):
            acp.text, acp.tools = [], []
            t0 = time.time()
            try:
                res = acp.call("session/prompt", {"sessionId": sid, "prompt": [{"type": "text", "text": turn}]})
                stop = res.get("stopReason")
            except (RuntimeError, TimeoutError) as e:
                stop = f"error: {e}"
            answer = "".join(acp.text)
            (WS / "answers").mkdir(exist_ok=True)
            (WS / "answers" / f"{s['id']}_t{i + 1}.md").write_text(f"> {turn}\n\n{answer}", encoding="utf-8")
            row = {"session": s["id"], "turn": i + 1, "acp_session": sid, "seconds": round(time.time() - t0),
                   "stop": stop, "tool_calls": len(acp.tools), "finished": time.strftime("%Y-%m-%dT%H:%M:%S")}
            with log.open("a", encoding="utf-8") as f:
                f.write(json.dumps(row) + "\n")
            print(json.dumps(row), flush=True)
        acp.close(linger=s.get("linger", 90))


if __name__ == "__main__":
    main(WS / sys.argv[1], set(sys.argv[2:]) or None)
