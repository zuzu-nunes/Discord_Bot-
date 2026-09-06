"""Mines for the Discord Activity. Pure logic.

Reveal safe tiles to grow a provably-fair multiplier; cash out any time, or hit a
mine and lose the bet. Reuses the bot's grid size + house edge.
"""

from __future__ import annotations

import math
import random

from utils.ServerLeaderboard import MINES_GRID_SIZE, MINES_HOUSE_EDGE


def multiplier(grid: int, mines: int, revealed: int) -> float:
    if revealed == 0:
        return 1.0
    fair = math.comb(grid, revealed) / math.comb(grid - mines, revealed)
    return round(fair * (1.0 - MINES_HOUSE_EDGE), 2)


class MinesGame:
    def __init__(self, bet: int, mine_count: int, rng: random.Random | None = None):
        self.bet = int(bet)
        self.grid = MINES_GRID_SIZE
        self.mine_count = max(1, min(int(mine_count), self.grid - 1))
        r = rng or random
        self.mines = set(r.sample(range(self.grid), self.mine_count))
        self.revealed: set[int] = set()
        self.busted = False
        self.cashed = False
        self.resolved = False
        self.result: dict | None = None

    @property
    def safe_total(self) -> int:
        return self.grid - self.mine_count

    def current_multiplier(self) -> float:
        return multiplier(self.grid, self.mine_count, len(self.revealed))

    def next_multiplier(self) -> float:
        if len(self.revealed) >= self.safe_total:
            return self.current_multiplier()
        return multiplier(self.grid, self.mine_count, len(self.revealed) + 1)

    def reveal(self, idx: int) -> dict:
        if self.resolved:
            return {"ok": False, "error": "Round over."}
        if not (0 <= idx < self.grid) or idx in self.revealed:
            return {"ok": False, "error": "Invalid tile."}
        if idx in self.mines:
            self.busted = True
            self._finish(net=-self.bet, outcome="loss")
            return {"ok": True}
        self.revealed.add(idx)
        if len(self.revealed) >= self.safe_total:  # cleared the board
            self._cash_out()
        return {"ok": True}

    def cash_out(self) -> dict:
        if self.resolved or self.busted:
            return {"ok": False, "error": "Cannot cash out."}
        if not self.revealed:
            return {"ok": False, "error": "Reveal at least one tile first."}
        self._cash_out()
        return {"ok": True}

    def _cash_out(self) -> None:
        mult = self.current_multiplier()
        payout = round(self.bet * mult)
        self.cashed = True
        self._finish(net=payout - self.bet, outcome="win" if payout > self.bet else "push", multiplier=mult, payout=payout)

    def _finish(self, net: int, outcome: str, multiplier: float | None = None, payout: int | None = None) -> None:
        self.resolved = True
        self.result = {
            "outcome": outcome, "net": net,
            "multiplier": multiplier if multiplier is not None else self.current_multiplier(),
            "payout": payout if payout is not None else 0,
        }

    def state(self) -> dict:
        st = {
            "bet": self.bet, "grid": self.grid, "mine_count": self.mine_count,
            "revealed": sorted(self.revealed), "busted": self.busted,
            "cashed": self.cashed, "resolved": self.resolved,
            "multiplier": self.current_multiplier(), "next_multiplier": self.next_multiplier(),
        }
        if self.resolved:
            st["mines"] = sorted(self.mines)
            st["result"] = self.result
        return st
