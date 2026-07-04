"""
predict_knockout.py — 预测晋级32强 vs 实际, 比差几支队 (不涉及下注)
=====================================================================
数据源: L1 results.csv (martj42 国际赛果, 含完整小组赛)。
流程:
  1. 从完整小组赛反推 12 个小组 (每组4队互相都踢过 = 4-clique)
  2. 实际32强: 真实积分 → 每组前2 + 8个最佳第三 (2026规则)
  3. 预测32强(模型期望积分):
       A 冻结 — 全程用开赛前数据算一次模型
       B 滚动 — 每场用当时最新数据重算 (无未来函数)
  4. 预测 vs 实际, 数差几支队
用法: python predict_knockout.py
"""

import sys, os
from itertools import combinations
from collections import defaultdict
from datetime import date

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from oracle.core.goal_miner import load_matches, builtin_ranks, cn
from oracle.core.mundial_prophet import StrengthCalculator, PoissonPredictor, h2h_adjustment, TeamStrength

START = date(2026, 6, 11)


def predict(calc, pe, home, away, hist):
    hs = calc.compute(home); aws = calc.compute(away)
    hm, am, _ = h2h_adjustment(home, away, hist)
    if hm != 1.0 or am != 1.0:
        hs = TeamStrength(home, hs.attack * hm, hs.defense, hs.sample_weight)
        aws = TeamStrength(away, aws.attack * am, aws.defense, aws.sample_weight)
    return pe.predict(hs, aws, neutral=True)


def find_groups(adj, teams):
    """12组 = 12个4-clique (4队两两都踢过)。"""
    used, groups = set(), []
    for t in teams:
        if t in used:
            continue
        nb = [x for x in adj[t] if x not in used]
        for trio in combinations(nb, 3):
            g = {t, *trio}
            if all(b in adj[a] for a, b in combinations(g, 2)):
                groups.append(sorted(g)); used |= g
                break
    return groups


def advancers(groups, rank_group):
    """每组前2 + 8个最佳第三。rank_group(g)->(有序队列, key字典)。"""
    adv, thirds = set(), []
    for g in groups:
        order, key = rank_group(g)
        adv.add(order[0]); adv.add(order[1])
        thirds.append((order[2], key[order[2]]))
    thirds.sort(key=lambda r: r[1], reverse=True)
    best_thirds = [t for t, _ in thirds[:8]]
    return adv | set(best_thirds), best_thirds


def run():
    m = load_matches("data/results.csv")
    ranks = builtin_ranks(); pe = PoissonPredictor()
    wc = [x for x in m if x.tournament == "FIFA World Cup" and x.match_date.year == 2026]

    adj = defaultdict(set)
    for x in wc:
        adj[x.home_team].add(x.away_team); adj[x.away_team].add(x.home_team)
    teams = sorted(adj)
    groups = find_groups(adj, teams)
    print(f"反推出 {len(groups)} 个小组:")
    for i, g in enumerate(groups):
        print(f"  {chr(65+i)}组: {' '.join(cn(t) for t in g)}")
    if len(groups) != 12:
        print("⚠ 小组数≠12, 数据可能仍不完整"); return

    in_group = {}
    for i, g in enumerate(groups):
        for t in g:
            in_group[t] = i
    gmatches = [x for x in wc if in_group.get(x.home_team) == in_group.get(x.away_team)]

    # ── 实际积分排名 ──
    def actual_rank(g):
        pts = defaultdict(int); gd = defaultdict(int); gf = defaultdict(int)
        for x in gmatches:
            if x.home_team in g and x.away_team in g:
                h, a, hs, as_ = x.home_team, x.away_team, x.home_score, x.away_score
                gf[h] += hs; gf[a] += as_; gd[h] += hs - as_; gd[a] += as_ - hs
                if hs > as_: pts[h] += 3
                elif hs < as_: pts[a] += 3
                else: pts[h] += 1; pts[a] += 1
        key = {t: (pts[t], gd[t], gf[t]) for t in g}
        return sorted(g, key=lambda t: key[t], reverse=True), key

    # ── 模型期望积分排名 (calc_fn(match)->calc, hist_fn(match)->hist) ──
    def model_rank(g, calc_fn, hist_fn):
        ep = defaultdict(float); egd = defaultdict(float)
        for x in gmatches:
            if x.home_team in g and x.away_team in g:
                pr = predict(calc_fn(x), pe, x.home_team, x.away_team, hist_fn(x))
                p = pr.probs()
                ep[x.home_team] += 3 * p["W"] + p["D"]; ep[x.away_team] += 3 * p["L"] + p["D"]
                egd[x.home_team] += pr.lambda_home - pr.lambda_away
                egd[x.away_team] += pr.lambda_away - pr.lambda_home
        key = {t: (round(ep[t], 3), round(egd[t], 3)) for t in g}
        return sorted(g, key=lambda t: key[t], reverse=True), key

    actual32, _ = advancers(groups, actual_rank)

    # A 冻结
    pre = [x for x in m if x.match_date < START]
    calc_frozen = StrengthCalculator(pre, ranks, ref_date=START)
    pred_A, _ = advancers(groups, lambda g: model_rank(g, lambda x: calc_frozen, lambda x: pre))

    # B 滚动 (每场用赛前数据重算, 缓存按日期)
    cache = {}
    def roll_calc(x):
        d = x.match_date
        if d not in cache:
            past = [y for y in m if y.match_date < d]
            cache[d] = (StrengthCalculator(past, ranks, ref_date=d), past)
        return cache[d][0]
    def roll_hist(x):
        return cache[x.match_date][1]
    pred_B, _ = advancers(groups, lambda g: model_rank(g, roll_calc, roll_hist))

    # ── 对比 ──
    def compare(name, pred):
        missed = actual32 - pred       # 实际晋级但没预测到
        extra = pred - actual32        # 预测晋级但实际没出线
        hit = len(actual32 & pred)
        print(f"\n  {name}: 命中 {hit}/32  (差 {len(missed)} 支)")
        print(f"    漏判(实际出线没算到): {' '.join(cn(t) for t in sorted(missed)) or '无'}")
        print(f"    错判(算出线实际没出): {' '.join(cn(t) for t in sorted(extra)) or '无'}")

    print(f"\n实际晋级32强: {' '.join(cn(t) for t in sorted(actual32))}")
    print("=" * 70)
    compare("A 冻结(开赛前数据)", pred_A)
    compare("B 滚动(每场更新)", pred_B)
    print("=" * 70)


if __name__ == "__main__":
    run()
