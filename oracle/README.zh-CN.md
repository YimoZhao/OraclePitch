# oracle — 后端引擎（scout / model / strategy）

> [English](README.md) · **中文**

后端，三个子层：**scout** 采集数据 → **model** 把数据变成比赛概率 → **strategy** 把概率+赔率变成下注选项。前端（`pitch/`）和回测（`crucible/`）都调进这里。

---

## model — 概率模型层

把国家队历史比赛 → 每队攻防强度 → 一场比赛的**胜/平/负及让球盘概率**。只回答"谁更强、各结果多大概率"，不碰下注。

- `goal_miner.py` — 数据加载：读 results.csv、球队名标准化(`norm`/`TEAM_ALIAS`)、内置 48 队 FIFA 排名(`builtin_ranks`)、中英队名(`TEAM_CN`)。
- `mundial_prophet.py` — **模型本体**：攻防强度、Dixon-Coles 泊松、让球盘概率、H2H 校正。

**方法**：强度（`StrengthCalculator`）用近 24 个月非友谊赛——时间衰减、对手强度对数校正、向 FIFA 排名先验做贝叶斯收缩。λ=攻×守×`WC_AVG(1.30)`×主场系数；`ρ=-0.13` 修低分平局；主场三档 东道主1.10/地理亲近1.05/中立1.00。统一入口 `predict_match`（strength→H2H→预测）前端和回测共用。

**结论**：小数据场景（每队 15-25 场），只用 2 参数的泊松是对的、复杂模型必过拟合。调参（收缩、ρ 锐化、温度）样本内有效、样本外更差——默认值是扫描验证过的最优。自动泊松 ≈ 市场，赚不到超额；alpha 只能来自模型看不到的人工判断。

---

## strategy — 策略层

拿模型概率 + 体彩赔率，摆出**下注策略**——单注/对冲/彩票，各出五维（胜率/盈亏比/确定性/EV/风险），给 AI+人挑。它只摆事实、算真 EV，不替人拍板。

- `stadia_sphinx.py` — **下注原语**：价值检测、分数凯利、Pinnacle 偏差检查、三维视图、取整。
- `hedge_strategy.py` — **策略大脑**：对冲(选gap/可行性/偏主分配) + 策略盘(`evaluate_strategies`) + 回测用 `decide` + 彩票 `parlay_profile`。
- `mirage.py` — **xG 运气层**：运气探测(`luck_note`) + 运气调整辅助输出(`luck_adjust`)。

**关键数学**：分数凯利=全凯利×1/3×样本折扣（全凯利在小样本上过度下注）。对冲：gap=概率最小项，覆盖另两个；可行性 `1/o_A+1/o_B<1`；真盈亏平衡线 `保证率 > gap/(1-gap)`。策略盘展示真 EV、不机械过滤。

**结论**：对冲思维是唯一可能的 alpha（来自模型看不到的伤停/轮换/动机）；大多数对冲达不到 `gap/(1-gap)`，下注仍 -EV。xG 三种用法：塞进模型当输入=噪音(证否)；当运气探测器=有用；当运气调整辅助输出层=低频无害方向对。下注量 ∝ 模型/市场/xG 三者共识度。

---

## scout — 数据采集层

抓/下载外部数据。所有采集集中在这里（不因为某个数据"是研究用"就散到别处）。

| 文件 | 干什么 | 数据落地 |
|---|---|---|
| `fetch_results.py` | 下载国家队历史赛果(martj42) | `data/results.csv` |
| `fetch_cslc.py` | 抓**今日**体彩开售赔率(有头浏览器) | 内存→kickoff |
| `fetch_cslc_history.py` | 抓体彩**历史**赔率+比分(回测用) | `data/cslc_history.csv` |
| `fetch_fotmob.py` | 抓 FotMob 真实 xG(2026) | `data/wc2026_fotmob.csv` |
| `fetch_statsbomb.py` | 抓 StatsBomb 2018/2022 世界杯 xG(研究用) | `crucible/data/statsbomb_wc.csv` |
| `cslc_names.py` | 体彩中文队名→英文映射(共用) | — |
| `lotto_nexus.py` | 投注记录 API(记账) | `records/bets.csv` |

**注意**：所有抓下来的 csv 都 gitignore，clone 后自己跑 fetch_* 生成（见 [data/README.zh-CN.md](../data/README.zh-CN.md)）。xG 两源分工：FotMob=2026(生产 `data/`)、StatsBomb=2018/2022(研究 `crucible/data/`)。真实 `bets.csv` 属隐私已 gitignore，格式见 `records/bets.example.csv`。
