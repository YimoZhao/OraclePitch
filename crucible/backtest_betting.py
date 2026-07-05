"""
backtest_betting.py — full betting backtest WITH the analyst's (AI) decisions
=============================================================================
Task 2. Unlike backtest_model (pure accuracy), this one bets. For every 2026 WC
match that had CSLC odds (data/cslc_history.csv closing quotes), it rolls the model
(no look-ahead), builds the strategy board, and I (the analyst) pick a strategy and
size it by an EXPLICIT, self-executing policy. Then it settles P&L against the real
score. Report -> crucible/test_output/betting_backtest.txt.

The lottery is structurally -EV; the goal is disciplined LOSS MINIMISATION + learning,
not profit. The policy below is my judgement made concrete (three-factor discipline:
model win-rate / market-vs-model certainty / payout).

MY STRATEGY (recorded concretely, applied to every match):
  1. SINGLE (单压) — when the favourite is BOTH high-certainty and high-win-rate
     (cert >= 0.75 AND win >= 0.55). Model & market agree -> take the simple upside.
     Stake by certainty tier: cert>=0.90 -> 100, >=0.80 -> 70, else 50.
  2. HEDGE (对冲) — else, when some line (straight OR handicap) has a clearly low-prob
     gap (hedge win >= 0.75, i.e. gap <= 25%) AND the guaranteed rate is near/above the
     true break-even (EV >= -3%). Cover the other two outcomes to cut variance.
     100 split main/insure by lean allocation. Handicap lines are allowed and preferred
     when they give the better hedge.
  3. LOTTERY (小额彩票) — separately, once per match-day: parlay that day's 3 highest-
     certainty favourites + 1 lower-certainty one (the "uncertain leg"), stake 20. Tiny
     money, high odds, all legs must win.
  4. SKIP — low certainty (<0.75) and no tolerable hedge: no bet.
"""

import os, sys, csv
from datetime import datetime
from collections import defaultdict

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
from oracle.model.goal_miner import load_matches, builtin_ranks, cn, norm
from oracle.model.mundial_prophet import (
    StrengthCalculator, PoissonPredictor, predict_match, handicap_probs,
)
from oracle.strategy.hedge_strategy import (
    OUTCOMES, check_feasible, result_for_handicap, _devig, _certainty,
)

OUT = os.path.join(HERE, "test_output")
os.makedirs(OUT, exist_ok=True)
CSLC = "data/cslc_history.csv"
RESULTS = "data/results.csv"

BUDGET = 5000.0
SINGLE_CERT, SINGLE_WIN = 0.75, 0.55      # single-bet gate
HEDGE_WIN, HEDGE_EV = 0.75, -0.03         # hedge gate (gap<=25%, near/above break-even)
LOTTERY_CERT = 0.65                       # parlay: 3 favourites >= this + 1 least-certain leg
HEDGE_STAKE, LOTTERY_STAKE = 100.0, 20.0


def single_stake(cert):
    return 100.0 if cert >= 0.90 else (70.0 if cert >= 0.80 else 50.0)


# ── data: per-match closing straight + handicap lines + actual score ──────────
def load_closing():
    rows = list(csv.DictReader(open(CSLC, encoding="utf-8")))
    spf, hspf = defaultdict(list), defaultdict(list)
    for r in rows:
        key = (r["matchDate"], r["homeTeam"], r["awayTeam"])
        if r["type"] == "spf":
            spf[key].append(r)
        elif r["type"] == "hspf":
            hspf[(key, int(r["handicap"]))].append(r)
    games = []
    for key, rl in spf.items():
        last = sorted(rl, key=lambda x: x["timestamp"])[-1]
        s = last["score"]
        if ":" not in s:
            continue
        hs, as_ = int(s.split(":")[0]), int(s.split(":")[1])
        hlines = []
        for (k2, hc), hrl in hspf.items():
            if k2 == key:
                hl = sorted(hrl, key=lambda x: x["timestamp"])[-1]
                hlines.append((hc, {"W": float(hl["H"]), "D": float(hl["D"]), "L": float(hl["A"])}))
        games.append({
            "date": key[0], "home": key[1], "away": key[2], "hs": hs, "as": as_,
            "spf": {"W": float(last["H"]), "D": float(last["D"]), "L": float(last["A"])},
            "hlines": hlines,
        })
    games.sort(key=lambda g: (g["date"], g["home"]))
    return games


# ── options on one line (single + hedge), with concrete settleable picks ──────
def line_options(hc, probs, odds):
    mk = _devig(odds)
    c = max(probs, key=probs.get)
    single = {"kind": "single", "hc": hc, "pick": c, "odds": odds[c],
              "win": probs[c], "pay": odds[c] - 1.0, "cert": _certainty(probs[c], mk[c]),
              "ev": probs[c] * odds[c] - 1.0}
    gap = min(probs, key=probs.get)
    cov = sorted((k for k in OUTCOMES if k != gap), key=lambda k: probs[k], reverse=True)
    hedge = None
    if check_feasible(odds[cov[0]], odds[cov[1]]):
        om, oi = odds[cov[0]], odds[cov[1]]
        rate = 1.0 / (1.0 / om + 1.0 / oi) - 1.0
        gp = probs[gap]
        hedge = {"kind": "hedge", "hc": hc, "gap": gap, "cov": cov, "om": om, "oi": oi,
                 "win": 1.0 - gp, "pay": rate, "cert": _certainty(gp, mk[gap]),
                 "ev": (1.0 - gp) * rate - gp}
    return single, hedge


def decide(lines):
    """Apply MY policy across all lines (straight + handicaps) -> (kind, option, reason)."""
    singles, hedges = [], []
    for hc, probs, odds in lines:
        s, h = line_options(hc, probs, odds)
        singles.append(s)
        if h:
            hedges.append(h)
    best_single = max(singles, key=lambda s: (s["cert"], s["win"]))
    best_hedge = max(hedges, key=lambda h: h["ev"]) if hedges else None

    if best_single["cert"] >= SINGLE_CERT and best_single["win"] >= SINGLE_WIN:
        return "single", best_single, (
            f"cert {best_single['cert']:.0%}>=75% & win {best_single['win']:.0%}>=55% "
            f"-> back favourite {best_single['pick']}@{best_single['odds']:.2f}")
    if best_hedge and best_hedge["win"] >= HEDGE_WIN and best_hedge["ev"] >= HEDGE_EV:
        lbl = "straight" if best_hedge["hc"] == 0 else f"hcap{best_hedge['hc']:+d}"
        return "hedge", best_hedge, (
            f"gap {best_hedge['gap']} only {1-best_hedge['win']:.0%}, rate {best_hedge['pay']:+.0%}, "
            f"EV {best_hedge['ev']:+.0%} on {lbl} -> cover, cut variance")
    return "skip", best_single, (
        f"top cert {best_single['cert']:.0%}<75% and no hedge with EV>=-3% -> skip")


# ── settlement ────────────────────────────────────────────────────────────────
def settle(kind, opt, hs, as_):
    res = result_for_handicap(hs, as_, opt["hc"])
    if kind == "single":
        stake = single_stake(opt["cert"])
        win = res == opt["pick"]
        return stake, (stake * (opt["odds"] - 1.0) if win else -stake), win
    # hedge
    om, oi, cov = opt["om"], opt["oi"], opt["cov"]
    lean = 0.2 * (1.0 / om) + 0.8 * (1.0 - 1.0 / oi)
    total = HEDGE_STAKE
    ma = round(total * lean); ia = total - ma
    if res == opt["gap"]:
        return total, -total, False
    if res == cov[0]:
        return total, ma * om - total, True
    return total, ia * oi - total, True


def run():
    allm = load_matches(RESULTS)
    ranks = builtin_ranks()
    pe = PoissonPredictor()
    games = load_closing()
    if not games:
        print("no closing odds with scores in data/cslc_history.csv")
        return

    lines_out = []
    def out(s=""):
        print(s); lines_out.append(s)

    out("=" * 92)
    out("  FULL BETTING BACKTEST — analyst decisions (single / hedge / lottery), rolling model")
    out(f"  {len(games)} matches with CSLC odds | {games[0]['date']} -> {games[-1]['date']} | budget {BUDGET:.0f}")
    out("=" * 92)
    out(__doc__.split("MY STRATEGY")[1].rstrip())   # echo the strategy into the report
    out("=" * 92)

    balance = BUDGET
    peak = BUDGET
    max_dd = 0.0
    streak = worst_streak = 0
    stat = {k: {"n": 0, "win": 0, "staked": 0.0, "pnl": 0.0} for k in ("single", "hedge", "lottery")}
    lotto_legs = defaultdict(list)   # date -> [leg dicts] for that day's parlay

    out("\n  --- per-match decisions & execution ---")
    for g in games:
        home, away = norm(g["home"]), norm(g["away"])
        md = datetime.strptime(g["date"], "%Y-%m-%d").date()
        past = [m for m in allm if m.match_date < md]           # no look-ahead
        calc = StrengthCalculator(past, ranks, ref_date=md)     # decay relative to match date
        pred = predict_match(home, away, calc, past, neutral=True, predictor=pe)

        # build lines: straight + each handicap
        lines = [(0, pred.probs(), g["spf"])]
        for hc, odds in g["hlines"]:
            lines.append((hc, handicap_probs(pred, hc), odds))

        kind, opt, why = decide(lines)

        # collect a lottery leg (straight favourite) for this match-day
        s0, _ = line_options(0, pred.probs(), g["spf"])
        lotto_legs[g["date"]].append({"m": g, "pick": s0["pick"], "odds": s0["odds"],
                                       "cert": s0["cert"], "win": s0["win"]})

        tag = f"{g['date']} {cn(g['home'])} {g['hs']}-{g['as']} {cn(g['away'])}"
        if kind == "skip":
            out(f"  SKIP   {tag:<34} | {why}")
            continue
        stake, pnl, win = settle(kind, opt, g["hs"], g["as"])
        balance += pnl
        peak = max(peak, balance); max_dd = max(max_dd, peak - balance)
        streak = streak + 1 if pnl < 0 else 0
        worst_streak = max(worst_streak, streak)
        st = stat[kind]
        st["n"] += 1; st["win"] += win; st["staked"] += stake; st["pnl"] += pnl
        res = result_for_handicap(g["hs"], g["as"], opt["hc"])
        out(f"  {kind.upper():<6} {tag:<34} | stake {stake:>4.0f}  "
            f"{'WIN ' if win else 'LOSS'} {pnl:>+7.1f}  bal {balance:>7.1f}  (result {res})")
        out(f"         reason: {why}")

    # ── lottery: one parlay per match-day (3 high-cert + 1 uncertain leg) ──
    out("\n  --- lottery parlays (one per match-day: 3 high-cert favourites + 1 uncertain) ---")
    for d in sorted(lotto_legs):
        legs = sorted(lotto_legs[d], key=lambda l: -l["cert"])
        high = [l for l in legs if l["cert"] >= LOTTERY_CERT][:3]
        rest = [l for l in legs if l not in high]
        if len(high) < 3 or not rest:
            continue
        unc = min(rest, key=lambda l: l["cert"])   # least-certain remaining favourite = the gamble leg
        picked = high + [unc]
        odds_prod = 1.0
        allwin = True
        names = []
        for l in picked:
            res = result_for_handicap(l["m"]["hs"], l["m"]["as"], 0)
            odds_prod *= l["odds"]
            allwin = allwin and (res == l["pick"])
            names.append(f"{cn(l['m']['home'])}({l['pick']}@{l['odds']:.2f},{l['cert']:.0%})")
        stake = LOTTERY_STAKE
        pnl = stake * (odds_prod - 1.0) if allwin else -stake
        balance += pnl
        peak = max(peak, balance); max_dd = max(max_dd, peak - balance)
        streak = streak + 1 if pnl < 0 else 0
        worst_streak = max(worst_streak, streak)
        st = stat["lottery"]
        st["n"] += 1; st["win"] += allwin; st["staked"] += stake; st["pnl"] += pnl
        out(f"  {d}  x{len(picked)} @{odds_prod:>6.1f}  stake {stake:.0f}  "
            f"{'WIN ' if allwin else 'LOSS'} {pnl:>+7.1f}  bal {balance:>7.1f}")
        out(f"         legs: {' + '.join(names)}")

    # ── summary ──
    total_staked = sum(s["staked"] for s in stat.values())
    total_pnl = sum(s["pnl"] for s in stat.values())
    out("\n" + "=" * 92)
    out("  SUMMARY")
    out(f"  {'strategy':<10}{'bets':>6}{'win%':>7}{'staked':>10}{'P&L':>10}{'ROI':>8}")
    for k in ("single", "hedge", "lottery"):
        s = stat[k]
        if s["n"] == 0:
            continue
        out(f"  {k:<10}{s['n']:>6}{s['win']/s['n']:>7.0%}{s['staked']:>10.0f}{s['pnl']:>+10.1f}"
            f"{(s['pnl']/s['staked'] if s['staked'] else 0):>+8.0%}")
    out("  " + "-" * 50)
    out(f"  {'TOTAL':<10}{sum(s['n'] for s in stat.values()):>6}{'':>7}{total_staked:>10.0f}"
        f"{total_pnl:>+10.1f}{(total_pnl/total_staked if total_staked else 0):>+8.0%}")
    out(f"\n  final balance {balance:.1f} / {BUDGET:.0f}  ({(balance-BUDGET):+.1f})")
    out(f"  max drawdown  {max_dd:.1f}  ({max_dd/BUDGET:.1%} of budget)")
    out(f"  worst losing streak  {worst_streak}")
    out("  reminder: the lottery is structurally -EV; -ROI is expected. this measures how")
    out("  well the discipline (single/hedge/lottery selection) LIMITS the loss, not profit.")
    out("=" * 92)

    path = os.path.join(OUT, "betting_backtest.txt")
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines_out) + "\n")
    print(f"\nreport -> {path}")


if __name__ == "__main__":
    run()
