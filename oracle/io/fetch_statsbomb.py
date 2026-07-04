"""
fetch_statsbomb.py — 抓 StatsBomb 开放数据的世界杯比赛级统计 (含 xG)
=====================================================================
从 StatsBomb 事件数据按队汇总: xG / 射门 / 射正 / 传球 (+ 真实比分)，
存成 data/statsbomb_wc.csv。用于 xG 底座 vs 进球底座的模型对决。

数据源: github.com/statsbomb/open-data (每脚射门自带 statsbomb_xg)
覆盖: 2018(43/3) + 2022(43/106) 世界杯

用法: python oracle/io/fetch_statsbomb.py   (增量, 已抓的跳过)
"""

import urllib.request, json, csv, os, time
from collections import defaultdict

BASE = "https://raw.githubusercontent.com/statsbomb/open-data/master/data"
OUT = "data/statsbomb_wc.csv"
COMPS = [(43, 3, "2018"), (43, 106, "2022")]
ON_TARGET = {"Goal", "Saved", "Saved To Post"}

COLS = ["tournament", "date", "match_id", "home", "away", "home_score", "away_score",
        "home_xg", "away_xg", "home_shots", "away_shots",
        "home_sot", "away_sot", "home_passes", "away_passes"]


def get(url, retry=2):
    for k in range(retry + 1):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "OraclePitch/1.0"})
            return json.loads(urllib.request.urlopen(req, timeout=40).read().decode())
        except Exception as e:
            if k == retry:
                raise
            time.sleep(2)


def load_done():
    if not os.path.exists(OUT):
        return set(), []
    rows = list(csv.DictReader(open(OUT, encoding="utf-8")))
    return {r["match_id"] for r in rows}, rows


def aggregate(match_id, home, away):
    """拉一场的事件, 按队汇总 xG/射门/射正/传球。"""
    ev = get(f"{BASE}/events/{match_id}.json")
    xg = defaultdict(float); shots = defaultdict(int)
    sot = defaultdict(int); passes = defaultdict(int)
    for e in ev:
        t = e.get("type", {}).get("name"); team = e.get("team", {}).get("name")
        if t == "Shot":
            shots[team] += 1
            xg[team] += e.get("shot", {}).get("statsbomb_xg", 0) or 0
            if e.get("shot", {}).get("outcome", {}).get("name") in ON_TARGET:
                sot[team] += 1
        elif t == "Pass":
            passes[team] += 1
    f = lambda d, k: round(d[k], 3) if isinstance(d[k], float) else d[k]
    return {
        "home_xg": f(xg, home), "away_xg": f(xg, away),
        "home_shots": shots[home], "away_shots": shots[away],
        "home_sot": sot[home], "away_sot": sot[away],
        "home_passes": passes[home], "away_passes": passes[away],
    }


def main():
    os.makedirs("data", exist_ok=True)
    done, rows = load_done()
    print(f"已有 {len(done)} 场, 增量抓取...")

    for comp_id, season_id, label in COMPS:
        matches = get(f"{BASE}/matches/{comp_id}/{season_id}.json")
        todo = [m for m in matches if str(m["match_id"]) not in done]
        print(f"\n{label}世界杯: {len(matches)}场, 待抓 {len(todo)}")
        for i, m in enumerate(todo):
            mid = m["match_id"]
            h = m["home_team"]["home_team_name"]; a = m["away_team"]["away_team_name"]
            try:
                agg = aggregate(mid, h, a)
            except Exception as e:
                print(f"  [{i+1}/{len(todo)}] {mid} 失败: {e}"); continue
            row = {"tournament": label, "date": m["match_date"], "match_id": mid,
                   "home": h, "away": a,
                   "home_score": m["home_score"], "away_score": m["away_score"], **agg}
            rows.append(row)
            print(f"  [{i+1}/{len(todo)}] {m['match_date']} {h} {m['home_score']}-{m['away_score']} {a}"
                  f"  xG {agg['home_xg']}-{agg['away_xg']}")
            # 每场即时落盘 (防中断)
            with open(OUT, "w", newline="", encoding="utf-8") as fp:
                w = csv.DictWriter(fp, fieldnames=COLS, extrasaction="ignore")
                w.writeheader(); w.writerows(rows)
            time.sleep(0.3)

    print(f"\n保存完成: {len(rows)} 场 → {OUT}")


if __name__ == "__main__":
    main()
