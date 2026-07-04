"""
OraclePitch 全量流程测试
========================
覆盖 L1-L5 全部模块, 输出保存到 test_output/。
用法: python test_all.py
"""

import os, sys, json
from datetime import date
from itertools import combinations

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # 仓库根目录进 import 路径

# 输出目录
OUT = "test_output"
os.makedirs(OUT, exist_ok=True)

# 收集结果
results = []
def log(test_id, name, passed, detail=""):
    status = "✓" if passed else "✗"
    results.append({"id": test_id, "name": name, "passed": passed, "detail": detail})
    print(f"  [{test_id}] {status} {name}" + (f" | {detail}" if detail else ""))


print("=" * 70)
print("  OraclePitch 全量流程测试")
print("=" * 70)

# =====================================================================
# L1 GoalMiner
# =====================================================================
print("\n--- L1 GoalMiner ---")
from oracle.core.goal_miner import load_matches, builtin_ranks, norm, cn

matches = load_matches("data/results.csv")
log("L1.1", "数据加载", len(matches) > 40000, f"{len(matches)}场")

latest = max(matches, key=lambda m: m.match_date)
log("L1.2", "最新比赛", latest.match_date.year >= 2026, f"{latest.match_date} {latest.home_team} vs {latest.away_team}")

log("L1.3", "球队名标准化", norm("Korea Republic") == "South Korea")
log("L1.4", "中文名映射", cn("France") == "法国")

ranks = builtin_ranks()
log("L1.5", "FIFA排名", len(ranks) >= 40, f"{len(ranks)}队")

# =====================================================================
# L2 MundialProphet
# =====================================================================
print("\n--- L2 MundialProphet ---")
from oracle.core.mundial_prophet import (
    StrengthCalculator, PoissonPredictor, brier_score,
    h2h_adjustment, handicap_probs, TeamStrength
)

calc = StrengthCalculator(matches, ranks, ref_date=date(2026, 6, 19))
pred_engine = PoissonPredictor()

log("L2.1", "有效比赛过滤", len(calc.matches) > 100, f"{len(calc.matches)}场")
log("L2.2", "联赛平均进球", 1.0 < calc.league_avg < 2.5, f"{calc.league_avg:.3f}")

# 攻防强度: 强队攻击应 > 弱队
fr = calc.compute("France")
ht = calc.compute("Haiti")
log("L2.3", "强队攻击>弱队", fr.attack > ht.attack, f"France {fr.attack:.2f} vs Haiti {ht.attack:.2f}")
log("L2.4", "贝叶斯收缩生效", fr.attack > 1.3, f"France攻击{fr.attack:.2f}(排名3应>1.3)")

# 泊松预测
pred = pred_engine.predict(fr, ht, neutral=True)
total = pred.p_win + pred.p_draw + pred.p_loss
log("L2.5", "概率归一化", abs(total - 1.0) < 0.001, f"总和{total:.6f}")
log("L2.6", "强队胜率>弱队", pred.p_win > pred.p_loss, f"法国胜{pred.p_win:.1%} 负{pred.p_loss:.1%}")

# 让球盘转换
hp = handicap_probs(pred, -2)
log("L2.7", "让球-2概率转换", hp["W"] < pred.p_win, f"不让球胜{pred.p_win:.1%} 让球-2胜{hp['W']:.1%}")
log("L2.8", "让球概率归一化", abs(hp["W"]+hp["D"]+hp["L"]-1.0) < 0.001)

# H2H 修正
h_mult, a_mult, msg = h2h_adjustment("Brazil", "Haiti", matches)
log("L2.9", "H2H巴西vs海地触发", h_mult > 1.0, msg)

# H2H 样本量置信度折扣
h2, _, _ = h2h_adjustment("Denmark", "Uruguay", matches)  # 2场
h5, _, _ = h2h_adjustment("Brazil", "Saudi Arabia", matches)  # 5场
log("L2.10", "H2H样本量分级", abs(h2-1) < abs(h5-1), f"2场倍数{h2:.3f} vs 5场倍数{h5:.3f}")

# Brier Score
bs = brier_score({"W": 0.6, "D": 0.25, "L": 0.15}, "W")
log("L2.11", "Brier Score计算", 0 <= bs <= 2, f"{bs:.4f}")

# 极端对阵验证 (之前的bug: 海地攻击力反超巴西)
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
log("L2.12", "极端对阵期望进球合理", cases_ok, "; ".join(extreme_detail))

# =====================================================================
# L3 StadiaSphinx
# =====================================================================
print("\n--- L3 StadiaSphinx ---")
from oracle.strategy.stadia_sphinx import (
    OddsInput, Portfolio, PositionManager, DecisionEngine,
    detect_value, kelly_fraction, pinnacle_check, three_dim_view
)

# 盘口类型声明
odds_normal = OddsInput(w=2.50, d=3.50, l=3.00)
odds_hcap = OddsInput(w=1.73, d=4.10, l=3.25, handicap=-2)
log("L3.1", "不让球盘标签", odds_normal.label() == "不让球")
log("L3.2", "让球盘标签", odds_hcap.label() == "让球-2")

# 价值检测
model = {"W": 0.50, "D": 0.25, "L": 0.25}
signals = detect_value(model, odds_normal)
valued = [s for s in signals if s.has_value]
log("L3.3", "价值检测方向正确", len(valued) == 1 and valued[0].choice == "W",
    f"有价值: {[s.choice for s in valued]}")

# 凯利公式
f1 = kelly_fraction(0.50, 2.50)
f2 = kelly_fraction(0.30, 2.50)
log("L3.4", "凯利正期望>0", f1 > 0, f"{f1:.1%}")
log("L3.5", "凯利负期望=0", f2 == 0.0)

# Pinnacle 偏差检查三档
d1, _ = pinnacle_check(model, {"W":0.48,"D":0.26,"L":0.26}, "W")
d2, _ = pinnacle_check(model, {"W":0.40,"D":0.30,"L":0.30}, "W")
d3, _ = pinnacle_check(model, {"W":0.30,"D":0.35,"L":0.35}, "W")
log("L3.6", "Pinnacle ≤8%正常", d1 == 1.0)
log("L3.7", "Pinnacle 8-15%减半", d2 == 0.5)
log("L3.8", "Pinnacle >15%不投", d3 == 0.0)

# 仓位管理 分数凯利模式: 步进10/最小10, 同组折半
# (下注比例的 1/3 + 样本折扣在 DecisionEngine.evaluate 里已算好,
#  pm.apply 只负责取整/同组折半/最低门槛)
pm = PositionManager()
# 普通情况: 步进10取整
amt1, reason1 = pm.apply(300, Portfolio(5000, 5000))
# 同组折半
amt2, reason2 = pm.apply(300, Portfolio(5000, 5000, same_group=True))
# 不足最低门槛(<10元)
amt3, _ = pm.apply(5, Portfolio(5000, 5000))
log("L3.9", "仓位管理分数凯利(步进10/同组折半)",
    amt1 == 300 and amt2 == 150 and amt3 == 0,
    f"取整={amt1} 同组折半={amt2} 不足门槛={amt3}")

# 三维框架
tv = three_dim_view(valued[0])
log("L3.10", "三维框架计算", tv.win_rate == 0.50 and tv.payout_ratio == 1.50,
    f"胜率{tv.win_rate:.0%} 盈亏比{tv.payout_ratio:.2f} 确定性{tv.certainty:.0%}")

# 完整决策链路
engine = DecisionEngine()
pf = Portfolio(5000, 5000)
adv = engine.evaluate("测试", model, odds_normal, pf)
log("L3.11", "决策引擎输出", adv.choice == "W" and adv.final_amt > 0,
    f"投{adv.choice} {adv.final_amt}元")

# =====================================================================
# L3.5 HedgeCalculator
# =====================================================================
print("\n--- L3.5 HedgeCalculator ---")
from oracle.strategy.hedge_calculator import hedge_split, check_feasible

log("L3.12", "对冲可行性判断", check_feasible(1.54, 3.42) == True)
log("L3.13", "对冲不可行判断", check_feasible(1.20, 1.30) == False)

r = hedge_split(300, 1.54, 3.42, "负", "平", "苏格兰赢")
# 步进10取整后两边盈亏不严格相等，但必须都为正且金额是10的倍数
log("L3.14", "对冲均衡分配(步进10)",
    r.profit_if_a > 0 and r.profit_if_b > 0 and r.amount_a % 10 == 0 and r.amount_b % 10 == 0,
    f"负{r.amount_a}盈{r.profit_if_a:+d} 平{r.amount_b}盈{r.profit_if_b:+d}")

# =====================================================================
# L4 LottoNexus
# =====================================================================
print("\n--- L4 LottoNexus ---")
from oracle.io.lotto_nexus import LottoNexus, BetRecord

test_csv = f"{OUT}/test_bets.csv"
if os.path.exists(test_csv):
    os.remove(test_csv)

nx = LottoNexus(test_csv)
nx.append(BetRecord(
    match_id="T01", match_date="2026-06-19",
    home_team="Scotland", away_team="Morocco", stage="小组赛",
    model_w=0.12, model_d=0.25, model_l=0.63,
    odds_w=5.35, odds_d=3.42, odds_l=1.54, handicap=0,
    choice="L", amount=207, kelly_amt=250,
    certainty=0.97, payout_ratio=0.54,
    hedge_note="负207+平93 对冲",
))
nx.append(BetRecord(
    match_id="T02", match_date="2026-06-19",
    home_team="Brazil", away_team="Haiti", stage="小组赛",
    model_w=0.88, model_d=0.10, model_l=0.02,
    odds_w=1.73, odds_d=4.10, odds_l=3.25, handicap=-2,
    choice="W", amount=150, kelly_amt=400,
    h2h_note="H2H悬殊 3场 置信度67%",
))

loaded = nx.load()
log("L4.1", "写入读取", len(loaded) == 2, f"{len(loaded)}条")
log("L4.2", "handicap字段类型", type(loaded[1].handicap) == int and loaded[1].handicap == -2)
log("L4.3", "新字段certainty", loaded[0].certainty == 0.97)
log("L4.4", "新字段h2h_note", "H2H" in loaded[1].h2h_note)
log("L4.5", "新字段hedge_note", "对冲" in loaded[0].hedge_note)

# 结算
nx.settle("T01", "L", 5000)
nx.settle("T02", "W", 5000)
settled = nx.load()
log("L4.6", "结算盈亏(赢)", settled[0].profit > 0, f"盈亏{settled[0].profit:+.0f}")
log("L4.7", "结算盈亏(让球赢)", settled[1].profit > 0, f"盈亏{settled[1].profit:+.0f}")

# =====================================================================
# L5 JulesRimet (复盘逻辑)
# =====================================================================
print("\n--- L5 JulesRimet ---")
bets = [r for r in settled if r.result and r.choice in "WDL" and r.amount > 0]
total_stake = sum(r.amount for r in bets)
total_payout = sum(r.payout for r in bets)
total_profit = sum(r.profit for r in bets)
roi = total_profit / total_stake if total_stake else 0
log("L5.1", "ROI计算", roi != 0, f"ROI {roi:+.1%}")

avg_bs = sum(brier_score({"W":r.model_w,"D":r.model_d,"L":r.model_l}, r.result)
             for r in bets) / len(bets)
log("L5.2", "Brier Score", 0 <= avg_bs <= 2, f"{avg_bs:.4f}")

# =====================================================================
# 端到端: 模型 → 对冲决策 (新流程 hedge_strategy.decide)
# =====================================================================
print("\n--- 端到端 ---")
from oracle.core.mundial_prophet import TeamStrength, PoissonPredictor, handicap_probs
from oracle.strategy.hedge_strategy import decide, Decision

_pe = PoissonPredictor()
_strong = TeamStrength("A", 2.0, 0.4, 12)   # 构造一强一弱, 不依赖数据文件
_weak = TeamStrength("B", 1.0, 1.0, 10)
_pred = _pe.predict(_strong, _weak, neutral=True)
_spf = {"W": 1.50, "D": 4.00, "L": 6.00}
_hspf = [(-1, {"W": 2.20, "D": 3.40, "L": 3.00})]

_dec = decide(_pred, _spf, _hspf, sample_weight=10, cap=5000)
log("E2E.1", "模型→对冲决策输出",
    isinstance(_dec, Decision) and _dec.action in ("hedge", "single", "skip"))
log("E2E.2", "决策附带依据", len(_dec.basis) > 0, _dec.basis)

# 让球盘概率换算应不同于直接盘
_hp = handicap_probs(_pred, -1)
log("E2E.3", "让球盘概率换算", abs(_hp["W"] - _pred.p_win) > 0.01,
    f"直接胜{_pred.p_win:.0%} vs 让-1让胜{_hp['W']:.0%}")

# =====================================================================
# 汇总
# =====================================================================
print("\n" + "=" * 70)
passed = sum(1 for r in results if r["passed"])
failed = sum(1 for r in results if not r["passed"])
print(f"  总计: {len(results)} 项 | 通过: {passed} | 失败: {failed}")
if failed:
    print("  失败项:")
    for r in results:
        if not r["passed"]:
            print(f"    [{r['id']}] {r['name']}: {r['detail']}")
print("=" * 70)

# 保存结果
report_path = f"{OUT}/test_report.json"
with open(report_path, "w", encoding="utf-8") as f:
    json.dump({"total": len(results), "passed": passed, "failed": failed,
               "results": results}, f, ensure_ascii=False, indent=2)
print(f"\n详细报告已保存: {report_path}")
