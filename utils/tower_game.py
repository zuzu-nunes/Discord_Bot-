"""The Tower — a discrete crash-style climb. Pure logic.

Climb a tower of 12 rungs. Each rung has a survival probability; clearing it
multiplies your bet by that rung's cumulative multiplier. Cash out any time to
bank the current rung's multiplier, or push your luck — a bust loses the bet.

Request/response game like ``utils/mines_game.py``: injectable rng, ``state()``
serializer, and ``{"ok": False, "error": ...}`` on invalid actions.

Ladder design
-------------
``RUNGS[i]`` (0-indexed) describes rung ``i + 1`` as ``(survive_p, cumulative_mult)``.
Each survival probability is set so the per-step expected value is

    survive_p_i * (mult_i / mult_{i-1}) ~= 0.97   (mult_0 = 1.0)

giving a constant ~3% house edge on every climb decision.

The RISK RAMPS rather than sitting flat: rung 1 survives ~88% and the odds
ease down to ~44% on the final rung. (An earlier ladder used a flat ~62.5%
from rung 2 on, which compounded so harshly that ~80% of runs busted before
rung 4 — it *felt* broken even though the house edge was fine.) Now the early
rungs are reliably climbable for the dopamine, and the danger builds toward
the 40x summit, where the real gambling happens. Reaching rung N:
    r3 ~63%   r4 ~52%   r5 ~42%   r6 ~33%   r8 ~17%   r12 ~2%
"""

from __future__ import annotations

import random

# (survive_p, cumulative_mult) for rungs 1..12. survive_p = 0.97 * prev/mult,
# so per-step EV is a constant ~0.97 (3% house edge) while the odds ramp from
# safe (rung 1) to a 44% nail-biter at the top.
RUNGS: list[tuple[float, float]] = [
    (0.8818, 1.10),
    (0.8536, 1.25),
    (0.8362, 1.45),
    (0.8274, 1.70),
    (0.8044, 2.05),
    (0.7798, 2.55),
    (0.7495, 3.30),
    (0.7113, 4.50),
    (0.6715, 6.50),
    (0.6305, 10.00),
    (0.5389, 18.00),
    (0.4365, 40.00),
]

MAX_RUNG = len(RUNGS)  # 12


class TowerGame:
    def __init__(self, bet: int, rng: random.Random | None = None):
        self.bet = int(bet)
        self._rng = rng or random
        self.rung = 0  # 0 = standing at the base, nothing banked yet
        self.alive = True
        self.resolved = False
        self.result: dict | None = None

    # --- ladder helpers -------------------------------------------------
    def current_multiplier(self) -> float:
        """Cumulative multiplier banked if cashing out right now (1.0 at base)."""
        if self.rung <= 0:
            return 1.0
        return RUNGS[self.rung - 1][1]

    def _next_index(self) -> int | None:
        """0-based index into RUNGS for the next rung to climb, or None at top."""
        return self.rung if self.rung < MAX_RUNG else None

    def next_survive_p(self) -> float | None:
        idx = self._next_index()
        return RUNGS[idx][0] if idx is not None else None

    def next_multiplier(self) -> float | None:
        idx = self._next_index()
        return RUNGS[idx][1] if idx is not None else None

    # --- actions --------------------------------------------------------
    def climb(self) -> dict:
        if self.resolved:
            return {"ok": False, "error": "Round over."}
        idx = self._next_index()
        if idx is None:
            return {"ok": False, "error": "Already at the top."}
        survive_p = RUNGS[idx][0]
        if self._rng.random() < survive_p:
            self.rung += 1
            if self.rung >= MAX_RUNG:  # reached the top — auto-cash
                self._cash_out()
            return {"ok": True}
        # bust
        self.alive = False
        self._finish(payout=0, net=-self.bet, busted=True)
        return {"ok": True}

    def cash_out(self) -> dict:
        if self.resolved:
            return {"ok": False, "error": "Round over."}
        if self.rung < 1:
            return {"ok": False, "error": "Climb at least one rung first."}
        self._cash_out()
        return {"ok": True}

    def _cash_out(self) -> None:
        mult = self.current_multiplier()
        payout = int(self.bet * mult)
        self._finish(payout=payout, net=payout - self.bet, busted=False)

    def _finish(self, payout: int, net: int, busted: bool) -> None:
        self.resolved = True
        self.result = {"payout": payout, "net": net, "busted": busted}

    # --- serialization --------------------------------------------------
    def state(self) -> dict:
        st = {
            "bet": self.bet,
            "rung": self.rung,
            "alive": self.alive,
            "resolved": self.resolved,
            "multiplier": self.current_multiplier(),
            "next_survive_p": self.next_survive_p(),
            "next_multiplier": self.next_multiplier(),
            "max_rung": MAX_RUNG,
            "rungs": [{"rung": i + 1, "survive_p": sp, "multiplier": m} for i, (sp, m) in enumerate(RUNGS)],
        }
        if self.resolved:
            st["result"] = self.result
        return st
