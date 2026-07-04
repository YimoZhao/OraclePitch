"""
backtest_daily.py — 实战策略滚动回测 (供每日实时复盘)
=========================================================
用「目前为止抓到的全部体彩终盘赔率(直接盘+让球盘) + 真实比分」滚动回测,
每天抓完新数据直接重跑, 看策略到此为止的真实表现。

严格无未来函数 (no look-ahead):
  每场只用 match_date 之前的历史比赛重算攻防模型, H2H 也只看开赛前历史。

策略 = 对冲思维 + 三核心 + 分数凯利 (见 hedge_strategy.py):
  胜率 / 盈亏比 / 确定性 决定单注 or 对冲 or 不投; 凯利定下注额;
  让球盘只是工具, 用来把"缝"压到低概率结果。

关注指标: 净盈亏 / 最终结余 / ROI / 最大回撤 / 最大连续失败次数。

用法: python backtest_daily.py
输出: 控制台 + test_output/backtest_daily.txt + .json
"""

import csv, os, sys, json, time, subprocess
from datetime import datetime
from collections import defaultdict

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from oracle.core.goal_miner import load_matches, builtin_ranks, cn
from oracle.core.mundial_prophet import (
    StrengthCalculator, PoissonPredictor,
    h2h_adjustment, TeamStrength, brier_score,
)
from oracle.strategy.hedge_strategy import decide, result_for_handicap

# ── 配置 ────────────────────────────────────────────────────
CSLC_CSV = "data/cslc_history.csv"
RESULTS_CSV = "data/results.csv"
OUT = "test_output"
INIT_CAPITAL = 5000.0

CN = {"W": "胜", "D": "平", "L": "负"}
HCN = {"W": "让胜", "D": "让平", "L": "让负"}
os.makedirs(OUT, exist_ok=True)


# ── 数据刷新: 写死进回测, 过期自动增量重抓 ──────────────────
def ensure_fresh_cslc(max_age_hours=3.0):
    """回测前确保体彩历史赔率新鲜。超过 max_age_hours 就跑抓取脚本增量更新。
    传 --no-refresh 跳过 (快速迭代用)。"""
    if "--no-refresh" in sys.argv:
        print("[数据] --no-refresh, 跳过抓取")
        return
    if os.path.exists(CSLC_CSV):
        age_h = (time.time() - os.path.getmtime(CSLC_CSV)) / 3600
        if age_h < max_age_hours:
            print(f"[数据] 体彩赔率 {age_h:.1f}h 前更新, 无需重抓")
            return
    print("[数据] 体彩赔率过期, 运行 fetch_cslc_history.py 增量抓取...")
    try:
        subprocess.run([sys.executable, "oracle/io/fetch_cslc_history.py"],
                       check=True, cwd=os.path.dirname(os.path.abspath(__file__)))
    except Exception as e:
        print(f"[数据] 抓取失败({e}), 用现有数据继续")


# ── 数据: 每场终盘直接盘 + 让球盘 + 真实比分 ────────────────
def load_cslc_closing(path=CSLC_CSV):
    rows = list(csv.DictReader(open(path, encoding="utf-8")))
    spf = defaultdict(list)
    hspf = defaultdict(list)  # key=(match, handicap)
    for r in rows:
        key = (r["matchDate"], r["homeTeam"], r["awayTeam"])
        if r["type"] == "spf":
            spf[key].append(r)
        elif r["type"] == "hspf":
            hspf[(key, int(r["handicap"]))].append(r)

    games = []
    for key, rlist in spf.items():
        last = sorted(rlist, key=lambda x: x["timestamp"])[-1]
        score = last["score"]
        if ":" not in score:
            continue
        hs, as_ = int(score.split(":")[0]), int(score.split(":")[1])
        result = "W" if hs > as_ else ("D" if hs == as_ else "L")

        # 该场所有让球线 (各取终盘)
        hspf_lines = []
        for (k2, hc), hrl in hspf.items():
            if k2 != key:
                continue
            hlast = sorted(hrl, key=lambda x: x["timestamp"])[-1]
            hspf_lines.append((hc, {"W": float(hlast["H"]),
                                    "D": float(hlast["D"]),
                                    "L": float(hlast["A"])}))

        games.append({
            "date": key[0], "home": key[1], "away": key[2],
            "score": score, "home_score": hs, "away_score": as_, "result": result,
            "spf": {"W": float(last["H"]), "D": float(last["D"]), "L": float(last["A"])},
            "hspf_lines": hspf_lines,
        })
    games.sort(key=lambda g: (g["date"], g["home"]))
    return games


# ── 单场: 无未来函数地算模型预测 ────────────────────────────
def rolling_predict(all_matches, ranks, pred_engine, home, away, match_date):
    past = [m for m in all_matches if m.match_date < match_date]  # 严禁偷看
    calc = StrengthCalculator(past, ranks, ref_date=match_date)
    hs = calc.compute(home)
    aws = calc.compute(away)
    hm, am, _ = h2h_adjustment(home, away, past)  # H2H 也只看开赛前
    if hm != 1.0 or am != 1.0:
        hs = TeamStrength(home, hs.attack * hm, hs.defense, hs.sample_weight)
        aws = TeamStrength(away, aws.attack * am, aws.defense, aws.sample_weight)
    pred = pred_engine.predict(hs, aws, neutral=True)
    return pred, min(hs.sample_weight, aws.sample_weight)


# ── 单场: 按决策结算盈亏 ────────────────────────────────────
def settle(dec, g):
    """返回 (stake, pnl, 说明)。stake=0 表示未投注。"""
    if dec.action == "skip":
        return 0.0, 0.0, "不投"

    if dec.action == "single":
        o = dec.odds_single
        pnl = dec.total * (o - 1) if dec.choice == g["result"] else -dec.total
        return dec.total, pnl, f"单{CN[dec.choice]}"

    # hedge: 用让球后实际结果判定主/保/缝
    res_hc = result_for_handicap(g["home_score"], g["away_score"], dec.handicap)
    if res_hc == dec.main:
        pnl = dec.main_amt * dec.odds_main - dec.total
    elif res_hc == dec.insure:
        pnl = dec.insure_amt * dec.odds_insure - dec.total
    else:  # 缝命中, 全亏
        pnl = -dec.total
    tag = HCN if dec.handicap != 0 else CN
    return dec.total, pnl, f"{tag[dec.main]}+{tag[dec.insure]}"


# ── 主回测 ──────────────────────────────────────────────────
def run():
    ensure_fresh_cslc()   # 写死: 回测前自动刷新体彩数据
    all_matches = load_matches(RESULTS_CSV)
    ranks = builtin_ranks()
    pred_engine = PoissonPredictor()
    games = load_cslc_closing()

    out_path = os.path.join(OUT, "backtest_daily.txt")
    f = open(out_path, "w", encoding="utf-8")

    def w(line=""):
        print(line)
        f.write(line + "\n")

    w("=" * 116)
    w("  OraclePitch 实战策略滚动回测 (无未来函数 | 对冲思维 + 三核心 + 分数凯利)")
    w(f"  {len(games)}场 | 初始 {INIT_CAPITAL:.0f}元 | 数据: {CSLC_CSV} 直接盘+让球盘终盘")
    w("=" * 116)
    w()
    w(f'{"#":>2} {"日期":<11} {"对阵":<16} {"分":>5} {"模型":>10} '
      f'{"下注":<12} {"额":>5} {"盈亏":>7} {"结余":>7} {"连败":>3}  {"依据":<38}')
    w("-" * 116)

    cap = peak = INIT_CAPITAL
    max_dd = 0.0
    cur_streak = max_streak = 0
    bets = wins = 0
    total_bs = correct = 0
    log = []

    for idx, g in enumerate(games):
        home, away, result = g["home"], g["away"], g["result"]
        match_date = datetime.strptime(g["date"], "%Y-%m-%d").date()

        pred, sw = rolling_predict(all_matches, ranks, pred_engine, home, away, match_date)
        mp = pred.probs()

        total_bs += brier_score(mp, result)
        model_pick = max(mp, key=mp.get)
        if model_pick == result:
            correct += 1

        dec = decide(pred, g["spf"], g["hspf_lines"], sw, cap)
        stake, pnl, mode = settle(dec, g)

        if stake > 0:
            bets += 1
            if pnl > 0:
                wins += 1; cur_streak = 0
            elif pnl < 0:
                cur_streak += 1; max_streak = max(max_streak, cur_streak)
            else:
                cur_streak = 0
        cap += pnl
        peak = max(peak, cap)
        max_dd = max(max_dd, (peak - cap) / peak)

        hit = "✓" if model_pick == result else "✗"
        label = f"{cn(home)}vs{cn(away)}"[:14]
        model_s = f"{CN[model_pick]}{mp[model_pick]:.0%}({hit})"
        streak_s = str(cur_streak) if (stake > 0 and pnl < 0) else ""
        w(f'{idx+1:>2} {g["date"]}  {label:<14} {g["score"]:>5} {model_s:>11} '
          f'{mode:<12} {stake:>5.0f} {pnl:>+7.0f} {cap:>7.0f} {streak_s:>3}  {dec.basis:<38}')

        log.append({
            "date": g["date"], "home": home, "away": away, "score": g["score"],
            "result": result, "model_pick": model_pick, "model_conf": mp[model_pick],
            "sample_weight": round(sw, 1), "action": dec.action, "mode": mode,
            "basis": dec.basis, "stake": stake, "pnl": round(pnl, 1),
            "balance": round(cap, 1), "brier": round(brier_score(mp, result), 4),
        })

    # ── 汇总 ────────────────────────────────────────────────
    n = len(games)
    pnl_total = cap - INIT_CAPITAL
    draws = [l for l in log if l["result"] == "D"]
    hedged = [l for l in log if l["action"] == "hedge"]
    singles = [l for l in log if l["action"] == "single"]

    w()
    w("=" * 116)
    w("  汇总")
    w("=" * 116)
    w(f"\n  总场次 {n} | 方向准确率 {correct}/{n}={correct/n:.0%} | Brier {total_bs/n:.4f}"
      f" ({'优于随机' if total_bs/n < 0.33 else '劣于随机'})")
    w(f"  平局场次 {len(draws)}/{n} = {len(draws)/n:.0%}")
    w()
    w(f"  投注场次:        {bets} 场  (对冲{len(hedged)} / 单注{len(singles)} / 不投{n-bets})")
    if bets:
        w(f"  命中场次:        {wins} 场 ({wins/bets:.0%})")
    w(f"  净盈亏:          {pnl_total:+.0f} 元")
    w(f"  最终结余:        {cap:.0f} 元")
    w(f"  总ROI:           {pnl_total/INIT_CAPITAL:+.1%}")
    w(f"  ★ 最大回撤:      {max_dd:.1%}")
    w(f"  ★ 最大连续失败:  {max_streak} 次")
    w()
    w(f"  对冲 {len(hedged)}场 盈亏{sum(l['pnl'] for l in hedged):+.0f}元"
      f" | 单注 {len(singles)}场 盈亏{sum(l['pnl'] for l in singles):+.0f}元")
    w()
    w("=" * 116)
    f.close()

    with open(os.path.join(OUT, "backtest_daily.json"), "w", encoding="utf-8") as jf:
        json.dump({
            "summary": {
                "n": n, "accuracy": correct / n, "brier": total_bs / n,
                "draws": len(draws), "bets": bets, "wins": wins,
                "pnl": pnl_total, "final": cap, "roi": pnl_total / INIT_CAPITAL,
                "max_drawdown": max_dd, "max_consecutive_losses": max_streak,
                "hedge_count": len(hedged), "single_count": len(singles),
            },
            "matches": log,
        }, jf, ensure_ascii=False, indent=2)

    print(f"\n结果已保存: {out_path}")


if __name__ == "__main__":
    run()
