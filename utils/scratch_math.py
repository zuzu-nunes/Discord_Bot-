"""Scratch card grid generation and EV computation.

Pre-determined outcome system: the full result (number of wins, which symbols)
is decided before the grid is built. The grid is a presentation layer.
Zero Discord dependencies — pure math and RNG.
"""

import random
from collections import Counter

from utils.ServerLeaderboard import (
    SCRATCH_PAYTABLE,
    SCRATCH_GRID_SIZE,
    SCRATCH_BINGO_PAYOUTS,
)

HIT = "✅"
MISS = "🔴"
WILD = "🃏"

# All 10 possible bingo lines in a 4x4 grid
BINGO_LINES = (
    [[r * 4 + c for c in range(4)] for r in range(4)]     # 4 rows
    + [[r * 4 + c for r in range(4)] for c in range(4)]   # 4 cols
    + [[i * 4 + i for i in range(4)]]                      # main diagonal
    + [[i * 4 + (3 - i) for i in range(4)]]                # anti diagonal
)


# ── Matching grid generation ────────────────────────────────────────────

def generate_matching_grid(rng: random.Random, tier_data: dict) -> dict:
    """Generate a pre-determined matching scratch card.

    Returns dict with:
        grid: list[str]                  — the symbols (length = grid_size)
        wins: list[tuple[str, int]]      — [(symbol, base_payout_mult), ...]
        all_match: bool                  — whether all-match bonus applies
    """
    paytable = tier_data.get("paytable", SCRATCH_PAYTABLE)
    grid_size = tier_data.get("grid_size", SCRATCH_GRID_SIZE)
    wild_count = tier_data.get("wilds", 0)
    multi_win_probs = tier_data["multi_win_probs"]
    win_weights = tier_data["win_weights"]
    all_match_bonus = tier_data.get("all_match_bonus", 0)
    all_match_chance = tier_data.get("all_match_chance", 0)

    symbols = list(win_weights.keys())
    weights = list(win_weights.values())

    # Roll number of wins
    num_wins = rng.choices([0, 1, 2, 3], weights=multi_win_probs, k=1)[0]
    max_possible = min(grid_size // 3, len(symbols))
    num_wins = min(num_wins, max_possible)

    if num_wins == 0:
        grid = _generate_losing_grid(rng, symbols, grid_size)
        return {"grid": grid, "wins": [], "all_match": False}

    # Check for all-match jackpot (only on 1-win outcomes)
    if num_wins == 1 and all_match_bonus and all_match_chance > 0 and rng.random() < all_match_chance:
        sym = rng.choices(symbols, weights=weights, k=1)[0]
        grid = [sym] * grid_size
        # Place cosmetic wilds
        if wild_count > 0:
            positions = rng.sample(range(grid_size), min(wild_count, grid_size))
            for pos in positions:
                grid[pos] = WILD
        return {"grid": grid, "wins": [(sym, paytable[sym])], "all_match": True}

    # Pick winning symbols — first from full pool, subsequent from bottom half
    chosen_symbols = []
    available_syms = list(symbols)
    available_wts = list(weights)

    for i in range(num_wins):
        if not available_syms:
            break
        sym = rng.choices(available_syms, weights=available_wts, k=1)[0]
        chosen_symbols.append(sym)
        # Remove chosen symbol
        idx = available_syms.index(sym)
        available_syms.pop(idx)
        available_wts.pop(idx)
        # After first pick, restrict to bottom half of remaining paytable
        if i == 0 and num_wins > 1 and available_syms:
            sorted_syms = sorted(available_syms, key=lambda s: paytable.get(s, 0))
            bottom_half = sorted_syms[:max(1, len(sorted_syms) // 2)]
            available_syms = bottom_half
            available_wts = [win_weights[s] for s in bottom_half]

    wins = [(sym, paytable[sym]) for sym in chosen_symbols]

    # Build grid: winning trios + filler
    grid = []
    for sym in chosen_symbols:
        grid.extend([sym] * 3)

    filler_count = grid_size - len(grid)
    filler_symbols = [s for s in symbols if s not in chosen_symbols]
    if not filler_symbols:
        filler_symbols = symbols

    # Generate filler ensuring no accidental trio and max count 1 per symbol
    # (max-1 prevents wilds from completing unintended trios)
    filler = _generate_safe_filler(rng, filler_symbols, filler_count)
    grid.extend(filler)

    # Place cosmetic wilds into filler positions only
    if wild_count > 0 and filler_count > 0:
        filler_positions = list(range(grid_size - filler_count, grid_size))
        num_wilds = min(wild_count, len(filler_positions))
        wild_positions = rng.sample(filler_positions, num_wilds)
        for pos in wild_positions:
            grid[pos] = WILD

    rng.shuffle(grid)
    return {"grid": grid, "wins": wins, "all_match": False}


def _generate_safe_filler(rng: random.Random, filler_symbols: list[str], count: int) -> list[str]:
    """Generate filler tiles where each symbol appears at most once."""
    filler = []
    used = set()
    for _ in range(count):
        available = [s for s in filler_symbols if s not in used]
        if not available:
            available = filler_symbols
        s = rng.choice(available)
        filler.append(s)
        used.add(s)
    return filler


def _generate_losing_grid(rng: random.Random, symbols: list[str], grid_size: int) -> list[str]:
    """Generate a grid with no 3-of-a-kind (no wilds placed).

    Requires len(symbols) * 2 >= grid_size to guarantee a solution.
    Our real paytables have 6-8 symbols with grid_size=9, so this always holds.
    """
    for _ in range(200):
        grid = [rng.choice(symbols) for _ in range(grid_size)]
        counts = Counter(grid)
        if all(c < 3 for c in counts.values()):
            return grid
    # Deterministic fallback: distribute tiles evenly, max 2 per symbol
    grid = []
    for i in range(grid_size):
        grid.append(symbols[i % len(symbols)])
    rng.shuffle(grid)
    return grid


# ── Bingo grid generation ───────────────────────────────────────────────

def generate_bingo_grid(rng: random.Random, tier_data: dict) -> dict:
    """Generate a pre-determined bingo scratch card (4x4 grid).

    Returns dict with:
        grid: list[str]  — HIT/MISS symbols (length 16)
        lines: int       — actual number of complete lines achieved
    """
    grid_size = tier_data.get("grid_size", 16)
    bingo_line_probs = tier_data["bingo_line_probs"]

    # Roll number of complete lines
    num_lines_options = list(range(len(bingo_line_probs)))
    target_lines = rng.choices(num_lines_options, weights=bingo_line_probs, k=1)[0]

    if target_lines == 0:
        grid = _generate_bingo_losing_grid(rng, grid_size)
        return {"grid": grid, "lines": 0}

    grid = _generate_bingo_winning_grid(rng, grid_size, target_lines)
    # Return the actual achieved line count (may differ from target for high values)
    actual_lines = _count_bingo_lines(grid)
    return {"grid": grid, "lines": actual_lines}


def _generate_bingo_winning_grid(rng: random.Random, grid_size: int, target_lines: int) -> list[str]:
    """Build a 4x4 grid with target_lines complete bingo lines (best-effort).

    For high line counts (7+), exact targeting is nearly impossible due to
    overlapping lines in a 4x4 grid, so the generator returns the closest
    achievable count. The caller uses _count_bingo_lines on the result.
    """
    # For very high line counts, just fill the grid (all 10 lines)
    if target_lines >= 7:
        return [HIT] * grid_size

    best_grid = None
    best_diff = grid_size  # start with worst possible

    for _ in range(300):
        chosen = rng.sample(range(len(BINGO_LINES)), min(target_lines, len(BINGO_LINES)))
        hit_positions = set()
        for line_idx in chosen:
            for pos in BINGO_LINES[line_idx]:
                hit_positions.add(pos)

        # Add minimal noise for visual interest
        remaining = [i for i in range(grid_size) if i not in hit_positions]
        if remaining:
            extra = rng.randint(0, min(2, len(remaining)))
            for pos in rng.sample(remaining, extra):
                hit_positions.add(pos)

        grid = [HIT if i in hit_positions else MISS for i in range(grid_size)]
        actual = _count_bingo_lines(grid)

        if actual == target_lines:
            return grid

        # Track closest match
        diff = abs(actual - target_lines)
        if diff < best_diff:
            best_diff = diff
            best_grid = grid[:]

        # If too many lines, try removing noise to reduce
        if actual > target_lines:
            noise = [i for i in range(grid_size)
                     if grid[i] == HIT and not any(i in BINGO_LINES[li] for li in chosen)]
            rng.shuffle(noise)
            for pos in noise:
                grid[pos] = MISS
                if _count_bingo_lines(grid) == target_lines:
                    return grid

    return best_grid if best_grid else [HIT] * grid_size


def _generate_bingo_losing_grid(rng: random.Random, grid_size: int) -> list[str]:
    """Generate a bingo grid with zero complete lines."""
    for _ in range(200):
        num_hits = rng.randint(4, 9)
        hit_positions = set(rng.sample(range(grid_size), num_hits))
        grid = [HIT if i in hit_positions else MISS for i in range(grid_size)]
        if _count_bingo_lines(grid) == 0:
            return grid
    # Hard fallback: all MISS
    return [MISS] * grid_size


def _count_bingo_lines(grid: list[str]) -> int:
    """Count complete lines of HIT in a 4x4 bingo grid."""
    lines = 0
    for line in BINGO_LINES:
        if all(grid[pos] == HIT for pos in line):
            lines += 1
    return lines


# ── Quick rip grid generation ───────────────────────────────────────────

def generate_quick_rip_grid(rng: random.Random, tier_data: dict) -> dict:
    """Generate a pre-determined quick-rip scratch card (3 independent strips).

    Returns dict with:
        grid: list[str]                          — 9 symbols (3 strips of 3)
        strip_wins: list[tuple[str, int, int]]   — [(symbol, base_payout, strip_idx), ...]
    """
    paytable = tier_data.get("paytable", SCRATCH_PAYTABLE)
    row_win_chance = tier_data.get("row_win_chance", 0.125)
    win_weights = tier_data["win_weights"]

    symbols = list(win_weights.keys())
    weights = list(win_weights.values())
    grid = []
    strip_wins = []

    for strip_idx in range(3):
        if rng.random() < row_win_chance:
            sym = rng.choices(symbols, weights=weights, k=1)[0]
            grid.extend([sym] * 3)
            strip_wins.append((sym, paytable[sym], strip_idx))
        else:
            # Losing strip: ensure no 3-of-a-kind
            for _ in range(100):
                row = [rng.choice(symbols) for _ in range(3)]
                if len(set(row)) > 1:
                    break
            grid.extend(row)

    return {"grid": grid, "strip_wins": strip_wins}


# ── EV computation ──────────────────────────────────────────────────────

def compute_tier_ev(tier_data: dict) -> float:
    """Compute theoretical expected value (as fraction of bet returned to player).

    EV = 0.85 means 15% house edge. Target range: 0.80-0.90.
    """
    game_type = tier_data.get("game_type", "matching")
    if game_type == "bingo":
        return _compute_bingo_ev(tier_data)
    elif game_type == "quick_rip":
        return _compute_quick_rip_ev(tier_data)
    else:
        return _compute_matching_ev(tier_data)


def _compute_matching_ev(tier_data: dict) -> float:
    """EV for matching-type tiers (bronze through platinum)."""
    paytable = tier_data.get("paytable", SCRATCH_PAYTABLE)
    paytable_mult = tier_data.get("paytable_mult", 1.0)
    multi_win_probs = tier_data["multi_win_probs"]
    win_weights = tier_data["win_weights"]
    all_match_bonus = tier_data.get("all_match_bonus", 0)
    all_match_chance = tier_data.get("all_match_chance", 0)

    # Normalize weights
    symbols = list(win_weights.keys())
    raw_weights = list(win_weights.values())
    total_w = sum(raw_weights)
    norm = {s: w / total_w for s, w in zip(symbols, raw_weights)}

    # E[payout] for primary win (total-return multiplier)
    e_primary = sum(norm[s] * paytable[s] for s in symbols) * paytable_mult

    # E[payout] for secondary wins (bottom half of paytable)
    sorted_syms = sorted(symbols, key=lambda s: paytable[s])
    bottom_half = sorted_syms[:max(1, len(sorted_syms) // 2)]
    e_secondary = sum(paytable[s] for s in bottom_half) / len(bottom_half) * paytable_mult

    # E[payout] for tertiary wins (bottom third, roughly)
    bottom_third = sorted_syms[:max(1, len(sorted_syms) // 3)]
    e_tertiary = sum(paytable[s] for s in bottom_third) / len(bottom_third) * paytable_mult

    # All-match jackpot EV contribution (within 1-win outcomes)
    jackpot_factor = 1.0
    if all_match_bonus and all_match_chance > 0:
        # P(jackpot | 1-win) = all_match_chance
        # Jackpot pays: payout * all_match_bonus (the regular 1-win is replaced by jackpot)
        jackpot_factor = (1 - all_match_chance) + all_match_chance * all_match_bonus

    ev = (
        multi_win_probs[1] * e_primary * jackpot_factor
        + multi_win_probs[2] * (e_primary + e_secondary)
        + multi_win_probs[3] * (e_primary + e_secondary + e_tertiary)
    )
    return ev


def _compute_bingo_ev(tier_data: dict) -> float:
    """EV for bingo-type tiers.

    Matches generator behavior: targets >= 7 produce all-HIT (10 lines).
    """
    bingo_line_probs = tier_data["bingo_line_probs"]
    payouts = SCRATCH_BINGO_PAYOUTS
    max_payout = payouts[max(payouts)]  # payout for 10 lines (all-HIT)

    ev = 0.0
    for n_lines in range(1, len(bingo_line_probs)):
        if n_lines >= 7:
            # Generator produces all-HIT grid (10 lines) for targets >= 7
            ev += bingo_line_probs[n_lines] * max_payout
        else:
            payout = payouts.get(n_lines, max_payout)
            ev += bingo_line_probs[n_lines] * payout
    return ev


def _compute_quick_rip_ev(tier_data: dict) -> float:
    """EV for quick-rip tiers (3 independent strips)."""
    paytable = tier_data.get("paytable", SCRATCH_PAYTABLE)
    paytable_mult = tier_data.get("paytable_mult", 1.0)
    row_win_chance = tier_data.get("row_win_chance", 0.125)
    win_weights = tier_data["win_weights"]

    symbols = list(win_weights.keys())
    raw_weights = list(win_weights.values())
    total_w = sum(raw_weights)
    norm = {s: w / total_w for s, w in zip(symbols, raw_weights)}

    # Each strip pays: paytable[sym] * paytable_mult * bet/3
    # EV per strip = row_win_chance * E[paytable[sym]] * paytable_mult / 3
    e_sym = sum(norm[s] * paytable[s] for s in symbols) * paytable_mult
    ev_per_strip = row_win_chance * e_sym / 3

    # Total EV = 3 strips
    return 3 * ev_per_strip
