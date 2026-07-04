"""
hedge_strategy.py — hedge strategy (formal spec + three-core sizing, 2026-06-26)
===============================================================================
Hedge = detect -> evaluate -> allocate; hedging cuts single-outcome variance.

1. Feasibility
   1/o_A + 1/o_B < 1   <=>   (o_A-1)(o_B-1) > 1

2. Gap selection (model-driven)
   gap = argmin_{k in WDL} p_k   (drop the least likely, hedge the other two)

3. Allocation (lean mode)
   lean_frac = 0.2*(1/o_main) + 0.8*(1 - 1/o_insure)
   main = T*lean_frac, insure = T*(1-lean_frac)

4. Three-core sizing (win-rate / payout / certainty)
   win_rate  = 1 - gap_prob        -> pick the gap (min outcome) + skip the very unfavorable
   payout    = floor profit rate   -> must be >= friction (5%); take the highest across lines
   certainty = model-vs-market agreement on the gap probability
        certainty < CERT_MIN  -> skip
        higher certainty      -> larger stake tier
   T = max(Kelly main, capital * certainty-tier%)  -- Kelly sets the floor, certainty scales up
"""

from __future__ import annotations
from dataclasses import dataclass

from oracle.model.mundial_prophet import MatchPrediction, handicap_probs
from oracle.strategy.stadia_sphinx import (
    OddsInput, detect_value, three_dim_view,
    fractional_kelly, round_bet,
)

OUTCOMES = ("W", "D", "L")
FRICTION = 0.05       # floor profit after rounding must be >= 5% of stake (covers friction)
CERT_MIN = 0.50       # certainty below this -> skip
# certainty tiers: (threshold, capital fraction) -- more certain = bet more
STAKE_TIERS = ((0.85, 0.06), (0.70, 0.04), (0.50, 0.02))
CERT_HIGH = 0.80      # certainty threshold for a bare single when no hedge is feasible


def check_feasible(odds_a: float, odds_b: float) -> bool:
    """Hedge room exists only when 1/odds_a + 1/odds_b < 1  <=>  (o_a-1)(o_b-1) > 1."""
    return (1 / odds_a + 1 / odds_b) < 1.0


@dataclass
class Line:
    handicap: int
    probs: dict[str, float]
    odds: dict[str, float]


@dataclass
class HedgePlan:
    handicap: int
    gap: str
    gap_prob: float       # model gap probability (argmin)
    market_gap: float     # de-vigged market gap probability
    certainty: float      # model-vs-market agreement on the gap
    main: str
    insure: str
    odds_main: float
    odds_insure: float
    main_amt: float
    insure_amt: float
    total: float
    floor_rate: float     # floor profit rate after rounding


@dataclass
class Decision:
    action: str          # 'hedge' | 'single' | 'skip'
    basis: str
    choice: str = ""
    odds_single: float = 0.0
    handicap: int = 0
    gap: str = ""
    main: str = ""
    insure: str = ""
    odds_main: float = 0.0
    odds_insure: float = 0.0
    main_amt: float = 0.0
    insure_amt: float = 0.0
    total: float = 0.0


def _devig(odds: dict[str, float]) -> dict[str, float]:
    """Odds -> de-vigged market implied probabilities."""
    raw = {c: 1.0 / odds[c] for c in OUTCOMES}
    s = sum(raw.values())
    return {c: raw[c] / s for c in OUTCOMES}


def _certainty(model_p: float, market_p: float) -> float:
    """Model-vs-market agreement in [0,1] (same measure as three_dim_view)."""
    return max(0.0, 1.0 - abs(model_p - market_p) / max(model_p, market_p, 0.01))


def _stake_pct(certainty: float, tiers=STAKE_TIERS) -> float:
    """Certainty -> capital-fraction tier; below the lowest tier returns 0 (skip)."""
    for thr, pct in tiers:
        if certainty >= thr:
            return pct
    return 0.0


def build_lines(pred: MatchPrediction, spf: dict[str, float],
                hspf_lines: list[tuple[int, dict[str, float]]]) -> list[Line]:
    lines = [Line(0, pred.probs(), dict(spf))]
    for hc, odds in hspf_lines:
        lines.append(Line(hc, handicap_probs(pred, hc), dict(odds)))
    return lines


def _plan_for_line(ln: Line, sample_weight: float | None, cap: float,
                   tiers=STAKE_TIERS) -> HedgePlan | None:
    p, o = ln.probs, ln.odds

    # 2. gap = least likely by model
    gap = min(p, key=p.get)
    main, insure = sorted((c for c in OUTCOMES if c != gap),
                          key=lambda c: p[c], reverse=True)
    om, oi = o[main], o[insure]

    # 1. feasibility
    if not check_feasible(om, oi):
        return None

    # 4. certainty: model gap vs market gap; skip below threshold
    market_gap = _devig(o)[gap]
    certainty = _certainty(p[gap], market_gap)
    pct = _stake_pct(certainty, tiers)
    if pct == 0.0:
        return None  # certainty < CERT_MIN -> skip

    # 4. sizing: max(Kelly main floor, certainty tier) -> high certainty = bigger stake
    kelly_main = fractional_kelly(p[main], om, sample_weight) * cap
    T = max(kelly_main, cap * pct)

    # 3. lean allocation
    lo, hi = 1.0 / om, 1.0 - 1.0 / oi
    lean = 0.2 * lo + 0.8 * hi
    ma = round_bet(T * lean)
    ia = round_bet(T * (1.0 - lean))
    total = ma + ia

    # 4. profit (after rounding) + friction filter
    profit_main = ma * om - total
    profit_insure = ia * oi - total
    floor_profit = min(profit_main, profit_insure)
    if floor_profit < FRICTION * total:
        return None

    return HedgePlan(ln.handicap, gap, p[gap], market_gap, certainty,
                     main, insure, om, oi, ma, ia, total, floor_profit / total)


def best_hedge(pred: MatchPrediction, spf: dict[str, float],
               hspf_lines: list[tuple[int, dict[str, float]]],
               sample_weight: float | None, cap: float,
               tiers=STAKE_TIERS) -> HedgePlan | None:
    """Across all lines, pick the qualifying plan with the highest floor-rate (payout)."""
    plans = [pl for ln in build_lines(pred, spf, hspf_lines)
             if (pl := _plan_for_line(ln, sample_weight, cap, tiers)) is not None]
    return max(plans, key=lambda pl: pl.floor_rate) if plans else None


def decide(pred: MatchPrediction, spf: dict[str, float],
           hspf_lines: list[tuple[int, dict[str, float]]],
           sample_weight: float | None, cap: float,
           tiers=STAKE_TIERS) -> Decision:
    plan = best_hedge(pred, spf, hspf_lines, sample_weight, cap, tiers)
    if plan:
        return Decision(
            "hedge",
            f"gap={plan.gap} (model {plan.gap_prob:.0%}/market {plan.market_gap:.0%}) "
            f"certainty {plan.certainty:.0%} floor-rate {plan.floor_rate:+.0%} hcap {plan.handicap:+d}",
            handicap=plan.handicap, gap=plan.gap,
            main=plan.main, insure=plan.insure,
            odds_main=plan.odds_main, odds_insure=plan.odds_insure,
            main_amt=plan.main_amt, insure_amt=plan.insure_amt, total=plan.total,
        )

    # no feasible hedge: bare single only at very high certainty
    direct = OddsInput(w=spf["W"], d=spf["D"], l=spf["L"])
    valued = [s for s in detect_value(pred.probs(), direct) if s.has_value]
    single = max(valued, key=lambda s: s.ev) if valued else None
    if single:
        cert = three_dim_view(single).certainty
        if cert >= CERT_HIGH:
            amt = round_bet(fractional_kelly(single.model_prob, single.odds, sample_weight) * cap)
            if amt >= 10:
                return Decision("single",
                                f"no feasible hedge; high certainty {cert:.0%} EV {single.ev:+.0%}",
                                choice=single.choice, odds_single=single.odds, total=amt)

    return Decision("skip", "low certainty / hedge infeasible / floor profit < friction")


def result_for_handicap(home_score: int, away_score: int, hc: int) -> str:
    """Actual W/D/L after handicap: net=(home-away)+hcap, >0 win / =0 draw / <0 loss."""
    net = (home_score - away_score) + hc
    return "W" if net > 0 else ("D" if net == 0 else "L")
