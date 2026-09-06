"""Pure-Python Risk-style territory-conquest engine for the Discord Activity.

Single-player vs AI **and** multiplayer (2-5 players, any mix of humans/AI).
No networking, no balances: the cog (cogs/activity_api.py) owns WebSocket
transport and money (stakes/pot). This module owns the board, turn phases, and
the battle math.

Follows the conventions of utils/xtreme_table.py:
  * pure logic, injectable rng (``RiskGame(players, rng=random.Random(...))``)
  * ``state_for(pid)`` returns the full public board + your private bits
  * invalid actions return ``{"ok": False, "error": "..."}``; good ones ``{"ok": True, ...}``

Turn structure (one player active at a time):
    reinforce  -> place(pid, territory, n) until pool empty -> auto into attack
    attack     -> attack(pid, frm, to, dice); occupy(pid, n) after a conquest;
                  end_attack(pid) to move on
    fortify    -> fortify(pid, frm, to, n) (one move, connected chain); then
                  end_turn(pid) passes to the next living player

Simplifications (intentional, documented):
  * **Initial placement is automated.** Territories are dealt round-robin, then
    starting armies are spread semi-randomly (>=1 each) across owned territories.
    A real Risk draft is slow and bad for a quick Activity session, so we skip it.
  * **No Risk cards / no set trading.** Keeps sessions short and rules simple.
  * **Domination win threshold** (>=60% of territories, i.e. 25/42) ends the game
    early in addition to last-player-standing, for faster sessions. The cog uses
    the threshold; ``result()`` reports the winner either way.
"""

from __future__ import annotations

import random

from utils.risk_map import TERRITORIES, CONTINENTS, adjacent

# Classic starting-army table by player count. 2p is the common 40/40 variant.
STARTING_ARMIES = {2: 40, 3: 35, 4: 30, 5: 25}

TOTAL_TERRITORIES = len(TERRITORIES)  # 42
# Domination threshold for faster Activity sessions: control >=60% of the map.
# 42 * 0.60 = 25.2, so 25 territories is the "25+" the brief calls for.
DOMINATION_FRACTION = 0.60
DOMINATION_COUNT = 25

PHASE_REINFORCE = "reinforce"
PHASE_ATTACK = "attack"
PHASE_FORTIFY = "fortify"
PHASE_GAMEOVER = "gameover"


class RiskGame:
    def __init__(self, players: list[dict], rng: random.Random | None = None):
        if not (2 <= len(players) <= 5):
            raise ValueError("RiskGame requires 2-5 players")
        self._rng = rng or random.Random()

        # Player records (turn order = list order).
        self.players: list[dict] = []
        for p in players:
            self.players.append({
                "pid": str(p["pid"]),
                "name": p.get("name", str(p["pid"])),
                "uid": p.get("uid"),
                "is_ai": bool(p.get("is_ai", False)),
                "alive": True,
                "conquests": 0,
            })

        # Board: slug -> {"owner": pid, "armies": int}
        self.board: dict[str, dict] = {
            slug: {"owner": None, "armies": 0} for slug in TERRITORIES
        }

        self.phase = PHASE_REINFORCE
        self.turn_idx = 0            # index into self.players of current player
        self.pool = 0               # reinforcements left to place this turn
        self.conquered_this_turn = False  # earns nothing here (no cards) but tracked
        self.pending_occupy: dict | None = None  # set after a conquest
        self.fortified = False      # one fortify move per turn
        self.winner: str | None = None  # pid
        self.eliminated: list[str] = []  # pids, in elimination order
        self.last_battle: dict | None = None
        self.log: list[str] = []
        self.turn_count = 0

        self._deal_and_place()
        self._begin_reinforce()

    # ── setup ────────────────────────────────────────────────────────────
    def _deal_and_place(self) -> None:
        """Deal territories round-robin, then spread starting armies."""
        slugs = list(TERRITORIES.keys())
        self._rng.shuffle(slugs)
        n = len(self.players)
        # Round-robin assignment.
        for i, slug in enumerate(slugs):
            owner = self.players[i % n]["pid"]
            self.board[slug]["owner"] = owner
            self.board[slug]["armies"] = 1  # 1 army minimum on every owned terr

        start = STARTING_ARMIES[n]
        for p in self.players:
            owned = self.owned_territories(p["pid"])
            remaining = start - len(owned)  # already placed 1 each
            # Spread the rest semi-randomly across owned territories.
            for _ in range(max(0, remaining)):
                slug = self._rng.choice(owned)
                self.board[slug]["armies"] += 1
        self._log("Game start: territories dealt and armies placed.")

    # ── ownership / queries ───────────────────────────────────────────────
    def owned_territories(self, pid: str) -> list[str]:
        return [s for s, t in self.board.items() if t["owner"] == pid]

    def army_count(self, pid: str) -> int:
        return sum(t["armies"] for t in self.board.values() if t["owner"] == pid)

    def current_player(self) -> dict:
        return self.players[self.turn_idx]

    def _player(self, pid: str) -> dict | None:
        return next((p for p in self.players if p["pid"] == pid), None)

    def _alive_players(self) -> list[dict]:
        return [p for p in self.players if p["alive"]]

    def _log(self, msg: str) -> None:
        self.log.append(msg)

    # ── reinforcement income ──────────────────────────────────────────────
    def reinforcement_income(self, pid: str) -> int:
        owned = self.owned_territories(pid)
        base = max(3, len(owned) // 3)
        owned_set = set(owned)
        bonus = 0
        for cont in CONTINENTS.values():
            if all(m in owned_set for m in cont["members"]):
                bonus += cont["bonus"]
        return base + bonus

    def _begin_reinforce(self) -> None:
        self.phase = PHASE_REINFORCE
        self.conquered_this_turn = False
        self.pending_occupy = None
        self.fortified = False
        self.pool = self.reinforcement_income(self.current_player()["pid"])
        self.turn_count += 1
        self._log(f"{self.current_player()['name']} reinforces with {self.pool} armies.")

    # ── phase: reinforce ──────────────────────────────────────────────────
    def place(self, pid: str, territory: str, n: int) -> dict:
        if self.phase != PHASE_REINFORCE:
            return {"ok": False, "error": "Not the reinforce phase."}
        if pid != self.current_player()["pid"]:
            return {"ok": False, "error": "Not your turn."}
        n = int(n)
        if n <= 0:
            return {"ok": False, "error": "Must place at least 1 army."}
        if n > self.pool:
            return {"ok": False, "error": "Not enough armies in your pool."}
        t = self.board.get(territory)
        if not t or t["owner"] != pid:
            return {"ok": False, "error": "You don't own that territory."}
        t["armies"] += n
        self.pool -= n
        if self.pool == 0:
            self.phase = PHASE_ATTACK
            self._log(f"{self._player(pid)['name']} finished reinforcing.")
        return {"ok": True, "pool": self.pool, "phase": self.phase}

    # ── phase: attack ─────────────────────────────────────────────────────
    def attack(self, pid: str, frm: str, to: str, dice: int) -> dict:
        if self.phase != PHASE_ATTACK:
            return {"ok": False, "error": "Not the attack phase."}
        if pid != self.current_player()["pid"]:
            return {"ok": False, "error": "Not your turn."}
        if self.pending_occupy is not None:
            return {"ok": False, "error": "Resolve your conquest first (occupy)."}
        a = self.board.get(frm)
        d = self.board.get(to)
        if not a or not d:
            return {"ok": False, "error": "Unknown territory."}
        if a["owner"] != pid:
            return {"ok": False, "error": "You don't own the attacking territory."}
        if d["owner"] == pid:
            return {"ok": False, "error": "Can't attack your own territory."}
        if not adjacent(frm, to):
            return {"ok": False, "error": "Territories are not adjacent."}
        dice = int(dice)
        if dice < 1 or dice > 3:
            return {"ok": False, "error": "Attacker rolls 1-3 dice."}
        # Need that many SPARE armies (1 must stay behind).
        if a["armies"] - 1 < dice:
            return {"ok": False, "error": "Not enough armies to roll that many dice."}

        def_dice = min(2, d["armies"])
        att_rolls = sorted((self._rng.randint(1, 6) for _ in range(dice)), reverse=True)
        def_rolls = sorted((self._rng.randint(1, 6) for _ in range(def_dice)), reverse=True)

        att_losses = 0
        def_losses = 0
        for ar, dr in zip(att_rolls, def_rolls):
            if ar > dr:          # ties go to defender
                def_losses += 1
            else:
                att_losses += 1

        a["armies"] -= att_losses
        d["armies"] -= def_losses

        conquered = False
        if d["armies"] <= 0:
            conquered = True
            prev_owner = d["owner"]
            d["owner"] = pid
            d["armies"] = 0
            self.conquered_this_turn = True
            self._player(pid)["conquests"] += 1
            # Must move at least `dice` armies in (and at least 1). Set up a
            # pending occupy so the player/AI chooses how many to move.
            self.pending_occupy = {
                "frm": frm, "to": to, "min": dice,
                "max": a["armies"] - 1,
            }
            self._log(f"{self._player(pid)['name']} conquered {TERRITORIES[to]['name']}.")
            self._check_elimination(prev_owner)

        self.last_battle = {
            "frm": frm, "to": to,
            "att_dice": att_rolls, "def_dice": def_rolls,
            "att_losses": att_losses, "def_losses": def_losses,
            "conquered": conquered,
        }
        result = {"ok": True, "battle": self.last_battle, "conquered": conquered}
        if conquered:
            result["pending_occupy"] = dict(self.pending_occupy)
        if self.winner:
            result["winner"] = self.winner
        return result

    def occupy(self, pid: str, n: int) -> dict:
        """Move ``n`` armies from the attacking territory into the conquered one."""
        if self.pending_occupy is None:
            return {"ok": False, "error": "No conquest to occupy."}
        if pid != self.current_player()["pid"]:
            return {"ok": False, "error": "Not your turn."}
        po = self.pending_occupy
        n = int(n)
        if n < po["min"]:
            return {"ok": False, "error": f"Must move at least {po['min']} armies."}
        if n > po["max"]:
            return {"ok": False, "error": f"Can move at most {po['max']} armies."}
        a = self.board[po["frm"]]
        d = self.board[po["to"]]
        a["armies"] -= n
        d["armies"] += n
        self.pending_occupy = None
        return {"ok": True}

    def _check_elimination(self, pid: str | None) -> None:
        if pid is None:
            return
        p = self._player(pid)
        if p and p["alive"] and not self.owned_territories(pid):
            p["alive"] = False
            self.eliminated.append(pid)
            self._log(f"{p['name']} was eliminated.")
        self._check_win()

    def _check_win(self) -> None:
        if self.winner:
            return
        alive = self._alive_players()
        if len(alive) == 1:
            self.winner = alive[0]["pid"]
            self.phase = PHASE_GAMEOVER
            self._log(f"{alive[0]['name']} wins — last player standing.")
            return
        # Domination threshold.
        for p in alive:
            if len(self.owned_territories(p["pid"])) >= DOMINATION_COUNT:
                self.winner = p["pid"]
                self.phase = PHASE_GAMEOVER
                self._log(f"{p['name']} wins by domination ({DOMINATION_COUNT}+ territories).")
                return

    def end_attack(self, pid: str) -> dict:
        if self.phase != PHASE_ATTACK:
            return {"ok": False, "error": "Not the attack phase."}
        if pid != self.current_player()["pid"]:
            return {"ok": False, "error": "Not your turn."}
        if self.pending_occupy is not None:
            return {"ok": False, "error": "Resolve your conquest first (occupy)."}
        self.phase = PHASE_FORTIFY
        return {"ok": True, "phase": self.phase}

    # ── phase: fortify ────────────────────────────────────────────────────
    def _connected_through_owned(self, pid: str, frm: str, to: str) -> bool:
        """BFS through territories owned by ``pid`` from ``frm`` to ``to``."""
        if frm == to:
            return False
        seen = {frm}
        stack = [frm]
        while stack:
            cur = stack.pop()
            for nb in TERRITORIES[cur]["adj"]:
                if nb in seen:
                    continue
                if self.board[nb]["owner"] != pid:
                    continue
                if nb == to:
                    return True
                seen.add(nb)
                stack.append(nb)
        return False

    def fortify(self, pid: str, frm: str, to: str, n: int) -> dict:
        if self.phase != PHASE_FORTIFY:
            return {"ok": False, "error": "Not the fortify phase."}
        if pid != self.current_player()["pid"]:
            return {"ok": False, "error": "Not your turn."}
        if self.fortified:
            return {"ok": False, "error": "You have already fortified this turn."}
        a = self.board.get(frm)
        d = self.board.get(to)
        if not a or not d:
            return {"ok": False, "error": "Unknown territory."}
        if a["owner"] != pid or d["owner"] != pid:
            return {"ok": False, "error": "You must own both territories."}
        n = int(n)
        if n <= 0:
            return {"ok": False, "error": "Must move at least 1 army."}
        if a["armies"] - 1 < n:
            return {"ok": False, "error": "Must leave at least 1 army behind."}
        if not self._connected_through_owned(pid, frm, to):
            return {"ok": False, "error": "Territories are not connected through your land."}
        a["armies"] -= n
        d["armies"] += n
        self.fortified = True
        self._log(f"{self._player(pid)['name']} fortified {TERRITORIES[to]['name']}.")
        return {"ok": True}

    def end_turn(self, pid: str) -> dict:
        if self.phase not in (PHASE_ATTACK, PHASE_FORTIFY):
            return {"ok": False, "error": "Can't end turn now."}
        if pid != self.current_player()["pid"]:
            return {"ok": False, "error": "Not your turn."}
        if self.pending_occupy is not None:
            return {"ok": False, "error": "Resolve your conquest first (occupy)."}
        self._advance_turn()
        return {"ok": True, "current": self.current_player()["pid"], "phase": self.phase}

    def _advance_turn(self) -> None:
        if self.winner:
            self.phase = PHASE_GAMEOVER
            return
        # Move to the next living player.
        for _ in range(len(self.players)):
            self.turn_idx = (self.turn_idx + 1) % len(self.players)
            if self.players[self.turn_idx]["alive"]:
                break
        self._begin_reinforce()

    # ── AI ────────────────────────────────────────────────────────────────
    def _continent_progress(self, pid: str) -> dict[str, float]:
        """Fraction of each continent owned by pid (0..1)."""
        owned = set(self.owned_territories(pid))
        out = {}
        for slug, cont in CONTINENTS.items():
            members = cont["members"]
            out[slug] = sum(1 for m in members if m in owned) / len(members)
        return out

    def _border_territories(self, pid: str) -> list[str]:
        """Owned territories that touch an enemy."""
        out = []
        for s in self.owned_territories(pid):
            if any(self.board[nb]["owner"] != pid for nb in TERRITORIES[s]["adj"]):
                out.append(s)
        return out

    def take_ai_turn(self, pid: str) -> dict:
        """Run a complete reinforce/attack/fortify turn for an AI player.

        Heuristic, legal, and guaranteed to terminate (bounded loops).
        """
        if pid != self.current_player()["pid"]:
            return {"ok": False, "error": "Not your turn."}
        if self.phase == PHASE_GAMEOVER:
            return {"ok": False, "error": "Game over."}

        # ── reinforce: favour borders of nearly-complete continents ───────
        progress = self._continent_progress(pid)
        borders = self._border_territories(pid)
        if not borders:
            borders = self.owned_territories(pid)  # shouldn't happen, defensive

        def border_priority(slug: str) -> float:
            cont = TERRITORIES[slug]["continent"]
            # prefer continents we nearly own; tiebreak: fewer armies = needier
            return progress[cont] - 0.001 * self.board[slug]["armies"]

        while self.phase == PHASE_REINFORCE and self.pool > 0:
            borders.sort(key=border_priority, reverse=True)
            target = borders[0]
            self.place(pid, target, self.pool)  # dump pool on best border

        # ── attack: hit when attacker >= defender + 2 ─────────────────────
        # Bounded: cap total attacks to avoid any pathological loop.
        attacks = 0
        max_attacks = 60
        while self.phase == PHASE_ATTACK and attacks < max_attacks:
            move = self._ai_pick_attack(pid)
            if move is None:
                break
            frm, to = move
            spare = self.board[frm]["armies"] - 1
            dice = min(3, spare)
            res = self.attack(pid, frm, to, dice)
            attacks += 1
            if not res.get("ok"):
                break
            if res.get("conquered"):
                # Move most of the army in (leave a small garrison on frm).
                po = res["pending_occupy"]
                src_after = self.board[frm]["armies"]
                # leave 1 behind on source if it's still a border, else move max
                move_n = po["max"] if src_after <= 2 else max(po["min"], po["max"] - 1)
                move_n = max(po["min"], min(po["max"], move_n))
                self.occupy(pid, move_n)
            if self.winner:
                return {"ok": True, "winner": self.winner}
            # Stop attacking after a bad-luck streak from a given source: if the
            # source dropped below 2 it can't attack anyway; the picker handles it.

        if self.phase == PHASE_ATTACK:
            self.end_attack(pid)

        # ── fortify: shift from safest interior to weakest border ─────────
        if self.phase == PHASE_FORTIFY and not self.fortified:
            self._ai_fortify(pid)

        if self.phase in (PHASE_ATTACK, PHASE_FORTIFY):
            self.end_turn(pid)
        return {"ok": True, "winner": self.winner}

    def _ai_pick_attack(self, pid: str) -> tuple[str, str] | None:
        """Choose the best legal attack: attacker armies >= defender + 2.

        Prefers conquering territories that complete a continent or eliminate a
        weak neighbor (small defender). Returns (frm, to) or None.
        """
        best = None
        best_score = 0.0
        progress = self._continent_progress(pid)
        for frm in self.owned_territories(pid):
            a_armies = self.board[frm]["armies"]
            if a_armies < 3:  # need spare >= 2 to satisfy +2 rule comfortably
                continue
            for to in TERRITORIES[frm]["adj"]:
                d = self.board[to]
                if d["owner"] == pid:
                    continue
                if a_armies < d["armies"] + 2:
                    continue
                # Score: army advantage, plus bonus for advancing a continent we
                # nearly own, plus bonus for tiny defenders (easy pickings).
                cont = TERRITORIES[to]["continent"]
                score = (a_armies - d["armies"])
                score += progress[cont] * 5.0
                score += (3.0 / (d["armies"] + 1))
                if score > best_score:
                    best_score = score
                    best = (frm, to)
        return best

    def _ai_fortify(self, pid: str) -> None:
        """Move armies from the safest interior territory to the weakest border."""
        owned = self.owned_territories(pid)
        borders = set(self._border_territories(pid))
        interiors = [s for s in owned if s not in borders and self.board[s]["armies"] > 1]
        if not borders:
            return
        # weakest border = fewest armies but adjacent to most owned land (so it's
        # reachable) — keep it simple: pick min-army border.
        weakest = min(borders, key=lambda s: self.board[s]["armies"])
        # Source: prefer an interior with the most spare armies that connects.
        candidates = sorted(
            [s for s in interiors],
            key=lambda s: self.board[s]["armies"], reverse=True,
        )
        # Fall back to any owned (non-weakest) border with spare armies.
        if not candidates:
            candidates = sorted(
                [s for s in borders if s != weakest and self.board[s]["armies"] > 1],
                key=lambda s: self.board[s]["armies"], reverse=True,
            )
        for src in candidates:
            if self._connected_through_owned(pid, src, weakest):
                move_n = self.board[src]["armies"] - 1
                if move_n > 0:
                    self.fortify(pid, src, weakest, move_n)
                return

    # ── serialization ─────────────────────────────────────────────────────
    def state_for(self, pid: str) -> dict:
        cur = self.current_player()
        territories = {
            slug: {"owner": t["owner"], "armies": t["armies"]}
            for slug, t in self.board.items()
        }
        players = [
            {
                "pid": p["pid"], "name": p["name"], "uid": p["uid"],
                "is_ai": p["is_ai"], "alive": p["alive"],
                "territories": len(self.owned_territories(p["pid"])),
                "armies": self.army_count(p["pid"]),
                "conquests": p["conquests"],
            }
            for p in self.players
        ]
        return {
            "you": pid,
            "phase": self.phase,
            "current": cur["pid"],
            "your_turn": (pid == cur["pid"]),
            "your_pool": self.pool if (pid == cur["pid"] and self.phase == PHASE_REINFORCE) else 0,
            "pending_occupy": dict(self.pending_occupy) if (pid == cur["pid"] and self.pending_occupy) else None,
            "territories": territories,
            "players": players,
            "last_battle": self.last_battle,
            "log": list(self.log[-30:]),
            "winner": self.winner,
            "eliminated": list(self.eliminated),
            "turn_count": self.turn_count,
        }

    def result(self) -> dict | None:
        """At gameover, return {winner_uid, rankings}. None if still playing."""
        if not self.winner:
            return None
        winner = self._player(self.winner)
        # Rankings: winner first, then by reverse elimination order (last
        # eliminated ranks higher), then any other survivors by territory count.
        survivors = [p for p in self.players if p["alive"] and p["pid"] != self.winner]
        survivors.sort(key=lambda p: len(self.owned_territories(p["pid"])), reverse=True)
        elim_order = list(reversed(self.eliminated))  # last out = higher rank
        elim_players = [self._player(x) for x in elim_order]

        ordered = [winner] + survivors + elim_players
        rankings = [
            {
                "rank": i + 1,
                "pid": p["pid"], "name": p["name"], "uid": p["uid"],
                "territories": len(self.owned_territories(p["pid"])),
                "armies": self.army_count(p["pid"]),
                "conquests": p["conquests"],
            }
            for i, p in enumerate(ordered)
        ]
        return {"winner_uid": winner["uid"], "rankings": rankings}
