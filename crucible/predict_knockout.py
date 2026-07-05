"""
predict_knockout.py — predict the Round-of-32 advancers vs actual (no betting)
=============================================================================
Data source: L1 results.csv (martj42 international results, full group stage).
Flow:
  1. reconstruct the 12 groups from the full group stage (each group = 4 teams
     that all played each other = a 4-clique)
  2. actual R32: real points -> top 2 per group + 8 best thirds (2026 rule)
  3. predicted R32 (model expected points):
       A frozen  — one model from pre-tournament data
       B rolling — recompute per match from latest data (no look-ahead)
  4. predicted vs actual, count how many teams differ
Usage: python crucible/predict_knockout.py
"""

import sys, os
from itertools import combinations
from collections import defaultdict
from datetime import date

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from oracle.model.goal_miner import load_matches, builtin_ranks
from oracle.model.mundial_prophet import StrengthCalculator, PoissonPredictor, predict_match

START = date(2026, 6, 11)
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "test_output")
os.makedirs(OUT, exist_ok=True)


def predict(calc, pe, home, away, hist):
    return predict_match(home, away, calc, hist, neutral=True, predictor=pe)


def find_groups(adj, teams):
    """12 groups = 12 four-cliques (4 teams that all played each other)."""
    used, groups = set(), []
    for t in teams:
        if t in used:
            continue
        nb = [x for x in adj[t] if x not in used]
        for trio in combinations(nb, 3):
            g = {t, *trio}
            if all(b in adj[a] for a, b in combinations(g, 2)):
                groups.append(sorted(g)); used |= g
                break
    return groups


def advancers(groups, rank_group):
    """Top 2 per group + 8 best thirds. rank_group(g) -> (ordered list, key dict)."""
    adv, thirds = set(), []
    for g in groups:
        order, key = rank_group(g)
        adv.add(order[0]); adv.add(order[1])
        thirds.append((order[2], key[order[2]]))
    thirds.sort(key=lambda r: r[1], reverse=True)
    best_thirds = [t for t, _ in thirds[:8]]
    return adv | set(best_thirds), best_thirds


def _run():
    m = load_matches("data/results.csv")
    ranks = builtin_ranks(); pe = PoissonPredictor()
    wc = [x for x in m if x.tournament == "FIFA World Cup" and x.match_date.year == 2026]

    adj = defaultdict(set)
    for x in wc:
        adj[x.home_team].add(x.away_team); adj[x.away_team].add(x.home_team)
    teams = sorted(adj)
    groups = find_groups(adj, teams)
    print(f"reconstructed {len(groups)} groups:")
    for i, g in enumerate(groups):
        print(f"  Group {chr(65+i)}: {' '.join(g)}")
    if len(groups) != 12:
        print("WARN: groups != 12, data may still be incomplete"); return

    in_group = {}
    for i, g in enumerate(groups):
        for t in g:
            in_group[t] = i
    gmatches = [x for x in wc if in_group.get(x.home_team) == in_group.get(x.away_team)]

    # ── actual points ranking ──
    def actual_rank(g):
        pts = defaultdict(int); gd = defaultdict(int); gf = defaultdict(int)
        for x in gmatches:
            if x.home_team in g and x.away_team in g:
                h, a, hs, as_ = x.home_team, x.away_team, x.home_score, x.away_score
                gf[h] += hs; gf[a] += as_; gd[h] += hs - as_; gd[a] += as_ - hs
                if hs > as_: pts[h] += 3
                elif hs < as_: pts[a] += 3
                else: pts[h] += 1; pts[a] += 1
        key = {t: (pts[t], gd[t], gf[t]) for t in g}
        return sorted(g, key=lambda t: key[t], reverse=True), key

    # ── model expected-points ranking (calc_fn(match)->calc, hist_fn(match)->hist) ──
    def model_rank(g, calc_fn, hist_fn):
        ep = defaultdict(float); egd = defaultdict(float)
        for x in gmatches:
            if x.home_team in g and x.away_team in g:
                pr = predict(calc_fn(x), pe, x.home_team, x.away_team, hist_fn(x))
                p = pr.probs()
                ep[x.home_team] += 3 * p["W"] + p["D"]; ep[x.away_team] += 3 * p["L"] + p["D"]
                egd[x.home_team] += pr.lambda_home - pr.lambda_away
                egd[x.away_team] += pr.lambda_away - pr.lambda_home
        key = {t: (round(ep[t], 3), round(egd[t], 3)) for t in g}
        return sorted(g, key=lambda t: key[t], reverse=True), key

    actual32, _ = advancers(groups, actual_rank)

    # A frozen
    pre = [x for x in m if x.match_date < START]
    calc_frozen = StrengthCalculator(pre, ranks, ref_date=START)
    pred_A, _ = advancers(groups, lambda g: model_rank(g, lambda x: calc_frozen, lambda x: pre))

    # B rolling (recompute per match from pre-match data, cached by date)
    cache = {}
    def roll_calc(x):
        d = x.match_date
        if d not in cache:
            past = [y for y in m if y.match_date < d]
            cache[d] = (StrengthCalculator(past, ranks, ref_date=d), past)
        return cache[d][0]
    def roll_hist(x):
        return cache[x.match_date][1]
    pred_B, _ = advancers(groups, lambda g: model_rank(g, roll_calc, roll_hist))

    # ── compare ──
    def compare(name, pred):
        missed = actual32 - pred       # advanced but not predicted
        extra = pred - actual32        # predicted but didn't advance
        hit = len(actual32 & pred)
        print(f"\n  {name}: hit {hit}/32  (off by {len(missed)})")
        print(f"    missed (advanced, not predicted): {' '.join(sorted(missed)) or 'none'}")
        print(f"    wrong  (predicted, didn't advance): {' '.join(sorted(extra)) or 'none'}")

    print(f"\nactual R32 advancers: {' '.join(sorted(actual32))}")
    print("=" * 70)
    compare("A frozen (pre-tournament)", pred_A)
    compare("B rolling (per-match update)", pred_B)
    print("=" * 70)


def run():
    """Run the R32 backtest and mirror the full output to test_output/knockout_r32.txt."""
    import io, contextlib
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        _run()
    text = buf.getvalue()
    print(text, end="")
    path = os.path.join(OUT, "knockout_r32.txt")
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)
    print(f"report -> {path}")


if __name__ == "__main__":
    run()
