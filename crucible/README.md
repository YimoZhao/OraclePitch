# crucible — the forge

> **English** · [中文](README.zh-CN.md)

> Where the model is tempered in the fire of historical data. All **research experiments, backtests, and hypothesis checks** and their data live here, separate from `oracle/` (production code). **Production holds only what's been validated; crucible holds what's being / has been tried.**

## Run convention
Run every script from the **repo root** (`python crucible/xxx.py`); each script already adds the root to its import path. Data is read from `data/` (production) and `crucible/data/` (research-only, e.g. StatsBomb).

## Contents
```
crucible/
├── ablation.py         Q1 ablation — how much are Bayesian shrinkage / opponent correction worth
├── wc_weight.py        Direction 1: extra weight for WC finals matches (sweep)
├── xg_study.py         Direction 2 xG: base bake-off + 3-tournament pooled cap sweep (one file, two modes)
├── backtest_model.py   rolling model W/D/L backtest: all / group / knockout + missed matches & why  → prediction_report.txt
├── predict_knockout.py group stage → Round-of-32 advancer prediction (rolling)  → knockout_r32.txt
├── backtest_betting.py full betting backtest, AI decisions (single/hedge/lottery) + per-bet P&L  → betting_backtest.txt
├── backtest_daily.py   odds-driven mechanical hedge/single rolling backtest (decide policy, ROI/drawdown)  → backtest_daily.txt
├── function_check.py   full functional test — is the code "correct" (vs backtests testing if the model is "good")  → test_report.json
├── test_output/        artifacts of all the scripts above (gitignored)
└── data/
    └── statsbomb_wc.csv  2018/2022 WC per-team xG/shots/SoT (128 matches, research-only)
```

> **Backtest vs test**: backtests (backtest_*/ablation/xg_*) ask whether the model/strategy is **good**, and output research findings; `function_check.py` asks whether the code is **correct**, and outputs pass/fail. Both go through the forge, for different purposes.

## Findings (already run)

- **xG base bake-off (xg_study.py bakeoff)**: in a pure-WC model shots ≈ xG > goals (small-sample goals are noisy, xG denoises) — but that's only "single-tournament" good.
- **Q1 ablation (ablation.py)**: **Bayesian shrinkage = load-bearing wall** (removing it: Brier +0.067, decisive hits 83%→70%); **opponent correction is suspect** (removing it barely moves Brier, direction hits even rise) — to be re-checked on the minnow-heavy qualifier sample.
- **Direction 1 WC over-weight (wc_weight.py)**: a weak monotone positive effect, optimum ≈3x (Brier -0.002), 10x overfits. A small lever.
- **Direction 2 xG (xg_study.py pooled)**: **overlaying xG into the 24-month model does not help and does not generalize** — full replacement monotonically worse; the "targeted de-luck" cap looked optimal at ≈1.5 for 2026 alone, but **pooled across three tournaments the optimal cap is unstable** (2018 wants goals, 2022 wants pure xG, 2026 wants cap 1.5, they cancel out — all noise). **Conclusion: xG stays out of the production model.** But xG as a per-match **luck detector** is useful → shipped as `oracle/strategy/mirage.py` (doesn't touch the model; flags teams whose results are inflated by finishing luck).

- **Third use of xG = an advisory "luck-adjusted output layer" (mirage.luck_adjust, 2026-07-05)**: not a model input, doesn't change bet sizing; it just shades the model's W/D/L — a lucky favourite's win prob down, into the draw — **as a judgment cue for a human**. Full rolling backtest (90 matches, no look-ahead): direction 62%→63% (knockout 83%→89%), Brier roughly flat, only 1 of 90 picks flipped (Netherlands→draw, correctly, no wrong flips). **Low-frequency, harmless, directionally right** — wired into the kickoff board as an advisory line by default. It proves: the same xG signal is noise as a model input, but correct as an advisory output layer.

**Methodological takeaway**: disproving one use (xG as a model base) and finding two correct uses (luck detector + output-layer luck adjustment) is worth more than shipping xG blindly. That's the value of crucible.
