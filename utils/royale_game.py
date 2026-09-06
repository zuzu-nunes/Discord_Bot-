"""Pure-Python twin-stick battle-royale engine for the Discord Activity ("Bucks Royale").

A real-time, server-authoritative arena for up to 20 fighters (any mix of humans
and AI bots). Unlike the turn-based Activity games, the cog drives this with a
fixed-timestep ``tick(dt)`` loop and broadcasts ``snapshot()`` frames; clients
interpolate between frames. No networking, no balances, injectable rng for
deterministic tests — the cog (cogs/activity_api.py) owns the WebSocket arena,
the lobby, the antes/pot, spectators, and AI scheduling cadence.

Rules:
  * Fighters move with a normalised intent vector, aim freely, and fire the
    weapon they're holding (server resolves travelling bullets each tick).
  * A storm ring at the arena centre slowly shrinks; anyone outside it bleeds HP.
  * Weapon/heal pickups are scattered and respawn on a timer.
  * Last fighter standing wins. The cog pays the pot to the best-finishing
    *human* (placement 1 if a human survives; otherwise the human who lasted
    longest), so bots provide opposition but never take the pot.

Follows the conventions of utils/risk_game.py / utils/wrestling_game.py:
  * pure logic, injectable rng (``RoyaleGame(players, rng=random.Random(...))``)
  * invalid input is ignored / returns ``{"ok": False, "error": "..."}``; it never raises
  * ``snapshot()`` is the shared public state (positional arrays for compactness);
    ``private_for(pid)`` is each viewer's tiny private slice; ``result()`` is
    ``None`` until the match is over.
"""

from __future__ import annotations

import math
import random

# ── Arena & feel (units are arbitrary "world units"; the client scales them) ──
# A roomy arena + a no-damage landing grace keeps a full 20-fighter lobby from
# collapsing into an instant spawn-crossfire (the old 1600² map dropped everyone
# inside firing range at once). Time-to-kill is deliberately slow so a fight is
# a fight, not a one-burst delete.
ARENA_W = 2200
ARENA_H = 2200
PLAYER_R = 22          # fighter body radius (collision/hit)
MOVE_SPEED = 300.0     # units / second
DASH_SPEED_MULT = 2.6  # speed multiplier while dashing
DASH_TIME = 0.18       # seconds a dash burst lasts
DASH_CD = 3.0          # seconds between dashes
START_HP = 120
MAX_HP = 120

# Landing grace: no bullets, no storm damage — fighters spread out and grab loot
# before it's live. (The client shows a "GET READY → FIGHT!" countdown.)
GRACE_PERIOD = 6.0

# ── Storm (gentler & slower than before so matches breathe) ──
STORM_START_DELAY = 18.0   # grace before the ring starts closing
STORM_SHRINK_RATE = 30.0   # units / second the radius closes
STORM_MIN_R = 175.0        # smallest the safe zone gets
STORM_DPS = 8.0            # HP / second taken while outside the ring

# ── Weapons: dmg, fire interval (s), bullet speed (u/s), spread (rad), pellets, ttl (s) ──
# Damage is tuned down vs the first cut to lengthen time-to-kill.
WEAPONS: dict[str, dict] = {
    "pistol":  {"dmg": 10, "interval": 0.24, "speed": 760,  "spread": 0.02, "pellets": 1, "ttl": 1.1, "code": 0},
    "smg":     {"dmg": 6,  "interval": 0.13, "speed": 860,  "spread": 0.07, "pellets": 1, "ttl": 0.9, "code": 1},
    "shotgun": {"dmg": 7,  "interval": 0.85, "speed": 680,  "spread": 0.16, "pellets": 6, "ttl": 0.5, "code": 2},
    "rifle":   {"dmg": 20, "interval": 0.80, "speed": 1060, "spread": 0.006, "pellets": 1, "ttl": 1.3, "code": 3},
}
START_WEAPON = "pistol"
BULLET_R = 9
AI_FIRE_RANGE = 460    # bots only open up once a target is this close
AI_AIM_JITTER = 0.16   # radians of bot aim wobble (so bots aren't laser-accurate)
BOT_SPEED_MULT = 0.7   # bots move slower than the player — you're the agile one
BOT_FIRE_MULT = 1.7    # bots wait longer between shots (no machine-gun walls)
# Human aim assist: if you fire while pointed within this cone of an enemy, the
# shot snaps onto them, leads their movement, and gently homes. Bots get none of
# this — it levels a mouse against dead-on tracking bots.
ASSIST_CONE = 0.42     # radians (~24°)
ASSIST_RANGE = 900
HOMING_RATE = 2.0      # rad/s a human's assisted bullet can curve toward its target

# ── Pickups ──
PICKUP_R = 30
HEAL_AMOUNT = 42
MAX_PICKUPS = 9
PICKUP_RESPAWN = 8.0       # seconds to replace a taken pickup
PICKUP_KINDS = ("heal", "smg", "shotgun", "rifle")  # weighted toward heals below


class RoyaleGame:
    def __init__(self, players: list[dict], *, rng: random.Random | None = None):
        if len(players) < 2:
            raise ValueError("RoyaleGame needs at least 2 fighters")
        if len(players) > 20:
            raise ValueError("RoyaleGame supports at most 20 fighters")
        self._rng = rng or random.Random()

        self.fighters: list[dict] = []
        spawns = self._spawn_points(len(players))
        for i, p in enumerate(players):
            x, y = spawns[i]
            self.fighters.append({
                "pid": str(p["pid"]),
                "name": p.get("name", str(p["pid"])),
                "uid": p.get("uid"),
                "is_ai": bool(p.get("is_ai", False)),
                "x": x, "y": y, "vx": 0.0, "vy": 0.0,
                "aim": math.atan2(ARENA_H / 2 - y, ARENA_W / 2 - x),
                "hp": START_HP, "weapon": START_WEAPON,
                "alive": True, "kills": 0, "placement": None,
                "fire_cd": 0.0, "dash_cd": 0.0, "dash_t": 0.0,
                # latest input intent, applied each tick
                "intent": {"mx": 0.0, "my": 0.0, "aim": 0.0, "firing": False, "dash": False},
                "_ai_strafe": self._rng.choice((-1.0, 1.0)),
                "_ai_retarget": 0.0,
            })
        self._by_pid = {f["pid"]: f for f in self.fighters}

        self.bullets: list[dict] = []        # {x,y,vx,vy,owner,dmg,ttl}
        self.pickups: list[dict] = []        # {id,x,y,kind}
        self._pickup_seq = 0
        self._pickup_respawn_at = 0.0
        self.storm = {"cx": ARENA_W / 2, "cy": ARENA_H / 2, "r": self._initial_storm_r()}
        self.elapsed = 0.0
        self.phase = "playing"               # playing | over
        self.winner_pid: str | None = None   # last fighter alive (may be a bot)
        self._scatter_pickups()

    # ── setup helpers ──────────────────────────────────────────────────────
    @staticmethod
    def _initial_storm_r() -> float:
        # Cover the whole arena at the start (half-diagonal, plus a margin).
        return math.hypot(ARENA_W, ARENA_H) / 2 + 40

    def _spawn_points(self, n: int) -> list[tuple[float, float]]:
        cx, cy = ARENA_W / 2, ARENA_H / 2
        ring = min(ARENA_W, ARENA_H) / 2 - 120
        pts = []
        for i in range(n):
            a = (i / n) * math.tau + self._rng.uniform(-0.08, 0.08)
            r = ring + self._rng.uniform(-60, 0)
            pts.append((cx + r * math.cos(a), cy + r * math.sin(a)))
        return pts

    def _scatter_pickups(self) -> None:
        while len(self.pickups) < MAX_PICKUPS:
            self._spawn_one_pickup()

    def _spawn_one_pickup(self) -> None:
        self._pickup_seq += 1
        # Bias toward heals (index 0) so the arena isn't all guns.
        kind = self._rng.choices(PICKUP_KINDS, weights=(4, 2, 2, 1))[0]
        margin = 160
        self.pickups.append({
            "id": self._pickup_seq,
            "x": self._rng.uniform(margin, ARENA_W - margin),
            "y": self._rng.uniform(margin, ARENA_H - margin),
            "kind": kind,
        })

    # ── input (cog calls these between ticks) ──────────────────────────────
    def set_intent(self, pid: str, *, move=(0.0, 0.0), aim: float = 0.0,
                   firing: bool = False, dash: bool = False) -> dict:
        f = self._by_pid.get(str(pid))
        if not f or not f["alive"] or self.phase != "playing":
            return {"ok": False, "error": "Not an active fighter."}
        try:
            mx, my = float(move[0]), float(move[1])
        except (TypeError, ValueError, IndexError):
            mx, my = 0.0, 0.0
        mag = math.hypot(mx, my)
        if mag > 1.0:
            mx, my = mx / mag, my / mag
        f["intent"] = {"mx": mx, "my": my, "aim": float(aim),
                       "firing": bool(firing), "dash": bool(dash)}
        return {"ok": True}

    def eliminate(self, pid: str) -> None:
        """Knock a fighter out immediately (used when a human disconnects /
        forfeits). Awards them their placement and may end the match."""
        f = self._by_pid.get(str(pid))
        if not f or not f["alive"] or self.phase != "playing":
            return
        self._kill(f, attacker=None)
        self._check_win()

    # ── the loop ───────────────────────────────────────────────────────────
    def tick(self, dt: float) -> None:
        if self.phase != "playing":
            return
        dt = max(0.0, min(float(dt), 0.1))  # clamp to absorb scheduler jitter
        if dt == 0.0:
            return
        self.elapsed += dt
        self._ai_think(dt)
        self._move(dt)
        self._fire(dt)
        self._advance_bullets(dt)
        self._storm_step(dt)
        self._pickup_step(dt)
        self._check_win()

    def _move(self, dt: float) -> None:
        for f in self.fighters:
            if not f["alive"]:
                continue
            f["fire_cd"] = max(0.0, f["fire_cd"] - dt)
            f["dash_cd"] = max(0.0, f["dash_cd"] - dt)
            it = f["intent"]
            speed = MOVE_SPEED * BOT_SPEED_MULT if f["is_ai"] else MOVE_SPEED
            if f["dash_t"] > 0:
                f["dash_t"] = max(0.0, f["dash_t"] - dt)
                speed *= DASH_SPEED_MULT
            elif it["dash"] and f["dash_cd"] <= 0 and (it["mx"] or it["my"]):
                f["dash_t"] = DASH_TIME
                f["dash_cd"] = DASH_CD
                speed *= DASH_SPEED_MULT
            f["vx"], f["vy"] = it["mx"] * speed, it["my"] * speed
            f["x"] = _clamp(f["x"] + f["vx"] * dt, PLAYER_R, ARENA_W - PLAYER_R)
            f["y"] = _clamp(f["y"] + f["vy"] * dt, PLAYER_R, ARENA_H - PLAYER_R)
            f["aim"] = it["aim"]

    def _combat_live(self) -> bool:
        return self.elapsed >= GRACE_PERIOD

    def _fire(self, dt: float) -> None:
        if not self._combat_live():
            return  # weapons are cold during the landing grace
        for f in self.fighters:
            if not f["alive"] or not f["intent"]["firing"] or f["fire_cd"] > 0:
                continue
            w = WEAPONS[f["weapon"]]
            f["fire_cd"] = w["interval"] * (BOT_FIRE_MULT if f["is_ai"] else 1.0)
            if f["is_ai"]:
                base_aim, lock = f["aim"], None
            else:
                base_aim, lock = self._assist_aim(f, f["aim"], w)
            for _ in range(w["pellets"]):
                a = base_aim + self._rng.uniform(-w["spread"], w["spread"])
                self.bullets.append({
                    "x": f["x"] + math.cos(a) * (PLAYER_R + 2),
                    "y": f["y"] + math.sin(a) * (PLAYER_R + 2),
                    "vx": math.cos(a) * w["speed"], "vy": math.sin(a) * w["speed"],
                    "owner": f["pid"], "dmg": w["dmg"], "ttl": w["ttl"],
                    # only the assisted (locked) pellet homes, and only on a single target
                    "homing": lock["pid"] if lock else None,
                })

    def _advance_bullets(self, dt: float) -> None:
        live: list[dict] = []
        rsum2 = (PLAYER_R + BULLET_R) ** 2
        for b in self.bullets:
            # Light homing for a human's assisted shot: curve toward the locked
            # target (capped turn rate) so a near-miss still tracks and connects.
            tpid = b.get("homing")
            if tpid is not None:
                tgt = self._by_pid.get(tpid)
                if tgt and tgt["alive"]:
                    desired = math.atan2(tgt["y"] - b["y"], tgt["x"] - b["x"])
                    cur = math.atan2(b["vy"], b["vx"])
                    turn = _ang_norm(desired - cur)
                    cap = HOMING_RATE * dt
                    cur += max(-cap, min(cap, turn))
                    spd = math.hypot(b["vx"], b["vy"])
                    b["vx"], b["vy"] = math.cos(cur) * spd, math.sin(cur) * spd
            x0, y0 = b["x"], b["y"]
            x1, y1 = x0 + b["vx"] * dt, y0 + b["vy"] * dt
            b["x"], b["y"] = x1, y1
            b["ttl"] -= dt
            if b["ttl"] <= 0 or not (0 <= x1 <= ARENA_W) or not (0 <= y1 <= ARENA_H):
                continue
            # Swept hit test against the WHOLE step (x0,y0)->(x1,y1): a fast round
            # (rifle ≈70u per tick) would otherwise skip clean past a ~31u target.
            hit = None
            for f in self.fighters:
                if not f["alive"] or f["pid"] == b["owner"]:
                    continue
                if _seg_point_dist2(x0, y0, x1, y1, f["x"], f["y"]) <= rsum2:
                    hit = f
                    break
            if hit is None:
                live.append(b)
                continue
            hit["hp"] -= b["dmg"]
            if hit["hp"] <= 0:
                attacker = self._by_pid.get(b["owner"])
                self._kill(hit, attacker=attacker)
            # bullet is consumed on hit (not appended)
        self.bullets = live

    def _assist_aim(self, f: dict, aim: float, w: dict):
        """For human shooters: if `aim` is within ASSIST_CONE of an enemy, return
        (leading_aim, that_enemy) — aim at where they'll be when the round lands,
        and hand back the target so the bullet can home. Otherwise (aim, None)."""
        best, best_diff = None, ASSIST_CONE
        for e in self.fighters:
            if e is f or not e["alive"]:
                continue
            dx, dy = e["x"] - f["x"], e["y"] - f["y"]
            d = math.hypot(dx, dy)
            if d < 1 or d > ASSIST_RANGE:
                continue
            diff = abs(_ang_norm(math.atan2(dy, dx) - aim))
            if diff < best_diff:
                best, best_diff = (e, d), diff
        if best is None:
            return aim, None
        e, d = best
        t = d / w["speed"]                       # time for the round to reach them
        px, py = e["x"] + e["vx"] * t, e["y"] + e["vy"] * t
        return math.atan2(py - f["y"], px - f["x"]), e

    def _storm_step(self, dt: float) -> None:
        if self.elapsed > STORM_START_DELAY and self.storm["r"] > STORM_MIN_R:
            self.storm["r"] = max(STORM_MIN_R, self.storm["r"] - STORM_SHRINK_RATE * dt)
        r = self.storm["r"]
        for f in self.fighters:
            if not f["alive"]:
                continue
            d = math.hypot(f["x"] - self.storm["cx"], f["y"] - self.storm["cy"])
            if d > r:
                f["hp"] -= STORM_DPS * dt
                if f["hp"] <= 0:
                    self._kill(f, attacker=None)

    def _pickup_step(self, dt: float) -> None:
        remaining: list[dict] = []
        took = False
        for pk in self.pickups:
            grabbed = False
            for f in self.fighters:
                if not f["alive"]:
                    continue
                if (f["x"] - pk["x"]) ** 2 + (f["y"] - pk["y"]) ** 2 <= (PLAYER_R + PICKUP_R) ** 2:
                    self._apply_pickup(f, pk["kind"])
                    grabbed = True
                    took = True
                    break
            if not grabbed:
                remaining.append(pk)
        self.pickups = remaining
        if took and self._pickup_respawn_at <= 0:
            self._pickup_respawn_at = PICKUP_RESPAWN
        if self._pickup_respawn_at > 0:
            self._pickup_respawn_at -= dt
            if self._pickup_respawn_at <= 0 and len(self.pickups) < MAX_PICKUPS:
                self._spawn_one_pickup()

    @staticmethod
    def _apply_pickup(f: dict, kind: str) -> None:
        if kind == "heal":
            f["hp"] = min(MAX_HP, f["hp"] + HEAL_AMOUNT)
        elif kind in WEAPONS:
            f["weapon"] = kind

    # ── kills / placement / win ────────────────────────────────────────────
    def _kill(self, f: dict, *, attacker: dict | None) -> None:
        if not f["alive"]:
            return
        f["alive"] = False
        f["hp"] = 0
        alive_after = sum(1 for g in self.fighters if g["alive"])
        f["placement"] = alive_after + 1  # last to die before you = your place
        if attacker is not None and attacker is not f and attacker["alive"]:
            attacker["kills"] += 1

    def _check_win(self) -> None:
        if self.phase == "over":
            return
        alive = [f for f in self.fighters if f["alive"]]
        humans_alive = any(f for f in alive if not f["is_ai"])
        if len(alive) <= 1 or not humans_alive:
            self.phase = "over"
            if len(alive) == 1:
                alive[0]["placement"] = 1
                self.winner_pid = alive[0]["pid"]
            elif alive:
                # No humans left but >1 bot — pick the bot leader for display.
                self.winner_pid = alive[0]["pid"]

    @property
    def over(self) -> bool:
        return self.phase == "over"

    def _best_human(self) -> dict | None:
        humans = [f for f in self.fighters if not f["is_ai"] and f["uid"] is not None]
        if not humans:
            return None
        # Smallest placement = best finish; survivors (placement set in _check_win)
        # rank ahead of anyone still un-eliminated mid-match (placement None).
        return min(humans, key=lambda f: (f["placement"] if f["placement"] else 10 ** 9))

    def result(self) -> dict | None:
        if self.phase != "over":
            return None
        rankings = sorted(
            self.fighters,
            key=lambda f: (f["placement"] if f["placement"] else 10 ** 9, -f["kills"]),
        )
        best = self._best_human()
        return {
            "winner_pid": self.winner_pid,
            "human_winner_pid": best["pid"] if best else None,
            "winner_uid": best["uid"] if best else None,
            "rankings": [
                {"rank": i + 1, "pid": f["pid"], "name": f["name"], "uid": f["uid"],
                 "is_ai": f["is_ai"], "placement": f["placement"], "kills": f["kills"]}
                for i, f in enumerate(rankings)
            ],
        }

    # ── AI ───────────────────────────────────────────────────────────────
    def _ai_think(self, dt: float) -> None:
        cx, cy, r = self.storm["cx"], self.storm["cy"], self.storm["r"]
        live = self._combat_live()
        for f in self.fighters:
            if not f["alive"] or not f["is_ai"]:
                continue
            # Landing grace: spread out and grab loot, don't fight yet.
            if not live:
                pk = self._nearest_pickup(f)
                if pk is not None:
                    f["intent"] = {"mx": pk[0], "my": pk[1], "aim": f["aim"], "firing": False, "dash": False}
                else:
                    ox, oy = _unit(f["x"] - cx, f["y"] - cy)  # drift outward to disperse
                    f["intent"] = {"mx": ox, "my": oy, "aim": f["aim"], "firing": False, "dash": False}
                continue
            f["_ai_retarget"] -= dt
            if f["_ai_retarget"] <= 0:
                f["_ai_retarget"] = self._rng.uniform(0.6, 1.4)
                f["_ai_strafe"] = self._rng.choice((-1.0, 1.0))
            dist_center = math.hypot(f["x"] - cx, f["y"] - cy)
            target = self._nearest_enemy(f)
            mx = my = 0.0
            aim = f["aim"]
            firing = False
            # Always aim at and shoot the nearest enemy in range — even while
            # repositioning — so a tight final circle is a firefight, not a
            # standoff. Movement is decided separately below.
            if target is not None:
                dx, dy = target["x"] - f["x"], target["y"] - f["y"]
                d = math.hypot(dx, dy) or 1.0
                aim = math.atan2(dy, dx) + self._rng.uniform(-AI_AIM_JITTER, AI_AIM_JITTER)
                ux, uy = dx / d, dy / d
                firing = d < AI_FIRE_RANGE
                if d > 340:           # close the gap
                    mx, my = ux, uy
                elif d < 180:         # back off a touch
                    mx, my = -ux, -uy
                else:                 # strafe at preferred range
                    mx, my = -uy * f["_ai_strafe"], ux * f["_ai_strafe"]
            # Storm avoidance overrides *movement* (not firing) when near the edge.
            if dist_center > r - PLAYER_R * 2:
                mx, my = _unit(cx - f["x"], cy - f["y"])
            f["intent"] = {"mx": mx, "my": my, "aim": aim, "firing": firing, "dash": False}

    def _nearest_pickup(self, f: dict):
        best, bd = None, float("inf")
        for pk in self.pickups:
            d = (pk["x"] - f["x"]) ** 2 + (pk["y"] - f["y"]) ** 2
            if d < bd:
                best, bd = pk, d
        if best is None:
            return None
        return _unit(best["x"] - f["x"], best["y"] - f["y"])

    def _nearest_enemy(self, me: dict) -> dict | None:
        best, bd = None, float("inf")
        for f in self.fighters:
            if f is me or not f["alive"]:
                continue
            d = (f["x"] - me["x"]) ** 2 + (f["y"] - me["y"]) ** 2
            if d < bd:
                best, bd = f, d
        return best

    # ── serialization ──────────────────────────────────────────────────────
    def index_of(self, pid: str) -> int | None:
        for i, f in enumerate(self.fighters):
            if f["pid"] == pid:
                return i
        return None

    def snapshot(self) -> dict:
        """Shared public state. Big arrays are index-aligned & positional to keep
        frames small (the cog stamps `seq`/`server_now` and per-client `you`)."""
        idx = {f["pid"]: i for i, f in enumerate(self.fighters)}
        return {
            "phase": self.phase,
            "arena": [ARENA_W, ARENA_H],
            "names": [f["name"] for f in self.fighters],
            "uids": [f["uid"] for f in self.fighters],
            "bots": [1 if f["is_ai"] else 0 for f in self.fighters],
            # [x, y, angle, hp, weapon_code, alive]
            "players": [
                [round(f["x"], 1), round(f["y"], 1), round(f["aim"], 3),
                 max(0, round(f["hp"])), WEAPONS[f["weapon"]]["code"], 1 if f["alive"] else 0]
                for f in self.fighters
            ],
            # [x, y, vx, vy, ownerIdx] — velocity lets the client extrapolate the
            # straight-line path smoothly between 8Hz frames; ownerIdx colours your shots.
            "bullets": [[round(b["x"], 1), round(b["y"], 1), round(b["vx"]), round(b["vy"]),
                         idx.get(b["owner"], -1)] for b in self.bullets],
            "storm": {"cx": self.storm["cx"], "cy": self.storm["cy"], "r": round(self.storm["r"], 1)},
            "pickups": [[pk["id"], round(pk["x"], 1), round(pk["y"], 1), pk["kind"]] for pk in self.pickups],
            "kills": [f["kills"] for f in self.fighters],
            "placements": [f["placement"] for f in self.fighters],
            "alive_count": sum(1 for f in self.fighters if f["alive"]),
            "human_alive_count": sum(1 for f in self.fighters if f["alive"] and not f["is_ai"]),
            "winner_pid": self.winner_pid,
            "elapsed": round(self.elapsed, 2),
            "grace_remaining": round(max(0.0, GRACE_PERIOD - self.elapsed), 2),
        }

    def private_for(self, pid: str) -> dict:
        i = self.index_of(pid)
        f = self.fighters[i] if i is not None else None
        return {
            "you": i,
            "you_dead": (f is not None and not f["alive"]),
            "placement": f["placement"] if f else None,
        }

    def state_for(self, pid: str) -> dict:
        return {**self.snapshot(), **self.private_for(pid)}


def _clamp(v: float, lo: float, hi: float) -> float:
    return lo if v < lo else hi if v > hi else v


def _unit(dx: float, dy: float) -> tuple[float, float]:
    d = math.hypot(dx, dy)
    return (0.0, 0.0) if d == 0 else (dx / d, dy / d)


def _ang_norm(a: float) -> float:
    """Normalise an angle difference to [-pi, pi]."""
    while a > math.pi:
        a -= math.tau
    while a < -math.pi:
        a += math.tau
    return a


def _seg_point_dist2(ax: float, ay: float, bx: float, by: float, px: float, py: float) -> float:
    """Squared distance from point P to the segment AB (for swept bullet hits)."""
    dx, dy = bx - ax, by - ay
    l2 = dx * dx + dy * dy
    if l2 == 0.0:
        return (px - ax) ** 2 + (py - ay) ** 2
    t = ((px - ax) * dx + (py - ay) * dy) / l2
    t = 0.0 if t < 0.0 else 1.0 if t > 1.0 else t
    cx, cy = ax + t * dx, ay + t * dy
    return (px - cx) ** 2 + (py - cy) ** 2
