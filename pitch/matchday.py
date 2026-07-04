"""
matchday.py — daily live betting pipeline (fixed: data -> model -> Kelly -> hedge)
=================================================================================
One command, deterministic output for given data. Shares hedge_strategy.decide
with backtest_daily, so "how to bet today" and "historical backtest" use identical
logic (no drift between manual runs).

Fixed flow (not manual):
  [1] update international results (results.csv)  -- strength-model input
  [2] fetch today's CSLC open odds (straight + handicap)
  [3] per match: no-look-ahead strength model -> three-core + Kelly + hedge -> advice

Usage:
  python pitch/matchday.py             normal run (fetch latest data)
  python pitch/matchday.py --no-fetch  skip fetching, debug with the last local result
"""

import sys, os, urllib.request
from datetime import date

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # put repo root on import path
from oracle.core.goal_miner import load_matches, builtin_ranks, cn, norm, TEAM_CN
from oracle.core.mundial_prophet import (
    StrengthCalculator, PoissonPredictor, h2h_adjustment, TeamStrength,
)
from oracle.strategy.hedge_strategy import decide, STAKE_TIERS
from oracle.strategy.xg_luck import luck_note

# --big: remove the 300 cap, scale up when certainty is high (default top tier 6%=300; big 12%=600)
BIG_TIERS = ((0.85, 0.12), (0.70, 0.08), (0.50, 0.04))

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))  # repo root (parent of pitch)
RESULTS_CSV = os.path.join(ROOT, "data", "results.csv")
RESULTS_URL = "https://raw.githubusercontent.com/martj42/international_results/master/results.csv"
INIT_CAPITAL = 5000.0

CN = {"W": "Win", "D": "Draw", "L": "Loss"}
HCN = {"W": "H-Win", "D": "H-Draw", "L": "H-Loss"}   # handicap-adjusted
CN_TO_EN = {v: k for k, v in TEAM_CN.items()}


def resolve(name: str) -> str:
    name = name.strip()
    return CN_TO_EN.get(name, norm(name))


# ── [1] data ────────────────────────────────────────────────
def update_results():
    print("[1/3] updating international results (results.csv) ...")
    try:
        urllib.request.urlretrieve(RESULTS_URL, RESULTS_CSV)
        n = len(load_matches(RESULTS_CSV))
        print(f"      done: {n} matches")
    except Exception as e:
        print(f"      failed ({e}), continuing with local cache")


# ── [2] today's CSLC open odds ──────────────────────────────
def fetch_today():
    print("[2/3] fetching today's CSLC open odds (fetch_cslc) ...")
    from oracle.io.fetch_cslc import fetch
    rows = fetch()
    games = []
    for r in rows:
        if not r.get("H"):
            continue
        spf = {"W": float(r["H"]), "D": float(r["D"]), "L": float(r["A"])}
        hspf = []
        if r.get("HH") and r.get("HD") and r.get("HA"):
            try:
                hspf = [(int(r["handicap"]),
                         {"W": float(r["HH"]), "D": float(r["HD"]), "L": float(r["HA"])})]
            except (ValueError, TypeError):
                pass
        games.append({
            "no": r.get("matchNo", ""), "date": r.get("matchDate", ""),
            "home_cn": r["homeTeam_cn"], "away_cn": r["awayTeam_cn"],
            "home": resolve(r["homeTeam"]), "away": resolve(r["awayTeam"]),
            "spf": spf, "hspf": hspf,
        })
    print(f"      {len(games)} World Cup matches today")
    return games


# ── [3] per-match decision output ───────────────────────────
def show(g, dec, mp, sw):
    B = "═" * 56
    print(f"\n╔{B}╗")
    print(f"  [{g['no']}] {g['home']} vs {g['away']}  (sample {sw:.0f})")
    print(f"  model: W {mp['W']:.0%} D {mp['D']:.0%} L {mp['L']:.0%}"
          f"  | straight {g['spf']['W']:.2f}/{g['spf']['D']:.2f}/{g['spf']['L']:.2f}", end="")
    if g["hspf"]:
        hc, ho = g["hspf"][0]
        print(f"  | hcap {hc:+d} {ho['W']:.2f}/{ho['D']:.2f}/{ho['L']:.2f}")
    else:
        print()
    note = luck_note(g["home"], g["away"])
    if note:
        print(note)
    print(f"╟{'─'*56}╢")

    if dec.action == "skip":
        print(f"  x skip   {dec.basis}")
        print(f"╚{B}╝")
        return

    if dec.action == "single":
        print(f"  * single [{CN[dec.choice]}] {dec.total:.0f} @{dec.odds_single:.2f}")
        print(f"    {dec.basis}")
        print(f"╚{B}╝")
        return

    # hedge
    tag = HCN if dec.handicap != 0 else CN
    total = dec.total
    p_main = dec.main_amt * dec.odds_main - total
    p_ins = dec.insure_amt * dec.odds_insure - total
    line = f"handicap {dec.handicap:+d}" if dec.handicap != 0 else "straight"
    print(f"  * hedge ({line})  total {total:.0f}")
    print(f"    main {tag[dec.main]} {dec.main_amt:.0f} @{dec.odds_main:.2f}"
          f"   +   insure {tag[dec.insure]} {dec.insure_amt:.0f} @{dec.odds_insure:.2f}")
    print(f"    main hits -> {p_main:+.0f}  insure hits -> {p_ins:+.0f}  gap ({tag[dec.gap]}) hits -> {-total:+.0f}")
    print(f"    {dec.basis}")
    print(f"╚{B}╝")


def run():
    if "--no-fetch" not in sys.argv:
        update_results()
    matches = load_matches(RESULTS_CSV)
    ranks = builtin_ranks()
    pred_engine = PoissonPredictor()
    calc = StrengthCalculator(matches, ranks, ref_date=date.today())

    games = [] if "--no-fetch" in sys.argv else fetch_today()
    if not games:
        print("[3/3] no World Cup matches on sale today (or --no-fetch)")
        return

    # CSLC lists by match date (Beijing time); one release spans several days.
    # Group by date; by default only run the nearest day.
    from collections import defaultdict
    by_date = defaultdict(list)
    for g in games:
        by_date[g["date"]].append(g)
    dates = sorted(by_date)
    date_args = [a for a in sys.argv[1:] if not a.startswith("--")]
    if "--all" in sys.argv:
        target_dates = dates
    elif date_args:
        target_dates = [d for d in dates if d in date_args]
    else:
        target_dates = dates[:1]  # default: nearest match day = today

    print(f"[3/3] model -> Kelly -> hedge")
    print(f"      on sale: {', '.join(f'{d}({len(by_date[d])})' for d in dates)}")
    print(f"      analyzing: {', '.join(target_dates)}  (pick a date: python pitch/matchday.py 06-27 | all: --all)")

    tiers = BIG_TIERS if "--big" in sys.argv else STAKE_TIERS
    if "--big" in sys.argv:
        print(f"      sizing: --big removes the 300 cap (top tier 12% = 600)")
    cap = INIT_CAPITAL
    games = [g for d in target_dates for g in by_date[d]]
    for g in games:
        hs = calc.compute(g["home"])
        aws = calc.compute(g["away"])
        hm, am, _ = h2h_adjustment(g["home"], g["away"], matches)
        if hm != 1.0 or am != 1.0:
            hs = TeamStrength(g["home"], hs.attack * hm, hs.defense, hs.sample_weight)
            aws = TeamStrength(g["away"], aws.attack * am, aws.defense, aws.sample_weight)
        pred = pred_engine.predict(hs, aws, neutral=True)
        sw = min(hs.sample_weight, aws.sample_weight)
        dec = decide(pred, g["spf"], g["hspf"], sw, cap, tiers)
        show(g, dec, pred.probs(), sw)

    print(f"\n  capital base: {cap:.0f} | note: before betting, manually confirm injuries/collusion/rotation/weather")


if __name__ == "__main__":
    run()
