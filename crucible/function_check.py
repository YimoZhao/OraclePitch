"""
OraclePitch function check — does every function do what it should?
==================================================================
Functional-correctness suite (NOT a backtest). Asserts each module's FUNCTIONS
behave correctly: probabilities normalize, hedge feasibility/EV compute right,
records settle P&L accurately, predict_match == the manual pipeline, etc.
Pass/fail, module by module (L1 data ... L5 accounting + E2E). Contrast the
backtests in this folder (backtest_*/ablation/xg_*), which ask whether the model
is any *good* — this asks whether the code is *correct*.

Report saved to crucible/test_output/.
Usage: python crucible/function_check.py
"""

import os, sys, json
from datetime import date
from itertools import combinations

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))  # put repo root on import path

# output dir (kept next to this script, not tied to the caller's CWD)
OUT = os.path.join(HERE, "test_output")
os.makedirs(OUT, exist_ok=True)

# collect results
results = []
def log(test_id, name, passed, detail=""):
    status = "✓" if passed else "✗"
    results.append({"id": test_id, "name": name, "passed": passed, "detail": detail})
    print(f"  [{test_id}] {status} {name}" + (f" | {detail}" if detail else ""))


print("=" * 70)
print("  OraclePitch full pipeline test")
print("=" * 70)

# =====================================================================
# L1 GoalMiner
# =====================================================================
print("\n--- L1 GoalMiner ---")
from oracle.model.goal_miner import load_matches, builtin_ranks, norm, cn

matches = load_matches("data/results.csv")
log("L1.1", "data loaded", len(matches) > 40000, f"{len(matches)} matches")

latest = max(matches, key=lambda m: m.match_date)
log("L1.2", "latest match", latest.match_date.year >= 2026, f"{latest.match_date} {latest.home_team} vs {latest.away_team}")

log("L1.3", "team name normalization", norm("Korea Republic") == "South Korea")
log("L1.4", "Chinese name mapping", cn("France") == "法国")

ranks = builtin_ranks()
log("L1.5", "FIFA ranks", len(ranks) >= 40, f"{len(ranks)} teams")

# =====================================================================
# L2 MundialProphet
# =====================================================================
print("\n--- L2 MundialProphet ---")
from oracle.model.mundial_prophet import (
    StrengthCalculator, PoissonPredictor, brier_score,
    h2h_adjustment, handicap_probs, TeamStrength, predict_match
)

calc = StrengthCalculator(matches, ranks, ref_date=date(2026, 6, 19))
pred_engine = PoissonPredictor()

log("L2.1", "valid-match filter", len(calc.matches) > 100, f"{len(calc.matches)} matches")
log("L2.2", "league avg goals", 1.0 < calc.league_avg < 2.5, f"{calc.league_avg:.3f}")

# strength: a strong team's attack should exceed a weak one's
fr = calc.compute("France")
ht = calc.compute("Haiti")
log("L2.3", "strong attack > weak", fr.attack > ht.attack, f"France {fr.attack:.2f} vs Haiti {ht.attack:.2f}")
log("L2.4", "Bayesian shrinkage active", fr.attack > 1.3, f"France attack {fr.attack:.2f} (rank 3 should be >1.3)")

# Poisson prediction
pred = pred_engine.predict(fr, ht, neutral=True)
total = pred.p_win + pred.p_draw + pred.p_loss
log("L2.5", "probability normalized", abs(total - 1.0) < 0.001, f"sum {total:.6f}")
log("L2.6", "strong win% > weak", pred.p_win > pred.p_loss, f"France win {pred.p_win:.1%} loss {pred.p_loss:.1%}")

# handicap conversion
hp = handicap_probs(pred, -2)
log("L2.7", "handicap -2 conversion", hp["W"] < pred.p_win, f"straight win {pred.p_win:.1%} handicap-2 win {hp['W']:.1%}")
log("L2.8", "handicap prob normalized", abs(hp["W"]+hp["D"]+hp["L"]-1.0) < 0.001)

# H2H adjustment
h_mult, a_mult, msg = h2h_adjustment("Brazil", "Haiti", matches)
log("L2.9", "H2H Brazil vs Haiti fires", h_mult > 1.0, msg)

# predict_match: the shared pipeline (pitch + crucible) must equal the manual path
pm = predict_match("France", "Haiti", calc, matches, neutral=True)
log("L2.12", "predict_match == manual pipeline", abs(pm.p_win - pred.p_win) < 1e-9,
    f"predict_match win {pm.p_win:.4f} vs manual {pred.p_win:.4f}")
log("L2.13", "predict_match carries sample_weight",
    pm.sample_weight == min(fr.sample_weight, ht.sample_weight), f"sw {pm.sample_weight:.1f}")

# H2H sample-size confidence discount
h2, _, _ = h2h_adjustment("Denmark", "Uruguay", matches)  # 2 matches
h5, _, _ = h2h_adjustment("Brazil", "Saudi Arabia", matches)  # 5 matches
log("L2.10", "H2H sample-size scaling", abs(h2-1) < abs(h5-1), f"2-match mult {h2:.3f} vs 5-match mult {h5:.3f}")

# Brier score
bs = brier_score({"W": 0.6, "D": 0.25, "L": 0.15}, "W")
log("L2.11", "Brier score", 0 <= bs <= 2, f"{bs:.4f}")

# extreme matchups (past bug: Haiti attack exceeded Brazil)
cases_ok = True
extreme_detail = []
for h, a in [("Argentina","France"), ("France","Haiti"), ("Haiti","New Zealand"), ("Germany","Argentina")]:
    hs = calc.compute(h)
    aws = calc.compute(a)
    p = pred_engine.predict(hs, aws, neutral=True)
    ok = 0.2 < p.lambda_home < 4.5 and 0.2 < p.lambda_away < 4.5
    extreme_detail.append(f"{h}vs{a}: {p.lambda_home:.2f}-{p.lambda_away:.2f} {'✓' if ok else '✗'}")
    if not ok:
        cases_ok = False
log("L2.14", "extreme matchups lambda sane", cases_ok, "; ".join(extreme_detail))

# =====================================================================
# L3 StadiaSphinx
# =====================================================================
print("\n--- L3 StadiaSphinx ---")
from oracle.strategy.stadia_sphinx import (
    OddsInput, detect_value, kelly_fraction, pinnacle_check, three_dim_view
)

# line-type declaration
odds_normal = OddsInput(w=2.50, d=3.50, l=3.00)
odds_hcap = OddsInput(w=1.73, d=4.10, l=3.25, handicap=-2)
log("L3.1", "straight-line label", odds_normal.label() == "straight")
log("L3.2", "handicap-line label", odds_hcap.label() == "handicap -2")

# value detection
model = {"W": 0.50, "D": 0.25, "L": 0.25}
signals = detect_value(model, odds_normal)
valued = [s for s in signals if s.has_value]
log("L3.3", "value detection direction", len(valued) == 1 and valued[0].choice == "W",
    f"valued: {[s.choice for s in valued]}")

# Kelly
f1 = kelly_fraction(0.50, 2.50)
f2 = kelly_fraction(0.30, 2.50)
log("L3.4", "Kelly +EV > 0", f1 > 0, f"{f1:.1%}")
log("L3.5", "Kelly -EV = 0", f2 == 0.0)

# Pinnacle deviation, three tiers
d1, _ = pinnacle_check(model, {"W":0.48,"D":0.26,"L":0.26}, "W")
d2, _ = pinnacle_check(model, {"W":0.40,"D":0.30,"L":0.30}, "W")
d3, _ = pinnacle_check(model, {"W":0.30,"D":0.35,"L":0.35}, "W")
log("L3.6", "Pinnacle <=8% normal", d1 == 1.0)
log("L3.7", "Pinnacle 8-15% half", d2 == 0.5)
log("L3.8", "Pinnacle >15% no bet", d3 == 0.0)

# three-dim view
tv = three_dim_view(valued[0])
log("L3.10", "three-dim view", tv.win_rate == 0.50 and tv.payout_ratio == 1.50,
    f"win {tv.win_rate:.0%} payout {tv.payout_ratio:.2f} certainty {tv.certainty:.0%}")

# =====================================================================
# L3.5 hedge feasibility
# =====================================================================
print("\n--- L3.5 hedge feasibility ---")
from oracle.strategy.hedge_strategy import check_feasible

log("L3.12", "hedge feasible", check_feasible(1.54, 3.42) == True)
log("L3.13", "hedge infeasible", check_feasible(1.20, 1.30) == False)

# L3.6 mirage luck_adjust (advisory output layer)
from oracle.strategy.mirage import luck_adjust, team_luck
_raw = {"W": 0.55, "D": 0.25, "L": 0.20}
_adj = luck_adjust(_raw, "Netherlands", "Morocco")   # Netherlands over-performed xG this WC
log("L3.15", "luck_adjust normalized", abs(sum(_adj.values()) - 1.0) < 1e-9, f"sum {sum(_adj.values()):.6f}")
_nl = team_luck("Netherlands")
if _nl and _nl["diff"] > 0:   # only assert direction when the lucky flag actually applies
    log("L3.16", "lucky favourite shaded into draw",
        _adj["W"] < _raw["W"] and _adj["D"] > _raw["D"], f"W {_raw['W']:.2f}->{_adj['W']:.2f}")

# =====================================================================
# L4 LottoNexus
# =====================================================================
print("\n--- L4 LottoNexus ---")
from oracle.scout.lotto_nexus import LottoNexus, BetRecord

test_csv = f"{OUT}/test_bets.csv"
if os.path.exists(test_csv):
    os.remove(test_csv)

nx = LottoNexus(test_csv)
nx.append(BetRecord(
    match_id="T01", match_date="2026-06-19",
    home_team="Scotland", away_team="Morocco", stage="group",
    model_w=0.12, model_d=0.25, model_l=0.63,
    odds_w=5.35, odds_d=3.42, odds_l=1.54, handicap=0,
    choice="L", amount=207, kelly_amt=250,
    certainty=0.97, payout_ratio=0.54,
    hedge_note="loss207+draw93 hedge",
))
nx.append(BetRecord(
    match_id="T02", match_date="2026-06-19",
    home_team="Brazil", away_team="Haiti", stage="group",
    model_w=0.88, model_d=0.10, model_l=0.02,
    odds_w=1.73, odds_d=4.10, odds_l=3.25, handicap=-2,
    choice="W", amount=150, kelly_amt=400,
    h2h_note="H2H lopsided 3 matches conf 67%",
))

loaded = nx.load()
log("L4.1", "write/read", len(loaded) == 2, f"{len(loaded)} records")
log("L4.2", "handicap field type", type(loaded[1].handicap) == int and loaded[1].handicap == -2)
log("L4.3", "field certainty", loaded[0].certainty == 0.97)
log("L4.4", "field h2h_note", "H2H" in loaded[1].h2h_note)
log("L4.5", "field hedge_note", "hedge" in loaded[0].hedge_note)

# settle
nx.settle("T01", "L", 5000)
nx.settle("T02", "W", 5000)
settled = nx.load()
log("L4.6", "settle profit (win)", settled[0].profit > 0, f"profit {settled[0].profit:+.0f}")
log("L4.7", "settle profit (handicap win)", settled[1].profit > 0, f"profit {settled[1].profit:+.0f}")

# =====================================================================
# L5 JulesRimet (review logic)
# =====================================================================
print("\n--- L5 JulesRimet ---")
bets = [r for r in settled if r.result and r.choice in "WDL" and r.amount > 0]
total_stake = sum(r.amount for r in bets)
total_payout = sum(r.payout for r in bets)
total_profit = sum(r.profit for r in bets)
roi = total_profit / total_stake if total_stake else 0
log("L5.1", "ROI", roi != 0, f"ROI {roi:+.1%}")

avg_bs = sum(brier_score({"W":r.model_w,"D":r.model_d,"L":r.model_l}, r.result)
             for r in bets) / len(bets)
log("L5.2", "Brier score", 0 <= avg_bs <= 2, f"{avg_bs:.4f}")

# =====================================================================
# End-to-end: model -> hedge decision (hedge_strategy.decide)
# =====================================================================
print("\n--- End-to-end ---")
from oracle.model.mundial_prophet import TeamStrength, PoissonPredictor, handicap_probs
from oracle.strategy.hedge_strategy import decide, Decision

_pe = PoissonPredictor()
_strong = TeamStrength("A", 2.0, 0.4, 12)   # strong vs weak, no data file needed
_weak = TeamStrength("B", 1.0, 1.0, 10)
_pred = _pe.predict(_strong, _weak, neutral=True)
_spf = {"W": 1.50, "D": 4.00, "L": 6.00}
_hspf = [(-1, {"W": 2.20, "D": 3.40, "L": 3.00})]

_dec = decide(_pred, _spf, _hspf, sample_weight=10, cap=5000)
log("E2E.1", "model -> hedge decision",
    isinstance(_dec, Decision) and _dec.action in ("hedge", "single", "skip"))
log("E2E.2", "decision has basis", len(_dec.basis) > 0, _dec.basis)

# handicap probs should differ from the straight line
_hp = handicap_probs(_pred, -1)
log("E2E.3", "handicap prob conversion", abs(_hp["W"] - _pred.p_win) > 0.01,
    f"straight win {_pred.p_win:.0%} vs hcap-1 win {_hp['W']:.0%}")

# strategy board: single/hedge each with true EV, + parlay (lottery)
from oracle.strategy.hedge_strategy import evaluate_strategies, parlay_profile
_profs = evaluate_strategies(_pred, _spf, _hspf)
log("E2E.4", "strategy board options", len(_profs) >= 1 and all(hasattr(p, "ev") for p in _profs),
    ", ".join(p.strategy for p in _profs))
_par = parlay_profile([("X", 0.6, 1.5), ("Y", 0.5, 2.0)])
log("E2E.5", "parlay profile", abs(_par.win_rate - 0.30) < 1e-9 and abs(_par.payout - 2.0) < 1e-9,
    f"win {_par.win_rate:.0%} payout {_par.payout:.2f} ev {_par.ev:+.0%}")

# =====================================================================
# Summary
# =====================================================================
print("\n" + "=" * 70)
passed = sum(1 for r in results if r["passed"])
failed = sum(1 for r in results if not r["passed"])
print(f"  Total: {len(results)} | Passed: {passed} | Failed: {failed}")
if failed:
    print("  Failures:")
    for r in results:
        if not r["passed"]:
            print(f"    [{r['id']}] {r['name']}: {r['detail']}")
print("=" * 70)

# save report
report_path = f"{OUT}/test_report.json"
with open(report_path, "w", encoding="utf-8") as f:
    json.dump({"total": len(results), "passed": passed, "failed": failed,
               "results": results}, f, ensure_ascii=False, indent=2)
print(f"\nReport saved: {report_path}")
