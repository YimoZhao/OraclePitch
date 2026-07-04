"""
xg_overlay.py — Direction 2: replace WC goals with real xG, overlaid into the model
===================================================================================
Idea: goals are noisy over small samples (3-5 matches/team); xG is steadier (a team
that wins 1-0 but with 2.2 xG is really stronger). Replace each 2026 WC match's
"goals" with FotMob xG when feeding attack/defense strength; qualifiers etc. (no xG)
keep goals. Roll-predict 2026 WC matches (results still judged by real goals),
compare goals-baseline vs xG-overlay on Brier / accuracy.

Usage: python crucible/xg_overlay.py
"""

import sys, os, csv, math
from datetime import date

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from oracle.model.goal_miner import load_matches, builtin_ranks, cn, norm
from oracle.model.mundial_prophet import (
    Match, StrengthCalculator, PoissonPredictor, h2h_adjustment, TeamStrength,
)

HERE = os.path.dirname(os.path.abspath(__file__))
FOTMOB = os.path.join(os.path.dirname(HERE), "data", "wc2026_fotmob.csv")  # production data/


def load_xg_map():
    """Match by unordered team-pair (FotMob dates differ by 1 day; neutral-site home/away may swap).
    key = frozenset({teamA, teamB})."""
    from datetime import datetime
    m = {}
    for r in csv.DictReader(open(FOTMOB, encoding="utf-8")):
        try:
            hx, ax = float(r["home_xg"]), float(r["away_xg"])
        except (ValueError, TypeError):
            continue
        h, a = norm(r["home"]), norm(r["away"])
        d = datetime.strptime(r["date"], "%Y-%m-%d").date()
        m.setdefault(frozenset({h, a}), []).append((d, h, hx, a, ax))
    return m


def overlay(allm, xgmap):
    """Replace goals with xG for matched 2026 WC matches (unordered pair + 2-day tolerance)."""
    out, hit = [], 0
    for m in allm:
        matched = None
        if "World Cup" in m.tournament:
            for d, fh, hx, fa, ax in xgmap.get(frozenset({m.home_team, m.away_team}), []):
                if abs((d - m.match_date).days) <= 2:
                    # align xG to results.csv home/away orientation
                    matched = (hx, ax) if fh == m.home_team else (ax, hx)
                    break
        if matched:
            out.append(Match(m.match_date, m.home_team, m.away_team, matched[0], matched[1],
                             m.tournament, m.neutral))
            hit += 1
        else:
            out.append(m)
    return out, hit


def eval_games(allm):
    """Played 2026 WC matches (results judged by real goals) + neutral flag."""
    neu = {}
    for r in csv.DictReader(open("data/results.csv", encoding="utf-8")):
        neu[(r["date"], norm(r["home_team"]), norm(r["away_team"]))] = \
            str(r.get("neutral", "")).upper() == "TRUE"
    out = []
    for m in allm:
        if "World Cup" in m.tournament and m.match_date >= date(2026, 6, 1):
            key = (m.match_date.strftime("%Y-%m-%d"), m.home_team, m.away_team)
            out.append((m, neu.get(key, True)))
    out.sort(key=lambda x: x[0].match_date)
    return out


def score(train, games, ranks, ko_only=False):
    pe = PoissonPredictor()
    n = brier = hit = dec = dec_hit = 0
    for m, neutral in games:
        if ko_only and m.match_date < date(2026, 6, 28):
            continue
        prior = [x for x in train if x.match_date < m.match_date]
        c = StrengthCalculator(prior, ranks, ref_date=m.match_date)
        hs = c.compute(m.home_team); aws = c.compute(m.away_team)
        hm, am, _ = h2h_adjustment(m.home_team, m.away_team, train)
        if hm != 1 or am != 1:
            hs = TeamStrength(m.home_team, hs.attack * hm, hs.defense, hs.sample_weight)
            aws = TeamStrength(m.away_team, aws.attack * am, aws.defense, aws.sample_weight)
        P = pe.predict(hs, aws, neutral=neutral).probs()
        act = "W" if m.home_score > m.away_score else ("D" if m.home_score == m.away_score else "L")
        brier += sum((P[k] - (1.0 if k == act else 0.0)) ** 2 for k in "WDL")
        ok = max(P, key=P.get) == act
        hit += ok; n += 1
        if act != "D":
            dec += 1; dec_hit += ok
    return {"n": n, "acc": hit / n, "brier": brier / n, "dec": dec_hit / dec}


def run():
    allm = load_matches("data/results.csv")
    ranks = builtin_ranks()
    xgmap = load_xg_map()
    over, hit = overlay(allm, xgmap)
    games = eval_games(allm)
    total_xg = sum(len(v) for v in xgmap.values())
    print("=" * 66)
    print(f"  Direction 2: xG overlay vs goals baseline  (xG matched {hit}/{total_xg})")
    print("=" * 66)
    for label, ko in [("all 2026 WC", False), ("knockout only (06-28+)", True)]:
        b = score(allm, games, ranks, ko)
        x = score(over, games, ranks, ko)
        print(f"\n  [{label}] sample {b['n']}")
        print(f"    {'':10}{'dir hit':>8}{'decisive':>10}{'Brier':>10}")
        print(f"    goals base{b['acc']:>7.0%}{b['dec']:>10.0%}{b['brier']:>10.4f}")
        print(f"    xG overlay{x['acc']:>7.0%}{x['dec']:>10.0%}{x['brier']:>10.4f}"
              f"   (dBrier {x['brier']-b['brier']:+.4f})")
    print("\n  watch: xG-overlay Brier down = xG-for-goals is more accurate, worth shipping.")


if __name__ == "__main__":
    run()
