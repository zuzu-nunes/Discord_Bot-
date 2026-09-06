"""Pure-Python asymmetric prop-hunt engine for the Discord Activity ("Hide & Hunt").

A real-time, server-authoritative furnished room. Players split into two teams
that swap each round:

  * PROPS disguise as a piece of furniture and hide among identical decoys.
    They can creep around (moving is the tell — real decoys don't move) and are
    forced to "taunt" on a timer, pinging their location. They score for every
    second they survive the hunt, plus a bonus for lasting the whole round.
  * HUNTERS roam the room with limited HP and shoot objects they suspect. Tag a
    prop → it's found and you score; shoot an innocent decoy → you take damage.
    Run out of HP and you're out for the round.

Two rounds; teams swap so everyone plays both sides. The cog (cogs/activity_api.py)
owns the WebSocket room, the antes/pot (pot split weighted by score), AI cadence
and spectators. This module owns the room, movement/collision, disguises, the
shoot resolution, taunts, the round/phase clock and scoring.

Conventions match utils/royale_game.py / utils/risk_game.py: pure logic,
injectable rng, ``tick(dt)`` advances the sim, actions return
``{"ok": bool, "error"?}`` (never raise), ``snapshot()`` is shared public state,
``private_for(pid)`` is each viewer's slice, ``result()`` is ``None`` until over.
"""

from __future__ import annotations

import math
import random

ROOM_W = 1600
ROOM_H = 1040
PLAYER_R = 18

# Interior collision blocks (the border is handled by clamping). [x, y, w, h]
# A loose four-quadrant layout joined by central corridors — more nooks to sweep
# with a flashlight, more corners for a prop to lurk in.
WALLS: list[list[int]] = [
    [780, 120, 40, 300],     # upper vertical divider (gap into the central crossing)
    [780, 620, 40, 300],     # lower vertical divider
    [120, 500, 300, 40],     # left horizontal divider
    [1180, 500, 300, 40],    # right horizontal divider
    [720, 470, 160, 100],    # central island counter
    [150, 150, 70, 200],     # corner shelves
    [1380, 150, 70, 200],
    [150, 690, 70, 200],
    [1380, 690, 70, 200],
]

KINDS = ("crate", "barrel", "chair", "plant", "lamp", "stool")

# Round/scoring tuning.
HIDE_SECONDS = 14.0
HUNT_SECONDS = 85.0
INTER_SECONDS = 6.0
TAUNT_INTERVAL = 26.0
TOTAL_ROUNDS = 2
HUNTER_HP = 100
WRONG_SHOT_DMG = 22      # ~5 bad shots and a hunter is out
SHOOT_CD = 0.5
SHOOT_RANGE = 150        # must get close to tag an object
PROP_SPEED = 100.0
HUNTER_SPEED = 150.0
BOT_DETECT = 340.0       # how close a bot hunter must get before it "spots" a prop
DISGUISE_CD = 7.0        # cooldown on re-disguising mid-hunt
FOUND_POINTS = 18        # hunter: per prop tagged
SURVIVE_RATE = 0.5       # prop: points / second survived during the hunt
SURVIVE_BONUS = 25       # prop: lasted the whole round
PING_TTL = 3.0
FOUND_FX_TTL = 1.5


def _build_decoys() -> list[dict]:
    """Deterministic furniture layout (fixed seed → identical every match, so
    the client and fairness are stable). Dense clusters of same-kind decoys give
    props a real crowd to blend into across all four quadrants."""
    r = random.Random(771)
    clusters = [
        ("crate", 320, 260, 5), ("barrel", 1300, 260, 5),
        ("chair", 320, 820, 5), ("plant", 1300, 820, 5),
        ("lamp", 980, 230, 4), ("stool", 620, 830, 4),
        ("crate", 350, 640, 3), ("barrel", 1250, 640, 3),
        ("plant", 560, 540, 3), ("stool", 1040, 540, 3),
    ]
    decoys: list[dict] = []
    i = 0
    for kind, cx, cy, n in clusters:
        for _ in range(n):
            decoys.append({"id": f"d{i}", "kind": kind,
                           "x": cx + r.uniform(-90, 90), "y": cy + r.uniform(-65, 65)})
            i += 1
    return decoys


ROOM_DECOYS = _build_decoys()


class PropHuntGame:
    def __init__(self, players: list[dict], *, rng: random.Random | None = None):
        if len(players) < 2:
            raise ValueError("PropHuntGame needs at least 2 players")
        if len(players) > 12:
            raise ValueError("PropHuntGame supports at most 12 players")
        self._rng = rng or random.Random()

        self.players: list[dict] = []
        for p in players:
            self.players.append({
                "pid": str(p["pid"]), "name": p.get("name", str(p["pid"])),
                "uid": p.get("uid"), "is_ai": bool(p.get("is_ai", False)),
                "role": "prop", "x": ROOM_W / 2, "y": ROOM_H / 2,
                "hp": HUNTER_HP, "alive": True, "disguise": KINDS[0],
                "score": 0.0, "shoot_cd": 0.0, "disguise_cd": 0.0, "angle": 0.0,
                "aim": 0.0, "intent": {"mx": 0.0, "my": 0.0},
                "_ai_target": None, "_ai_t": 0.0, "_shot": set(),
                "_px": ROOM_W / 2, "_py": ROOM_H / 2, "_stuck": 0.0, "_patrol_until": 0.0,
            })
        self._by_pid = {p["pid"]: p for p in self.players}

        # Random (but stable) round-1 team split; swapped each round. Shuffle a
        # copy so the prop/hunter sides don't just track seating order every game.
        order = list(self.players)
        self._rng.shuffle(order)
        half = max(1, len(order) // 2)
        self._round1_props = {p["pid"] for p in order[:half]}

        self.round_no = 1
        self.total_rounds = TOTAL_ROUNDS
        self.elapsed = 0.0
        self.phase = "hiding"          # hiding | hunting | intermission | over
        self.phase_until = HIDE_SECONDS
        self.last_taunt = 0.0
        self.pings: list[dict] = []    # {x,y,ttl}
        self.found_fx: list[dict] = [] # {x,y,ttl}
        self.winner_pid: str | None = None

        self._assign_roles()

    # ── round / role management ────────────────────────────────────────────
    def _props_this_round(self) -> set[str]:
        # Round 1: the first-half group props. Even rounds: the other group.
        if self.round_no % 2 == 1:
            return self._round1_props
        return {p["pid"] for p in self.players if p["pid"] not in self._round1_props}

    def _assign_roles(self) -> None:
        props = self._props_this_round()
        for p in self.players:
            p["role"] = "prop" if p["pid"] in props else "hunter"
            p["hp"] = HUNTER_HP
            p["alive"] = True
            p["shoot_cd"] = 0.0
            p["disguise_cd"] = 0.0
            p["_shot"] = set()
            p["_ai_target"] = None
            p["_px"], p["_py"] = p["x"], p["y"]
            p["_stuck"] = 0.0
            p["_patrol_until"] = 0.0
            p["intent"] = {"mx": 0.0, "my": 0.0}
            if p["role"] == "prop":
                p["disguise"] = self._rng.choice(KINDS)
                p["x"], p["y"] = self._spawn_prop()
            else:
                p["x"], p["y"] = self._spawn_hunter()

    def _spawn_prop(self) -> tuple[float, float]:
        for _ in range(40):
            x = self._rng.uniform(120, ROOM_W - 120)
            y = self._rng.uniform(120, ROOM_H - 120)
            if self._free(x, y):
                return x, y
        return ROOM_W / 2, ROOM_H / 2

    def _spawn_hunter(self) -> tuple[float, float]:
        # Enter from the bottom-centre "doorway".
        return ROOM_W / 2 + self._rng.uniform(-60, 60), ROOM_H - 60

    # ── input ──────────────────────────────────────────────────────────────
    def set_intent(self, pid: str, *, move=(0.0, 0.0), aim=None) -> dict:
        p = self._by_pid.get(str(pid))
        if not p or not p["alive"] or self.phase == "over":
            return {"ok": False, "error": "Not active."}
        try:
            mx, my = float(move[0]), float(move[1])
        except (TypeError, ValueError, IndexError):
            mx, my = 0.0, 0.0
        mag = math.hypot(mx, my)
        if mag > 1.0:
            mx, my = mx / mag, my / mag
        p["intent"] = {"mx": mx, "my": my}
        # Hunters aim their flashlight/shot with the cursor; their facing tracks
        # that aim even while standing still. Props face the way they creep.
        if aim is not None and p["role"] == "hunter":
            try:
                p["aim"] = float(aim)
                p["angle"] = float(aim)
            except (TypeError, ValueError):
                pass
        return {"ok": True}

    def disguise(self, pid: str, kind: str) -> dict:
        p = self._by_pid.get(str(pid))
        if not p or p["role"] != "prop":
            return {"ok": False, "error": "Only props can disguise."}
        if kind not in KINDS:
            return {"ok": False, "error": "Unknown prop."}
        if self.phase == "hiding":
            p["disguise"] = kind            # free swaps while setting up
            return {"ok": True}
        if self.phase == "hunting":
            if p["disguise_cd"] > 0:
                return {"ok": False, "error": "Re-disguise on cooldown."}
            p["disguise"] = kind            # risky on-the-fly morph (it's a tell!)
            p["disguise_cd"] = DISGUISE_CD
            return {"ok": True}
        return {"ok": False, "error": "You can't change disguise right now."}

    def shoot_object(self, pid: str, object_id: str) -> dict:
        h = self._by_pid.get(str(pid))
        if not h or h["role"] != "hunter" or not h["alive"]:
            return {"ok": False, "error": "You're not a hunter."}
        if self.phase != "hunting":
            return {"ok": False, "error": "Hold your fire — the hunt hasn't started."}
        if h["shoot_cd"] > 0:
            return {"ok": False, "error": "Reloading…"}
        target = self._object_pos(object_id)
        if target is None:
            return {"ok": False, "error": "Nothing there."}
        tx, ty = target
        if math.hypot(tx - h["x"], ty - h["y"]) > SHOOT_RANGE:
            return {"ok": False, "error": "Too far — get closer."}
        h["shoot_cd"] = SHOOT_CD
        prop = self._by_pid.get(str(object_id))
        if prop is not None and prop["role"] == "prop" and prop["alive"]:
            prop["alive"] = False                      # found!
            h["score"] += FOUND_POINTS
            self.found_fx.append({"x": prop["x"], "y": prop["y"], "ttl": FOUND_FX_TTL})
            return {"ok": True, "hit": True}
        # Shot an innocent decoy — take the penalty.
        h["hp"] -= WRONG_SHOT_DMG
        if h["hp"] <= 0:
            h["hp"] = 0
            h["alive"] = False
        return {"ok": True, "hit": False}

    def _object_pos(self, object_id: str) -> tuple[float, float] | None:
        for d in ROOM_DECOYS:
            if d["id"] == object_id:
                return d["x"], d["y"]
        p = self._by_pid.get(str(object_id))
        if p is not None and p["role"] == "prop" and p["alive"]:
            return p["x"], p["y"]
        return None

    # ── the loop ───────────────────────────────────────────────────────────
    def tick(self, dt: float) -> None:
        if self.phase == "over":
            return
        dt = max(0.0, min(float(dt), 0.1))
        if dt == 0.0:
            return
        self.elapsed += dt
        self._ai_think(dt)
        self._move(dt)
        self._decay(dt)
        if self.phase == "hiding":
            if self.elapsed >= self.phase_until:
                self.phase = "hunting"
                self.phase_until = self.elapsed + HUNT_SECONDS
                self.last_taunt = self.elapsed
        elif self.phase == "hunting":
            for p in self.players:
                if p["role"] == "prop" and p["alive"]:
                    p["score"] += SURVIVE_RATE * dt
            self._maybe_taunt()
            if self._round_over():
                self._end_round()
        elif self.phase == "intermission":
            if self.elapsed >= self.phase_until:
                self._next_round()

    def _move(self, dt: float) -> None:
        for p in self.players:
            p["shoot_cd"] = max(0.0, p["shoot_cd"] - dt)
            p["disguise_cd"] = max(0.0, p["disguise_cd"] - dt)
            if not p["alive"]:
                continue
            # Hunters are frozen until the hunt begins; props may always creep.
            if p["role"] == "hunter" and self.phase != "hunting":
                continue
            it = p["intent"]
            if not it["mx"] and not it["my"]:
                continue
            speed = PROP_SPEED if p["role"] == "prop" else HUNTER_SPEED
            # Props face the way they move (a creeping crate is the tell);
            # hunters keep facing their cursor aim (set in set_intent).
            if p["role"] == "prop":
                p["angle"] = math.atan2(it["my"], it["mx"])
            nx = p["x"] + it["mx"] * speed * dt
            ny = p["y"] + it["my"] * speed * dt
            p["x"], p["y"] = self._resolve(p["x"], p["y"], nx, ny)

    def _decay(self, dt: float) -> None:
        for lst in (self.pings, self.found_fx):
            for e in lst:
                e["ttl"] -= dt
            lst[:] = [e for e in lst if e["ttl"] > 0]

    def _maybe_taunt(self) -> None:
        if self.elapsed - self.last_taunt >= TAUNT_INTERVAL:
            self.last_taunt = self.elapsed
            for p in self.players:
                if p["role"] == "prop" and p["alive"]:
                    self.pings.append({"x": p["x"], "y": p["y"], "ttl": PING_TTL})

    def _round_over(self) -> bool:
        props_left = any(p["role"] == "prop" and p["alive"] for p in self.players)
        hunters_left = any(p["role"] == "hunter" and p["alive"] for p in self.players)
        return (not props_left) or (not hunters_left) or self.elapsed >= self.phase_until

    def _end_round(self) -> None:
        for p in self.players:
            if p["role"] == "prop" and p["alive"]:
                p["score"] += SURVIVE_BONUS   # lasted the whole hunt
        if self.round_no >= self.total_rounds:
            self.phase = "over"
            self._finalize()
        else:
            self.phase = "intermission"
            self.phase_until = self.elapsed + INTER_SECONDS

    def _next_round(self) -> None:
        self.round_no += 1
        self._assign_roles()
        self.pings.clear()
        self.found_fx.clear()
        self.phase = "hiding"
        self.phase_until = self.elapsed + HIDE_SECONDS

    def _finalize(self) -> None:
        humans = [p for p in self.players if not p["is_ai"] and p["uid"] is not None]
        pool = humans or self.players
        best = max(pool, key=lambda p: p["score"], default=None)
        self.winner_pid = best["pid"] if best else None

    @property
    def over(self) -> bool:
        return self.phase == "over"

    def result(self) -> dict | None:
        if self.phase != "over":
            return None
        ranked = sorted(self.players, key=lambda p: -p["score"])
        scores = {p["uid"]: int(round(p["score"]))
                  for p in self.players if not p["is_ai"] and p["uid"] is not None}
        best = max((p for p in self.players if not p["is_ai"] and p["uid"] is not None),
                   key=lambda p: p["score"], default=None)
        return {
            "winner_pid": self.winner_pid,
            "winner_uid": best["uid"] if best else None,
            "scores": scores,
            "rankings": [
                {"rank": i + 1, "pid": p["pid"], "name": p["name"], "uid": p["uid"],
                 "is_ai": p["is_ai"], "score": int(round(p["score"]))}
                for i, p in enumerate(ranked)
            ],
        }

    # ── collision helpers ────────────────────────────────────────────────
    def _free(self, x: float, y: float) -> bool:
        if not (PLAYER_R <= x <= ROOM_W - PLAYER_R and PLAYER_R <= y <= ROOM_H - PLAYER_R):
            return False
        for wx, wy, ww, wh in WALLS:
            if wx - PLAYER_R <= x <= wx + ww + PLAYER_R and wy - PLAYER_R <= y <= wy + wh + PLAYER_R:
                return False
        return True

    def _resolve(self, x: float, y: float, nx: float, ny: float) -> tuple[float, float]:
        # Move on each axis independently so you slide along walls instead of sticking.
        cx = _clamp(nx, PLAYER_R, ROOM_W - PLAYER_R)
        if not self._free(cx, y):
            cx = x
        cy = _clamp(ny, PLAYER_R, ROOM_H - PLAYER_R)
        if not self._free(cx, cy):
            cy = y
        return cx, cy

    # ── AI ─────────────────────────────────────────────────────────────────
    def _ai_think(self, dt: float) -> None:
        for p in self.players:
            if not p["is_ai"] or not p["alive"]:
                continue
            if p["role"] == "prop":
                self._ai_prop(p, dt)
            else:
                self._ai_hunter(p, dt)

    def _ai_prop(self, p: dict, dt: float) -> None:
        if self.phase == "hiding":
            # Drift toward a hiding spot, then settle.
            if p["_ai_target"] is None:
                p["_ai_target"] = self._spawn_prop()
            tx, ty = p["_ai_target"]
            dx, dy = tx - p["x"], ty - p["y"]
            if math.hypot(dx, dy) < 14:
                p["intent"] = {"mx": 0.0, "my": 0.0}
            else:
                p["intent"] = _unit(dx, dy)
        else:
            # During the hunt, freeze (moving is the tell). Occasional twitch.
            p["intent"] = {"mx": 0.0, "my": 0.0}

    def _ai_hunter(self, p: dict, dt: float) -> None:
        if self.phase != "hunting":
            p["intent"] = {"mx": 0.0, "my": 0.0}
            return
        # Stuck detection: these bots steer in straight lines (no pathfinding), so
        # a prop tucked behind the central island used to make every hunter jam
        # against the wall and huddle. If we wanted to move last tick but barely
        # did, treat it as jammed → reroute to a new waypoint and ignore the
        # prop-lock briefly so we go *around* the obstacle.
        wanted = abs(p["intent"]["mx"]) + abs(p["intent"]["my"]) > 0.01
        moved = math.hypot(p["x"] - p["_px"], p["y"] - p["_py"])
        p["_px"], p["_py"] = p["x"], p["y"]
        if wanted and moved < 0.8:
            p["_stuck"] += dt
        else:
            p["_stuck"] = 0.0
        if p["_stuck"] > 0.45:
            p["_ai_target"] = self._patrol_point()
            p["_patrol_until"] = self.elapsed + 1.6  # escape the jam before re-locking
            p["_stuck"] = 0.0

        forced_patrol = self.elapsed < p["_patrol_until"]
        prop = None if forced_patrol else self._nearest_alive_prop(p)
        if prop is not None:
            dx, dy = prop["x"] - p["x"], prop["y"] - p["y"]
            d = math.hypot(dx, dy)
            if d < BOT_DETECT:
                if d <= SHOOT_RANGE - 12:
                    p["intent"] = {"mx": 0.0, "my": 0.0}
                    if p["shoot_cd"] <= 0:
                        self.shoot_object(p["pid"], prop["pid"])
                else:
                    p["intent"] = _unit(dx, dy)
                return
        # Search: roam toward a waypoint, re-picking one when reached.
        tgt = p["_ai_target"]
        if tgt is None or math.hypot(tgt[0] - p["x"], tgt[1] - p["y"]) < 40:
            p["_ai_target"] = self._patrol_point()
            tgt = p["_ai_target"]
        p["intent"] = _unit(tgt[0] - p["x"], tgt[1] - p["y"])

    def _patrol_point(self) -> tuple[float, float]:
        """A random reachable spot, biased toward the room's edges/corners so
        hunters fan out and sweep instead of clumping in the middle."""
        for _ in range(30):
            edge = self._rng.random() < 0.7
            if edge:
                x = self._rng.choice((self._rng.uniform(110, 360), self._rng.uniform(ROOM_W - 360, ROOM_W - 110)))
                y = self._rng.uniform(110, ROOM_H - 110)
                if self._rng.random() < 0.5:
                    x, y = self._rng.uniform(110, ROOM_W - 110), \
                        self._rng.choice((self._rng.uniform(110, 360), self._rng.uniform(ROOM_H - 360, ROOM_H - 110)))
            else:
                x = self._rng.uniform(110, ROOM_W - 110)
                y = self._rng.uniform(110, ROOM_H - 110)
            if self._free(x, y):
                return x, y
        return ROOM_W / 2, ROOM_H / 2

    def _nearest_alive_prop(self, p: dict):
        best, bd = None, float("inf")
        for o in self.players:
            if o["role"] == "prop" and o["alive"]:
                dist = (o["x"] - p["x"]) ** 2 + (o["y"] - p["y"]) ** 2
                if dist < bd:
                    best, bd = o, dist
        return best

    # ── serialization ──────────────────────────────────────────────────────
    def _objects(self) -> list[list]:
        """Decoys + alive disguised props, indistinguishable to hunters."""
        objs = [[d["id"], round(d["x"], 1), round(d["y"], 1), d["kind"]] for d in ROOM_DECOYS]
        for p in self.players:
            if p["role"] == "prop" and p["alive"]:
                objs.append([p["pid"], round(p["x"], 1), round(p["y"], 1), p["disguise"]])
        return objs

    def snapshot(self) -> dict:
        props = [p for p in self.players if p["role"] == "prop"]
        return {
            "phase": self.phase,
            "round_no": self.round_no,
            "total_rounds": self.total_rounds,
            "room": {"w": ROOM_W, "h": ROOM_H, "walls": WALLS},
            "objects": self._objects(),
            "hunters": [
                {"pid": h["pid"], "name": h["name"], "uid": h["uid"],
                 "x": round(h["x"], 1), "y": round(h["y"], 1),
                 "angle": round(h["angle"], 2), "hp": max(0, round(h["hp"])), "alive": h["alive"]}
                for h in self.players if h["role"] == "hunter"
            ],
            "pings": [[round(e["x"], 1), round(e["y"], 1), round(e["ttl"], 2)] for e in self.pings],
            "found_fx": [[round(e["x"], 1), round(e["y"], 1)] for e in self.found_fx],
            "phase_remaining": round(max(0.0, self.phase_until - self.elapsed), 1),
            "prop_count": len(props),
            "found_count": sum(1 for p in props if not p["alive"]),
            "scores": [
                {"pid": p["pid"], "name": p["name"], "uid": p["uid"], "is_ai": p["is_ai"],
                 "role": p["role"], "score": int(round(p["score"])), "alive": p["alive"]}
                for p in sorted(self.players, key=lambda q: -q["score"])
            ],
            "winner_pid": self.winner_pid,
            "elapsed": round(self.elapsed, 1),
        }

    def private_for(self, pid: str) -> dict:
        p = self._by_pid.get(str(pid))
        if not p:
            return {"you": None}
        priv = {
            "you": pid,
            "your_team": p["role"],
            "your_object_id": p["pid"] if p["role"] == "prop" else None,
            "your_disguise": p["disguise"] if p["role"] == "prop" else None,
            "your_disguise_cd": round(p["disguise_cd"], 1) if p["role"] == "prop" else None,
            "your_hp": max(0, round(p["hp"])) if p["role"] == "hunter" else None,
            "you_out": not p["alive"],
            "your_score": int(round(p["score"])),
        }
        # Hunters are BLIND during the hide phase — they wait at the doorway in the
        # dark and must not learn where props settle. We strip the room contents
        # server-side (not just dim it client-side) so positions can't be sniffed
        # off the wire. Props still get the full room so they can pick a spot;
        # spectators receive the shared snapshot untouched.
        if p["role"] == "hunter" and self.phase == "hiding":
            priv["objects"] = []
            priv["pings"] = []
        return priv

    def state_for(self, pid: str) -> dict:
        return {**self.snapshot(), **self.private_for(pid)}


def _clamp(v: float, lo: float, hi: float) -> float:
    return lo if v < lo else hi if v > hi else v


def _unit(dx: float, dy: float) -> dict:
    d = math.hypot(dx, dy)
    return {"mx": 0.0, "my": 0.0} if d == 0 else {"mx": dx / d, "my": dy / d}
