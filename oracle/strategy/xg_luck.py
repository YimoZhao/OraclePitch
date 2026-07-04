"""
xg_luck.py — xG 运气探测器 (下注定性交叉验证, 不进强度模型)
================================================================
研究结论 (crucible/xg_pooled.py): xG 叠加进 24 个月强度模型不提升、不泛化,
所以 xG **不进 mundial_prophet 的 λ 计算**。但 xG 能照出哪些队近期战绩靠
终结运气刷高/被低估 —— 用于 matchday 下注时的"运气警示"。

数据: data/wc2026_fotmob.csv (oracle/io/fetch_fotmob.py 抓的 FotMob 真实 xG)。
用法: from oracle.strategy.xg_luck import luck_note
      note = luck_note("Mexico", "England")   # 极端outlier才返回提示, 否则空串
"""

import csv, os
from collections import defaultdict

from oracle.core.goal_miner import norm, cn

_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
XG_CSV = os.path.join(_ROOT, "data", "wc2026_fotmob.csv")
THRESH = 1.5   # 累计 |进球-xG| 超过此值才算"极端运气", 才提示
_CACHE = None


def _load():
    gf, xf, n = defaultdict(float), defaultdict(float), defaultdict(int)
    if not os.path.exists(XG_CSV):
        return {}
    for r in csv.DictReader(open(XG_CSV, encoding="utf-8")):
        try:
            hx, ax = float(r["home_xg"]), float(r["away_xg"])
            hs, as_ = int(r["home_score"]), int(r["away_score"])
        except (ValueError, TypeError):
            continue
        h, a = norm(r["home"]), norm(r["away"])
        gf[h] += hs; xf[h] += hx; n[h] += 1
        gf[a] += as_; xf[a] += ax; n[a] += 1
    return {t: (gf[t], xf[t], n[t]) for t in n}


def team_luck(team):
    """某队本届累计 进球/xG/差值/场次; 无数据返回 None。"""
    global _CACHE
    if _CACHE is None:
        _CACHE = _load()
    t = norm(team)
    if t not in _CACHE:
        return None
    g, x, n = _CACHE[t]
    return {"goals": g, "xg": x, "diff": g - x, "n": n}


def luck_note(home, away):
    """两队里有极端运气 outlier 才返回一行警示, 否则空串。"""
    notes = []
    for t in (home, away):
        l = team_luck(t)
        if l and abs(l["diff"]) >= THRESH:
            tag = "战绩虚高(终结运气),或被高估" if l["diff"] > 0 else "浪费机会,或被低估"
            notes.append(f"{cn(norm(t))} 进{l['goals']:.0f}/xG{l['xg']:.1f}({l['diff']:+.1f}) {tag}")
    return "  ⚠ xG运气: " + " | ".join(notes) if notes else ""
