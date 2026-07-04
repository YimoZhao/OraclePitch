"""
wc_weight.py — Direction 1: should World Cup matches be weighted extra?
======================================================================
Now: weight is time-decay only, so a WC final match = a same-era qualifier = 1.0.
Hypothesis: WC intensity/effort is higher and more representative, maybe deserves >1.
Risk: each team has only 3-5 WC matches; over-weighting amplifies small-sample luck.

Method: multiply the decay weight of "WC finals" matches by WC_MULT (qualifiers/others
        unchanged); sweep 1.0 / 1.25 / 1.5 / 2.0, roll-predict the played 2026 WC
        matches, compare Brier/accuracy. Small first — if 1.25/1.5 don't move, check
        whether 2.0 overfits.

Usage: python crucible/wc_weight.py
"""

import sys, os, csv, math
from datetime import date
from collections import defaultdict

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from oracle.model.goal_miner import load_matches, builtin_ranks, norm
from oracle.model.mundial_prophet import (
    StrengthCalculator, PoissonPredictor, h2h_adjustment, TeamStrength,
)

RESULTS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "data", "results.csv")
WEIGHTS = [1.0, 1.25, 1.5, 2.0]


def is_wc_final(tour):
    t = tour.lower()
    return "world cup" in t and "quali" not in t


class WCWeighted(StrengthCalculator):
    WC_MULT = 1.0
    def _decay(self, m):
        w = super()._decay(m)
        if w > 0 and is_wc_final(m.tournament):
            w *= self.WC_MULT
        return w


def wc_games(allm):
    neu = {}
    for r in csv.DictReader(open(RESULTS, encoding="utf-8")):
        neu[(r["date"], norm(r["home_team"]), norm(r["away_team"]))] = \
            str(r.get("neutral", "")).upper() == "TRUE"
    out = []
    for m in allm:
        if is_wc_final(m.tournament) and m.match_date >= date(2026, 6, 1):
            key = (m.match_date.strftime("%Y-%m-%d"), m.home_team, m.away_team)
            out.append((m, neu.get(key, True)))
    out.sort(key=lambda x: x[0].match_date)
    return out


def evaluate(allm, ranks, mult):
    pe = PoissonPredictor()
    games = wc_games(allm)
    n = brier = logloss = hit = dec = dec_hit = 0
    for m, neutral in games:
        prior = [x for x in allm if x.match_date < m.match_date]
        WCWeighted.WC_MULT = mult
        c = WCWeighted(prior, ranks, ref_date=m.match_date)
        hs = c.compute(m.home_team); aws = c.compute(m.away_team)
        hm, am, _ = h2h_adjustment(m.home_team, m.away_team, allm)
        if hm != 1 or am != 1:
            hs = TeamStrength(m.home_team, hs.attack * hm, hs.defense, hs.sample_weight)
            aws = TeamStrength(m.away_team, aws.attack * am, aws.defense, aws.sample_weight)
        p = pe.predict(hs, aws, neutral=neutral); P = p.probs()
        act = "W" if m.home_score > m.away_score else ("D" if m.home_score == m.away_score else "L")
        brier += sum((P[k] - (1.0 if k == act else 0.0)) ** 2 for k in "WDL")
        logloss += -math.log(max(P[act], 1e-9))
        ok = max(P, key=P.get) == act
        hit += ok; n += 1
        if act != "D":
            dec += 1; dec_hit += ok
    return {"n": n, "acc": hit / n, "brier": brier / n, "logloss": logloss / n, "dec_acc": dec_hit / dec}


def run():
    allm = load_matches("data/results.csv")
    ranks = builtin_ranks()
    print("=" * 68)
    print("  Direction 1: WC-final extra-weight sweep  (rolling on played 2026 WC matches)")
    print("=" * 68)
    print(f"  {'WC weight':<10}{'dir hit':>8}{'decisive hit':>13}{'Brier':>10}{'LogLoss':>9}")
    print("  " + "-" * 58)
    base = None
    for w in WEIGHTS:
        r = evaluate(allm, ranks, w)
        if base is None: base = r
        dbr = r["brier"] - base["brier"]
        tag = "" if w == 1.0 else f"  (Brier {'+' if dbr>=0 else ''}{dbr:.4f})"
        print(f"  {w:<10}{r['acc']:>7.0%}{r['dec_acc']:>13.0%}{r['brier']:>10.4f}{r['logloss']:>9.4f}{tag}")
    print(f"\n  sample: {base['n']} matches. baseline WC weight = 1.0.")
    print("  watch: Brier down = WC over-weight helps; up = amplifies small-sample noise, don't add.")


if __name__ == "__main__":
    run()
