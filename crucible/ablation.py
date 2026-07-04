"""
ablation.py — Q1: how much are Bayesian shrinkage / opponent correction worth?
==============================================================================
Question: how much worse is the model without Bayesian shrinkage, or without
opponent correction?
Method: 4 variants, rolling no-look-ahead prediction on the played 2026 WC matches,
        compare direction accuracy / Brier / LogLoss.

Variants:
  full      = everything (production model)
  no_shrink = no shrinkage (shrink_k=0 -> fully trust match data, no rank prior)
  no_oppc   = no opponent correction (_rank_factor == 1, all goals weighted equally)
  neither   = both off

Usage: python crucible/ablation.py
"""

import sys, os, csv, math
from datetime import datetime, date
from collections import defaultdict

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from oracle.model.goal_miner import load_matches, builtin_ranks, cn, norm
from oracle.model.mundial_prophet import (
    StrengthCalculator, PoissonPredictor, h2h_adjustment, TeamStrength,
)

RESULTS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "data", "results.csv")


class NoOppCorr(StrengthCalculator):
    """No opponent-strength correction: goals against anyone weighted equally."""
    def _rank_factor(self, opp):
        return 1.0


def make_calc(matches, ranks, ref_date, shrink=True, oppcorr=True):
    cls = StrengthCalculator if oppcorr else NoOppCorr
    kw = {} if shrink else {"shrink_k_strong": 0.0, "shrink_k_weak": 0.0}
    return cls(matches, ranks, ref_date=ref_date, **kw)


VARIANTS = [
    ("full     (all)", True, True),
    ("no_shrink     ", False, True),
    ("no_oppc       ", True, False),
    ("neither       ", False, False),
]


def wc_games(allm):
    """Played 2026 WC matches (group + knockout); neutral flag from the raw csv."""
    neu = {}
    for r in csv.DictReader(open(RESULTS, encoding="utf-8")):
        neu[(r["date"], norm(r["home_team"]), norm(r["away_team"]))] = \
            str(r.get("neutral", "")).upper() == "TRUE"
    out = []
    for m in allm:
        if "World Cup" in m.tournament and m.match_date >= date(2026, 6, 1):
            key = (m.match_date.strftime("%Y-%m-%d"), m.home_team, m.away_team)
            out.append((m, neu.get(key, True)))
    out.sort(key=lambda x: x[0].match_date)
    return out


def evaluate(allm, ranks, shrink, oppcorr):
    pe = PoissonPredictor()
    games = wc_games(allm)
    n = brier = logloss = hit = dec = dec_hit = 0
    for m, neutral in games:
        prior = [x for x in allm if x.match_date < m.match_date]
        c = make_calc(prior, ranks, m.match_date, shrink, oppcorr)
        hs = c.compute(m.home_team); aws = c.compute(m.away_team)
        hm, am, _ = h2h_adjustment(m.home_team, m.away_team, allm)
        if hm != 1 or am != 1:
            hs = TeamStrength(m.home_team, hs.attack * hm, hs.defense, hs.sample_weight)
            aws = TeamStrength(m.away_team, aws.attack * am, aws.defense, aws.sample_weight)
        p = pe.predict(hs, aws, neutral=neutral)
        P = p.probs()
        act = "W" if m.home_score > m.away_score else ("D" if m.home_score == m.away_score else "L")
        brier += sum((P[k] - (1.0 if k == act else 0.0)) ** 2 for k in "WDL")
        logloss += -math.log(max(P[act], 1e-9))
        ok = max(P, key=P.get) == act
        hit += ok; n += 1
        if act != "D":
            dec += 1; dec_hit += ok
    return {"n": n, "acc": hit / n, "brier": brier / n, "logloss": logloss / n,
            "dec_acc": dec_hit / dec}


def run():
    allm = load_matches("data/results.csv")
    ranks = builtin_ranks()
    print("=" * 68)
    print("  Q1 ablation: value of shrinkage / opponent correction  (rolling on 2026 WC)")
    print("=" * 68)
    print(f"  {'variant':<16}{'dir hit':>8}{'decisive hit':>13}{'Brier':>9}{'LogLoss':>9}")
    print("  " + "-" * 60)
    base = None
    for name, shrink, oppcorr in VARIANTS:
        r = evaluate(allm, ranks, shrink, oppcorr)
        if base is None:
            base = r
        dbr = r["brier"] - base["brier"]
        tag = "" if name.startswith("full") else f"  (Brier {'+' if dbr>=0 else ''}{dbr:.4f})"
        print(f"  {name:<16}{r['acc']:>7.0%}{r['dec_acc']:>13.0%}{r['brier']:>9.4f}{r['logloss']:>9.4f}{tag}")
    print(f"\n  sample: {base['n']} matches (2026 WC)")
    print("  watch: lower Brier/LogLoss is better. removing a piece and it rises = that piece helps.")


if __name__ == "__main__":
    run()
