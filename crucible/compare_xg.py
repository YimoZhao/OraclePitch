"""
compare_xg.py — λ 底座对决: 进球 vs xG vs 射门 vs 射正
========================================================
问题: 估计球队攻防强度时, 用哪个"输入"预测胜平负最准?
数据: data/statsbomb_wc.csv (StatsBomb 2018+2022 世界杯, 含 xG)

方法 (公平 + 无未来函数):
  每届内部 leave-one-out —— 预测某场时, 两队的攻防只用它们在该届
  「其他场次」的数据估, 绝不含本场。
  4 个候选底座各跑一遍, 全部换算到"进球单位"后用同一套 Poisson+Dixon-Coles。
  2018 / 2022 两届独立报告 → 看结论是否跨届一致(泛化)。

用法: python compare_xg.py
"""

import csv, math, os
from collections import defaultdict

DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "statsbomb_wc.csv")
RHO = -0.13
RUNS = [
    (["score"], "进球(现状)"),
    (["xg"], "xG"),
    (["shots"], "射门"),
    (["sot"], "射正"),
    (["xg", "shots"], "xG+射门"),
    (["xg", "shots", "sot"], "多特征B(xG+射门+射正)"),
]


def load():
    rows = list(csv.DictReader(open(DATA, encoding="utf-8")))
    out = defaultdict(list)
    for r in rows:
        g = {
            "id": r["match_id"], "home": r["home"], "away": r["away"],
            "home_score": int(r["home_score"]), "away_score": int(r["away_score"]),
            "home_xg": float(r["home_xg"]), "away_xg": float(r["away_xg"]),
            "home_shots": int(r["home_shots"]), "away_shots": int(r["away_shots"]),
            "home_sot": int(r["home_sot"]), "away_sot": int(r["away_sot"]),
        }
        out[r["tournament"]].append(g)
    return out


def poisson_wdl(lh, la, rho=RHO, M=8):
    hp = [math.exp(-lh) * lh ** i / math.factorial(i) for i in range(M + 1)]
    ap = [math.exp(-la) * la ** j / math.factorial(j) for j in range(M + 1)]
    pw = pd = pl = 0.0
    for i in range(M + 1):
        for j in range(M + 1):
            p = hp[i] * ap[j]
            if i == 0 and j == 0: p *= (1 - lh * la * rho)
            elif i == 1 and j == 0: p *= (1 + la * rho)
            elif i == 0 and j == 1: p *= (1 + lh * rho)
            elif i == 1 and j == 1: p *= (1 - rho)
            p = max(p, 0)
            if i > j: pw += p
            elif i == j: pd += p
            else: pl += p
    t = pw + pd + pl
    return pw / t, pd / t, pl / t


def evaluate(matches, bases):
    """leave-one-out: 用两队在其他场的 bases 估强度(多底座取平均), 预测胜平负。
    bases 为单元素=单底座; 多元素=多特征(各底座相对强度求平均)。"""
    team = defaultdict(lambda: defaultdict(list))  # team -> base -> [(id, 产出, 被产出)]
    base_avg = {}
    for base in bases:
        sk, ck = f"home_{base}", f"away_{base}"
        tot = cnt = 0.0
        for g in matches:
            team[g["home"]][base].append((g["id"], g[sk], g[ck]))
            team[g["away"]][base].append((g["id"], g[ck], g[sk]))
            tot += g[sk] + g[ck]; cnt += 2
        base_avg[base] = tot / cnt
    goal_avg = sum(g["home_score"] + g["away_score"] for g in matches) / (2 * len(matches))

    def strength(t, exclude_id):
        atks, dfns = [], []
        for base in bases:
            rows = [(s, c) for mid, s, c in team[t][base] if mid != exclude_id]
            if rows:
                atks.append(sum(s for s, _ in rows) / len(rows) / base_avg[base])
                dfns.append(sum(c for _, c in rows) / len(rows) / base_avg[base])
        a = sum(atks) / len(atks) if atks else 1.0
        d = sum(dfns) / len(dfns) if dfns else 1.0
        return a, d

    n = brier = acc = 0
    for g in matches:
        ha, _ = strength(g["home"], g["id"])
        _, ad = strength(g["away"], g["id"])
        aa, _ = strength(g["away"], g["id"])
        _, hd = strength(g["home"], g["id"])
        lh = max(0.2, min(ha * ad * goal_avg, 5.0))
        la = max(0.2, min(aa * hd * goal_avg, 5.0))
        pw, pd, pl = poisson_wdl(lh, la)
        P = {"W": pw, "D": pd, "L": pl}
        r = "W" if g["home_score"] > g["away_score"] else ("D" if g["home_score"] == g["away_score"] else "L")
        brier += sum((P[k] - (1.0 if k == r else 0)) ** 2 for k in "WDL")
        acc += max(P, key=P.get) == r
        n += 1
    return acc / n, brier / n, n


def run():
    data = load()
    print("=" * 60)
    print("  λ 底座对决: 哪个输入预测胜平负最准 (leave-one-out)")
    print("=" * 60)
    for tour in sorted(data):
        ms = data[tour]
        print(f"\n{tour}世界杯 ({len(ms)}场):")
        print(f"  {'底座':<22} {'方向准确率':>8} {'Brier':>9}")
        print("  " + "-" * 42)
        for keys, name in RUNS:
            acc, brier, n = evaluate(ms, keys)
            print(f"  {name:<20} {acc:>8.0%} {brier:>10.4f}")
    print("\n" + "=" * 60)
    print("  看点: xG 是否跨两届都 ≤ 进球的 Brier (更准/更稳)")
    print("=" * 60)


if __name__ == "__main__":
    run()
