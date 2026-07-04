# OraclePitch ⚽🔮

> A rigorous, **honest** analytics system for 2026 FIFA World Cup betting (China Sports Lottery / 中国体彩竞彩).
> Poisson attack-defense model + Kelly staking + hedge logic. Built to *learn and minimize losses*, **not to make money**.

2026 世界杯竞彩分析系统。双边泊松攻防模型（Dixon-Coles）+ 分数凯利仓位 + 对冲决策，只买胜平负/让球。

> ⚠️ **免责声明**：中国体彩返奖率约 75-85%，**结构上为负期望值（-EV）**。本项目目标是"少亏 + 学习一次数学/工程/策略的完整实验"，**不是盈利工具**。请勿把它当作稳赚系统，理性娱乐、量力而行。仅供教育与研究。

---

## 这是什么 / 为谁做的

一个把"一次真实的世界杯下注"当成实验的**理性分析系统**：从数据采集 → 攻防建模 → 概率预测 → 下注/对冲决策 → 记账回测，全链路工程化。适合想学习**体育预测建模、期望值/方差思维、量化决策纪律**的人阅读和复用。

**它最有价值的地方不是代码，是诚实的结论**——很多"看似能赚钱"的直觉，被回测一个个证否了（见下）。

## 核心结论（诚实的研究发现）

| 发现 | 结论 |
|---|---|
| **模型很会"判断谁强"** | 淘汰赛有胜负场方向命中 11/11、32强预测 27/32（接近主流 AI 最好的 29/32） |
| **但"判断谁强 ≠ 能赚钱"** | 市场判断得一样准、赔率早已反映，机械下注赚不到超额还被抽水 |
| **对冲盈亏平衡是死线** | `保证率 > gap/(1-gap)`。体彩价格下大多数对冲达不到 → 仍是 -EV |
| **改 Dixon-Coles ρ 提不了胜率** | ρ 只影响平局校准，调参是过拟合 |
| **xG 当模型底座不提升**（`crucible/xg_pooled.py`） | 三届合池最优 cap 不稳定（18要进球/22要xG/26要轻截断），是噪音，**不进生产** |
| **xG 的正确用法 = 运气探测器** | 不改模型，只在下注时照出"哪些队战绩靠终结运气刷高"（`oracle/strategy/mirage.py`） |
| **-EV 的本质** | 抽水（唯一结构性负EV）× 市场高效（无错价可捞）× 足球高噪音（可捞的边极小）。短期噪音让你以为能赢，长期大数定律收走抽水 |

**一句话哲学**：`对冲思维`是唯一可能的 alpha（来自模型看不到的人工判断：伤病/轮换/动机），`泊松+凯利`是基础设施不是盈利来源；任何决策要看 **模型/市场/xG 三者的共识度**——共识才重仓，分歧就轻仓或对冲。

## 架构（四层）

顶层四个文件夹 = 拆解项目名 OraclePitch + 研究/测试：

- **`oracle/`** — 后端·引擎：数据采集(scout) + 泊松攻防模型(model) + 下注/对冲策略(strategy)
- **`pitch/`** — 前端·使用：`matchday.py` 每日下注决策（上场踢球的那半）
- **`crucible/`** — 研究实验室：回测、假设验证（熔炉）
- **`whistle/`** — 测试：全量测试（裁判哨，吹罚=抓错）

数据流：

```
 采集              建模                   决策                执行
─────────    ─────────────────    ──────────────────    ──────────────
results.csv → StrengthCalculator → 价值检测/分数凯利   → matchday 输出
(国际赛果)     (24个月攻防强度       three_dim_view        (单注/对冲/不投)
体彩赔率  →     +对手校正+贝叶斯      对冲可行性/选gap   → records/bets.csv
(cslc)         收缩) → Poisson       /偏主分配/仓位        (记账)
FotMob xG →    +Dixon-Coles →                          → 回测(crucible/)
(运气探测)     胜平负/让球盘概率
```

`oracle/` 内三层：**L1 采集（scout）→ L2 模型（model）→ L3 决策（strategy）**。xG 作为**旁路的"运气探测器"**接在 L3，不进 L2 模型。

## 安装

需要 Python ≥ 3.12。用 [uv](https://github.com/astral-sh/uv)（推荐）或 pip。

```bash
git clone <this-repo> && cd OraclePitch
uv sync && source .venv/bin/activate
uv run playwright install chromium     # 抓体彩赔率需要(有头浏览器)
```

## 使用

```bash
python pitch/matchday.py              # 今日下注建议(自动更新赛果+抓体彩赔率+模型+对冲+xG运气警示)
python pitch/matchday.py 07-05        # 指定比赛日
python pitch/matchday.py --all        # 分析所有开售场次
python pitch/matchday.py --no-fetch   # 跳过抓取, 用本地缓存调试

python oracle/scout/fetch_fotmob.py      # 刷新 2026 世界杯 xG(运气探测器数据源)
python whistle/test_all.py            # 全量测试

# 研究/回测(见 crucible/)
python crucible/backtest_model.py     # 纯模型预测回测
python crucible/predict_knockout.py   # 预测32强 vs 实际
python crucible/ablation.py           # 消融: 收缩/对手校正各值多少
python crucible/xg_pooled.py          # xG 三届合池验证(结论=不进生产)
```
> 所有命令从**仓库根目录**运行。

## 项目结构

```
oracle/                      后端·引擎, 包内统一 from oracle.X.Y import
  model/
    goal_miner.py            数据加载、球队名标准化、FIFA排名
    mundial_prophet.py       泊松攻防模型、Dixon-Coles、让球盘概率  ★模型
  strategy/
    stadia_sphinx.py         价值检测、分数凯利、three_dim_view
    hedge_calculator.py      对冲底层公式(check_feasible)
    hedge_strategy.py        对冲决策(可行性/选gap/偏主/仓位)      ★大脑
    mirage.py                xG 运气探测器(下注旁路, 不进模型; 旧名 xg_luck)
  scout/                     数据采集层(球探)
    fetch_results.py         下载国际赛果 results.csv
    fetch_cslc.py            抓今日体彩开售赔率(有头浏览器)
    fetch_cslc_history.py    抓体彩历史赔率+比分
    fetch_fotmob.py          抓 FotMob 真实 xG → data/wc2026_fotmob.csv
    fetch_statsbomb.py       抓 StatsBomb 2018/2022 世界杯 xG(研究用)
    cslc_names.py            体彩队名映射(两个 cslc 脚本共用)
    lotto_nexus.py           投注记录(记账 API, 供 agent 记录)

pitch/matchday.py            ★前端主入口: 每日下注流水线(旧名 daily_bet)
whistle/test_all.py          全量测试(裁判哨)
crucible/                    研究实验室(回测/假设验证, 详见 crucible/README.md)
data/                        抓取数据(均不入库, 见 data/README.md; clone 后跑 fetch_* 生成)
records/bets.example.csv     下注记录格式模板(真实 bets.csv 属隐私, 已 gitignore)
OraclePitch.md               更深的工程架构设计文档 v2
```

## 三因素决策纪律（本项目下注哲学的核心）

| 因素 | 强 | 盲区 |
|---|---|---|
| 模型 | 判断方向准 | 幅度差、不懂主场高原/伤停 |
| 市场 | 校准好、含全部信息 | 会被主场狂热/公众偏见推动 |
| xG | 照运气好用 | 单来源小样本，"运气会回归"本身未证实 |

**规则：下注量 ∝ 三者共识度。三者同意 → 可重仓；有分歧 → 轻仓/对冲/进小彩票。分歧本身就是"别下重注"的依据，不是"信某一个"的依据。**

## 术语

| 词 | 含义 |
|---|---|
| gap | 对冲里不覆盖、留出来的结果（概率最小项） |
| 主注 / 对冲注 | 对冲的两条腿（押得多 / 押得少） |
| 击穿 | gap 命中 → 两条腿都亏 → 整笔全亏 |
| 保证率(rate) | 只要不击穿就稳赚的百分比 |

## 关键参数

| 文件 | 参数 | 默认 | 依据 |
|---|---|---|---|
| mundial_prophet.py | WC_AVG_PER_TEAM | 1.30 | 2010-2022 四届 276 场实测 |
| mundial_prophet.py | RHO (Dixon-Coles) | -0.13 | Dixon & Coles 1997；实测调它提不了胜率 |
| mundial_prophet.py | 收缩/先验 | StrengthCalculator | 扫描验证当前最优，锐化会过拟合 |
| stadia_sphinx.py | KELLY_FRACTION | 1/3 | 全凯利在小样本上过度下注 |
| hedge_strategy.py | FRICTION | 5% | 对冲摩擦线（偏松，真 EV 线是 gap/(1-gap)） |
| mirage.py | THRESH | 1.5 | 累计\|进球-xG\|超此值才提示"运气虚高" |

## 许可 & 数据合规

代码 MIT License，见 [LICENSE](LICENSE)。

**数据不入库**：仓库只含代码，所有赛果/赔率/xG 数据都 gitignore，clone 后自行运行抓取脚本生成（见 [data/README.md](data/README.md)）。这样不转发第三方数据、规避 ToS/版权风险。

数据源与归属：
- [martj42/international_results](https://github.com/martj42/international_results) — 国际赛果（公开）
- [StatsBomb Open Data](https://github.com/statsbomb/open-data) — 2018/2022 世界杯 xG（署名、非商业）
- FotMob 公开接口 — 2026 世界杯 xG
- 中国体彩 sporttery.cn — 竞彩赔率

> ⚠️ 抓取脚本仅供**个人研究**，使用者需自行遵守各数据源的服务条款（ToS）。**赌博有风险，本项目仅供学习研究，非盈利工具。**
