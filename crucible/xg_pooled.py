"""
xg_pooled.py — Direction 2 finale: 3 tournaments pooled, full targeted-luck-cap sweep
=====================================================================================
Overlay 2018/2022 (StatsBomb) + 2026 (FotMob) WC xG into the full 24-month model;
for each match use effective = xG + clip(goals - xG, +/-cap), roll-predict with no
look-ahead, sweep the whole cap curve, and report per tournament — to test whether
"targeted de-luck" truly helps and whether the optimal cap is stable.

Usage: python crucible/xg_pooled.py
"""

import sys, os, csv
from datetime import date, datetime

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from oracle.model.goal_miner import load_matches, builtin_ranks, norm
from oracle.model.mundial_prophet import (
    Match, StrengthCalculator, PoissonPredictor, h2h_adjustment, TeamStrength,
)

HERE = os.path.dirname(os.path.abspath(__file__))
SB = os.path.join(HERE, "data", "statsbomb_wc.csv")
FM = os.path.join(os.path.dirname(HERE), "data", "wc2026_fotmob.csv")  # production data/
WINDOWS = {"2018": (date(2018, 6, 1), date(2018, 7, 20)),
           "2022": (date(2022, 11, 1), date(2022, 12, 20)),
           "2026": (date(2026, 6, 1), date(2026, 7, 20))}
CAPS = [999, 3.0, 2.0, 1.5, 1.0, 0.5, 0.0]


def load_all_xg():
    m = {}
    def add(dstr, h, a, hx, ax):
        d = datetime.strptime(dstr, "%Y-%m-%d").date()
        m.setdefault(frozenset({norm(h), norm(a)}), []).append((d, norm(h), hx, norm(a), ax))
    for path in (SB, FM):
        for r in csv.DictReader(open(path, encoding="utf-8")):
            try:
                add(r["date"], r["home"], r["away"], float(r["home_xg"]), float(r["away_xg"]))
            except (ValueError, TypeError, KeyError):
                continue
    return m


def clip(x, c):
    return max(-c, min(c, x))


def capped_overlay(allm, xgmap, cap):
    out, hit = [], 0
    for mt in allm:
        mm = None
        if "World Cup" in mt.tournament and "quali" not in mt.tournament.lower():
            for d, fh, hx, fa, ax in xgmap.get(frozenset({mt.home_team, mt.away_team}), []):
                if abs((d - mt.match_date).days) <= 2:
                    mm = (hx, ax) if fh == mt.home_team else (ax, hx)
                    break
        if mm:
            hg = mm[0] + clip(mt.home_score - mm[0], cap)
            ag = mm[1] + clip(mt.away_score - mm[1], cap)
            out.append(Match(mt.match_date, mt.home_team, mt.away_team, hg, ag, mt.tournament, mt.neutral))
            hit += 1
        else:
            out.append(mt)
    return out, hit


def eval_by_year(allm):
    out = {}
    for mt in allm:
        if "World Cup" not in mt.tournament or "quali" in mt.tournament.lower():
            continue
        for yr, (s, e) in WINDOWS.items():
            if s <= mt.match_date <= e:
                out.setdefault(yr, []).append(mt)
                break
    return out


def score(train, games, ranks):
    pe = PoissonPredictor()
    n = brier = 0
    for mt in games:
        prior = [x for x in train if x.match_date < mt.match_date]
        c = StrengthCalculator(prior, ranks, ref_date=mt.match_date)
        hs = c.compute(mt.home_team); aws = c.compute(mt.away_team)
        hm, am, _ = h2h_adjustment(mt.home_team, mt.away_team, train)
        if hm != 1 or am != 1:
            hs = TeamStrength(mt.home_team, hs.attack * hm, hs.defense, hs.sample_weight)
            aws = TeamStrength(mt.away_team, aws.attack * am, aws.defense, aws.sample_weight)
        P = pe.predict(hs, aws, neutral=mt.neutral).probs()
        act = "W" if mt.home_score > mt.away_score else ("D" if mt.home_score == mt.away_score else "L")
        brier += sum((P[k] - (1.0 if k == act else 0.0)) ** 2 for k in "WDL")
        n += 1
    return brier / n, n


def run():
    allm = load_matches("data/results.csv")
    ranks = builtin_ranks()
    xgmap = load_all_xg()
    byyear = eval_by_year(allm)
    pooled = [m for ms in byyear.values() for m in ms]
    _, cov = capped_overlay(allm, xgmap, 1.0)
    print("=" * 72)
    print(f"  3-tournament pooled, targeted-luck-cap sweep  (xG overlay matched {cov} matches)")
    print("=" * 72)
    hdr = "  cap        " + "".join(f"{y+'('+str(len(byyear[y]))+')':>13}" for y in sorted(byyear)) + f"{'pool('+str(len(pooled))+')':>14}"
    print(hdr)
    base = {}
    for cap in CAPS:
        train, _ = capped_overlay(allm, xgmap, cap)
        cells = []
        for y in sorted(byyear):
            b, _ = score(train, byyear[y], ranks)
            base.setdefault(y, b if cap == 999 else base.get(y))
            cells.append(b)
        pb, _ = score(train, pooled, ranks)
        base.setdefault("pool", pb if cap == 999 else base.get("pool"))
        lab = "inf(goals)" if cap == 999 else ("0(pure xG)" if cap == 0 else str(cap))
        row = f"  {lab:<10}" + "".join(f"{c:>13.4f}" for c in cells) + f"{pb:>14.4f}"
        print(row)
    print("\n  baseline = inf (pure goals). a pooled cap with Brier < baseline = targeted de-luck")
    print("  genuinely helps (and is cross-tournament stable).")


if __name__ == "__main__":
    run()
