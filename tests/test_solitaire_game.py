"""Tests for the Klondike Solitaire engine (utils/solitaire_game.py).

Covers deterministic dealing, every validation path, draw/recycle counting,
auto-flip, the foundation->tableau back-move, win detection on a constructed
near-complete state, that state() hides stock contents, and the is_stuck
heuristic on a constructed dead board.
"""

from datetime import date

from utils.solitaire_game import (
    RANKS,
    SUITS,
    SolitaireGame,
    daily_seed,
)


def c(rank, suit):
    return {"rank": rank, "suit": suit}


def slot(rank, suit, face_up=True):
    return {"card": c(rank, suit), "face_up": face_up}


# ── dealing / determinism ───────────────────────────────────────────────────
def test_deal_shape():
    g = SolitaireGame("2026-06-06")
    # 7 tableau piles with 1..7 cards, exactly the last face-up.
    for i, pile in enumerate(g.tableau):
        assert len(pile) == i + 1
        assert pile[-1]["face_up"] is True
        assert all(not s["face_up"] for s in pile[:-1])
    assert len(g.stock) == 24
    assert g.waste == []
    assert all(g.foundations[s] == [] for s in SUITS)
    # All 52 cards accounted for, no duplicates.
    seen = []
    for pile in g.tableau:
        seen.extend((s["card"]["rank"], s["card"]["suit"]) for s in pile)
    seen.extend((card["rank"], card["suit"]) for card in g.stock)
    assert len(seen) == 52
    assert len(set(seen)) == 52


def test_same_seed_identical_layout():
    a = SolitaireGame("2026-06-06:42")
    b = SolitaireGame("2026-06-06:42")
    assert a.state() == b.state()
    assert a.stock == b.stock  # internal layout identical too


def test_different_seeds_differ():
    a = SolitaireGame("2026-06-06:1")
    b = SolitaireGame("2026-06-06:2")
    # Overwhelmingly likely to differ; compare the full deal.
    a_layout = ([[s["card"] for s in p] for p in a.tableau], a.stock)
    b_layout = ([[s["card"] for s in p] for p in b.tableau], b.stock)
    assert a_layout != b_layout


def test_daily_seed_format():
    s = daily_seed(12345)
    assert s == f"{date.today().isoformat()}:12345"


# ── draw + recycle counting ─────────────────────────────────────────────────
def test_draw_moves_card_and_counts():
    g = SolitaireGame("seed-draw")
    assert g.move_count == 0
    r = g.draw()
    assert r["ok"] is True
    assert g.stock and len(g.waste) == 1
    assert len(g.stock) == 23
    assert g.move_count == 1
    assert g.waste[-1] is not None


def test_recycle_counts_and_preserves_order():
    g = SolitaireGame("seed-recycle")
    # Drain the whole 24-card stock.
    drawn = []
    for _ in range(24):
        g.draw()
        drawn.append(g.waste[-1])
    assert len(g.stock) == 0
    assert len(g.waste) == 24
    assert g.recycle_count == 0
    # Recycling turns the empty stock back over.
    r = g.draw()
    assert r["ok"] is True and r.get("recycled") is True
    assert g.recycle_count == 1
    assert len(g.stock) == 24 and g.waste == []
    # Next draw should turn the original first-drawn card again (cycle order).
    g.draw()
    assert g.waste[-1] == drawn[0]


def test_draw_on_empty_stock_and_waste_errors():
    g = SolitaireGame("seed-empty")
    g.stock = []
    g.waste = []
    r = g.draw()
    assert r["ok"] is False
    assert "empty" in r["error"].lower()


# ── waste -> tableau / foundation validation ────────────────────────────────
def test_waste_to_tableau_valid_and_invalid():
    g = SolitaireGame("seed-wtt")
    g.waste = []
    # Construct a known tableau target: column 0 top = red 7.
    g.tableau[0] = [slot("7", "♥")]
    # Black 6 stacks; red 6 / black 8 do not.
    g.waste = [c("6", "♠")]
    assert g.waste_to_tableau(0)["ok"] is True
    assert g.tableau[0][-1]["card"] == c("6", "♠")
    # Now top is black 6; red 5 stacks.
    g.waste = [c("5", "♦")]
    assert g.waste_to_tableau(0)["ok"] is True
    # Wrong color (red 4 onto red 5 -> needs black) fails.
    g.waste = [c("4", "♥")]
    r = g.waste_to_tableau(0)
    assert r["ok"] is False and "stack" in r["error"].lower()


def test_waste_to_tableau_empty_waste_and_bad_index():
    g = SolitaireGame("seed-we")
    g.waste = []
    assert g.waste_to_tableau(0)["ok"] is False
    g.waste = [c("K", "♠")]
    assert g.waste_to_tableau(99)["ok"] is False


def test_king_only_on_empty_column():
    g = SolitaireGame("seed-king")
    g.tableau[3] = []
    g.waste = [c("Q", "♠")]
    assert g.waste_to_tableau(3)["ok"] is False  # non-King onto empty
    g.waste = [c("K", "♥")]
    assert g.waste_to_tableau(3)["ok"] is True
    assert g.tableau[3][-1]["card"] == c("K", "♥")


def test_waste_to_foundation_order():
    g = SolitaireGame("seed-wtf")
    g.waste = [c("2", "♠")]
    # Cannot start a foundation with a 2.
    assert g.waste_to_foundation()["ok"] is False
    g.waste = [c("A", "♠")]
    assert g.waste_to_foundation()["ok"] is True
    assert g.foundations["♠"] == [c("A", "♠")]
    # Next must be 2 of same suit; a 3 is rejected.
    g.waste = [c("3", "♠")]
    assert g.waste_to_foundation()["ok"] is False
    g.waste = [c("2", "♠")]
    assert g.waste_to_foundation()["ok"] is True


# ── tableau -> tableau run moves ────────────────────────────────────────────
def test_tableau_run_move_alternating_descending():
    g = SolitaireGame("seed-run")
    # Source col 0: hidden card + a valid run 8♠ 7♥ 6♠ (top-of-pile order).
    g.tableau[0] = [
        slot("4", "♦", face_up=False),
        slot("8", "♠"),
        slot("7", "♥"),
        slot("6", "♠"),
    ]
    # Dest col 1 top = red 9 -> accepts black 8 run.
    g.tableau[1] = [slot("9", "♦")]
    r = g.tableau_to_tableau(0, 1, count=3)
    assert r["ok"] is True
    # Run moved.
    assert [s["card"] for s in g.tableau[1][-3:]] == [c("8", "♠"), c("7", "♥"), c("6", "♠")]
    # Source auto-flipped the previously face-down 4♦.
    assert g.tableau[0] == [slot("4", "♦", face_up=True)]


def test_tableau_run_move_invalid_run_rejected():
    g = SolitaireGame("seed-badrun")
    # Not alternating: 8♠ 7♠ (both black).
    g.tableau[0] = [slot("8", "♠"), slot("7", "♠")]
    g.tableau[1] = [slot("9", "♦")]
    r = g.tableau_to_tableau(0, 1, count=2)
    assert r["ok"] is False and "run" in r["error"].lower()


def test_tableau_run_move_wrong_destination_color():
    g = SolitaireGame("seed-wrongdest")
    g.tableau[0] = [slot("8", "♠")]
    g.tableau[1] = [slot("9", "♣")]  # black 9 cannot take black 8
    r = g.tableau_to_tableau(0, 1, count=1)
    assert r["ok"] is False


def test_tableau_move_count_exceeds_faceup():
    g = SolitaireGame("seed-count")
    g.tableau[0] = [slot("4", "♦", face_up=False), slot("8", "♠")]
    g.tableau[1] = [slot("9", "♦")]
    r = g.tableau_to_tableau(0, 1, count=2)  # only 1 face-up
    assert r["ok"] is False and "face-up" in r["error"].lower()


def test_cannot_move_face_down_via_foundation():
    g = SolitaireGame("seed-fd")
    g.tableau[0] = [slot("A", "♠", face_up=False)]
    r = g.tableau_to_foundation(0)
    assert r["ok"] is False and "face-down" in r["error"].lower()


def test_tableau_to_tableau_same_pile_rejected():
    g = SolitaireGame("seed-same")
    g.tableau[0] = [slot("K", "♠")]
    assert g.tableau_to_tableau(0, 0, 1)["ok"] is False


# ── tableau -> foundation + auto-flip ───────────────────────────────────────
def test_tableau_to_foundation_and_autoflip():
    g = SolitaireGame("seed-ttf")
    g.tableau[0] = [slot("9", "♣", face_up=False), slot("A", "♥")]
    r = g.tableau_to_foundation(0)
    assert r["ok"] is True
    assert g.foundations["♥"] == [c("A", "♥")]
    # The 9♣ underneath is now exposed and auto-flipped.
    assert g.tableau[0] == [slot("9", "♣", face_up=True)]


# ── foundation -> tableau back-move ─────────────────────────────────────────
def test_foundation_to_tableau_back_move():
    g = SolitaireGame("seed-back")
    g.foundations["♥"] = [c("A", "♥"), c("2", "♥")]
    g.tableau[2] = [slot("3", "♠")]  # black 3 accepts red 2
    r = g.foundation_to_tableau("♥", 2)
    assert r["ok"] is True
    assert g.tableau[2][-1]["card"] == c("2", "♥")
    assert g.foundations["♥"] == [c("A", "♥")]
    # Invalid: empty foundation.
    assert g.foundation_to_tableau("♣", 2)["ok"] is False
    # Invalid: bad stack (A♥ onto black 3 -> not descending by 1).
    g.tableau[3] = [slot("3", "♠")]
    assert g.foundation_to_tableau("♥", 3)["ok"] is False


# ── win detection ───────────────────────────────────────────────────────────
def test_win_detection_on_near_complete():
    g = SolitaireGame("seed-win")
    # Fill every foundation up to Q; clear board.
    for s in SUITS:
        g.foundations[s] = [c(r, s) for r in RANKS[:-1]]  # A..Q
    g.tableau = [[] for _ in range(7)]
    g.stock = []
    # Place the four kings on the waste one at a time and send to foundation.
    for s in SUITS:
        g.waste = [c("K", s)]
        r = g.waste_to_foundation()
        assert r["ok"] is True
    assert g.won is True
    # Further moves are rejected once won.
    assert g.draw()["ok"] is False


# ── is_stuck heuristic ──────────────────────────────────────────────────────
def test_is_stuck_on_dead_board():
    g = SolitaireGame("seed-stuck")
    # Construct a dead board: empty stock/waste, no legal non-draw move.
    g.stock = []
    g.waste = []
    g.foundations = {s: [] for s in SUITS}
    # All tableau tops are face-up but nothing stacks and no aces are exposed.
    # Two columns, each a single non-King face-up card that can't combine and
    # can't go to an empty foundation (not aces).
    g.tableau = [[] for _ in range(7)]
    g.tableau[0] = [slot("5", "♠", face_up=False), slot("Q", "♥")]
    g.tableau[1] = [slot("9", "♦", face_up=False), slot("Q", "♠")]
    # Q♥ needs a black K (none), Q♠ needs a red K (none); no empty column move
    # is productive; nothing goes to foundation. cycle_len == 0 -> stuck.
    assert g.is_stuck() is True


def test_not_stuck_when_move_available():
    g = SolitaireGame("seed-notstuck")
    g.stock = []
    g.waste = []
    g.foundations = {s: [] for s in SUITS}
    g.tableau = [[] for _ in range(7)]
    g.tableau[0] = [slot("A", "♥")]  # ace can go to foundation
    assert g.is_stuck() is False


def test_not_stuck_within_one_cycle():
    g = SolitaireGame("seed-cycle-not-stuck")
    # Fresh deal: even with no immediate non-draw move, we haven't drawn a full
    # cycle yet, so don't declare stuck.
    if not g._has_legal_non_draw_move():
        assert g.is_stuck() is False


# ── state serialization hides stock ─────────────────────────────────────────
def test_state_hides_stock_contents():
    g = SolitaireGame("seed-state")
    st = g.state()
    assert "stock" not in st
    assert st["stock_count"] == 24
    # Tableau exposes counts + only face-up cards.
    for i, pile in enumerate(st["tableau"]):
        assert pile["face_down"] == i  # piles 0..6 have i face-down cards
        assert len(pile["face_up"]) == 1
    assert st["waste_top"] is None
    assert st["foundations"] == {s: None for s in SUITS}
    assert st["move_count"] == 0 and st["recycle_count"] == 0 and st["won"] is False


def test_state_waste_top_after_draw():
    g = SolitaireGame("seed-state2")
    g.draw()
    st = g.state()
    assert st["waste_top"] == g.waste[-1]
    assert st["waste_count"] == 1
    assert st["stock_count"] == 23
