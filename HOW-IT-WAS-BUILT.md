# How it was built

In the order it was done, on Windows 11, 28 Nov 2026.

## 1. Read Hermes first

- Cloned `NousResearch/hermes-agent` at main `ff1855b`.
- Read how insights counts: `persistence/sqlite/conversation/usage_analytics.py` (`_GET_MESSAGE_STATS_*`, `_GET_TOOL_CALLS_*`, `_GET_SKILL_CALLS_*`) counts every row of `messages`, including compaction-archived (`active = 0, compacted = 1`) and rewound (`active = 0, compacted = 0`) copies. Issue #136585 describes the same thing.
- Read `website/docs/developer-guide/relay-shared-metrics.md`: the shared-metrics counters, `hermes.skill.load` / `hermes.skill.lifecycle` (no origin field) and `hermes.memory.op.count` (has `origin`), and the note that task-outcome attribution after a patch is deferred.
- Read `agent/background_review.py:304-326`: the background review is off for one-shot `chat -q` runs, so the sessions had to be interactive.

## 2. Install and connect Hermes

```powershell
.\setup-hermes.ps1 -RuntimeOnly        # in the hermes-agent checkout
hermes setup --portal                  # Nous Portal sign-in, free model upstage/solar-mini4:free
```

Config changes in the profile's `config.yaml`:

```yaml
telemetry:
  shared_metrics:
    enabled: true    # collect locally
    send: false      # nothing leaves the machine
compression:
  threshold_tokens: 22000   # a cost-conscious setting; makes compaction happen in short sessions
```

## 3. Run the workload

- `workload/make_events.py` writes `events.csv` (32,614 sample events, seed 7) into the working folder.
- `workload/workload.json` holds the 6 sessions and their 13 prompts. Two tasks repeat (retention A then C, funnel B then E); session F asks back the rules given in A.
- `workload/run_pty.py workload.json` runs `workload/pty_driver.py` with Hermes's own environment (`hermes_env.py`, which needs `HERMES_REPO`, `HERMES_HOME`, `HERMES_BOOT_PYTHON`). Each session is `hermes chat --cli` in a pseudo-terminal (pywinpty, shipped in Hermes's environment). A turn ends when `state.db` holds a final assistant message newer than the prompt and the transcript has been quiet for 8 seconds; then the driver waits for any background review to finish before the next turn.
- Output: `workload/runs.jsonl`, one line per turn (session, turn, Hermes session id, seconds, what happened after the turn).

## 4. Collect

```bash
python run_collect.py <HERMES_HOME> --runs workload/runs.jsonl --since <workload start epoch> --workspace <working folder>
```

`src/scorecard/collect.py` opens `state.db` and `telemetry/shared_metrics/metrics.sqlite3` read-only and writes `data/`:

| File | What | Rule |
|---|---|---|
| `message_counts.csv` | per role: rows insights counts, visible rows, logical messages, archived, rewound | logical = visible (`active = 1 OR compacted = 1`), one per `message_uid` |
| `tool_call_counts.csv`, `calls.csv` | tool calls, all rows vs logical | one per (session, message uid, tool, skill, action) |
| `skill_events.csv`, `memory_events.csv` | skill create/patch/view and memory ops, logical | skill names only for skills the agent created |
| `recall_paths.csv`, `recall_checks.csv` | how each session reached earlier work; whether the recall answer names each rule | booleans only |
| `model_usage.csv` | tokens and calls per session and task (main, background_review, compression...) | from `session_model_usage` |
| `shared_metrics_counters.csv` | every local shared-metrics counter | already aggregate by design |

## 5. Score, render, test

```bash
python run.py
```

- `run_score.py` builds `results/scorecard.json` (`src/scorecard/score.py`): overcount, the loop per repeated task, recall paths, background review cost, and the same skill and memory activity counted in the user's sessions vs in shared metrics.
- `run_render.py` writes `results/scorecard.md`, `results/facts.json` and `docs/overview.png` from that JSON only.
- `tests/` checks the counting rules on a small `state.db` with carried compaction copies and a rewound turn, and the foreground vs shared-metrics split.

## 6. The insights fix PR

- Fetched PR #136860 into a worktree. Its definition matches the collector's (visible rows, `COUNT(DISTINCT COALESCE(m.message_uid, 'row:' || m.id))`).
- Its base is main of 9 Oct 2026; it edits the SQL in `agent/insights.py`, which on current main only calls `analytics.insight_*` from `persistence/sqlite/conversation/usage_analytics.py`. It needs porting before it can merge.
