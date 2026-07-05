# data/

> **English** · [中文](README.zh-CN.md)

This directory holds scraped/downloaded data, **none of which is committed**. After cloning, run the fetch scripts to regenerate it.

| File | Source | How to get it |
|---|---|---|
| `results.csv` | [martj42/international_results](https://github.com/martj42/international_results) | `python pitch/kickoff.py` downloads it automatically |
| `cslc_history.csv` / `cslc_odds.csv` | China Sports Lottery sporttery.cn (scraped) | `python oracle/scout/fetch_cslc_history.py`; kickoff scrapes today's automatically |
| `wc2026_fotmob.csv` | FotMob public endpoint (xG luck-detector source) | `python oracle/scout/fetch_fotmob.py` |
| `../crucible/data/statsbomb_wc.csv` | StatsBomb Open Data (2018/2022 xG, research) | `python oracle/scout/fetch_statsbomb.py` |

> The fetch scripts are for personal research only; users must comply with each source's Terms of Service.
