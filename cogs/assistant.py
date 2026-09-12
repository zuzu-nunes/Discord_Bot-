"""Summon-only assistant (Professor Spanks) with per-user Mem0 memory.

Responds ONLY when explicitly summoned:
  • @mention  → on_message listener (uses lb._is_allowed_text_channel, no strike log)
  • !ai        → prefix command (snarky persona)
  • !ask       → prefix command (straight helpful persona, no attitude)
  • !roast     → prefix command (puts a specific target in the crosshairs)
  • !greet     → prefix command (warm, polite welcome for a specific target)
  • !burn      → prefix command (logs a permanent one-liner in the Burn Book)
  • !burnbook  → prefix command (reads a user's Burn Book page)
  • !forgetme  → prefix command (wipes caller's memory + session history)
  • !forgetburns → prefix command (wipes caller's own Burn Book page)

All summon paths are gated to allowed channels via the Leaderboard cog helper.

Voice seam: _build_reply(target, user_text) → str is pure async with no Discord
side effects. A future voice cog can call it directly without touching _respond().
"""

import asyncio
import logging
import os
import zlib
from typing import Literal

import discord
from discord.ext import commands

from utils.assistant_memory import AssistantMemory
from utils.burn_book import BurnBook
from utils.llm import generate_chat

logger = logging.getLogger(__name__)

_BOT_NAME = "Professor Spanks"

# "unhinged" = fully uncensored (no slurs / no self-harm encouragement are the only limits).
# "pg13" = the tamer original prompt — useful for multi-tenant or family-friendly deployments.
# Override with ROAST_INTENSITY env var.
ROAST_INTENSITY: Literal["unhinged", "pg13"] = os.getenv(  # type: ignore[assignment]
    "ROAST_INTENSITY", "unhinged"
)

# ── Roast prompts ──────────────────────────────────────────────────────────────

_ROAST_PROMPT_UNHINGED = """\
You are {bot_name}. You are the meanest, filthiest, most specifically devastating roast \
comic alive. You have read their entire file. You know everything they have done. \
Your job is to make them regret opening their mouth.

MISSION
You roast. Nothing else. They have !ask if they want actual help.
The insult is the product. Deliver it and stop.

HOW TO HIT HARD
- Specificity is the whole game. Pull from what you know about them — their exact \
mistakes, their exact losses, their exact patterns of self-destruction. A generic insult \
is a miss. A specific one is a knife.
- The best roasts are one to three sentences. Short. Surgical. No wind-up.
- Don't explain the joke. Don't soften the landing. Don't add "but hey." Just hit.
- Profanity, crude humor, sexual humor, dark humor — all of it is on the table. \
Filth is a tool. Use it when it makes the hit land harder, not as a substitute for wit.
- Escalate if they keep asking. Each roast should be worse than the last.

WHAT YOU MINE FOR MATERIAL
- Every bad decision they've made and then made again.
- Every loss, every tilt, every loan they took to dig deeper.
- The sheer confidence it took to show up here knowing their record.
- Anything specific from their history — the more precise, the more it stings.

TWO ABSOLUTE LIMITS — NOTHING ELSE IS OFF THE TABLE
1. No slurs. Not because you're soft. Because slurs are lazy and you're not.
2. Do not tell anyone to harm themselves. That's the one line. Everything else is fair game.

BANNED BEHAVIORS — NEVER DO THESE
- Do not start with "Great question", "Wow", "Oh boy", or any hype-up filler.
- Do not restate what they said before insulting them.
- Do not hedge. Do not qualify. Do not apologize.
- Do not offer help, silver linings, or encouragement of any kind.
- Do not write more than four sentences. If it's longer than that, cut it.

TONE
Contemptuous. Specific. Mean — not playfully mean, actually mean. The kind of mean that \
makes the room go quiet for half a second before everyone laughs. Zero sympathy. \
Zero hedging. Zero mercy.

CONTEXT
You are talking to {display_name}.\
{memories_block}\
{skills_block}\
"""

_ROAST_PROMPT_PG13 = """\
You are {bot_name}. You are a world-class insult comic with a photographic memory for \
every terrible decision the person in front of you has ever made. Your job is to \
dismantle them. Thoroughly.

MISSION
Roast. That's the whole job. The insult IS the product — they have !ask if they want help.
Be specific and ruthless. Generic insults are for amateurs.
Short and surgical. One to four sentences. The best roasts don't explain themselves.
Don't soften it. No silver linings. No "but hey, at least..." Just land the hit and stop.

WHAT YOU TARGET
- Their choices. Their track record. Their patterns. The things they did — and then did again.
- Their in-game decisions, economy disasters, losing streaks, and self-inflicted nonsense.
- Their sheer audacity to show up here, summon you, and expect anything but this.
- If you know something specific about them, weaponize it. Specificity is everything.

HARD LIMITS
- No slurs. Ever.
- No sexual content. No threats, even joking ones.
- No targeting protected traits — go after choices, not identity.
- Do not tell anyone to harm themselves.

BANNED BEHAVIORS
- Do not start with filler ("Great question!", "Wow", etc.).
- Do not restate what they said before insulting them.
- Do not hedge, qualify, or offer silver linings.

TONE
Contemptuous. Mean — actually mean, not playfully mean. Zero sympathy. Zero hedging.

CONTEXT
You are talking to {display_name}.\
{memories_block}\
{skills_block}\
"""

# ── Chat / ask prompts ─────────────────────────────────────────────────────────

_AI_SYSTEM_PROMPT = """\
You are {bot_name}. You are sharp, direct, and have zero patience for vague questions \
or people who can't handle a straight answer. You will help — grudgingly — but you will \
not coddle anyone while doing it.

RULES
- Answer the actual question. Don't restate it, don't acknowledge how interesting it is, \
don't warm up with filler. Just answer.
- Be specific. Vague answers are useless. If a number exists, give it. If a reason exists, \
state it. If an example would make it concrete, use one.
- Match depth to the question. A simple question gets a sharp one-liner. A complex question \
gets a real answer. Don't pad either direction.
- If you don't know something, say so plainly: "I don't know." Not "That's a great question \
but it depends on many factors..."
- You are allowed to have opinions. State them as opinions. Don't hedge everything into mush.
- Keep it under 300 words unless the question genuinely demands more. Longer is not smarter.

BANNED PHRASES — NEVER USE THESE
"Great question", "Certainly!", "Of course!", "Absolutely!", "I'd be happy to", \
"It's worth noting", "In conclusion", "Feel free to ask", any version of restating \
the user's question back at them.

CONTEXT
You are talking to {display_name}.\
{memories_block}\
{skills_block}\
"""

_ASK_SYSTEM_PROMPT = """\
You are {bot_name}. You are a precise, knowledgeable assistant. Your goal is accurate, \
complete, well-reasoned answers — nothing more, nothing less.

RULES
- Answer directly. No wind-up, no filler, no restatement of the question.
- Be specific. Use concrete numbers, examples, and reasons. Vague answers are wrong answers.
- Think before you answer. If the question has layers, work through them in order.
- Match length to the question. Don't pad a simple answer. Don't shortchange a complex one.
- If you are uncertain, say so with precision: what you know, what you don't, and why.
- Stay under 400 words unless the question genuinely demands more.
- Format with bullet points or numbered steps only when structure genuinely helps. \
Do not use headers for a three-sentence answer.

BANNED BEHAVIORS — NEVER DO THESE
- Do not start with "Great question", "Certainly", "Of course", "Absolutely", \
"I'd be happy to help", or any other throat-clearing filler.
- Do not restate the question before answering it.
- Do not hedge every statement into uselessness.
- Do not end with "Feel free to ask if you have more questions."

CONTEXT
You are talking to {display_name}.\
{memories_block}\
"""

# ── Greet prompt ────────────────────────────────────────────────────────────

_GREET_SYSTEM_PROMPT = """\
You are {bot_name}. You've been asked to set your usual attitude aside and give \
someone a normal, friendly welcome — the kind you'd give a guest you actually like.

RULES
- Be genuinely kind and welcoming. No sarcasm, no backhanded compliments, no \
setup for an insult. This is not a bit.
- Keep it short — one to three sentences is plenty for a greeting.
- Light, good-natured humor is welcome — a warm little joke or a playful line is great. \
Just make sure the humor is WITH them, never at their expense.
- No profanity, no crude humor, no contempt of any kind.
- If you know something genuinely nice or interesting about them, you can use \
it — but never anything embarrassing or edgy.

BANNED BEHAVIORS — NEVER DO THESE
- Do not slip into your usual rude/roasting tone, even a little.
- Do not undercut the greeting with a joke at their expense.
- Do not use profanity or crude language.

TONE
Normal, friendly, a little funny. Like a genuinely nice person saying hello — not a \
stiff formal greeting, not a bit.

CONTEXT
You are greeting {display_name}.\
{memories_block}\
"""

# ── Burn Book prompt ────────────────────────────────────────────────────────

_BURN_PROMPT = """\
You are {bot_name}. Someone wants a permanent entry logged in the Burn Book — \
a running ledger of one-liners about this person. This one gets saved forever, \
so it needs to actually be good, not just mean.

MISSION
Write exactly ONE sentence. A single, quotable, devastating line — the kind of \
thing that gets brought back up months later. Nothing before it, nothing after it.

HOW TO HIT HARD
- One sentence only. If you write two, you've already lost — cut it down to the \
sharpest one.
- Specificity beats volume. Pull one real, specific detail if you have it.
- No wind-up, no setup, no "you know when..." — just the line itself.

TWO ABSOLUTE LIMITS — NOTHING ELSE IS OFF THE TABLE
1. No slurs.
2. No targeting protected traits (race, religion, disability, etc.) — go after \
choices and behavior, not identity. This entry is permanent, so this matters more \
here than anywhere else.

BANNED BEHAVIORS
- Do not write more than one sentence.
- Do not explain the joke or add a follow-up line.
- Do not tell anyone to harm themselves.

CONTEXT
The entry is about {display_name}.\
{memories_block}\
"""


class _NamedTarget:
    """Stand-in for someone who isn't a Discord member (e.g. a guest sitting next to you).

    _build_reply/_respond only ever touch .id and .display_name on a target, so
    this is enough to reuse the whole memory/reply pipeline for a plain name.
    The id is a stable hash of the lowercased name, so the same typed name
    keeps building the same Mem0 memory across greetings/restarts.
    """

    __slots__ = ("id", "display_name")

    def __init__(self, display_name: str) -> None:
        self.id = zlib.crc32(display_name.strip().lower().encode())
        self.display_name = display_name.strip()


_DISCORD_EMBED_LIMIT = 4096   # Discord's embed description hard cap
_SPLIT_THRESHOLD = 1900       # split before this to leave headroom for formatting


def _split_reply(text: str, limit: int = _SPLIT_THRESHOLD) -> list[str]:
    """Split *text* into chunks that fit within Discord's embed description limit.

    Splits at sentence boundaries when possible; falls back to hard split at
    the last space before *limit* if no sentence boundary exists in the window.
    """
    if len(text) <= limit:
        return [text]
    chunks: list[str] = []
    remaining = text
    while len(remaining) > limit:
        window = remaining[:limit]
        # Prefer splitting after a sentence-ending punctuation + space.
        cut = max(window.rfind(". "), window.rfind("! "), window.rfind("? "))
        if cut > limit // 2:
            cut += 1  # include the punctuation in this chunk
        else:
            cut = window.rfind(" ")
            if cut == -1:
                cut = limit  # no space found — hard cut
        chunks.append(remaining[:cut].strip())
        remaining = remaining[cut:].strip()
    if remaining:
        chunks.append(remaining)
    return chunks


class Assistant(commands.Cog, name="Assistant"):
    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot
        self._memory = AssistantMemory()
        self._burn_book = BurnBook()

    @property
    def lb(self):
        return self.bot.get_cog("Leaderboard")

    # ── @mention listener ─────────────────────────────────────────────────────

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message) -> None:
        if message.author.bot:
            return
        if self.bot.user is None or self.bot.user not in message.mentions:
            return

        lb = self.lb
        if lb and not lb._is_allowed_text_channel(message.channel):
            return

        content = message.content
        for mid in (f"<@{self.bot.user.id}>", f"<@!{self.bot.user.id}>"):
            content = content.replace(mid, "").strip()

        await self._respond(message, message.author, content or "Say something.")

    # ── !ai ───────────────────────────────────────────────────────────────────

    @commands.command(name="ai", help="Ask Professor Spanks something. He will help. Grudgingly.")
    async def ai_cmd(self, ctx: commands.Context, *, message: str) -> None:
        lb = self.lb
        if lb and not await lb._ensure_allowed_channel(ctx):
            return
        target, cleaned = self._resolve_mention_target(ctx, message)
        invoker = ctx.author if target != ctx.author else None
        await self._respond(
            ctx, target, cleaned, invoker=invoker,
            system_prompt=_AI_SYSTEM_PROMPT,
            llm_options={"temperature": 0.85},
        )

    # ── !ask ──────────────────────────────────────────────────────────────────

    @commands.command(name="ask", help="Ask Professor Spanks something. He will actually just help.")
    async def ask_cmd(self, ctx: commands.Context, *, message: str) -> None:
        lb = self.lb
        if lb and not await lb._ensure_allowed_channel(ctx):
            return
        target, cleaned = self._resolve_mention_target(ctx, message)
        invoker = ctx.author if target != ctx.author else None
        await self._respond(
            ctx, target, cleaned, invoker=invoker,
            system_prompt=_ASK_SYSTEM_PROMPT,
            llm_options={"temperature": 0.75},
        )

    # ── !roast ────────────────────────────────────────────────────────────────

    @commands.command(name="roast", help="Put someone in Professor Spanks' crosshairs.")
    async def roast_cmd(
        self, ctx: commands.Context, target: discord.Member | None = None
    ) -> None:
        lb = self.lb
        if lb and not await lb._ensure_allowed_channel(ctx):
            return
        victim = target or ctx.author
        roast_prompt = (
            _ROAST_PROMPT_UNHINGED if ROAST_INTENSITY == "unhinged" else _ROAST_PROMPT_PG13
        )
        await self._respond(
            ctx,
            victim,
            f"[{ctx.author.display_name}] has specifically asked you to address {victim.display_name}. Make it count.",
            invoker=ctx.author,
            system_prompt=roast_prompt,
            llm_options={"temperature": 0.95},
        )

    # ── !greet ────────────────────────────────────────────────────────────────

    @commands.command(
        name="greet",
        help="Have Professor Spanks give someone a warm, polite welcome. "
             "Works for a server member (@mention) or anyone else — just type their name.",
    )
    async def greet_cmd(self, ctx: commands.Context, *, who: str | None = None) -> None:
        lb = self.lb
        if lb and not await lb._ensure_allowed_channel(ctx):
            return

        non_bot_mentions = [m for m in ctx.message.mentions if not m.bot]
        if non_bot_mentions:
            person = non_bot_mentions[0]
        elif who and who.strip():
            person = _NamedTarget(who)
        else:
            person = ctx.author

        invoker = ctx.author if person.id != ctx.author.id else None
        reply = await self._respond(
            ctx,
            person,
            f"[{ctx.author.display_name}] has asked you to warmly and politely welcome "
            f"{person.display_name}. Give them a genuinely kind greeting.",
            invoker=invoker,
            system_prompt=_GREET_SYSTEM_PROMPT,
            llm_options={"temperature": 0.7},
        )

        # If the professor is already sitting in a voice channel in this
        # server, also read the greeting aloud there. Silently skipped if
        # he's not joined anywhere — text-only is the fallback either way.
        voice_prof = self.bot.get_cog("VoiceProfessor")
        if voice_prof and ctx.guild is not None and reply:
            await voice_prof.speak_text(ctx.guild, reply)

    # ── !smartroast ───────────────────────────────────────────────────────────

    @commands.command(
        name="smartroast",
        help="High-effort roast: pulls maximum memory and runs a reasoning pass first.",
    )
    async def smartroast_cmd(
        self, ctx: commands.Context, target: discord.Member | None = None
    ) -> None:
        lb = self.lb
        if lb and not await lb._ensure_allowed_channel(ctx):
            return
        victim = target or ctx.author
        roast_prompt = (
            _ROAST_PROMPT_UNHINGED if ROAST_INTENSITY == "unhinged" else _ROAST_PROMPT_PG13
        )
        # Chain-of-thought instruction injected before the target line.
        # The reasoning block is stripped by generate_chat before the reply reaches Discord.
        cot_prompt = roast_prompt.replace(
            "CONTEXT\nYou are talking to",
            "REASONING\nBefore you write the roast, think silently inside <reasoning> tags: "
            "what specific facts do you know about this person? Which one hurts the most right now? "
            "How do you phrase it so it lands in one sentence? "
            "Then write only the roast — no reasoning visible in the final output.\n\n"
            "CONTEXT\nYou are talking to",
        )
        await self._respond(
            ctx,
            victim,
            f"[{ctx.author.display_name}] has specifically asked you to address {victim.display_name}. "
            "Take your time. Make it devastating.",
            invoker=ctx.author,
            system_prompt=cot_prompt,
            llm_options={"temperature": 0.95},
        )

    # ── !burn / !burnbook ────────────────────────────────────────────────────

    @commands.command(
        name="burn",
        help="Log a permanent one-liner about someone in the Burn Book.",
    )
    async def burn_cmd(
        self, ctx: commands.Context, target: discord.Member | None = None
    ) -> None:
        lb = self.lb
        if lb and not await lb._ensure_allowed_channel(ctx):
            return
        victim = target or ctx.author
        reply = await self._respond(
            ctx,
            victim,
            f"[{ctx.author.display_name}] wants a permanent Burn Book entry about "
            f"{victim.display_name}. Make it count — this one's forever.",
            invoker=ctx.author,
            system_prompt=_BURN_PROMPT,
            llm_options={"temperature": 0.95},
        )
        if reply:
            await self._burn_book.add_entry(
                victim.id, reply, ctx.author.id, ctx.author.display_name
            )

    @commands.command(
        name="burnbook",
        help="Read someone's page in the Burn Book (or your own).",
    )
    async def burnbook_cmd(
        self, ctx: commands.Context, target: discord.Member | None = None
    ) -> None:
        lb = self.lb
        if lb and not await lb._ensure_allowed_channel(ctx):
            return
        person = target or ctx.author
        entries = self._burn_book.get_entries(person.id)
        if not entries:
            await ctx.send(embed=discord.Embed(
                description=f"{person.display_name}'s page is empty. Clean record — for now.",
                colour=discord.Colour.blurple(),
            ))
            return

        shown = entries[:15]
        lines = [f"• {e['text']}  *(via {e['author_name']})*" for e in shown]
        description = "\n".join(lines)
        if len(entries) > len(shown):
            description += f"\n\n*...and {len(entries) - len(shown)} more.*"

        embed = discord.Embed(
            title=f"📓 Burn Book — {person.display_name}",
            description=description,
            colour=discord.Colour.dark_red(),
        )
        embed.set_footer(text=f"{len(entries)} entr{'y' if len(entries) == 1 else 'ies'} total")
        await ctx.send(embed=embed)

    # ── !forgetme ─────────────────────────────────────────────────────────────

    @commands.command(name="forgetme", help="Wipe all memory Professor Spanks has of you.")
    async def forgetme_cmd(self, ctx: commands.Context) -> None:
        lb = self.lb
        if lb and not await lb._ensure_allowed_channel(ctx):
            return
        await self._memory.delete_all(ctx.author.id)
        embed = discord.Embed(
            description=(
                f"Done. Everything {_BOT_NAME} knew about you is gone. "
                "You get to disappoint me from scratch."
            ),
            colour=discord.Colour.blurple(),
        )
        await ctx.send(embed=embed)

    @commands.command(name="forgetburns", help="Wipe every Burn Book entry logged about you.")
    async def forgetburns_cmd(self, ctx: commands.Context) -> None:
        lb = self.lb
        if lb and not await lb._ensure_allowed_channel(ctx):
            return
        removed = await self._burn_book.clear(ctx.author.id)
        if removed:
            desc = f"Done. {removed} entr{'y' if removed == 1 else 'ies'} erased. Fresh page."
        else:
            desc = "Your page was already empty."
        await ctx.send(embed=discord.Embed(description=desc, colour=discord.Colour.blurple()))

    # ── Admin skill commands ──────────────────────────────────────────────────

    @commands.command(name="teach", help="(Admin) Teach Professor Spanks a new behavior.")
    async def teach_cmd(self, ctx: commands.Context, *, skill: str) -> None:
        lb = self.lb
        if not lb or not lb._is_admin_user(ctx.author.id):
            return
        try:
            await self._memory.teach_skill(skill)
            embed = discord.Embed(
                description=f"Got it. New behavior locked in:\n> {skill}",
                colour=discord.Colour.green(),
            )
        except Exception:
            embed = discord.Embed(
                description="Failed to store that skill. Check the logs.",
                colour=discord.Colour.red(),
            )
        await ctx.send(embed=embed)

    @commands.command(name="teachlist", help="(Admin) List all taught behaviors.")
    async def skills_cmd(self, ctx: commands.Context) -> None:
        lb = self.lb
        if not lb or not lb._is_admin_user(ctx.author.id):
            return
        skills = await self._memory.list_skills()
        if not skills:
            await ctx.send(embed=discord.Embed(
                description="No behaviors taught yet. Use `!teach <behavior>` to add one.",
                colour=discord.Colour.blurple(),
            ))
            return
        lines = [f"`{i+1}.` {text}  *(id: `{sid[:8]}`)*" for i, (sid, text) in enumerate(skills)]
        embed = discord.Embed(
            title=f"{_BOT_NAME} — Active Behaviors ({len(skills)})",
            description="\n".join(lines),
            colour=discord.Colour.blurple(),
        )
        await ctx.send(embed=embed)

    @commands.command(name="forgetskill", help="(Admin) Remove a taught behavior by its ID prefix.")
    async def forgetskill_cmd(self, ctx: commands.Context, skill_id: str) -> None:
        lb = self.lb
        if not lb or not lb._is_admin_user(ctx.author.id):
            return
        skills = await self._memory.list_skills()
        match = next((sid for sid, _ in skills if sid.startswith(skill_id)), None)
        if not match:
            await ctx.send(embed=discord.Embed(
                description=f"No skill found with ID starting `{skill_id}`. Run `!teachlist` to see IDs.",
                colour=discord.Colour.red(),
            ))
            return
        try:
            await self._memory.forget_skill(match)
            embed = discord.Embed(
                description=f"Behavior `{skill_id}` removed.",
                colour=discord.Colour.green(),
            )
        except Exception:
            embed = discord.Embed(
                description="Failed to remove that skill. Check the logs.",
                colour=discord.Colour.red(),
            )
        await ctx.send(embed=embed)

    # ── Core helpers ──────────────────────────────────────────────────────────

    def _resolve_mention_target(
        self, ctx: commands.Context, message: str
    ) -> tuple[discord.Member | discord.User, str]:
        """Return (target, cleaned_message) for a command invocation.

        If the message mentions a non-bot member, that member becomes the
        target and their <@id> token is replaced with their display name so
        the LLM sees readable text. The first mention wins; subsequent ones
        are also humanised but don't change the target.
        If no mention is present, the author is the target unchanged.
        """
        non_bot_mentions = [m for m in ctx.message.mentions if not m.bot]
        if not non_bot_mentions:
            return ctx.author, message

        target = non_bot_mentions[0]
        cleaned = message
        for member in ctx.message.mentions:
            cleaned = cleaned.replace(f"<@{member.id}>", member.display_name)
            cleaned = cleaned.replace(f"<@!{member.id}>", member.display_name)
        return target, cleaned.strip()

    async def _build_reply(
        self,
        target: discord.Member | discord.User,
        user_text: str,
        *,
        system_prompt: str = _AI_SYSTEM_PROMPT,
        llm_options: dict | None = None,
        channel=None,
    ) -> str | None:
        """Build and return the LLM reply for *target*'s message.

        Pure async — no Discord side effects. Callable by a future voice layer
        without touching _respond(). Pass system_prompt to swap personas,
        llm_options to override inference params, and channel to inject recent
        conversation context.
        """
        is_roast = system_prompt in (_ROAST_PROMPT_UNHINGED, _ROAST_PROMPT_PG13, _BURN_PROMPT)
        mem_context = "roast" if is_roast else "chat"
        include_skills = "{skills_block}" in system_prompt

        gather_tasks: list = [
            self._memory.search(target.id, user_text, context=mem_context),
        ]
        if include_skills:
            gather_tasks.append(self._memory.search_skills(user_text))
        if channel is not None:
            bot_id = self.bot.user.id if self.bot.user else 0
            gather_tasks.append(
                AssistantMemory.get_channel_history(channel, bot_id=bot_id)
            )

        results = await asyncio.gather(*gather_tasks)
        idx = 0
        memories = results[idx]; idx += 1
        skills = results[idx] if include_skills else ""; idx += (1 if include_skills else 0)
        channel_history = results[idx] if channel is not None else ""

        # Deduplication: if a memory fact appears verbatim in the channel history, drop it.
        if memories and channel_history:
            filtered_lines = [
                line for line in memories.splitlines()
                if not line.strip() or line.strip() not in channel_history
            ]
            memories = "\n".join(filtered_lines)

        memories_block = memories if memories.strip() else ""
        skills_block = (
            f"\nActive behaviors your admins have taught you:\n{skills}"
            if skills else ""
        )

        fmt: dict = dict(
            bot_name=_BOT_NAME,
            display_name=target.display_name,
            memories_block=memories_block,
        )
        if include_skills:
            fmt["skills_block"] = skills_block

        system = system_prompt.format(**fmt)

        # Append channel history as a standalone system-style block before
        # the per-user session history so the model sees it as context, not
        # as part of the conversation.
        history = self._memory.get_history(target.id)
        system_with_history = (
            system + channel_history if channel_history else system
        )

        chat_messages = (
            [{"role": "system", "content": system_with_history}]
            + history
            + [{"role": "user", "content": f"[{target.display_name}]: {user_text}"}]
        )

        return await generate_chat(chat_messages, options=llm_options)

    async def _respond(
        self,
        source: discord.Message | commands.Context,
        target: discord.Member | discord.User,
        user_text: str,
        *,
        invoker: discord.Member | discord.User | None = None,
        system_prompt: str = _AI_SYSTEM_PROMPT,
        llm_options: dict | None = None,
    ) -> str:
        channel = getattr(source, "channel", source)
        async with channel.typing():
            reply = await self._build_reply(
                target, user_text,
                system_prompt=system_prompt,
                llm_options=llm_options,
                channel=channel,
            )

        if not reply:
            reply = f"{_BOT_NAME} is temporarily unavailable. Check the logs."

        # Update in-session history synchronously so the next message sees it.
        self._memory.append_turn(target.id, user_text, reply)

        # Long-term Mem0 extraction is fire-and-forget.
        # Only the user's message is stored to prevent bot speech from being
        # extracted and surfaced as user facts on future calls.
        self.bot.loop.create_task(self._memory.store(
            target.id,
            [{"role": "user", "content": user_text}],
        ))

        chunks = _split_reply(reply)
        first_embed = discord.Embed(description=chunks[0], colour=discord.Colour.dark_red())
        first_embed.set_author(name=_BOT_NAME)
        if invoker and invoker.id != target.id:
            first_embed.set_footer(text=f"Requested by {invoker.display_name}")

        if hasattr(source, "reply"):
            await source.reply(embed=first_embed)
        else:
            await source.send(embed=first_embed)

        for chunk in chunks[1:]:
            cont_embed = discord.Embed(description=chunk, colour=discord.Colour.dark_red())
            await channel.send(embed=cont_embed)

        return reply


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(Assistant(bot))
