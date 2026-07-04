"""
hedge_strategy.py — 对冲策略 (用户规范 + 三核心仓位 2026-06-26)
================================================================
对冲 = 识别 → 评估 → 分配, 用对冲降低单结果波动。

一、可行性判定
   1/o_A + 1/o_B < 1   等价  (o_A-1)(o_B-1) > 1

二、风险口选择 (Model-Driven)
   gap = argmin_{k∈WDL} p_k  (放弃概率最小项, 对冲剩余两项)

三、资金分配 (偏主模式)
   lean_frac = 0.2·(1/o_main) + 0.8·(1 - 1/o_insure)
   主注 = T·lean_frac, 保险 = T·(1-lean_frac)

四、三核心驱动仓位 (胜率 / 盈亏比 / 确定性)
   胜率 win_rate   = 1 - gap_prob      → 选缝(最小项) + 不投极不利
   盈亏比 payout   = 保证利润率         → 须 ≥ 摩擦线(5%); 多线时取最高
   确定性 certainty= 模型与市场对"缝"概率的一致度
        确定性 < CERT_MIN        → 直接跳过
        确定性越高               → 仓位档越大 (重注)
   仓位 T = max(Kelly主注, 资金 × 确定性档位%)   —— 凯利管下限, 确定性管放大
"""

from __future__ import annotations
from dataclasses import dataclass

from oracle.core.mundial_prophet import MatchPrediction, handicap_probs
from oracle.strategy.stadia_sphinx import (
    OddsInput, detect_value, three_dim_view,
    fractional_kelly, round_bet,
)
from oracle.strategy.hedge_calculator import check_feasible

OUTCOMES = ("W", "D", "L")
FRICTION = 0.05       # 取整后保证利润须 ≥ 投入的5% (覆盖摩擦)
CERT_MIN = 0.50       # 确定性 < 此值 → 跳过 (四: 确定性小直接跳过)
# 确定性档位: (确定性阈值, 资金占比) —— 越确定押越多 (四: 确定性大重注)
STAKE_TIERS = ((0.85, 0.06), (0.70, 0.04), (0.50, 0.02))
CERT_HIGH = 0.80      # 无可行对冲时, 单注确定性阈值


@dataclass
class Line:
    handicap: int
    probs: dict[str, float]
    odds: dict[str, float]


@dataclass
class HedgePlan:
    handicap: int
    gap: str
    gap_prob: float       # 模型缝概率 (argmin)
    market_gap: float     # 市场去抽水缝概率
    certainty: float      # 模型与市场对缝的一致度
    main: str
    insure: str
    odds_main: float
    odds_insure: float
    main_amt: float
    insure_amt: float
    total: float
    floor_rate: float     # 取整后保证利润率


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
    """盘口赔率 → 去抽水市场隐含概率。"""
    raw = {c: 1.0 / odds[c] for c in OUTCOMES}
    s = sum(raw.values())
    return {c: raw[c] / s for c in OUTCOMES}


def _certainty(model_p: float, market_p: float) -> float:
    """模型概率与市场隐含概率的一致度 ∈ [0,1] (同 three_dim_view 口径)。"""
    return max(0.0, 1.0 - abs(model_p - market_p) / max(model_p, market_p, 0.01))


def _stake_pct(certainty: float, tiers=STAKE_TIERS) -> float:
    """确定性 → 资金占比档位; 低于最低档返回0(跳过)。"""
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

    # 二、风险口 = 模型概率最小
    gap = min(p, key=p.get)
    main, insure = sorted((c for c in OUTCOMES if c != gap),
                          key=lambda c: p[c], reverse=True)
    om, oi = o[main], o[insure]

    # 一、可行性
    if not check_feasible(om, oi):
        return None

    # 四、确定性: 模型缝 vs 市场缝, 低于门槛跳过
    market_gap = _devig(o)[gap]
    certainty = _certainty(p[gap], market_gap)
    pct = _stake_pct(certainty, tiers)
    if pct == 0.0:
        return None  # 确定性 < CERT_MIN → 跳过

    # 四、仓位: 凯利主注(下限) 与 确定性档位 取大 → 高确定性重注
    kelly_main = fractional_kelly(p[main], om, sample_weight) * cap
    T = max(kelly_main, cap * pct)

    # 三、偏主分配
    lo, hi = 1.0 / om, 1.0 - 1.0 / oi
    lean = 0.2 * lo + 0.8 * hi
    ma = round_bet(T * lean)
    ia = round_bet(T * (1.0 - lean))
    total = ma + ia

    # 四、利润核算(取整后) + 摩擦过滤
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
    """所有盘口线里, 取保证利润率(盈亏比)最高的合格方案。"""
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
            f"缝={plan.gap}(模型{plan.gap_prob:.0%}/市场{plan.market_gap:.0%}) "
            f"确定性{plan.certainty:.0%} 保证利润率{plan.floor_rate:+.0%} 让球{plan.handicap:+d}",
            handicap=plan.handicap, gap=plan.gap,
            main=plan.main, insure=plan.insure,
            odds_main=plan.odds_main, odds_insure=plan.odds_insure,
            main_amt=plan.main_amt, insure_amt=plan.insure_amt, total=plan.total,
        )

    # 无可行对冲: 仅极高确定性裸单注
    direct = OddsInput(w=spf["W"], d=spf["D"], l=spf["L"])
    valued = [s for s in detect_value(pred.probs(), direct) if s.has_value]
    single = max(valued, key=lambda s: s.ev) if valued else None
    if single:
        cert = three_dim_view(single).certainty
        if cert >= CERT_HIGH:
            amt = round_bet(fractional_kelly(single.model_prob, single.odds, sample_weight) * cap)
            if amt >= 10:
                return Decision("single",
                                f"无可行对冲;高确定性{cert:.0%} EV{single.ev:+.0%}",
                                choice=single.choice, odds_single=single.odds, total=amt)

    return Decision("skip", "确定性不足/对冲不可行/保证利润<摩擦线")


def result_for_handicap(home_score: int, away_score: int, hc: int) -> str:
    """让球后实际胜平负: net=(主-客)+让球, >0让胜 =0让平 <0让负。"""
    net = (home_score - away_score) + hc
    return "W" if net > 0 else ("D" if net == 0 else "L")
