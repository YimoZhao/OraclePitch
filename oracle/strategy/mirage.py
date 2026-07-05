"""
mirage.py — xG luck detector (betting cross-check, NOT a model input)
=====================================================================
Research finding (crucible/xg_study.py): overlaying xG into the 24-month
strength model does not help and does not generalize, so xG stays OUT of the
mundial_prophet lambda computation. But xG does reveal which teams' recent
results are inflated (or deflated) by finishing luck — surfaced as a "luck
warning" in the kickoff board.

Two surfaced signals (both advisory, neither touches the model or the bet sizing):
  luck_note(home, away)   -> a one-line warning for extreme luck outliers
  luck_adjust(probs, ...) -> the same W/D/L shaded a little toward the draw for a
                             finishing-lucky favourite (an aid to judgement, not a verdict)

Data: data/wc2026_fotmob.csv (real xG scraped by oracle/scout/fetch_fotmob.py).
Usage: from oracle.strategy.mirage import luck_note, luck_adjust
"""

import csv, os
from collections import defaultdict

from oracle.model.goal_miner import norm

_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
XG_CSV = os.path.join(_ROOT, "data", "wc2026_fotmob.csv")
THRESH = 1.5   # flag only when cumulative |goals - xG| exceeds this ("lucky/inflated")
_CACHE = None


def _load():
    gf, xf, n = defaultdict(float), defaultdict(float), defaultdict(int)
    if not os.path.exists(XG_CSV):
        return {}
    for r in csv.DictReader(open(XG_CSV, encoding="utf-8")):
        try:
            hx, ax = float(r["home_xg"]), float(r["away_xg"])
            hs, as_ = int(r["home_score"]), int(r["away_score"])
        except (ValueError, TypeError):
            continue
        h, a = norm(r["home"]), norm(r["away"])
        gf[h] += hs; xf[h] += hx; n[h] += 1
        gf[a] += as_; xf[a] += ax; n[a] += 1
    return {t: (gf[t], xf[t], n[t]) for t in n}


def team_luck(team):
    """Team's cumulative goals/xG/diff/matches this WC; None if no data."""
    global _CACHE
    if _CACHE is None:
        _CACHE = _load()
    t = norm(team)
    if t not in _CACHE:
        return None
    g, x, n = _CACHE[t]
    return {"goals": g, "xg": x, "diff": g - x, "n": n}


def luck_note(home, away):
    """One-line warning if either team is an extreme luck outlier; else empty string."""
    notes = []
    for t in (home, away):
        l = team_luck(t)
        if l and abs(l["diff"]) >= THRESH:
            tag = "results inflated (finishing luck), may be over-rated" if l["diff"] > 0 \
                else "wasted chances, may be under-rated"
            notes.append(f"{norm(t)} scored {l['goals']:.0f} vs xG {l['xg']:.1f} ({l['diff']:+.1f}) {tag}")
    return "  WARN xG luck: " + " | ".join(notes) if notes else ""


def luck_adjust(probs, home, away, k=0.025, cap=0.12):
    """ADVISORY output layer: shade a finishing-lucky team's win prob down, into the draw.

    NOT a model input and NOT used to size bets — it only surfaces a second, more
    sceptical read of the SAME model output, so a human sees "this favourite has been
    riding finishing luck, its win chance is probably a bit lower / the draw a bit
    higher". diff>0 = scored above xG (lucky, likely over-rated) -> lower that side's win.

    Verified on 2026 WC (crucible): rolling, it changed the top pick in only ~1/90 games
    (Netherlands->draw, correctly) — low-frequency, no wrong flips, direction slightly up,
    Brier flat. So: an aid to judgement, never an override.
    """
    dh = (team_luck(home) or {"diff": 0.0})["diff"]
    da = (team_luck(away) or {"diff": 0.0})["diff"]
    W, D, L = probs["W"], probs["D"], probs["L"]
    W2 = W * (1.0 - max(-cap, min(cap, k * dh)))   # home over-performed -> win down
    L2 = L * (1.0 - max(-cap, min(cap, k * da)))   # away over-performed -> away-win down
    D2 = D + (W - W2) + (L - L2)                    # freed mass -> the draw
    s = W2 + D2 + L2
    return {"W": W2 / s, "D": D2 / s, "L": L2 / s}
