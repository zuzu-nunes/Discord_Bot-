import discord

from utils.embed_helpers import build_status_embed
from utils.interaction_helpers import safe_send_interaction_message


class PlayAgainView(discord.ui.View):
    """Attaches to a resolved game embed, letting the player replay with the same bet."""

    def __init__(self, casino_cog, ctx, game_command_name: str, bet: int, *,
                 param_name: str = "amount", param_type: type = str, timeout: float = 30.0):
        super().__init__(timeout=timeout)
        self.casino_cog = casino_cog
        self.ctx = ctx
        self.game_command_name = game_command_name
        self.bet = bet
        self.param_name = param_name
        self.param_type = param_type
        self._used = False

    @discord.ui.button(label="Play Again 🔄", style=discord.ButtonStyle.secondary)
    async def play_again(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.user.id != self.ctx.author.id:
            return await safe_send_interaction_message(
                interaction, embed=build_status_embed("❌ Not your game."), ephemeral=True,
            )
        if self._used:
            return
        self._used = True
        for child in self.children:
            child.disabled = True
        await interaction.response.edit_message(view=self)

        cmd = self.casino_cog.bot.get_command(self.game_command_name)
        if cmd:
            kwargs = {self.param_name: self.param_type(self.bet)}
            await self.ctx.invoke(cmd, **kwargs)

    async def on_timeout(self):
        for child in self.children:
            child.disabled = True
