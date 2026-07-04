"""
wc_weight.py — 方向1: 世界杯比赛该不该额外加权
=================================================
现状: 权重只按时间衰减, 世界杯正赛 = 同期世预赛 = 1.0。
假设: 世界杯对抗强度/投入更高, 更能反映真实实力, 也许该 >1。
风险: 每队世界杯才 3-5 场, 超权会放大小样本运气。

方法: 给"世界杯正赛"比赛的衰减权重乘一个 WC_MULT (世预赛/其他不动),
      扫描 1.0 / 1.25 / 1.5 / 2.0, 在 2026 世界杯已踢比赛上滚动预测比 Brier/命中。
      先小后大 —— 若 1.25/1.5 没区别, 再看 2.0 是否过拟合。

用法: python crucible/wc_weight.py
"""

import sys, os, csv, math
from datetime import date
from collections import defaultdict

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from oracle.core.goal_miner import load_matches, builtin_ranks, norm
from oracle.core.mundial_prophet import (
    StrengthCalculator, PoissonPredictor, h2h_adjustment, TeamStrength,
)

RESULTS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "data", "results.csv")
WEIGHTS = [1.0, 1.25, 1.5, 2.0]


def is_wc_final(tour):
    t = tour.lower()
    return "world cup" in t and "quali" not in t


class WCWeighted(StrengthCalculator):
    WC_MULT = 1.0
    def _decay(self, m):
        w = super()._decay(m)
        if w > 0 and is_wc_final(m.tournament):
            w *= self.WC_MULT
        return w


def wc_games(allm):
    neu = {}
    for r in csv.DictReader(open(RESULTS, encoding="utf-8")):
        neu[(r["date"], norm(r["home_team"]), norm(r["away_team"]))] = \
            str(r.get("neutral", "")).upper() == "TRUE"
    out = []
    for m in allm:
        if is_wc_final(m.tournament) and m.match_date >= date(2026, 6, 1):
            key = (m.match_date.strftime("%Y-%m-%d"), m.home_team, m.away_team)
            out.append((m, neu.get(key, True)))
    out.sort(key=lambda x: x[0].match_date)
    return out


def evaluate(allm, ranks, mult):
    pe = PoissonPredictor()
    games = wc_games(allm)
    n = brier = logloss = hit = dec = dec_hit = 0
    for m, neutral in games:
        prior = [x for x in allm if x.match_date < m.match_date]
        WCWeighted.WC_MULT = mult
        c = WCWeighted(prior, ranks, ref_date=m.match_date)
        hs = c.compute(m.home_team); aws = c.compute(m.away_team)
        hm, am, _ = h2h_adjustment(m.home_team, m.away_team, allm)
        if hm != 1 or am != 1:
            hs = TeamStrength(m.home_team, hs.attack * hm, hs.defense, hs.sample_weight)
            aws = TeamStrength(m.away_team, aws.attack * am, aws.defense, aws.sample_weight)
        p = pe.predict(hs, aws, neutral=neutral); P = p.probs()
        act = "W" if m.home_score > m.away_score else ("D" if m.home_score == m.away_score else "L")
        brier += sum((P[k] - (1.0 if k == act else 0.0)) ** 2 for k in "WDL")
        logloss += -math.log(max(P[act], 1e-9))
        ok = max(P, key=P.get) == act
        hit += ok; n += 1
        if act != "D":
            dec += 1; dec_hit += ok
    return {"n": n, "acc": hit / n, "brier": brier / n, "logloss": logloss / n, "dec_acc": dec_hit / dec}


def run():
    allm = load_matches("data/results.csv")
    ranks = builtin_ranks()
    print("=" * 68)
    print("  方向1: 世界杯正赛额外权重扫描  (2026世界杯已踢比赛滚动预测)")
    print("=" * 68)
    print(f"  {'WC权重':<10}{'方向命中':>8}{'有胜负命中':>10}{'Brier':>10}{'LogLoss':>9}")
    print("  " + "-" * 55)
    base = None
    for w in WEIGHTS:
        r = evaluate(allm, ranks, w)
        if base is None: base = r
        dbr = r["brier"] - base["brier"]
        tag = "" if w == 1.0 else f"  (Brier {'+' if dbr>=0 else ''}{dbr:.4f})"
        print(f"  {w:<10}{r['acc']:>7.0%}{r['dec_acc']:>10.0%}{r['brier']:>10.4f}{r['logloss']:>9.4f}{tag}")
    print(f"\n  样本: {base['n']} 场。基准 WC权重=1.0。")
    print("  看点: Brier 变小=世界杯超权有用; 变大=放大小样本噪音, 别加。")


if __name__ == "__main__":
    run()
