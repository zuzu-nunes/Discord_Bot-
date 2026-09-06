# utils/overwatch_embeds.py
# Embed builder functions for the Overwatch cog.

from __future__ import annotations

import discord

from utils.overwatch_constants import (
    OW_COLOR_PRIMARY, OW_COLOR_INFO, OW_COLOR_META, OW_COLOR_ERROR,
    OW_COLOR_PLAYER,
    ROLE_COLOR, ROLE_EMOJI, DIVISION_EMOJI, DIVISION_DISPLAY,
    stat_bar, winrate_color, format_time_played, country_flag,
)

OW_COLOR_FUN = 0x1ABC9C      # Teal (fun/social commands)
OW_COLOR_COUNTER = 0xE67E22   # Orange (counter-pick)


# ---------------------------------------------------------------------------
# Error embeds
# ---------------------------------------------------------------------------

def error_embed(title: str, description: str) -> discord.Embed:
    return discord.Embed(title=f"Overwatch \u2014 {title}", description=description, colour=OW_COLOR_ERROR)


# ---------------------------------------------------------------------------
# Hero embeds (Phase 1)
# ---------------------------------------------------------------------------

def build_hero_embed(hero: dict) -> discord.Embed:
    """Quick hero card from GET /heroes/{key}."""
    role = hero.get("role", "damage")
    colour = ROLE_COLOR.get(role, OW_COLOR_PRIMARY)
    emoji = ROLE_EMOJI.get(role, "")

    embed = discord.Embed(
        title=f"{emoji} {hero['name']}",
        description=hero.get("description", ""),
        colour=colour,
    )

    # Thumbnail — hero portrait
    portrait = hero.get("portrait")
    if portrait:
        embed.set_thumbnail(url=portrait)

    # HP breakdown
    hp = hero.get("hitpoints")
    if hp:
        parts = []
        if hp.get("health"):
            parts.append(f"Health: **{hp['health']}**")
        if hp.get("armor"):
            parts.append(f"Armor: **{hp['armor']}**")
        if hp.get("shields"):
            parts.append(f"Shields: **{hp['shields']}**")
        hp_str = " \u2022 ".join(parts)
        embed.add_field(name=f"HP \u2014 {hp.get('total', '?')}", value=hp_str, inline=False)

    # Location & Age
    info_parts = []
    if hero.get("location"):
        info_parts.append(f"\U0001f4cd {hero['location']}")
    if hero.get("age"):
        info_parts.append(f"\U0001f382 Age {hero['age']}")
    if hero.get("birthday"):
        info_parts.append(f"\U0001f389 {hero['birthday']}")
    if info_parts:
        embed.add_field(name="Info", value=" \u2022 ".join(info_parts), inline=False)

    # Abilities (compact list)
    abilities = hero.get("abilities", [])
    if abilities:
        lines = []
        for ab in abilities:
            desc = ab.get("description", "")
            # Truncate ability descriptions to keep card compact
            if len(desc) > 100:
                desc = desc[:97] + "..."
            lines.append(f"**{ab['name']}** \u2014 {desc}")
        # Split into fields if too long
        text = "\n".join(lines)
        if len(text) <= 1024:
            embed.add_field(name="Abilities", value=text, inline=False)
        else:
            # Split roughly in half
            mid = len(lines) // 2
            embed.add_field(name="Abilities", value="\n".join(lines[:mid]), inline=False)
            embed.add_field(name="\u200b", value="\n".join(lines[mid:]), inline=False)

    embed.set_footer(text="Data from OverFast API")
    return embed


def build_hero_embed_with_stats(hero: dict, stats_entry: dict | None) -> discord.Embed:
    """Hero card enriched with live pick/win rate data."""
    embed = build_hero_embed(hero)

    if stats_entry:
        pr = stats_entry.get("pickrate", 0)
        wr = stats_entry.get("winrate", 0)
        embed.add_field(
            name="Competitive Stats (PC \u2014 Americas)",
            value=(
                f"**Pick Rate:** {stat_bar(pr)}\n"
                f"**Win Rate:** {stat_bar(wr)}"
            ),
            inline=False,
        )
    return embed


def build_abilities_embed(hero: dict) -> discord.Embed:
    """Deep dive on a hero's ability kit."""
    role = hero.get("role", "damage")
    colour = ROLE_COLOR.get(role, OW_COLOR_PRIMARY)
    emoji = ROLE_EMOJI.get(role, "")

    embed = discord.Embed(
        title=f"{emoji} {hero['name']} \u2014 Abilities",
        colour=colour,
    )
    portrait = hero.get("portrait")
    if portrait:
        embed.set_thumbnail(url=portrait)

    abilities = hero.get("abilities", [])
    for ab in abilities:
        desc = ab.get("description", "No description.")
        # Append video link if available
        video = ab.get("video")
        if video and isinstance(video, dict):
            link = video.get("link", {})
            mp4 = link.get("mp4") if isinstance(link, dict) else None
            if mp4:
                desc += f"\n[Watch Demo]({mp4})"
        # Truncate to field limit
        if len(desc) > 1024:
            desc = desc[:1021] + "..."
        embed.add_field(name=ab["name"], value=desc, inline=False)

    embed.set_footer(text="Data from OverFast API")
    return embed


def build_hero_list_page(heroes: list[dict], page: int, total_pages: int,
                         role_filter: str | None = None) -> discord.Embed:
    """One page of the hero browser."""
    title = "Overwatch Heroes"
    if role_filter:
        emoji = ROLE_EMOJI.get(role_filter, "")
        title += f" \u2014 {emoji} {role_filter.title()}"

    embed = discord.Embed(title=title, colour=OW_COLOR_PRIMARY)

    lines = []
    for h in heroes:
        r_emoji = ROLE_EMOJI.get(h.get("role", ""), "")
        lines.append(f"{r_emoji} **{h['name']}** \u2014 {h.get('role', '?').title()}")
    embed.description = "\n".join(lines)
    embed.set_footer(text=f"Page {page}/{total_pages} \u2022 Data from OverFast API")
    return embed


def build_roles_embed(roles: list[dict]) -> discord.Embed:
    """Display the three OW2 roles."""
    embed = discord.Embed(title="Overwatch Roles", colour=OW_COLOR_PRIMARY)
    for r in roles:
        emoji = ROLE_EMOJI.get(r["key"], "")
        embed.add_field(
            name=f"{emoji} {r['name']}",
            value=r.get("description", "No description."),
            inline=False,
        )
    embed.set_footer(text="Data from OverFast API")
    return embed


# ---------------------------------------------------------------------------
# Meta / stats embeds (Phase 2)
# ---------------------------------------------------------------------------

def build_meta_role_embed(
    role: str,
    stats: list[dict],
    platform: str,
    gamemode: str,
    region: str,
    division: str | None = None,
) -> discord.Embed:
    """Meta snapshot for one role — top heroes by pick rate and win rate."""
    emoji = ROLE_EMOJI.get(role, "")
    colour = ROLE_COLOR.get(role, OW_COLOR_META)

    subtitle_parts = [platform.upper(), gamemode.title(), region.title()]
    if division:
        subtitle_parts.append(DIVISION_DISPLAY.get(division, division.title()))
    subtitle = " \u2022 ".join(subtitle_parts)

    embed = discord.Embed(
        title=f"{emoji} {role.title()} Meta",
        description=subtitle,
        colour=colour,
    )

    # Filter to this role's heroes (the API can pre-filter, but ensure)
    role_stats = [s for s in stats if True]  # stats already filtered by role param

    if not role_stats:
        embed.description += "\n\nNo data available for this role."
        return embed

    # Top 5 by pick rate
    by_pr = sorted(role_stats, key=lambda s: s.get("pickrate", 0), reverse=True)[:5]
    pr_lines = []
    for i, s in enumerate(by_pr, 1):
        name = s.get("hero", "?").replace("-", " ").title()
        pr_lines.append(f"`{i}.` **{name}** \u2014 {stat_bar(s.get('pickrate', 0))}")
    embed.add_field(name="Top Pick Rate", value="\n".join(pr_lines), inline=False)

    # Top 5 by win rate
    by_wr = sorted(role_stats, key=lambda s: s.get("winrate", 0), reverse=True)[:5]
    wr_lines = []
    for i, s in enumerate(by_wr, 1):
        name = s.get("hero", "?").replace("-", " ").title()
        wr = s.get("winrate", 0)
        wr_lines.append(f"`{i}.` **{name}** \u2014 {stat_bar(wr)}")
    embed.add_field(name="Top Win Rate", value="\n".join(wr_lines), inline=False)

    embed.set_footer(text="Data from OverFast API \u2022 Updates hourly")
    return embed


def build_pickrate_embed(stats: list[dict], hero_key: str | None = None) -> discord.Embed:
    """Pick rate display — single hero or top 10."""
    embed = discord.Embed(colour=OW_COLOR_META)

    if hero_key:
        entry = next((s for s in stats if s.get("hero") == hero_key), None)
        if entry:
            name = hero_key.replace("-", " ").title()
            pr = entry.get("pickrate", 0)
            # Find rank
            sorted_stats = sorted(stats, key=lambda s: s.get("pickrate", 0), reverse=True)
            rank = next((i for i, s in enumerate(sorted_stats, 1) if s.get("hero") == hero_key), "?")
            embed.title = f"Pick Rate \u2014 {name}"
            embed.description = (
                f"**{stat_bar(pr, length=15)}**\n\n"
                f"Rank **#{rank}** out of {len(stats)} heroes"
            )
        else:
            embed.title = "Pick Rate"
            embed.description = f"No data found for `{hero_key}`."
    else:
        embed.title = "Top 10 Most Picked Heroes"
        by_pr = sorted(stats, key=lambda s: s.get("pickrate", 0), reverse=True)[:10]
        lines = []
        for i, s in enumerate(by_pr, 1):
            name = s.get("hero", "?").replace("-", " ").title()
            role = ""  # Would need a lookup; keep simple for now
            lines.append(f"`{i:>2}.` **{name}** \u2014 {stat_bar(s.get('pickrate', 0))}")
        embed.description = "\n".join(lines)

    embed.set_footer(text="PC Competitive \u2022 Americas \u2022 Data from OverFast API")
    return embed


def build_winrate_embed(stats: list[dict], hero_key: str | None = None) -> discord.Embed:
    """Win rate display — single hero or top 10."""
    embed = discord.Embed(colour=OW_COLOR_META)

    if hero_key:
        entry = next((s for s in stats if s.get("hero") == hero_key), None)
        if entry:
            name = hero_key.replace("-", " ").title()
            wr = entry.get("winrate", 0)
            sorted_stats = sorted(stats, key=lambda s: s.get("winrate", 0), reverse=True)
            rank = next((i for i, s in enumerate(sorted_stats, 1) if s.get("hero") == hero_key), "?")
            embed.title = f"Win Rate \u2014 {name}"
            embed.colour = winrate_color(wr)
            embed.description = (
                f"**{stat_bar(wr, length=15)}**\n\n"
                f"Rank **#{rank}** out of {len(stats)} heroes"
            )
        else:
            embed.title = "Win Rate"
            embed.description = f"No data found for `{hero_key}`."
    else:
        embed.title = "Top 10 Highest Win Rate Heroes"
        by_wr = sorted(stats, key=lambda s: s.get("winrate", 0), reverse=True)[:10]
        lines = []
        for i, s in enumerate(by_wr, 1):
            name = s.get("hero", "?").replace("-", " ").title()
            wr = s.get("winrate", 0)
            lines.append(f"`{i:>2}.` **{name}** \u2014 {stat_bar(wr)}")
        embed.description = "\n".join(lines)

    embed.set_footer(text="PC Competitive \u2022 Americas \u2022 Data from OverFast API")
    return embed


def build_compare_embed(
    hero1: dict, hero2: dict,
    stats1: dict | None, stats2: dict | None,
) -> discord.Embed:
    """Side-by-side hero comparison."""
    embed = discord.Embed(
        title=f"{hero1['name']}  vs  {hero2['name']}",
        colour=OW_COLOR_PRIMARY,
    )

    # Role & HP
    r1, r2 = hero1.get("role", "?"), hero2.get("role", "?")
    hp1 = hero1.get("hitpoints", {}).get("total", "?")
    hp2 = hero2.get("hitpoints", {}).get("total", "?")

    embed.add_field(
        name=f"{ROLE_EMOJI.get(r1, '')} {hero1['name']}",
        value=(
            f"**Role:** {r1.title()}\n"
            f"**HP:** {hp1}"
        ),
        inline=True,
    )
    embed.add_field(
        name=f"{ROLE_EMOJI.get(r2, '')} {hero2['name']}",
        value=(
            f"**Role:** {r2.title()}\n"
            f"**HP:** {hp2}"
        ),
        inline=True,
    )

    # Stats comparison
    if stats1 or stats2:
        pr1 = stats1.get("pickrate", 0) if stats1 else 0
        pr2 = stats2.get("pickrate", 0) if stats2 else 0
        wr1 = stats1.get("winrate", 0) if stats1 else 0
        wr2 = stats2.get("winrate", 0) if stats2 else 0

        embed.add_field(name="\u200b", value="\u200b", inline=False)  # spacer

        embed.add_field(
            name="Pick Rate",
            value=f"**{hero1['name']}:** {pr1:.1f}%\n**{hero2['name']}:** {pr2:.1f}%",
            inline=True,
        )
        embed.add_field(
            name="Win Rate",
            value=f"**{hero1['name']}:** {wr1:.1f}%\n**{hero2['name']}:** {wr2:.1f}%",
            inline=True,
        )

        # Verdict
        if wr1 > wr2 + 2:
            verdict = f"**{hero1['name']}** has the statistical edge this meta."
        elif wr2 > wr1 + 2:
            verdict = f"**{hero2['name']}** has the statistical edge this meta."
        else:
            verdict = "These heroes are statistically close this meta."
        embed.add_field(name="Verdict", value=verdict, inline=False)

    # Abilities summary
    abs1 = [a["name"] for a in hero1.get("abilities", [])]
    abs2 = [a["name"] for a in hero2.get("abilities", [])]
    if abs1:
        embed.add_field(
            name=f"{hero1['name']} Abilities",
            value=", ".join(abs1),
            inline=True,
        )
    if abs2:
        embed.add_field(
            name=f"{hero2['name']} Abilities",
            value=", ".join(abs2),
            inline=True,
        )

    embed.set_footer(text="Data from OverFast API")
    return embed


# ---------------------------------------------------------------------------
# Game mode & map embeds (Phase 3 — stubs for now, built in Phase 1 skeleton)
# ---------------------------------------------------------------------------

def build_gamemodes_page(modes: list[dict], page: int, total_pages: int) -> discord.Embed:
    """One page of the game mode browser."""
    embed = discord.Embed(title="Overwatch Game Modes", colour=OW_COLOR_INFO)
    for m in modes:
        desc = m.get("description", "No description.")
        if len(desc) > 200:
            desc = desc[:197] + "..."
        embed.add_field(name=m["name"], value=desc, inline=False)
    # Use screenshot of the first mode on this page as embed image
    if modes and modes[0].get("screenshot"):
        embed.set_image(url=modes[0]["screenshot"])
    embed.set_footer(text=f"Page {page}/{total_pages} \u2022 Data from OverFast API")
    return embed


def build_map_embed(map_data: dict) -> discord.Embed:
    """Detailed single map information."""
    flag = country_flag(map_data.get("country_code"))
    title = f"{flag} {map_data['name']}" if flag else map_data["name"]
    embed = discord.Embed(title=title, colour=OW_COLOR_INFO)

    if map_data.get("location"):
        embed.add_field(name="Location", value=map_data["location"], inline=True)

    gamemodes = map_data.get("gamemodes", [])
    if gamemodes:
        mode_str = ", ".join(gm.replace("-", " ").title() for gm in gamemodes)
        embed.add_field(name="Game Modes", value=mode_str, inline=True)

    if map_data.get("screenshot"):
        embed.set_image(url=map_data["screenshot"])

    embed.set_footer(text="Data from OverFast API")
    return embed


def build_map_list_page(maps: list[dict], page: int, total_pages: int,
                        mode_filter: str | None = None) -> discord.Embed:
    """One page of the map browser."""
    title = "Overwatch Maps"
    if mode_filter:
        title += f" \u2014 {mode_filter.replace('-', ' ').title()}"

    embed = discord.Embed(title=title, colour=OW_COLOR_INFO)
    lines = []
    for m in maps:
        flag = country_flag(m.get("country_code"))
        modes = ", ".join(gm.replace("-", " ").title() for gm in m.get("gamemodes", []))
        loc = m.get("location", "Unknown")
        lines.append(f"{flag} **{m['name']}** \u2014 {loc} ({modes})")
    embed.description = "\n".join(lines)
    embed.set_footer(text=f"Page {page}/{total_pages} \u2022 Data from OverFast API")
    return embed


# ---------------------------------------------------------------------------
# Player embeds (Phase 4 — stubs)
# ---------------------------------------------------------------------------

def build_player_profile_embed(summary: dict) -> discord.Embed:
    """Player profile card with ranks."""
    name = summary.get("username", "Unknown")
    embed = discord.Embed(title=f"Overwatch Profile \u2014 {name}", colour=OW_COLOR_PLAYER)

    avatar = summary.get("avatar")
    if avatar:
        embed.set_thumbnail(url=avatar)

    namecard = summary.get("namecard")
    if namecard:
        embed.set_image(url=namecard)

    if summary.get("title"):
        embed.description = f"*{summary['title']}*"

    # Endorsement
    endorsement = summary.get("endorsement")
    if endorsement:
        embed.add_field(
            name="Endorsement",
            value=f"Level **{endorsement.get('level', '?')}**",
            inline=True,
        )

    # Competitive ranks
    comp = summary.get("competitive")
    if comp:
        for plat_key in ("pc", "console"):
            plat_data = comp.get(plat_key)
            if not plat_data:
                continue
            season = plat_data.get("season", "?")
            rank_lines = []
            for role_key in ("tank", "damage", "support", "open"):
                role_data = plat_data.get(role_key)
                if not role_data:
                    continue
                div = role_data.get("division", "?")
                tier = role_data.get("tier", "?")
                d_emoji = DIVISION_EMOJI.get(div, "")
                d_name = DIVISION_DISPLAY.get(div, div.title() if isinstance(div, str) else "?")
                role_emoji = ROLE_EMOJI.get(role_key, "")
                rank_lines.append(f"{role_emoji} **{role_key.title()}:** {d_emoji} {d_name} {tier}")
            if rank_lines:
                embed.add_field(
                    name=f"Competitive ({plat_key.upper()}) \u2014 Season {season}",
                    value="\n".join(rank_lines),
                    inline=False,
                )

    if not comp:
        embed.add_field(name="Competitive", value="No competitive data available.", inline=False)

    embed.set_footer(text="Data from OverFast API")
    return embed


def build_player_stats_embed(
    username: str, stats: dict, gamemode: str = "competitive"
) -> discord.Embed:
    """Player stats summary (general + per-role)."""
    embed = discord.Embed(
        title=f"Stats \u2014 {username} ({gamemode.title()})",
        colour=OW_COLOR_PLAYER,
    )

    general = stats.get("general")
    if general:
        played = general.get("games_played", 0)
        won = general.get("games_won", 0)
        lost = general.get("games_lost", 0)
        wr = general.get("winrate", 0)
        kda = general.get("kda", 0)
        time_s = general.get("time_played", 0)
        embed.add_field(
            name="Overall",
            value=(
                f"**Games:** {played} ({won}W / {lost}L)\n"
                f"**Win Rate:** {wr:.1f}%\n"
                f"**KDA:** {kda:.2f}\n"
                f"**Time Played:** {format_time_played(time_s)}"
            ),
            inline=False,
        )

    # Per-role breakdown
    roles = stats.get("roles")
    if roles and isinstance(roles, dict):
        for role_key in ("tank", "damage", "support"):
            rd = roles.get(role_key)
            if not rd:
                continue
            emoji = ROLE_EMOJI.get(role_key, "")
            played = rd.get("games_played", 0)
            wr = rd.get("winrate", 0)
            kda = rd.get("kda", 0)
            time_s = rd.get("time_played", 0)
            embed.add_field(
                name=f"{emoji} {role_key.title()}",
                value=(
                    f"Games: {played} \u2022 WR: {wr:.1f}%\n"
                    f"KDA: {kda:.2f} \u2022 {format_time_played(time_s)}"
                ),
                inline=True,
            )

    # Top heroes by time played
    heroes = stats.get("heroes")
    if heroes and isinstance(heroes, dict):
        hero_list = []
        for hk, hd in heroes.items():
            if isinstance(hd, dict) and hd.get("time_played", 0) > 0:
                hero_list.append((hk, hd))
        hero_list.sort(key=lambda x: x[1].get("time_played", 0), reverse=True)
        top3 = hero_list[:3]
        if top3:
            lines = []
            for hk, hd in top3:
                name = hk.replace("-", " ").title()
                wr = hd.get("winrate", 0)
                tp = format_time_played(hd.get("time_played", 0))
                lines.append(f"**{name}** \u2014 {tp}, {wr:.1f}% WR")
            embed.add_field(
                name="Most Played Heroes",
                value="\n".join(lines),
                inline=False,
            )

    if not general and not roles:
        embed.description = (
            "This player's career profile is set to **private**.\n"
            "They can change this in their Overwatch settings."
        )

    embed.set_footer(text="Data from OverFast API")
    return embed


def build_player_hero_career_embed(
    username: str, hero_key: str, career: dict, gamemode: str = "competitive"
) -> discord.Embed:
    """Per-hero career stats for a player."""
    hero_name = hero_key.replace("-", " ").title()
    embed = discord.Embed(
        title=f"{hero_name} Stats \u2014 {username} ({gamemode.title()})",
        colour=OW_COLOR_PLAYER,
    )

    hero_data = career.get(hero_key) or career.get("all-heroes")
    if not hero_data:
        embed.description = f"No {gamemode} data found for **{hero_name}**."
        embed.set_footer(text="Data from OverFast API")
        return embed

    # Combat stats
    combat = hero_data.get("combat", {})
    if combat:
        lines = []
        for key, label in [
            ("eliminations", "Eliminations"), ("deaths", "Deaths"),
            ("damage_done", "Damage"), ("healing_done", "Healing"),
            ("final_blows", "Final Blows"), ("solo_kills", "Solo Kills"),
        ]:
            val = combat.get(key)
            if val is not None:
                lines.append(f"**{label}:** {val:,}")
        if lines:
            embed.add_field(name="Combat", value="\n".join(lines), inline=True)

    # Best stats
    best = hero_data.get("best", {})
    if best:
        lines = []
        for key, label in [
            ("eliminations_most_in_game", "Most Elims"), ("damage_done_most_in_game", "Most Damage"),
            ("healing_done_most_in_game", "Most Healing"), ("kill_streak_best", "Best Streak"),
            ("final_blows_most_in_game", "Most Final Blows"),
        ]:
            val = best.get(key)
            if val is not None:
                lines.append(f"**{label}:** {val:,}")
        if lines:
            embed.add_field(name="Personal Best", value="\n".join(lines), inline=True)

    # Average stats (per 10 min)
    average = hero_data.get("average", {})
    if average:
        lines = []
        for key, label in [
            ("eliminations_avg_per_10_min", "Elims/10m"), ("deaths_avg_per_10_min", "Deaths/10m"),
            ("damage_done_avg_per_10_min", "Damage/10m"), ("healing_done_avg_per_10_min", "Healing/10m"),
        ]:
            val = average.get(key)
            if val is not None:
                lines.append(f"**{label}:** {val:,.1f}" if isinstance(val, float) else f"**{label}:** {val:,}")
        if lines:
            embed.add_field(name="Per 10 Minutes", value="\n".join(lines), inline=True)

    # Game stats
    game = hero_data.get("game", {})
    if game:
        played = game.get("games_played", 0)
        won = game.get("games_won", 0)
        lost = game.get("games_lost", 0)
        time_s = game.get("time_played", 0)
        wr = (won / played * 100) if played > 0 else 0
        embed.add_field(
            name="Games",
            value=(
                f"**Played:** {played} ({won}W / {lost}L)\n"
                f"**Win Rate:** {wr:.1f}%\n"
                f"**Time:** {format_time_played(time_s)}"
            ),
            inline=True,
        )

    # Hero-specific stats
    hero_specific = hero_data.get("hero_specific", {})
    if hero_specific:
        lines = []
        for key, val in list(hero_specific.items())[:8]:
            label = key.replace("_", " ").title()
            if isinstance(val, float):
                lines.append(f"**{label}:** {val:,.1f}")
            elif isinstance(val, int):
                lines.append(f"**{label}:** {val:,}")
            else:
                lines.append(f"**{label}:** {val}")
        if lines:
            embed.add_field(name="Hero-Specific", value="\n".join(lines), inline=True)

    embed.set_footer(text="Data from OverFast API")
    return embed


def build_player_top_heroes_page(
    username: str, heroes: list[tuple[str, dict]], page: int, total_pages: int,
    gamemode: str = "competitive",
) -> discord.Embed:
    """One page of a player's top heroes by playtime."""
    embed = discord.Embed(
        title=f"Top Heroes \u2014 {username} ({gamemode.title()})",
        colour=OW_COLOR_PLAYER,
    )
    lines = []
    start = (page - 1) * 10
    for i, (hk, hd) in enumerate(heroes, start + 1):
        name = hk.replace("-", " ").title()
        tp = format_time_played(hd.get("time_played", 0))
        wr = hd.get("winrate", 0)
        played = hd.get("games_played", 0)
        kda = hd.get("kda", 0)
        lines.append(f"`{i:>2}.` **{name}** \u2014 {tp} \u2022 {played}G \u2022 {wr:.1f}% WR \u2022 {kda:.1f} KDA")
    embed.description = "\n".join(lines) if lines else "No hero data available."
    embed.set_footer(text=f"Page {page}/{total_pages} \u2022 Data from OverFast API")
    return embed


# ---------------------------------------------------------------------------
# Counter-pick embeds (Phase 5)
# ---------------------------------------------------------------------------

def build_counter_embed(
    hero_key: str,
    counter_data: dict,
    stats_entry: dict | None = None,
) -> discord.Embed:
    """Counter-pick display for a hero."""
    hero_name = hero_key.replace("-", " ").title()
    role = counter_data.get("role", "damage")
    colour = ROLE_COLOR.get(role, OW_COLOR_COUNTER)
    emoji = ROLE_EMOJI.get(role, "")

    embed = discord.Embed(
        title=f"{emoji} {hero_name} \u2014 Counter Intelligence",
        colour=colour,
    )

    if stats_entry:
        pr = stats_entry.get("pickrate", 0)
        wr = stats_entry.get("winrate", 0)
        embed.description = f"**Pick Rate:** {pr:.1f}% \u2022 **Win Rate:** {wr:.1f}%"

    # Countered by
    countered_by = counter_data.get("countered_by", {})
    hard = countered_by.get("hard", [])
    soft = countered_by.get("soft", [])
    if hard or soft:
        lines = []
        for entry in hard:
            name = entry["hero"].replace("-", " ").title()
            lines.append(f"\U0001f534 **{name}** \u2014 {entry['reason']}")
        for entry in soft:
            name = entry["hero"].replace("-", " ").title()
            lines.append(f"\U0001f7e0 **{name}** \u2014 {entry['reason']}")
        text = "\n".join(lines)
        if len(text) > 1024:
            text = text[:1021] + "..."
        embed.add_field(name="Countered By", value=text, inline=False)

    # Counters
    counters = counter_data.get("counters", {})
    hard_c = counters.get("hard", [])
    soft_c = counters.get("soft", [])
    if hard_c or soft_c:
        lines = []
        for entry in hard_c:
            name = entry["hero"].replace("-", " ").title()
            lines.append(f"\U0001f7e2 **{name}** \u2014 {entry['reason']}")
        for entry in soft_c:
            name = entry["hero"].replace("-", " ").title()
            lines.append(f"\U0001f7e1 **{name}** \u2014 {entry['reason']}")
        text = "\n".join(lines)
        if len(text) > 1024:
            text = text[:1021] + "..."
        embed.add_field(name="Strong Against", value=text, inline=False)

    # Synergies
    synergies = counter_data.get("synergies", [])
    if synergies:
        lines = []
        for entry in synergies:
            name = entry["hero"].replace("-", " ").title()
            lines.append(f"\U0001f91d **{name}** \u2014 {entry['reason']}")
        text = "\n".join(lines)
        if len(text) > 1024:
            text = text[:1021] + "..."
        embed.add_field(name="Synergies", value=text, inline=False)

    embed.set_footer(text="Community-sourced data \u2022 Use !owmeta for live stats")
    return embed


def build_swap_embed(
    hero_key: str,
    counter_data: dict,
    stats: list[dict] | None = None,
) -> discord.Embed:
    """Quick 'who should I swap to' recommendation."""
    hero_name = hero_key.replace("-", " ").title()

    embed = discord.Embed(
        title=f"Struggling against {hero_name}? Try these swaps:",
        colour=OW_COLOR_COUNTER,
    )

    countered_by = counter_data.get("countered_by", {})
    hard = countered_by.get("hard", [])
    soft = countered_by.get("soft", [])
    picks = (hard + soft)[:5]

    if not picks:
        embed.description = f"No counter data available for **{hero_name}** yet."
        return embed

    # Build stats lookup
    stats_map = {}
    if stats:
        stats_map = {s["hero"]: s for s in stats}

    lines = []
    for i, entry in enumerate(picks, 1):
        hk = entry["hero"]
        name = hk.replace("-", " ").title()
        reason = entry["reason"]
        s = stats_map.get(hk)
        wr_str = f" \u2022 {s['winrate']:.1f}% WR" if s else ""
        severity = "\U0001f534" if entry in hard else "\U0001f7e0"
        lines.append(f"{severity} `{i}.` **{name}**{wr_str}\n\u2003{reason}")

    embed.description = "\n".join(lines)
    embed.set_footer(text="Use !herodetails <name> for full info \u2022 Community data + live stats")
    return embed


# ---------------------------------------------------------------------------
# Fun / social embeds (Phase 6)
# ---------------------------------------------------------------------------

def build_random_hero_embed(hero: dict, stats_entry: dict | None = None) -> discord.Embed:
    """Random hero picker result."""
    role = hero.get("role", "damage")
    colour = ROLE_COLOR.get(role, OW_COLOR_FUN)
    emoji = ROLE_EMOJI.get(role, "")

    embed = discord.Embed(
        title=f"\U0001f3b2 Your Mission: Play {hero['name']}!",
        description=f"{emoji} **{role.title()}** \u2014 {hero.get('description', '')}",
        colour=colour,
    )

    portrait = hero.get("portrait")
    if portrait:
        embed.set_thumbnail(url=portrait)

    if stats_entry:
        wr = stats_entry.get("winrate", 0)
        pr = stats_entry.get("pickrate", 0)
        if wr >= 52:
            note = "Strong pick right now \u2014 go get 'em!"
        elif wr >= 48:
            note = "Balanced pick \u2014 skill makes the difference."
        else:
            note = "Underdog pick \u2014 prove the meta wrong!"
        embed.add_field(
            name="Current Meta",
            value=f"Win Rate: **{wr:.1f}%** \u2022 Pick Rate: **{pr:.1f}%**\n*{note}*",
            inline=False,
        )

    embed.set_footer(text="Data from OverFast API")
    return embed


def build_rotation_embed(
    tank_stats: list[dict],
    damage_stats: list[dict],
    support_stats: list[dict],
) -> discord.Embed:
    """Daily meta digest — top pick, top WR, and sleeper per role."""
    embed = discord.Embed(
        title="\U0001f4c5 Overwatch Daily Digest",
        description="Today's meta highlights across all roles",
        colour=OW_COLOR_META,
    )

    for role_name, role_stats in [("Tank", tank_stats), ("Damage", damage_stats), ("Support", support_stats)]:
        if not role_stats:
            continue
        emoji = ROLE_EMOJI.get(role_name.lower(), "")
        by_pr = sorted(role_stats, key=lambda s: s.get("pickrate", 0), reverse=True)
        by_wr = sorted(role_stats, key=lambda s: s.get("winrate", 0), reverse=True)

        most_picked = by_pr[0] if by_pr else None
        highest_wr = by_wr[0] if by_wr else None

        # Sleeper: high WR but low pick rate (top 30% WR, bottom 50% PR)
        sleeper = None
        if len(role_stats) >= 4:
            wr_threshold = by_wr[len(by_wr) // 3].get("winrate", 50) if len(by_wr) > 3 else 50
            pr_median = by_pr[len(by_pr) // 2].get("pickrate", 5) if by_pr else 5
            candidates = [s for s in role_stats
                          if s.get("winrate", 0) >= wr_threshold and s.get("pickrate", 0) < pr_median]
            if candidates:
                sleeper = max(candidates, key=lambda s: s.get("winrate", 0))

        lines = []
        if most_picked:
            name = most_picked["hero"].replace("-", " ").title()
            lines.append(f"\U0001f525 **Most Picked:** {name} ({most_picked.get('pickrate', 0):.1f}% PR)")
        if highest_wr:
            name = highest_wr["hero"].replace("-", " ").title()
            lines.append(f"\U0001f3c6 **Highest WR:** {name} ({highest_wr.get('winrate', 0):.1f}%)")
        if sleeper:
            name = sleeper["hero"].replace("-", " ").title()
            lines.append(
                f"\U0001f4a4 **Sleeper Pick:** {name} "
                f"({sleeper.get('winrate', 0):.1f}% WR, only {sleeper.get('pickrate', 0):.1f}% PR)"
            )

        if lines:
            embed.add_field(name=f"{emoji} {role_name}", value="\n".join(lines), inline=False)

    embed.set_footer(text="PC Competitive \u2022 Americas \u2022 Data from OverFast API \u2022 Updates hourly")
    return embed
