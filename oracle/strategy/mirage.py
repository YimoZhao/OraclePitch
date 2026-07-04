"""
mirage.py — xG luck detector (betting cross-check, NOT a model input)
=====================================================================
Research finding (crucible/xg_pooled.py): overlaying xG into the 24-month
strength model does not help and does not generalize, so xG stays OUT of the
mundial_prophet lambda computation. But xG does reveal which teams' recent
results are inflated (or deflated) by finishing luck — surfaced as a "luck
warning" in matchday.

Data: data/wc2026_fotmob.csv (real xG scraped by oracle/scout/fetch_fotmob.py).
Usage: from oracle.strategy.mirage import luck_note
       note = luck_note("Mexico", "England")   # non-empty only for extreme outliers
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
