"""
xg_study.py — does real xG help the model predict better? (Direction 2, one file)
=================================================================================
Goals over 3-5 matches are noisy; xG is meant to be a steadier signal of how well a
team actually played. So: should the strength model eat xG instead of goals?

Answer (both tests below agree): NO — xG does not help as a model input, it does not
generalize across tournaments. xG IS useful as a per-match LUCK DETECTOR, shipped
separately as oracle/strategy/mirage.py.

Two selectable analyses (this replaces the old compare_xg / xg_overlay / xg_pooled):
  bakeoff — StatsBomb 2018/2022: if you had to pick ONE input to estimate strength,
            which predicts W/D/L best? goals vs xG vs shots vs shots-on-target
            (leave-one-out within each tournament, its own Poisson).
  pooled  — 2018+2022+2026 pooled: overlay xG into the real 24-month model, keep
            effective = xG + clip(goals - xG, +/-cap), sweep the cap, report per
            tournament -> is any cap consistently better than plain goals?

Usage:
  python crucible/xg_study.py            both analyses (default)
  python crucible/xg_study.py bakeoff    only the base bake-off
  python crucible/xg_study.py pooled     only the pooled cap sweep
"""

import sys, os, csv, math
from datetime import date, datetime
from collections import defaultdict

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from oracle.model.goal_miner import load_matches, builtin_ranks, norm
from oracle.model.mundial_prophet import (
    Match, StrengthCalculator, PoissonPredictor, predict_match,
)

HERE = os.path.dirname(os.path.abspath(__file__))
SB = os.path.join(HERE, "data", "statsbomb_wc.csv")            # research: StatsBomb 2018/2022
FM = os.path.join(os.path.dirname(HERE), "data", "wc2026_fotmob.csv")  # production data/: 2026
RHO = -0.13


# ======================================================================
# A. base bake-off — which input predicts W/D/L best (StatsBomb, leave-one-out)
# ======================================================================
BASES = [
    (["score"], "goals (current)"),
    (["xg"], "xG"),
    (["shots"], "shots"),
    (["sot"], "sot"),
    (["xg", "shots"], "xG+shots"),
    (["xg", "shots", "sot"], "multi (xG+shots+sot)"),
]


def load_sb():
    """StatsBomb rows grouped by tournament."""
    out = defaultdict(list)
    for r in csv.DictReader(open(SB, encoding="utf-8")):
        out[r["tournament"]].append({
            "id": r["match_id"], "home": r["home"], "away": r["away"],
            "home_score": int(r["home_score"]), "away_score": int(r["away_score"]),
            "home_xg": float(r["home_xg"]), "away_xg": float(r["away_xg"]),
            "home_shots": int(r["home_shots"]), "away_shots": int(r["away_shots"]),
            "home_sot": int(r["home_sot"]), "away_sot": int(r["away_sot"]),
        })
    return out


def poisson_wdl(lh, la, rho=RHO, M=8):
    hp = [math.exp(-lh) * lh ** i / math.factorial(i) for i in range(M + 1)]
    ap = [math.exp(-la) * la ** j / math.factorial(j) for j in range(M + 1)]
    pw = pd = pl = 0.0
    for i in range(M + 1):
        for j in range(M + 1):
            p = hp[i] * ap[j]
            if i == 0 and j == 0: p *= (1 - lh * la * rho)
            elif i == 1 and j == 0: p *= (1 + la * rho)
            elif i == 0 and j == 1: p *= (1 + lh * rho)
            elif i == 1 and j == 1: p *= (1 - rho)
            p = max(p, 0)
            if i > j: pw += p
            elif i == j: pd += p
            else: pl += p
    t = pw + pd + pl
    return pw / t, pd / t, pl / t


def bakeoff_eval(matches, bases):
    """leave-one-out: estimate strength from each team's OTHER matches (avg across bases)."""
    team = defaultdict(lambda: defaultdict(list))  # team -> base -> [(id, produced, conceded)]
    base_avg = {}
    for base in bases:
        sk, ck = f"home_{base}", f"away_{base}"
        tot = cnt = 0.0
        for g in matches:
            team[g["home"]][base].append((g["id"], g[sk], g[ck]))
            team[g["away"]][base].append((g["id"], g[ck], g[sk]))
            tot += g[sk] + g[ck]; cnt += 2
        base_avg[base] = tot / cnt
    goal_avg = sum(g["home_score"] + g["away_score"] for g in matches) / (2 * len(matches))

    def strength(t, exclude_id):
        atks, dfns = [], []
        for base in bases:
            rows = [(s, c) for mid, s, c in team[t][base] if mid != exclude_id]
            if rows:
                atks.append(sum(s for s, _ in rows) / len(rows) / base_avg[base])
                dfns.append(sum(c for _, c in rows) / len(rows) / base_avg[base])
        a = sum(atks) / len(atks) if atks else 1.0
        d = sum(dfns) / len(dfns) if dfns else 1.0
        return a, d

    n = brier = acc = 0
    for g in matches:
        ha, hd = strength(g["home"], g["id"])
        aa, ad = strength(g["away"], g["id"])
        lh = max(0.2, min(ha * ad * goal_avg, 5.0))
        la = max(0.2, min(aa * hd * goal_avg, 5.0))
        pw, pd, pl = poisson_wdl(lh, la)
        P = {"W": pw, "D": pd, "L": pl}
        r = "W" if g["home_score"] > g["away_score"] else ("D" if g["home_score"] == g["away_score"] else "L")
        brier += sum((P[k] - (1.0 if k == r else 0)) ** 2 for k in "WDL")
        acc += max(P, key=P.get) == r
        n += 1
    return acc / n, brier / n, n


def run_bakeoff():
    data = load_sb()
    print("=" * 60)
    print("  A. base bake-off: which input predicts W/D/L best (leave-one-out)")
    print("=" * 60)
    for tour in sorted(data):
        ms = data[tour]
        print(f"\n{tour} World Cup ({len(ms)} matches):")
        print(f"  {'base':<22} {'dir acc':>8} {'Brier':>9}")
        print("  " + "-" * 42)
        for keys, name in BASES:
            acc, brier, n = bakeoff_eval(ms, keys)
            print(f"  {name:<20} {acc:>8.0%} {brier:>10.4f}")
    print("\n  watch: for xG to be worth shipping, it must beat goals' Brier in BOTH tournaments.")


# ======================================================================
# B. pooled cap sweep — overlay xG into the real model, sweep de-luck cap (3 WCs)
# ======================================================================
WINDOWS = {"2018": (date(2018, 6, 1), date(2018, 7, 20)),
           "2022": (date(2022, 11, 1), date(2022, 12, 20)),
           "2026": (date(2026, 6, 1), date(2026, 7, 20))}
CAPS = [999, 3.0, 2.0, 1.5, 1.0, 0.5, 0.0]


def load_all_xg():
    """xG keyed by unordered team-pair (StatsBomb + FotMob); dates/home-away may differ."""
    m = {}
    for path in (SB, FM):
        if not os.path.exists(path):
            continue
        for r in csv.DictReader(open(path, encoding="utf-8")):
            try:
                hx, ax = float(r["home_xg"]), float(r["away_xg"])
            except (ValueError, TypeError, KeyError):
                continue
            d = datetime.strptime(r["date"], "%Y-%m-%d").date()
            h, a = norm(r["home"]), norm(r["away"])
            m.setdefault(frozenset({h, a}), []).append((d, h, hx, a, ax))
    return m


def _clip(x, c):
    return max(-c, min(c, x))


def capped_overlay(allm, xgmap, cap):
    """effective goals = xG + clip(goals - xG, +/-cap) for matched WC matches."""
    out, hit = [], 0
    for mt in allm:
        mm = None
        if "World Cup" in mt.tournament and "quali" not in mt.tournament.lower():
            for d, fh, hx, fa, ax in xgmap.get(frozenset({mt.home_team, mt.away_team}), []):
                if abs((d - mt.match_date).days) <= 2:
                    mm = (hx, ax) if fh == mt.home_team else (ax, hx)
                    break
        if mm:
            hg = mm[0] + _clip(mt.home_score - mm[0], cap)
            ag = mm[1] + _clip(mt.away_score - mm[1], cap)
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


def pooled_score(train, games, ranks):
    pe = PoissonPredictor()
    n = brier = 0
    for mt in games:
        prior = [x for x in train if x.match_date < mt.match_date]
        c = StrengthCalculator(prior, ranks, ref_date=mt.match_date)
        P = predict_match(mt.home_team, mt.away_team, c, train, neutral=mt.neutral, predictor=pe).probs()
        act = "W" if mt.home_score > mt.away_score else ("D" if mt.home_score == mt.away_score else "L")
        brier += sum((P[k] - (1.0 if k == act else 0.0)) ** 2 for k in "WDL")
        n += 1
    return brier / n, n


def run_pooled():
    allm = load_matches("data/results.csv")
    ranks = builtin_ranks()
    xgmap = load_all_xg()
    byyear = eval_by_year(allm)
    pooled = [m for ms in byyear.values() for m in ms]
    _, cov = capped_overlay(allm, xgmap, 1.0)
    print("\n" + "=" * 72)
    print(f"  B. pooled targeted-luck-cap sweep  (xG overlay matched {cov} matches)")
    print("=" * 72)
    print("  cap        " + "".join(f"{y+'('+str(len(byyear[y]))+')':>13}" for y in sorted(byyear))
          + f"{'pool('+str(len(pooled))+')':>14}")
    for cap in CAPS:
        train, _ = capped_overlay(allm, xgmap, cap)
        cells = [pooled_score(train, byyear[y], ranks)[0] for y in sorted(byyear)]
        pb, _ = pooled_score(train, pooled, ranks)
        lab = "inf(goals)" if cap == 999 else ("0(pure xG)" if cap == 0 else str(cap))
        print(f"  {lab:<10}" + "".join(f"{c:>13.4f}" for c in cells) + f"{pb:>14.4f}")
    print("\n  baseline = inf (pure goals). a cap with Brier < baseline in ALL columns = de-luck")
    print("  genuinely helps and is cross-tournament stable (it isn't -> see verdict).")


def run():
    mode = next((a for a in sys.argv[1:] if not a.startswith("-")), "both")
    if mode in ("both", "bakeoff"):
        run_bakeoff()
    if mode in ("both", "pooled"):
        run_pooled()
    print("\n" + "=" * 72)
    print("  VERDICT: xG does NOT help as a model input — the best 'base' flips by")
    print("  tournament and no cap beats plain goals across all three WCs (it's noise).")
    print("  xG's real use = per-match luck detector -> oracle/strategy/mirage.py.")
    print("=" * 72)


if __name__ == "__main__":
    run()
