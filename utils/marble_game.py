"""Marble Race engine for the Discord Activity — a server-authoritative, genuine
3D rigid-body physics auto-race you wager on.

Each marble is a true 3D sphere with a position and velocity under gravity; it
FALLS, banks, launches off lips, sails through open air, bounces off the track
and off the other marbles, and spirals through funnels — all emergent.

The whole simulation runs ON THE SERVER (clients only render the streamed
result), so outcomes can't be tampered with for money. Same (ids, seed) →
identical race.

Track pieces (the client renders this same list):
  * ``tube``   — a swept circular chute (polyline axis + radius). Flags:
      ``steep``  near-vertical plunge shaft (client renders it enclosed)
      ``catch``  wide open landing trough — probed along its WHOLE length so an
                 airborne marble is caught wherever its arc happens to land
      ``branch`` ``"a"``/``"b"`` on the two halves of a fork
  * ``funnel`` — an upward-opening bowl; marbles spiral down the inner wall to a
    centre hole and drop out the bottom (the "bowl that balls spin in").

Pieces form a **graph**, not a chain: ``piece["next"]`` lists successor indices,
so a course can FORK into two genuinely different routes that rejoin later. A
marble picks its route physically — whichever branch mouth it happens to be
lined up with when it comes off the splitter nose.

Public API: ``MarbleRace(ids, seed=, course_type=)`` → ``simulate()``; then
``course_geometry()``, ``paths()``, ``finish_order``, ``duration``.
``marble_payouts(order, wagers)`` is unchanged.
"""

from __future__ import annotations

import math
import random

# ── tunables ────────────────────────────────────────────────────────────────
GRAVITY = 36.0          # m/s² downward
BALL_R = 0.85           # big enough to read as a marble — a 3.5-marble-wide chute,
#                         not the 11-wide drainpipe the old 0.5 gave you
TUBE_R = 3.0            # standard chute radius (room for the pack to rattle + overtake)
WIDE_R = 6.4            # splitter/collector chamber — has to hold two full-bore mouths
#                         side by side (mouth offset + bore) or the branches overlap
RAMP_R = 5.4            # open landing trough after a jump — wide, it has to catch every arc
FINISH_R = 3.8          # the finish straight is wider — grandstand feel, easy to read
WALL_RESTITUTION = 0.34  # bounce off chute/funnel walls (low so it doesn't gain energy)
WALL_FRICTION = 0.42    # tangential rolling friction on wall contact (PER SECOND).
# Low on purpose: a marble is basically always touching the chute wall, so a high
# value bleeds all speed on the flatter sections and the race crawls.
BALL_RESTITUTION = 0.55  # marble-to-marble bounce
BUMPER_R = 1.0          # obstacle bumper radius
BUMPER_RESTITUTION = 0.72  # bouncy bumpers for chaos
AIR_DRAG = 0.13         # velocity damping (PER SECOND) — sets terminal velocity
MAX_SPEED = 44.0        # clamp so nothing tunnels through a wall / outruns a hand-off
SIM_DT = 1.0 / 300.0    # physics step (small enough that top speed can't tunnel)
RENDER_FPS = 24         # recorded playback frames per second. The client lerps
# between frames (marbleScene._samplePath), so this sets payload size far more
# than it sets smoothness — and the payload is one WebSocket message per race.
MEGA_RENDER_FPS = 16    # a mega race is twice as long, so it records at a lower
# rate to keep that single message near the size of a standard one.
MAX_RACE_SECONDS = 260.0  # safety cap — a real backstop, NOT a target. Standard
# courses run ~55s and mega ~115s; if a race approaches this, something is
# stuck, not epic.
ENTRY_SCAN = 18         # segments scanned at a piece's mouth when looking for a hand-off
LOST_GRACE = 1.8        # seconds uncontained before a marble is rescued onto the next piece
STALL_SPEED = 1.4       # m/s under which a marble counts as stalled
STALL_GRACE = 1.2       # seconds stalled before the track "slopes" it back into motion
STALL_PUSH = 7.0        # m/s² of nudge applied along the chute while stalled
MAX_YAW_RATE = 7.0      # degrees of turn PER METRE — an 8.2m turn radius, ~2.7x the bore.
# Anything tighter and the chute wraps around an axis narrower than itself and
# renders as one solid lump of self-intersecting track.
WATER_DRAG = 7.0        # splash-pool damping (PER SECOND) — kills a marble's speed in ~1s
WATER_BUOYANCY = 0.45   # fraction of gravity pushed back up while submerged

# Two tiers. STANDARD runs ~1000-1250m / ~1 minute; MEGA is roughly triple that
# — 3000m+ and three minutes of racing. Both are in the random pool, so a race
# can land on either; the tier is reported in the course payload so the client
# can say which one you got before the marbles drop.
STANDARD_COURSES = ("drops", "bowl", "twist", "gauntlet", "crossroads", "cascade")
MEGA_COURSES = ("odyssey", "spiral", "labyrinth", "skyfall")
COURSE_TYPES = STANDARD_COURSES + MEGA_COURSES


def course_tier(ctype: str) -> str:
    return "mega" if ctype in MEGA_COURSES else "standard"


# ── tiny vec3 helpers (operate on [x,y,z] lists) ─────────────────────────────
def _sub(a, b): return [a[0] - b[0], a[1] - b[1], a[2] - b[2]]
def _add(a, b): return [a[0] + b[0], a[1] + b[1], a[2] + b[2]]
def _dot(a, b): return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]
def _len(a): return math.sqrt(a[0] * a[0] + a[1] * a[1] + a[2] * a[2])


def _path_len(path: list[list[float]]) -> float:
    return sum(_len(_sub(path[k + 1], path[k])) for k in range(len(path) - 1))


# ── procedural course building (a 3D "turtle" laying down chute pieces) ───────
class _Builder:
    """Lays a chute by stepping a head through 3D space. Can punctuate the run
    with a funnel, a launch-into-open-air jump, or a fork into two routes that
    rejoin. Pieces are emitted into a graph (``next`` links), so branches work."""

    def __init__(self, rng: random.Random):
        self.rng = rng
        self.pos = [0.0, 0.0, 0.0]
        self.yaw = rng.uniform(0.0, math.tau)
        self.cur = [list(self.pos)]
        self.pieces: list[dict] = []
        self.obstacles: list[dict] = []
        self.pending: list[int] = []   # pieces awaiting a `next` link to whatever comes out
        self.prog = 0.0                # running "distance down the course" for ranking
        self.finish_point: list[float] | None = None
        self.finish_normal: list[float] | None = None

    # ── emission / graph plumbing ────────────────────────────────────────
    def _emit(self, piece: dict, sources: list[int]) -> int:
        idx = len(self.pieces)
        piece["next"] = []
        piece["prog"] = self.prog
        piece["length"] = (_path_len(piece["path"]) if piece["kind"] == "tube"
                           else piece["y_rim"] - piece["y_floor"] if piece["kind"] == "pool"
                           else piece["y_top"] - piece["y_hole"])
        self.pieces.append(piece)
        for s in sources:
            self.pieces[s]["next"].append(idx)
        return idx

    def _close_tube(self, **flags) -> None:
        if len(self.cur) >= 2:
            pc = {"kind": "tube", "path": self.cur, "r": flags.pop("r", TUBE_R)}
            pc.update(flags)
            idx = self._emit(pc, self.pending)
            self.pending = [idx]
            self.prog += pc["length"]
        self.cur = [list(self.pos)]

    def _fwd(self) -> list[float]:
        return [math.cos(self.yaw), 0.0, math.sin(self.yaw)]

    def _right(self) -> list[float]:
        return [-math.sin(self.yaw), 0.0, math.cos(self.yaw)]

    def _dir(self, pitch: float) -> list[float]:
        cp = math.cos(pitch)
        return [cp * math.cos(self.yaw), -math.sin(pitch), cp * math.sin(self.yaw)]

    # ── straight-ish chute laying ────────────────────────────────────────
    @staticmethod
    def _yaw_rate(yaw_rate_deg: float) -> float:
        """Clamp a turn rate to something a chute can physically be built at.

        ``yaw_rate_deg`` is degrees per METRE, so the turn radius it describes is
        ``180/(pi*rate)`` — 60°/m is a 0.95m radius, i.e. the chute coiling
        around an axis thinner than the chute itself, which renders as a solid
        self-intersecting blob. Anything past MAX_YAW_RATE gets pulled back to a
        radius comfortably wider than the bore."""
        return max(-MAX_YAW_RATE, min(MAX_YAW_RATE, yaw_rate_deg))

    def run(self, length: float, pitch_deg: float, yaw_rate_deg: float = 0.0, step: float = 1.3) -> None:
        pitch = math.radians(pitch_deg)
        yr = math.radians(self._yaw_rate(yaw_rate_deg))
        for _ in range(max(1, int(length / step))):
            d = self._dir(pitch)
            self.pos = [self.pos[i] + d[i] * step for i in range(3)]
            self.yaw += yr * step
            self.cur.append(list(self.pos))

    def bumper_run(self, length: float, pitch_deg: float, n: int = 4,
                   yaw_rate_deg: float = 0.0, step: float = 1.3) -> None:
        """Lay a chute section while scattering ``n`` bumper obstacles down it,
        alternating sides so they form a slalom the marbles bounce through."""
        pitch = math.radians(pitch_deg)
        yr = math.radians(self._yaw_rate(yaw_rate_deg))
        total = max(1, int(length / step))
        drop_at = {int((k + 0.5) * total / n) for k in range(n)}
        for idx in range(total):
            d = self._dir(pitch)
            self.pos = [self.pos[i] + d[i] * step for i in range(3)]
            self.yaw += yr * step
            self.cur.append(list(self.pos))
            if idx in drop_at:
                self._bumper_here(1.0 if len(self.obstacles) % 2 == 0 else -1.0)

    def _bumper_here(self, side: float, off_scale: float = 0.55, r: float = BUMPER_R) -> None:
        right = self._right()
        off = side * TUBE_R * off_scale
        self.obstacles.append({"c": [self.pos[0] + right[0] * off, self.pos[1] + 0.1,
                                     self.pos[2] + right[2] * off], "r": r})

    def helix(self, turns: float, pitch_deg: float = 17.0, spin: float = 1.0,
              yaw_rate_deg: float = 6.4) -> None:
        """A descending coil of ``turns`` full revolutions — the cheapest way to
        buy a lot of track without sprawling across the map.

        Length is set BY the geometry rather than passed in: at ``rate`` degrees
        per metre a full turn is ``360/rate`` metres of chute, which descends
        ``that * sin(pitch)``. Keep that descent comfortably over a full bore
        (2 * TUBE_R) or successive loops of the coil intersect each other — the
        one failure mode a helix has, and the reason this isn't just a `run`
        call with a big number in it."""
        rate = min(MAX_YAW_RATE, abs(yaw_rate_deg))
        per_turn = 360.0 / rate
        drop_per_turn = per_turn * math.sin(math.radians(pitch_deg))
        if drop_per_turn < 2.0 * TUBE_R + 3.0:
            # Flatten the coil out rather than build one that clips itself.
            rate = 360.0 * math.sin(math.radians(pitch_deg)) / (2.0 * TUBE_R + 3.0)
            rate = min(MAX_YAW_RATE, rate)
            per_turn = 360.0 / rate
        self.run(per_turn * turns, pitch_deg, rate * (1.0 if spin >= 0 else -1.0))

    # ── the exciting bits ────────────────────────────────────────────────
    def plunge(self, depth: float, peak: float = 82.0, spin: float = 0.0) -> None:
        """A real drop shaft: the lip eases over, the middle goes near-vertical,
        and the bottom curves back out — so the marbles pick up genuine speed
        instead of slamming into a corner."""
        for frac, pitch in ((0.20, 36.0), (0.22, 60.0), (0.36, peak), (0.22, 54.0)):
            seg = depth * frac / max(0.2, math.sin(math.radians(pitch)))
            self.run(seg, pitch, spin)

    def drop_shaft(self, depth: float, peak: float = 82.0, spin: float = 0.0) -> None:
        """``plunge`` as its own piece, so the client can render it as an
        enclosed glass shaft rather than an open channel."""
        self._close_tube()
        self.plunge(depth, peak, spin)
        self._close_tube(steep=True)

    def jump(self, *, kick: float = 5.0, kick_pitch: float = 6.0, drop: float = 2.0,
             ramp_len: float = 46.0, ramp_pitch: float = 30.0, tail_pitch: float = 15.0) -> None:
        """End the chute in mid-air so the marbles launch and sail. Below is a
        long, wide, open landing trough angled far steeper than any of their
        arcs, so a fast marble flies most of the way down it and a slow one lands
        almost immediately. That gap is where races are won.

        The lip runs slightly DOWNHILL, the way a real marble run's does — an
        up-kicked lip looks good but any marble that arrives slow rolls back into
        it and sits there for the rest of the race. Speed alone makes the jump.

        The trough's tail eases flat so marbles settle onto its floor instead of
        rocketing off the end, and the chute that follows starts at that FLOOR
        level (not the trough's axis) — otherwise the hand-off sits five metres
        over the marbles' heads and they sail straight past it into the void."""
        self.run(kick, kick_pitch)
        self._close_tube(lip=True)
        fwd = self._fwd()
        # The trough reaches back just under the lip, the way a real landing ramp
        # does, so there's no gap right at the take-off. It stops well short of
        # the approach chute — run it further back and the wide trough clips
        # straight through the run-in above it.
        back = 2.5
        pitch0 = math.radians(ramp_pitch)
        p = [self.pos[0] - fwd[0] * back,
             self.pos[1] - drop + back * math.sin(pitch0),
             self.pos[2] - fwd[2] * back]
        step = 1.6
        n = max(6, int((ramp_len + back) / step))
        path = [list(p)]
        for k in range(n):
            e = max(0.0, (k / n - 0.55) / 0.45) ** 2   # flatten out over the last 45%
            pitch = math.radians(ramp_pitch * (1 - e) + tail_pitch * e)
            cp = math.cos(pitch) * step
            p = [p[0] + fwd[0] * cp, p[1] - math.sin(pitch) * step, p[2] + fwd[2] * cp]
            path.append(list(p))
        idx = self._emit({"kind": "tube", "path": path, "r": RAMP_R, "catch": True}, self.pending)
        self.pending = [idx]
        self.prog += self.pieces[idx]["length"]
        # Neck the trough back down to a normal chute with a real tapered intake.
        # A hard step from a 5.2m trough to a 2.7m chute strands any marble still
        # bouncing high in the trough — it's outside the narrow mouth entirely.
        # The taper's axis sinks by the radius difference as it narrows, so the
        # FLOOR runs dead level through the join and there's no lip to catch.
        self.pos = list(p)
        self.cur = [list(self.pos)]
        n_t = 10
        sink = (RAMP_R - TUBE_R) / n_t
        pitch = math.radians(tail_pitch)
        for _ in range(n_t):
            self.pos = [self.pos[0] + fwd[0] * math.cos(pitch) * 1.5,
                        self.pos[1] - math.sin(pitch) * 1.5 - sink,
                        self.pos[2] + fwd[2] * math.cos(pitch) * 1.5]
            self.cur.append(list(self.pos))
        self._close_tube(r=RAMP_R, r2=TUBE_R, taper=True)

    def fork(self, *, length: float = 40.0, drop: float = 14.0, spread: float = 8.5,
             bumpers: int = 3) -> None:
        """Split the course into two routes that rejoin.

        A wide chamber fans the pack out and a splitter nose in the middle of it
        decides who goes where. **High road** (side +1) stays flat then dives late
        — longer, but it keeps its line. **Plunge road** (side -1) drops away
        immediately then runs out flat — quick early, then it has to coast. The
        two are close enough in time that neither is 'the right one'; which one
        you get is traffic and luck, and marbles from both routes slam back
        together at the merge."""
        self._close_tube()
        fwd, right = self._fwd(), self._right()
        chamber_len = 9.0
        chamber = [list(self.pos),
                   [self.pos[0] + fwd[0] * chamber_len * 0.5, self.pos[1] - 1.4,
                    self.pos[2] + fwd[2] * chamber_len * 0.5],
                   [self.pos[0] + fwd[0] * chamber_len, self.pos[1] - 2.8,
                    self.pos[2] + fwd[2] * chamber_len]]
        ci = self._emit({"kind": "tube", "path": chamber, "r": WIDE_R, "chamber": True}, self.pending)
        self.prog += self.pieces[ci]["length"]
        # Branch mouths sit at the chamber's FLOOR, not its axis — the pack is
        # rolling along the bottom of the wide chamber, so axis-aligned mouths
        # would be two metres over their heads and catch nobody.
        p0 = [chamber[-1][0], chamber[-1][1] - (WIDE_R - TUBE_R), chamber[-1][2]]

        # the splitter nose the pack ricochets off, sat on the chamber floor
        self.obstacles.append({"c": [p0[0] + fwd[0] * 1.8, p0[1] - TUBE_R + 1.1, p0[2] + fwd[2] * 1.8],
                               "r": 1.15, "splitter": True})

        p1 = [p0[0] + fwd[0] * length, p0[1] - drop, p0[2] + fwd[2] * length]
        # Mouths a full bore apart, so the two chutes run as separate pipes
        # instead of two half-overlapping ones. They ease back together over the
        # last stretch, and that convergence is swallowed by the collector.
        mouth = TUBE_R
        steps = max(10, int(length / 1.5))
        branch_ids: list[int] = []
        for side, tag, ease in ((1.0, "a", 1.9), (-1.0, "b", 0.55)):
            path = []
            for k in range(steps + 1):
                t = k / steps
                close = 1.0 - 0.55 * max(0.0, (t - 0.86) / 0.14) ** 2
                base = mouth * close
                lat = side * (base + (spread - base) * math.sin(math.pi * t) ** 2)
                # ease > 1 → hangs high then dives late.  ease < 1 → dives now, coasts later.
                fall = t ** ease if ease >= 1.0 else 1.0 - (1.0 - t) ** (1.0 / ease)
                path.append([p0[0] + (p1[0] - p0[0]) * t + right[0] * lat,
                             p0[1] - drop * fall,
                             p0[2] + (p1[2] - p0[2]) * t + right[2] * lat])
            bi = self._emit({"kind": "tube", "path": path, "r": TUBE_R, "branch": tag}, [ci])
            branch_ids.append(bi)
            if tag == "a" and bumpers:
                for k in range(bumpers):
                    t = (k + 0.7) / (bumpers + 0.4)
                    i = min(steps, int(t * steps))
                    s = 1.0 if k % 2 == 0 else -1.0
                    self.obstacles.append({"c": [path[i][0] + right[0] * s * TUBE_R * 0.5,
                                                 path[i][1] + 0.1,
                                                 path[i][2] + right[2] * s * TUBE_R * 0.5],
                                           "r": BUMPER_R})
        self.prog += max(self.pieces[b]["length"] for b in branch_ids)

        # Collector chamber — the splitter in reverse. Without it the two branches
        # have to converge on one point and simply intersect each other, which is
        # what the split looks like from the air: two pipes clipping through one
        # another. Both now empty into a wide box and leave as one chute.
        col_len = 10.0
        col_y = p1[1] + (WIDE_R - TUBE_R)          # floors flush with the branches
        collector = [[p1[0], col_y, p1[2]],
                     [p1[0] + fwd[0] * col_len * 0.5, col_y - 1.5, p1[2] + fwd[2] * col_len * 0.5],
                     [p1[0] + fwd[0] * col_len, col_y - 3.0, p1[2] + fwd[2] * col_len]]
        coi = self._emit({"kind": "tube", "path": collector, "r": WIDE_R, "chamber": True}, branch_ids)
        self.prog += self.pieces[coi]["length"]
        self.pending = [coi]
        self.pos = [collector[-1][0], collector[-1][1] - (WIDE_R - TUBE_R), collector[-1][2]]
        self.cur = [list(self.pos)]

    def funnel(self) -> None:
        """An upward-opening bowl — marbles spiral down the wall to the centre
        hole and drop out the bottom into a fresh chute."""
        r_top = self.rng.uniform(5.5, 7.0)
        depth = self.rng.uniform(7.0, 10.0)
        cx, cz, y_top = self.pos[0], self.pos[2], self.pos[1]
        self._close_tube()
        idx = self._emit({"kind": "funnel", "cx": cx, "cz": cz, "y_top": y_top,
                          "y_hole": y_top - depth, "r_top": r_top, "r_hole": 1.5},
                         self.pending)
        self.pending = [idx]
        self.prog += depth
        # restart the chute just under the hole, continuing the heading
        self.pos = [cx, y_top - depth - 0.6, cz]
        self.cur = [list(self.pos)]

    # ── finish ───────────────────────────────────────────────────────────
    def finish(self) -> None:
        """Build the whole finish complex: a long dead-straight run-in that gets
        clear of the twisting course, the LINE partway down it, then a splash
        pool the field piles into.

        The line used to sit a few metres past the last corner on a flat stub —
        with the course still thrashing around behind it you couldn't tell where
        the race was actually decided. Now there's a straight approach with
        nothing else in shot, and the marbles carry on into open water, so the
        crossing reads as an event and the pool shows you the whole field land.

        Placement is progress-based rather than a finish plane: the straight past
        the line is its OWN piece, so a marble is placed the instant it crosses
        into it — no pile-up at the bottom deciding the order."""
        if len(self.cur) < 4:
            self.run(8.0, 14.0)
        self._steer_clear(30.0, 15.0)
        self.run(24.0, 13.0)      # run-in: straight, steeper, no yaw — breaks away from the course
        self._close_tube(runin=True)
        # the straight is wider than the run-in, so drop its axis by the
        # difference — otherwise there's a step in the floor right on the line
        self.pos = [self.pos[0], self.pos[1] - (FINISH_R - TUBE_R), self.pos[2]]
        self.cur = [list(self.pos)]
        self.finish_pi = len(self.pieces)
        self.finish_seg = 1
        self.finish_point = list(self.pos)
        fwd = self._fwd()
        self.finish_normal = [fwd[0], 0.0, fwd[2]]
        self.run(34.0, 6.0)       # the finish straight itself — gently sloping, wide
        self._close_tube(r=FINISH_R, finish=True)
        self.pool()

    def _footprint(self) -> tuple[float, float]:
        """Horizontal centre of everything built so far."""
        xs, zs = [], []
        for pc in self.pieces:
            if pc["kind"] == "tube":
                for q in pc["path"]:
                    xs.append(q[0]); zs.append(q[2])
            else:
                xs.append(pc["cx"]); zs.append(pc["cz"])
        for q in self.cur:
            xs.append(q[0]); zs.append(q[2])
        n = max(1, len(xs))
        return sum(xs) / n, sum(zs) / n

    def _steer_clear(self, length: float, pitch_deg: float) -> None:
        """Curve the chute around to point radially AWAY from the course's own
        footprint before the finish complex is laid down.

        Without this the finish is simply wherever the turtle happened to be
        heading after the last corner — which on a coiling course drops the
        gantry and the pool straight through the middle of the track you just
        came down. Turning outward first guarantees the run-in, the line and the
        water all end up in open ground."""
        cx, cz = self._footprint()
        dx, dz = self.pos[0] - cx, self.pos[2] - cz
        if math.hypot(dx, dz) < 1e-6:
            dx, dz = math.cos(self.yaw), math.sin(self.yaw)
        target = math.atan2(dz, dx)
        delta = (target - self.yaw + math.pi) % math.tau - math.pi
        self.run(length, pitch_deg, math.degrees(delta) / max(1.0, length))

    def pool(self, *, r: float = 15.0, depth: float = 5.5, gap: float = 11.0,
             drop: float = 4.5) -> None:
        """Open water at the bottom of the hill. Marbles fly off the end of the
        finish straight and splash in; the water kills their speed in about a
        second (far better than watching them trickle to a stop) and the whole
        field ends up floating together where you can see the result."""
        fwd = self._fwd()
        y_water = self.pos[1] - drop
        idx = self._emit({"kind": "pool",
                          "cx": self.pos[0] + fwd[0] * gap, "cz": self.pos[2] + fwd[2] * gap,
                          "r": r, "y_water": y_water, "y_rim": y_water + 1.7,
                          "y_floor": y_water - depth}, self.pending)
        self.pending = [idx]
        self.prog += depth
        self.cur = []

    def result(self, ctype: str) -> dict:
        if len(self.cur) >= 2:
            self._close_tube()
        return {"type": ctype, "pieces": self.pieces, "spawn": self.pieces[0]["path"][0],
                "obstacles": self.obstacles,
                "finish_pi": getattr(self, "finish_pi", len(self.pieces) - 1),
                "finish_seg": getattr(self, "finish_seg", 0),
                "finish_point": self.finish_point, "finish_normal": self.finish_normal}


# Every course mixes vertical PLUNGES, banked twists, bumper slaloms, at least one
# FORK (two routes that rejoin) and — on most — a JUMP through open air.
#
# Turn rates are degrees per METRE: 8 is a 7.2m radius (a hard banked corner for
# a 2.7m bore), 4 is 14m, 2 is 29m. Keep sweeping turns in the 2-5 range and save
# the 7-8s for helixes, or the chute wraps into itself.
#
# SCALE. These are ~2.5x the length they used to be, and every metre of that was
# bought by descending, not by spreading out: helixes, drop shafts and funnels
# add track in a footprint barely wider than the bore, while long straights and
# jumps eat map. A course that grows outward eventually folds back over itself,
# which the interpenetration test catches — a course that grows downward just
# gets taller. Each one now runs in three acts, so the extra length reads as a
# journey (opening descent → a middle of forks and air → a long run home) rather
# than the same three moves on a loop.
def _course_drops(rng: random.Random) -> dict:
    """A tower of shafts: plunge, sweep, plunge, all the way down."""
    b = _Builder(rng)
    b.run(24, 22, rng.uniform(-3, 3))
    b.drop_shaft(18, peak=80)
    b.run(26, 20, rng.uniform(2.5, 4.5))
    b.drop_shaft(20, peak=84)
    b.fork(length=40, drop=15, spread=8.5)
    b.bumper_run(28, 20, n=3, yaw_rate_deg=rng.uniform(2.5, 4.5))
    b.jump(kick=6, drop=2.5, ramp_len=46, ramp_pitch=30)
    b.helix(2.1, 18.0, rng.choice((-1.0, 1.0)))
    b.drop_shaft(19, peak=82)
    b.run(26, 19, rng.uniform(-4.5, -2.5))
    b.fork(length=38, drop=14, spread=8.0, bumpers=3)
    b.bumper_run(26, 19, n=3, yaw_rate_deg=rng.uniform(2.5, 4.5))
    b.drop_shaft(18, peak=85)
    b.helix(1.6, 18.0, rng.choice((-1.0, 1.0)))
    b.drop_shaft(19, peak=83)
    b.run(26, 19, rng.uniform(-4.0, -2.5))
    b.fork(length=36, drop=13, spread=8.0, bumpers=3)
    b.drop_shaft(18, peak=84)
    b.run(26, 20, rng.uniform(2, 4))
    b.finish()
    return b.result("drops")


def _course_bowl(rng: random.Random) -> dict:
    """Funnels as punctuation — the pack spirals into a bowl, drops out and has
    to sort itself out again three separate times."""
    b = _Builder(rng)
    b.run(28, 21, rng.uniform(-3, 3))
    b.bumper_run(28, 19, n=3, yaw_rate_deg=rng.uniform(-4, 4))
    b.run(9, 58)
    b.funnel()
    b.fork(length=38, drop=13, spread=8.0)
    b.helix(1.2, 18.0, rng.choice((-1.0, 1.0)))
    b.drop_shaft(18, peak=82)
    b.run(10, 56)
    b.funnel()
    b.bumper_run(28, 19, n=4, yaw_rate_deg=rng.uniform(2.5, 4.5))
    b.jump(kick=5, drop=2.0, ramp_len=44, ramp_pitch=31)
    b.run(26, 19, rng.uniform(-4.5, -2.5))
    b.fork(length=38, drop=14, spread=8.5, bumpers=3)
    b.run(10, 56)
    b.funnel()
    b.helix(1.9, 18.0, rng.choice((-1.0, 1.0)))
    b.drop_shaft(18, peak=84)
    b.bumper_run(26, 19, n=3, yaw_rate_deg=rng.uniform(2.5, 4.5))
    b.run(10, 56)
    b.funnel()
    b.fork(length=36, drop=13, spread=8.0, bumpers=3)
    b.helix(1.3, 18.0, rng.choice((-1.0, 1.0)))
    b.run(26, 20, rng.uniform(-3, 3))
    b.finish()
    return b.result("bowl")


def _course_twist(rng: random.Random) -> dict:
    """Helix after helix. Four coils now, alternating direction, so the whole
    course reads as one tall corkscrew you can see the field through."""
    b = _Builder(rng)
    spin = rng.choice((-1.0, 1.0))
    b.run(22, 21)
    b.helix(2.6, 17.0, spin)
    b.drop_shaft(18, peak=83)
    b.fork(length=40, drop=14, spread=9.0)
    b.helix(2.2, 17.0, -spin)
    b.jump(kick=6, drop=2.0, ramp_len=44, ramp_pitch=29)
    b.helix(2.0, 18.0, spin)
    b.drop_shaft(18, peak=84)
    b.fork(length=38, drop=14, spread=8.0, bumpers=3)
    b.helix(1.9, 18.0, -spin)
    b.drop_shaft(18, peak=82)
    b.bumper_run(26, 19, n=3, yaw_rate_deg=rng.uniform(2.5, 4.0))
    b.helix(1.4, 18.0, spin)
    b.run(24, 20, rng.uniform(-3, 3))
    b.finish()
    return b.result("twist")


def _course_gauntlet(rng: random.Random) -> dict:
    """Everything the builder has, one after another, with no let-up."""
    b = _Builder(rng)
    b.run(20, 22, rng.uniform(-3, 3))
    b.drop_shaft(16, peak=82)
    b.funnel()
    b.fork(length=38, drop=13, spread=8.0)
    b.bumper_run(28, 19, n=4, yaw_rate_deg=rng.choice((-4.5, 4.5)))
    b.jump(kick=6, drop=2.5, ramp_len=44, ramp_pitch=30)
    b.helix(1.3, 18.0, rng.choice((-1.0, 1.0)))
    b.drop_shaft(18, peak=85)
    b.funnel()
    b.fork(length=36, drop=13, spread=8.5, bumpers=4)
    b.bumper_run(28, 19, n=4, yaw_rate_deg=rng.choice((-4.0, 4.0)))
    b.jump(kick=6, drop=2.5, ramp_len=42, ramp_pitch=30)
    b.helix(1.8, 18.0, rng.choice((-1.0, 1.0)))
    b.run(24, 19, rng.choice((-4.5, 4.5)))
    b.drop_shaft(18, peak=84)
    b.funnel()
    b.fork(length=36, drop=13, spread=8.0, bumpers=3)
    b.helix(1.5, 18.0, rng.choice((-1.0, 1.0)))
    b.bumper_run(26, 19, n=3, yaw_rate_deg=rng.uniform(2.5, 4.5))
    b.drop_shaft(18, peak=83)
    b.funnel()
    b.run(24, 20, rng.uniform(-3, 3))
    b.finish()
    return b.result("gauntlet")


def _course_crossroads(rng: random.Random) -> dict:
    """Decision after decision — five forks now, so the field gets shuffled and
    re-merged over and over. Sixteen possible lines through the middle."""
    b = _Builder(rng)
    b.run(20, 22, rng.uniform(-3, 3))
    b.fork(length=36, drop=13, spread=9.0)
    b.drop_shaft(15, peak=80, spin=rng.uniform(-2, 2))
    b.fork(length=38, drop=14, spread=8.0, bumpers=4)
    b.run(24, 19, rng.choice((-4.5, 4.5)))
    b.jump(kick=5, drop=2.0, ramp_len=42, ramp_pitch=31)
    b.fork(length=34, drop=12, spread=7.5, bumpers=2)
    b.helix(1.25, 18.0, rng.choice((-1.0, 1.0)))
    b.fork(length=38, drop=14, spread=8.5, bumpers=3)
    b.drop_shaft(17, peak=83)
    b.bumper_run(26, 19, n=3, yaw_rate_deg=rng.uniform(2.5, 4.5))
    b.fork(length=36, drop=13, spread=8.0, bumpers=3)
    b.helix(1.7, 18.0, rng.choice((-1.0, 1.0)))
    b.fork(length=38, drop=14, spread=8.5, bumpers=4)
    b.drop_shaft(17, peak=84)
    b.helix(1.3, 18.0, rng.choice((-1.0, 1.0)))
    b.fork(length=36, drop=13, spread=8.0, bumpers=3)
    b.run(24, 20, rng.uniform(-3, 3))
    b.finish()
    return b.result("crossroads")


def _course_cascade(rng: random.Random) -> dict:
    """A staircase of open-air jumps — launch, sail, land, launch again. Five of
    them now, so it's less a course with jumps in it than a course made of them."""
    b = _Builder(rng)
    b.run(22, 23, rng.uniform(-3, 3))
    b.jump(kick=6, drop=2.5, ramp_len=40, ramp_pitch=32)
    b.run(18, 20, rng.uniform(-4, 4))
    b.jump(kick=6, drop=2.5, ramp_len=38, ramp_pitch=30)
    b.fork(length=38, drop=14, spread=8.5)
    b.drop_shaft(17, peak=84)
    b.jump(kick=7, drop=3.0, ramp_len=46, ramp_pitch=29)
    b.helix(1.15, 18.0, rng.choice((-1.0, 1.0)))
    b.jump(kick=6, drop=2.5, ramp_len=42, ramp_pitch=31)
    b.run(20, 20, rng.uniform(-4, 4))
    b.fork(length=36, drop=13, spread=8.0, bumpers=3)
    b.drop_shaft(17, peak=83)
    b.jump(kick=6, drop=2.5, ramp_len=44, ramp_pitch=30)
    # The back half coils instead of sprawling — five landing troughs already
    # eat more map than any other course, and a sixth would put the finish a
    # quarter-kilometre from the start.
    b.helix(1.9, 18.0, rng.choice((-1.0, 1.0)))
    b.drop_shaft(18, peak=84)
    b.fork(length=36, drop=13, spread=8.0, bumpers=3)
    b.helix(1.5, 18.0, rng.choice((-1.0, 1.0)))
    b.run(24, 20, rng.uniform(-3, 3))
    b.finish()
    return b.result("cascade")


# ── MEGA courses ─────────────────────────────────────────────────────────────
# Roughly DOUBLE a standard: ~110-120s from the drop to the last marble over the
# line, against ~50-60. All of that extra length is bought DOWNWARD (see the note
# above the standards) — these lean hard on helixes, shafts and funnels precisely
# because a course this long laid out in straights folds back through itself and
# trips the interpenetration guard.
def _course_odyssey(rng: random.Random) -> dict:
    """The grand tour — every element the builder has, three times over."""
    b = _Builder(rng)
    spin = rng.choice((-1.0, 1.0))
    b.run(24, 22, rng.uniform(-3, 3))
    b.drop_shaft(18, peak=80)
    b.helix(2.8, 18.0, spin)
    b.fork(length=40, drop=15, spread=8.5)
    b.bumper_run(28, 20, n=3, yaw_rate_deg=rng.uniform(2.5, 4.5))
    b.jump(kick=6, drop=2.5, ramp_len=46, ramp_pitch=30)
    b.run(10, 56)
    b.funnel()
    b.helix(3.0, 18.0, -spin)
    b.drop_shaft(20, peak=84)
    b.fork(length=38, drop=14, spread=8.0, bumpers=4)
    b.bumper_run(28, 19, n=4, yaw_rate_deg=rng.uniform(2.5, 4.5))
    b.jump(kick=6, drop=2.5, ramp_len=44, ramp_pitch=30)
    b.helix(2.8, 18.0, spin)
    b.drop_shaft(19, peak=83)
    b.run(10, 56)
    b.funnel()
    b.fork(length=36, drop=13, spread=8.0, bumpers=3)
    b.helix(2.6, 18.0, -spin)
    b.drop_shaft(19, peak=85)
    b.bumper_run(26, 19, n=3, yaw_rate_deg=rng.uniform(2.5, 4.5))
    b.jump(kick=6, drop=2.5, ramp_len=42, ramp_pitch=30)
    b.helix(2.6, 18.0, spin)
    b.run(10, 56)
    b.funnel()
    b.fork(length=36, drop=13, spread=8.0, bumpers=3)
    b.helix(2.4, 18.0, -spin)
    b.drop_shaft(18, peak=82)
    b.run(26, 20, rng.uniform(-3, 3))
    b.finish()
    return b.result("odyssey")


def _course_spiral(rng: random.Random) -> dict:
    """A corkscrew tower. Coil after coil, alternating direction, punctuated by
    the shafts that stop it becoming one long identical spin."""
    b = _Builder(rng)
    spin = rng.choice((-1.0, 1.0))
    b.run(22, 21)
    b.helix(4.0, 17.0, spin)
    b.drop_shaft(18, peak=83)
    b.helix(3.8, 17.0, -spin)
    b.fork(length=40, drop=14, spread=9.0)
    b.helix(3.6, 18.0, spin)
    b.drop_shaft(18, peak=84)
    b.jump(kick=6, drop=2.0, ramp_len=44, ramp_pitch=29)
    b.helix(3.6, 18.0, -spin)
    b.fork(length=38, drop=14, spread=8.0, bumpers=3)
    b.helix(3.4, 18.0, spin)
    b.drop_shaft(18, peak=82)
    b.helix(3.2, 18.0, -spin)
    b.bumper_run(26, 19, n=3, yaw_rate_deg=rng.uniform(2.5, 4.0))
    b.helix(3.0, 18.0, spin)
    b.drop_shaft(18, peak=85)
    b.helix(2.6, 18.0, -spin)
    b.run(24, 20, rng.uniform(-3, 3))
    b.finish()
    return b.result("spiral")


def _course_labyrinth(rng: random.Random) -> dict:
    """Fork after fork after fork — the field is split and re-merged nine times,
    so the order at the bottom owes as much to which door you took as to pace."""
    b = _Builder(rng)
    b.run(20, 22, rng.uniform(-3, 3))
    b.fork(length=36, drop=13, spread=9.0)
    b.drop_shaft(15, peak=80, spin=rng.uniform(-2, 2))
    b.fork(length=38, drop=14, spread=8.0, bumpers=4)
    b.helix(3.2, 18.0, rng.choice((-1.0, 1.0)))
    b.fork(length=34, drop=12, spread=7.5, bumpers=2)
    b.jump(kick=5, drop=2.0, ramp_len=42, ramp_pitch=31)
    b.fork(length=38, drop=14, spread=8.5, bumpers=3)
    b.helix(3.0, 18.0, rng.choice((-1.0, 1.0)))
    b.drop_shaft(17, peak=83)
    b.fork(length=36, drop=13, spread=8.0, bumpers=3)
    b.helix(3.2, 18.0, rng.choice((-1.0, 1.0)))
    b.fork(length=38, drop=14, spread=8.5, bumpers=4)
    b.bumper_run(26, 19, n=3, yaw_rate_deg=rng.uniform(2.5, 4.5))
    b.fork(length=36, drop=13, spread=8.0, bumpers=3)
    b.helix(3.0, 18.0, rng.choice((-1.0, 1.0)))
    b.drop_shaft(18, peak=84)
    b.fork(length=38, drop=14, spread=8.5, bumpers=3)
    b.jump(kick=6, drop=2.5, ramp_len=44, ramp_pitch=30)
    b.helix(2.8, 18.0, rng.choice((-1.0, 1.0)))
    b.fork(length=36, drop=13, spread=8.0, bumpers=3)
    b.drop_shaft(18, peak=82)
    b.fork(length=34, drop=12, spread=7.5, bumpers=2)
    b.run(24, 20, rng.uniform(-3, 3))
    b.finish()
    return b.result("labyrinth")


def _course_skyfall(rng: random.Random) -> dict:
    """Maximum air and maximum drop: eight launches and a stack of shafts, with
    long coils in between to keep it from sprawling across the county."""
    b = _Builder(rng)
    spin = rng.choice((-1.0, 1.0))
    b.run(22, 23, rng.uniform(-3, 3))
    b.jump(kick=6, drop=2.5, ramp_len=40, ramp_pitch=32)
    b.helix(3.0, 18.0, spin)
    b.jump(kick=6, drop=2.5, ramp_len=38, ramp_pitch=30)
    b.drop_shaft(19, peak=84)
    b.fork(length=38, drop=14, spread=8.5)
    b.jump(kick=7, drop=3.0, ramp_len=46, ramp_pitch=29)
    b.helix(3.6, 18.0, -spin)
    b.drop_shaft(20, peak=85)
    b.jump(kick=6, drop=2.5, ramp_len=42, ramp_pitch=31)
    b.helix(3.4, 18.0, spin)
    b.jump(kick=6, drop=2.5, ramp_len=44, ramp_pitch=30)
    b.helix(3.4, 18.0, -spin)
    b.fork(length=36, drop=13, spread=8.0, bumpers=3)
    b.drop_shaft(19, peak=83)
    b.jump(kick=6, drop=2.5, ramp_len=42, ramp_pitch=30)
    b.helix(3.2, 18.0, spin)
    b.drop_shaft(19, peak=84)
    b.jump(kick=6, drop=2.5, ramp_len=44, ramp_pitch=30)
    b.helix(3.2, 18.0, -spin)
    b.fork(length=36, drop=13, spread=8.0, bumpers=3)
    b.drop_shaft(19, peak=85)
    b.jump(kick=6, drop=2.5, ramp_len=42, ramp_pitch=31)
    b.helix(3.0, 18.0, spin)
    b.drop_shaft(18, peak=83)
    b.run(24, 20, rng.uniform(-3, 3))
    b.finish()
    return b.result("skyfall")


def generate_course(rng: random.Random, course_type: str | None = None) -> dict:
    ctype = course_type if course_type in COURSE_TYPES else rng.choice(COURSE_TYPES)
    return {"drops": _course_drops, "bowl": _course_bowl,
            "twist": _course_twist, "gauntlet": _course_gauntlet,
            "crossroads": _course_crossroads, "cascade": _course_cascade,
            "odyssey": _course_odyssey, "spiral": _course_spiral,
            "labyrinth": _course_labyrinth, "skyfall": _course_skyfall}[ctype](rng)


class _Ball:
    __slots__ = ("pid", "pos", "vel", "pi", "si", "finished", "finish_t", "airborne",
                 "lost", "slow")

    def __init__(self, pid: str, pos: list[float]):
        self.pid = pid
        self.pos = pos
        self.vel = [0.0, 0.0, 0.0]
        self.pi = 0          # current piece index
        self.si = 0          # cached segment index within a tube piece
        self.finished = False
        self.finish_t = 0.0
        self.airborne = False
        self.lost = 0.0      # seconds spent touching no piece at all
        self.slow = 0.0      # seconds spent barely moving


class MarbleRace:
    def __init__(self, player_ids: list[str], *, seed: int | None = None,
                 course_type: str | None = None, rng: random.Random | None = None):
        if not player_ids:
            raise ValueError("a race needs at least one marble")
        self._rng = rng or random.Random(seed)
        self.course = generate_course(self._rng, course_type)
        self.tier = course_tier(self.course["type"])
        self.render_fps = MEGA_RENDER_FPS if self.tier == "mega" else RENDER_FPS
        self.pieces = self.course["pieces"]
        self._precompute_tubes()
        self.finish_point = self.course["finish_point"]
        self.finish_normal = self.course["finish_normal"]
        self.finish_pi = self.course["finish_pi"]
        self.finish_seg = self.course["finish_seg"]
        self.obstacles = self.course.get("obstacles", [])

        # Spawn the pack across the mouth of the first chute, spread laterally so
        # they don't overlap; small random nudge so identical seeds still race
        # cleanly but different seeds diverge.
        first = self.pieces[0]
        p0 = first["path"][0]
        p1 = first["path"][1]
        fwd = self._unit(_sub(p1, p0))
        right = self._unit([fwd[2], 0.0, -fwd[0]]) or [1.0, 0.0, 0.0]
        n = len(player_ids)
        self.marbles: list[_Ball] = []
        for i, pid in enumerate(player_ids):
            frac = (i + 0.5) / n
            lat = (frac * 2 - 1) * (TUBE_R - BALL_R) * 0.8
            jx = self._rng.uniform(-0.15, 0.15)
            pos = [p0[0] + right[0] * lat + fwd[0] * (i * 0.05),
                   p0[1] + BALL_R + 0.3,
                   p0[2] + right[2] * lat + fwd[2] * (i * 0.05 + jx)]
            b = _Ball(pid, pos)
            b.vel = [fwd[0] * 0.5, 0.0, fwd[2] * 0.5]
            self.marbles.append(b)

        self.frames: list[list[float]] = []
        self.finish_order: list[str] = []
        self.duration = 0.0

    @staticmethod
    def _unit(v: list[float]) -> list[float]:
        m = _len(v)
        return [v[0] / m, v[1] / m, v[2] / m] if m > 1e-9 else [0.0, 0.0, 0.0]

    def _precompute_tubes(self) -> None:
        for pc in self.pieces:
            if pc["kind"] == "tube":
                pts = pc["path"]
                pc["_seg"] = [(pts[k], _sub(pts[k + 1], pts[k])) for k in range(len(pts) - 1)]

    # ── geometry queries ────────────────────────────────────────────────
    @staticmethod
    def _closest_on_seg(p, a, ab):
        """Closest point on segment a..a+ab to p, plus the param t in [0,1]."""
        ab2 = ab[0] * ab[0] + ab[1] * ab[1] + ab[2] * ab[2]
        if ab2 < 1e-12:
            return list(a), 0.0
        t = ((p[0] - a[0]) * ab[0] + (p[1] - a[1]) * ab[1] + (p[2] - a[2]) * ab[2]) / ab2
        t = 0.0 if t < 0.0 else 1.0 if t > 1.0 else t
        return [a[0] + ab[0] * t, a[1] + ab[1] * t, a[2] + ab[2] * t], t

    @staticmethod
    def _radius_at(pc: dict, k: int, t: float) -> float:
        """Bore radius part-way along a piece — constant, unless it's a taper."""
        r2 = pc.get("r2")
        if r2 is None:
            return pc["r"]
        f = (k + t) / max(1, len(pc["_seg"]))
        return pc["r"] + (r2 - pc["r"]) * (0.0 if f < 0.0 else 1.0 if f > 1.0 else f)

    def _probe_tube(self, pos: list[float], pc: dict) -> tuple[float, int, float]:
        """Distance from ``pos`` to a tube's axis, the segment it's nearest, and
        the bore radius there. Scans the mouth only — unless the piece is a
        ``catch`` trough, which has to grab an airborne marble anywhere along
        its length."""
        segs = pc["_seg"]
        upto = len(segs) if pc.get("catch") else min(len(segs), ENTRY_SCAN)
        best_d, best_k, best_t = 1e18, 0, 0.0
        for k in range(upto):
            a, ab = segs[k]
            c, t = self._closest_on_seg(pos, a, ab)
            d = _len(_sub(pos, c))
            if d < best_d:
                best_d, best_k, best_t = d, k, t
        return best_d, best_k, self._radius_at(pc, best_k, best_t)

    @staticmethod
    def _probe_funnel(pos: list[float], pc: dict) -> float | None:
        d = math.hypot(pos[0] - pc["cx"], pos[2] - pc["cz"])
        if d > pc["r_top"] + BALL_R or pos[1] > pc["y_top"] + 2.0 or pos[1] <= pc["y_hole"]:
            return None
        return d

    def _tube_contain(self, b: _Ball, pc: dict, allow_exit: bool) -> bool:
        """Resolve ball vs a tube piece. Returns True if the ball is inside it
        (so we keep it on this piece). When ``allow_exit`` (there's a successor)
        and the ball has run off the tube's far end, returns False so the next
        piece catches it — otherwise it gets trapped at the exit endpoint."""
        segs = pc["_seg"]
        lo = max(0, b.si - 3)
        hi = min(len(segs), b.si + 12)
        best_d = 1e18
        best_c = None
        best_k = b.si
        best_t = 0.0
        for k in range(lo, hi):
            a, ab = segs[k]
            c, t = self._closest_on_seg(b.pos, a, ab)
            d = _len(_sub(b.pos, c))
            if d < best_d:
                best_d, best_c, best_k, best_t = d, c, k, t
        if best_c is None:
            return False
        b.si = best_k
        # ran off the end of the tube → release it so the next piece catches it
        if allow_exit and best_k == len(segs) - 1 and best_t >= 0.999:
            return False
        # ball is "inside" this tube only if it's within (a bit beyond) the wall
        r = self._radius_at(pc, best_k, best_t)
        if best_d > r + BALL_R:
            return False
        radial = _sub(b.pos, best_c)
        rad = _len(radial)
        maxr = r - BALL_R
        if rad > maxr and rad > 1e-6:
            n = [radial[0] / rad, radial[1] / rad, radial[2] / rad]
            b.pos = [best_c[i] + n[i] * maxr for i in range(3)]
            vn = _dot(b.vel, n)
            if vn > 0:
                for i in range(3):
                    b.vel[i] -= (1.0 + WALL_RESTITUTION) * vn * n[i]
                f = 1.0 - WALL_FRICTION * SIM_DT
                for i in range(3):
                    b.vel[i] *= f
            b.airborne = False
        else:
            # inside the pipe but not touching it — sailing down a wide trough
            b.airborne = rad > maxr * 0.55
        return True

    def _funnel_contain(self, b: _Ball, pc: dict) -> bool:
        dx = b.pos[0] - pc["cx"]
        dz = b.pos[2] - pc["cz"]
        d = math.hypot(dx, dz)
        y = b.pos[1]
        if d > pc["r_top"] + BALL_R or y > pc["y_top"] + 2.0:
            return False
        if y <= pc["y_hole"]:
            return False  # reached the bottom → drop out the hole (NOT just for being
            #               near the axis up top — that let center-entering balls fall through)
        frac = (y - pc["y_hole"]) / max(1e-6, pc["y_top"] - pc["y_hole"])
        frac = 0.0 if frac < 0 else 1.0 if frac > 1 else frac
        cone_r = pc["r_hole"] + (pc["r_top"] - pc["r_hole"]) * frac
        maxr = cone_r - BALL_R
        if d > maxr and d > 1e-6:
            dr = pc["r_top"] - pc["r_hole"]
            dy = pc["y_top"] - pc["y_hole"]
            L = math.hypot(dr, dy) or 1.0
            ro = [dx / d, 0.0, dz / d]                 # radial-out (horizontal)
            n = [ro[0] * (-dy / L), dr / L, ro[2] * (-dy / L)]  # inward + up
            nl = _len(n)
            n = [n[0] / nl, n[1] / nl, n[2] / nl]
            push = d - maxr
            b.pos = [b.pos[0] - ro[0] * push, b.pos[1], b.pos[2] - ro[2] * push]
            vn = _dot(b.vel, n)
            if vn < 0:
                # Absorb the into-surface velocity (slide, don't bounce) so gravity's
                # along-surface pull walks the marble DOWN the bowl to the hole — a
                # springy bounce would just hover it forever.
                for i in range(3):
                    b.vel[i] -= vn * n[i]
                f = 1.0 - WALL_FRICTION * SIM_DT
                for i in range(3):
                    b.vel[i] *= f
            b.airborne = False
        return True

    def _pool_contain(self, b: _Ball, pc: dict) -> bool:
        """Open water. Catches anything that comes down inside the rim, drags the
        speed out of it in about a second and settles it on the bottom."""
        dx = b.pos[0] - pc["cx"]
        dz = b.pos[2] - pc["cz"]
        d = math.hypot(dx, dz)
        if d > pc["r"] + BALL_R or b.pos[1] > pc["y_rim"] + 14.0:
            return False
        maxr = pc["r"] - BALL_R
        if d > maxr and d > 1e-6:                      # inside of the basin wall
            n = [dx / d, 0.0, dz / d]
            b.pos = [pc["cx"] + n[0] * maxr, b.pos[1], pc["cz"] + n[2] * maxr]
            vn = _dot(b.vel, n)
            if vn > 0:
                for i in range(3):
                    b.vel[i] -= (1.0 + WALL_RESTITUTION) * vn * n[i]
        floor = pc["y_floor"] + BALL_R
        if b.pos[1] < floor:
            b.pos[1] = floor
            if b.vel[1] < 0:
                b.vel[1] *= -WALL_RESTITUTION
        if b.pos[1] < pc["y_water"]:                   # submerged: drag + buoyancy
            f = max(0.0, 1.0 - WATER_DRAG * SIM_DT)
            b.vel[0] *= f; b.vel[1] *= f; b.vel[2] *= f
            b.vel[1] += GRAVITY * WATER_BUOYANCY * SIM_DT
        b.airborne = False
        return True

    def _contain(self, b: _Ball) -> None:
        """Resolve the ball against its current piece; if it has run off the end,
        hand off to whichever successor piece it's lined up with (that's how a
        fork gets decided). Free-fall (gravity only) if none of them has it —
        that's a jump through open air."""
        cur = self.pieces[b.pi]
        nxt = cur["next"]
        kind = cur["kind"]
        if kind == "funnel":
            if self._funnel_contain(b, cur):
                b.lost = 0.0
                return
        elif kind == "pool":
            self._pool_contain(b, cur)
            b.lost = 0.0
            return
        elif self._tube_contain(b, cur, allow_exit=bool(nxt)):
            b.lost = 0.0
            return

        # Coming out of a WIDE piece, accept a narrower successor anywhere within
        # the wide piece's own bore — a marble still bouncing high in a trough is
        # outside the narrow mouth's radius, and dropping it would strand it. The
        # containment pass below then seats it against the wall, which is what a
        # real intake collar does anyway.
        reach = (cur["r"] if kind == "tube" else 0.0) + BALL_R
        best: tuple[float, int, int] | None = None
        for ni in nxt:
            pc = self.pieces[ni]
            if pc["kind"] == "funnel":
                d = self._probe_funnel(b.pos, pc)
                if d is not None and (best is None or d < best[0]):
                    best = (d, ni, 0)
            elif pc["kind"] == "pool":
                d = math.hypot(b.pos[0] - pc["cx"], b.pos[2] - pc["cz"])
                if d <= pc["r"] + BALL_R and b.pos[1] <= pc["y_rim"] + 14.0 and (best is None or d < best[0]):
                    best = (d, ni, 0)
            else:
                d, k, r_local = self._probe_tube(b.pos, pc)
                if d <= max(r_local + BALL_R, reach) and (best is None or d < best[0]):
                    best = (d, ni, k)
        if best is None:
            b.airborne = True
            b.lost += SIM_DT
            if b.lost > LOST_GRACE:
                self._rescue(b)
            return
        b.pi, b.si, b.lost = best[1], best[2], 0.0
        pc = self.pieces[b.pi]
        if pc["kind"] == "funnel":
            self._funnel_contain(b, pc)
        elif pc["kind"] == "pool":
            self._pool_contain(b, pc)
        else:
            self._seat_into(b, pc)

    def _seat_into(self, b: _Ball, pc: dict) -> None:
        """Put a marble that has just been handed a tube physically INSIDE it.

        Coming out of a wide piece we accept a narrow successor anywhere within
        the wide bore, which means the marble can be outside the narrow one when
        it arrives. Left there, ordinary containment rejects it on every
        subsequent step — it belongs to a piece it isn't in — and it falls
        through the world until the rescue net catches it. Seating it against the
        wall is what a real intake collar does to a marble that arrives wide."""
        segs = pc["_seg"]
        upto = len(segs) if pc.get("catch") else min(len(segs), ENTRY_SCAN)
        best_d, best_k, best_t, best_c = 1e18, 0, 0.0, None
        for k in range(upto):
            a, ab = segs[k]
            c, t = self._closest_on_seg(b.pos, a, ab)
            d = _len(_sub(b.pos, c))
            if d < best_d:
                best_d, best_k, best_t, best_c = d, k, t, c
        if best_c is None:
            return
        b.si = best_k
        maxr = self._radius_at(pc, best_k, best_t) - BALL_R
        if best_d > maxr and best_d > 1e-6:
            n = [(b.pos[i] - best_c[i]) / best_d for i in range(3)]
            b.pos = [best_c[i] + n[i] * maxr for i in range(3)]
            vn = _dot(b.vel, n)
            if vn > 0:
                for i in range(3):
                    b.vel[i] -= (1.0 + WALL_RESTITUTION) * vn * n[i]
        b.airborne = False

    def _rescue(self, b: _Ball) -> None:
        """Backstop: a marble that has touched nothing for a while gets dropped
        into the mouth of the next piece, carrying its speed. Real money rides on
        this race, so 'lost to the void → DNF' can never be an outcome; with the
        hand-off geometry correct this should never actually fire."""
        nxt = self.pieces[b.pi]["next"]
        pc = self.pieces[nxt[0] if nxt else b.pi]
        if pc["kind"] == "pool":
            b.pos = [pc["cx"], pc["y_water"] + 1.0, pc["cz"]]
            b.vel = [0.0, -1.0, 0.0]
        elif pc["kind"] == "funnel":
            b.pos = [pc["cx"] + pc["r_top"] * 0.5, pc["y_top"] - 0.6, pc["cz"]]
            b.vel = [0.0, -1.0, 0.0]
        else:
            a, ab = pc["_seg"][0]
            d = self._unit(ab)
            sp = min(_len(b.vel), MAX_SPEED * 0.45)
            b.pos = [a[0], a[1] - (pc["r"] - BALL_R) * 0.6, a[2]]
            b.vel = [d[0] * sp, d[1] * sp, d[2] * sp]
        b.pi = nxt[0] if nxt else b.pi
        b.si = 0
        b.lost = 0.0
        b.airborne = False

    # ── simulation ───────────────────────────────────────────────────────
    def simulate(self) -> None:
        t = 0.0
        render_dt = 1.0 / self.render_fps
        next_render = 0.0
        steps = int(MAX_RACE_SECONDS / SIM_DT)
        for _ in range(steps):
            self._step(SIM_DT, t)
            if t >= next_render:
                self.frames.append(self._frame())
                next_render += render_dt
            t += SIM_DT
            if all(m.finished for m in self.marbles) and all(_len(m.vel) < 1.0 for m in self.marbles):
                break
        self.frames.append(self._frame())
        self.duration = round(t, 3)
        ranked = sorted(self.marbles, key=lambda m: (
            0 if m.finished else 1,
            m.finish_t if m.finished else 0.0,
            -self._progress(m),
        ))
        self.finish_order = [m.pid for m in ranked]

    def _progress(self, m: _Ball) -> float:
        """How far down the course a marble has got — used only to rank anyone
        who somehow didn't finish. Works across branches (both halves of a fork
        share the same base)."""
        pc = self.pieces[m.pi]
        if pc["kind"] != "tube":
            return pc["prog"] + pc["length"] * 0.5
        segs = max(1, len(pc["_seg"]))
        return pc["prog"] + pc["length"] * (m.si / segs)

    def _frame(self) -> list[float]:
        out: list[float] = []
        for m in self.marbles:
            out.append(round(m.pos[0], 2)); out.append(round(m.pos[1], 2)); out.append(round(m.pos[2], 2))
        return out

    def _step(self, dt: float, t: float) -> None:
        for m in self.marbles:
            # integrate (gravity + drag), clamp speed
            m.vel[1] -= GRAVITY * dt
            damp = 1.0 - AIR_DRAG * dt
            m.vel[0] *= damp; m.vel[1] *= damp; m.vel[2] *= damp
            sp = _len(m.vel)
            if sp > MAX_SPEED:
                f = MAX_SPEED / sp
                m.vel[0] *= f; m.vel[1] *= f; m.vel[2] *= f
            m.pos[0] += m.vel[0] * dt
            m.pos[1] += m.vel[1] * dt
            m.pos[2] += m.vel[2] * dt
            self._contain(m)
            self._collide_obstacles(m)
            if not m.finished:
                self._unstick(m, dt)
                if m.pi > self.finish_pi or (m.pi == self.finish_pi and m.si >= self.finish_seg):
                    m.finished = True
                    m.finish_t = t
        self._collide_balls()

    def _unstick(self, b: _Ball, dt: float) -> None:
        """Second backstop: a marble parked in a dip (wedged against a bumper, or
        boxed in by the pack) gets a gentle shove along the chute until it's
        rolling again — a stalled marble would otherwise hang the whole race for
        everyone. Weak enough to read as the track's own slope."""
        if _len(b.vel) > STALL_SPEED:
            b.slow = 0.0
            return
        b.slow += dt
        if b.slow < STALL_GRACE:
            return
        pc = self.pieces[b.pi]
        if pc["kind"] != "tube":
            d = [0.0, -1.0, 0.0]
        else:
            segs = pc["_seg"]
            d = self._unit(segs[min(b.si, len(segs) - 1)][1])
        for i in range(3):
            b.vel[i] += d[i] * STALL_PUSH * dt

    def _collide_obstacles(self, m: _Ball) -> None:
        for ob in self.obstacles:
            c = ob["c"]
            delta = [m.pos[0] - c[0], m.pos[1] - c[1], m.pos[2] - c[2]]
            dist = _len(delta)
            mind = BALL_R + ob["r"]
            if dist < mind and dist > 1e-6:
                n = [delta[0] / dist, delta[1] / dist, delta[2] / dist]
                for i in range(3):
                    m.pos[i] = c[i] + n[i] * mind
                vn = _dot(m.vel, n)
                if vn < 0:
                    for i in range(3):
                        m.vel[i] -= (1.0 + BUMPER_RESTITUTION) * vn * n[i]

    def _collide_balls(self) -> None:
        ms = self.marbles
        dd = 2 * BALL_R
        for i in range(len(ms)):
            a = ms[i]
            for j in range(i + 1, len(ms)):
                b = ms[j]
                delta = _sub(b.pos, a.pos)
                dist = _len(delta)
                if dist >= dd or dist < 1e-6:
                    continue
                n = [delta[0] / dist, delta[1] / dist, delta[2] / dist]
                overlap = dd - dist
                for k in range(3):
                    a.pos[k] -= n[k] * overlap * 0.5
                    b.pos[k] += n[k] * overlap * 0.5
                va = _dot(a.vel, n)
                vb = _dot(b.vel, n)
                if va - vb <= 0:
                    continue
                imp = (va - vb) * BALL_RESTITUTION
                for k in range(3):
                    a.vel[k] -= imp * n[k]
                    b.vel[k] += imp * n[k]

    # ── outputs for the transport / client ───────────────────────────────
    _TUBE_KEYS = ("kind", "path", "r", "r2", "next", "branch", "steep", "catch",
                  "chamber", "lip", "taper", "runin", "finish")
    _FUNNEL_KEYS = ("kind", "cx", "cz", "y_top", "y_hole", "r_top", "r_hole", "next")
    _POOL_KEYS = ("kind", "cx", "cz", "r", "y_water", "y_rim", "y_floor", "next")

    def course_geometry(self) -> dict:
        keys = {"tube": self._TUBE_KEYS, "funnel": self._FUNNEL_KEYS, "pool": self._POOL_KEYS}
        pieces = [{k: pc[k] for k in keys[pc["kind"]] if k in pc} for pc in self.pieces]
        return {"type": self.course["type"], "tier": self.tier,
                "pieces": pieces, "radius": BALL_R,
                "tube_r": TUBE_R, "fps": self.render_fps, "obstacles": self.obstacles,
                "finish_point": self.finish_point, "finish_normal": self.finish_normal,
                "finish_pi": self.finish_pi, "spawn": self.course["spawn"]}

    def finish_times(self) -> dict[str, float]:
        """When each marble crossed the line, in race seconds. The client needs
        this to call the race live — to light the gate, lock a place in as it
        happens and name the winner on the spot, instead of only revealing the
        result in a table once playback is over."""
        return {m.pid: round(m.finish_t, 3) if m.finished else -1.0 for m in self.marbles}

    def paths(self) -> dict[str, list[float]]:
        out: dict[str, list[float]] = {m.pid: [] for m in self.marbles}
        for frame in self.frames:
            for mi, m in enumerate(self.marbles):
                base = mi * 3
                out[m.pid].extend(frame[base:base + 3])
        return out

    def frame_count(self) -> int:
        return len(self.frames)


def marble_payouts(order: list[str], wagers: dict[str, int]) -> dict[str, dict]:
    """House-funded multipliers by placement (relative to each racer's OWN wager).

    2-3 racers: 1st doubles their wager. 4+ racers: 1st triples, 2nd doubles.
    Everyone else just loses their wager. ``payout`` is what to credit back
    (0 = nothing returned); ``net`` is the profit/loss vs. the wager."""
    n = len(order)
    res: dict[str, dict] = {}
    for place, pid in enumerate(order, start=1):
        w = max(0, int(wagers.get(pid, 0)))
        mult = 0
        if n <= 3:
            if place == 1:
                mult = 2
        else:
            if place == 1:
                mult = 3
            elif place == 2:
                mult = 2
        res[pid] = {"place": place, "multiplier": mult, "payout": w * mult, "net": w * mult - w}
    return res
