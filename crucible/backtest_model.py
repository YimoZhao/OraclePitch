"""
backtest_model.py — 纯模型预测回测 (不涉及下注)
==================================================
对每场 WC2026 已完赛比赛预测胜平负, 比对实际结果, 看模型准不准。

两个用例:
  A 冻结(pre-tournament): 只用开赛前数据算一次攻防模型, 预测全部比赛
  B 滚动(rolling update):  每场开赛前用最新数据重算模型 (严格无未来函数)

用法: python backtest_model.py
数据: data/cslc_history.csv (比分) + data/results.csv (攻防模型输入)
"""

import csv, sys, os
from datetime import datetime
from collections import defaultdict

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from oracle.core.goal_miner import load_matches, builtin_ranks, cn
from oracle.core.mundial_prophet import (
    StrengthCalculator, PoissonPredictor, h2h_adjustment, TeamStrength, brier_score,
)

CN = {"W": "胜", "D": "平", "L": "负"}


def load_wc_results(path="data/cslc_history.csv"):
    rows = list(csv.DictReader(open(path, encoding="utf-8")))
    by = defaultdict(list)
    for r in rows:
        if r["type"] == "spf":
            by[(r["matchDate"], r["homeTeam"], r["awayTeam"])].append(r)
    out = []
    for (d, h, a), rl in by.items():
        last = sorted(rl, key=lambda x: x["timestamp"])[-1]
        s = last["score"]
        if ":" not in s:
            continue
        hs, as_ = map(int, s.split(":"))
        out.append({"date": d, "home": h, "away": a, "hs": hs, "as": as_,
                    "result": "W" if hs > as_ else ("D" if hs == as_ else "L")})
    out.sort(key=lambda g: g["date"])
    return out


def predict(calc, pe, home, away, hist):
    """用 calc 算攻防, hist 只含开赛前比赛(无未来函数)做 H2H。"""
    hs = calc.compute(home)
    aws = calc.compute(away)
    hm, am, _ = h2h_adjustment(home, away, hist)
    if hm != 1.0 or am != 1.0:
        hs = TeamStrength(home, hs.attack * hm, hs.defense, hs.sample_weight)
        aws = TeamStrength(away, aws.attack * am, aws.defense, aws.sample_weight)
    return pe.predict(hs, aws, neutral=True)


def run():
    allm = load_matches("data/results.csv")
    ranks = builtin_ranks()
    pe = PoissonPredictor()
    games = load_wc_results()
    if not games:
        print("无已完赛数据 (先跑 fetch_cslc_history.py)")
        return

    start = datetime.strptime(games[0]["date"], "%Y-%m-%d").date()
    pre = [x for x in allm if x.match_date < start]
    calc_frozen = StrengthCalculator(pre, ranks, ref_date=start)

    print("=" * 78)
    print(f"  纯模型预测回测 (不下注) | {len(games)}场 | 开赛日 {start}")
    print(f"  A 冻结: 只用开赛前数据  |  B 滚动: 每场用最新数据重算(无未来函数)")
    print("=" * 78)
    print(f'{"日期":<11}{"对阵":<18}{"实际":>5} | {"A冻结":>6}{"":>3} | {"B滚动":>6}')
    print("-" * 78)

    accA = accB = 0
    bsA = bsB = 0.0
    rows = []
    for g in games:
        d = datetime.strptime(g["date"], "%Y-%m-%d").date()
        # A 冻结
        pA = predict(calc_frozen, pe, g["home"], g["away"], pre).probs()
        pickA = max(pA, key=pA.get)
        # B 滚动
        past = [x for x in allm if x.match_date < d]
        calcB = StrengthCalculator(past, ranks, ref_date=d)
        pB = predict(calcB, pe, g["home"], g["away"], past).probs()
        pickB = max(pB, key=pB.get)

        hitA, hitB = pickA == g["result"], pickB == g["result"]
        accA += hitA; accB += hitB
        bsA += brier_score(pA, g["result"]); bsB += brier_score(pB, g["result"])

        label = f"{cn(g['home'])}vs{cn(g['away'])}"[:16]
        print(f'{g["date"]:<11}{label:<16}{g["hs"]}-{g["as"]} {CN[g["result"]]:>2} | '
              f'{CN[pickA]}{pA[pickA]:.0%} {"✓" if hitA else "✗"} | '
              f'{CN[pickB]}{pB[pickB]:.0%} {"✓" if hitB else "✗"}')
        rows.append((g, pickA, hitA, pickB, hitB))

    n = len(games)
    # 决胜场(非平局)单独统计: 模型几乎不预测平局, 平局必miss, 看"选强队"真实命中
    dec = [r for r in rows if r[0]["result"] != "D"]
    decA = sum(1 for g, pa, ha, pb, hb in dec if ha)
    decB = sum(1 for g, pa, ha, pb, hb in dec if hb)
    draws = n - len(dec)
    print("-" * 78)
    print(f"\n  全部{n}场方向准确率:  A冻结 {accA}/{n}={accA/n:.0%}    B滚动 {accB}/{n}={accB/n:.0%}")
    print(f"  Brier:              A冻结 {bsA/n:.4f}        B滚动 {bsB/n:.4f}   (越低越好)")
    print(f"\n  其中平局 {draws} 场 (模型几乎从不预测平局 → 必miss)")
    print(f"  决胜场(非平局){len(dec)}场 选对强队:  A冻结 {decA}/{len(dec)}={decA/len(dec):.0%}    "
          f"B滚动 {decB}/{len(dec)}={decB/len(dec):.0%}")
    # 两者分歧的场次
    diff = [(g, pa, pb) for g, pa, ha, pb, hb in rows if pa != pb]
    print(f"\n  A/B 预测分歧 {len(diff)} 场 (滚动更新改变了预测):")
    for g, pa, pb in diff:
        who = "B对" if pb == g["result"] else ("A对" if pa == g["result"] else "都错")
        print(f"    {g['date']} {cn(g['home'])}vs{cn(g['away'])} 实际{CN[g['result']]} | A判{CN[pa]} B判{CN[pb]} → {who}")
    print("=" * 78)


if __name__ == "__main__":
    run()
