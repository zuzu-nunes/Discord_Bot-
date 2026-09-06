"""Tests for the simple Activity game engines: blackjack, slots, high-low."""

from utils.blackjack_game import BlackjackGame
from utils.highlow_game import HighLowGame
from utils import slots_game
from utils import horserace_game


def card(r, s="♠"):
    return {"rank": r, "suit": s}


# ── blackjack ────────────────────────────────────────────────────────────────
def bj(player, dealer, bet=100):
    g = BlackjackGame(bet)
    g.resolved = False
    g.result = None
    g.phase = "player"
    g.player, g.dealer = player, dealer
    return g


def test_bj_player_wins():
    g = bj([card("10"), card("10")], [card("10"), card("7")])  # 20 vs 17
    g.stand()
    assert g.result["outcome"] == "win"
    assert g.result["net"] == 100


def test_bj_player_bust_loses():
    g = bj([card("10"), card("9"), card("5")], [card("10"), card("7")])  # 24
    g.stand()
    assert g.result["outcome"] == "loss"
    assert g.result["net"] == -100


def test_bj_push():
    g = bj([card("10"), card("7")], [card("10"), card("7")])  # 17 vs 17
    g.stand()
    assert g.result["outcome"] == "push"
    assert g.result["net"] == 0


def test_bj_natural_pays_three_to_two():
    g = bj([card("A"), card("K")], [card("10"), card("7")])
    g._resolve(natural=True)
    assert g.result["outcome"] == "blackjack"
    assert g.result["net"] == 150  # round(1.5 * 100)


def test_bj_double_doubles_wager():
    g = BlackjackGame(100)
    g.resolved = False
    g.result = None
    g.phase = "player"
    g.player = [card("5"), card("6")]
    g.dealer = [card("10"), card("7")]
    g.double()
    assert g.total_wagered == 200
    assert g.resolved is True


# ── slots ────────────────────────────────────────────────────────────────────
def test_slots_three_of_a_kind():
    r = slots_game.evaluate(["💎", "💎", "💎"], 100)
    assert r["multiplier"] == 50
    assert r["payout"] == 5000
    assert r["net"] == 4900


def test_slots_two_cherries():
    r = slots_game.evaluate(["🍒", "🍒", "🍋"], 100)
    assert r["multiplier"] == 2
    assert r["net"] == 100


def test_slots_no_win():
    r = slots_game.evaluate(["🍒", "🍋", "🔔"], 100)
    assert r["multiplier"] == 0
    assert r["net"] == -100


# ── high-low ───────────────────────────────────────────────────────────────────
def test_highlow_correct_higher_wins():
    g = HighLowGame(100)
    g.base = card("5")
    g.deck = [card("K")]
    g.guess("higher")
    assert g.result["outcome"] == "win"
    assert g.result["net"] == 100


def test_highlow_wrong_loses():
    g = HighLowGame(100)
    g.base = card("K")
    g.deck = [card("3")]
    g.guess("higher")
    assert g.result["outcome"] == "loss"
    assert g.result["net"] == -100


def test_highlow_tie_pushes():
    g = HighLowGame(100)
    g.base = card("8", "♠")
    g.deck = [card("8", "♥")]
    g.guess("higher")
    assert g.result["outcome"] == "push"
    assert g.result["net"] == 0


# ── horse race ─────────────────────────────────────────────────────────────────
class _FakeRng:
    def __init__(self, idx):
        self.idx = idx

    def choices(self, seq, weights=None, k=1):
        return [seq[self.idx]]


def test_horserace_win_pays_odds():
    # Force Thunder (idx 0, id 1, odds 2) to win; bet on it.
    r = horserace_game.race(100, 1, rng=_FakeRng(0))
    assert r["won"] is True
    assert r["odds"] == 2
    assert r["payout"] == 200
    assert r["net"] == 100


def test_horserace_loss():
    r = horserace_game.race(100, 2, rng=_FakeRng(0))  # Thunder wins, bet on Blaze
    assert r["won"] is False
    assert r["payout"] == 0
    assert r["net"] == -100


def test_horserace_unknown_pick():
    assert horserace_game.race(100, 99)["ok"] is False


def test_derby_weights_flatter_than_solo():
    # The pari-mutuel derby must not inherit the solo game's steep favorite
    # bias (Thunder 40%, an 8x spread) — that made "Thunder always win".
    from utils.horserace_game import DERBY_WEIGHTS, HORSES
    assert set(DERBY_WEIGHTS) == {h["id"] for h in HORSES}
    vals = list(DERBY_WEIGHTS.values())
    assert max(vals) / min(vals) <= 2.5          # gentle gradient, not 8x
    assert DERBY_WEIGHTS[1] > DERBY_WEIGHTS[5]    # favorite ordering preserved


def test_derby_run_race_no_dominant_horse():
    import random as _random
    rng = _random.Random(12345)
    wins = {h["id"]: 0 for h in horserace_game.HORSES}
    N = 4000
    for _ in range(N):
        out = horserace_game.run_race(rng=rng)
        wins[out["winner_id"]] += 1
        assert out["finish_order"][0] == out["winner_id"]
        assert sorted(out["finish_order"]) == [1, 2, 3, 4, 5]  # full permutation
    assert wins[1] / N < 0.34   # Thunder no longer dominates (~0.26 expected)
    assert wins[5] / N > 0.08   # the longshot still shows up (~0.14 expected)


# ── war / baccarat / roulette / keno / plinko / mines ──────────────────────────
from utils import war_game, baccarat_game, roulette_game, keno_game, plinko_game  # noqa: E402
from utils.mines_game import MinesGame  # noqa: E402


class FakeRng:
    def shuffle(self, x):
        pass  # identity: deck stays suit-major, pop() takes from the ♣ block end

    def randint(self, a, b):
        return 7

    def random(self):
        return 0.0  # plinko -> always "R"

    def sample(self, pop, k):
        return list(pop)[:k]

    def choices(self, seq, weights=None, k=1):
        return [seq[0]]


def test_war_higher_card_wins():
    # No-op shuffle -> player A♣ (14) vs dealer K♣ (13).
    r = war_game.play(100, rng=FakeRng())
    assert r["outcome"] == "win"
    assert r["net"] == 100


def test_roulette_straight_hit_and_validation():
    win = roulette_game.play(100, "straight", 7, rng=FakeRng())
    assert win["win"] is True and win["net"] == 3500  # 36x total return
    miss = roulette_game.play(100, "straight", 8, rng=FakeRng())
    assert miss["win"] is False and miss["net"] == -100
    assert roulette_game.play(100, "purple")["ok"] is False


def test_plinko_edge_slot():
    r = plinko_game.play(100, rng=FakeRng())  # all rights -> slot 8, default medium -> 8x
    assert r["slot"] == 8
    assert r["risk"] == "medium"
    assert r["multiplier"] == 8
    assert r["net"] == 700


def test_plinko_risk_levels():
    # Edge slot (all rights) pays each level's outer multiplier.
    assert plinko_game.play(100, rng=FakeRng(), risk="low")["multiplier"] == 3
    assert plinko_game.play(100, rng=FakeRng(), risk="medium")["multiplier"] == 8
    assert plinko_game.play(100, rng=FakeRng(), risk="high")["multiplier"] == 22
    # The chosen table rides along for the client to render its buckets.
    high = plinko_game.play(100, rng=FakeRng(), risk="high")
    assert high["multipliers"][0] == 22 and len(high["multipliers"]) == plinko_game.ROWS + 1
    # Unknown risk falls back to the default.
    bad = plinko_game.play(100, rng=FakeRng(), risk="ultra")
    assert bad["risk"] == plinko_game.DEFAULT_RISK


def test_keno_matches_and_validation():
    r = keno_game.play(100, [1, 2], rng=FakeRng())  # draws 1..20 -> both match
    assert r["matches"] == 2
    assert r["multiplier"] == 9
    assert r["net"] == 800
    assert keno_game.play(100, list(range(1, 12)))["ok"] is False  # too many picks


def test_baccarat_deterministic_banker_win():
    r = baccarat_game.play(100, "banker", rng=FakeRng())
    assert r["winner"] == "banker"
    assert r["net"] == 95  # 0.95x commission
    assert baccarat_game.play(100, "nope")["ok"] is False


def test_mines_reveal_and_cashout():
    g = MinesGame(100, 5, rng=FakeRng())  # mines at {0,1,2,3,4}
    assert g.reveal(5)["ok"] and not g.busted
    assert g.current_multiplier() > 1.0
    g.cash_out()
    assert g.resolved and g.result["outcome"] == "win"


def test_mines_hitting_mine_busts():
    g = MinesGame(100, 5, rng=FakeRng())  # mines at {0,1,2,3,4}
    g.reveal(0)
    assert g.busted and g.result["net"] == -100
