"""
xg_overlay.py — 方向2: 世界杯期间用真实 xG 替代进球, 叠加进强度模型能否更准
==========================================================================
思路: 进球在小样本(每队3-5场)噪音大; xG 更稳(1-0 但 xG 2.2 的队其实更强)。
      用 FotMob 抓的 2026 世界杯每场 xG 替换该场"进球"喂进攻防强度计算,
      世预赛等无 xG 的场次仍用进球。滚动无未来函数预测 2026 世界杯比赛,
      比 goals基线 vs xG叠加 的 Brier / 命中 (结果仍用真实进球判胜负)。

用法: python crucible/xg_overlay.py
"""

import sys, os, csv, math
from datetime import date

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from oracle.core.goal_miner import load_matches, builtin_ranks, cn, norm
from oracle.core.mundial_prophet import (
    Match, StrengthCalculator, PoissonPredictor, h2h_adjustment, TeamStrength,
)

HERE = os.path.dirname(os.path.abspath(__file__))
FOTMOB = os.path.join(os.path.dirname(HERE), "data", "wc2026_fotmob.csv")  # 生产数据 data/


def load_xg_map():
    """按无序队对匹配 (FotMob 日期差1天+中立场主客可能反)。key=frozenset({队A,队B})。"""
    from datetime import datetime
    m = {}
    for r in csv.DictReader(open(FOTMOB, encoding="utf-8")):
        try:
            hx, ax = float(r["home_xg"]), float(r["away_xg"])
        except (ValueError, TypeError):
            continue
        h, a = norm(r["home"]), norm(r["away"])
        d = datetime.strptime(r["date"], "%Y-%m-%d").date()
        m.setdefault(frozenset({h, a}), []).append((d, h, hx, a, ax))
    return m


def overlay(allm, xgmap):
    """把命中 xG 的 2026 世界杯场次的比分换成 xG (无序队对 + 日期容差2天)。"""
    out, hit = [], 0
    for m in allm:
        matched = None
        if "World Cup" in m.tournament:
            for d, fh, hx, fa, ax in xgmap.get(frozenset({m.home_team, m.away_team}), []):
                if abs((d - m.match_date).days) <= 2:
                    # 按 results.csv 的主客方向对齐 xG
                    matched = (hx, ax) if fh == m.home_team else (ax, hx)
                    break
        if matched:
            out.append(Match(m.match_date, m.home_team, m.away_team, matched[0], matched[1],
                             m.tournament, m.neutral))
            hit += 1
        else:
            out.append(m)
    return out, hit


def eval_games(allm):
    """2026 世界杯已踢比赛 (真实进球判胜负) + neutral。"""
    neu = {}
    for r in csv.DictReader(open("data/results.csv", encoding="utf-8")):
        neu[(r["date"], norm(r["home_team"]), norm(r["away_team"]))] = \
            str(r.get("neutral", "")).upper() == "TRUE"
    out = []
    for m in allm:
        if "World Cup" in m.tournament and m.match_date >= date(2026, 6, 1):
            key = (m.match_date.strftime("%Y-%m-%d"), m.home_team, m.away_team)
            out.append((m, neu.get(key, True)))
    out.sort(key=lambda x: x[0].match_date)
    return out


def score(train, games, ranks, ko_only=False):
    pe = PoissonPredictor()
    n = brier = hit = dec = dec_hit = 0
    for m, neutral in games:
        if ko_only and m.match_date < date(2026, 6, 28):
            continue
        prior = [x for x in train if x.match_date < m.match_date]
        c = StrengthCalculator(prior, ranks, ref_date=m.match_date)
        hs = c.compute(m.home_team); aws = c.compute(m.away_team)
        hm, am, _ = h2h_adjustment(m.home_team, m.away_team, train)
        if hm != 1 or am != 1:
            hs = TeamStrength(m.home_team, hs.attack * hm, hs.defense, hs.sample_weight)
            aws = TeamStrength(m.away_team, aws.attack * am, aws.defense, aws.sample_weight)
        P = pe.predict(hs, aws, neutral=neutral).probs()
        act = "W" if m.home_score > m.away_score else ("D" if m.home_score == m.away_score else "L")
        brier += sum((P[k] - (1.0 if k == act else 0.0)) ** 2 for k in "WDL")
        ok = max(P, key=P.get) == act
        hit += ok; n += 1
        if act != "D":
            dec += 1; dec_hit += ok
    return {"n": n, "acc": hit / n, "brier": brier / n, "dec": dec_hit / dec}


def run():
    allm = load_matches("data/results.csv")   # 真实进球
    ranks = builtin_ranks()
    xgmap = load_xg_map()
    over, hit = overlay(allm, xgmap)
    games = eval_games(allm)
    print("=" * 66)
    total_xg = sum(len(v) for v in xgmap.values())
    print(f"  方向2: xG 叠加 vs 进球基线  (xG覆盖 {hit}/{total_xg} 场匹配上)")
    print("=" * 66)
    for label, ko in [("全部2026世界杯", False), ("仅淘汰赛(06-28+)", True)]:
        b = score(allm, games, ranks, ko)
        x = score(over, games, ranks, ko)
        print(f"\n  【{label}】样本 {b['n']} 场")
        print(f"    {'':10}{'方向命中':>8}{'有胜负命中':>10}{'Brier':>10}")
        print(f"    进球基线  {b['acc']:>7.0%}{b['dec']:>10.0%}{b['brier']:>10.4f}")
        print(f"    xG叠加    {x['acc']:>7.0%}{x['dec']:>10.0%}{x['brier']:>10.4f}"
              f"   (dBrier {x['brier']-b['brier']:+.4f})")
    print("\n  看点: xG叠加的 Brier 变小 = 用xG替进球更准, 值得进生产。")


if __name__ == "__main__":
    run()
