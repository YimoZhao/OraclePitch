"""
StadiaSphinx — L3 betting primitives
====================================
Reusable pieces consumed by hedge_strategy: value detection, fractional Kelly,
Pinnacle deviation check, three-dimension view, stake rounding.
(The old single-bet DecisionEngine was superseded by hedge_strategy.decide.)
"""

from __future__ import annotations
from dataclasses import dataclass


@dataclass
class OddsInput:
    """
    Lottery odds (manual input).

    v2.2 fix: `handicap` explicitly declares the line type, to avoid mistaking
    handicap odds for a straight W/D/L (this caused a real analysis error once).
    handicap=0   -> straight W/D/L
    handicap=-2  -> home gives 2 (W=win by 3+, D=win by exactly 2, L=rest)
    handicap=+1  -> home receives 1
    """
    w: float   # home win
    d: float   # draw
    l: float   # away win
    handicap: int = 0   # handicap goals, 0=none; non-zero lines must be declared explicitly

    def __post_init__(self):
        if self.handicap != 0:
            print(f"  WARN: this is a handicap {self.handicap:+d} line, not straight W/D/L")

    def implied(self) -> dict[str, float]:
        return {"W": 1 / self.w, "D": 1 / self.d, "L": 1 / self.l}

    def overround(self) -> float:
        p = self.implied()
        return p["W"] + p["D"] + p["L"] - 1.0

    def odds_for(self, c: str) -> float:
        return {"W": self.w, "D": self.d, "L": self.l}[c]

    def label(self) -> str:
        return "straight" if self.handicap == 0 else f"handicap {self.handicap:+d}"


@dataclass
class ValueSignal:
    choice: str
    model_prob: float
    implied_prob: float
    odds: float
    edge: float
    ev: float
    has_value: bool


# ------------------------------------------------------------------
# Value detection
# ------------------------------------------------------------------
def detect_value(model: dict[str, float], odds: OddsInput) -> list[ValueSignal]:
    imp = odds.implied()
    out = []
    for c in ("W", "D", "L"):
        mp, ip, o = model[c], imp[c], odds.odds_for(c)
        ev = mp * o - 1.0
        out.append(ValueSignal(c, mp, ip, o, mp - ip, ev, ev > 0))
    return out


# ------------------------------------------------------------------
# Kelly
# ------------------------------------------------------------------
def kelly_fraction(prob: float, odds: float) -> float:
    """Full-Kelly fraction (optimal only if the probability is exactly right; baseline)."""
    b = odds - 1.0
    return max(0.0, (odds * prob - 1.0) / b) if b > 0 else 0.0


# ------------------------------------------------------------------
# Fractional Kelly (P0: guards against small-sample + full-Kelly over-betting)
# ------------------------------------------------------------------
# Full Kelly is optimal only when the probability estimate is exactly right.
# Our Poisson model uses small samples; backtest Brier 0.5292 (worse than random)
# shows probabilities are often off, so full Kelly over-bets (pure-Kelly backtest
# ROI -49.8%, drawdown 63%). Two shrinkage layers:
#   1. KELLY_FRACTION: fixed discount, general variance/drawdown control
#   2. sample_confidence: extra discount set by the thinner-sampled side of the match;
#      thinner data -> smaller stake; no data (sample=0) -> no bet
KELLY_FRACTION = 1 / 3      # fractional-Kelly coefficient: bet only 1/3 of full Kelly
SAMPLE_SHRINK_K = 7.0       # sample-discount half-life, calibrated on 48-team sample dist (median 10.6)


def sample_confidence(sample_weight: float | None) -> float:
    """
    Sample-confidence discount in [0, 1], sw/(sw+K).
    sample=0 (no valid matches in window, strength is a default guess) -> 0, force no-bet.
    None -> 1.0 (no discount when the caller omits sample size; backward compat).
    """
    if sample_weight is None:
        return 1.0
    if sample_weight <= 0:
        return 0.0
    return sample_weight / (sample_weight + SAMPLE_SHRINK_K)


def fractional_kelly(prob: float, odds: float,
                     sample_weight: float | None = None) -> float:
    """Full Kelly * fraction * sample discount; shared by decision and backtest."""
    return kelly_fraction(prob, odds) * KELLY_FRACTION * sample_confidence(sample_weight)


# ------------------------------------------------------------------
# Pinnacle deviation check
# ------------------------------------------------------------------
def pinnacle_check(model: dict[str, float], pinnacle: dict[str, float],
                   choice: str) -> tuple[float, str]:
    """
    Compare model vs Pinnacle implied probability; return (discount, note).

    Pinnacle's closing line is the world's most efficient odds market; if your
    model deviates too far from it, the model is probably wrong, not the market.

    Three tiers:
      dev < 8%    -> 1.0 normal bet
      dev 8-15%   -> 0.5 half bet, model may be biased
      dev > 15%   -> 0.0 no bet, model untrustworthy
    """
    if not pinnacle:
        return 1.0, ""

    model_p = model.get(choice, 0)
    pin_p = pinnacle.get(choice, 0)
    if pin_p == 0:
        return 1.0, ""

    dev = model_p - pin_p  # positive = model more optimistic than Pinnacle

    if abs(dev) <= 0.08:
        return 1.0, f"Pinnacle deviation {dev:+.1%} (normal)"
    elif abs(dev) <= 0.15:
        return 0.5, f"Pinnacle deviation {dev:+.1%} (half bet)"
    else:
        return 0.0, f"Pinnacle deviation {dev:+.1%} (model untrustworthy, no bet)"


@dataclass
class ThreeDimView:
    """
    Three-dimension evaluation (v2.3; engineered from human judgment).
    Not a Kelly replacement — a parallel reference. Kelly optimizes long-run
    compounding; this framework judges whether a single match's risk profile
    fits personal risk preference.
    """
    choice: str
    win_rate: float       # win rate: model probability
    payout_ratio: float   # payout ratio: odds - 1 (multiples of stake won)
    certainty: float      # certainty: model-vs-market agreement (0-1, higher = more aligned)


def three_dim_view(signal: ValueSignal) -> ThreeDimView:
    certainty = 1 - abs(signal.model_prob - signal.implied_prob) / max(signal.model_prob, signal.implied_prob, 0.01)
    return ThreeDimView(
        choice=signal.choice,
        win_rate=signal.model_prob,
        payout_ratio=signal.odds - 1.0,
        certainty=max(0.0, certainty),
    )


# ------------------------------------------------------------------
# Position sizing
# ------------------------------------------------------------------
MIN_BET = 10.0    # lottery minimum stake
BET_STEP = 10.0   # stake step

def round_bet(amount: float) -> float:
    """Round to step of 10, min 10 (lottery rule)."""
    return max(MIN_BET, round(amount / BET_STEP) * BET_STEP)
