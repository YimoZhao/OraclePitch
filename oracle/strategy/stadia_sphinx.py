"""
StadiaSphinx — L3 决策引擎层
================================
价值检测 + 凯利公式 + 仓位管理 + Pinnacle偏差检查, 输出最终投注建议。

v2 新增:
  - Pinnacle 偏差检查: 模型概率与 Pinnacle 隐含概率偏差过大时
    打折或拒绝投注, 防止模型自信过度
"""

from __future__ import annotations
from dataclasses import dataclass


@dataclass
class OddsInput:
    """
    体彩竞彩赔率 (手动输入)。

    v2.2 修正: handicap 字段强制声明盘口类型, 防止误把让球盘赔率
    当不让球胜平负使用(此前发生过一次实际分析错误)。
    handicap=0   → 不让球胜平负 (直接 W/D/L)
    handicap=-2  → 主队让2球 (W=赢3+球, D=恰好赢2球, L=其余)
    handicap=+1  → 主队受让1球
    """
    w: float   # 主胜
    d: float   # 平局
    l: float   # 客胜
    handicap: int = 0   # 让球数, 0=不让球, 必须显式声明非零盘口

    def __post_init__(self):
        if self.handicap != 0:
            print(f"  ⚠ 注意: 这是让球{self.handicap:+d}盘口, 不是直接胜平负")

    def implied(self) -> dict[str, float]:
        return {"W": 1 / self.w, "D": 1 / self.d, "L": 1 / self.l}

    def overround(self) -> float:
        p = self.implied()
        return p["W"] + p["D"] + p["L"] - 1.0

    def odds_for(self, c: str) -> float:
        return {"W": self.w, "D": self.d, "L": self.l}[c]

    def label(self) -> str:
        return "不让球" if self.handicap == 0 else f"让球{self.handicap:+d}"


@dataclass
class ValueSignal:
    choice: str
    model_prob: float
    implied_prob: float
    odds: float
    edge: float
    ev: float
    has_value: bool


@dataclass
class BetAdvice:
    """最终投注建议"""
    match: str
    choice: str | None
    kelly_frac: float
    kelly_amt: float
    final_amt: float
    reason: str
    signals: list[ValueSignal]
    overround: float
    pin_check: str = ""  # Pinnacle 偏差检查结果


@dataclass
class Portfolio:
    """当前资金状态"""
    initial: float
    current: float
    pending: float = 0.0
    same_group: bool = False

    def drawdown(self) -> float:
        return 1.0 - self.current / self.initial


# ------------------------------------------------------------------
# 价值检测
# ------------------------------------------------------------------
def detect_value(model: dict[str, float], odds: OddsInput) -> list[ValueSignal]:
    imp = odds.implied()
    out = []
    for c in ("W", "D", "L"):
        mp, ip, o = model[c], imp[c], odds.odds_for(c)
        ev = mp * o - 1.0
        out.append(ValueSignal(c, mp, ip, o, mp - ip, ev, ev > 0))
    return out


# ------------------------------------------------------------------
# 凯利公式
# ------------------------------------------------------------------
def kelly_fraction(prob: float, odds: float) -> float:
    """全凯利比例 (假设概率估计完全准确, 仅作基准)"""
    b = odds - 1.0
    return max(0.0, (odds * prob - 1.0) / b) if b > 0 else 0.0


# ------------------------------------------------------------------
# 分数凯利 (P0: 防止小样本+全凯利过度下注)
# ------------------------------------------------------------------
# 全凯利只在"概率估计完全准确"时才最优。我们的泊松模型基于小样本,
# 回测 Brier 0.5292 (劣于随机) 证明概率经常估错, 全凯利会过度下注
# (纯凯利回测 ROI -49.8%, 回撤 63%)。两层收缩:
#   1. KELLY_FRACTION: 固定打折, 通用控制方差/回撤
#   2. sample_confidence: 本场两队中样本更少的一方决定的额外折扣,
#      数据越薄押越少, 无数据(样本=0)直接不投
KELLY_FRACTION = 1 / 3      # 分数凯利系数: 只押全凯利的 1/3
SAMPLE_SHRINK_K = 7.0       # 样本折扣半衰参数, 据 48 队真实样本分布(中位10.6)校准


def sample_confidence(sample_weight: float | None) -> float:
    """
    样本置信折扣 ∈ [0, 1]。sw/(sw+K)。
    样本=0(窗口内无有效比赛, 强度是默认瞎猜) → 0, 强制不投。
    None → 1.0 (调用方未提供样本量时不折扣, 向后兼容)。
    """
    if sample_weight is None:
        return 1.0
    if sample_weight <= 0:
        return 0.0
    return sample_weight / (sample_weight + SAMPLE_SHRINK_K)


def fractional_kelly(prob: float, odds: float,
                     sample_weight: float | None = None) -> float:
    """全凯利 × 分数系数 × 样本折扣, 决策与回测共用同一套下注比例。"""
    return kelly_fraction(prob, odds) * KELLY_FRACTION * sample_confidence(sample_weight)


# ------------------------------------------------------------------
# Pinnacle 偏差检查
# ------------------------------------------------------------------
def pinnacle_check(model: dict[str, float], pinnacle: dict[str, float],
                   choice: str) -> tuple[float, str]:
    """
    对比模型概率和 Pinnacle 隐含概率, 返回 (折扣系数, 说明)。

    Pinnacle 终盘是全球最高效的赔率市场, 如果你的模型和它偏差过大,
    大概率是模型错了, 不是市场错了。

    三档:
      偏差 < 8%   → 1.0 正常投注
      偏差 8-15%  → 0.5 减半投注, 模型可能有偏
      偏差 > 15%  → 0.0 不投, 模型不可信
    """
    if not pinnacle:
        return 1.0, ""

    model_p = model.get(choice, 0)
    pin_p = pinnacle.get(choice, 0)
    if pin_p == 0:
        return 1.0, ""

    dev = model_p - pin_p  # 正值 = 模型比 Pinnacle 更乐观

    if abs(dev) <= 0.08:
        return 1.0, f"Pinnacle偏差 {dev:+.1%} (正常)"
    elif abs(dev) <= 0.15:
        return 0.5, f"Pinnacle偏差 {dev:+.1%} (减半投注)"
    else:
        return 0.0, f"Pinnacle偏差 {dev:+.1%} (模型不可信, 不投)"


@dataclass
class ThreeDimView:
    """
    三维评估框架 (v2.3新增, 人工逻辑工程化)。
    不替代凯利公式, 作为并列参考——凯利优化长期复利,
    三维框架帮助评估单场的风险特征是否符合个人风险偏好。
    """
    choice: str
    win_rate: float       # 胜率: 模型概率
    payout_ratio: float   # 盈亏比: 赔率-1 (赢了赚本金的几倍)
    certainty: float      # 确定性: 模型与市场隐含概率的一致程度 (0-1, 越高越一致)


def three_dim_view(signal: ValueSignal) -> ThreeDimView:
    certainty = 1 - abs(signal.model_prob - signal.implied_prob) / max(signal.model_prob, signal.implied_prob, 0.01)
    return ThreeDimView(
        choice=signal.choice,
        win_rate=signal.model_prob,
        payout_ratio=signal.odds - 1.0,
        certainty=max(0.0, certainty),
    )


# ------------------------------------------------------------------
# 仓位管理
# ------------------------------------------------------------------
MIN_BET = 10.0    # 体彩竞彩最小下注
BET_STEP = 10.0   # 下注步进

def round_bet(amount: float) -> float:
    """步进10取整, 最小10元 (体彩竞彩规则)"""
    return max(MIN_BET, round(amount / BET_STEP) * BET_STEP)


class PositionManager:
    """
    分数凯利模式 (P0):
    - 下注比例 = 全凯利 × 1/3 × 样本折扣 (在 DecisionEngine 里已算好)
    - 最小投注10元, 步进10元
    - 保留同组关联折半 (防止同日同组双重押注)
    - 不设回撤保护上限 (5000元娱乐资金, 接受亏完的风险)

    策略层过滤 (在进入仓位管理前已过滤):
    - 无正期望选项 → 不投
    - 样本不足(样本量=0)的队 → 折扣归零, 不投
    """
    GROUP_DISCOUNT = 0.5

    def apply(self, kelly_amt: float, pf: Portfolio) -> tuple[float, str]:
        if kelly_amt < MIN_BET:
            return 0.0, f"分数凯利金额不足{MIN_BET:.0f}元最低门槛"

        amt = kelly_amt

        if pf.same_group:
            amt *= self.GROUP_DISCOUNT
            reason = f"同组折半 → {round_bet(amt):.0f}元"
        else:
            reason = "分数凯利(1/3)"

        return round_bet(amt), reason


# ------------------------------------------------------------------
# 决策引擎主入口
# ------------------------------------------------------------------
class DecisionEngine:
    def __init__(self, pm: PositionManager | None = None):
        self.pm = pm or PositionManager()

    def evaluate(self, match: str, model: dict[str, float],
                 odds: OddsInput, pf: Portfolio,
                 pinnacle: dict[str, float] | None = None,
                 sample_weight: float | None = None) -> BetAdvice:
        """
        sample_weight: 本场两队中样本更少一方的样本量 (min(sw_home, sw_away))。
        传 None 时不做样本折扣 (向后兼容旧调用)。
        """
        signals = detect_value(model, odds)
        valued = [s for s in signals if s.has_value]

        if not valued:
            return BetAdvice(match, None, 0, 0, 0,
                             "无正期望选项", signals, odds.overround())

        best = max(valued, key=lambda s: s.ev)
        # 分数凯利: 全凯利 × 1/3 × 样本折扣
        f = fractional_kelly(best.model_prob, best.odds, sample_weight)
        k_amt = f * pf.current

        if f <= 0:
            return BetAdvice(match, None, 0, 0, 0,
                             "样本不足(窗口内无有效比赛), 不投",
                             signals, odds.overround())

        # Pinnacle 偏差检查
        pin_discount, pin_msg = pinnacle_check(model, pinnacle, best.choice) if pinnacle else (1.0, "")
        k_amt *= pin_discount

        if k_amt <= 0:
            return BetAdvice(match, None, f, 0, 0,
                             pin_msg, signals, odds.overround(), pin_msg)

        final, reason = self.pm.apply(k_amt, pf)
        if pin_msg:
            reason = pin_msg + "; " + reason

        return BetAdvice(
            match, best.choice if final > 0 else None,
            f, round(k_amt), final, reason, signals, odds.overround(), pin_msg,
        )