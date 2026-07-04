"""
backtest_daily.py — live-strategy rolling backtest (for daily real-time review)
==============================================================================
Rolling backtest over "all closing CSLC odds scraped so far (straight + handicap)
+ actual scores". Re-run after each fresh scrape to see the strategy's real
performance to date.

Strict no look-ahead:
  each match recomputes strength only from history before match_date; H2H too.

Strategy = hedge + three-core + fractional Kelly (see hedge_strategy.py):
  win-rate / payout / certainty decide single vs hedge vs skip; Kelly sets the stake;
  the handicap line is just a tool to push the "gap" onto a low-probability outcome.

Metrics: net P&L / final balance / ROI / max drawdown / max consecutive losses.

Usage: python crucible/backtest_daily.py
Output: console + test_output/backtest_daily.txt + .json
"""

import csv, os, sys, json, time, subprocess
from datetime import datetime
from collections import defaultdict

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from oracle.model.goal_miner import load_matches, builtin_ranks, cn
from oracle.model.mundial_prophet import (
    StrengthCalculator, PoissonPredictor,
    h2h_adjustment, TeamStrength, brier_score,
)
from oracle.strategy.hedge_strategy import decide, result_for_handicap

# ── config ──────────────────────────────────────────────────
CSLC_CSV = "data/cslc_history.csv"
RESULTS_CSV = "data/results.csv"
OUT = "test_output"
INIT_CAPITAL = 5000.0

CN = {"W": "W", "D": "D", "L": "L"}
HCN = {"W": "HW", "D": "HD", "L": "HL"}   # handicap-adjusted
os.makedirs(OUT, exist_ok=True)


# ── data refresh: baked into the backtest, auto re-scrape when stale ──────────
def ensure_fresh_cslc(max_age_hours=3.0):
    """Ensure the CSLC history is fresh before backtesting. If older than
    max_age_hours, run the scraper for an incremental update. Pass --no-refresh
    to skip (fast iteration)."""
    if "--no-refresh" in sys.argv:
        print("[data] --no-refresh, skipping scrape")
        return
    if os.path.exists(CSLC_CSV):
        age_h = (time.time() - os.path.getmtime(CSLC_CSV)) / 3600
        if age_h < max_age_hours:
            print(f"[data] CSLC odds updated {age_h:.1f}h ago, no re-scrape")
            return
    print("[data] CSLC odds stale, running fetch_cslc_history.py (incremental)...")
    try:
        subprocess.run([sys.executable, "oracle/scout/fetch_cslc_history.py"],
                       check=True, cwd=os.path.dirname(os.path.abspath(__file__)))
    except Exception as e:
        print(f"[data] scrape failed ({e}), continuing with existing data")


# ── data: per-match closing straight + handicap lines + actual score ────────
def load_cslc_closing(path=CSLC_CSV):
    rows = list(csv.DictReader(open(path, encoding="utf-8")))
    spf = defaultdict(list)
    hspf = defaultdict(list)  # key=(match, handicap)
    for r in rows:
        key = (r["matchDate"], r["homeTeam"], r["awayTeam"])
        if r["type"] == "spf":
            spf[key].append(r)
        elif r["type"] == "hspf":
            hspf[(key, int(r["handicap"]))].append(r)

    games = []
    for key, rlist in spf.items():
        last = sorted(rlist, key=lambda x: x["timestamp"])[-1]
        score = last["score"]
        if ":" not in score:
            continue
        hs, as_ = int(score.split(":")[0]), int(score.split(":")[1])
        result = "W" if hs > as_ else ("D" if hs == as_ else "L")

        # all handicap lines for this match (closing quote each)
        hspf_lines = []
        for (k2, hc), hrl in hspf.items():
            if k2 != key:
                continue
            hlast = sorted(hrl, key=lambda x: x["timestamp"])[-1]
            hspf_lines.append((hc, {"W": float(hlast["H"]),
                                    "D": float(hlast["D"]),
                                    "L": float(hlast["A"])}))

        games.append({
            "date": key[0], "home": key[1], "away": key[2],
            "score": score, "home_score": hs, "away_score": as_, "result": result,
            "spf": {"W": float(last["H"]), "D": float(last["D"]), "L": float(last["A"])},
            "hspf_lines": hspf_lines,
        })
    games.sort(key=lambda g: (g["date"], g["home"]))
    return games


# ── per match: no-look-ahead model prediction ──────────────────────────────
def rolling_predict(all_matches, ranks, pred_engine, home, away, match_date):
    past = [m for m in all_matches if m.match_date < match_date]  # no peeking
    calc = StrengthCalculator(past, ranks, ref_date=match_date)
    hs = calc.compute(home)
    aws = calc.compute(away)
    hm, am, _ = h2h_adjustment(home, away, past)  # H2H also pre-match only
    if hm != 1.0 or am != 1.0:
        hs = TeamStrength(home, hs.attack * hm, hs.defense, hs.sample_weight)
        aws = TeamStrength(away, aws.attack * am, aws.defense, aws.sample_weight)
    pred = pred_engine.predict(hs, aws, neutral=True)
    return pred, min(hs.sample_weight, aws.sample_weight)


# ── per match: settle P&L from the decision ─────────────────────────────────
def settle(dec, g):
    """Return (stake, pnl, note). stake=0 means no bet."""
    if dec.action == "skip":
        return 0.0, 0.0, "skip"

    if dec.action == "single":
        o = dec.odds_single
        pnl = dec.total * (o - 1) if dec.choice == g["result"] else -dec.total
        return dec.total, pnl, f"single {CN[dec.choice]}"

    # hedge: use post-handicap result to judge main/insure/gap
    res_hc = result_for_handicap(g["home_score"], g["away_score"], dec.handicap)
    if res_hc == dec.main:
        pnl = dec.main_amt * dec.odds_main - dec.total
    elif res_hc == dec.insure:
        pnl = dec.insure_amt * dec.odds_insure - dec.total
    else:  # gap hits, full loss
        pnl = -dec.total
    tag = HCN if dec.handicap != 0 else CN
    return dec.total, pnl, f"{tag[dec.main]}+{tag[dec.insure]}"


# ── main backtest ───────────────────────────────────────────────────────────
def run():
    ensure_fresh_cslc()   # baked in: refresh CSLC data before backtest
    all_matches = load_matches(RESULTS_CSV)
    ranks = builtin_ranks()
    pred_engine = PoissonPredictor()
    games = load_cslc_closing()

    out_path = os.path.join(OUT, "backtest_daily.txt")
    f = open(out_path, "w", encoding="utf-8")

    def w(line=""):
        print(line)
        f.write(line + "\n")

    w("=" * 116)
    w("  OraclePitch live-strategy rolling backtest (no look-ahead | hedge + three-core + fractional Kelly)")
    w(f"  {len(games)} matches | init {INIT_CAPITAL:.0f} | data: {CSLC_CSV} closing straight+handicap")
    w("=" * 116)
    w()
    w(f'{"#":>2} {"date":<11} {"match":<16} {"sc":>5} {"model":>10} '
      f'{"bet":<12} {"amt":>5} {"pnl":>7} {"bal":>7} {"L#":>3}  {"basis":<38}')
    w("-" * 116)

    cap = peak = INIT_CAPITAL
    max_dd = 0.0
    cur_streak = max_streak = 0
    bets = wins = 0
    total_bs = correct = 0
    log = []

    for idx, g in enumerate(games):
        home, away, result = g["home"], g["away"], g["result"]
        match_date = datetime.strptime(g["date"], "%Y-%m-%d").date()

        pred, sw = rolling_predict(all_matches, ranks, pred_engine, home, away, match_date)
        mp = pred.probs()

        total_bs += brier_score(mp, result)
        model_pick = max(mp, key=mp.get)
        if model_pick == result:
            correct += 1

        dec = decide(pred, g["spf"], g["hspf_lines"], sw, cap)
        stake, pnl, mode = settle(dec, g)

        if stake > 0:
            bets += 1
            if pnl > 0:
                wins += 1; cur_streak = 0
            elif pnl < 0:
                cur_streak += 1; max_streak = max(max_streak, cur_streak)
            else:
                cur_streak = 0
        cap += pnl
        peak = max(peak, cap)
        max_dd = max(max_dd, (peak - cap) / peak)

        hit = "✓" if model_pick == result else "✗"
        label = f"{home}vs{away}"[:14]
        model_s = f"{CN[model_pick]}{mp[model_pick]:.0%}({hit})"
        streak_s = str(cur_streak) if (stake > 0 and pnl < 0) else ""
        w(f'{idx+1:>2} {g["date"]}  {label:<14} {g["score"]:>5} {model_s:>11} '
          f'{mode:<12} {stake:>5.0f} {pnl:>+7.0f} {cap:>7.0f} {streak_s:>3}  {dec.basis:<38}')

        log.append({
            "date": g["date"], "home": home, "away": away, "score": g["score"],
            "result": result, "model_pick": model_pick, "model_conf": mp[model_pick],
            "sample_weight": round(sw, 1), "action": dec.action, "mode": mode,
            "basis": dec.basis, "stake": stake, "pnl": round(pnl, 1),
            "balance": round(cap, 1), "brier": round(brier_score(mp, result), 4),
        })

    # ── summary ─────────────────────────────────────────────
    n = len(games)
    pnl_total = cap - INIT_CAPITAL
    draws = [l for l in log if l["result"] == "D"]
    hedged = [l for l in log if l["action"] == "hedge"]
    singles = [l for l in log if l["action"] == "single"]

    w()
    w("=" * 116)
    w("  Summary")
    w("=" * 116)
    w(f"\n  matches {n} | dir acc {correct}/{n}={correct/n:.0%} | Brier {total_bs/n:.4f}"
      f" ({'better than random' if total_bs/n < 0.33 else 'worse than random'})")
    w(f"  draws {len(draws)}/{n} = {len(draws)/n:.0%}")
    w()
    w(f"  bets:              {bets}  (hedge {len(hedged)} / single {len(singles)} / skip {n-bets})")
    if bets:
        w(f"  wins:              {wins} ({wins/bets:.0%})")
    w(f"  net P&L:           {pnl_total:+.0f}")
    w(f"  final balance:     {cap:.0f}")
    w(f"  total ROI:         {pnl_total/INIT_CAPITAL:+.1%}")
    w(f"  * max drawdown:    {max_dd:.1%}")
    w(f"  * max consec losses: {max_streak}")
    w()
    w(f"  hedge {len(hedged)} P&L {sum(l['pnl'] for l in hedged):+.0f}"
      f" | single {len(singles)} P&L {sum(l['pnl'] for l in singles):+.0f}")
    w()
    w("=" * 116)
    f.close()

    with open(os.path.join(OUT, "backtest_daily.json"), "w", encoding="utf-8") as jf:
        json.dump({
            "summary": {
                "n": n, "accuracy": correct / n, "brier": total_bs / n,
                "draws": len(draws), "bets": bets, "wins": wins,
                "pnl": pnl_total, "final": cap, "roi": pnl_total / INIT_CAPITAL,
                "max_drawdown": max_dd, "max_consecutive_losses": max_streak,
                "hedge_count": len(hedged), "single_count": len(singles),
            },
            "matches": log,
        }, jf, ensure_ascii=False, indent=2)

    print(f"\nResult saved: {out_path}")


if __name__ == "__main__":
    run()
