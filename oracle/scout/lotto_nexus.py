"""
LottoNexus — L4 bet-record layer
================================
CSV storage of every bet's full detail; supports append, settle, load.
"""

from __future__ import annotations
from dataclasses import dataclass, asdict, fields
import csv, os


@dataclass
class BetRecord:
    match_id: str
    match_date: str
    home_team: str
    away_team: str
    stage: str
    model_w: float
    model_d: float
    model_l: float
    pin_w: float = 0.0
    pin_d: float = 0.0
    pin_l: float = 0.0
    odds_w: float = 0.0
    odds_d: float = 0.0
    odds_l: float = 0.0
    handicap: int = 0           # handicap goals, 0 = none
    choice: str = ""            # W/D/L/SKIP
    amount: float = 0.0
    kelly_amt: float = 0.0
    override: str = "No"
    h2h_note: str = ""          # H2H adjustment note (v2.3)
    certainty: float = 0.0      # certainty: model-vs-market agreement (v2.3)
    payout_ratio: float = 0.0   # payout ratio: odds - 1 (v2.3)
    hedge_note: str = ""        # hedge allocation note, if hedged (v2.3)
    result: str = ""
    payout: float = 0.0
    profit: float = 0.0
    balance: float = 0.0


class LottoNexus:
    def __init__(self, path: str = "records/bets.csv"):
        self.path = path
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        self._cols = [f.name for f in fields(BetRecord)]
        if not os.path.exists(path):
            self._header()

    def _header(self):
        with open(self.path, "w", newline="", encoding="utf-8-sig") as f:
            csv.writer(f).writerow(self._cols)

    def append(self, r: BetRecord):
        with open(self.path, "a", newline="", encoding="utf-8-sig") as f:
            csv.DictWriter(f, self._cols).writerow(asdict(r))

    def load(self) -> list[BetRecord]:
        if not os.path.exists(self.path):
            return []
        out = []
        with open(self.path, encoding="utf-8-sig") as f:
            for row in csv.DictReader(f):
                for k in row:
                    if k in ("model_w","model_d","model_l","pin_w","pin_d","pin_l",
                             "odds_w","odds_d","odds_l","amount","kelly_amt",
                             "certainty","payout_ratio",
                             "payout","profit","balance"):
                        row[k] = float(row[k]) if row[k] else 0.0
                    elif k == "handicap":
                        row[k] = int(row[k]) if row[k] else 0
                # ignore unknown columns (schema drift / removed fields)
                out.append(BetRecord(**{k: v for k, v in row.items() if k in self._cols}))
        return out

    def settle(self, match_id: str, result: str, cur_balance: float) -> bool:
        records = self.load()
        hit = False
        for r in records:
            if r.match_id == match_id and not r.result:
                r.result = result
                if r.choice in ("W", "D", "L") and r.amount > 0:
                    if r.choice == result:
                        o = {"W": r.odds_w, "D": r.odds_d, "L": r.odds_l}[r.choice]
                        r.payout = round(r.amount * o, 2)
                        r.profit = round(r.payout - r.amount, 2)
                    else:
                        r.payout, r.profit = 0.0, -r.amount
                r.balance = round(cur_balance + r.profit, 2)
                hit = True
        if hit:
            with open(self.path, "w", newline="", encoding="utf-8-sig") as f:
                w = csv.DictWriter(f, self._cols)
                w.writeheader()
                for r in records:
                    w.writerow(asdict(r))
        return hit
