# OraclePitch — framework doc (models / strategies / features / research / TODO)

> **English** · [中文](OraclePitch.zh-CN.md)

> The deep dive. For a quick start see [README.md](README.md); for a specific module see its own README; here we cover the **overall framework, the model/strategy internals, the research findings, and what's not done yet**.

## Positioning

OraclePitch is a 2026 World Cup betting prediction-and-decision system built entirely on mathematics and statistics, engineered end to end: data collection → attack/defense modeling → probability prediction → single/hedge/lottery **strategy board** → bookkeeping backtests.

Sports betting is a negative-sum game and structurally -EV, so the system is not built to profit; reading "who's stronger" isn't hard yet doesn't beat the market (odds already price it in, the house takes its cut), and the real lever on risk and return is the **strategy-layer hedge**. Bets only on win/draw/loss and handicap lines, for learning and research only.

---

## Architecture (three layers)

```
 collect(scout)      model(model)             decide(strategy)          use(pitch)
──────────────   ──────────────────    ───────────────────────    ──────────────
results.csv   →  StrengthCalculator →  board: single/hedge/lottery →  kickoff daily
(intl results)   (24-mo atk/def +       each with win/payout/          board output
lottery odds  →   opponent corr +       certainty/EV/risk (true EV) →  records/bets.csv
(cslc)            Bayesian shrink)      hedge: gap/feasibility/lean     (bookkeeping)
FotMob xG    →    → Poisson +           allocation                  →  backtests
(luck)            Dixon-Coles →         xG: luck detect + luck-adj      (crucible)
```

- **`oracle/`** — backend engine: `scout` (collect) + `model` (model) + `strategy` (strategy). See [oracle/README.md](oracle/README.md).
- **`pitch/`** — frontend: `kickoff.py` the daily strategy board ([pitch/README](pitch/README.md)).
- **`crucible/`** — the forge: backtests / hypothesis checks + the full functional test ([crucible/README](crucible/README.md)).

---

## Model layer (oracle/model) — detail in [oracle/README.md](oracle/README.md)

**Dixon-Coles bivariate Poisson.** Each team's attack/defense strength comes from the last 24 months of non-friendly matches: time decay, log-scaled opponent-strength correction, and Bayesian shrinkage toward a FIFA-rank prior (guards small samples). λ = attack × defense × `WC_AVG(1.30)` × home factor, ρ=-0.13 corrects low-score draws. Single entry point `predict_match` (strength→H2H→prediction), shared by the frontend and the backtests.

**Core formulas**
```
Poisson:      P(X=k) = e^(-λ)·λ^k / k!
prediction:   WC_AVG_PER_TEAM = 1.30   (measured, 4 WCs 2010-2022, 276 matches)
opponent:     rf = log(avg_rank+1) / log(opp_rank+1)   (log-scale to damp extremes)
home tiers:   host 1.10 / geo-adjacent 1.05 / neutral 1.00
Dixon-Coles:  ρ = -0.13
time decay:   6mo 1.0 / 12mo 0.7 / 24mo 0.4
Brier:        BS = (1/N)·Σ(P-outcome)²   0=perfect 0.33=random
```

---

## Strategy layer (oracle/strategy) — detail in [oracle/README.md](oracle/README.md)

Three things: **betting primitives** (value detection, fractional Kelly = full Kelly × 1/3 × sample discount, Pinnacle deviation check), **hedge + strategy board**, and the **xG luck layer**.

The **strategy board** is the core output: per match it lays out "single / hedge / lottery", each with **five metrics** — win-rate, payout, certainty (model vs market), EV (the true value), risk — **no mechanical filter, no deciding for you**, so AI + human choose. A hedge's true break-even is `guaranteed rate > gap/(1-gap)`.

```
implied prob:  P = 1/odds
frac. Kelly:   f = (odds·P_model - 1)/(odds-1) × 1/3 × sw/(sw+7)
hedge feasible: 1/o_A + 1/o_B < 1
hedge true EV:  +EV iff guaranteed rate > gap/(1-gap)
```

---

## Feature list

- **Daily strategy board** (`pitch/kickoff.py`): single/hedge/lottery + true EV + xG luck flag + luck-adj advisory line.
- **Backtests / research** (`crucible/`, all rolling with no look-ahead, artifacts → `crucible/test_output/`):
  - `backtest_model.py` — model W/D/L backtest: all / group / knockout + missed matches & why
  - `predict_knockout.py` — group stage → Round-of-32 advancer prediction
  - `backtest_betting.py` — full betting backtest with AI decisions (single/hedge/lottery) + per-bet P&L
  - `ablation.py` / `wc_weight.py` / `xg_study.py` — hypothesis checks
  - `function_check.py` — full functional test (is the code correct)

---

## Core research findings (the honest ones)

| Finding | Conclusion |
|---|---|
| The model reads "who's stronger" well | 100% on decided knockout games, 27/32 Round-of-32 |
| But reading who's stronger ≠ making money | the market is just as accurate, odds price it in, mechanical betting earns no edge and pays the vig |
| Hedge break-even is a hard line | `rate > gap/(1-gap)`; at lottery prices most hedges don't clear it → still -EV |
| Tuning Dixon-Coles / sharpening doesn't raise accuracy | in-sample better, out-of-sample worse = overfitting |
| **xG as a model input** | ❌ pooled optimal cap is unstable, noise, kept out of production |
| **xG as a luck detector** | ✅ qualitatively flags teams inflated by finishing luck |
| **xG as an advisory luck-adjusted output layer** | ✅ `luck_adjust` shades a lucky favourite's win into the draw, low-freq/harmless/directionally right, aid not verdict |
| The model's systematic weakness | **draws** — Poisson's argmax is naturally draw-unfriendly, doesn't affect the "who's stronger" read |

**One-line philosophy**: `hedge thinking` is the only possible alpha (from human judgment: injuries/rotation/motivation); Poisson+Kelly are infrastructure, not a profit source. Every decision watches the **agreement among model / market / xG** — bet big only on consensus, go light or hedge on divergence.

---

## Three-factor discipline

| Factor | Strong at | Blind spot |
|---|---|---|
| Model | direction is accurate | margins, doesn't know home altitude/injuries, can't pick draws |
| Market | well calibrated, holds all info | can be pushed by home hype / public bias |
| xG | good for spotting luck | single-source small sample; "luck reverts" itself is unproven |

**Stake size ∝ their agreement.** Divergence itself is the reason to bet small, not a reason to trust one of them.

---

## Key parameters

| Where | Parameter | Default | Basis |
|---|---|---|---|
| mundial_prophet | WC_AVG_PER_TEAM | 1.30 | measured over 4 WCs, 276 matches |
| mundial_prophet | RHO | -0.13 | Dixon-Coles 1997; tuning it doesn't raise accuracy |
| mundial_prophet | shrinkage/prior | sweep-validated optimum | sharpening overfits |
| stadia_sphinx | KELLY_FRACTION | 1/3 | full Kelly over-bets on small samples |
| hedge_strategy | FRICTION (backtest policy) | 5% | loose; the true EV line is gap/(1-gap) |
| mirage | THRESH / luck_adjust k | 1.5 / 0.025 | cumulative \|goals-xG\| threshold / luck-adjust coefficient (low-freq) |

## Glossary

| Term | Meaning |
|---|---|
| gap | the outcome a hedge leaves uncovered (the least-likely one) |
| main / hedge leg | a hedge's two legs (bet more / bet less) |
| breakthrough | the gap hits → both legs lose → the whole ticket loses |
| rate | the guaranteed profit % as long as the gap doesn't hit |
| certainty (cert) | agreement between model prob and the de-vigged market prob |

---

## What's not done (open directions)

Research and engineering directions:
- **Calibration analysis**: bucket by predicted probability and check the hit-rate matches (needs ≥30 settled matches; bad calibration distorts sizing).
- **Uncertainty quantification**: currently point estimates only; add Bootstrap / Bayesian posteriors for confidence intervals, use the pessimistic bound downstream.
- **Tournament weighting**: weight WC-finals history separately from qualifiers to avoid small-sample dilution.
- **Adaptive Dixon-Coles ρ**: currently fixed at -0.13; re-estimate from completed matches each tournament.
- **Look-ahead-free H2H**: add a date filter to the H2H adjustment to close the historical-meeting leak in backtests.
- **Better draw handling**: extend the xG luck-adjustment layer to keep improving Poisson's weak spot on draws.

---

## References

- Maher, M. J. (1982). *Modelling Association Football Scores.* Statistica Neerlandica, 36(3), 109–118. — the foundational Poisson model for football scores, which Dixon-Coles extends.
- Dixon, M. J., & Coles, S. G. (1997). *Modelling Association Football Scores and Inefficiencies in the Football Betting Market.* Journal of the Royal Statistical Society: Series C (Applied Statistics), 46(2), 265–280. [doi:10.1111/1467-9876.00065](https://doi.org/10.1111/1467-9876.00065) — the basis for this project's Poisson low-score correction (ρ) and handicap-line probabilities.
- Kelly, J. L. (1956). *A New Interpretation of Information Rate.* Bell System Technical Journal, 35(4), 917–926. — the Kelly criterion, from which this project's fractional-Kelly staking derives.
- Brier, G. W. (1950). *Verification of Forecasts Expressed in Terms of Probability.* Monthly Weather Review, 78(1), 1–3. — the Brier score used to assess probability calibration.

---

## Risk notes

1. Sports betting is a negative-sum game and structurally -EV — **not a profit tool, and it gives no betting advice**.
2. The model saying "value" ≠ a sure win; always keep human judgment.
3. When the model and the market diverge clearly — backtests suggest the divergence is usually the model being off (the market has priced in the information) — lean cautious (light stake / hedge) rather than doubling down on the model.
4. Gambling carries risk; for learning and research only.
