"""
fetch_statsbomb.py — scrape StatsBomb Open Data for WC match-level stats (incl. xG)
==================================================================================
Aggregates StatsBomb event data per team: xG / shots / shots-on-target / passes
(+ actual score) into crucible/data/statsbomb_wc.csv. Used for the xG-base vs
goals-base model bake-off.

Source: github.com/statsbomb/open-data (every shot carries statsbomb_xg)
Coverage: 2018 (43/3) + 2022 (43/106) World Cups

Usage: python oracle/scout/fetch_statsbomb.py   (incremental, skips already-scraped)
"""

import urllib.request, json, csv, os, time
from collections import defaultdict

BASE = "https://raw.githubusercontent.com/statsbomb/open-data/master/data"
_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
OUT = os.path.join(_ROOT, "crucible", "data", "statsbomb_wc.csv")  # research-only data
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
    """Pull one match's events and aggregate xG/shots/sot/passes per team."""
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
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    done, rows = load_done()
    print(f"have {len(done)} matches, incremental fetch...")

    for comp_id, season_id, label in COMPS:
        matches = get(f"{BASE}/matches/{comp_id}/{season_id}.json")
        todo = [m for m in matches if str(m["match_id"]) not in done]
        print(f"\n{label} WC: {len(matches)} matches, {len(todo)} to fetch")
        for i, m in enumerate(todo):
            mid = m["match_id"]
            h = m["home_team"]["home_team_name"]; a = m["away_team"]["away_team_name"]
            try:
                agg = aggregate(mid, h, a)
            except Exception as e:
                print(f"  [{i+1}/{len(todo)}] {mid} failed: {e}"); continue
            row = {"tournament": label, "date": m["match_date"], "match_id": mid,
                   "home": h, "away": a,
                   "home_score": m["home_score"], "away_score": m["away_score"], **agg}
            rows.append(row)
            print(f"  [{i+1}/{len(todo)}] {m['match_date']} {h} {m['home_score']}-{m['away_score']} {a}"
                  f"  xG {agg['home_xg']}-{agg['away_xg']}")
            # flush each match (crash-safe)
            with open(OUT, "w", newline="", encoding="utf-8") as fp:
                w = csv.DictWriter(fp, fieldnames=COLS, extrasaction="ignore")
                w.writeheader(); w.writerows(rows)
            time.sleep(0.3)

    print(f"\ndone: {len(rows)} matches -> {OUT}")


if __name__ == "__main__":
    main()
