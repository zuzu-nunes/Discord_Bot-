import discord
from discord.ext import commands
import logging
import os
from dotenv import load_dotenv
import asyncio
from utils.embed_helpers import build_status_embed

# Load environment variables
load_dotenv()

# Debug mode flag - controls which token is used and debug logging
DEBUG_MODE = False

# ── Logging setup ─────────────────────────────────────────────────────
# Bot code logs at INFO+; discord.py internals at WARNING+ to avoid noise.
logging.basicConfig(
    level=logging.INFO if DEBUG_MODE else logging.WARNING,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
# Keep discord.py's own chatter quiet unless something is wrong
logging.getLogger("discord").setLevel(logging.WARNING)
logging.getLogger("discord.http").setLevel(logging.WARNING)

logger = logging.getLogger(__name__)

from utils.backup import backup_data_files

# Select token and command prefix based on debug mode
if DEBUG_MODE:
    TOKEN: str | None = os.getenv('DEV_DISCORD_TOKEN')
    COMMAND_PREFIX = '!!'
else:
    TOKEN = os.getenv('DISCORD_TOKEN')
    COMMAND_PREFIX = '!'

# Setup Intents (Required to read messages and join voice channels)
intents = discord.Intents.default()
intents.message_content = True
intents.voice_states = True
# Privileged intents — must also be enabled in the Discord Developer Portal.
# Used by cogs/activity_earning.py to detect what game members are playing.
intents.presences = True
intents.members = True

# Initialize Bot
bot = commands.Bot(command_prefix=COMMAND_PREFIX, intents=intents, help_command=None)

@bot.event
async def on_ready():
    if bot.user:
        logger.info('Logged in successfully as %s (ID: %s)', bot.user.name, bot.user.id)
    loaded = [ext.rsplit('.', 1)[-1].capitalize() for ext in bot.extensions]
    for name in loaded:
        logger.info('  ✔ %s cog ready', name)
    # Sync slash / hybrid commands with Discord so they appear in the UI.
    # Discord error 50240 means a bulk PUT would remove the Activities Entry
    # Point command — skip the sync in that case since all commands are already
    # registered and the Entry Point must be preserved.
    try:
        synced = await bot.tree.sync()
        logger.info('Synced %d application (slash) command(s)', len(synced))
    except discord.HTTPException as exc:
        if exc.code == 50240:
            logger.warning(
                'Skipped command sync — Entry Point command must be preserved. '
                'All commands are already registered.'
            )
        else:
            logger.error('Failed to sync application commands: %s', exc)
    except Exception as exc:
        logger.error('Failed to sync application commands: %s', exc)
    logger.info('------')

@bot.event
async def on_command_error(ctx, error):
    # Ignore "command not found" noise
    if isinstance(error, commands.CommandNotFound):
        return

    # Global/cog checks (e.g. flood throttle) return False intentionally — not an error
    if isinstance(error, commands.CheckFailure):
        return

    # User-facing errors — reply helpfully instead of swallowing silently
    if isinstance(error, commands.MissingRequiredArgument):
        p = ctx.clean_prefix
        cmd = ctx.command
        usage = f"`{p}{cmd.qualified_name}"
        if cmd.signature:
            usage += f" {cmd.signature}"
        usage += "`"
        help_text = cmd.help or "No additional help available."
        embed = build_status_embed(
            f"❌ Missing required argument: **{error.param.name}**\n"
            f"Usage: {usage}\n"
            f"*{help_text}*\n"
            f"Run `{p}help {cmd.qualified_name}` for full details.",
            title="Missing Argument",
            colour=discord.Colour.red(),
        )
        await ctx.send(embed=embed, ephemeral=True)
        return

    if isinstance(error, commands.BadArgument):
        p = ctx.clean_prefix
        cmd = ctx.command
        usage = f"`{p}{cmd.qualified_name}"
        if cmd.signature:
            usage += f" {cmd.signature}"
        usage += "`"
        embed = build_status_embed(
            f"❌ Bad argument: {error}\n"
            f"Usage: {usage}\n"
            f"Run `{p}help {cmd.qualified_name}` for full details.",
            title="Bad Argument",
            colour=discord.Colour.red(),
        )
        await ctx.send(embed=embed, ephemeral=True)
        return

    # Unwrap the original exception from CommandInvokeError
    original = getattr(error, 'original', error)
    logger.error(
        'Unhandled exception in command "%s" invoked by %s (ID: %s): %s',
        ctx.command, ctx.author, ctx.author.id, original,
        exc_info=original,
    )

async def load_extensions():
    # Load the cogs asynchronously — order matters (leaderboard first)
    extensions = [
        "cogs.leaderboard",
        "cogs.enforcement",
        "cogs.casino",
        "cogs.xtreme_holdem",
        "cogs.table_games",
        "cogs.trivia",
        "cogs.music",
        "cogs.radio",
        "cogs.poker",
        "cogs.lottery",
        "cogs.rpg",
        "cogs.economy",
        "cogs.reports",
        "cogs.jeffprady",
        "cogs.tcg",
        "cogs.pets",
        "cogs.overwatch",
        "cogs.game_ranks",
        "cogs.activity_earning",
        "cogs.activity_api",
        "cogs.assistant",
        "cogs.voice_professor",
        "cogs.game_vc",
        "cogs.freedom250",
    ]
    for ext in extensions:
        try:
            await bot.load_extension(ext)
        except Exception:
            logger.exception("Failed to load extension %s", ext)
    # Pass DEBUG_MODE to the Music cog
    music_cog = bot.get_cog('Music')
    if music_cog:
        setattr(music_cog, 'debug_mode', DEBUG_MODE)
        # Ensure default presence is consistent after debug_mode is applied (and after ready).
        async def _presence_when_ready():
            await bot.wait_until_ready()
            if hasattr(music_cog, '_set_default_presence'):
                await music_cog._set_default_presence()  # type: ignore

        bot.loop.create_task(_presence_when_ready())

async def main():
    # Back up data files before anything else touches them.
    backup_data_files()
    async with bot:
        await load_extensions()
        if TOKEN:
            await bot.start(TOKEN)
        else:
            raise ValueError("Discord token not found in environment variables")

if __name__ == '__main__':
    # Use a selector loop on Windows without relying on deprecated global policy APIs.
    if os.name == 'nt':
        asyncio.run(main(), loop_factory=asyncio.SelectorEventLoop)
    else:
        asyncio.run(main())
