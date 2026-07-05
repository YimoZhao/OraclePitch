# pitch — frontend / usage layer (what this module does)

> **English** · [中文](README.zh-CN.md)

"The half that actually plays on the pitch." One command runs **today's strategy board** — the daily entry point for a human/AI. The backend (oracle) is the engine; this is the dashboard.

## Files
| File | What it does |
|---|---|
| `kickoff.py` | Daily strategy-board entry point (formerly matchday/daily_bet) |

## What it does (one run's flow)
1. Update international results `results.csv` (feeds the strength model)
2. Fetch today's on-sale lottery odds (straight + handicap)
3. Per match: **no look-ahead** rolling strength model → strategy board + xG luck note
4. Portfolio level: parlay the day's high-certainty favourites into a small lottery
5. Footer: column key + capital + reminders

## What the output looks like
One table per match: **single / hedge**, each with win-rate / payout / certainty / EV / risk; a match with a flagged luck outlier gets an extra **luck-adj** line (a lucky favourite's win prob shaded into the draw — advisory; **bets still use the raw model**). Plus one portfolio-level lottery parlay.

```
python pitch/kickoff.py             # today's strategy board
python pitch/kickoff.py 07-05       # a specific match day
python pitch/kickoff.py --all       # all on-sale days
python pitch/kickoff.py --no-fetch  # replay the last fetched odds from cache (offline/debug)
```

## Positioning
**The code gives "what it is" (objective five metrics), the AI gives "how to read it", the human gives "the final call".** kickoff only prints data + column definitions; judgment like "when to use which strategy, why -EV is normal" is left to the AI and the human, not hard-coded into these prints.
