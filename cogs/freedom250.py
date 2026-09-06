"""freedom250 — July 4th weekend group drinking challenge tracker.

An unhinged patriotic hype-man cog. The server collectively tries to drink 250 beers
before Sun July 5 2026, 11:59 PM ET. Every `!chug` is a celebration (GIF + emojis +
hype line + progress bar); group-total milestones fire mass-@mention announcements; a
native-poll awards ceremony fires when the group reaches the goal. All state lives in
`utils/freedom250.FreedomStore` (JSON) and survives a mid-weekend restart.

Prefix-only commands (`@commands.command`) because the bot's global slash-command limit
is full (see CLAUDE.md). Milestones/awards are GROUP totals — never per individual.
"""

import asyncio
import datetime
import logging
import os
import random
import time

import aiohttp
import discord
from discord.ext import commands, tasks

from utils.freedom250 import (
    AWARDS,
    DEADLINE_TS,
    ET,
    GOAL,
    MILESTONES,
    POLL_HOURS,
    FreedomStore,
    award_by_key,
    milestone_by_key,
    milestone_threshold,
)

# The final ceremony beat challenge: everyone has this long to post a beat.
BEAT_CHALLENGE_SECONDS = 3 * 3600

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Flair content
# ---------------------------------------------------------------------------
COLORS = [0xB22234, 0xFFFFFF, 0x3C3B6E]  # Old Glory red / white / blue — rotated per message
EMOJI_POOL = ["🍺", "🦅", "🇺🇸", "🎆", "🗽", "💪", "🔥", "🎇", "⭐", "🍻"]

HYPE_LINES = [
    "FREEDOM INTAKE LOGGED",
    "THE FOUNDING FATHERS SMILE UPON YOU",
    "ANOTHER SOLDIER FALLS FOR THE CAUSE",
    "LIBERTY COURSES THROUGH YOUR VEINS",
    "THAT'S ONE SMALL SIP FOR MAN, ONE GIANT CHUG FOR THE REPUBLIC",
    "THE EAGLE SCREECHES IN APPROVAL",
    "TAXATION WITHOUT INTOXICATION IS TYRANNY — AND YOU JUST WON",
    "GEORGE WASHINGTON WOULD BE PROUD, AND SLIGHTLY CONCERNED",
    "YOUR LIVER IS A PATRIOT",
    "DECLARE YOUR INDEPENDENCE FROM SOBRIETY",
    "BOOM. FREEDOM. REPEAT.",
    "THE BALD EAGLE JUST SHED A SINGLE PROUD TEAR",
    "1776% OF YOUR DAILY FREEDOM ACHIEVED",
    "STARS. STRIPES. SIPS.",
    "THIS BEER'S FOR THE RED, WHITE, AND BREWED",
    "THE CONSTITUTION HAS A NEW AMENDMENT AND IT'S JUST YOUR NAME",
    "PATRIOT DETECTED. HYDRATION IGNORED. GLORY ACHIEVED.",
    "YOU JUST MADE PAUL REVERE'S RIDE LOOK LAZY",
    "SWEET LAND OF LIBERTY, OF THEE I CHUG",
    "THE SPIRIT OF '76 IS IN YOUR SOLO CUP",
    "ANOTHER ONE FOR UNCLE SAM'S SCOREBOARD",
    "FREEDOM ISN'T FREE BUT THIS ROUND MIGHT BE",
    "THE LIBERTY BELL RINGS ONCE MORE (IT WAS YOUR CAN)",
    "MOUNT RUSHMORE JUST GREW A FIFTH FACE — YOURS",
    "GOD BLESS AMERICA AND GOD BLESS YOUR TOLERANCE",
    "YOU ARE THE MISSILE. FREEDOM IS THE FUEL.",
    "CRACK. HISS. GLORY.",
    "THE REDCOATS NEVER STOOD A CHANCE AGAINST THIS PACE",
]

FREEDOM_FACTS = [
    "FREEDOM FACT: The Declaration of Independence was originally going to be signed in beer foam, but ink was cheaper.",
    "FREEDOM FACT: Benjamin Franklin brewed 17 varieties of ale and lost every single flip-cup match to Thomas Jefferson.",
    "FREEDOM FACT: The bald eagle can drink up to 40 beers before losing the ability to fly in a straight line.",
    "FREEDOM FACT: The stripes on the flag represent the 13 original colonies; the stars represent 50 hangovers.",
    "FREEDOM FACT: Paul Revere's famous ride was actually a beer run. 'The lagers are coming!'",
    "FREEDOM FACT: The Liberty Bell cracked because George Washington used it as a bottle opener.",
    "FREEDOM FACT: The average American shotguns 1.3 beers per Independence Day. You are single-handedly raising the average.",
    "FREEDOM FACT: Mount Rushmore has a secret fifth chamber that is just a walk-in beer fridge.",
    "FREEDOM FACT: The Fourth of July is the only federal holiday legally required to be celebrated with fireworks and questionable decisions.",
    "FREEDOM FACT: The Statue of Liberty's torch was originally a giant novelty beer cozy.",
    "FREEDOM FACT: The national bird was almost the turkey until Franklin argued the eagle 'holds its liquor better.'",
    "FREEDOM FACT: 'E Pluribus Unum' loosely translates to 'out of many beers, one legend.'",
    "FREEDOM FACT: The Boston Tea Party was rescheduled twice because everyone wanted a Boston Beer Party instead.",
    "FREEDOM FACT: Uncle Sam's hat is regulation size for holding exactly six cans and a koozie.",
    "FREEDOM FACT: The eagle on the Great Seal is holding 13 arrows and, historically, one very cold one.",
]

# Fallback GIFs used when the Tenor API has no key or fails. Verified direct image/gif
# URLs (Wikimedia Commons + a couple of Giphy), on-theme: fireworks, US flags, beer,
# eagle, celebration. Kept under ~8MB each so Discord embeds them reliably.
FALLBACK_GIFS = [
    "https://upload.wikimedia.org/wikipedia/commons/e/e1/Wikipedia20_animated_Fireworks_1MB.gif",
    "https://upload.wikimedia.org/wikipedia/commons/c/cd/Animated_Fireworks.gif",
    "https://upload.wikimedia.org/wikipedia/commons/2/2c/Conway%27s_firework.gif",
    "https://upload.wikimedia.org/wikipedia/commons/a/af/Firework%27s_Patent-Pending_REVEAL_Technology.gif",
    "https://upload.wikimedia.org/wikipedia/commons/4/42/Animated-Flag-USA.gif",
    "https://upload.wikimedia.org/wikipedia/commons/5/5b/Animated-Flag-USA-2.gif",
    "https://upload.wikimedia.org/wikipedia/commons/2/2e/American_Flag_2D_Desmos_Graph_gif.gif",
    "https://upload.wikimedia.org/wikipedia/commons/4/4b/Fold-us-flag-animated.gif",
    "https://upload.wikimedia.org/wikipedia/commons/8/84/Canada_Mexico_United_States_flag_loop.gif",
    "https://upload.wikimedia.org/wikipedia/commons/3/3a/Beer_mug.gif",
    "https://upload.wikimedia.org/wikipedia/commons/4/42/Benutzung_eines_Bierb%C3%BCgels.gif",
    "https://upload.wikimedia.org/wikipedia/commons/d/de/Etykiety_browaru_okocim%2C_reklama_TV_2014.gif",
    "https://upload.wikimedia.org/wikipedia/commons/c/ca/Animated-eagle-mage-0036.gif",
    "https://upload.wikimedia.org/wikipedia/commons/a/a5/Wikimania_2024_Jani_celebration_animation.gif",
    "https://upload.wikimedia.org/wikipedia/commons/a/a9/10_year_hu.wikipedia_-_celebration_cake_slicing_01.gif",
    "https://upload.wikimedia.org/wikipedia/commons/a/a0/Ambigramme_Nouvel_an_-_chaine_-_animation.gif",
    "https://media.giphy.com/media/l0MYt5jPR6QX5pnqM/giphy.gif",
    "https://media.giphy.com/media/26tPplGWjN0xLybiU/giphy.gif",
]

GIF_QUERIES = [
    "american flag waving",
    "fireworks fourth of july",
    "cheers beer",
    "bald eagle usa",
    "usa patriotic",
    "party celebration",
    "drinking beer",
    "america freedom",
]

TENOR_ENDPOINT = "https://tenor.googleapis.com/v2/search"
_gif_cache: dict[str, tuple[float, list[str]]] = {}
_GIF_CACHE_TTL = 600  # seconds


async def fetch_gif(query: str | None = None) -> str:
    """Return a GIF URL for `query` via the Tenor API, falling back to FALLBACK_GIFS on
    any error / missing key. Results are cached per query for a few minutes."""
    if query is None:
        query = random.choice(GIF_QUERIES)
    key = os.getenv("TENOR_API_KEY", "").strip()
    if not key:
        return random.choice(FALLBACK_GIFS)

    cached = _gif_cache.get(query)
    if cached and (time.time() - cached[0]) < _GIF_CACHE_TTL and cached[1]:
        return random.choice(cached[1])

    params = {
        "q": query,
        "key": key,
        "limit": "20",
        "media_filter": "gif",
        "contentfilter": "off",
        "random": "true",
    }
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=15)) as session:
            async with session.get(TENOR_ENDPOINT, params=params) as resp:
                if resp.status != 200:
                    logger.warning("Tenor returned status %d for %r", resp.status, query)
                    return random.choice(FALLBACK_GIFS)
                data = await resp.json()
        urls = []
        for r in data.get("results", []):
            fmt = r.get("media_formats", {}).get("gif") or {}
            if fmt.get("url"):
                urls.append(fmt["url"])
        if urls:
            _gif_cache[query] = (time.time(), urls)
            return random.choice(urls)
    except Exception:
        logger.warning("Failed to fetch Tenor GIF for %r", query, exc_info=True)
    return random.choice(FALLBACK_GIFS)


# ---------------------------------------------------------------------------
# Interactive views
# ---------------------------------------------------------------------------
class ConfirmChugView(discord.ui.View):
    """Confirmation gate for large submissions (count > 5) to stop fat-fingers/trolls."""

    def __init__(self, cog: "Freedom250", ctx, count: int, dtype: str | None):
        super().__init__(timeout=30.0)
        self.cog = cog
        self.ctx = ctx
        self.count = count
        self.dtype = dtype
        self.message = None

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.ctx.author.id:
            await interaction.response.send_message(
                "🇺🇸 That's not your round to confirm.", ephemeral=True)
            return False
        return True

    async def on_timeout(self):
        if self.message:
            try:
                await self.message.edit(content="⏱️ Confirmation timed out — nothing logged.", view=None)
            except discord.HTTPException:
                pass

    @discord.ui.button(label="HELL YES, LOG IT", style=discord.ButtonStyle.success, emoji="🍺")
    async def confirm(self, interaction: discord.Interaction, button: discord.ui.Button):
        for child in self.children:
            child.disabled = True
        await interaction.response.edit_message(
            content=f"✅ Confirmed **{self.count}** beers — logging for freedom...", view=self)
        self.stop()
        await self.cog._log_chug(self.ctx, self.count, self.dtype)

    @discord.ui.button(label="nvm", style=discord.ButtonStyle.danger)
    async def cancel(self, interaction: discord.Interaction, button: discord.ui.Button):
        for child in self.children:
            child.disabled = True
        await interaction.response.edit_message(content="❌ Cancelled. Stay thirsty.", view=self)
        self.stop()


class UndoView(discord.ui.View):
    """Per-submission undo button, usable only by the submitter within 60s."""

    def __init__(self, cog: "Freedom250", submitter_id: int, submission_id: int, count: int):
        super().__init__(timeout=60.0)
        self.cog = cog
        self.submitter_id = submitter_id
        self.submission_id = submission_id
        self.count = count
        self.message = None

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.submitter_id:
            await interaction.response.send_message(
                "🦅 You can only undo your own patriotism.", ephemeral=True)
            return False
        return True

    async def on_timeout(self):
        for child in self.children:
            child.disabled = True
        if self.message:
            try:
                await self.message.edit(view=self)
            except discord.HTTPException:
                pass

    @discord.ui.button(label="Undo", style=discord.ButtonStyle.secondary, emoji="↩️")
    async def undo(self, interaction: discord.Interaction, button: discord.ui.Button):
        removed = await self.cog.store.remove_submission(self.submission_id, self.submitter_id)
        for child in self.children:
            child.disabled = True
        if removed is None:
            await interaction.response.edit_message(
                content="↩️ Already undone.", view=self)
        else:
            new_total = self.cog.store.total()
            embed = discord.Embed(
                title="↩️ Submission undone",
                description=(f"Rolled back **{removed}** beer(s). "
                             f"Group total is back to **{new_total}/{GOAL}**."),
                colour=discord.Colour.dark_grey(),
            )
            await interaction.response.edit_message(content=None, embed=embed, view=self)
        self.stop()


class ConfirmResetView(discord.ui.View):
    """Admin confirmation before wiping all challenge state."""

    def __init__(self, cog: "Freedom250", author_id: int):
        super().__init__(timeout=30.0)
        self.cog = cog
        self.author_id = author_id
        self.message = None

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.author_id:
            await interaction.response.send_message("Not your button.", ephemeral=True)
            return False
        return True

    @discord.ui.button(label="WIPE IT ALL", style=discord.ButtonStyle.danger, emoji="🧨")
    async def confirm(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self.cog.store.reset()
        self.cog._ceremony_started = False
        for child in self.children:
            child.disabled = True
        await interaction.response.edit_message(
            content="🧨 Challenge state wiped. Fresh start, soldier.", view=self)
        self.stop()

    @discord.ui.button(label="Cancel", style=discord.ButtonStyle.secondary)
    async def cancel(self, interaction: discord.Interaction, button: discord.ui.Button):
        for child in self.children:
            child.disabled = True
        await interaction.response.edit_message(content="Phew. Nothing wiped.", view=self)
        self.stop()


# ---------------------------------------------------------------------------
# Cog
# ---------------------------------------------------------------------------
class Freedom250(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.store = FreedomStore()
        self._color_idx = 0
        self._ceremony_started = False
        self._countdown_task: asyncio.Task | None = None
        self._poll_tasks: dict[str, asyncio.Task] = {}
        self._hydration_loop.start()

    def cog_unload(self):
        self._hydration_loop.cancel()
        if self._countdown_task:
            self._countdown_task.cancel()
        for t in self._poll_tasks.values():
            t.cancel()

    # -------------------------- small helpers --------------------------
    @property
    def lb(self):
        return self.bot.get_cog("Leaderboard")

    def _next_color(self) -> int:
        c = COLORS[self._color_idx % len(COLORS)]
        self._color_idx += 1
        return c

    async def _gate(self, ctx) -> bool:
        lb = self.lb
        if lb and hasattr(lb, "_ensure_allowed_channel"):
            return await lb._ensure_allowed_channel(ctx)
        return True

    def _is_admin(self, user_id: int) -> bool:
        lb = self.lb
        return bool(lb and lb._is_admin_user(user_id))

    async def _respond(self, ctx, **kwargs):
        lb = self.lb
        if lb and hasattr(lb, "_send_response"):
            return await lb._send_response(ctx, **kwargs)
        kwargs.setdefault("mention_author", False)
        return await ctx.reply(**kwargs)

    def _home_channel(self):
        cid = self.store.get_home_channel()
        if cid:
            return self.bot.get_channel(cid)
        return None

    async def _post_home(self, **kwargs):
        ch = self._home_channel()
        if ch is None:
            return None
        try:
            return await ch.send(**kwargs)
        except discord.HTTPException:
            logger.warning("Failed to post to freedom250 home channel", exc_info=True)
            return None

    def _text_bar(self, total: int, width: int = 20) -> str:
        filled = min(width, int(round(total / GOAL * width))) if GOAL else 0
        return "█" * filled + "░" * (width - filled)

    def _emoji_bar(self, total: int, cells: int = 20) -> str:
        filled = min(cells, int(round(total / GOAL * cells))) if GOAL else 0
        out = []
        for i in range(cells):
            if i < filled:
                out.append("🟦" if i % 2 == 0 else "🟥")
            else:
                out.append("⬜")
        return "".join(out)

    def _next_milestone(self, total: int):
        best = None
        for m in MILESTONES:
            thr = milestone_threshold(m)
            if thr > total and (best is None or thr < milestone_threshold(best)):
                best = m
        return best

    # -------------------------- !chug --------------------------
    @commands.command(name="chug")
    @commands.guild_only()
    async def chug(self, ctx, count: int = 1, *, dtype: str = None):
        """🍺 Log beer(s) toward the group's 250. `!chug [count] [type]` (count capped at 10)."""
        if not await self._gate(ctx):
            return
        if count < 1:
            await self._respond(ctx, content="🇺🇸 You can't chug less than one beer, patriot.")
            return
        capped = False
        if count > 10:
            count = 10
            capped = True

        if count > 5:
            view = ConfirmChugView(self, ctx, count, dtype)
            note = " (capped at 10)" if capped else ""
            msg = await self._respond(
                ctx, content=f"🍺 Logging **{count}** beers{note} in one go? Confirm it's no fat-finger.",
                view=view)
            view.message = msg
            return

        await self._log_chug(ctx, count, dtype, capped=capped)

    async def _log_chug(self, ctx, count: int, dtype: str | None, capped: bool = False):
        # Capture the home channel on first activity.
        if self.store.get_home_channel() is None:
            await self.store.set_home_channel(ctx.channel.id)

        result = await self.store.add_submission(ctx.author.id, count, dtype)

        # React to the command message.
        for emoji in ("🍺", "🇺🇸"):
            try:
                await ctx.message.add_reaction(emoji)
            except (discord.Forbidden, discord.HTTPException):
                pass

        # Celebration embed.
        gif = await fetch_gif()
        emojis = " ".join(random.sample(EMOJI_POOL, random.randint(3, 5)))
        hype = random.choice(HYPE_LINES)
        total = result["new_total"]
        type_str = f" of **{dtype}**" if dtype else ""
        embed = discord.Embed(
            title=f"🍺 {hype} 🍺",
            description=(f"{ctx.author.mention} logged **{count}** beer(s){type_str}! {emojis}\n\n"
                        f"`{self._text_bar(total)}`\n"
                        f"**{min(total, GOAL)}/{GOAL}** for freedom "
                        f"({total / GOAL * 100:.1f}%) — {max(GOAL - total, 0)} to go!"),
            colour=self._next_color(),
        )
        if capped:
            embed.set_footer(text="Capped at 10 per submission.")
        if gif:
            embed.set_image(url=gif)

        view = UndoView(self, ctx.author.id, result["submission_id"], count)
        msg = await self._respond(ctx, embed=embed, view=view)
        view.message = msg

        # 1-in-20 bonus FREEDOM FACT.
        if random.randint(1, 20) == 1:
            fact_embed = discord.Embed(
                title="🦅 BONUS FREEDOM FACT 🦅",
                description=random.choice(FREEDOM_FACTS),
                colour=self._next_color(),
            )
            await self._respond(ctx, embed=fact_embed)

        # Every-25 small hype (non-milestone multiples).
        for q in result["crossed_quarters"]:
            await self._quarter_hype(q, total)

        # Group-total milestones (may be several at once).
        for m in result["crossed_milestones"]:
            await self._fire_milestone(m)

    async def _quarter_hype(self, quarter: int, total: int):
        embed = discord.Embed(
            description=(f"🎇 **{quarter} BEERS DOWN!** The republic marches on — "
                        f"**{total}/{GOAL}**. Keep 'em coming. 🍻"),
            colour=self._next_color(),
        )
        await self._post_home(embed=embed)

    # -------------------------- milestones --------------------------
    async def _fire_milestone(self, m: dict):
        thr = milestone_threshold(m)
        total = self.store.total()
        participants = self.store.participants()
        mentions = " ".join(f"<@{uid}>" for uid in participants)
        gif = await fetch_gif(random.choice(["fireworks fourth of july", "usa patriotic",
                                             "bald eagle usa", "america freedom"]))
        embed = discord.Embed(
            title=f"{m['emoji']} MILESTONE {thr}: {m['title']} {m['emoji']}",
            description=(f"# 🇺🇸 {thr} BEERS! 🇺🇸\n\n{m['text']}\n\n"
                        f"`{self._text_bar(total)}`\n**{min(total, GOAL)}/{GOAL}**"),
            colour=self._next_color(),
        )
        if gif:
            embed.set_image(url=gif)
        embed.set_footer(text="🦅 FOR THE UNITED STATES OF AMERICA 🦅")

        await self._post_home(
            content=f"🚨 **MILESTONE UNLOCKED** 🚨 {mentions}",
            embed=embed,
            allowed_mentions=discord.AllowedMentions(users=True, everyone=False, roles=False),
        )

        if m.get("proof_required") and m.get("countdown_seconds"):
            await self._start_proof_window(m)

        if m.get("is_victory"):
            ch = self._home_channel()
            if ch:
                self.bot.loop.create_task(self._run_ceremony(ch))

    async def _start_proof_window(self, m: dict):
        deadline = time.time() + int(m["countdown_seconds"])
        await self.store.start_countdown(m["key"], deadline, kind="proof")
        embed = discord.Embed(
            title="⏳ PROOF COUNTDOWN STARTED",
            description=(f"You have until <t:{int(deadline)}:R> (<t:{int(deadline)}:t>) to post "
                        f"proof. Use `!proof` or drop an image in this channel. "
                        f"**No proof = punishment.** 🇺🇸"),
            colour=self._next_color(),
        )
        await self._post_home(embed=embed)
        self._schedule_countdown(m["key"], deadline)

    def _schedule_countdown(self, key: str, deadline_ts: float):
        if self._countdown_task and not self._countdown_task.done():
            self._countdown_task.cancel()
        self._countdown_task = self.bot.loop.create_task(
            self._countdown_runner(key, deadline_ts))

    async def _countdown_runner(self, key: str, deadline_ts: float):
        try:
            # 15-minute reminder.
            reminder_at = deadline_ts - 900
            cd = self.store.get_countdown()
            if cd and cd.get("key") == key and not cd.get("reminder_sent"):
                delay = reminder_at - time.time()
                if delay > 0:
                    await asyncio.sleep(delay)
                cd = self.store.get_countdown()
                if cd and cd.get("key") == key and not cd.get("resolved"):
                    await self.store.mark_reminder_sent()
                    remaining = [uid for uid in self.store.participants()
                                 if uid not in set(self.store.get_proof_submitters())]
                    who = " ".join(f"<@{uid}>" for uid in remaining) or "nobody — you legends"
                    thing = "post a beat" if cd.get("kind") == "beat" else "post proof"
                    await self._post_home(
                        content=f"⏰ **15 MINUTES LEFT** to {thing}! Still waiting on: {who}",
                        allowed_mentions=discord.AllowedMentions(users=True, everyone=False, roles=False),
                    )
            # Expiry.
            delay = deadline_ts - time.time()
            if delay > 0:
                await asyncio.sleep(delay)
            cd = self.store.get_countdown()
            if cd and cd.get("key") == key and not cd.get("resolved"):
                await self._resolve_countdown(key)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("freedom250 countdown runner failed for %s", key)

    @staticmethod
    def _next_friday_str() -> str:
        now_et = datetime.datetime.now(ET)
        days = (4 - now_et.weekday()) % 7   # Friday == weekday 4
        days = days or 7                    # if today is Friday, mean the NEXT one
        nf = (now_et + datetime.timedelta(days=days)).date()
        try:
            return nf.strftime("%A, %B %-d")
        except ValueError:                  # %-d unsupported on some platforms
            return nf.strftime("%A, %B ") + str(nf.day)

    async def _resolve_countdown(self, key: str):
        cd = self.store.get_countdown() or {}
        kind = cd.get("kind", "proof")
        await self.store.resolve_countdown()
        participants = self.store.participants()
        submitters = set(self.store.get_proof_submitters())
        delinquents = [uid for uid in participants if uid not in submitters]

        if kind == "beat":
            if delinquents:
                who = " ".join(f"<@{uid}>" for uid in delinquents)
                embed = discord.Embed(
                    title="🥁 BEAT CHALLENGE OVER — SENTENCED TO A REPEAT 🥁",
                    description=(f"These members FAILED to drop a beat in time and must "
                                f"**repeat the entire Freedom 250 challenge starting "
                                f"{self._next_friday_str()}**:\n\n{who}\n\n"
                                f"Let this be a lesson. 🦅🇺🇸"),
                    colour=0xB22234,
                )
                content = f"🇺🇸 {who}"
            else:
                embed = discord.Embed(
                    title="🥁 EVERY PATRIOT DROPPED A BEAT 🥁",
                    description=("Full compliance — nobody has to run it back. "
                                "The republic is musically secure. 🎶🦅"),
                    colour=0x3C3B6E,
                )
                content = None
        else:
            if delinquents:
                who = " ".join(f"<@{uid}>" for uid in delinquents)
                embed = discord.Embed(
                    title="🚨 TIME'S UP — DELINQUENTS IDENTIFIED 🚨",
                    description=(f"The following patriots FAILED to post proof and now face "
                                f"PUNISHMENT:\n\n{who}\n\nYou know what you did. 🦅"),
                    colour=0xB22234,
                )
                content = f"🇺🇸 {who}"
            else:
                embed = discord.Embed(
                    title="✅ FULL COMPLIANCE — GLORIOUS",
                    description="Every last patriot posted proof in time. The eagle is pleased. 🦅🇺🇸",
                    colour=0x3C3B6E,
                )
                content = None
        await self._post_home(
            content=content, embed=embed,
            allowed_mentions=discord.AllowedMentions(users=True, everyone=False, roles=False))

    # -------------------------- !proof --------------------------
    @commands.command(name="proof")
    @commands.guild_only()
    async def proof(self, ctx):
        """📸 Mark yourself as having posted proof during an active proof window."""
        if not await self._gate(ctx):
            return
        cd = self.store.get_countdown()
        if not cd or cd.get("resolved"):
            await self._respond(ctx, content="🤔 There's no active proof window right now.")
            return
        added = await self.store.add_proof(ctx.author.id)
        try:
            await ctx.message.add_reaction("✅")
        except (discord.Forbidden, discord.HTTPException):
            pass
        if added:
            await self._respond(ctx, content=f"✅ Proof logged, {ctx.author.mention}. Freedom secured.")
        else:
            await self._respond(ctx, content="✅ You already posted proof, patriot.")

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):
        """Count image attachments in the home channel as proof during an active window."""
        if message.author.bot or not message.attachments:
            return
        home = self.store.get_home_channel()
        if home is None or message.channel.id != home:
            return
        cd = self.store.get_countdown()
        if not cd or cd.get("resolved"):
            return
        if cd.get("kind") == "beat":
            # A "beat" is an audio/video file (or any uploaded track).
            ok = any((a.content_type or "").startswith(("audio", "video")) or
                     a.filename.lower().endswith((".mp3", ".wav", ".m4a", ".ogg", ".flac"))
                     for a in message.attachments)
        else:
            ok = any((a.content_type or "").startswith("image") for a in message.attachments)
        if not ok:
            return
        added = await self.store.add_proof(message.author.id)
        if added:
            try:
                await message.add_reaction("✅")
            except (discord.Forbidden, discord.HTTPException):
                pass

    # -------------------------- !progress --------------------------
    @commands.command(name="progress")
    @commands.guild_only()
    async def progress(self, ctx):
        """📊 Show group progress toward 250, pace analysis, and the next milestone."""
        if not await self._gate(ctx):
            return
        total = self.store.total()
        remaining = max(GOAL - total, 0)
        pct = total / GOAL * 100
        now = time.time()
        hours_left = max((DEADLINE_TS - now) / 3600, 0)

        subs = self.store._data["submissions"]
        first_ts = min((s["ts"] for s in subs), default=now)
        elapsed_h = max((now - first_ts) / 3600, 1e-9)
        current_rate = total / elapsed_h if total else 0.0
        needed_rate = (remaining / hours_left) if hours_left > 0 else float("inf")

        embed = discord.Embed(
            title="🇺🇸 FREEDOM 250 — GROUP PROGRESS 🇺🇸",
            description=f"{self._emoji_bar(total)}\n\n"
                        f"**{min(total, GOAL)} / {GOAL}** beers ({pct:.1f}%) — **{remaining}** to go!",
            colour=self._next_color(),
        )
        if hours_left <= 0:
            pace = "⏰ **The deadline has passed.** Hope you made it, legends."
        elif remaining <= 0:
            pace = "🏁 **GOAL REACHED.** Absolute patriots."
        else:
            verdict = "🔥 AHEAD OF PACE" if current_rate >= needed_rate else "🐌 BEHIND — DRINK UP"
            pace = (f"Need **{needed_rate:.1f}** beers/hr for the next **{hours_left:.1f}h**.\n"
                    f"Current pace: **{current_rate:.1f}** beers/hr. {verdict}")
        embed.add_field(name="⏱️ Pace analysis", value=pace, inline=False)

        nxt = self._next_milestone(total)
        if nxt:
            thr = milestone_threshold(nxt)
            embed.add_field(
                name="🎯 Next milestone",
                value=f"{nxt['emoji']} **{nxt['title']}** at **{thr}** — only **{thr - total}** away!",
                inline=False)
        else:
            embed.add_field(name="🎯 Next milestone", value="🏁 All milestones smashed!", inline=False)
        await self._respond(ctx, embed=embed)

    # -------------------------- !fleaderboard --------------------------
    @commands.command(name="fleaderboard", aliases=["freedomleaderboard", "chugboard"])
    @commands.guild_only()
    async def fleaderboard(self, ctx):
        """🏆 Ranked leaderboard of beers logged per patriot."""
        if not await self._gate(ctx):
            return
        totals = self.store.per_user_totals()
        group_total = self.store.total()
        if not totals:
            await self._respond(ctx, content="🍺 No beers logged yet. Be the first — `!chug`!")
            return
        ranked = sorted(totals.items(), key=lambda kv: kv[1], reverse=True)
        medals = ["🥇", "🥈", "🥉"]
        lines = []
        for i, (uid, count) in enumerate(ranked):
            rank_icon = medals[i] if i < 3 else f"`#{i + 1}`"
            share = (count / group_total * 100) if group_total else 0
            award_emojis = "".join(self.store.get_user_medal_emojis(uid))
            award_str = f" {award_emojis}" if award_emojis else ""
            lines.append(f"{rank_icon} 🇺🇸 <@{uid}>{award_str} — **{count}** ({share:.0f}%)")
        embed = discord.Embed(
            title="🏆 FREEDOM 250 LEADERBOARD 🏆",
            description="\n".join(lines),
            colour=self._next_color(),
        )
        embed.set_footer(text=f"Group total: {group_total}/{GOAL} 🍺")
        await self._respond(
            ctx, embed=embed,
            allowed_mentions=discord.AllowedMentions.none())

    # -------------------------- !freedomhelp --------------------------
    @commands.command(name="freedomhelp", aliases=["freedom250", "f250help"])
    @commands.guild_only()
    async def freedomhelp(self, ctx):
        """📜 Explain the challenge, milestones, and awards."""
        if not await self._gate(ctx):
            return
        embed = discord.Embed(
            title="🎆 FREEDOM 250 — THE CHALLENGE 🎆",
            description=(f"The server drinks **{GOAL} beers** as a group before "
                        f"**Sun July 5, 11:59 PM ET**. Log yours with `!chug [count] [type]`.\n"
                        f"Every beer counts toward ONE shared total. 🇺🇸"),
            colour=self._next_color(),
        )
        ms_lines = []
        for m in MILESTONES:
            ms_lines.append(f"{m['emoji']} **{milestone_threshold(m)}** — {m['title']}")
        embed.add_field(name="🏁 Group milestones", value="\n".join(ms_lines), inline=False)
        aw_lines = [f"{a['emoji']} **{a['title']}** — {a['desc']}" for a in AWARDS]
        embed.add_field(name="🎖️ End-of-weekend awards", value="\n".join(aw_lines), inline=False)
        embed.add_field(
            name="🛠️ Commands",
            value=("`!chug [count] [type]` — log beers\n"
                   "`!progress` — group progress & pace\n"
                   "`!fleaderboard` — rankings\n"
                   "`!proof` — post proof during a proof window\n"
                   "`!freedomhelp` — this menu\n"
                   "`!fset @user <total>` — (admin) override someone's total"),
            inline=False)
        await self._respond(ctx, embed=embed)

    # -------------------------- awards ceremony --------------------------
    @commands.command(name="ceremony")
    @commands.guild_only()
    async def ceremony(self, ctx):
        """🎖️ (Admin) Manually trigger the awards ceremony."""
        if not await self._gate(ctx):
            return
        if not self._is_admin(ctx.author.id):
            await self._respond(ctx, content="❌ Only an admin can start the ceremony.")
            return
        await self._respond(ctx, content="🎖️ Starting the awards ceremony...")
        await self._run_ceremony(ctx.channel)

    async def _run_ceremony(self, channel):
        if self._ceremony_started:
            return
        self._ceremony_started = True
        try:
            intro = discord.Embed(
                title="🎆🎖️ THE FREEDOM 250 AWARDS CEREMONY 🎖️🎆",
                description=("Ladies, gentlemen, and patriots — the beers have been counted, "
                            "the livers have been tested. It is time to honor the fallen. 🇺🇸"),
                colour=self._next_color(),
            )
            gif = await fetch_gif("fireworks fourth of july")
            if gif:
                intro.set_image(url=gif)
            await channel.send(embed=intro)
            await asyncio.sleep(4)

            # 1) Automatic — most beers logged.
            totals = self.store.per_user_totals()
            if totals:
                winner_uid, winner_count = max(totals.items(), key=lambda kv: kv[1])
                await self.store.record_medal("washinghammered", winner_uid)
                award = award_by_key("washinghammered")
                embed = discord.Embed(
                    title=f"{award['emoji']} {award['title']}",
                    description=(f"For **{award['desc']}** — awarded automatically to "
                                f"<@{winner_uid}> with a heroic **{winner_count}** beers!\n\n"
                                f"A true George Washinghammered. 🫡"),
                    colour=self._next_color(),
                )
                g = await fetch_gif("usa celebration")
                if g:
                    embed.set_image(url=g)
                await channel.send(
                    embed=embed,
                    allowed_mentions=discord.AllowedMentions(users=True, everyone=False, roles=False))
                await asyncio.sleep(5)

            # 2-5) Native polls.
            for award in AWARDS:
                if award.get("poll"):
                    await self._create_award_poll(channel, award)
                    await asyncio.sleep(random.uniform(3, 5))

            outro = discord.Embed(
                description=("🗳️ Polls are open for **12 hours** — vote for your champions! "
                            "Winners get their medal pinned to the leaderboard forever. 🦅"),
                colour=self._next_color(),
            )
            await channel.send(embed=outro)
            await asyncio.sleep(4)

            # One final act of patriotism.
            await self._start_beat_challenge(channel)
        except Exception:
            logger.exception("freedom250 awards ceremony failed")
            self._ceremony_started = False

    async def _start_beat_challenge(self, channel):
        """Give every participant 3 hours to post a beat; delinquents repeat the challenge."""
        if self.store.get_home_channel() is None:
            await self.store.set_home_channel(channel.id)
        deadline = time.time() + BEAT_CHALLENGE_SECONDS
        await self.store.start_countdown("beat", deadline, kind="beat")

        mentions = " ".join(f"<@{uid}>" for uid in self.store.participants())
        gif = await fetch_gif("drums beat music")
        embed = discord.Embed(
            title="🥁 THE FINAL FREEDOM BEAT CHALLENGE 🥁",
            description=(
                f"One last act of patriotism. **Every participating member has exactly "
                f"3 HOURS** — until <t:{int(deadline)}:R> (<t:{int(deadline)}:t>) — to **MAKE A "
                f"BEAT** and post it right here in the chat. 🎶\n\n"
                f"Drop an audio (or video) file of your beat. **Anyone who fails to post a beat "
                f"must REPEAT the entire Freedom 250 challenge starting "
                f"{self._next_friday_str()}.**\n\nNo beat, no freedom. 🦅🇺🇸"),
            colour=self._next_color(),
        )
        if gif:
            embed.set_image(url=gif)
        target = self._home_channel() or channel
        try:
            await target.send(
                content=f"🥁 **BEAT CHALLENGE** 🥁 {mentions}",
                embed=embed,
                allowed_mentions=discord.AllowedMentions(users=True, everyone=False, roles=False))
        except discord.HTTPException:
            logger.warning("Failed to post beat challenge", exc_info=True)
        self._schedule_countdown("beat", deadline)

    async def _create_award_poll(self, channel, award: dict):
        # Rank participants; Discord polls allow at most 10 answers.
        totals = self.store.per_user_totals()
        ranked = [uid for uid, _ in sorted(totals.items(), key=lambda kv: kv[1], reverse=True)]
        capped = len(ranked) > 10
        option_uids = ranked[:10]
        if not option_uids:
            return

        question = award["question"]
        if capped:
            question = (question + " (top 10)")[:300]
        poll = discord.Poll(question=question,
                            duration=datetime.timedelta(hours=POLL_HOURS))
        for uid in option_uids:
            member = channel.guild.get_member(uid) if channel.guild else None
            name = member.display_name if member else f"User {uid}"
            poll.add_answer(text=name[:55])

        try:
            msg = await channel.send(poll=poll)
        except Exception:
            logger.exception("Failed to create poll for award %s", award["key"])
            return
        close_ts = time.time() + POLL_HOURS * 3600 + 30
        await self.store.save_poll(award["key"], msg.id, channel.id, close_ts, option_uids)
        self._schedule_poll(award["key"], close_ts)

    def _schedule_poll(self, award_key: str, close_ts: float):
        old = self._poll_tasks.get(award_key)
        if old and not old.done():
            return
        self._poll_tasks[award_key] = self.bot.loop.create_task(
            self._poll_runner(award_key, close_ts))

    async def _poll_runner(self, award_key: str, close_ts: float):
        try:
            delay = close_ts - time.time()
            if delay > 0:
                await asyncio.sleep(delay)
            await self._resolve_poll(award_key)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("freedom250 poll runner failed for %s", award_key)

    async def _resolve_poll(self, award_key: str):
        rec = self.store._data.get("polls", {}).get(award_key)
        if not rec or rec.get("resolved"):
            return
        channel = self.bot.get_channel(rec["channel_id"])
        if channel is None:
            await self.store.mark_poll_resolved(award_key)
            return
        try:
            msg = await channel.fetch_message(rec["message_id"])
        except discord.HTTPException:
            await self.store.mark_poll_resolved(award_key)
            return

        poll = msg.poll
        if poll is not None and not poll.is_finalised():
            try:
                await poll.end()
                msg = await channel.fetch_message(rec["message_id"])
                poll = msg.poll
            except discord.HTTPException:
                pass

        award = award_by_key(award_key)
        option_uids = rec.get("option_user_ids", [])
        winner_uid = None
        if poll is not None and poll.answers:
            top = max(poll.answers, key=lambda a: a.vote_count)
            if top.vote_count > 0 and 1 <= top.id <= len(option_uids):
                winner_uid = option_uids[top.id - 1]

        await self.store.mark_poll_resolved(award_key)

        if winner_uid is None:
            embed = discord.Embed(
                title=f"{award['emoji']} {award['title']} — no votes",
                description="Nobody voted. The award goes unclaimed. Shameful. 🦅",
                colour=self._next_color(),
            )
            await channel.send(embed=embed)
            return

        await self.store.record_medal(award_key, winner_uid)
        embed = discord.Embed(
            title=f"{award['emoji']} {award['title']} — WINNER!",
            description=(f"For **{award['desc']}**, the people have spoken: "
                        f"<@{winner_uid}> takes the medal! {award['emoji']}\n\n"
                        f"It now shines beside their name on `!fleaderboard` forever. 🇺🇸"),
            colour=self._next_color(),
        )
        g = await fetch_gif("winner celebration usa")
        if g:
            embed.set_image(url=g)
        await channel.send(
            embed=embed,
            allowed_mentions=discord.AllowedMentions(users=True, everyone=False, roles=False))

    # -------------------------- admin: manual total override --------------------------
    @commands.command(name="fset")
    @commands.guild_only()
    async def fset(self, ctx, member: discord.Member, total: int):
        """🛠️ (Admin) Override a patriot's beer total, e.g. `!fset @user 12` to restore
        a manual tally after an outage. Sets their NET total (not additive)."""
        if not await self._gate(ctx):
            return
        if not self._is_admin(ctx.author.id):
            await self._respond(ctx, content="❌ Admins only.")
            return
        if total < 0 or total > 1000:
            await self._respond(ctx, content="❌ Total must be between 0 and 1000.")
            return

        if self.store.get_home_channel() is None:
            await self.store.set_home_channel(ctx.channel.id)

        result = await self.store.set_user_total(member.id, total, dtype="manual override")
        group_total = result["new_group_total"]
        if result["delta"] == 0:
            await self._respond(
                ctx, content=f"🍺 {member.display_name} is already at **{total}** — nothing to do.")
            return

        sign = "+" if result["delta"] > 0 else ""
        embed = discord.Embed(
            title="🛠️ MANUAL TALLY OVERRIDE",
            description=(f"{member.mention}: **{result['old_user_total']} → "
                        f"{result['new_user_total']}** ({sign}{result['delta']})\n\n"
                        f"`{self._text_bar(group_total)}`\n"
                        f"Group total: **{min(group_total, GOAL)}/{GOAL}** "
                        f"({group_total / GOAL * 100:.1f}%)"),
            colour=self._next_color(),
        )
        notes = []
        if result["marked_milestones"]:
            thr_list = ", ".join(
                str(milestone_threshold(milestone_by_key(k))) for k in result["marked_milestones"])
            notes.append(f"Milestones {thr_list} marked as already celebrated (no announcements).")
            if "m250" in result["marked_milestones"]:
                notes.append("Victory reached silently — run !ceremony when you're ready.")
        if notes:
            embed.set_footer(text=" ".join(notes))
        await self._respond(
            ctx, embed=embed,
            allowed_mentions=discord.AllowedMentions.none())

    # -------------------------- admin: channel & reset --------------------------
    @commands.command(name="freedomchannel")
    @commands.guild_only()
    async def freedomchannel(self, ctx):
        """📍 (Admin) Set THIS channel as the freedom250 announcements home."""
        if not self._is_admin(ctx.author.id):
            await self._respond(ctx, content="❌ Admins only.")
            return
        await self.store.set_home_channel(ctx.channel.id)
        await self._respond(ctx, content=f"📍 Home channel set to {ctx.channel.mention}. "
                                        f"Announcements, reminders, and the ceremony post here.")

    @commands.command(name="freedomreset")
    @commands.guild_only()
    async def freedomreset(self, ctx):
        """🧨 (Admin) Wipe all challenge state (with confirmation)."""
        if not self._is_admin(ctx.author.id):
            await self._respond(ctx, content="❌ Admins only.")
            return
        view = ConfirmResetView(self, ctx.author.id)
        msg = await self._respond(
            ctx, content="🧨 **Wipe ALL freedom250 state?** Submissions, milestones, medals, polls — "
                        "everything. This cannot be undone.", view=view)
        view.message = msg

    # -------------------------- background: hydration + resume --------------------------
    @tasks.loop(hours=2)
    async def _hydration_loop(self):
        if time.time() > DEADLINE_TS:
            return
        ch = self._home_channel()
        if ch is None:
            return
        gif = await fetch_gif("drink water hydrate")
        embed = discord.Embed(
            title="🚰 MANDATORY FREEDOM WATER BREAK 🚰",
            description=("The Founding Fathers stayed hydrated and so shall you. "
                        "Down a glass of water, patriot — then back to the front lines. 🇺🇸"),
            colour=self._next_color(),
        )
        if gif:
            embed.set_image(url=gif)
        try:
            await ch.send(embed=embed)
        except discord.HTTPException:
            pass

    @_hydration_loop.before_loop
    async def _before_hydration(self):
        await self.bot.wait_until_ready()
        await self._resume_state()

    async def _resume_state(self):
        """Resume in-progress proof countdown and open ceremony polls after a restart."""
        try:
            cd = self.store.get_countdown()
            if cd and not cd.get("resolved"):
                if cd["deadline_ts"] <= time.time():
                    await self._resolve_countdown(cd["key"])
                else:
                    self._schedule_countdown(cd["key"], cd["deadline_ts"])

            for key, rec in self.store.get_open_polls():
                # A ceremony was already run if polls exist — don't re-run it.
                self._ceremony_started = True
                if rec["close_ts"] <= time.time():
                    await self._resolve_poll(key)
                else:
                    self._schedule_poll(key, rec["close_ts"])
        except Exception:
            logger.exception("freedom250 failed to resume state on startup")


async def setup(bot):
    await bot.add_cog(Freedom250(bot))
