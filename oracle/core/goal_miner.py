"""
GoalMiner — L1 data layer
=========================
Load/clean match data and FIFA ranks; normalize team names.

Sources:
  - martj42 international results CSV (results.csv)
  - FIFA ranking (built-in or external CSV)
  - Polymarket API (optional)
"""

from __future__ import annotations
from datetime import datetime
import csv
import json
import urllib.request

from oracle.core.mundial_prophet import Match


TEAM_ALIAS = {
    "Korea Republic": "South Korea", "Korea DPR": "North Korea",
    "USA": "United States", "IR Iran": "Iran", "China PR": "China",
    "Côte d'Ivoire": "Ivory Coast", "Czechia": "Czech Republic",
    "Curacao": "Curaçao", "D.R. Congo": "DR Congo",
    "Bosnia & Herzegovina": "Bosnia and Herzegovina",
}

TEAM_CN = {
    "France": "法国", "Senegal": "塞内加尔", "Brazil": "巴西",
    "Germany": "德国", "Argentina": "阿根廷", "Spain": "西班牙",
    "England": "英格兰", "Portugal": "葡萄牙", "Netherlands": "荷兰",
    "Japan": "日本", "South Korea": "韩国", "Mexico": "墨西哥",
    "United States": "美国", "Croatia": "克罗地亚", "Morocco": "摩洛哥",
    "Belgium": "比利时", "Uruguay": "乌拉圭", "Colombia": "哥伦比亚",
    "Norway": "挪威", "Iran": "伊朗", "Australia": "澳大利亚",
    "South Africa": "南非", "Saudi Arabia": "沙特", "Egypt": "埃及",
    "Nigeria": "尼日利亚", "Ghana": "加纳", "Ivory Coast": "科特迪瓦",
    "Tunisia": "突尼斯", "Ecuador": "厄瓜多尔", "Panama": "巴拿马",
    "Turkey": "土耳其", "Czech Republic": "捷克", "Scotland": "苏格兰",
    "Sweden": "瑞典", "Switzerland": "瑞士", "Algeria": "阿尔及利亚",
    "Austria": "奥地利", "Jordan": "约旦", "Iraq": "伊拉克",
    "Paraguay": "巴拉圭", "Haiti": "海地", "Cape Verde": "佛得角",
    "New Zealand": "新西兰", "Uzbekistan": "乌兹别克斯坦",
    "DR Congo": "刚果民主", "Bosnia & Herzegovina": "波黑",
}


def norm(name: str) -> str:
    """Canonical team name (resolve aliases)."""
    return TEAM_ALIAS.get(name.strip(), name.strip())


def cn(name: str) -> str:
    """English -> Chinese team name (for display/localized output)."""
    return TEAM_CN.get(name, name)


def load_matches(path: str) -> list[Match]:
    matches = []
    with open(path, encoding="utf-8") as f:
        for row in csv.DictReader(f):
            if not row.get("home_score") or not row.get("away_score"):
                continue
            try:
                matches.append(Match(
                    datetime.strptime(row["date"], "%Y-%m-%d").date(),
                    norm(row["home_team"]), norm(row["away_team"]),
                    int(row["home_score"]), int(row["away_score"]),
                    row["tournament"].strip(),
                    str(row.get("neutral", "")).strip().upper() == "TRUE",
                ))
            except (ValueError, KeyError):
                continue
    return matches


def load_ranks(path: str) -> dict[str, int]:
    ranks = {}
    with open(path, encoding="utf-8") as f:
        for row in csv.DictReader(f):
            ranks[norm(row["team_name"])] = int(row["fifa_ranking"])
    return ranks


def builtin_ranks() -> dict[str, int]:
    """Built-in approximate FIFA ranks for the 48 teams of the 2026 World Cup."""
    return {
        "Argentina": 1, "Spain": 2, "France": 3, "England": 4, "Brazil": 5,
        "Portugal": 6, "Netherlands": 7, "Belgium": 8, "Germany": 10,
        "Croatia": 11, "Morocco": 12, "Colombia": 13, "Uruguay": 14,
        "Japan": 15, "United States": 16, "Mexico": 17, "Senegal": 18,
        "Switzerland": 19, "Denmark": 20, "Iran": 21, "South Korea": 22,
        "Austria": 23, "Australia": 24, "Ecuador": 25, "Sweden": 27,
        "Turkey": 28, "Norway": 29, "Serbia": 30, "Panama": 33,
        "Egypt": 35, "Algeria": 38, "Scotland": 39, "Paraguay": 40,
        "Tunisia": 41, "Ivory Coast": 42, "Saudi Arabia": 56,
        "Uzbekistan": 57, "Qatar": 58, "Iraq": 58, "DR Congo": 60,
        "South Africa": 61, "Jordan": 64, "Cape Verde": 70,
        "Ghana": 72, "Bosnia & Herzegovina": 74, "Haiti": 83,
        "New Zealand": 86, "Curaçao": 90,
    }


def fetch_polymarket(slug: str, timeout: int = 10) -> dict | None:
    """Fetch Polymarket sentiment (optional; failures don't block the pipeline)."""
    try:
        req = urllib.request.Request(
            f"https://gamma-api.polymarket.com/markets?slug={slug}",
            headers={"User-Agent": "OraclePitch/1.0"},
        )
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode())
    except Exception:
        return None
