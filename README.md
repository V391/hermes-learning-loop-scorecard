# Is the Hermes learning loop working?

## What this is

Hermes Agent sells one idea above the rest: it learns. It writes skills as it works, remembers what you tell it, and the next time the same task comes up it should be faster. This repo measures whether that happens, on real Hermes sessions, and checks what Nous's own shared metrics would report about the same sessions.

I installed Hermes (main @ `ff1855b`), signed it into Nous Portal on the free tier, and ran 6 interactive CLI sessions (13 turns) of everyday analytics work where tasks come back in later sessions. Then I read Hermes's own stores, `state.db` and the shared-metrics counters it collects locally (sending to Nous stayed off), counting every message and tool call once.

![How it was built and what it found](docs/overview.png)

## What it found

| | Finding | Number | Where it comes from |
|---|---|---|---|
| Capture | "Remember these rules from now on" produced no memory write, in the session or later | 0 memory ops, foreground and shared metrics | `memory_events.csv`, `hermes.memory.op.count` |
| Capture | A skill was saved only when I asked for it; the retention task, asked again two sessions later, got none | 1 skill (`weekly-funnel`), on request | `skill_events.csv` |
| Recall | The repeat funnel session never loaded the saved skill. It typed `skills_list` into the shell, then re-ran a script an earlier session left in the folder | 0 skill loads in the repeat | `recall_paths.csv` |
| Recall | The rules were recalled correctly, through session search, not memory | 2 of 2 rules named | `recall_checks.csv` |
| Payoff | Repeats were much cheaper: 56% and 21% of the first run's tool calls, 41% and 48% of the time. The saving came from files on disk, not from skills or memory | 25 to 14 calls, 33 to 7 calls | `scorecard.json` `loop` |
| Cost | Background review ran and spent 15% of all tokens. Its output was skill patches, no memory | 934,699 of 6,111,712 tokens | `model_usage.csv` |
| Telemetry | Shared metrics counted 8 loads of the custom skill and 3 "reused after patch". The user's sessions loaded it twice. The rest were background review loads, and `hermes.skill.load` has no field to tell them apart (`hermes.memory.op.count` does: `origin`) | 8 vs 2 loads, 11 vs 5 changes | `foreground_vs_shared` |
| Insights | `hermes insights` counts every stored copy of a message after compaction and rewinds | 877 counted, 455 real (1.93x); `terminal` 152 vs 69 | `message_counts.csv`, `tool_call_counts.csv` |

The short answer: the loop fires, but in these sessions it did not reach the user. Memory was never written, the one saved skill was never loaded when the task came back, and the repeats got faster for a reason the loop gets no credit for. The shared metrics, read on their own, would say the opposite: a skill created, reused 8 times, 3 of them after a patch.

## What I would change

1. **Add `origin` to `hermes.skill.load` and `hermes.skill.lifecycle`** (`foreground`, `background_review`, `curator`), the way `hermes.memory.op.count` already has it. Without it, skill reuse in this run reads 4x what the user's sessions did, and "is the loop helping users" cannot be answered from the aggregate data.
2. **Let an explicit "remember this" reach memory in a short session.** The memory review runs every 10 user turns (`memory.nudge_interval`, `hermes_cli/config_defaults.py:1272`) and every session here had 3 turns or fewer. How common that is can be read today from the turn bucket on `hermes.session.count`.
3. **Define skill-to-outcome attribution with a foreground condition.** The shared-metrics doc lists task-outcome attribution after a patch as deferred. A task should count as skill-assisted only if a custom skill loaded in the foreground before its first tool call; then compare tool-call buckets and outcomes against unassisted tasks of the same profile. This run shows why the condition matters: both repeats got cheaper with no skill loaded at all.
4. **Port the insights fix.** Open PR [#136860](https://github.com/NousResearch/hermes-agent/pull/136860) uses the right definition (visible rows, one per `message_uid`, the same one this repo's collector uses), but it edits SQL in `agent/insights.py`; on main that SQL now lives in `persistence/sqlite/conversation/usage_analytics.py`, so it no longer applies. On this data the fix takes assistant messages from 415 to 208.

## How to run it

```bash
pip install -r requirements.txt
python run.py
```

That rebuilds `results/` and `docs/overview.png` from the committed `data/` and runs the tests. To score your own Hermes profile:

```bash
python run.py --collect <HERMES_HOME> --workspace <folder the sessions worked in> --since <epoch>
```

`results/scorecard.md` has every table; `results/scorecard.json` is the source of every number in this README.

## Setup

- **Model:** `upstage/solar-mini4:free` through Nous Portal, picked at `hermes setup --portal`. A stronger model may save and load skills more often; the measurement works the same.
- **Sessions:** the interactive CLI (`hermes chat --cli`) in a pseudo-terminal, turns typed one after another, with a pause after each turn until any background review finished. A first pass without the pause is kept in `workload/runs_no_pause.jsonl`: there the review started and was cancelled as "superseded" by the next message.
- **Folder:** all sessions shared one working folder, so earlier sessions' scripts were there to re-read. That is how Hermes is normally used, and it is the confound the attribution proposal is about.
- **Data:** `events.csv` is labelled sample product data (`workload/make_events.py`, seed 7). Nothing in `data/` holds message, prompt or tool text: counts, timestamps, tool names, the skill name the agent created, and session ids hashed to 10 characters.

`HOW-IT-WAS-BUILT.md` has every step from an empty folder.
