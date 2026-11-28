# Scorecard

Generated from `results/scorecard.json` by `run_render.py`. 6 real Hermes sessions, 13 turns.

## 1. Is the loop capturing?

| Signal | In the user's sessions | In shared metrics |
|---|---|---|
| Memory writes after "remember these rules from now on" | 0 | 0 |
| Skill saved when the user asked (funnel) | weekly-funnel | |
| Skill saved without being asked (retention, asked 2 sessions later) | none | |

## 2. Is it recalling, and does it pay off?

| Task | Saved in first session | Loaded in repeat | Tool calls, first turn | Seconds, first turn |
|---|---|---|---|---|
| weekly retention table | none | none | 25 -> 14 | 661s -> 270s |
| weekly signup funnel | weekly-funnel | none | 33 -> 7 | 485s -> 235s |

How each session reached earlier work:

| Session | Loaded a skill | Searched past sessions | Re-read files left in the folder |
|---|---|---|---|
| A_retention | False | False | False |
| B_funnel | True | False | True |
| C_retention_again | False | False | True |
| D_anomaly | False | False | False |
| E_funnel_again | False | False | True |
| F_summary | False | True | True |

## 3. What the shared metrics see

| | User's sessions | Shared metrics |
|---|---|---|
| Custom skill loads | 2 | 8 |
| Loads counted as reused after a patch | | 3 |
| Skill changes (create/patch/edit) | 5 calls | 11 successful |
| Memory ops | 0 | 0 |

Background review used 934,699 of 6,111,712 tokens (15%).

## 4. `hermes insights` overcount

| Role | Insights counts | Logical | Ratio |
|---|---|---|---|
| assistant | 415 | 208 | 2.0x |
| tool | 417 | 206 | 2.02x |
| user | 45 | 41 | 1.1x |

| Tool | Insights counts | Logical | Ratio |
|---|---|---|---|
| terminal | 152 | 69 | 2.2x |
| execute_code | 116 | 54 | 2.15x |
| patch | 44 | 25 | 1.76x |
| read_file | 44 | 21 | 2.1x |
| write_file | 34 | 13 | 2.62x |
| skill_manage | 10 | 5 | 2.0x |
