# OraclePitch

> [English](README.md) · **中文**

> 2026 FIFA 世界杯竞彩分析系统。Dixon-Coles 泊松模型 + 分数凯利 + 对冲/策略盘。
> 目标是**学习与研究**。

> ⚠️ **免责声明**：体彩为负和游戏**结构上为负期望（-EV）**。本项目目标是建立有效预测模型，在确定性，盈亏比，胜率上作出高胜率决策与对冲策略。**不是盈利工具**，不对任何投注提供建议，仅供娱乐与研究。

## 这是什么

OraclePitch 是一套面向 2026 世界杯的**竞彩建模与决策工具**，完全基于数学统计——不纯靠新闻、个人看球经验、大模型感觉判断——支持与人和模型交互来辅助分析与决策。核心是双边 **[Dixon-Coles](https://doi.org/10.1111/1467-9876.00065) 泊松**攻防模型（近 24 个月时间衰减、对手强度对数校正、向 FIFA 排名做贝叶斯收缩），经**回测微调**，再叠加**对冲策略层**；全链路工程化：数据采集 → 攻防建模 → 概率预测 → 单注/对冲/彩票**策略盘** → 记账回测。

**它能帮你**：每场给出一份严谨的概率读数，再落成一张**策略盘**——单注/对冲/彩票各自的胜率、盈亏比、确定性、EV、风险一目了然，把"跟着感觉走"换成"看清数字再决定"。它不承诺带你盈利——诚实的结论是：判断"谁更强"并不难、却赢不过市场（赔率早已反映、还要被抽水）；真正能改善风险与收益的杠杆，是**策略层的对冲**。完整框架见 **[OraclePitch.zh-CN.md](OraclePitch.zh-CN.md)**。

### 预测成绩单（滚动，无未来函数）

对比 [36氪整理的各大 AI 模型成绩单](https://36kr.com/p/3872505258916739)：

- **32 强晋级 27/32** —— 与 DeepSeek 并列第 3，仅落后第一名腾讯混元 2 队。
- **18 场淘汰赛 15/18** —— 3 场未命中**全是平局点球大战**，决胜命中 **15/15 = 100%**。差距几乎全在**平局**：泊松取概率最大值天然不押平（平局是所有预测模型的共同短板——据该成绩单，小组赛 20 场平局头部 AI 也仅命中 11 次）——本项目用 **xG 运气调整层**专门优化平局判断。

## 安装

需要 Python ≥ 3.12，用 [uv](https://github.com/astral-sh/uv)：

```bash
git clone <this-repo> && cd OraclePitch
uv sync && source .venv/bin/activate
uv run playwright install chromium     # 抓体彩赔率需要(有头浏览器)
```

## 使用

```bash
# 每日策略盘（主入口）
python pitch/kickoff.py              # 今日: 每场 单注/对冲/彩票 各出 胜率/盈亏比/确定性/EV/风险
python pitch/kickoff.py 07-05        # 指定比赛日
python pitch/kickoff.py --all        # 所有开售场次
python pitch/kickoff.py --no-fetch   # 回放上次抓取的缓存(离线/调试)

# 回测/研究（滚动无未来函数，产物落 crucible/test_output/）
python crucible/backtest_model.py    # 模型回测: 全部/小组赛/淘汰赛 + 没中原因
python crucible/predict_knockout.py  # 小组赛→32强晋级预测
python crucible/backtest_betting.py  # 全量下注回测(AI决策: 单压/对冲/彩票 + P&L)
python crucible/xg_study.py          # xG 研究(结论=不进生产)
python crucible/function_check.py    # 全量功能测试(验代码对不对)

# 刷新数据
python oracle/scout/fetch_fotmob.py  # 2026 世界杯 xG(运气探测器数据源)
```
> 所有命令从**仓库根目录**运行。

## 文档

- **[OraclePitch.zh-CN.md](OraclePitch.zh-CN.md)** — 完整框架：模型/策略原理、功能、研究结论、关键参数、术语、待办
- 模块细节：[oracle](oracle/README.zh-CN.md) · [pitch](pitch/README.zh-CN.md) · [crucible](crucible/README.zh-CN.md)

## 许可 & 数据合规

代码 MIT License，见 [LICENSE](LICENSE)。**本项目不上传、不分发任何数据**——仓库只含代码，赛果/赔率/xG 数据都 gitignore，clone 后运行抓取脚本自行生成（见 [data/README.zh-CN.md](data/README.zh-CN.md)）。

数据来源：[martj42/international_results](https://github.com/martj42/international_results)（国际赛果）· [StatsBomb Open Data](https://github.com/statsbomb/open-data)（2018/2022 xG）· FotMob（2026 xG）· 中国体彩 sporttery.cn（赔率）。抓取脚本仅供个人研究，使用者需自行遵守各数据源的服务条款（ToS）。
