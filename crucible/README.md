# crucible — 熔炉

> 模型在这里经受历史数据的烈火淬炼。所有**研究实验、回测、假设验证**及其数据都放这儿，
> 跟 `oraclepitch/`（生产代码）分开。**生产只放"验证过的东西"，crucible 放"正在试/已试的东西"。**

## 运行约定
所有脚本从**仓库根目录**跑（`python crucible/xxx.py`），脚本内部已自动把根目录加进 import 路径。
数据读 `data/`（生产）与 `crucible/data/`（研究专用，如 StatsBomb）。

## 目录
```
crucible/
├── compare_xg.py       xG vs 进球 vs 射门 vs 射正 底座对决 (StatsBomb 2018/2022 leave-one-out)
├── ablation.py         Q1 消融——贝叶斯收缩 / 对手校正 各值多少
├── wc_weight.py        方向1 世界杯正赛额外权重扫描
├── xg_overlay.py       方向2 世界杯 xG 叠加进模型 (2026单届)
├── xg_pooled.py        方向2 收尾——三届合池 + 定向截断运气(cap)全曲线扫描
├── backtest_model.py   纯模型胜平负回测 (冻结 vs 滚动)
├── backtest_daily.py   带赔率的对冲/单注滚动回测 (ROI/回撤/最大连败)
├── predict_knockout.py 小组赛→32强晋级预测验证
└── data/
    └── statsbomb_wc.csv  2018/2022 世界杯 每队 xG/射门/射正 (128场, 研究专用)
```

## 结论（已跑完）

- **compare_xg**：**纯世界杯模型**里射门≈xG>进球（小样本进球太吵，xG去噪有用）。
- **Q1 消融（ablation.py）**：**贝叶斯收缩=承重墙**（去掉 Brier +0.067、有胜负命中 83%→70%）；**对手校正可疑**（去掉 Brier 几乎不变、方向命中反升）——待在含鱼腩的世预赛样本上再验证。
- **方向1 世界杯超权（wc_weight.py）**：微弱单调正效应，最优≈3x（Brier -0.002），10x 过拟合。小杠杆。
- **方向2 xG（xg_overlay.py + xg_pooled.py）**：**xG 叠加进 24 个月模型不提升、不泛化**——整体替换单调变差；"定向截断运气"cap 版在 2026 单届看似最优 cap≈1.5，但**三届合池最优 cap 不稳定**（2018要进球、2022要纯xG、2026要cap1.5，互相抵消，全在噪音里）。**结论：xG 不进生产模型。** 但 xG 当**单场"运气探测器"**有用 → 已落地为 `oraclepitch/strategy/xg_luck.py`（不改模型，下注时照出战绩靠终结运气刷高的队）。

**方法论收获**：证否一个用法（xG当模型底座）、找到另一个正确用法（xG当运气探测器），比盲目上线 xG 值钱。这就是 crucible 的价值。
