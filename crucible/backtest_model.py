"""
backtest_model.py — pure model prediction backtest, ROLLING (no betting)
========================================================================
Grades the model's W/D/L pick against every finished 2026 World Cup FINALS match
(source: data/results.csv, tournament == "FIFA World Cup"). One run = three
backtests: all / group stage / knockout. For every missed pick it prints the reason.

ROLLING by design (no look-ahead): before each match the strength model is recomputed
from ONLY the data dated strictly before that match. A frozen (pre-tournament) column
is shown alongside for contrast, but rolling (B) is the honest number.

Fully self-executing — no arguments, no manual setup:
    python crucible/backtest_model.py
Report saved to crucible/test_output/prediction_report.txt (see also predict_knockout.py
for the Round-of-32 advancer backtest).
"""

import os, sys
from datetime import date

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
from oracle.model.goal_miner import load_matches, builtin_ranks, cn
from oracle.model.mundial_prophet import (
    StrengthCalculator, PoissonPredictor, predict_match, brier_score,
)
from oracle.strategy.mirage import luck_note

OUT = os.path.join(HERE, "test_output")
os.makedirs(OUT, exist_ok=True)
START = date(2026, 6, 11)   # tournament kickoff (frozen model = data before this)
KO = date(2026, 6, 28)      # Round of 32 kickoff; earlier = group stage


def result_of(m):
    return "W" if m.home_score > m.away_score else ("D" if m.home_score == m.away_score else "L")


def team_of(m, wdl):
    return m.home_team if wdl == "W" else (m.away_team if wdl == "L" else "draw")


def reason(m, pick, prob, actual):
    """Plain-language why the rolling model missed this match."""
    picked = cn(team_of(m, pick))
    winner = cn(team_of(m, actual)) if actual != "D" else "平局"
    if actual == "D":
        base = "平局——模型对平局天然低估(泊松/DC 极少把平当作首选)"
    elif prob >= 0.55:
        base = f"真爆冷——模型给 {picked} {prob:.0%} 高置信, 结果 {winner} 赢"
    elif prob >= 0.45:
        base = f"接近五五开——模型只是略偏 {picked} {prob:.0%}, 方向押反"
    else:
        base = f"模型本身低置信(首选 {picked} 仅 {prob:.0%}), 没有强读数"
    note = luck_note(m.home_team, m.away_team)
    if note:
        base += "  | " + note.strip()
    return base


def run():
    allm = load_matches("data/results.csv")
    ranks = builtin_ranks()
    pe = PoissonPredictor()
    finals = sorted([m for m in allm
                     if m.tournament == "FIFA World Cup" and m.match_date >= date(2026, 6, 1)],
                    key=lambda m: m.match_date)
    if not finals:
        print("no FIFA World Cup finals matches in results.csv")
        return

    pre = [m for m in allm if m.match_date < START]
    calc_frozen = StrengthCalculator(pre, ranks, ref_date=START)

    lines = []
    def out(s=""):
        print(s)
        lines.append(s)

    out("=" * 80)
    out(f"  MODEL PREDICTION BACKTEST — rolling, no look-ahead  |  {len(finals)} finals matches")
    out(f"  source: data/results.csv  |  {finals[0].match_date} -> {finals[-1].match_date}")
    out("=" * 80)

    # rolling (B) + frozen (A) pick for every match
    rows = []   # (match, actual, pickA, pA, pickB, pB)
    for m in finals:
        actual = result_of(m)
        pA = predict_match(m.home_team, m.away_team, calc_frozen, pre,
                           neutral=m.neutral, predictor=pe).probs()
        past = [x for x in allm if x.match_date < m.match_date]
        calcB = StrengthCalculator(past, ranks, ref_date=m.match_date)
        pB = predict_match(m.home_team, m.away_team, calcB, past,
                           neutral=m.neutral, predictor=pe).probs()
        rows.append((m, actual, max(pA, key=pA.get), pA, max(pB, key=pB.get), pB))

    # ── segment accuracy table ──
    def seg(name, rs):
        n = len(rs)
        if n == 0:
            return
        aA = sum(1 for r in rs if r[2] == r[1]) / n
        aB = sum(1 for r in rs if r[4] == r[1]) / n
        dec = [r for r in rs if r[1] != "D"]
        dA = sum(1 for r in dec if r[2] == r[1]) / len(dec) if dec else 0.0
        dB = sum(1 for r in dec if r[4] == r[1]) / len(dec) if dec else 0.0
        bA = sum(brier_score(r[3], r[1]) for r in rs) / n
        bB = sum(brier_score(r[5], r[1]) for r in rs) / n
        out(f"  {name:<12}{n:>4}{aA:>8.0%}{aB:>8.0%}{dA:>9.0%}{dB:>9.0%}{bA:>9.4f}{bB:>9.4f}")

    grp = [r for r in rows if r[0].match_date < KO]
    ko = [r for r in rows if r[0].match_date >= KO]
    out("")
    out(f"  {'segment':<12}{'n':>4}{'dirA':>8}{'dirB':>8}{'decA':>9}{'decB':>9}{'BrierA':>9}{'BrierB':>9}")
    out("  " + "-" * 72)
    seg("all", rows)
    seg("group", grp)
    seg("knockout", ko)
    out("  A = frozen (pre-tournament) | B = rolling (honest). decisive = non-draw only.")
    out("  dir = W/D/L direction hit; lower Brier is better.")

    # ── missed matches with reasons (rolling B) ──
    for label, rs in [("小组赛 GROUP STAGE", grp), ("淘汰赛 KNOCKOUT", ko)]:
        wrong = [r for r in rs if r[4] != r[1]]
        out("")
        out(f"  [{label}] rolling missed {len(wrong)}/{len(rs)}:")
        for m, actual, pickA, pA, pickB, pB in wrong:
            out(f"    {m.match_date}  {cn(m.home_team)} {m.home_score}-{m.away_score} {cn(m.away_team)}"
                f"   actual={actual}  model={pickB}@{pB[pickB]:.0%}")
            out(f"        原因: {reason(m, pickB, pB[pickB], actual)}")
    out("=" * 80)

    path = os.path.join(OUT, "prediction_report.txt")
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    print(f"\nreport -> {path}")


if __name__ == "__main__":
    run()
