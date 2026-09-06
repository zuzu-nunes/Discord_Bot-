"""Game Show Gauntlet — a multiplayer party mode for the Discord Activity.

A 2-8 player gauntlet runs a fixed number of fast minigame rounds with
cumulative scoring. Each round is one of four types; the round plan is an
rng-shuffled cycle of the types with **no immediate repeats**, so back-to-back
rounds always feel different even when the same type comes up twice in a game.

Round types
-----------
* ``"trivia"``  — The engine does NOT fetch questions; the cog injects one via
  ``set_trivia(question, options[4], correct_index)`` and players ``answer(pid,
  index)``. Every player who answers correctly gets ``TRIVIA_POINTS`` (2) points.
  We deliberately do **not** reward "first correct" because the engine can't
  trust client-reported timing — equal credit for all correct answers is fair.

* ``"number"`` — "Price Is Right": guess the secret number, CLOSEST WITHOUT
  GOING OVER wins (``CLOSEST_POINTS``); second-closest under gets
  ``SECOND_POINTS``. If everyone overbids, the closest overall still wins (so a
  round always has a winner) — see ``_score_number``.

* ``"reaction"`` — Quick-draw. The engine stores a per-round rng "go delay"
  (``REACTION_DELAY_MIN``..``REACTION_DELAY_MAX`` ms) which the cog/client uses
  to schedule the "GO!" prompt. Players submit a client-measured ``reaction_ms``.
  TRUST MODEL: the engine cannot verify client timing, so it applies a single
  cheap guard — any reaction below ``REACTION_FALSE_START_MS`` (120 ms) is
  treated as a false start and **disqualified for the round**. Fastest 3 pts,
  second 1 pt.

* ``"count"`` — Quick Count. A flash of emojis appears for a fraction of a
  second; players estimate how many. Closest 3 pts, second 1 pt. The engine
  generates the items + flash duration (shorter on hard).

* ``"precision"`` — Bullseye. A target is shown on a dial and a needle sweeps
  back and forth; tap to stop it as close to the target as possible. Closest
  3 pts, second 1 pt. The sweep is faster on hard. (This replaces the old,
  clunky read-the-crowd "dial" round.)

* ``"math"`` — HARD MODE ONLY. The engine generates a mental-arithmetic
  expression and players submit a numeric answer. Closest 3 pts, second 1 pt.

* ``"sequence"`` — Spot the pattern. The engine shows four terms of an
  arithmetic / geometric / Fibonacci / square / triangular run; players guess
  the fifth. Closest 3 pts, second 1 pt.

* ``"oddone"`` — Odd one out. Four numbers where exactly one breaks a shared
  property (parity / prime / perfect-square / multiple-of-k). Everyone who
  picks the odd one scores (``ODDONE_POINTS``) — the same all-correct model as
  trivia, but fully engine-generated (no external API).

* ``"tap"`` — Rapid tap. Mash within a fixed window; most taps wins (3 pts,
  second 1 pt). Client-reported count under the same trust model as reaction,
  clamped to ``TAP_CAP``.

* ``"scramble"`` — Word scramble. The engine scrambles a word's letters from
  the Wordle bank; players type the unscrambled word. Exact (case-insensitive)
  match scores (``SCRAMBLE_POINTS``). This is the one round with a TEXT answer.

Difficulty
----------
``GauntletTable(difficulty="easy"|"hard")``:

* easy — 5 round types (trivia/number/reaction/count/precision), number
  1-1000, GO delay 1.5-5 s, slower count flash + dial sweep. ``EASY_ROUNDS`` (5).
* hard — adds the ``math`` round, number range 1-10,000, GO delay 1.5-8 s,
  faster count flash + dial sweep, and the cog fetches *hard* trivia.
  ``HARD_ROUNDS`` (10) — a longer, sweatier show.

Pure game logic — no networking, no Discord, no balances. Injectable rng so a
seeded game is fully deterministic. ``state_for(pid)`` hides every secret
(the count answer, the secret number, the trivia correct index, and other
players' answers) until the round resolves into the intermission.
"""

from __future__ import annotations

import random

from utils.wordle_words import WORDLE_WORDS

ROUND_TYPES: tuple[str, ...] = (
    "trivia", "number", "reaction", "count", "precision",
    "sequence", "oddone", "tap", "scramble",
)
ROUND_TYPES_HARD: tuple[str, ...] = ROUND_TYPES + ("math",)

# Default round counts per difficulty (the cog passes these to the table).
EASY_ROUNDS = 5
HARD_ROUNDS = 10

# Scoring.
TRIVIA_POINTS = 2      # every correct trivia answer earns this
CLOSEST_POINTS = 3     # closest in number / reaction / count / precision / math
SECOND_POINTS = 1      # second-closest

# Number round bounds (inclusive).
NUMBER_MIN = 1
NUMBER_MAX = 1000
NUMBER_MAX_HARD = 10_000

# Reaction round.
REACTION_DELAY_MIN = 1500     # ms — earliest the cog should fire "GO!"
REACTION_DELAY_MAX = 5000     # ms — latest
REACTION_DELAY_MAX_HARD = 8000  # hard mode: longer, sweatier fake-outs
REACTION_FALSE_START_MS = 120  # below this = humanly impossible = disqualified

# Count round — flash a pile of emojis; players estimate the total.
COUNT_EMOJIS = ("🪙", "⭐", "💎", "🍒", "🔵", "🟢", "🟡", "🟣")
COUNT_MIN, COUNT_MAX = 8, 28
COUNT_MIN_HARD, COUNT_MAX_HARD = 16, 46
COUNT_FLASH_MS = 1500          # how long the pile is visible (easy)
COUNT_FLASH_MS_HARD = 900      # shorter = harder
COUNT_ANSWER_CAP = 999

# Precision round — a needle sweeps a 0-100 dial; stop it on the target.
PRECISION_SWEEP_MS = 2000      # one full sweep (easy)
PRECISION_SWEEP_MS_HARD = 1300  # faster = harder

# Math round answer clamp (hard mode) — keeps absurd troll inputs in range.
MATH_ANSWER_CAP = 1_000_000

# Sequence round — spot the pattern; closest to the next term wins.
SEQ_ANSWER_CAP = 10_000_000

# Odd-one-out — four numbers, one breaks a shared property; everyone correct
# scores (same all-correct model as trivia, but fully engine-generated).
ODDONE_POINTS = TRIVIA_POINTS

# Rapid-tap — mash within a window; most taps wins. Client-reported (same trust
# model as reaction), clamped so a troll can't submit an absurd count.
TAP_WINDOW_MS = 4000
TAP_WINDOW_MS_HARD = 3000
TAP_CAP = 150

# Word scramble — unscramble letters into the hidden word; exact match scores.
SCRAMBLE_POINTS = TRIVIA_POINTS
SCRAMBLE_MAX_LEN = 24

PHASES = ("waiting", "round", "intermission", "gameover")


def _score_number(answers: dict, number: int) -> dict[str, int]:
    """'Closest without going over' for the number round, with a closest-overall
    fallback when everyone overbids so a round always has a winner."""
    under = [(pid, number - int(v)) for pid, v in answers.items() if int(v) <= number]
    if under:
        return _score_closest(under)
    return _score_closest([(pid, abs(int(v) - number)) for pid, v in answers.items()])


def _gen_math(rng: random.Random) -> dict:
    """One mental-arithmetic puzzle: {"expr": display string, "answer": int}."""
    kind = rng.choice(("mul", "mixed", "pct"))
    if kind == "mul":
        a, b = rng.randint(12, 99), rng.randint(12, 99)
        return {"expr": f"{a} × {b}", "answer": a * b}
    if kind == "mixed":
        a, c, b = rng.randint(13, 79), rng.randint(3, 9), rng.randint(17, 94)
        return {"expr": f"{a} × {c} + {b}", "answer": a * c + b}
    p = rng.choice((15, 25, 35, 45, 65, 75, 85))
    n = rng.randint(120, 980)
    return {"expr": f"{p}% of {n}", "answer": round(p * n / 100)}


def _is_prime(n: int) -> bool:
    if n < 2:
        return False
    if n < 4:
        return True
    if n % 2 == 0:
        return False
    i = 3
    while i * i <= n:
        if n % i == 0:
            return False
        i += 2
    return True


def _sample_distinct(rng: random.Random, n: int, gen, tries: int = 300) -> list[int]:
    """Up to ``n`` distinct values from repeated ``gen()`` calls."""
    out: list[int] = []
    for _ in range(tries):
        v = gen()
        if v not in out:
            out.append(v)
            if len(out) == n:
                break
    return out


def _gen_sequence(rng: random.Random, hard: bool = False) -> dict:
    """A numeric pattern: show the first four terms, the fifth is the answer.
    Returns {"shown": [int]*4, "answer": int}."""
    kind = rng.choice(("arith", "geom", "fib", "square", "tri"))
    if kind == "arith":
        a = rng.randint(1, 60 if hard else 30)
        d = rng.randint(2, 25 if hard else 12)
        seq = [a + d * i for i in range(5)]
    elif kind == "geom":
        a = rng.randint(1, 8)
        r = rng.choice((2, 3, 4) if hard else (2, 3))
        seq = [a * r ** i for i in range(5)]
    elif kind == "fib":
        x = rng.randint(1, 6)
        y = rng.randint(x + 1, x + 9)
        seq = [x, y]
        while len(seq) < 5:
            seq.append(seq[-1] + seq[-2])
    elif kind == "square":
        s0 = rng.randint(1, 7 if hard else 4)
        seq = [(s0 + i) ** 2 for i in range(5)]
    else:  # tri — first differences grow by one each step
        step = rng.randint(2, 5)
        seq = [rng.randint(1, 9)]
        for _ in range(4):
            seq.append(seq[-1] + step)
            step += 1
    return {"shown": seq[:-1], "answer": seq[-1]}


def _gen_oddone(rng: random.Random, hard: bool = False) -> dict:
    """Four numbers where exactly one breaks a shared property. Returns
    {"options": [str]*4, "correct": int, "rule": str}."""
    hi = 150 if hard else 60
    kind = rng.choice(("parity", "prime", "square", "multiple"))
    if kind == "parity":
        if rng.random() < 0.5:
            ins = _sample_distinct(rng, 3, lambda: rng.randrange(2, hi, 2))
            out, rule = rng.randrange(1, hi, 2), "the rest are all even"
        else:
            ins = _sample_distinct(rng, 3, lambda: rng.randrange(1, hi, 2))
            out, rule = rng.randrange(2, hi, 2), "the rest are all odd"
    elif kind == "prime":
        primes = [p for p in range(2, hi) if _is_prime(p)]
        comps = [c for c in range(4, hi) if not _is_prime(c)]
        if rng.random() < 0.5:
            ins, out, rule = rng.sample(primes, 3), rng.choice(comps), "the rest are all prime"
        else:
            ins, out, rule = rng.sample(comps, 3), rng.choice(primes), "the rest aren't prime"
    elif kind == "square":
        squares = [i * i for i in range(2, int(hi ** 0.5) + 1)]
        nonsquares = [n for n in range(2, hi) if int(n ** 0.5 + 1e-9) ** 2 != n]
        ins, out, rule = rng.sample(squares, 3), rng.choice(nonsquares), "the rest are perfect squares"
    else:  # multiple of k
        k = rng.choice((4, 6, 7, 8) if hard else (3, 4, 5, 6))
        ins = rng.sample(list(range(k, hi, k)), 3)
        out = rng.choice([n for n in range(2, hi) if n % k != 0])
        rule = f"the rest are multiples of {k}"
    options = list(ins)
    idx = rng.randint(0, 3)
    options.insert(idx, out)
    return {"options": [str(n) for n in options], "correct": idx, "rule": rule}


def _gen_scramble(rng: random.Random, words: list[str]) -> dict:
    """Pick a word and shuffle its letters. Returns
    {"answer": lowercase word, "scramble": UPPERCASE shuffled letters}."""
    word = rng.choice(words).lower()
    scrambled = list(word)
    for _ in range(20):
        rng.shuffle(scrambled)
        if "".join(scrambled) != word:
            break
    return {"answer": word, "scramble": "".join(scrambled).upper()}


def _build_round_plan(rng: random.Random, rounds: int,
                      types: tuple[str, ...] = ROUND_TYPES) -> list[str]:
    """Return a list of ``rounds`` round types: an rng-shuffled cycle of
    ``types`` with no two adjacent entries equal."""
    plan: list[str] = []
    pool: list[str] = []
    while len(plan) < rounds:
        if not pool:
            pool = list(types)
            rng.shuffle(pool)
            # Avoid an immediate repeat across the shuffle boundary.
            if plan and pool[0] == plan[-1] and len(pool) > 1:
                pool[0], pool[1] = pool[1], pool[0]
        nxt = pool.pop(0)
        if plan and nxt == plan[-1]:
            # Extremely rare fallback (e.g. tiny ROUND_TYPES) — find any other.
            alt_idx = next((i for i, x in enumerate(pool) if x != plan[-1]), None)
            if alt_idx is not None:
                pool.insert(0, nxt)
                nxt = pool.pop(alt_idx + 1)
        plan.append(nxt)
    return plan


def _score_closest(entries: list[tuple[str, float]]) -> dict[str, int]:
    """Award points by closeness. ``entries`` is a list of (pid, distance).

    Smallest distance(s) share ``CLOSEST_POINTS``; the next distinct
    distance(s) share ``SECOND_POINTS``. Returns {pid: points} for scorers only.
    """
    if not entries:
        return {}
    by_dist: dict[float, list[str]] = {}
    for pid, dist in entries:
        by_dist.setdefault(dist, []).append(pid)
    ordered = sorted(by_dist.items(), key=lambda kv: kv[0])
    points: dict[str, int] = {}
    for pid in ordered[0][1]:
        points[pid] = CLOSEST_POINTS
    if len(ordered) > 1:
        for pid in ordered[1][1]:
            points[pid] = SECOND_POINTS
    return points


class GauntletTable:
    def __init__(self, rng: random.Random | None = None, rounds: int = EASY_ROUNDS,
                 difficulty: str = "easy"):
        self._rng = rng or random
        self.rounds_total = max(1, int(rounds))
        self.difficulty = "hard" if difficulty == "hard" else "easy"
        self.round_types = ROUND_TYPES_HARD if self.difficulty == "hard" else ROUND_TYPES
        hard = self.difficulty == "hard"
        self._num_max = NUMBER_MAX_HARD if hard else NUMBER_MAX
        self._react_delay_max = REACTION_DELAY_MAX_HARD if hard else REACTION_DELAY_MAX
        self._count_min = COUNT_MIN_HARD if hard else COUNT_MIN
        self._count_max = COUNT_MAX_HARD if hard else COUNT_MAX
        self._count_flash_ms = COUNT_FLASH_MS_HARD if hard else COUNT_FLASH_MS
        self._sweep_ms = PRECISION_SWEEP_MS_HARD if hard else PRECISION_SWEEP_MS
        self._tap_ms = TAP_WINDOW_MS_HARD if hard else TAP_WINDOW_MS
        self.seats: list[dict] = []
        self.phase = "waiting"  # waiting | round | intermission | gameover

        self.plan: list[str] = []
        self.round_no = 0          # 1-based; 0 = not started
        self.round_type: str | None = None

        # Per-round mutable state.
        self._answers: dict[str, object] = {}      # pid -> raw answer
        self._number: int | None = None            # number-round secret
        self._go_delay: int | None = None          # reaction go delay (ms)
        self._trivia: dict | None = None           # {question, options, correct}
        self._math: dict | None = None             # hard-mode {expr, answer}
        self._count_items: list[str] | None = None  # count-round emoji pile
        self._target: int | None = None            # precision-round target 0-100
        self._sequence: dict | None = None         # sequence {shown, answer}
        self._oddone: dict | None = None           # odd-one-out {options, correct, rule}
        self._scramble: dict | None = None         # scramble {answer, scramble}

        self.last_results: dict | None = None      # last resolved round payload
        self.winner: dict | None = None            # set at gameover
        self.log: list[str] = []

    # ── seating ──────────────────────────────────────────────────────────
    def get(self, pid: str) -> dict | None:
        return next((s for s in self.seats if s["pid"] == pid), None)

    def seat(self, pid: str, name: str, uid: int) -> dict:
        if self.phase != "waiting":
            return {"ok": False, "error": "Game already started."}
        if self.get(pid):
            return {"ok": False, "error": "Already seated."}
        if len(self.seats) >= 8:
            return {"ok": False, "error": "Table is full (8 max)."}
        self.seats.append({"pid": pid, "name": name, "uid": uid, "points": 0})
        self._log(f"{name} joined")
        return {"ok": True}

    def remove(self, pid: str) -> dict:
        seat = self.get(pid)
        if not seat:
            return {"ok": False, "error": "Not seated."}
        self.seats.remove(seat)
        self._answers.pop(pid, None)
        self._log(f"{seat['name']} left")
        if self.phase == "round":
            if len(self.seats) < 2:
                self._end_game()
            elif self._all_answered():
                self._resolve_round()
        elif self.phase == "intermission" and len(self.seats) < 2:
            self._end_game()
        return {"ok": True}

    # ── game lifecycle ───────────────────────────────────────────────────
    def can_start(self) -> bool:
        return self.phase == "waiting" and 2 <= len(self.seats) <= 8

    def start_game(self) -> dict:
        if not self.can_start():
            return {"ok": False, "error": "Need 2-8 players in the lobby."}
        self.plan = _build_round_plan(self._rng, self.rounds_total, self.round_types)
        self.round_no = 0
        self.phase = "intermission"  # ready to enter round 1
        self._log("Game started")
        return {"ok": True}

    def start_round(self) -> dict:
        if self.phase not in ("intermission",):
            return {"ok": False, "error": "Can't start a round right now."}
        if not self.plan:
            return {"ok": False, "error": "Game has not started."}
        if len(self.seats) < 2:
            self._end_game()
            return {"ok": False, "error": "Not enough players."}
        if self.round_no >= self.rounds_total:
            self._end_game()
            return {"ok": False, "error": "All rounds complete."}

        self.round_no += 1
        self.round_type = self.plan[self.round_no - 1]
        self._answers = {}
        self._target = None
        self._number = None
        self._go_delay = None
        self._trivia = None
        self._math = None
        self._count_items = None
        self._sequence = None
        self._oddone = None
        self._scramble = None
        self.phase = "round"

        hard = self.difficulty == "hard"
        if self.round_type == "number":
            self._number = self._rng.randint(NUMBER_MIN, self._num_max)
        elif self.round_type == "reaction":
            self._go_delay = self._rng.randint(REACTION_DELAY_MIN, self._react_delay_max)
        elif self.round_type == "count":
            n = self._rng.randint(self._count_min, self._count_max)
            self._count_items = [self._rng.choice(COUNT_EMOJIS) for _ in range(n)]
        elif self.round_type == "precision":
            self._target = self._rng.randint(5, 95)  # avoid the extreme edges
        elif self.round_type == "math":
            self._math = _gen_math(self._rng)
        elif self.round_type == "sequence":
            self._sequence = _gen_sequence(self._rng, hard)
        elif self.round_type == "oddone":
            self._oddone = _gen_oddone(self._rng, hard)
        elif self.round_type == "scramble":
            self._scramble = _gen_scramble(self._rng, WORDLE_WORDS)
        # trivia waits for set_trivia; "tap" needs no secret (fixed window).
        # phase is "round" already (trivia just has no question yet).
        self._log(f"Round {self.round_no}/{self.rounds_total}: {self.round_type}")
        return {"ok": True}

    def set_trivia(self, question: str, options: list[str], correct_index: int) -> dict:
        if self.phase != "round" or self.round_type != "trivia":
            return {"ok": False, "error": "Not a trivia round."}
        if self._trivia is not None:
            return {"ok": False, "error": "Question already set."}
        opts = list(options)
        if len(opts) != 4:
            return {"ok": False, "error": "Trivia needs exactly 4 options."}
        if not (0 <= int(correct_index) < 4):
            return {"ok": False, "error": "correct_index must be 0-3."}
        self._trivia = {
            "question": str(question),
            "options": [str(o) for o in opts],
            "correct": int(correct_index),
        }
        return {"ok": True}

    # ── answers ──────────────────────────────────────────────────────────
    def _alive(self) -> list[dict]:
        return list(self.seats)

    def _accepting(self) -> bool:
        if self.phase != "round":
            return False
        if self.round_type == "trivia" and self._trivia is None:
            return False
        return True

    def answer(self, pid: str, value) -> dict:
        if self.phase != "round":
            return {"ok": False, "error": "No round is taking answers."}
        if not self.get(pid):
            return {"ok": False, "error": "You're not seated."}
        if self.round_type == "trivia" and self._trivia is None:
            return {"ok": False, "error": "Question not set yet."}
        if pid in self._answers:
            return {"ok": False, "error": "You already answered."}

        parsed = self._parse_answer(value)
        if parsed.get("ok") is False:
            return parsed
        self._answers[pid] = parsed["value"]
        if self._all_answered():
            self._resolve_round()
        return {"ok": True}

    def _parse_answer(self, value) -> dict:
        # Scramble is the one round with a text answer.
        if self.round_type == "scramble":
            s = str(value).strip()
            if not s:
                return {"ok": False, "error": "Type your word."}
            if len(s) > SCRAMBLE_MAX_LEN or not s.isalpha():
                return {"ok": False, "error": "Letters only."}
            return {"ok": True, "value": s.lower()}
        try:
            n = int(value)
        except (TypeError, ValueError):
            return {"ok": False, "error": "Answer must be a number."}
        if self.round_type in ("trivia", "oddone"):
            if not (0 <= n < 4):
                return {"ok": False, "error": "Pick an option 0-3."}
        elif self.round_type == "precision":
            n = max(0, min(100, n))
        elif self.round_type == "number":
            n = max(NUMBER_MIN, min(self._num_max, n))
        elif self.round_type == "count":
            n = max(0, min(COUNT_ANSWER_CAP, n))
        elif self.round_type == "reaction":
            if n < 0:
                return {"ok": False, "error": "Reaction time can't be negative."}
        elif self.round_type == "math":
            n = max(-MATH_ANSWER_CAP, min(MATH_ANSWER_CAP, n))
        elif self.round_type == "sequence":
            n = max(-SEQ_ANSWER_CAP, min(SEQ_ANSWER_CAP, n))
        elif self.round_type == "tap":
            n = max(0, min(TAP_CAP, n))
        return {"ok": True, "value": n}

    def _all_answered(self) -> bool:
        alive = self._alive()
        return bool(alive) and all(s["pid"] in self._answers for s in alive)

    def force_resolve(self) -> dict:
        if self.phase != "round":
            return {"ok": False, "error": "No round in progress."}
        if self.round_type == "trivia" and self._trivia is None:
            return {"ok": False, "error": "No question set to resolve."}
        self._resolve_round()
        return {"ok": True}

    # ── resolution ───────────────────────────────────────────────────────
    def _resolve_round(self) -> None:
        rtype = self.round_type
        answers = dict(self._answers)
        awarded: dict[str, int] = {}
        reveal: dict = {}

        if rtype == "trivia":
            correct = self._trivia["correct"]
            for pid, idx in answers.items():
                if idx == correct:
                    awarded[pid] = TRIVIA_POINTS
            reveal = {
                "question": self._trivia["question"],
                "options": self._trivia["options"],
                "correct": correct,
            }
        elif rtype == "precision":
            entries = [(pid, abs(int(v) - self._target)) for pid, v in answers.items()]
            awarded = _score_closest(entries)
            reveal = {"target": self._target}
        elif rtype == "count":
            count = len(self._count_items)
            entries = [(pid, abs(int(v) - count)) for pid, v in answers.items()]
            awarded = _score_closest(entries)
            reveal = {"count": count, "items": list(self._count_items)}
        elif rtype == "number":
            awarded = _score_number(answers, self._number)
            reveal = {"number": self._number, "range": [NUMBER_MIN, self._num_max]}
        elif rtype == "math":
            answer = self._math["answer"]
            entries = [(pid, abs(int(v) - answer)) for pid, v in answers.items()]
            awarded = _score_closest(entries)
            reveal = {"expr": self._math["expr"], "answer": answer}
        elif rtype == "reaction":
            valid = [(pid, int(v)) for pid, v in answers.items()
                     if int(v) >= REACTION_FALSE_START_MS]
            false_starts = [pid for pid, v in answers.items()
                            if int(v) < REACTION_FALSE_START_MS]
            # Faster = better, so distance is the time itself.
            awarded = _score_closest([(pid, ms) for pid, ms in valid])
            reveal = {"go_delay": self._go_delay, "false_starts": false_starts}
        elif rtype == "sequence":
            ans = self._sequence["answer"]
            entries = [(pid, abs(int(v) - ans)) for pid, v in answers.items()]
            awarded = _score_closest(entries)
            reveal = {"sequence": list(self._sequence["shown"]), "answer": ans}
        elif rtype == "oddone":
            correct = self._oddone["correct"]
            for pid, idx in answers.items():
                if int(idx) == correct:
                    awarded[pid] = ODDONE_POINTS
            reveal = {
                "options": list(self._oddone["options"]),
                "correct": correct,
                "rule": self._oddone["rule"],
            }
        elif rtype == "tap":
            # Most taps wins → smallest distance is the negated count.
            entries = [(pid, -int(v)) for pid, v in answers.items()]
            awarded = _score_closest(entries)
            reveal = {"window_ms": self._tap_ms}
        elif rtype == "scramble":
            target = self._scramble["answer"]
            for pid, v in answers.items():
                if str(v).strip().lower() == target:
                    awarded[pid] = SCRAMBLE_POINTS
            reveal = {"answer": target, "scramble": self._scramble["scramble"]}

        # Apply points to seats.
        for pid, pts in awarded.items():
            seat = self.get(pid)
            if seat:
                seat["points"] += pts

        answer_view = []
        for pid, v in answers.items():
            seat = self.get(pid)
            answer_view.append({
                "pid": pid,
                "name": seat["name"] if seat else pid,
                "uid": seat["uid"] if seat else None,
                "answer": v,
                "points": awarded.get(pid, 0),
            })

        self.last_results = {
            "round_no": self.round_no,
            "type": rtype,
            "answers": answer_view,
            "awarded": dict(awarded),
            "reveal": reveal,
        }
        self.phase = "intermission"
        self._log(f"Round {self.round_no} resolved ({rtype})")

        if self.round_no >= self.rounds_total:
            self._end_game()

    def _end_game(self) -> None:
        self.phase = "gameover"
        standings = self._standings()
        self.winner = standings[0] if standings else None
        self._log("Game over")

    # ── standings ────────────────────────────────────────────────────────
    def _standings(self) -> list[dict]:
        """Rank seats by points (desc). Ties share a rank (1,1,3...) and are
        flagged with ``tied``."""
        rows = sorted(self.seats, key=lambda s: -s["points"])
        standings: list[dict] = []
        last_points = None
        last_rank = 0
        # Count occurrences for tie flagging.
        point_counts: dict[int, int] = {}
        for s in rows:
            point_counts[s["points"]] = point_counts.get(s["points"], 0) + 1
        for i, s in enumerate(rows):
            if s["points"] != last_points:
                last_rank = i + 1
                last_points = s["points"]
            standings.append({
                "pid": s["pid"],
                "name": s["name"],
                "uid": s["uid"],
                "points": s["points"],
                "rank": last_rank,
                "tied": point_counts[s["points"]] > 1,
            })
        return standings

    def result(self) -> dict:
        standings = self._standings()
        podium = [s["uid"] for s in standings[:3]]
        return {"standings": standings, "podium": podium}

    # ── serialization ────────────────────────────────────────────────────
    def state_for(self, pid: str) -> dict:
        st: dict = {
            "phase": self.phase,
            "you": pid,
            "round_no": self.round_no,
            "rounds_total": self.rounds_total,
            "round_type": self.round_type if self.phase == "round" else None,
            "difficulty": self.difficulty,
            "standings": self._standings(),
            "log": list(self.log),
        }

        if self.phase == "round":
            st["answered"] = [s["pid"] for s in self.seats if s["pid"] in self._answers]
            st["your_answer"] = self._answers.get(pid)
            st["accepting"] = self._accepting()
            rtype = self.round_type
            if rtype == "trivia":
                if self._trivia is not None:
                    # Question + options WITHOUT the correct index.
                    st["trivia"] = {
                        "question": self._trivia["question"],
                        "options": self._trivia["options"],
                    }
                else:
                    st["trivia"] = None  # waiting for the cog to inject one
            elif rtype == "precision":
                # The target is VISIBLE (you aim at it); the skill is timing
                # the sweeping needle, not guessing where it is.
                st["precision"] = {"target": self._target, "sweep_ms": self._sweep_ms}
            elif rtype == "count":
                # The emoji pile to flash. (The count itself stays out of the
                # payload — len(items) is derivable, same trust model as the
                # client-timed reaction round.)
                st["count"] = {"items": list(self._count_items), "flash_ms": self._count_flash_ms}
            elif rtype == "number":
                st["number"] = {"range": [NUMBER_MIN, self._num_max]}
            elif rtype == "reaction":
                st["reaction"] = {"go_delay": self._go_delay}
            elif rtype == "math":
                # Expression is public; the answer stays hidden until reveal.
                st["math"] = {"expr": self._math["expr"]}
            elif rtype == "sequence":
                # Show the visible terms; the next term stays hidden.
                st["sequence"] = {"shown": list(self._sequence["shown"])}
            elif rtype == "oddone":
                # Options are public; the correct index + rule hide until reveal.
                st["oddone"] = {"options": list(self._oddone["options"])}
            elif rtype == "tap":
                st["tap"] = {"window_ms": self._tap_ms}
            elif rtype == "scramble":
                # Scrambled letters are public; the word hides until reveal.
                st["scramble"] = {"scramble": self._scramble["scramble"]}

        if self.phase == "intermission":
            st["last_results"] = self.last_results

        if self.phase == "gameover":
            st["last_results"] = self.last_results
            st["winner"] = self.winner
            st["result"] = self.result()

        return st

    # ── internal ─────────────────────────────────────────────────────────
    def _log(self, msg: str) -> None:
        self.log.append(msg)
        if len(self.log) > 100:
            self.log = self.log[-100:]
