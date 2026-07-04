"""
matchday.py — daily strategy board (fixed: data -> model -> strategy options)
=============================================================================
One command. For each on-sale match it prints the model read + a strategy board:
single / hedge, each with win-rate / payout / certainty / EV / risk (TRUE EV, no
mechanical filter). Plus a portfolio-level lottery (parlay) of the highest-certainty
favorites. AI + human pick which strategy and how much — the code is auxiliary.

Fixed flow:
  [1] update international results (results.csv)  -- strength-model input
  [2] fetch today's CSLC open odds (straight + handicap)
  [3] per match: no-look-ahead strength model -> strategy board + xG luck note

Usage:
  python pitch/matchday.py             normal run (fetch latest data)
  python pitch/matchday.py 07-05       a specific match day
  python pitch/matchday.py --all       all on-sale days
  python pitch/matchday.py --no-fetch  skip fetching, use the last local result
"""

import sys, os
from datetime import date

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # put repo root on import path
from oracle.model.goal_miner import load_matches, builtin_ranks, cn, norm, TEAM_CN
from oracle.model.mundial_prophet import (
    StrengthCalculator, PoissonPredictor, h2h_adjustment, TeamStrength,
)
from oracle.strategy.hedge_strategy import evaluate_strategies, parlay_profile
from oracle.strategy.mirage import luck_note
from oracle.scout.fetch_results import update_results, RESULTS_CSV

INIT_CAPITAL = 5000.0
CN_TO_EN = {v: k for k, v in TEAM_CN.items()}
PARLAY_CERT = 0.60   # a game's favorite becomes a parlay-leg candidate above this certainty


def resolve(name: str) -> str:
    name = name.strip()
    return CN_TO_EN.get(name, norm(name))


# ── [1] data: update international results (see oracle/scout/fetch_results.py) ──


# ── [2] today's CSLC open odds ──────────────────────────────
def fetch_today():
    print("[2/3] fetching today's CSLC open odds (fetch_cslc) ...")
    from oracle.scout.fetch_cslc import fetch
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
            "home": resolve(r["homeTeam"]), "away": resolve(r["awayTeam"]),
            "spf": spf, "hspf": hspf,
        })
    print(f"      {len(games)} World Cup matches today")
    return games


# ── [3] per-match strategy board ────────────────────────────
def show(g, profiles, mp, sw):
    B = "═" * 66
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
    print(f"╟{'─'*66}╢")
    print(f"  {'strategy':<8}{'line':<9}{'bet':<20}{'win':>5}{'pay':>6}{'cert':>6}{'EV':>6}  risk")
    for s in profiles:
        print(f"  {s.strategy:<8}{s.line:<9}{s.bet:<20}{s.win_rate:>5.0%}{s.payout:>6.2f}"
              f"{s.certainty:>6.0%}{s.ev:>+6.0%}  {s.risk}")
    print(f"╚{B}╝")


def run():
    if "--no-fetch" not in sys.argv:
        update_results()
    matches = load_matches(RESULTS_CSV)
    ranks = builtin_ranks()
    pe = PoissonPredictor()
    calc = StrengthCalculator(matches, ranks, ref_date=date.today())

    games = [] if "--no-fetch" in sys.argv else fetch_today()
    if not games:
        print("[3/3] no World Cup matches on sale today (or --no-fetch)")
        return

    # CSLC lists by match date (Beijing time); one release spans several days.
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

    print(f"[3/3] model -> strategy board (single / hedge / lottery, with true EV)")
    print(f"      on sale: {', '.join(f'{d}({len(by_date[d])})' for d in dates)}")
    print(f"      analyzing: {', '.join(target_dates)}  (pick a date: python pitch/matchday.py 06-27 | all: --all)")

    legs = []   # (label, win_rate, odds, certainty) — candidates for the portfolio parlay
    for g in (g for d in target_dates for g in by_date[d]):
        hs = calc.compute(g["home"])
        aws = calc.compute(g["away"])
        hm, am, _ = h2h_adjustment(g["home"], g["away"], matches)
        if hm != 1.0 or am != 1.0:
            hs = TeamStrength(g["home"], hs.attack * hm, hs.defense, hs.sample_weight)
            aws = TeamStrength(g["away"], aws.attack * am, aws.defense, aws.sample_weight)
        pred = pe.predict(hs, aws, neutral=True)
        sw = min(hs.sample_weight, aws.sample_weight)
        profiles = evaluate_strategies(pred, g["spf"], g["hspf"])
        show(g, profiles, pred.probs(), sw)
        single = next((p for p in profiles if p.strategy == "single"), None)
        if single:
            legs.append((f"{g['no']}:{single.bet}", single.win_rate, single.payout + 1.0, single.certainty))

    # portfolio lottery: parlay the highest-certainty favorites
    strong = sorted((l for l in legs if l[3] >= PARLAY_CERT), key=lambda l: -l[3])[:4]
    if len(strong) >= 2:
        par = parlay_profile([(l[0], l[1], l[2]) for l in strong])
        print(f"\n  lottery — parlay of {len(strong)} highest-certainty favorites:")
        print(f"    {par.bet}")
        print(f"    win {par.win_rate:.0%}  payout {par.payout:.2f}  EV {par.ev:+.0%}  ({par.risk})")

    print(f"\n  capital base: {INIT_CAPITAL:.0f} | AI + human decide which strategy & stake."
          f"  Confirm injuries/rotation/collusion/weather before betting.")


if __name__ == "__main__":
    run()
