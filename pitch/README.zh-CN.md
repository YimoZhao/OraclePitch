# pitch — 前端·使用层（这个模块干什么）

> [English](README.md) · **中文**

"上场踢球的那半"。一条命令跑通**当天的策略盘**，是人/AI 日常用的入口。后端(oracle)是引擎，这里是仪表盘。

## 文件
| 文件 | 干什么 |
|---|---|
| `kickoff.py` | 每日策略盘主入口（旧名 matchday/daily_bet） |

## 做了什么（一次运行的流程）
1. 更新国际赛果 `results.csv`（喂强度模型）
2. 抓今日体彩开售赔率（直盘+让球盘）
3. 每场：**无未来函数**滚动强度模型 → 策略盘 + xG 运气提示
4. 组合层：把当天高确定 favorite 串成小额彩票
5. 底部：列含义 + 本金 + 提醒

## 输出长什么样
每场一张表：**单注 / 对冲** 各出 胜率 / 盈亏比(pay) / 确定性(cert) / EV / 风险；有运气标红的场额外多一行 **luck-adj**（削虚高favorite胜率、补平局的辅助读数，**下注仍用原始模型**）。加一个组合层彩票 parlay。

```
python pitch/kickoff.py             # 今日策略盘
python pitch/kickoff.py 07-05       # 指定比赛日
python pitch/kickoff.py --all       # 所有开售场次
python pitch/kickoff.py --no-fetch  # 回放上次抓取的缓存(离线/调试)
```

## 定位
**代码给"是什么"（客观五维），AI 给"怎么看"，人给"最终定"。** kickoff 只出数据+列定义；"何时用哪个策略、为什么 -EV 正常"这类判断交给 AI 与人，不硬塞进这里的 print。
