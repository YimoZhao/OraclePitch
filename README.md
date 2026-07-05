# OraclePitch

> **English** · [中文](README.zh-CN.md)

> A betting-analytics system for the 2026 FIFA World Cup. Dixon-Coles Poisson model + fractional Kelly + hedge / strategy board.
> Built for **learning and research**.

> ⚠️ **Disclaimer**: The lottery is a negative-sum game, **structurally negative expected value (-EV)**. This project's goal is to build an effective prediction model and make high-win-rate decisions + hedge strategies across certainty, payout and win-rate. **Not a profit tool**; it gives no betting advice, for entertainment and research only.

## What is this

OraclePitch is a **betting-modeling and decision tool** for the 2026 World Cup, built entirely on mathematics and statistics — not on news, personal match-watching intuition, or an LLM's gut feel — interacting with humans and models to aid analysis and decisions. At its core is a bivariate **[Dixon-Coles](https://doi.org/10.1111/1467-9876.00065) Poisson** attack/defense model (24-month time decay, log-scaled opponent-strength correction, Bayesian shrinkage toward a FIFA-rank prior), **backtest-tuned**, with a **hedge strategy layer** on top; engineered end to end: data collection → attack/defense modeling → probability prediction → single/hedge/lottery **strategy board** → bookkeeping backtests.

**What it gives you**: for every match, a rigorous probability read, turned into a **strategy board** — single / hedge / lottery, each with win-rate, payout, certainty, EV and risk laid out plainly, so you swap "going with your gut" for "deciding with the numbers in front of you". It doesn't promise to make you money — the honest finding is that reading "who's stronger" isn't hard yet doesn't beat the market (odds already price it in, and the house takes its cut); the real lever on your risk and return is the **strategy-layer hedge**. Full framework in **[OraclePitch.md](OraclePitch.md)**.

### Prediction scorecard (rolling, no look-ahead)

Compared against [36Kr's roundup of AI-model scorecards](https://36kr.com/p/3872505258916739):

- **Round-of-32 advancers 27/32** — tied 3rd with DeepSeek, only 2 behind #1 Tencent Hunyuan.
- **18 knockout matches 15/18** — the 3 misses are **all penalty-shootout draws**; decided-game accuracy is **15/15 = 100%**. The gap is almost entirely **draws**: Poisson's argmax never picks a draw (draws are every prediction model's shared weakness — per the same scorecard, even the top AIs hit only 11 of the group stage's 20 draws) — addressed with an **xG luck-adjustment layer**.

## Install

Requires Python ≥ 3.12, using [uv](https://github.com/astral-sh/uv):

```bash
git clone <this-repo> && cd OraclePitch
uv sync && source .venv/bin/activate
uv run playwright install chromium     # needed to scrape lottery odds (headful browser)
```

## Usage

```bash
# Daily strategy board (main entry)
python pitch/kickoff.py              # today: per match, single/hedge/lottery each with win/payout/certainty/EV/risk
python pitch/kickoff.py 07-05        # a specific match day
python pitch/kickoff.py --all        # all on-sale days
python pitch/kickoff.py --no-fetch   # replay the last fetched odds from cache (offline/debug)

# Backtests / research (rolling, no look-ahead; artifacts -> crucible/test_output/)
python crucible/backtest_model.py    # model backtest: all / group stage / knockout + why each miss
python crucible/predict_knockout.py  # group stage -> Round-of-32 advancer prediction
python crucible/backtest_betting.py  # full betting backtest (AI decisions: single/hedge/lottery + P&L)
python crucible/xg_study.py          # xG study (conclusion = keep it out of the model)
python crucible/function_check.py    # full functional test (is the code correct)

# Refresh data
python oracle/scout/fetch_fotmob.py  # 2026 WC xG (luck-detector data source)
```
> Run every command from the **repository root**.

## Documentation

- **[OraclePitch.md](OraclePitch.md)** — full framework: model/strategy internals, features, research findings, key parameters, glossary, TODO
- Module detail: [oracle](oracle/README.md) · [pitch](pitch/README.md) · [crucible](crucible/README.md)

## License & data

Code is MIT licensed, see [LICENSE](LICENSE). **This project uploads and distributes no data** — the repo is code only; results/odds/xG data are gitignored, run the fetch scripts to regenerate them after cloning (see [data/README.md](data/README.md)).

Data sources: [martj42/international_results](https://github.com/martj42/international_results) (international results) · [StatsBomb Open Data](https://github.com/statsbomb/open-data) (2018/2022 xG) · FotMob (2026 xG) · China Sports Lottery sporttery.cn (odds). The fetch scripts are for personal research; users must comply with each source's Terms of Service.
