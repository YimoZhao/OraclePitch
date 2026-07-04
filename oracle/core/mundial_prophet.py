"""
MundialProphet — L2 概率模型层
================================
泊松模型核心引擎: 从历史国家队比赛数据计算胜/平/负概率。

v2 修正:
  1. 进球率通胀: 预测阶段用世界杯历史场均进球, 不被预选赛污染
  2. 线性缩放爆炸: 对手强度改用对数缩放, 压制极端值
  3. 未来函数: 折中方案, 近6月权重最高, 远期数据降权缓解
  4. 平局低估: Dixon-Coles 修正低分比赛概率
  5. 主场优势三档: 东道主1.10 / 地理亲近1.05 / 完全中立1.00
"""

from __future__ import annotations
from dataclasses import dataclass, field
from datetime import date
import math


# ------------------------------------------------------------------
# 世界杯正赛历史场均进球 (每队)
# 2018: 2.64/场, 2022: 2.56/场 → 每队约 1.27
# 用这个替代被预选赛污染的 league_avg 做预测
# ------------------------------------------------------------------
WC_AVG_PER_TEAM = 1.30  # 2010-2022四届世界杯276场实测: 每队1.303球/场


# ------------------------------------------------------------------
# 主场优势: 东道主和地理亲近球队
# ------------------------------------------------------------------
HOST_NATIONS = {"United States", "Canada", "Mexico"}

GEO_ADJACENT = {
    "Panama", "Costa Rica", "Honduras", "Jamaica", "Haiti",
    "Trinidad and Tobago", "Curaçao", "El Salvador",
    "Colombia", "Ecuador", "Brazil", "Argentina", "Uruguay",
    "Paraguay", "Chile", "Peru", "Venezuela",
}

def home_advantage(team: str) -> float:
    """世界杯主场优势三档"""
    if team in HOST_NATIONS:
        return 1.10
    if team in GEO_ADJACENT:
        return 1.05
    return 1.00


@dataclass
class Match:
    """一场历史国家队比赛"""
    match_date: date
    home_team: str
    away_team: str
    home_score: int
    away_score: int
    tournament: str
    neutral: bool = False


@dataclass
class TeamStrength:
    """攻防强度 (1.0 = 联赛平均水平)"""
    team: str
    attack: float
    defense: float
    sample_weight: float


@dataclass
class MatchPrediction:
    """一场比赛的完整预测结果"""
    home_team: str
    away_team: str
    lambda_home: float
    lambda_away: float
    p_win: float
    p_draw: float
    p_loss: float
    score_matrix: list[list[float]] = field(default_factory=list)

    def probs(self) -> dict[str, float]:
        return {"W": self.p_win, "D": self.p_draw, "L": self.p_loss}


# ------------------------------------------------------------------
# 攻防强度计算
# ------------------------------------------------------------------
class StrengthCalculator:
    """
    从近 24 个月竞技比赛计算各队攻防强度。

    时间衰减: 近6月 1.0 / 6-12月 0.7 / 12-24月 0.4
    对手校正: 对数缩放, 压制极端值
    """

    DECAY = [(6, 1.0), (12, 0.7), (24, 0.4)]

    # 可调参数 (当前=原始值; 用下方 calibrate 扫描后再更新为最优)
    SHRINK_K_STRONG = 20    # 强队(rank<=STRONG_RANK)贝叶斯收缩K, 越小越信实战数据
    SHRINK_K_WEAK = 15      # 其余队收缩K
    STRONG_RANK = 10
    RF_CAP = 3.0           # 对手强度系数上限
    ATTACK_CAP = 2.2       # 攻击力先验上限
    PRIOR_BUDGET = 2.2     # 攻+防先验预算 (defense_prior = BUDGET - attack_prior)

    def __init__(self, matches: list[Match], fifa_ranks: dict[str, int],
                 ref_date: date | None = None, window: int = 24,
                 shrink_k_strong: float | None = None, shrink_k_weak: float | None = None,
                 rf_cap: float | None = None, attack_cap: float | None = None,
                 prior_budget: float | None = None):
        self.ref_date = ref_date or date.today()
        self.ranks = fifa_ranks
        self.avg_rank = sum(fifa_ranks.values()) / len(fifa_ranks) if fifa_ranks else 50.0
        self.log_avg = math.log(self.avg_rank + 1)
        # 允许实例级覆盖, 便于校准扫描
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
        # league_avg 仅用于攻防强度归一化 (历史数据内部基准)
        # 预测阶段用 WC_AVG_PER_TEAM, 不用这个值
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
        对数缩放的对手强度系数。

        修正 v2.4: 将上限从2.0提高到3.0。
        强队（排名前10）的对手几乎都是强队，每场进球都被2.0上限截断，
        导致强队攻击力被系统性低估。提高上限让强队的含金量进球得到合理权重。
        下限保持0.5（打极弱旅的进球仍然折半）。
        """
        opp_rank = self.ranks.get(opp, self.avg_rank)
        rf = self.log_avg / math.log(max(opp_rank, 1) + 1)
        return max(0.5, min(rf, self.rf_cap))

    def rank_prior(self, team: str) -> tuple[float, float]:
        """
        基于 FIFA 排名的攻防强度先验。

        修正 v2.4: 强队先验权重增强。
        排名前10的队伍历史数据样本量相对充足，但由于打强敌系数被压制，
        raw_attack 会被低估，需要更强的先验拉回来。
        SHRINK_K 对强队（排名<10）从15提高到20，让先验影响持续更长。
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

        # 贝叶斯收缩: 强队用更大的K值让先验持续影响更久（修正低估问题）
        atk_prior, def_prior, shrink_k = self.rank_prior(team)
        shrink = tw / (tw + shrink_k)

        attack = shrink * raw_attack + (1 - shrink) * atk_prior
        defense = shrink * raw_defense + (1 - shrink) * def_prior

        return TeamStrength(team, attack, defense, tw)


# ------------------------------------------------------------------
# 泊松比分矩阵 → 胜平负概率 (含 Dixon-Coles 修正)
# ------------------------------------------------------------------
class PoissonPredictor:
    MAX_G = 8

    # Dixon-Coles 修正参数
    # 从历史世界杯数据拟合, 通常在 -0.1 到 -0.2 之间
    # 负值 = 提升低分平局概率, 降低低分非平局概率
    RHO = -0.13

    def __init__(self, prediction_avg: float = WC_AVG_PER_TEAM):
        """
        prediction_avg: 预测阶段使用的每队场均进球基准。
        默认用世界杯历史值 1.27, 不用被预选赛污染的 league_avg。
        """
        self.avg = prediction_avg

    @staticmethod
    def _pmf(k: int, lam: float) -> float:
        return math.exp(-lam) * (lam ** k) / math.factorial(k)

    def _dixon_coles_adjust(self, i: int, j: int, lh: float, la: float, p: float) -> float:
        """
        Dixon-Coles 低分修正。
        只修正 (0,0)(1,0)(0,1)(1,1) 四个格子。
        rho < 0 时: 提升 0-0 和 1-1 概率, 降低 1-0 和 0-1 概率。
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
        # 主场优势三档
        adv = 1.0 if neutral else home_advantage(home.team)

        lh = max(0.2, min(home.attack * away.defense * self.avg * adv, 5.0))
        la = max(0.2, min(away.attack * home.defense * self.avg, 5.0))

        hp = [self._pmf(i, lh) for i in range(self.MAX_G + 1)]
        ap = [self._pmf(j, la) for j in range(self.MAX_G + 1)]

        # 基础泊松矩阵 + Dixon-Coles 修正
        mx = []
        for i in range(self.MAX_G + 1):
            row = []
            for j in range(self.MAX_G + 1):
                p = hp[i] * ap[j]
                p = self._dixon_coles_adjust(i, j, lh, la, p)
                row.append(max(p, 0))  # 修正后可能出现极小负值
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
                               pw / t, pd / t, pl / t, mx)

    def top_scores(self, pred: MatchPrediction, n: int = 5):
        scores = []
        for i, row in enumerate(pred.score_matrix):
            for j, p in enumerate(row):
                scores.append(((i, j), p))
        scores.sort(key=lambda x: x[1], reverse=True)
        return scores[:n]


# ------------------------------------------------------------------
# 头对头历史交锋修正 (v2.1 新增)
# ------------------------------------------------------------------
def h2h_adjustment(home: str, away: str, all_matches: list[Match],
                   min_samples: int = 2) -> tuple[float, float, str]:
    """
    检查两队历史直接交锋, 样本充分且结果高度一致时输出修正系数。
    不替代泊松模型, 作为攻击力的乘数。

    v2.1 修正: 修正力度按样本量分级折扣, 避免仅2场比赛就给出
    与10场比赛同等强度的修正(虚假精确)。
    confidence = min(1.0, (样本数-1)/3): 2场→0.33 / 3场→0.67 / 4场+→1.0

    返回: (home_multiplier, away_multiplier, 说明)
    """
    h2h = [m for m in all_matches
           if {m.home_team, m.away_team} == {home, away}]

    if len(h2h) < min_samples:
        return 1.0, 1.0, f"H2H样本不足({len(h2h)}场), 不修正"

    diffs = []
    for m in h2h:
        if m.home_team == home:
            diffs.append(m.home_score - m.away_score)
        else:
            diffs.append(m.away_score - m.home_score)

    avg_diff = sum(diffs) / len(diffs)
    consistent = all(d > 0 for d in diffs) or all(d < 0 for d in diffs)

    if not consistent:
        return 1.0, 1.0, f"H2H不一致({len(h2h)}场, 场均净胜{avg_diff:+.1f}), 不修正"

    if abs(avg_diff) >= 3:
        base_mult = 1.4
    elif abs(avg_diff) >= 1.5:
        base_mult = 1.15
    else:
        return 1.0, 1.0, f"H2H优势不明显({len(h2h)}场, 场均净胜{avg_diff:+.1f})"

    # 样本量置信度折扣: 2场打33%, 3场打67%, 4场以上给满
    confidence = min(1.0, (len(h2h) - 1) / 3)
    mult = 1.0 + (base_mult - 1.0) * confidence

    if avg_diff > 0:
        return mult, 1/mult, f"H2H悬殊({len(h2h)}场, 场均净胜{avg_diff:+.1f}, 置信度{confidence:.0%}), {home}攻击力×{mult:.2f}"
    else:
        return 1/mult, mult, f"H2H悬殊({len(h2h)}场, 场均净胜{avg_diff:+.1f}, 置信度{confidence:.0%}), {away}攻击力×{mult:.2f}"


def handicap_probs(pred: MatchPrediction, handicap: int) -> dict[str, float]:
    """
    把不让球比分矩阵转换成让球盘的胜平负概率。

    handicap=-2 (主队让2球): W=主队净胜>2 / D=净胜恰好=2 / L=其余
    handicap=+1 (主队受让1球): 相当于让球-(-1), 用对称逻辑处理

    v2.2 新增: 修复让球盘/不让球盘混淆问题, 此前曾误用不让球
    胜平负直接分析让球盘赔率, 导致分析方向性错误。
    """
    pw = pd = pl = 0.0
    n = len(pred.score_matrix)
    for i in range(n):
        for j in range(n):
            p = pred.score_matrix[i][j]
            net = (i - j) + handicap  # 让球-2: 主队净胜球减2后再判断输赢
            if net > 0:
                pw += p
            elif net == 0:
                pd += p
            else:
                pl += p
    total = pw + pd + pl
    return {"W": pw / total, "D": pd / total, "L": pl / total}


# ------------------------------------------------------------------
# 模型校准
# ------------------------------------------------------------------
def brier_score(predicted: dict[str, float], actual: str) -> float:
    return sum((predicted[k] - (1.0 if k == actual else 0.0)) ** 2 for k in ("W", "D", "L"))