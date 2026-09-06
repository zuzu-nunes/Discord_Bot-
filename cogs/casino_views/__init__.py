from cogs.casino_views.coinflip_view import CoinFlipView
from cogs.casino_views.poker_views import VideoPokerView
from cogs.casino_views.quick_games import BaccaratBetView, HighLowView, PickDoorView
from cogs.casino_views.skill_views import HorseRaceView, MinesView, HangmanView, ScratchCardView

def __getattr__(name):
    if name == "BlackjackView":
        from cogs.casino_views.complex_games import BlackjackView
        return BlackjackView
    elif name == "PaiGowView":
        from cogs.casino_views.poker_views import PaiGowView
        return PaiGowView
    elif name == "XtremeHoldemJoinModal":
        from cogs.casino_views.xtreme_holdem_views import XtremeHoldemJoinModal
        return XtremeHoldemJoinModal
    elif name == "XtremeHoldemLobbyView":
        from cogs.casino_views.xtreme_holdem_views import XtremeHoldemLobbyView
        return XtremeHoldemLobbyView
    elif name == "XtremeHoldemTableView":
        from cogs.casino_views.xtreme_holdem_views import XtremeHoldemTableView
        return XtremeHoldemTableView
    elif name == "XtremeHoldemView":
        from cogs.casino_views.xtreme_holdem_views import XtremeHoldemView
        return XtremeHoldemView
    elif name == "XtremeHoldemContinueView":
        from cogs.casino_views.xtreme_holdem_views import XtremeHoldemContinueView
        return XtremeHoldemContinueView
    elif name == "XtremeHoldemContinueJoinModal":
        from cogs.casino_views.xtreme_holdem_views import XtremeHoldemContinueJoinModal
        return XtremeHoldemContinueJoinModal
    raise AttributeError(f"module {__name__} has no attribute {name}")

__all__ = [
	"CoinFlipView",
	"HighLowView",
	"PickDoorView",
	"BaccaratBetView",
	"HorseRaceView",
	"VideoPokerView",
	"PaiGowView",
	"MinesView",
	"HangmanView",
	"ScratchCardView",
	"BlackjackView",
	"XtremeHoldemJoinModal",
	"XtremeHoldemLobbyView",
	"XtremeHoldemTableView",
	"XtremeHoldemView",
	"XtremeHoldemContinueView",
	"XtremeHoldemContinueJoinModal",
]

