"""Multiplayer Xtreme Hold'em table for the Discord Activity.

A casino-style Ultimate-Texas-Hold'em *table*: every seat plays its own hand
against ONE shared dealer + community, with stage-synchronized decisions
(everyone decides preflop, then the flop reveals; everyone decides, then the
river reveals; everyone decides, then showdown). Reuses ``resolve_hand`` so the
payouts match the solo game and the prefix command.

Pure game logic (no networking / no balances): the cog (cogs/activity_api.py)
handles WebSocket transport and money (ante at deal, play bet at the play
decision, settle each seat at showdown). Works with a single seat too, so it
covers both "single" and "multiplayer".

v1: a play bet locks the seat (it waits for showdown); the only river decisions
are play (1x) or fold.
"""

from __future__ import annotations

import random
import time

from utils.casino_logic.side_bets import evaluate_hole_card_bonus
from utils.xtreme_holdem_game import RANKS, SUITS, PLAY_MULT, resolve_hand, resolve_side_bets
from utils.xtreme_tips import phase_tip

STAGE_NEXT = {"preflop": "flop", "flop": "river", "river": "showdown"}

# A triggered bonus wheel plays a ~4.2s animation on the winner's client
# (BonusWheel.tsx: 3.2s spin + 0.9s settle). While one is up, the next hand must
# not be dealt out from under them — so the showdown puts a hold on every seat
# that won a wheel and the table refuses to start until they clear.
#
# The client clears its own hold the moment its queue empties ("wheeldone"), so
# these numbers are only the backstop for a client that crashed, backgrounded
# (where timers are throttled) or never answered. Generous, but bounded: nobody
# gets to freeze the table forever.
WHEEL_SECONDS = 5.0
WHEEL_HOLD_SLACK = 3.0
MAX_WHEEL_HOLD = 20.0


class XtremeTable:
    def __init__(self, rng: random.Random | None = None):
        self.players: list[dict] = []
        self.stage = "waiting"  # waiting | preflop | flop | river | showdown
        self.dealer: list[dict] = []
        self.community: list[dict] = []
        self.deck: list[dict] = []
        self.hand_no = 0
        self._rng = rng or random

    # ── seating ─────────────────────────────────────────────────────────
    def seat(self, pid: str, name: str, uid: int, ante: int, trips: int = 0,
             hcb: int = 0, spades: int = 0, spin: int = 0, tips: bool = False) -> None:
        self.players.append({
            "pid": pid, "name": name, "uid": uid,
            "ante": int(ante), "blind": int(ante), "trips": int(trips),
            "hcb": int(hcb), "spades": int(spades), "spin": int(spin), "hcb_mult": 0,
            "hole": [], "play_bet": 0, "folded": False, "locked": False,
            "decided": False, "in_hand": False, "committed": 0, "result": None,
            "tips": bool(tips), "wheel_until": 0.0,
            # Tip frozen at the moment this seat committed (see decide()).
            "locked_tip": None, "locked_tip_stage": None,
        })

    def get(self, pid: str) -> dict | None:
        return next((p for p in self.players if p["pid"] == pid), None)

    def remove(self, pid: str) -> dict | None:
        seat = self.get(pid)
        if not seat:
            return None
        self.players.remove(seat)
        if self.stage not in ("waiting", "showdown") and not self._pending():
            self._advance()
        return seat

    def set_bet(self, pid: str, ante: int, trips: int,
                hcb: int = 0, spades: int = 0, spin: int = 0) -> None:
        seat = self.get(pid)
        if seat and self.stage in ("waiting", "showdown"):
            seat["ante"] = int(ante)
            seat["blind"] = int(ante)
            seat["trips"] = int(trips)
            seat["hcb"] = int(hcb)
            seat["spades"] = int(spades)
            seat["spin"] = int(spin)

    def set_tips(self, pid: str, on: bool) -> None:
        """Toggle per-player strategy tips (allowed any time — it only affects
        what the cog attaches to this player's own state payloads)."""
        seat = self.get(pid)
        if seat:
            seat["tips"] = bool(on)

    # ── bonus-wheel hold ─────────────────────────────────────────────────
    def wheel_holders(self, now: float | None = None) -> list[dict]:
        """Seats still owed their bonus-wheel animation. The next hand waits."""
        t = time.monotonic() if now is None else now
        return [p for p in self.players if p["wheel_until"] > t]

    def clear_wheel_hold(self, pid: str) -> None:
        """That client says its wheel queue has drained — release it early."""
        seat = self.get(pid)
        if seat:
            seat["wheel_until"] = 0.0

    def _hold_wheels(self, now: float | None = None) -> None:
        """Put a hold on every seat whose just-resolved hand triggered a wheel."""
        t = time.monotonic() if now is None else now
        for p in self.players:
            side = (p.get("result") or {}).get("side") or {}
            spins = sum(
                1 for key in ("spin", "wheel")
                if isinstance(side.get(key), dict) and side[key].get("triggered")
            )
            if spins:
                p["wheel_until"] = t + min(
                    MAX_WHEEL_HOLD, spins * WHEEL_SECONDS + WHEEL_HOLD_SLACK
                )

    # ── hand lifecycle ───────────────────────────────────────────────────
    def can_start(self) -> bool:
        """Seats and stage are ready for another hand. Says nothing about the
        wheel hold — the betting controls stay up during it, only the deal
        itself waits. Use can_deal() to actually start one."""
        return self.stage in ("waiting", "showdown") and any(p["ante"] > 0 for p in self.players)

    def can_deal(self, now: float | None = None) -> bool:
        return self.can_start() and not self.wheel_holders(now)

    def participants(self) -> list[dict]:
        """Seats that will be dealt in (ante > 0). The cog zeroes ante for seats
        that can't afford the buy-in before calling start_hand."""
        return [p for p in self.players if p["ante"] > 0]

    def start_hand(self) -> list[str]:
        if not self.can_deal():
            return []
        self.hand_no += 1
        self.stage = "preflop"
        self.deck = [{"rank": rk, "suit": s} for s in SUITS for rk in RANKS]
        self._rng.shuffle(self.deck)
        self.dealer = [self.deck.pop(), self.deck.pop()]
        self.community = [self.deck.pop() for _ in range(5)]
        dealt = []
        for p in self.players:
            p["play_bet"] = 0
            p["folded"] = False
            p["locked"] = False
            p["decided"] = False
            p["result"] = None
            p["committed"] = 0
            p["wheel_until"] = 0.0
            p["locked_tip"] = None
            p["locked_tip_stage"] = None
            p["in_hand"] = p["ante"] > 0
            if p["in_hand"]:
                p["hole"] = [self.deck.pop(), self.deck.pop()]
                p["committed"] = (p["ante"] + p["blind"] + p["trips"]
                                  + p["hcb"] + p["spades"] + p["spin"])
                p["hcb_mult"] = evaluate_hole_card_bonus(p["hole"][0], p["hole"][1]) if p["hcb"] else 0
                dealt.append(p["pid"])
            else:
                p["hole"] = []
                p["hcb_mult"] = 0
        return dealt

    def play_bet_for(self, seat: dict) -> int:
        return PLAY_MULT.get(self.stage, 0) * seat["ante"]

    def _tip_for(self, seat: dict) -> str | None:
        """This seat's strategy tip for the stage the table is on right now."""
        if not seat.get("hole"):
            return None
        return phase_tip(
            self.stage, seat["hole"], self._visible_community(),
            hcb_bet=seat.get("hcb", 0), hcb_mult=seat.get("hcb_mult", 0),
            ante=seat.get("ante", 0),
        )

    def tip_for(self, pid: str) -> tuple[str | None, str | None, bool]:
        """``(text, stage, locked)`` — the tip this seat should be shown.

        A seat that has committed keeps the tip it committed on (``locked``)
        for the rest of the hand; everyone else gets the live one for the
        current stage.
        """
        seat = self.get(pid)
        if not seat or not seat["in_hand"]:
            return None, None, False
        if seat.get("locked_tip"):
            return seat["locked_tip"], seat.get("locked_tip_stage"), True
        if self.stage not in ("preflop", "flop", "river") or seat["folded"]:
            return None, None, False
        return self._tip_for(seat), self.stage, False

    def decide(self, pid: str, decision: str) -> dict:
        if self.stage not in ("preflop", "flop", "river"):
            return {"ok": False, "error": "No decision phase active."}
        seat = self.get(pid)
        if not seat or not seat["in_hand"] or seat["folded"] or seat["locked"] or seat["decided"]:
            return {"ok": False, "error": "You have no pending decision."}

        if decision in ("play", "fold"):
            # Freeze the advice this seat was looking at when it committed.
            #
            # The table's stage keeps moving after a seat locks up (everyone
            # else still has 2x and 1x decisions to make), and the cog rebuilds
            # the live tip from `self.stage` on every broadcast — so without
            # this stamp a player who took the 4x would watch their pre-flop
            # read get replaced by flop and river advice they can no longer act
            # on. Stamped on the SEAT rather than held in the client because
            # the state is re-broadcast on reconnect (`_mp_reconnect`), and a
            # client-side freeze doesn't survive that.
            #
            # Computed here, before `_advance()` runs, so it is exactly the
            # text that was on screen: `phase_tip` is deterministic in the
            # cards, so it reproduces the broadcast string bit for bit.
            seat["locked_tip"] = self._tip_for(seat)
            seat["locked_tip_stage"] = self.stage

        if decision == "play":
            seat["play_bet"] = self.play_bet_for(seat)
            seat["committed"] += seat["play_bet"]
            seat["locked"] = True
            seat["decided"] = True
        elif decision == "check":
            if self.stage == "river":
                return {"ok": False, "error": "On the river you must play or fold."}
            seat["decided"] = True
        elif decision == "fold":
            seat["folded"] = True
            seat["decided"] = True
        else:
            return {"ok": False, "error": "Unknown decision."}

        if not self._pending():
            self._advance()
        return {"ok": True}

    def _pending(self) -> list[dict]:
        return [
            p for p in self.players
            if p["in_hand"] and not p["folded"] and not p["locked"] and not p["decided"]
        ]

    def _advance(self) -> None:
        # Cascade through stages: if every remaining seat is locked/folded there
        # are no more decisions, so run straight to showdown revealing the board.
        while True:
            nxt = STAGE_NEXT.get(self.stage, "showdown")
            if nxt == "showdown":
                self._showdown()
                return
            self.stage = nxt
            # Players who checked (active, not locked/folded) decide again.
            for p in self.players:
                if p["in_hand"] and not p["folded"] and not p["locked"]:
                    p["decided"] = False
            if self._pending():
                return

    def _showdown(self) -> None:
        self.stage = "showdown"
        for p in self.players:
            if not p["in_hand"]:
                continue
            res = resolve_hand(
                p["hole"], self.dealer, self.community,
                p["ante"], p["blind"], p["trips"], p["play_bet"], p["folded"],
            )
            side_net, side = resolve_side_bets(
                p["hole"], self.dealer, self.community,
                ante=p["ante"], hcb=p["hcb"], spades=p["spades"], spin=p["spin"],
                hcb_mult=p["hcb_mult"], folded=p["folded"],
                outcome=res["outcome"], player_rank=res["player_rank"], rng=self._rng,
            )
            p["result"] = {**res, "net": res["net"] + side_net, "side": side}
        self._hold_wheels()

    # ── serialization ─────────────────────────────────────────────────────
    def _visible_community(self) -> list[dict]:
        if self.stage == "preflop" or self.stage == "waiting":
            return []
        if self.stage == "flop":
            return self.community[:3]
        return self.community[:5]

    def state_for(self, pid: str) -> dict:
        seat = self.get(pid)
        showdown = self.stage == "showdown"
        players = []
        for p in self.players:
            row = {
                "pid": p["pid"], "name": p["name"], "ante": p["ante"], "trips": p["trips"],
                "hcb": p["hcb"], "spades": p["spades"], "spin": p["spin"],
                "in_hand": p["in_hand"], "folded": p["folded"], "locked": p["locked"],
                "decided": p["decided"], "play_bet": p["play_bet"],
            }
            if p["in_hand"]:
                # Everyone plays against the house, not each other, so hands are
                # open information at the table — friendlier for groups.
                row["hole"] = p["hole"]
            if showdown and p["in_hand"]:
                row["result"] = p["result"]
            players.append(row)

        st = {
            "stage": self.stage,
            "hand_no": self.hand_no,
            "community": self._visible_community(),
            "dealer": self.dealer if showdown else [{"rank": "?", "suit": "?"}, {"rank": "?", "suit": "?"}],
            "players": players,
            "you": pid,
            "your_hole": seat["hole"] if (seat and seat["in_hand"]) else [],
        }
        # This player's pending decision, if any.
        if seat and self.stage in ("preflop", "flop", "river") and seat["in_hand"] \
                and not seat["folded"] and not seat["locked"] and not seat["decided"]:
            st["your_decision"] = {
                "stage": self.stage,
                "play_bet": self.play_bet_for(seat),
                "can_check": self.stage != "river",
                "can_fold": self.stage == "river",
            }
        else:
            st["your_decision"] = None
        st["can_start"] = self.can_start()
        # Who the table is still waiting on for a bonus wheel, and for how much
        # longer at worst. The client disables Deal for that long — it carries a
        # deadline rather than a flag so the button re-enables on its own if the
        # holder's client dies and never sends "wheeldone".
        now = time.monotonic()
        holders = self.wheel_holders(now)
        st["wheel_wait"] = {
            "names": [p["name"] for p in holders],
            "ms": int((max(p["wheel_until"] for p in holders) - now) * 1000),
        } if holders else None
        return st
