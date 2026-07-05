# OraclePitch — 框架文档（模型 / 策略 / 功能 / 研究 / 待办）

> [English](OraclePitch.md) · **中文**

> 深入版。想快速上手看 [README.zh-CN.md](README.zh-CN.md)；想看某模块细节看各模块的 README；这里讲**整体框架、模型与策略的原理、研究结论、以及什么还没做**。

## 项目定位

OraclePitch 是一套完全基于数学统计的 2026 世界杯竞彩预测与决策系统，全链路工程化：数据采集 → 攻防建模 → 概率预测 → 单注/对冲/彩票**策略盘** → 记账回测。

体育彩票是负和游戏、结构上为负期望（-EV），系统因此不以盈利为目标；判断"谁更强"并不难、却赢不过市场（赔率早已反映、还被抽水），真正能改善风险与收益的是**策略层的对冲**。只买胜/平/负和让球盘，仅供学习与研究。

---

## 架构（三层）

```
 采集(scout)         建模(model)              决策(strategy)            使用(pitch)
──────────────   ──────────────────    ───────────────────────    ──────────────
results.csv   →  StrengthCalculator →  策略盘: 单注/对冲/彩票    →  kickoff 每日
(国际赛果)        (24月攻防+对手校正      各出 胜率/盈亏比/确定性       策略盘输出
体彩赔率(cslc)→   +贝叶斯收缩)→泊松       /EV/风险 (真EV, 不机械筛) →  records/bets.csv
FotMob xG    →   +Dixon-Coles →         对冲: 选gap/可行性/偏主分配    (记账)
(运气)            胜平负/让球盘概率      xG: 运气探测 + 运气调整辅助 →  回测(crucible)
```

- **`oracle/`** — 后端引擎：`scout`(采集) + `model`(模型) + `strategy`(策略)。详见 [oracle/README.zh-CN.md](oracle/README.zh-CN.md)。
- **`pitch/`** — 前端：`kickoff.py` 每日策略盘（[pitch/README](pitch/README.zh-CN.md)）。
- **`crucible/`** — 熔炉：回测/假设验证 + 全量功能测试（[crucible/README](crucible/README.zh-CN.md)）。

---

## 模型层（oracle/model）— 详见 [oracle/README.zh-CN.md](oracle/README.zh-CN.md)

**Dixon-Coles 双边泊松**。每队攻防强度来自近 24 个月非友谊赛：时间衰减、对手强度对数校正、向 FIFA 排名先验做贝叶斯收缩（小样本防过拟合）。λ = 攻×守×`WC_AVG(1.30)`×主场系数，ρ=-0.13 修低分平局。统一入口 `predict_match`（strength→H2H→预测），前端和回测共用。

**核心公式**
```
泊松:       P(X=k) = e^(-λ)·λ^k / k!
预测基准:   WC_AVG_PER_TEAM = 1.30   (2010-2022 四届 276 场实测)
对手校正:   rf = log(avg_rank+1) / log(opp_rank+1)   (对数压极端)
主场三档:   东道主1.10 / 地理亲近1.05 / 中立1.00
Dixon-Coles: ρ = -0.13
时间衰减:   6月1.0 / 12月0.7 / 24月0.4
Brier:      BS = (1/N)·Σ(P-outcome)²   0=完美 0.33=随机
```

---

## 策略层（oracle/strategy）— 详见 [oracle/README.zh-CN.md](oracle/README.zh-CN.md)

三样东西：**下注原语**（价值检测、分数凯利=全凯利×1/3×样本折扣、Pinnacle 偏差检查）、**对冲+策略盘**、**xG 运气层**。

**策略盘**是核心产物：每场把「单注 / 对冲 / 彩票」各自的**五维**摆出来——胜率、盈亏比、确定性(模型vs市场)、EV(真值)、风险——**不机械过滤、不替人拍板**，让 AI+人挑。对冲真盈亏平衡线是 `保证率 > gap/(1-gap)`。

```
隐含概率:   P = 1/赔率
分数凯利:   f = (赔率·P_model - 1)/(赔率-1) × 1/3 × sw/(sw+7)
对冲可行:   1/o_A + 1/o_B < 1
对冲真EV:   +EV 当且仅当 保证率 > gap/(1-gap)
```

---

## 功能清单

- **每日策略盘**（`pitch/kickoff.py`）：单注/对冲/彩票 + 真 EV + xG 运气标红 + luck-adj 辅助行。
- **回测/研究**（`crucible/`，全部滚动无未来函数，产物落 `crucible/test_output/`）：
  - `backtest_model.py` — 模型胜平负回测：全部/小组赛/淘汰赛 + 没中场次&原因
  - `predict_knockout.py` — 小组赛→32强晋级预测
  - `backtest_betting.py` — 全量下注回测，AI 参与决策(单压/对冲/彩票)+逐笔 P&L
  - `ablation.py` / `wc_weight.py` / `xg_study.py` — 假设验证
  - `function_check.py` — 全量功能测试(验代码对不对)

---

## 核心研究结论（诚实的发现）

| 发现 | 结论 |
|---|---|
| 模型很会"判断谁强" | 淘汰赛决胜命中 100%、32强预测 27/32 |
| 但判断谁强 ≠ 能赚钱 | 市场一样准、赔率早反映，机械下注赚不到超额还被抽水 |
| 对冲盈亏平衡是死线 | `保证率 > gap/(1-gap)`，体彩价格下多数达不到 → 仍 -EV |
| 调 Dixon-Coles / 锐化提不了胜率 | 样本内有效、样本外更差 = 过拟合 |
| **xG 塞进模型当输入** | ❌ 三届合池最优 cap 不稳定，噪音，不进生产 |
| **xG 当运气探测器** | ✅ 定性照出"战绩靠终结运气刷高"的队 |
| **xG 当运气调整辅助输出层** | ✅ `luck_adjust` 削虚高favorite胜率补平局，低频无害方向对，只辅助不判决 |
| 模型的系统性弱点 | **平局**——泊松取单一最大值天然对平局不友好，不影响"谁更强"的判断 |

**一句话哲学**：`对冲思维`是唯一可能的 alpha（来自人工判断：伤停/轮换/动机），泊松+凯利是基础设施不是盈利来源。任何决策看**模型/市场/xG 三者共识度**——共识才重仓，分歧就轻仓或对冲。

---

## 三因素决策纪律

| 因素 | 强 | 盲区 |
|---|---|---|
| 模型 | 判断方向准 | 幅度差、不懂主场高原/伤停、押不了平局 |
| 市场 | 校准好、含全部信息 | 会被主场狂热/公众偏见推动 |
| xG | 照运气好用 | 单来源小样本，"运气会回归"本身未证实 |

**下注量 ∝ 三者共识度。** 分歧本身就是"别下重注"的依据，不是"信某一个"的依据。

---

## 关键参数

| 位置 | 参数 | 默认 | 依据 |
|---|---|---|---|
| mundial_prophet | WC_AVG_PER_TEAM | 1.30 | 四届 276 场实测 |
| mundial_prophet | RHO | -0.13 | Dixon-Coles 1997；调它提不了胜率 |
| mundial_prophet | 收缩/先验 | 扫描验证最优 | 锐化会过拟合 |
| stadia_sphinx | KELLY_FRACTION | 1/3 | 全凯利小样本过度下注 |
| hedge_strategy | FRICTION(回测口径) | 5% | 偏松；真 EV 线是 gap/(1-gap) |
| mirage | THRESH / luck_adjust k | 1.5 / 0.025 | 累计\|进球-xG\|阈值 / 运气调整系数(低频) |

## 术语

| 词 | 含义 |
|---|---|
| gap | 对冲里不覆盖、留出来的结果（概率最小项） |
| 主注 / 对冲注 | 对冲两条腿（押得多 / 押得少） |
| 击穿 | gap 命中 → 两腿都亏 → 整笔全亏 |
| 保证率(rate) | 只要不击穿就稳赚的百分比 |
| 确定性(cert) | 模型概率与市场去抽水概率的一致度 |

---

## 什么还没做（后续方向）

面向研究与工程的开放方向：
- **校准分析**：按预测概率分桶，检验实际命中率是否匹配（需 ≥30 场结算样本；校准不对则仓位失真）。
- **不确定性量化**：目前只出点估计，可加 Bootstrap / 贝叶斯后验给置信区间，下游用悲观端。
- **赛事权重分级**：世界杯正赛历史单独加权，与预选赛区分，避免小样本被稀释。
- **Dixon-Coles ρ 自适应**：现固定 -0.13，可每届用已完赛场次重估。
- **H2H 无未来函数**：给 H2H 校正加按日期过滤，堵住回测里的历史交锋泄漏。
- **平局判断增强**：延续 xG 运气调整层，继续改进泊松对平局这一弱项的处理。

---

## 参考文献

- Maher, M. J. (1982). *Modelling Association Football Scores.* Statistica Neerlandica, 36(3), 109–118. —— 用泊松分布给足球比分建模的奠基工作，Dixon-Coles 在其上扩展。
- Dixon, M. J., & Coles, S. G. (1997). *Modelling Association Football Scores and Inefficiencies in the Football Betting Market.* Journal of the Royal Statistical Society: Series C (Applied Statistics), 46(2), 265–280. [doi:10.1111/1467-9876.00065](https://doi.org/10.1111/1467-9876.00065) —— 本项目泊松低分修正（ρ）与让球盘概率的方法学基础。
- Kelly, J. L. (1956). *A New Interpretation of Information Rate.* Bell System Technical Journal, 35(4), 917–926. —— 凯利公式，本项目的分数凯利仓位由此而来。
- Brier, G. W. (1950). *Verification of Forecasts Expressed in Terms of Probability.* Monthly Weather Review, 78(1), 1–3. —— 概率预测的校准指标（Brier 分数）。

---

## 风险提示

1. 体育彩票是负和游戏、结构上负期望，**不是盈利工具，不对任何投注提供建议**。
2. 模型说"有价值"≠必赢，永远保留人工判断。
3. 模型与市场明显分歧时——回测显示这种分歧多数是模型偏了（市场已反映全部信息）——宜轻仓或对冲，而非加码押模型。
4. 赌博有风险，仅供学习与研究。
