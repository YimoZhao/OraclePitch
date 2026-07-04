"""
HedgeCalculator — 对冲计算模块
================================
独立于 L3 凯利决策的对冲策略计算器。
凯利公式优化的是长期复利增长率, 对冲优化的是"两个结果都赚, 只防一个风险点"。
两者目标不同, 不互相替代, 由人工决定何时使用对冲而非凯利。

核心思路:
  概率空间被三个结果分成三块 → 找概率最小的结果作为"风险口(缝)"
  → 用另外两个结果的赔率做两端对冲 → 只有缝命中时亏损

  强队让球盘: 让平概率最小 → 主注让胜 + 保险让负, 风险口让平
  均衡直接盘: 平局概率最小 → 主注胜 + 保险负, 风险口平局
"""

from __future__ import annotations
from dataclasses import dataclass


@dataclass
class HedgeResult:
    feasible: bool          # 是否有对冲空间
    amount_a: float         # 选项A投注金额
    amount_b: float         # 选项B投注金额
    payout_if_a: float      # A中时回款
    payout_if_b: float      # B中时回款
    profit_if_a: float      # A中时盈亏
    profit_if_b: float      # B中时盈亏
    risk_label: str         # 未覆盖的第三个结果(风险点)
    note: str


def check_feasible(odds_a: float, odds_b: float) -> bool:
    """1/赔率A + 1/赔率B < 1 才有对冲空间"""
    return (1 / odds_a + 1 / odds_b) < 1.0


def _r10(x: float) -> float:
    """步进10取整，最小10元（体彩竞彩规则, 与 stadia_sphinx.round_bet 一致）"""
    return max(10.0, round(x / 10) * 10)


def _make_result(a: float, b: float, odds_a: float, odds_b: float,
                 feasible: bool, risk_label: str) -> HedgeResult:
    """用步进10取整后的金额构造 HedgeResult，利润基于实际投入计算"""
    ra, rb = _r10(a), _r10(b)
    total = ra + rb
    pa, pb = ra * odds_a, rb * odds_b
    return HedgeResult(
        feasible=feasible,
        amount_a=int(ra), amount_b=int(rb),
        payout_if_a=round(pa), payout_if_b=round(pb),
        profit_if_a=round(pa - total), profit_if_b=round(pb - total),
        risk_label=risk_label, note="",
    )


def hedge_split(total: float, odds_a: float, odds_b: float,
                label_a: str = "A", label_b: str = "B",
                risk_label: str = "第三种结果") -> HedgeResult:
    """
    计算让两个结果回款相等的最优分配，金额步进100取整。

    total: 总投注金额（作为分配比例参考，实际金额取整后可能略有出入）
    odds_a, odds_b: 两个要对冲的选项赔率
    risk_label: 未对冲到的第三个结果名称
    """
    feasible = check_feasible(odds_a, odds_b)
    x = total * odds_b / (odds_a + odds_b)
    y = total - x
    r = _make_result(x, y, odds_a, odds_b, feasible, risk_label)
    total_r = r.amount_a + r.amount_b
    r.note = (f"{label_a}{r.amount_a}元 + {label_b}{r.amount_b}元 | "
              f"命中均盈亏约{r.profit_if_a:+d}元 | 风险点: {risk_label}命中则全亏{total_r}元")
    if not feasible:
        r.note = f"⚠ 无对冲空间: {r.note}"
    return r


def hedge_skewed(total: float, odds_a: float, odds_b: float,
                 skew_to_a: float = 0.6,
                 risk_label: str = "第三种结果") -> HedgeResult:
    """
    非均衡对冲: 按 skew_to_a 比例偏向选项A，金额步进100取整。
    """
    x = total * skew_to_a
    y = total - x
    r = _make_result(x, y, odds_a, odds_b, check_feasible(odds_a, odds_b), risk_label)
    r.note = f"偏向A({skew_to_a:.0%}): A{r.amount_a}元+B{r.amount_b}元"
    return r


# ------------------------------------------------------------------
# 模型驱动对冲建议
# ------------------------------------------------------------------

@dataclass
class HedgeAdvice:
    """
    基于 Poisson 模型概率自动推荐的对冲方案。
    核心逻辑: 概率最小的结果 = 风险口(缝), 另外两端对冲。
    """
    feasible: bool
    gap: str            # 风险口结果 (W/D/L, 概率最小)
    gap_prob: float     # 风险口模型概率
    main: str           # 主注方向 (概率最高, 赔率低)
    insure: str         # 保险方向 (概率次高, 赔率高)
    equal: HedgeResult  # 均衡模式: 两边盈亏相近
    lean: HedgeResult   # 偏主模式: 最大化主注收益, 保险仅保本+缓冲


def suggest_hedge(model: dict[str, float],
                  odds_w: float, odds_d: float, odds_l: float,
                  total: float) -> HedgeAdvice:
    """
    模型驱动对冲建议。

    model: Poisson 模型概率 {"W": ..., "D": ..., "L": ...}
    odds_w/d/l: 体彩赔率 (对应 W/D/L, 让球盘同样适用)
    total: 计划总投注金额

    偏主模式算法:
      可行区间为 main_frac ∈ (1/o_main, 1 - 1/o_insure)
      取 80% 靠近上限 → 最大化主注盈利同时保证保险也盈利
    """
    odds_map = {"W": odds_w, "D": odds_d, "L": odds_l}

    gap = min(model, key=model.get)
    covers = sorted([k for k in ("W", "D", "L") if k != gap],
                    key=lambda k: model[k], reverse=True)
    main_c, insure_c = covers[0], covers[1]

    o_main = odds_map[main_c]
    o_insure = odds_map[insure_c]
    feasible = check_feasible(o_main, o_insure)

    equal = hedge_split(total, o_main, o_insure, main_c, insure_c, gap)

    if feasible:
        frac_lo = 1.0 / o_main           # 主注最低可行比例 (主注盈利边界)
        frac_hi = 1.0 - 1.0 / o_insure   # 主注最高可行比例 (保险盈利边界)
        lean_frac = 0.2 * frac_lo + 0.8 * frac_hi
    else:
        lean_frac = 0.65

    m = total * lean_frac
    h = total - m
    lean = _make_result(m, h, o_main, o_insure, feasible, gap)
    lean.note = f"偏主({lean_frac:.0%}主/{1-lean_frac:.0%}保)"

    return HedgeAdvice(feasible, gap, model[gap], main_c, insure_c, equal, lean)


if __name__ == "__main__":
    print("=== 测试: 苏格兰vs摩洛哥 负+平对冲 ===")
    r = hedge_split(300, 1.54, 3.42, "负", "平", "苏格兰赢")
    print(f"可行: {r.feasible}")
    print(f"分配: 负{r.amount_a}元 + 平{r.amount_b}元")
    print(f"负命中: 回款{r.payout_if_a} 盈亏{r.profit_if_a:+d}")
    print(f"平命中: 回款{r.payout_if_b} 盈亏{r.profit_if_b:+d}")
    print(r.note)
