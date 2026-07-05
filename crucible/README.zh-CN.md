# crucible — 熔炉

> [English](README.md) · **中文**

> 模型在这里经受历史数据的烈火淬炼。所有**研究实验、回测、假设验证**及其数据都放这儿，
> 跟 `oracle/`（生产代码）分开。**生产只放"验证过的东西"，crucible 放"正在试/已试的东西"。**

## 运行约定
所有脚本从**仓库根目录**跑（`python crucible/xxx.py`），脚本内部已自动把根目录加进 import 路径。
数据读 `data/`（生产）与 `crucible/data/`（研究专用，如 StatsBomb）。

## 目录
```
crucible/
├── ablation.py         Q1 消融——贝叶斯收缩 / 对手校正 各值多少
├── wc_weight.py        方向1 世界杯正赛额外权重扫描
├── xg_study.py         方向2 xG：底座对决(bakeoff) + 三届合池cap扫描(pooled)，一文件两模式
├── backtest_model.py   滚动模型胜平负回测：全部/小组赛/淘汰赛 + 没中的场次&原因  → prediction_report.txt
├── predict_knockout.py 小组赛→32强晋级预测(滚动)  → knockout_r32.txt
├── backtest_betting.py 全量下注回测，AI 参与决策(单压/对冲/小额彩票)+逐笔执行&P&L  → betting_backtest.txt
├── backtest_daily.py   带赔率的机械对冲/单注滚动回测(decide 政策, ROI/回撤)  → backtest_daily.txt
├── function_check.py   全量功能测试——验代码"对不对"(区别于回测验模型"好不好")  → test_report.json
├── test_output/        上面所有脚本的产物 (gitignore)
└── data/
    └── statsbomb_wc.csv  2018/2022 世界杯 每队 xG/射门/射正 (128场, 研究专用)
```

> **回测 vs 测试**：回测（backtest_*/ablation/xg_*）问"模型/策略**好不好**"，输出研究结论；
> `function_check.py` 问"代码**对不对**"，输出 pass/fail。两者都在熔炉里过火，但目的不同。

## 结论（已跑完）

- **xG 底座对决（xg_study.py bakeoff）**：纯世界杯模型里射门≈xG>进球（小样本进球太吵，xG去噪有用）——但这只是"单届"看着好。
- **Q1 消融（ablation.py）**：**贝叶斯收缩=承重墙**（去掉 Brier +0.067、有胜负命中 83%→70%）；**对手校正可疑**（去掉 Brier 几乎不变、方向命中反升）——待在含鱼腩的世预赛样本上再验证。
- **方向1 世界杯超权（wc_weight.py）**：微弱单调正效应，最优≈3x（Brier -0.002），10x 过拟合。小杠杆。
- **方向2 xG（xg_study.py pooled）**：**xG 叠加进 24 个月模型不提升、不泛化**——整体替换单调变差；"定向截断运气"cap 版在 2026 单届看似最优 cap≈1.5，但**三届合池最优 cap 不稳定**（2018要进球、2022要纯xG、2026要cap1.5，互相抵消，全在噪音里）。**结论：xG 不进生产模型。** 但 xG 当**单场"运气探测器"**有用 → 已落地为 `oracle/strategy/mirage.py`（不改模型，下注时照出战绩靠终结运气刷高的队）。

- **xG 第三种用法 = 运气调整的"辅助输出层"（mirage.luck_adjust，2026-07-05）**：不进模型输入、不改下注仓位，只把模型输出的胜平负，按"战绩虚高"程度给favorite削一点胜率、补给平局，**展示给人当判断线索**。全量滚动回测(90场,无未来函数)：方向命中 62%→63%(淘汰赛 83%→89%)、Brier 基本持平、90场只翻 1 场(荷兰→平, 正确, 无翻错)。**低频、无害、方向正确**——已默认接进 kickoff 策略盘的 advisory 行。证明：同一个 xG 信号，塞进模型(输入)是噪音，放输出层当辅助是对的。

**方法论收获**：证否一个用法（xG当模型底座）、找到两个正确用法（运气探测器 + 输出层运气调整），比盲目上线 xG 值钱。这就是 crucible 的价值。
