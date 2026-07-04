"""
fetch_fotmob.py — scrape FotMob per-match real xG / shots / shots-on-target for the 2026 WC
===========================================================================================
Breakthrough: StatsBomb has no 2026 and SofaScore returns 403, but FotMob's public
JSON exposes real 2026 World Cup xG.
Pipeline:
  /api/data/matches?date=YYYYMMDD  -> that day's matches (World Cup league id=77) -> matchId
  /api/data/matchDetails?matchId=X -> content.stats.Periods.All.stats
    keys: expected_goals (string like '3.24') / total_shots / ShotsOnTarget

Writes data/wc2026_fotmob.csv, incremental (skips already-scraped match ids).
Usage: python oracle/scout/fetch_fotmob.py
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
    """That day's World Cup matches: (id, home, away, finished?)."""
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
    """Return the [home, away] pair for `key` from the stat groups; skip None."""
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
    print(f"have {len(done)} matches, scanning {START}~{END} ...")

    d = START
    while d <= END:
        for mid, h, a, finished in wc_match_ids(d):
            if not mid or str(mid) in done:
                continue
            try:
                info = match_xg(mid)
            except Exception as e:
                print(f"  {d} {mid} failed: {str(e)[:50]}"); continue
            if info["home_xg"] is None:  # not finished / no stats
                continue
            row = {"date": d.strftime("%Y-%m-%d"), "match_id": str(mid), **info}
            rows.append(row); done.add(str(mid))
            print(f"  {d} {info['home']} {info['home_score']}-{info['away_score']} {info['away']}"
                  f"  xG {info['home_xg']}-{info['away_xg']}  shots {info['home_shots']}-{info['away_shots']}")
            with open(OUT, "w", newline="", encoding="utf-8") as fp:
                w = csv.DictWriter(fp, fieldnames=COLS, extrasaction="ignore")
                w.writeheader(); w.writerows(rows)
            time.sleep(0.25)
        d += timedelta(days=1)
    print(f"\ndone: {len(rows)} matches -> {OUT}")


if __name__ == "__main__":
    main()
