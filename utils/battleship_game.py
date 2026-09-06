"""Pure-Python 1v1 Battleship engine for the Discord bot / Activity.

Pure game logic (no networking / no balances): the cog handles transport and
money. Follows ``utils/xtreme_table.py`` conventions:

  * injectable RNG (``BattleshipGame(rng=...)``) for deterministic tests,
  * ``state_for(pid)`` returns a player-scoped view that HIDES the opponent's
    un-hit ship positions (you only ever see your own ships + the shots that
    have landed on the board),
  * invalid actions return ``{"ok": False, "error": ...}`` rather than raising.

Classic rules. The fleet is the standard 5 ships on a 10x10 grid. Coordinates
are ``(row, col)`` integer pairs in ``0..9``.

Turn rule choice: turns ALTERNATE after every shot — a hit does NOT grant an
extra shot. This is the classic Milton-Bradley rule and keeps the engine simple
and symmetric. (The "hit = shoot again" Salvo variant is intentionally NOT
implemented.)
"""

from __future__ import annotations

import random

GRID = 10

# ship_key -> (display_name, length)
FLEET = {
    "carrier": ("Carrier", 5),
    "battleship": ("Battleship", 4),
    "cruiser": ("Cruiser", 3),
    "submarine": ("Submarine", 3),
    "destroyer": ("Destroyer", 2),
}
SHIP_KEYS = frozenset(FLEET)


def _in_bounds(row: int, col: int) -> bool:
    return 0 <= row < GRID and 0 <= col < GRID


def _ship_cells(row: int, col: int, length: int, direction: str) -> list[tuple[int, int]]:
    """Cells a ship occupies. 'h' grows along columns, 'v' along rows."""
    if direction == "h":
        return [(row, col + i) for i in range(length)]
    return [(row + i, col) for i in range(length)]


class BattleshipGame:
    def __init__(self, rng: random.Random | None = None):
        self._rng = rng or random
        self.players: list[dict] = []
        self.phase = "waiting"  # waiting | placement | battle | gameover
        self.turn: str | None = None  # pid whose turn it is (battle phase)
        self.winner: str | None = None  # pid of winner
        self.last_shot: dict | None = None
        self.log: list[str] = []

    # ── seating ─────────────────────────────────────────────────────────
    def seat(self, pid: str, name: str, uid: int) -> dict:
        """Seat a player. Two seats flips phase waiting -> placement."""
        if self.get(pid):
            return {"ok": False, "error": "Already seated."}
        if len(self.players) >= 2:
            return {"ok": False, "error": "Game is full."}
        self.players.append({
            "pid": pid,
            "name": name,
            "uid": int(uid),
            # ships: list of {key, name, cells:[(r,c)], hits:set((r,c)), sunk:bool}
            "ships": [],
            "placed": False,
            # shots taken BY this player onto the opponent's board:
            #   (r,c) -> "hit" | "miss"
            "shots": {},
            "shots_taken": 0,
        })
        if len(self.players) == 2:
            self.phase = "placement"
            self.log.append("Both players seated — place your ships.")
        return {"ok": True}

    def get(self, pid: str) -> dict | None:
        return next((p for p in self.players if p["pid"] == pid), None)

    def _opponent(self, pid: str) -> dict | None:
        return next((p for p in self.players if p["pid"] != pid), None)

    # ── placement ───────────────────────────────────────────────────────
    def _build_ships(self, specs: list[dict]) -> dict:
        """Validate a full-fleet placement spec. Returns {"ok":..} or error."""
        if not isinstance(specs, list):
            return {"ok": False, "error": "Ships must be a list."}
        keys_seen = []
        ships = []
        occupied: dict[tuple[int, int], str] = {}
        for spec in specs:
            try:
                key = str(spec["ship"]).lower()
                row = int(spec["row"])
                col = int(spec["col"])
                direction = str(spec["dir"]).lower()
            except (KeyError, TypeError, ValueError):
                return {"ok": False, "error": "Each ship needs ship, row, col, dir."}
            if key not in SHIP_KEYS:
                return {"ok": False, "error": f"Unknown ship '{key}'."}
            if direction not in ("h", "v"):
                return {"ok": False, "error": "dir must be 'h' or 'v'."}
            keys_seen.append(key)
            name, length = FLEET[key]
            cells = _ship_cells(row, col, length, direction)
            for (r, c) in cells:
                if not _in_bounds(r, c):
                    return {"ok": False, "error": f"{name} is out of bounds."}
                if (r, c) in occupied:
                    return {"ok": False, "error": f"{name} overlaps {occupied[(r, c)]}."}
            for cell in cells:
                occupied[cell] = name
            ships.append({
                "key": key, "name": name,
                "cells": cells, "hits": set(), "sunk": False,
            })
        # exactly the full fleet, each ship exactly once
        if sorted(keys_seen) != sorted(SHIP_KEYS):
            return {"ok": False, "error": "Must place exactly one of each of the 5 ships."}
        return {"ok": True, "ships": ships}

    def place_ships(self, pid: str, ships: list[dict]) -> dict:
        if self.phase != "placement":
            return {"ok": False, "error": "Not in placement phase."}
        seat = self.get(pid)
        if not seat:
            return {"ok": False, "error": "You are not in this game."}
        if seat["placed"]:
            return {"ok": False, "error": "You already placed your ships."}
        built = self._build_ships(ships)
        if not built["ok"]:
            return built
        seat["ships"] = built["ships"]
        seat["placed"] = True
        self.log.append(f"{seat['name']} placed their fleet.")
        self._maybe_start_battle()
        return {"ok": True}

    def auto_place(self, pid: str) -> dict:
        """Place a random valid layout for the player."""
        if self.phase != "placement":
            return {"ok": False, "error": "Not in placement phase."}
        seat = self.get(pid)
        if not seat:
            return {"ok": False, "error": "You are not in this game."}
        if seat["placed"]:
            return {"ok": False, "error": "You already placed your ships."}
        layout = self._random_layout()
        return self.place_ships(pid, layout)

    def _random_layout(self) -> list[dict]:
        """Generate a guaranteed-valid full-fleet placement spec."""
        occupied: set[tuple[int, int]] = set()
        specs: list[dict] = []
        # place longest first — easier to fit
        for key in sorted(SHIP_KEYS, key=lambda k: -FLEET[k][1]):
            _name, length = FLEET[key]
            while True:
                direction = self._rng.choice(("h", "v"))
                if direction == "h":
                    row = self._rng.randint(0, GRID - 1)
                    col = self._rng.randint(0, GRID - length)
                else:
                    row = self._rng.randint(0, GRID - length)
                    col = self._rng.randint(0, GRID - 1)
                cells = _ship_cells(row, col, length, direction)
                if any(cell in occupied for cell in cells):
                    continue
                occupied.update(cells)
                specs.append({"ship": key, "row": row, "col": col, "dir": direction})
                break
        return specs

    def _maybe_start_battle(self) -> None:
        if len(self.players) == 2 and all(p["placed"] for p in self.players):
            self.phase = "battle"
            starter = self._rng.choice(self.players)
            self.turn = starter["pid"]
            self.log.append(f"Battle begins — {starter['name']} fires first.")

    # ── battle ──────────────────────────────────────────────────────────
    def fire(self, pid: str, row: int, col: int) -> dict:
        if self.phase != "battle":
            return {"ok": False, "error": "Not in battle phase."}
        if self.turn != pid:
            return {"ok": False, "error": "Not your turn."}
        try:
            row, col = int(row), int(col)
        except (TypeError, ValueError):
            return {"ok": False, "error": "Coordinates must be integers."}
        if not _in_bounds(row, col):
            return {"ok": False, "error": "Shot is out of bounds."}
        seat = self.get(pid)
        if (row, col) in seat["shots"]:
            return {"ok": False, "error": "You already fired there.", "already": True}

        opp = self._opponent(pid)
        seat["shots_taken"] += 1
        hit = False
        sunk_name: str | None = None
        for ship in opp["ships"]:
            if (row, col) in ship["cells"]:
                hit = True
                ship["hits"].add((row, col))
                if not ship["sunk"] and len(ship["hits"]) == len(ship["cells"]):
                    ship["sunk"] = True
                    sunk_name = ship["name"]
                break

        seat["shots"][(row, col)] = "hit" if hit else "miss"
        self.last_shot = {
            "by": pid, "row": row, "col": col,
            "hit": hit, "sunk": sunk_name,
        }
        if sunk_name:
            self.log.append(f"{seat['name']} sank {opp['name']}'s {sunk_name}!")
        elif hit:
            self.log.append(f"{seat['name']} scored a hit at ({row},{col}).")
        else:
            self.log.append(f"{seat['name']} missed at ({row},{col}).")

        result = {
            "ok": True, "hit": hit, "sunk": sunk_name,
            "already": False, "row": row, "col": col,
        }

        if all(s["sunk"] for s in opp["ships"]):
            self.phase = "gameover"
            self.winner = pid
            self.turn = None
            self.log.append(f"{seat['name']} wins — enemy fleet destroyed!")
            result["gameover"] = True
        else:
            # Classic rule: turn alternates after every shot, hit or miss.
            self.turn = opp["pid"]
            result["gameover"] = False
        return result

    # ── exit ────────────────────────────────────────────────────────────
    def remove(self, pid: str) -> dict:
        """Mid-game departure: the other player wins by forfeit. The engine just
        records the winner; the cog handles money / cleanup."""
        seat = self.get(pid)
        if not seat:
            return {"ok": False, "error": "You are not in this game."}
        opp = self._opponent(pid)
        if self.phase != "gameover" and opp is not None:
            self.winner = opp["pid"]
            self.phase = "gameover"
            self.turn = None
            self.log.append(f"{seat['name']} forfeited — {opp['name']} wins.")
        elif opp is None:
            # no opponent to award; just tear down
            self.phase = "gameover"
            self.turn = None
        return {"ok": True, "winner": self.winner}

    # ── serialization ───────────────────────────────────────────────────
    def _fleet_status(self, seat: dict) -> list[dict]:
        return [
            {
                "key": s["key"], "name": s["name"],
                "length": len(s["cells"]),
                "hits": len(s["hits"]), "sunk": s["sunk"],
            }
            for s in seat["ships"]
        ]

    def _your_board(self, seat: dict) -> list[list[str | None]]:
        """Your own grid: your ships overlaid with the opponent's shots.
        Cell values: None (empty water), "miss" (opp missed here),
        "ship" (your ship, un-hit), "hit" (your ship, hit)."""
        board: list[list[str | None]] = [[None] * GRID for _ in range(GRID)]
        opp = self._opponent(seat["pid"])
        for ship in seat["ships"]:
            for (r, c) in ship["cells"]:
                board[r][c] = "hit" if (r, c) in ship["hits"] else "ship"
        if opp:
            for (r, c), kind in opp["shots"].items():
                if kind == "miss":
                    board[r][c] = "miss"
                # hits already marked via ship hits above
        return board

    def _enemy_board(self, seat: dict, reveal: bool) -> list[list[str | None]]:
        """The opponent's grid as YOU can see it: only your own shots.
        Cell values: None (unknown), "miss", "hit", "sunk".
        Un-hit enemy ships are NEVER shown until gameover (reveal=True)."""
        board: list[list[str | None]] = [[None] * GRID for _ in range(GRID)]
        opp = self._opponent(seat["pid"])
        for (r, c), kind in seat["shots"].items():
            board[r][c] = kind  # "hit" or "miss"
        if opp:
            # upgrade fully-sunk ship cells to "sunk" markers
            for ship in opp["ships"]:
                if ship["sunk"]:
                    for (r, c) in ship["cells"]:
                        board[r][c] = "sunk"
            if reveal:
                for ship in opp["ships"]:
                    for (r, c) in ship["cells"]:
                        if board[r][c] is None:
                            board[r][c] = "ship"
        return board

    def state_for(self, pid: str) -> dict:
        seat = self.get(pid)
        if not seat:
            return {"ok": False, "error": "You are not in this game."}
        opp = self._opponent(pid)
        reveal = self.phase == "gameover"

        enemy_fleet_sunk = []
        if opp:
            enemy_fleet_sunk = [
                {"key": s["key"], "name": s["name"]}
                for s in opp["ships"] if s["sunk"]
            ]

        return {
            "phase": self.phase,
            "you": pid,
            "your_name": seat["name"],
            "opponent": opp["pid"] if opp else None,
            "opponent_name": opp["name"] if opp else None,
            "your_board": self._your_board(seat),
            "enemy_board": self._enemy_board(seat, reveal),
            "your_fleet": self._fleet_status(seat),
            "enemy_fleet_sunk": enemy_fleet_sunk,
            "placed": {p["pid"]: p["placed"] for p in self.players},
            "turn": self.turn,
            "your_turn": self.turn == pid,
            "last_shot": self.last_shot,
            "winner": self.winner,
            "log": list(self.log),
        }

    def result(self) -> dict | None:
        """Final result, or None if not over."""
        if self.phase != "gameover" or self.winner is None:
            return None
        winner = self.get(self.winner)
        loser = self._opponent(self.winner)
        return {
            "winner_uid": winner["uid"] if winner else None,
            "loser_uid": loser["uid"] if loser else None,
            "shots_taken": {p["pid"]: p["shots_taken"] for p in self.players},
        }
