"""
fetch_fotmob.py — 抓 FotMob 2026 世界杯每场真实 xG / 射门 / 射正
==================================================================
突破: StatsBomb 无 2026、SofaScore 403，但 FotMob 公开 JSON 有 2026 世界杯真实 xG。
管线:
  /api/data/matches?date=YYYYMMDD  → 当天比赛 (World Cup league id=77) 拿 matchId
  /api/data/matchDetails?matchId=X → content.stats.Periods.All.stats
    key: expected_goals(字符串如'3.24') / total_shots / ShotsOnTarget

存 crucible/data/wc2026_fotmob.csv, 增量(按 matchId 跳过已抓)。
用法: python crucible/fetch_fotmob.py
"""

import urllib.request, json, csv, os, time
from datetime import date, timedelta

WC_LEAGUE_ID = 77
_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
OUT = os.path.join(_ROOT, "data", "wc2026_fotmob.csv")
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120 Safari/537.36")
START, END = date(2026, 6, 11), date(2026, 7, 6)
COLS = ["date", "match_id", "home", "away", "home_score", "away_score",
        "home_xg", "away_xg", "home_shots", "away_shots", "home_sot", "away_sot"]


def get(url):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
    return json.loads(urllib.request.urlopen(req, timeout=25).read().decode("utf-8", "ignore"))


def wc_match_ids(d):
    """某天世界杯比赛 (id, home, away, 已完赛?)。"""
    try:
        data = get(f"https://www.fotmob.com/api/data/matches?date={d.strftime('%Y%m%d')}")
    except Exception:
        return []
    out = []
    for lg in data.get("leagues", []):
        if lg.get("primaryId") == WC_LEAGUE_ID or lg.get("id") == WC_LEAGUE_ID:
            for m in lg.get("matches", []):
                st = m.get("status", {})
                out.append((m.get("id"), m.get("home", {}).get("name"),
                            m.get("away", {}).get("name"), st.get("finished", False)))
    return out


def stat_val(groups, key):
    """从 stat 组里取 key 对应的 [home, away], 跳过 None。"""
    for grp in groups:
        for s in grp.get("stats", []):
            if s.get("key") == key and s.get("stats") and s["stats"][0] is not None:
                return s["stats"]
    return [None, None]


def match_xg(mid):
    d = get(f"https://www.fotmob.com/api/data/matchDetails?matchId={mid}")
    groups = d.get("content", {}).get("stats", {}).get("Periods", {}).get("All", {}).get("stats", [])
    xg = stat_val(groups, "expected_goals")
    sh = stat_val(groups, "total_shots")
    sot = stat_val(groups, "ShotsOnTarget")
    g = d.get("general", {})
    hs = d.get("header", {}).get("teams", [{}, {}])
    return {
        "home": g.get("homeTeam", {}).get("name"), "away": g.get("awayTeam", {}).get("name"),
        "home_score": hs[0].get("score"), "away_score": hs[1].get("score"),
        "home_xg": xg[0], "away_xg": xg[1],
        "home_shots": sh[0], "away_shots": sh[1],
        "home_sot": sot[0], "away_sot": sot[1],
    }


def main():
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    done, rows = set(), []
    if os.path.exists(OUT):
        rows = list(csv.DictReader(open(OUT, encoding="utf-8")))
        done = {r["match_id"] for r in rows}
    print(f"已有 {len(done)} 场, 扫描 {START}~{END} ...")

    d = START
    while d <= END:
        for mid, h, a, finished in wc_match_ids(d):
            if not mid or str(mid) in done:
                continue
            try:
                info = match_xg(mid)
            except Exception as e:
                print(f"  {d} {mid} 失败: {str(e)[:50]}"); continue
            if info["home_xg"] is None:  # 未完赛/无stats
                continue
            row = {"date": d.strftime("%Y-%m-%d"), "match_id": str(mid), **info}
            rows.append(row); done.add(str(mid))
            print(f"  {d} {info['home']} {info['home_score']}-{info['away_score']} {info['away']}"
                  f"  xG {info['home_xg']}-{info['away_xg']}  射{info['home_shots']}-{info['away_shots']}")
            with open(OUT, "w", newline="", encoding="utf-8") as fp:
                w = csv.DictWriter(fp, fieldnames=COLS, extrasaction="ignore")
                w.writeheader(); w.writerows(rows)
            time.sleep(0.25)
        d += timedelta(days=1)
    print(f"\n完成: {len(rows)} 场 → {OUT}")


if __name__ == "__main__":
    main()
