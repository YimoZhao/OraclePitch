# data/

本目录存放抓取/下载的数据，**均不入库**（避免转发第三方数据、规避 ToS/版权风险）。
clone 后自行运行抓取脚本生成。

| 文件 | 来源 | 如何获取 |
|---|---|---|
| `results.csv` | [martj42/international_results](https://github.com/martj42/international_results)（公开可转发） | `python pitch/matchday.py` 自动下载 |
| `cslc_history.csv` / `cslc_odds.csv` | 中国体彩 sporttery.cn（抓取） | `python oracle/scout/fetch_cslc_history.py`；matchday 自动抓今日 |
| `wc2026_fotmob.csv` | FotMob 公开接口（xG 运气探测器数据源） | `python oracle/scout/fetch_fotmob.py` |
| `../crucible/data/statsbomb_wc.csv` | StatsBomb Open Data（2018/2022 xG，研究用） | `python oracle/scout/fetch_statsbomb.py` |

> 抓取脚本仅供个人研究，使用者需自行遵守各数据源的服务条款。
