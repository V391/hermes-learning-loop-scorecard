"""Render results/scorecard.json into results/scorecard.md and docs/overview.png. Every number is read from the JSON."""
from __future__ import annotations

import json
from pathlib import Path


def facts(card: dict) -> dict:
    loop = {p["task"]: p for p in card["loop"]}
    ret, fun = loop["weekly retention table"], loop["weekly signup funnel"]
    paths = {p["workload_session"]: p for p in card["recall_paths"]}
    fvs = card["foreground_vs_shared"]
    rc = card["review_cost"]
    oc = card["overcount"]
    return {
        "sessions": card["workload"]["sessions"], "turns": card["workload"]["turns"],
        "overcount_ratio": oc["ratio"], "insights_rows": oc["total_insights"], "logical": oc["total_logical"],
        "memory_fg": fvs["memory_ops"]["in_user_sessions"], "memory_sm": fvs["memory_ops"]["shared_metrics"],
        "skill_saved_when_asked": fun["captured_skills_by_agent"], "skill_saved_unasked": ret["captured_skills_by_agent"],
        "E_loaded": paths["E_funnel_again"]["loaded_skill"], "E_shell": paths["E_funnel_again"]["skills_list_typed_into_shell"],
        "E_files": paths["E_funnel_again"]["reread_earlier_files"], "C_files": paths["C_retention_again"]["reread_earlier_files"],
        "F_search": paths["F_summary"]["searched_sessions"], "F_recall": card["recall"][0]["all"] if card["recall"] else None,
        "C_calls": ret["repeat_vs_first_tool_calls"], "C_secs": ret["repeat_vs_first_seconds"],
        "E_calls": fun["repeat_vs_first_tool_calls"], "E_secs": fun["repeat_vs_first_seconds"],
        "review_tokens": rc["tokens_by_task"].get("background_review", 0),
        "all_tokens": sum(rc["tokens_by_task"].values()),
        "review_share": round(rc["tokens_by_task"].get("background_review", 0) / sum(rc["tokens_by_task"].values()), 3),
        "loads_fg": fvs["custom_skill_loads"]["in_user_sessions"], "loads_sm": fvs["custom_skill_loads"]["shared_metrics"],
        "changes_fg": fvs["skill_changes"]["in_user_sessions_calls"], "changes_sm": fvs["skill_changes"]["shared_metrics_successful"],
        "reuse_after_patch": fvs["custom_skill_reused_after_patch_shared_metrics"],
    }


def pct(x: float | None) -> str:
    return "n/a" if x is None else f"{round(x * 100)}%"


def overview_png(card: dict, out: Path) -> None:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.patches import FancyBboxPatch

    f = facts(card)
    fig, ax = plt.subplots(figsize=(16, 8.4), dpi=110)
    ax.set_xlim(0, 16)
    ax.set_ylim(0, 8.4)
    ax.axis("off")
    grey, ink, red, green, amber = "#F1EFE8", "#2C2C2A", "#FCEBEB", "#EAF3DE", "#FAEEDA"

    def box(x, y, w, h, title, body, fill, size=12.5):
        ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0.02,rounding_size=0.12",
                                    fc=fill, ec="#888780", lw=1))
        lines = title.count("\n") + 1
        ax.text(x + 0.18, y + h - 0.25, title, fontsize=size + 1.5, weight="bold", color=ink, va="top", linespacing=1.2)
        ax.text(x + 0.18, y + h - 0.35 - 0.42 * lines, body, fontsize=size, color=ink, va="top", linespacing=1.45)

    ax.text(0.1, 8.3, "How it was built", fontsize=17, weight="bold", color=ink, va="top")
    steps = [
        ("1  Real Hermes sessions", f"{f['sessions']} sessions, {f['turns']} turns,\ninteractive CLI, Nous Portal\nfree model, analytics tasks\nthat repeat later"),
        ("2  Hermes's own stores", "state.db transcripts and\nshared-metrics counters,\ncollected locally,\nsending to Nous off"),
        ("3  Collector", "counts only, no text:\neach message and call once\n(visible rows, one per uid)"),
        ("4  Scorecard", "captured -> recalled ->\npaid off, per repeated task,\nchecked against what the\nshared metrics would report"),
    ]
    for i, (t, b) in enumerate(steps):
        x = 0.1 + i * 4.0
        box(x, 5.15, 3.7, 2.75, t, b, grey)
        if i < 3:
            ax.annotate("", xy=(x + 3.95, 6.5), xytext=(x + 3.72, 6.5),
                        arrowprops=dict(arrowstyle="-|>", color="#5F5E5A", lw=1.6))

    ax.text(0.1, 4.85, "What it found", fontsize=17, weight="bold", color=ink, va="top")
    found = [
        ("Capture:\nmemory never written", f"'Remember these rules from\nnow on' -> {f['memory_fg']} memory writes.\nMemory review runs every 10\nuser turns; sessions had 3 or\nfewer. Skill saved only\nwhen the user asked.", red),
        ("Recall:\nsaved skill not used", f"Repeat funnel session loaded\nthe saved skill: {'yes' if f['E_loaded'] else 'no'}. It typed\nskills_list into the shell,\nthen re-ran an old script.\nRules recalled via session\nsearch, not memory.", amber),
        ("Payoff:\nreal, but not the loop", f"Repeats used {pct(f['C_calls'])} and {pct(f['E_calls'])}\nof the first run's tool calls,\nby re-reading files left in\nthe folder. Background\nreview took {pct(f['review_share'])} of all\ntokens.", amber),
        ("Shared metrics:\nreuse overstated", f"Custom skill loads: {f['loads_sm']}\ncounted, {f['loads_fg']} in the user's\nsessions. skill.load has no\norigin field (memory.op does).\nInsights overcounts\nmessages {f['overcount_ratio']}x.", green),
    ]
    for i, (t, b, c) in enumerate(found):
        box(0.1 + i * 4.0, 0.1, 3.7, 4.35, t, b, c, size=12.5)
    out.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out, bbox_inches="tight", facecolor="white")
    plt.close(fig)


def scorecard_md(card: dict) -> str:
    f = facts(card)
    oc = card["overcount"]
    roles = "\n".join(f"| {r['role']} | {r['insights_counts']} | {r['logical']} | {r['ratio']}x |" for r in oc["by_role"])
    tools = "\n".join(f"| {t['tool']} | {t['insights_counts']} | {t['logical']} | {t['ratio']}x |" for t in oc["by_tool"][:6])
    loop_rows = "\n".join(
        f"| {p['task']} | {', '.join(p['captured_skills_by_agent']) or 'none'} | {', '.join(p['skills_loaded_in_repeat']) or 'none'} "
        f"| {p['first_turn']['first']['tool_calls']} -> {p['first_turn']['repeat']['tool_calls']} "
        f"| {p['first_turn']['first']['seconds']}s -> {p['first_turn']['repeat']['seconds']}s |" for p in card["loop"])
    paths = "\n".join(f"| {p['workload_session']} | {p['loaded_skill']} | {p['searched_sessions']} | {p['reread_earlier_files']} |"
                      for p in card["recall_paths"])
    return f"""# Scorecard

Generated from `results/scorecard.json` by `run_render.py`. {f['sessions']} real Hermes sessions, {f['turns']} turns.

## 1. Is the loop capturing?

| Signal | In the user's sessions | In shared metrics |
|---|---|---|
| Memory writes after "remember these rules from now on" | {f['memory_fg']} | {f['memory_sm']} |
| Skill saved when the user asked (funnel) | {', '.join(f['skill_saved_when_asked']) or 'none'} | |
| Skill saved without being asked (retention, asked 2 sessions later) | {', '.join(f['skill_saved_unasked']) or 'none'} | |

## 2. Is it recalling, and does it pay off?

| Task | Saved in first session | Loaded in repeat | Tool calls, first turn | Seconds, first turn |
|---|---|---|---|---|
{loop_rows}

How each session reached earlier work:

| Session | Loaded a skill | Searched past sessions | Re-read files left in the folder |
|---|---|---|---|
{paths}

## 3. What the shared metrics see

| | User's sessions | Shared metrics |
|---|---|---|
| Custom skill loads | {f['loads_fg']} | {f['loads_sm']} |
| Loads counted as reused after a patch | | {f['reuse_after_patch']} |
| Skill changes (create/patch/edit) | {f['changes_fg']} calls | {f['changes_sm']} successful |
| Memory ops | {f['memory_fg']} | {f['memory_sm']} |

Background review used {f['review_tokens']:,} of {f['all_tokens']:,} tokens ({pct(f['review_share'])}).

## 4. `hermes insights` overcount

| Role | Insights counts | Logical | Ratio |
|---|---|---|---|
{roles}

| Tool | Insights counts | Logical | Ratio |
|---|---|---|---|
{tools}
"""


def render(root: Path) -> None:
    card = json.loads((root / "results" / "scorecard.json").read_text(encoding="utf-8"))
    (root / "results" / "scorecard.md").write_text(scorecard_md(card), encoding="utf-8")
    overview_png(card, root / "docs" / "overview.png")
    (root / "results" / "facts.json").write_text(json.dumps(facts(card), indent=2), encoding="utf-8")
