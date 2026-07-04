"""
backtest_model.py — pure model prediction backtest (no betting)
===============================================================
Predict W/D/L for every finished WC2026 match, compare with actual, see how
accurate the model is.

Two modes:
  A frozen  (pre-tournament): compute strength once from pre-tournament data, predict all
  B rolling (rolling update): recompute from latest data before each match (strict no look-ahead)

Usage: python crucible/backtest_model.py
Data: data/cslc_history.csv (scores) + data/results.csv (strength-model input)
"""

import csv, sys, os
from datetime import datetime
from collections import defaultdict

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from oracle.model.goal_miner import load_matches, builtin_ranks, cn
from oracle.model.mundial_prophet import (
    StrengthCalculator, PoissonPredictor, h2h_adjustment, TeamStrength, brier_score,
)

CN = {"W": "W", "D": "D", "L": "L"}


def load_wc_results(path="data/cslc_history.csv"):
    rows = list(csv.DictReader(open(path, encoding="utf-8")))
    by = defaultdict(list)
    for r in rows:
        if r["type"] == "spf":
            by[(r["matchDate"], r["homeTeam"], r["awayTeam"])].append(r)
    out = []
    for (d, h, a), rl in by.items():
        last = sorted(rl, key=lambda x: x["timestamp"])[-1]
        s = last["score"]
        if ":" not in s:
            continue
        hs, as_ = map(int, s.split(":"))
        out.append({"date": d, "home": h, "away": a, "hs": hs, "as": as_,
                    "result": "W" if hs > as_ else ("D" if hs == as_ else "L")})
    out.sort(key=lambda g: g["date"])
    return out


def predict(calc, pe, home, away, hist):
    """Compute strength via calc; hist holds only pre-match games (no look-ahead) for H2H."""
    hs = calc.compute(home)
    aws = calc.compute(away)
    hm, am, _ = h2h_adjustment(home, away, hist)
    if hm != 1.0 or am != 1.0:
        hs = TeamStrength(home, hs.attack * hm, hs.defense, hs.sample_weight)
        aws = TeamStrength(away, aws.attack * am, aws.defense, aws.sample_weight)
    return pe.predict(hs, aws, neutral=True)


def run():
    allm = load_matches("data/results.csv")
    ranks = builtin_ranks()
    pe = PoissonPredictor()
    games = load_wc_results()
    if not games:
        print("no finished-match data (run fetch_cslc_history.py first)")
        return

    start = datetime.strptime(games[0]["date"], "%Y-%m-%d").date()
    pre = [x for x in allm if x.match_date < start]
    calc_frozen = StrengthCalculator(pre, ranks, ref_date=start)

    print("=" * 78)
    print(f"  pure model backtest (no betting) | {len(games)} matches | start {start}")
    print(f"  A frozen: pre-tournament data only  |  B rolling: recompute per match (no look-ahead)")
    print("=" * 78)
    print(f'{"date":<11}{"match":<18}{"act":>5} | {"A frozen":>8}{"":>3} | {"B rolling":>9}')
    print("-" * 78)

    accA = accB = 0
    bsA = bsB = 0.0
    rows = []
    for g in games:
        d = datetime.strptime(g["date"], "%Y-%m-%d").date()
        # A frozen
        pA = predict(calc_frozen, pe, g["home"], g["away"], pre).probs()
        pickA = max(pA, key=pA.get)
        # B rolling
        past = [x for x in allm if x.match_date < d]
        calcB = StrengthCalculator(past, ranks, ref_date=d)
        pB = predict(calcB, pe, g["home"], g["away"], past).probs()
        pickB = max(pB, key=pB.get)

        hitA, hitB = pickA == g["result"], pickB == g["result"]
        accA += hitA; accB += hitB
        bsA += brier_score(pA, g["result"]); bsB += brier_score(pB, g["result"])

        label = f"{cn(g['home'])}vs{cn(g['away'])}"[:16]
        print(f'{g["date"]:<11}{label:<16}{g["hs"]}-{g["as"]} {CN[g["result"]]:>2} | '
              f'{CN[pickA]}{pA[pickA]:.0%} {"✓" if hitA else "✗"} | '
              f'{CN[pickB]}{pB[pickB]:.0%} {"✓" if hitB else "✗"}')
        rows.append((g, pickA, hitA, pickB, hitB))

    n = len(games)
    # decisive (non-draw) only: model rarely predicts draws, so draws always miss;
    # this shows the true "pick the stronger team" rate
    dec = [r for r in rows if r[0]["result"] != "D"]
    decA = sum(1 for g, pa, ha, pb, hb in dec if ha)
    decB = sum(1 for g, pa, ha, pb, hb in dec if hb)
    draws = n - len(dec)
    print("-" * 78)
    print(f"\n  all {n} matches direction accuracy:  A frozen {accA}/{n}={accA/n:.0%}    B rolling {accB}/{n}={accB/n:.0%}")
    print(f"  Brier:                                A frozen {bsA/n:.4f}        B rolling {bsB/n:.4f}   (lower is better)")
    print(f"\n  of which draws: {draws} (model almost never predicts a draw -> always miss)")
    print(f"  decisive (non-draw) {len(dec)} pick-the-stronger:  A frozen {decA}/{len(dec)}={decA/len(dec):.0%}    "
          f"B rolling {decB}/{len(dec)}={decB/len(dec):.0%}")
    # where A and B disagree
    diff = [(g, pa, pb) for g, pa, ha, pb, hb in rows if pa != pb]
    print(f"\n  A/B disagree on {len(diff)} matches (rolling update changed the pick):")
    for g, pa, pb in diff:
        who = "B right" if pb == g["result"] else ("A right" if pa == g["result"] else "both wrong")
        print(f"    {g['date']} {cn(g['home'])}vs{cn(g['away'])} actual {CN[g['result']]} | A {CN[pa]} B {CN[pb]} -> {who}")
    print("=" * 78)


if __name__ == "__main__":
    run()
