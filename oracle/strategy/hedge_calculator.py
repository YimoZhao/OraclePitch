"""
HedgeCalculator — hedge computation
===================================
Hedge math, independent of the L3 Kelly decision.
Kelly optimizes long-run compound growth; hedging optimizes "profit on two
outcomes, only exposed to one risk point". Different goals, not substitutes —
a human decides when to hedge instead of Kelly.

Core idea:
  The probability space splits into three outcomes -> pick the least likely one
  as the "risk point (gap)" -> hedge the other two -> you only lose if the gap hits.

  Strong-favorite handicap: draw-line is least likely -> main=cover-win + insure=cover-loss, gap=draw
  Balanced straight line:    draw is least likely -> main=win + insure=loss, gap=draw
"""

from __future__ import annotations
from dataclasses import dataclass


@dataclass
class HedgeResult:
    feasible: bool          # is there hedge room
    amount_a: float         # stake on option A
    amount_b: float         # stake on option B
    payout_if_a: float      # payout if A hits
    payout_if_b: float      # payout if B hits
    profit_if_a: float      # profit if A hits
    profit_if_b: float      # profit if B hits
    risk_label: str         # the uncovered third outcome (risk point)
    note: str


def check_feasible(odds_a: float, odds_b: float) -> bool:
    """Hedge room exists only when 1/odds_a + 1/odds_b < 1."""
    return (1 / odds_a + 1 / odds_b) < 1.0


def _r10(x: float) -> float:
    """Round to nearest 10, min 10 (lottery rule; matches stadia_sphinx.round_bet)."""
    return max(10.0, round(x / 10) * 10)


def _make_result(a: float, b: float, odds_a: float, odds_b: float,
                 feasible: bool, risk_label: str) -> HedgeResult:
    """Build a HedgeResult with step-of-10 rounded stakes; profit is on actual stake."""
    ra, rb = _r10(a), _r10(b)
    total = ra + rb
    pa, pb = ra * odds_a, rb * odds_b
    return HedgeResult(
        feasible=feasible,
        amount_a=int(ra), amount_b=int(rb),
        payout_if_a=round(pa), payout_if_b=round(pb),
        profit_if_a=round(pa - total), profit_if_b=round(pb - total),
        risk_label=risk_label, note="",
    )


def hedge_split(total: float, odds_a: float, odds_b: float,
                label_a: str = "A", label_b: str = "B",
                risk_label: str = "third outcome") -> HedgeResult:
    """
    Split stakes so both outcomes pay back equally; stakes rounded to step of 10.

    total: total stake (used as a ratio reference; rounded stakes may differ slightly)
    odds_a, odds_b: odds of the two hedged options
    risk_label: name of the uncovered third outcome
    """
    feasible = check_feasible(odds_a, odds_b)
    x = total * odds_b / (odds_a + odds_b)
    y = total - x
    r = _make_result(x, y, odds_a, odds_b, feasible, risk_label)
    total_r = r.amount_a + r.amount_b
    r.note = (f"{label_a} {r.amount_a} + {label_b} {r.amount_b} | "
              f"profit if hit ~{r.profit_if_a:+d} | gap: {risk_label} hits -> full loss {total_r}")
    if not feasible:
        r.note = f"WARN no hedge room: {r.note}"
    return r


def hedge_skewed(total: float, odds_a: float, odds_b: float,
                 skew_to_a: float = 0.6,
                 risk_label: str = "third outcome") -> HedgeResult:
    """Skewed hedge: bias toward option A by skew_to_a; stakes rounded to step of 10."""
    x = total * skew_to_a
    y = total - x
    r = _make_result(x, y, odds_a, odds_b, check_feasible(odds_a, odds_b), risk_label)
    r.note = f"skewed to A ({skew_to_a:.0%}): A {r.amount_a} + B {r.amount_b}"
    return r


# ------------------------------------------------------------------
# Model-driven hedge advice
# ------------------------------------------------------------------

@dataclass
class HedgeAdvice:
    """
    Hedge plan auto-recommended from Poisson model probabilities.
    Core logic: the least likely outcome is the risk point (gap); hedge the other two.
    """
    feasible: bool
    gap: str            # gap outcome (W/D/L, least likely)
    gap_prob: float     # model probability of the gap
    main: str           # main leg (most likely, lower odds)
    insure: str         # insurance leg (second most likely, higher odds)
    equal: HedgeResult  # equal mode: both sides profit similarly
    lean: HedgeResult   # lean mode: maximize main profit, insurance just breaks even + buffers


def suggest_hedge(model: dict[str, float],
                  odds_w: float, odds_d: float, odds_l: float,
                  total: float) -> HedgeAdvice:
    """
    Model-driven hedge advice.

    model: Poisson probabilities {"W": ..., "D": ..., "L": ...}
    odds_w/d/l: lottery odds (W/D/L; also applies to handicap lines)
    total: planned total stake

    Lean-mode algorithm:
      feasible range is main_frac in (1/o_main, 1 - 1/o_insure)
      take 80% toward the upper bound -> maximize main profit while insurance still profits
    """
    odds_map = {"W": odds_w, "D": odds_d, "L": odds_l}

    gap = min(model, key=model.get)
    covers = sorted([k for k in ("W", "D", "L") if k != gap],
                    key=lambda k: model[k], reverse=True)
    main_c, insure_c = covers[0], covers[1]

    o_main = odds_map[main_c]
    o_insure = odds_map[insure_c]
    feasible = check_feasible(o_main, o_insure)

    equal = hedge_split(total, o_main, o_insure, main_c, insure_c, gap)

    if feasible:
        frac_lo = 1.0 / o_main           # main's lowest feasible frac (main-profit boundary)
        frac_hi = 1.0 - 1.0 / o_insure   # main's highest feasible frac (insurance-profit boundary)
        lean_frac = 0.2 * frac_lo + 0.8 * frac_hi
    else:
        lean_frac = 0.65

    m = total * lean_frac
    h = total - m
    lean = _make_result(m, h, o_main, o_insure, feasible, gap)
    lean.note = f"lean ({lean_frac:.0%} main / {1-lean_frac:.0%} insure)"

    return HedgeAdvice(feasible, gap, model[gap], main_c, insure_c, equal, lean)


if __name__ == "__main__":
    print("=== test: Scotland vs Morocco, loss+draw hedge ===")
    r = hedge_split(300, 1.54, 3.42, "loss", "draw", "Scotland win")
    print(f"feasible: {r.feasible}")
    print(f"split: loss {r.amount_a} + draw {r.amount_b}")
    print(f"loss hits: payout {r.payout_if_a} profit {r.profit_if_a:+d}")
    print(f"draw hits: payout {r.payout_if_b} profit {r.profit_if_b:+d}")
    print(r.note)
