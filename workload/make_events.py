"""Sample product events for the Hermes sessions to work on (labelled sample data, seed 7).

Shape mirrors an agent product: signup, first tool call, first skill created, daily activity.
"""
import csv
import random
from datetime import datetime, timedelta

random.seed(7)
START = datetime(2026, 9, 7)  # a Monday
rows = []
for i in range(2400):
    uid = f"test_{i}" if i % 50 == 0 else f"u{i}"
    signup = START + timedelta(days=random.randint(0, 55), hours=random.randint(0, 23))
    rows.append((uid, "signup", signup))
    if random.random() < 0.7:
        t = signup + timedelta(hours=random.randint(0, 48))
        rows.append((uid, "first_tool_call", t))
        if random.random() < 0.35:
            rows.append((uid, "first_skill_created", t + timedelta(days=random.randint(0, 10))))
    stickiness = random.random()
    day = signup
    while day < START + timedelta(days=63):
        if random.random() < stickiness * (0.9 if day < signup + timedelta(days=14) else 0.5):
            rows.append((uid, "session_start", day + timedelta(hours=random.randint(0, 23))))
        day += timedelta(days=1)
# one injected anomaly: a logging outage drops most session_start events on 2026-10-21
rows = [r for r in rows if not (r[1] == "session_start" and r[2].date().isoformat() == "2026-10-21" and random.random() < 0.8)]
rows.sort(key=lambda r: r[2])
with open("events.csv", "w", newline="") as f:
    w = csv.writer(f)
    w.writerow(["user_id", "event_name", "ts"])
    for uid, name, ts in rows:
        w.writerow([uid, name, ts.isoformat(sep=" ")])
print(len(rows), "rows")
