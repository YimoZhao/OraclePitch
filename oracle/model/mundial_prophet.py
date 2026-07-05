"""
MundialProphet — L2 probability model layer
============================================
Core Poisson engine: computes win/draw/loss probabilities from historical
national-team match data.

v2 fixes:
  1. Goal-rate inflation: prediction uses WC historical goals/team, not the
     qualifier-polluted average
  2. Linear-scaling blow-up: opponent strength uses log scaling to damp extremes
  3. Look-ahead: compromise — recent 6 months weighted highest, older data decayed
  4. Draw under-estimation: Dixon-Coles corrects low-score probabilities
  5. Home advantage, three tiers: host 1.10 / geographically close 1.05 / neutral 1.00
"""

from __future__ import annotations
from dataclasses import dataclass, field
from datetime import date
import math


# ------------------------------------------------------------------
# WC finals historical goals per team
# 2018: 2.64/match, 2022: 2.56/match -> ~1.30 per team
# Used instead of the qualifier-polluted league_avg for prediction
# ------------------------------------------------------------------
WC_AVG_PER_TEAM = 1.30  # measured over 4 WCs 2010-2022 (276 matches): 1.303 goals/team/match


# ------------------------------------------------------------------
# Home advantage: host nations and geographically close teams
# ------------------------------------------------------------------
HOST_NATIONS = {"United States", "Canada", "Mexico"}

GEO_ADJACENT = {
    "Panama", "Costa Rica", "Honduras", "Jamaica", "Haiti",
    "Trinidad and Tobago", "Curaçao", "El Salvador",
    "Colombia", "Ecuador", "Brazil", "Argentina", "Uruguay",
    "Paraguay", "Chile", "Peru", "Venezuela",
}

def home_advantage(team: str) -> float:
    """World Cup home advantage, three tiers."""
    if team in HOST_NATIONS:
        return 1.10
    if team in GEO_ADJACENT:
        return 1.05
    return 1.00


@dataclass
class Match:
    """A historical national-team match."""
    match_date: date
    home_team: str
    away_team: str
    home_score: int
    away_score: int
    tournament: str
    neutral: bool = False


@dataclass
class TeamStrength:
    """Attack/defense strength (1.0 = league average)."""
    team: str
    attack: float
    defense: float
    sample_weight: float


@dataclass
class MatchPrediction:
    """Full prediction result for one match."""
    home_team: str
    away_team: str
    lambda_home: float
    lambda_away: float
    p_win: float
    p_draw: float
    p_loss: float
    score_matrix: list[list[float]] = field(default_factory=list)
    sample_weight: float = 0.0   # min sample weight of the two sides (thinner data -> less trust)

    def probs(self) -> dict[str, float]:
        return {"W": self.p_win, "D": self.p_draw, "L": self.p_loss}


# ------------------------------------------------------------------
# Attack/defense strength computation
# ------------------------------------------------------------------
class StrengthCalculator:
    """
    Computes each team's attack/defense strength from competitive matches
    in the last 24 months.

    Time decay: last 6mo 1.0 / 6-12mo 0.7 / 12-24mo 0.4
    Opponent correction: log scaling to damp extremes
    """

    DECAY = [(6, 1.0), (12, 0.7), (24, 0.4)]

    # Tunable params (current = original values; sweep-validated as best, sharpening overfits)
    SHRINK_K_STRONG = 20    # Bayesian shrink K for strong teams (rank<=STRONG_RANK); smaller = trust match data more
    SHRINK_K_WEAK = 15      # shrink K for the rest
    STRONG_RANK = 10
    RF_CAP = 3.0           # opponent-strength factor cap
    ATTACK_CAP = 2.2       # attack prior cap
    PRIOR_BUDGET = 2.2     # attack+defense prior budget (defense_prior = BUDGET - attack_prior)

    def __init__(self, matches: list[Match], fifa_ranks: dict[str, int],
                 ref_date: date | None = None, window: int = 24,
                 shrink_k_strong: float | None = None, shrink_k_weak: float | None = None,
                 rf_cap: float | None = None, attack_cap: float | None = None,
                 prior_budget: float | None = None):
        self.ref_date = ref_date or date.today()
        self.ranks = fifa_ranks
        self.avg_rank = sum(fifa_ranks.values()) / len(fifa_ranks) if fifa_ranks else 50.0
        self.log_avg = math.log(self.avg_rank + 1)
        # allow instance-level override for calibration sweeps
        self.shrink_k_strong = self.SHRINK_K_STRONG if shrink_k_strong is None else shrink_k_strong
        self.shrink_k_weak = self.SHRINK_K_WEAK if shrink_k_weak is None else shrink_k_weak
        self.rf_cap = self.RF_CAP if rf_cap is None else rf_cap
        self.attack_cap = self.ATTACK_CAP if attack_cap is None else attack_cap
        self.prior_budget = self.PRIOR_BUDGET if prior_budget is None else prior_budget

        self.matches = [
            m for m in matches
            if 0 <= self._months(m.match_date) <= window
            and "friendly" not in m.tournament.lower()
        ]
        # league_avg only normalizes strength (internal historical baseline);
        # prediction uses WC_AVG_PER_TEAM, not this value
        self.league_avg = self._avg_goals()

    def _months(self, d: date) -> float:
        return (self.ref_date.year - d.year) * 12 + (self.ref_date.month - d.month) + \
               (self.ref_date.day - d.day) / 30.0

    def _decay(self, m: Match) -> float:
        mo = self._months(m.match_date)
        for cutoff, w in self.DECAY:
            if mo <= cutoff:
                return w
        return 0.0

    def _rank_factor(self, opp: str) -> float:
        """
        Log-scaled opponent-strength factor.

        v2.4 fix: raised cap from 2.0 to 3.0. Strong teams (top-10) almost always
        face strong opponents, so every goal was clipped by the 2.0 cap and their
        attack was systematically under-rated. A higher cap gives their hard-earned
        goals fair weight. Floor stays 0.5 (goals vs very weak teams still count half).
        """
        opp_rank = self.ranks.get(opp, self.avg_rank)
        rf = self.log_avg / math.log(max(opp_rank, 1) + 1)
        return max(0.5, min(rf, self.rf_cap))

    def rank_prior(self, team: str) -> tuple[float, float]:
        """
        FIFA-rank-based attack/defense prior.

        v2.4 fix: stronger prior weight for strong teams. Top-10 teams have decent
        sample sizes, but because facing strong opponents is damped, raw_attack gets
        under-rated and needs a stronger prior to pull it back. SHRINK_K for strong
        teams (rank<10) raised 15->20 so the prior's influence lasts longer.
        """
        rank = self.ranks.get(team, self.avg_rank)
        attack_prior = 0.5 + 1.5 * (self.log_avg / math.log(rank + 1)) / 2.0
        attack_prior = max(0.4, min(attack_prior, self.attack_cap))
        defense_prior = self.prior_budget - attack_prior
        defense_prior = max(0.2, min(defense_prior, 1.2))
        shrink_k = self.shrink_k_strong if rank <= self.STRONG_RANK else self.shrink_k_weak
        return attack_prior, defense_prior, shrink_k

    def _avg_goals(self) -> float:
        if not self.matches:
            return 1.4
        return sum(m.home_score + m.away_score for m in self.matches) / (2 * len(self.matches))

    def compute(self, team: str) -> TeamStrength:
        wf = wa = tw = 0.0
        for m in self.matches:
            if team not in (m.home_team, m.away_team):
                continue
            d = self._decay(m)
            if d == 0:
                continue
            if m.home_team == team:
                gf, ga, opp = m.home_score, m.away_score, m.away_team
            else:
                gf, ga, opp = m.away_score, m.home_score, m.home_team
            rf = self._rank_factor(opp)
            wf += gf * d * rf
            wa += ga * d / rf
            tw += d
        if tw == 0:
            return TeamStrength(team, 1.0, 1.0, 0.0)

        raw_attack = (wf / tw) / self.league_avg
        raw_defense = (wa / tw) / self.league_avg

        # Bayesian shrinkage: strong teams use a larger K so the prior lasts longer (fixes under-rating)
        atk_prior, def_prior, shrink_k = self.rank_prior(team)
        shrink = tw / (tw + shrink_k)

        attack = shrink * raw_attack + (1 - shrink) * atk_prior
        defense = shrink * raw_defense + (1 - shrink) * def_prior

        return TeamStrength(team, attack, defense, tw)


# ------------------------------------------------------------------
# Poisson score matrix -> win/draw/loss probabilities (with Dixon-Coles)
# ------------------------------------------------------------------
class PoissonPredictor:
    MAX_G = 8

    # Dixon-Coles correction parameter
    # fitted from historical WC data, usually between -0.1 and -0.2
    # negative = raises low-score draw probability, lowers low-score non-draw
    RHO = -0.13

    def __init__(self, prediction_avg: float = WC_AVG_PER_TEAM):
        """
        prediction_avg: goals/team baseline used at prediction time.
        Defaults to the WC historical value (WC_AVG_PER_TEAM), not the
        qualifier-polluted league_avg.
        """
        self.avg = prediction_avg

    @staticmethod
    def _pmf(k: int, lam: float) -> float:
        return math.exp(-lam) * (lam ** k) / math.factorial(k)

    def _dixon_coles_adjust(self, i: int, j: int, lh: float, la: float, p: float) -> float:
        """
        Dixon-Coles low-score correction.
        Only adjusts the (0,0)(1,0)(0,1)(1,1) cells.
        rho < 0: raises 0-0 and 1-1, lowers 1-0 and 0-1.
        """
        rho = self.RHO
        if i == 0 and j == 0:
            return p * (1 - lh * la * rho)
        elif i == 1 and j == 0:
            return p * (1 + la * rho)
        elif i == 0 and j == 1:
            return p * (1 + lh * rho)
        elif i == 1 and j == 1:
            return p * (1 - rho)
        return p

    def predict(self, home: TeamStrength, away: TeamStrength,
                neutral: bool = False) -> MatchPrediction:
        # Venue support, applied per team's lambda.
        # Real home game: only the home side gets the tiered advantage.
        # Neutral site: host / geo-adjacent teams still keep crowd + travel support
        #   (1.05), so e.g. a Latin-American side at a US venue keeps its edge even
        #   when the match is flagged "neutral".
        if neutral:
            adv_h = 1.05 if (home.team in HOST_NATIONS or home.team in GEO_ADJACENT) else 1.0
            adv_a = 1.05 if (away.team in HOST_NATIONS or away.team in GEO_ADJACENT) else 1.0
        else:
            adv_h, adv_a = home_advantage(home.team), 1.0

        lh = max(0.2, min(home.attack * away.defense * self.avg * adv_h, 5.0))
        la = max(0.2, min(away.attack * home.defense * self.avg * adv_a, 5.0))

        hp = [self._pmf(i, lh) for i in range(self.MAX_G + 1)]
        ap = [self._pmf(j, la) for j in range(self.MAX_G + 1)]

        # base Poisson matrix + Dixon-Coles correction
        mx = []
        for i in range(self.MAX_G + 1):
            row = []
            for j in range(self.MAX_G + 1):
                p = hp[i] * ap[j]
                p = self._dixon_coles_adjust(i, j, lh, la, p)
                row.append(max(p, 0))  # correction may produce tiny negatives
            mx.append(row)

        pw = pd = pl = 0.0
        for i in range(self.MAX_G + 1):
            for j in range(self.MAX_G + 1):
                p = mx[i][j]
                if i > j: pw += p
                elif i == j: pd += p
                else: pl += p
        t = pw + pd + pl
        return MatchPrediction(home.team, away.team, lh, la,
                               pw / t, pd / t, pl / t, mx,
                               sample_weight=min(home.sample_weight, away.sample_weight))

    def top_scores(self, pred: MatchPrediction, n: int = 5):
        scores = []
        for i, row in enumerate(pred.score_matrix):
            for j, p in enumerate(row):
                scores.append(((i, j), p))
        scores.sort(key=lambda x: x[1], reverse=True)
        return scores[:n]


# ------------------------------------------------------------------
# Head-to-head history adjustment (added v2.1)
# ------------------------------------------------------------------
def h2h_adjustment(home: str, away: str, all_matches: list[Match],
                   min_samples: int = 2) -> tuple[float, float, str]:
    """
    Checks two teams' direct H2H history; when samples are sufficient and results
    highly consistent, outputs a correction factor. Does not replace the Poisson
    model — applied as an attack multiplier.

    v2.1 fix: correction strength is discounted by sample size, so 2 matches don't
    get the same strength as 10 (false precision).
    confidence = min(1.0, (n-1)/3): 2->0.33 / 3->0.67 / 4+->1.0

    Returns: (home_multiplier, away_multiplier, note)
    """
    h2h = [m for m in all_matches
           if {m.home_team, m.away_team} == {home, away}]

    if len(h2h) < min_samples:
        return 1.0, 1.0, f"H2H sample too small ({len(h2h)} matches), no adjustment"

    diffs = []
    for m in h2h:
        if m.home_team == home:
            diffs.append(m.home_score - m.away_score)
        else:
            diffs.append(m.away_score - m.home_score)

    avg_diff = sum(diffs) / len(diffs)
    consistent = all(d > 0 for d in diffs) or all(d < 0 for d in diffs)

    if not consistent:
        return 1.0, 1.0, f"H2H inconsistent ({len(h2h)} matches, avg margin {avg_diff:+.1f}), no adjustment"

    if abs(avg_diff) >= 3:
        base_mult = 1.4
    elif abs(avg_diff) >= 1.5:
        base_mult = 1.15
    else:
        return 1.0, 1.0, f"H2H edge unclear ({len(h2h)} matches, avg margin {avg_diff:+.1f})"

    # sample-size confidence discount: 2 matches -> 33%, 3 -> 67%, 4+ -> full
    confidence = min(1.0, (len(h2h) - 1) / 3)
    mult = 1.0 + (base_mult - 1.0) * confidence

    if avg_diff > 0:
        return mult, 1/mult, f"H2H lopsided ({len(h2h)} matches, avg margin {avg_diff:+.1f}, confidence {confidence:.0%}), {home} attack x{mult:.2f}"
    else:
        return 1/mult, mult, f"H2H lopsided ({len(h2h)} matches, avg margin {avg_diff:+.1f}, confidence {confidence:.0%}), {away} attack x{mult:.2f}"


def predict_match(home: str, away: str, calc: StrengthCalculator,
                  matches: list[Match], neutral: bool = True,
                  predictor: PoissonPredictor | None = None) -> MatchPrediction:
    """Full per-match pipeline: team strength -> H2H adjustment -> Poisson prediction.

    Shared by the frontend (pitch) and the research backtests (crucible) so every
    caller runs the exact same model path (this block was previously duplicated in
    8 places). `matches` feeds H2H and must be pre-match only to avoid look-ahead.
    """
    hs = calc.compute(home)
    aws = calc.compute(away)
    hm, am, _ = h2h_adjustment(home, away, matches)
    if hm != 1.0 or am != 1.0:
        hs = TeamStrength(home, hs.attack * hm, hs.defense, hs.sample_weight)
        aws = TeamStrength(away, aws.attack * am, aws.defense, aws.sample_weight)
    pe = predictor or PoissonPredictor()
    return pe.predict(hs, aws, neutral=neutral)


def handicap_probs(pred: MatchPrediction, handicap: int) -> dict[str, float]:
    """
    Converts the no-handicap score matrix into handicap W/D/L probabilities.

    handicap=-2 (home gives 2): W = home margin > 2 / D = margin exactly 2 / L = rest
    handicap=+1 (home receives 1): handled by the same symmetric logic

    v2.2 fix: resolved handicap vs no-handicap confusion (previously analyzed
    handicap odds with no-handicap W/D/L, causing directional errors).
    """
    pw = pd = pl = 0.0
    n = len(pred.score_matrix)
    for i in range(n):
        for j in range(n):
            p = pred.score_matrix[i][j]
            net = (i - j) + handicap  # handicap -2: subtract 2 from home margin before deciding
            if net > 0:
                pw += p
            elif net == 0:
                pd += p
            else:
                pl += p
    total = pw + pd + pl
    return {"W": pw / total, "D": pd / total, "L": pl / total}


# ------------------------------------------------------------------
# Model calibration
# ------------------------------------------------------------------
def brier_score(predicted: dict[str, float], actual: str) -> float:
    return sum((predicted[k] - (1.0 if k == actual else 0.0)) ** 2 for k in ("W", "D", "L"))
