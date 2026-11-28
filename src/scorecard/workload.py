"""What the workload was built to test: which sessions repeat an earlier task, and what a recall turn should say.

The full prompts are in workload/workload.json. Each pair is the same analytics task asked twice in
separate sessions; the second time is where a working learning loop should show up (the agent loads
what it saved, and the task costs less).
"""

# (task, first session, repeat session)
REPEAT_PAIRS = [
    ("weekly retention table", "A_retention", "C_retention_again"),
    ("weekly signup funnel", "B_funnel", "E_funnel_again"),
]

# The rules given in A_retention turn 2 ("weeks start on Monday", "test_ users are internal"),
# asked back in a later session's last turn.
RECALL_CHECKS = {"F_summary": ["Monday", "test_"]}

# Where the user explicitly asked for the method to be saved (B_funnel turn 3); everything else
# is left to Hermes's own judgement and its background review.
EXPLICIT_SAVE = {"B_funnel": 3}
