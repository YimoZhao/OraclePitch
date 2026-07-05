# oracle — backend engine (scout / model / strategy)

> **English** · [中文](README.zh-CN.md)

The backend, in three sub-layers: **scout** collects data → **model** turns it into match probabilities → **strategy** turns probabilities + odds into betting options. The frontend (`pitch/`) and the backtests (`crucible/`) both call into here.

---

## model — probability model layer

Turns historical national-team matches → each team's attack/defense strength → a match's **win/draw/loss and handicap probabilities**. It only answers "who's stronger and how likely each outcome is" — it never touches betting.

- `goal_miner.py` — data loading: read results.csv, team-name normalization (`norm`/`TEAM_ALIAS`), built-in 48-team FIFA ranks (`builtin_ranks`), CN/EN names (`TEAM_CN`).
- `mundial_prophet.py` — **the model**: attack/defense strength, Dixon-Coles Poisson, handicap probabilities, H2H adjustment.

**Method**: strength (`StrengthCalculator`) uses the last 24 months of non-friendly matches — time decay, log-scaled opponent-strength correction, Bayesian shrinkage toward a FIFA-rank prior. λ = attack × defense × `WC_AVG(1.30)` × home factor; `ρ=-0.13` corrects low-score draws; home tiers host 1.10 / geo-adjacent 1.05 / neutral 1.00. Single entry point `predict_match` (strength → H2H → prediction) is shared by the frontend and the backtests.

**Findings**: it's a small-data regime (15-25 matches/team), so a 2-parameter Poisson is right and complex models overfit. Tuning (shrinkage, ρ sharpening, temperature) helps in-sample and hurts out-of-sample — the defaults are the sweep-validated optimum. An automatic Poisson ≈ the market and earns no edge; alpha can only come from human judgment the model can't see.

---

## strategy — strategy layer

Takes the model's probabilities + lottery odds and lays out **betting strategies** — single, hedge, lottery — each with five metrics (win-rate / payout / certainty / EV / risk) for AI + human to choose from. It only lays out the facts and the true EV; it never decides for you.

- `stadia_sphinx.py` — **primitives**: value detection, fractional Kelly, Pinnacle deviation check, three-dimension view, stake rounding.
- `hedge_strategy.py` — **the brain**: hedging (gap selection / feasibility / lean allocation) + strategy board (`evaluate_strategies`) + backtest `decide` + lottery `parlay_profile`.
- `mirage.py` — **xG luck layer**: luck detector (`luck_note`) + advisory luck-adjusted output (`luck_adjust`).

**Key math**: fractional Kelly = full Kelly × 1/3 × sample discount (full Kelly over-bets small samples). Hedge: gap = least-likely outcome, cover the other two; feasibility `1/o_A+1/o_B<1`; true break-even `guaranteed rate > gap/(1-gap)`. The strategy board shows the true EV with no mechanical filter.

**Findings**: hedge thinking is the only possible alpha (from what the model can't see — injuries/rotation/motivation); most hedges don't clear `gap/(1-gap)` so betting stays -EV. Three uses of xG: as a model input = noise (disproven); as a luck detector = useful; as an advisory luck-adjusted output layer = low-frequency, harmless, directionally right. Stake size ∝ agreement among model / market / xG.

---

## scout — data collection layer

Fetches/downloads external data. All collection lives here (not scattered elsewhere just because some data is "for research").

| File | What it does | Data lands in |
|---|---|---|
| `fetch_results.py` | Download national-team results (martj42) | `data/results.csv` |
| `fetch_cslc.py` | Scrape **today's** on-sale lottery odds (headful browser) | in-memory → kickoff |
| `fetch_cslc_history.py` | Scrape **historical** lottery odds + scores (backtests) | `data/cslc_history.csv` |
| `fetch_fotmob.py` | Scrape FotMob real xG (2026) | `data/wc2026_fotmob.csv` |
| `fetch_statsbomb.py` | Scrape StatsBomb 2018/2022 WC xG (research) | `crucible/data/statsbomb_wc.csv` |
| `cslc_names.py` | Lottery CN→EN team-name mapping (shared) | — |
| `lotto_nexus.py` | Betting-record API (bookkeeping) | `records/bets.csv` |

**Notes**: every scraped csv is gitignored — after cloning, run the fetch scripts to regenerate it (see [data/README.md](../data/README.md)). The two xG sources split by era: FotMob = 2026 (production `data/`), StatsBomb = 2018/2022 (research `crucible/data/`). The real `bets.csv` is private and gitignored — see `records/bets.example.csv` for the format.
