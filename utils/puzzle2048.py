"""Daily 2048 puzzle. Pure logic.

Standard 2048 on a 4x4 board. Deterministic per ``seed`` string so everyone
playing the same daily puzzle gets the same tile sequence.

Determinism
-----------
The seed string is hashed with SHA-256; the integer digest seeds a private
``random.Random``. All randomness (starting tiles, spawns, spawn values) draws
from that generator, so a given seed always yields an identical game.

Request/response game like ``utils/mines_game.py``: ``state()`` serializer and
``{"ok": False, "error": ...}`` on invalid (no-op) moves.

Move trace
----------
After each valid move, ``state()["trace"]`` is a list describing tile motion for
client animation. Each entry is::

    {"from": [r, c], "to": [r, c], "merged": bool}

``from`` is the tile's pre-move cell, ``to`` is its post-move cell, and ``merged``
is True for the tile that landed on top of an equal tile (the absorbed tile is
not listed separately — the surviving cell is the merge target). The newly
spawned tile is reported via ``state()["last_spawn"] = [r, c]``.
"""

from __future__ import annotations

import hashlib
import random

SIZE = 4

# Tile value -> Bucks reward, for the cog's once-per-day milestone ladder.
MILESTONES: dict[int, int] = {512: 200, 1024: 600, 2048: 2000}


def _seed_to_int(seed: str) -> int:
    return int.from_bytes(hashlib.sha256(seed.encode("utf-8")).digest(), "big")


class Game2048:
    def __init__(self, seed: str):
        self.seed = seed
        self._rng = random.Random(_seed_to_int(seed))
        self.board = [[0] * SIZE for _ in range(SIZE)]
        self.score = 0
        self.move_count = 0
        self.game_over = False
        self.last_spawn: tuple[int, int] | None = None
        self.trace: list[dict] = []
        # two starting tiles
        self._spawn()
        self._spawn()

    # --- spawning -------------------------------------------------------
    def _empty_cells(self) -> list[tuple[int, int]]:
        return [(r, c) for r in range(SIZE) for c in range(SIZE) if self.board[r][c] == 0]

    def _spawn(self) -> None:
        empties = self._empty_cells()
        if not empties:
            self.last_spawn = None
            return
        r, c = self._rng.choice(empties)
        self.board[r][c] = 4 if self._rng.random() < 0.10 else 2
        self.last_spawn = (r, c)

    # --- movement core --------------------------------------------------
    def _compress_line(self, cells: list[tuple[int, int, int]]) -> tuple[list[int], int, list[dict]]:
        """Slide+merge one line.

        ``cells`` is a list of ``(value, r, c)`` ordered from the move's leading
        edge inward. Returns ``(new_values, gained_score, moves)`` where
        ``new_values`` is the resulting line (length SIZE, padded with 0s toward
        the trailing edge) and ``moves`` are trace entries keyed by original
        (r, c) cells.
        """
        tiles = [(v, r, c) for (v, r, c) in cells if v != 0]
        out: list[int] = []
        moves: list[dict] = []
        gained = 0
        i = 0
        while i < len(tiles):
            v, r, c = tiles[i]
            dest = len(out)  # index in the output line this tile lands at
            if i + 1 < len(tiles) and tiles[i + 1][0] == v:
                # merge with next tile
                v2, r2, c2 = tiles[i + 1]
                merged_val = v * 2
                out.append(merged_val)
                gained += merged_val
                moves.append({"from": (r, c), "to_idx": dest, "merged": False})
                moves.append({"from": (r2, c2), "to_idx": dest, "merged": True})
                i += 2
            else:
                out.append(v)
                moves.append({"from": (r, c), "to_idx": dest, "merged": False})
                i += 1
        line = out + [0] * (SIZE - len(out))
        return line, gained, moves

    def _lines_for(self, direction: str) -> list[list[tuple[int, int]]]:
        """Return the list of lines as ordered (r, c) cells from leading edge inward."""
        lines: list[list[tuple[int, int]]] = []
        if direction == "left":
            for r in range(SIZE):
                lines.append([(r, c) for c in range(SIZE)])
        elif direction == "right":
            for r in range(SIZE):
                lines.append([(r, c) for c in range(SIZE - 1, -1, -1)])
        elif direction == "up":
            for c in range(SIZE):
                lines.append([(r, c) for r in range(SIZE)])
        elif direction == "down":
            for c in range(SIZE):
                lines.append([(r, c) for r in range(SIZE - 1, -1, -1)])
        else:
            raise ValueError(f"bad direction: {direction}")
        return lines

    def move(self, direction: str) -> dict:
        if self.game_over:
            return {"ok": False, "error": "Game over."}
        if direction not in ("up", "down", "left", "right"):
            return {"ok": False, "error": "Invalid direction."}

        lines = self._lines_for(direction)
        new_board = [[0] * SIZE for _ in range(SIZE)]
        gained = 0
        trace: list[dict] = []
        changed = False

        for cells in lines:
            valued = [(self.board[r][c], r, c) for (r, c) in cells]
            line, line_gain, moves = self._compress_line(valued)
            gained += line_gain
            # write back into new_board along the same ordered cells
            for pos, (r, c) in enumerate(cells):
                new_board[r][c] = line[pos]
                if line[pos] != self.board[r][c]:
                    changed = True
            # resolve to_idx -> actual destination cell, build trace
            for mv in moves:
                fr = mv["from"]
                to_cell = cells[mv["to_idx"]]
                if fr != to_cell or mv["merged"]:
                    changed = True
                trace.append({"from": [fr[0], fr[1]], "to": [to_cell[0], to_cell[1]], "merged": mv["merged"]})

        if not changed:
            return {"ok": False, "error": "No tiles moved."}

        self.board = new_board
        self.score += gained
        self.move_count += 1
        self.trace = trace
        self._spawn()
        if not self._has_move():
            self.game_over = True
        return {"ok": True}

    # --- status helpers -------------------------------------------------
    def highest(self) -> int:
        return max(max(row) for row in self.board)

    def _has_move(self) -> bool:
        if self._empty_cells():
            return True
        for r in range(SIZE):
            for c in range(SIZE):
                v = self.board[r][c]
                if c + 1 < SIZE and self.board[r][c + 1] == v:
                    return True
                if r + 1 < SIZE and self.board[r + 1][c] == v:
                    return True
        return False

    # --- serialization --------------------------------------------------
    def state(self) -> dict:
        return {
            "board": [row[:] for row in self.board],
            "score": self.score,
            "highest": self.highest(),
            "move_count": self.move_count,
            "game_over": self.game_over,
            "last_spawn": list(self.last_spawn) if self.last_spawn is not None else None,
            "trace": self.trace,
        }
