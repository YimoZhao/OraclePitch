"""
daily_bet.py — 每日实战下注流水线 (写死: 数据 → 模型 → 凯利 → 对冲)
==================================================================
一条命令跑完, 给定数据结果唯一。与 backtest_daily 共用同一个 hedge_strategy.decide,
保证"今天怎么下注"和"历史回测"逻辑完全一致, 不会每次手动跑结果都不一样。

固定流程 (写死, 不手动):
  [1] 更新国际比赛数据 results.csv      —— 攻防模型输入
  [2] 抓今日体彩开售赔率 (直接盘+让球盘)
  [3] 逐场 无未来函数算攻防模型 → 三核心+凯利+对冲 → 输出下注建议

用法:
  python daily_bet.py             正常跑 (抓最新数据)
  python daily_bet.py --no-fetch  跳过抓取, 用本地最近一次结果调试
"""

import sys, os, urllib.request
from datetime import date

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # 仓库根目录进 import 路径
from oracle.core.goal_miner import load_matches, builtin_ranks, cn, norm, TEAM_CN
from oracle.core.mundial_prophet import (
    StrengthCalculator, PoissonPredictor, h2h_adjustment, TeamStrength,
)
from oracle.strategy.hedge_strategy import decide, STAKE_TIERS
from oracle.strategy.xg_luck import luck_note

# --big: 去掉 300 帽, 确定性高时放大下注 (默认档位上限6%=300; big档位上限12%=600)
BIG_TIERS = ((0.85, 0.12), (0.70, 0.08), (0.50, 0.04))

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))  # 仓库根(pitch 的上一级)
RESULTS_CSV = os.path.join(ROOT, "data", "results.csv")
RESULTS_URL = "https://raw.githubusercontent.com/martj42/international_results/master/results.csv"
INIT_CAPITAL = 5000.0

CN = {"W": "胜", "D": "平", "L": "负"}
HCN = {"W": "让胜", "D": "让平", "L": "让负"}
CN_TO_EN = {v: k for k, v in TEAM_CN.items()}


def resolve(name: str) -> str:
    name = name.strip()
    return CN_TO_EN.get(name, norm(name))


# ── [1] 数据 ────────────────────────────────────────────────
def update_results():
    print("[1/3] 更新国际比赛数据 results.csv ...")
    try:
        urllib.request.urlretrieve(RESULTS_URL, RESULTS_CSV)
        n = len(load_matches(RESULTS_CSV))
        print(f"      完成: {n} 场")
    except Exception as e:
        print(f"      失败({e}), 用本地缓存继续")


# ── [2] 今日体彩开售赔率 ────────────────────────────────────
def fetch_today():
    print("[2/3] 抓今日体彩开售赔率 (fetch_cslc) ...")
    from oracle.io.fetch_cslc import fetch
    rows = fetch()
    games = []
    for r in rows:
        if not r.get("H"):
            continue
        spf = {"W": float(r["H"]), "D": float(r["D"]), "L": float(r["A"])}
        hspf = []
        if r.get("HH") and r.get("HD") and r.get("HA"):
            try:
                hspf = [(int(r["handicap"]),
                         {"W": float(r["HH"]), "D": float(r["HD"]), "L": float(r["HA"])})]
            except (ValueError, TypeError):
                pass
        games.append({
            "no": r.get("matchNo", ""), "date": r.get("matchDate", ""),
            "home_cn": r["homeTeam_cn"], "away_cn": r["awayTeam_cn"],
            "home": resolve(r["homeTeam"]), "away": resolve(r["awayTeam"]),
            "spf": spf, "hspf": hspf,
        })
    print(f"      今日 {len(games)} 场世界杯")
    return games


# ── [3] 逐场决策输出 ────────────────────────────────────────
def show(g, dec, mp, sw):
    B = "═" * 56
    print(f"\n╔{B}╗")
    print(f"  [{g['no']}] {g['home_cn']} vs {g['away_cn']}  (样本{sw:.0f})")
    print(f"  模型: 胜{mp['W']:.0%} 平{mp['D']:.0%} 负{mp['L']:.0%}"
          f"  | 直接盘 {g['spf']['W']:.2f}/{g['spf']['D']:.2f}/{g['spf']['L']:.2f}", end="")
    if g["hspf"]:
        hc, ho = g["hspf"][0]
        print(f"  | 让{hc:+d} {ho['W']:.2f}/{ho['D']:.2f}/{ho['L']:.2f}")
    else:
        print()
    note = luck_note(g["home"], g["away"])
    if note:
        print(note)
    print(f"╟{'─'*56}╢")

    if dec.action == "skip":
        print(f"  ✗ 不投   {dec.basis}")
        print(f"╚{B}╝")
        return

    if dec.action == "single":
        print(f"  ★ 单注「{CN[dec.choice]}」 {dec.total:.0f}元 @{dec.odds_single:.2f}")
        print(f"    {dec.basis}")
        print(f"╚{B}╝")
        return

    # hedge
    tag = HCN if dec.handicap != 0 else CN
    total = dec.total
    p_main = dec.main_amt * dec.odds_main - total
    p_ins = dec.insure_amt * dec.odds_insure - total
    line = f"让{dec.handicap:+d}盘" if dec.handicap != 0 else "直接盘"
    print(f"  ★ 对冲({line})  总投 {total:.0f}元")
    print(f"    主注 {tag[dec.main]} {dec.main_amt:.0f}元 @{dec.odds_main:.2f}"
          f"   +   保险 {tag[dec.insure]} {dec.insure_amt:.0f}元 @{dec.odds_insure:.2f}")
    print(f"    主注中→{p_main:+.0f}  保险中→{p_ins:+.0f}  缝({tag[dec.gap]})中→{-total:+.0f}")
    print(f"    {dec.basis}")
    print(f"╚{B}╝")


def run():
    if "--no-fetch" not in sys.argv:
        update_results()
    matches = load_matches(RESULTS_CSV)
    ranks = builtin_ranks()
    pred_engine = PoissonPredictor()
    calc = StrengthCalculator(matches, ranks, ref_date=date.today())

    games = [] if "--no-fetch" in sys.argv else fetch_today()
    if not games:
        print("[3/3] 今日无开售世界杯比赛 (或 --no-fetch)")
        return

    # 体彩按比赛日期(北京时间)挂牌, 一次开售跨多日。按日期分组, 默认只跑最近一天。
    from collections import defaultdict
    by_date = defaultdict(list)
    for g in games:
        by_date[g["date"]].append(g)
    dates = sorted(by_date)
    date_args = [a for a in sys.argv[1:] if not a.startswith("--")]
    if "--all" in sys.argv:
        target_dates = dates
    elif date_args:
        target_dates = [d for d in dates if d in date_args]
    else:
        target_dates = dates[:1]  # 默认最近一个比赛日 = 今天

    print(f"[3/3] 模型 → 凯利 → 对冲")
    print(f"      开售日期: {', '.join(f'{d}({len(by_date[d])}场)' for d in dates)}")
    print(f"      本次分析: {', '.join(target_dates)}  (改日期: python daily_bet.py 06-27 | 全部: --all)")

    tiers = BIG_TIERS if "--big" in sys.argv else STAKE_TIERS
    if "--big" in sys.argv:
        print(f"      仓位: --big 无300帽 (确定性档位上限12%=600元)")
    cap = INIT_CAPITAL
    games = [g for d in target_dates for g in by_date[d]]
    for g in games:
        hs = calc.compute(g["home"])
        aws = calc.compute(g["away"])
        hm, am, _ = h2h_adjustment(g["home"], g["away"], matches)
        if hm != 1.0 or am != 1.0:
            hs = TeamStrength(g["home"], hs.attack * hm, hs.defense, hs.sample_weight)
            aws = TeamStrength(g["away"], aws.attack * am, aws.defense, aws.sample_weight)
        pred = pred_engine.predict(hs, aws, neutral=True)
        sw = min(hs.sample_weight, aws.sample_weight)
        dec = decide(pred, g["spf"], g["hspf"], sw, cap, tiers)
        show(g, dec, pred.probs(), sw)

    print(f"\n  资金基准: {cap:.0f}元 | 注: 实际下注前人工确认伤停/默契球/轮换/天气")


if __name__ == "__main__":
    run()
