"""
ablation.py — Q1: 贝叶斯收缩 / 对手校正 各自值多少
=====================================================
问题: 去掉贝叶斯收缩、去掉对手校正, 模型会差多少?
方法: 4 个变体, 在 2026 世界杯已踢比赛上滚动无未来函数预测,
      比 方向命中率 / Brier / LogLoss。

变体:
  full      = 全有 (生产模型)
  no_shrink = 去收缩 (shrink_k=0 → 完全信实战数据, 不往排名先验拉)
  no_oppc   = 去对手校正 (_rank_factor 恒=1, 打谁进球都一样值钱)
  neither   = 两个都去

用法: python crucible/ablation.py
"""

import sys, os, csv, math
from datetime import datetime, date
from collections import defaultdict

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from oracle.core.goal_miner import load_matches, builtin_ranks, cn, norm
from oracle.core.mundial_prophet import (
    StrengthCalculator, PoissonPredictor, h2h_adjustment, TeamStrength,
)

RESULTS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "data", "results.csv")


class NoOppCorr(StrengthCalculator):
    """去掉对手强度校正: 打谁的进球都一样权重。"""
    def _rank_factor(self, opp):
        return 1.0


def make_calc(matches, ranks, ref_date, shrink=True, oppcorr=True):
    cls = StrengthCalculator if oppcorr else NoOppCorr
    kw = {} if shrink else {"shrink_k_strong": 0.0, "shrink_k_weak": 0.0}
    return cls(matches, ranks, ref_date=ref_date, **kw)


VARIANTS = [
    ("full     (全有)", True, True),
    ("no_shrink(去收缩)", False, True),
    ("no_oppc  (去对手校正)", True, False),
    ("neither  (都去)", False, False),
]


def wc_games(allm):
    """2026 世界杯已踢比赛 (含小组赛+淘汰赛), 从原始 csv 读 neutral。"""
    neu = {}
    for r in csv.DictReader(open(RESULTS, encoding="utf-8")):
        neu[(r["date"], norm(r["home_team"]), norm(r["away_team"]))] = \
            str(r.get("neutral", "")).upper() == "TRUE"
    out = []
    for m in allm:
        if "World Cup" in m.tournament and m.match_date >= date(2026, 6, 1):
            key = (m.match_date.strftime("%Y-%m-%d"), m.home_team, m.away_team)
            out.append((m, neu.get(key, True)))
    out.sort(key=lambda x: x[0].match_date)
    return out


def evaluate(allm, ranks, shrink, oppcorr):
    pe = PoissonPredictor()
    games = wc_games(allm)
    n = brier = logloss = hit = dec = dec_hit = 0
    for m, neutral in games:
        prior = [x for x in allm if x.match_date < m.match_date]
        c = make_calc(prior, ranks, m.match_date, shrink, oppcorr)
        hs = c.compute(m.home_team); aws = c.compute(m.away_team)
        hm, am, _ = h2h_adjustment(m.home_team, m.away_team, allm)
        if hm != 1 or am != 1:
            hs = TeamStrength(m.home_team, hs.attack * hm, hs.defense, hs.sample_weight)
            aws = TeamStrength(m.away_team, aws.attack * am, aws.defense, aws.sample_weight)
        p = pe.predict(hs, aws, neutral=neutral)
        P = p.probs()
        act = "W" if m.home_score > m.away_score else ("D" if m.home_score == m.away_score else "L")
        brier += sum((P[k] - (1.0 if k == act else 0.0)) ** 2 for k in "WDL")
        logloss += -math.log(max(P[act], 1e-9))
        ok = max(P, key=P.get) == act
        hit += ok; n += 1
        if act != "D":
            dec += 1; dec_hit += ok
    return {"n": n, "acc": hit / n, "brier": brier / n, "logloss": logloss / n,
            "dec_acc": dec_hit / dec}


def run():
    allm = load_matches("data/results.csv")
    ranks = builtin_ranks()
    print("=" * 68)
    print("  Q1 消融: 收缩 / 对手校正 各自值多少  (2026世界杯已踢比赛滚动预测)")
    print("=" * 68)
    print(f"  {'变体':<20}{'方向命中':>8}{'有胜负命中':>10}{'Brier':>9}{'LogLoss':>9}")
    print("  " + "-" * 60)
    base = None
    for name, shrink, oppcorr in VARIANTS:
        r = evaluate(allm, ranks, shrink, oppcorr)
        if base is None:
            base = r
        dbr = r["brier"] - base["brier"]
        tag = "" if name.startswith("full") else f"  (Brier {'+' if dbr>=0 else ''}{dbr:.4f})"
        print(f"  {name:<20}{r['acc']:>7.0%}{r['dec_acc']:>10.0%}{r['brier']:>9.4f}{r['logloss']:>9.4f}{tag}")
    print(f"\n  样本: {base['n']} 场 (2026世界杯)")
    print("  看点: Brier/LogLoss 越低越好。去掉后变大 = 该组件在起正作用。")


if __name__ == "__main__":
    run()
