"""utils/quest_generator.py — Static procedural quest generator.

Generates CYOA quest dicts compatible with QuestView. No LLM, no network calls.
Public API: generate_quest(quest_id, theme_key=None, template_id=None, rng=None) -> dict
"""
import random as _rng_module
from typing import Optional

# ---------------------------------------------------------------------------
# 8 THEMES
# ---------------------------------------------------------------------------
THEMES: dict[str, dict] = {
    "dungeon": {
        "settings": ["crumbling crypt", "torch-lit dungeon", "cursed vault", "stone labyrinth", "undead catacomb"],
        "adjectives": ["rotting", "skeletal", "cursed", "decrepit", "malevolent"],
        "enemies": ["undead knight", "dungeon warden", "bone golem", "lich's thrall", "shadow wraith"],
        "items": ["cursed_amulet", "dungeon_key", "bone_talisman", "vault_seal", "crypt_gem"],
        "npcs": ["a trapped adventurer", "a mad hermit", "the dungeon warden's ghost", "a spirit bound to stone"],
        "title_prefixes": ["Depths of the", "Secrets of the", "Beneath the", "The Curse of the"],
    },
    "forest": {
        "settings": ["ancient forest", "enchanted glade", "overgrown ruins", "spirit wood", "tangled thicket"],
        "adjectives": ["ancient", "feral", "enchanted", "overgrown", "haunted"],
        "enemies": ["forest troll", "pack of dire wolves", "corrupted dryad", "feral hunter", "giant spider"],
        "items": ["druidic_staff", "forest_gem", "wolf_fang", "enchanted_bark", "spirit_seed"],
        "npcs": ["a wandering druid", "a lost child", "the forest elder", "a cursed ranger"],
        "title_prefixes": ["Into the", "Shadows of the", "The Heart of the", "Lost in the"],
    },
    "city": {
        "settings": ["market district", "noble quarter", "thieves' den", "harbor docks", "underground network"],
        "adjectives": ["corrupt", "decadent", "bustling", "shadowy", "treacherous"],
        "enemies": ["city guard captain", "crime lord's enforcer", "rogue assassin", "corrupt official", "hired thug"],
        "items": ["stolen_ledger", "city_seal", "informant_note", "forged_papers", "guild_token"],
        "npcs": ["a desperate merchant", "a crooked inspector", "the guild master", "a palace informant"],
        "title_prefixes": ["Streets of the", "Conspiracy in the", "Shadow of the", "The Crime of"],
    },
    "tavern": {
        "settings": ["rowdy tavern", "underground gambling den", "seedy inn", "fighting pit", "old alehouse"],
        "adjectives": ["drunken", "boisterous", "shifty", "notorious", "dangerous"],
        "enemies": ["bar brawler", "table of mercenaries", "pit champion", "drunken noble", "bounty hunter"],
        "items": ["lucky_dice", "tavern_deed", "champions_belt", "old_debt_note", "fighting_ring"],
        "npcs": ["the innkeeper", "a desperate debtor", "the pit champion", "a shady gambler"],
        "title_prefixes": ["Brawl at the", "The Gamble of the", "Trouble at the", "Last Drink at the"],
    },
    "sea": {
        "settings": ["sea caves", "pirate ship deck", "sunken galleon", "stormy harbor", "hidden island cove"],
        "adjectives": ["barnacled", "storm-battered", "treacherous", "cursed", "maelstrom-touched"],
        "enemies": ["sea pirate captain", "kraken tendril", "undead sailor", "sea witch", "rival privateer"],
        "items": ["nautical_compass", "pirates_map", "sea_pearl", "ghost_anchor", "sunken_chest"],
        "npcs": ["a shipwrecked sailor", "the harbor master", "the pirate queen", "a ghost navigator"],
        "title_prefixes": ["Depths Below the", "Plunder of the", "Curse of the", "The Hunt for the"],
    },
    "mountain": {
        "settings": ["frozen mountain pass", "dragon's peak", "dwarf fortress ruins", "volcanic lair", "storm-swept summit"],
        "adjectives": ["frozen", "volcanic", "ancient", "treacherous", "colossal"],
        "enemies": ["frost giant", "mountain drake", "stone golem", "avalanche spirit", "roc eagle"],
        "items": ["dragon_scale", "mountain_crystal", "storm_rune", "golem_core", "summit_gem"],
        "npcs": ["a stranded climber", "a dwarven survivor", "the mountain's spirit", "a fire-scarred scout"],
        "title_prefixes": ["Summit of the", "Ascent of", "Fire and Ice of the", "The Dragon of"],
    },
    "wasteland": {
        "settings": ["blasted wasteland", "ruined settlement", "cursed battlefield", "toxic marshland", "abandoned outpost"],
        "adjectives": ["blighted", "wretched", "cursed", "war-torn", "forsaken"],
        "enemies": ["mutant scavenger", "warlord's raider", "plague wraith", "battle golem", "carrion beast"],
        "items": ["war_relic", "scavenger_map", "blighted_shard", "raider_trophy", "broken_seal"],
        "npcs": ["a survivor in hiding", "the warlord's defector", "a wandering shaman", "a desperate refugee"],
        "title_prefixes": ["Ruin of the", "The Blighted", "Scars of the", "Survivors of the"],
    },
    "castle": {
        "settings": ["grand castle", "siege-torn fortress", "haunted keep", "royal palace", "crumbling citadel"],
        "adjectives": ["imposing", "haunted", "war-scarred", "regal", "treacherous"],
        "enemies": ["castle knight", "court wizard", "haunted armor", "siege commander", "traitorous noble"],
        "items": ["royal_signet", "castle_key", "noble_jewel", "battle_standard", "court_record"],
        "npcs": ["a captured knight", "the lord's heir", "a palace ghost", "a treasonous advisor"],
        "title_prefixes": ["Siege of the", "Secrets of the", "The Crown of the", "Fall of the"],
    },
}

THEME_KEYS: list[str] = list(THEMES.keys())

# ---------------------------------------------------------------------------
# 10 PLOT TEMPLATES
# Each node_spec:
#   "text": str — {setting}, {enemy}, {adjective}, {npc}, {item}, {title_prefix} slots
#   "choices": list — each has label, next_node, optional req_stat/req_val
#   "xp_range": [lo, hi] — terminal nodes only (gold reward in Bucks)
#   "item_reward_pool": bool — True = award a theme item, False = None
# ---------------------------------------------------------------------------
_TEMPLATES: list[dict] = [
    # 1. combat_or_stealth
    {
        "id": "combat_or_stealth",
        "title_template": "{title_prefix} {adjective} {setting}",
        "nodes": {
            "start": {
                "text": "You arrive at the {adjective} {setting}, where a {enemy} stands between you and your prize. The air reeks of danger.",
                "choices": [
                    {"label": "⚔️ Attack head-on", "next_node": "fight_path", "req_stat": "strength", "req_val": 7},
                    {"label": "🌑 Sneak past in the shadows", "next_node": "sneak_path", "req_stat": "agility", "req_val": 7},
                    {"label": "🚪 Look for another way around", "next_node": "alternate_path"},
                ],
            },
            "fight_path": {
                "text": "You charge the {enemy} with everything you have. The battle is brutal and short.",
                "choices": [
                    {"label": "🗡️ Press your advantage", "next_node": "combat_victory"},
                    {"label": "🛡️ Fight defensively", "next_node": "combat_draw"},
                ],
            },
            "sneak_path": {
                "text": "You melt into the shadows of the {setting}, moving like a whisper past the {enemy}.",
                "choices": [
                    {"label": "🔑 Grab the prize and leave fast", "next_node": "sneak_victory"},
                    {"label": "🕵️ Look around for more treasure", "next_node": "sneak_greed"},
                ],
            },
            "alternate_path": {
                "text": "{npc} appears from a side passage, offering to help — for a price.",
                "choices": [
                    {"label": "🤝 Accept their help", "next_node": "npc_help"},
                    {"label": "❌ Refuse and go alone", "next_node": "combat_draw"},
                ],
            },
            "combat_victory": {
                "text": "The {enemy} crashes to the floor. You claim the {item} as your prize and walk away victorious.",
                "choices": [], "xp_range": [700, 900], "item_reward_pool": True,
            },
            "combat_draw": {
                "text": "You fight valiantly but are forced back. You escape with your life — and nothing else.",
                "choices": [], "xp_range": [-250, -150], "item_reward_pool": False,
            },
            "sneak_victory": {
                "text": "You slip away with the {item}. The {enemy} never saw you. Smart and clean.",
                "choices": [], "xp_range": [600, 800], "item_reward_pool": True,
            },
            "sneak_greed": {
                "text": "Your greed betrays you. The {enemy} hears a noise and raises the alarm — you barely escape empty-handed.",
                "choices": [], "xp_range": [-300, -200], "item_reward_pool": False,
            },
            "npc_help": {
                "text": "{npc} distracts the {enemy} while you slip through. You owe them a favor, but you made it.",
                "choices": [], "xp_range": [500, 700], "item_reward_pool": False,
            },
        },
    },
    # 2. monster_hunt
    {
        "id": "monster_hunt",
        "title_template": "Hunt: the {adjective} {enemy}",
        "nodes": {
            "start": {
                "text": "The {adjective} {enemy} has been terrorizing the {setting}. You've been hired to end it — or die trying.",
                "choices": [
                    {"label": "🔍 Track its movements first", "next_node": "track_path", "req_stat": "intelligence", "req_val": 7},
                    {"label": "⚔️ Charge straight to its lair", "next_node": "direct_assault"},
                    {"label": "🪤 Lure it into a trap", "next_node": "trap_path"},
                ],
            },
            "track_path": {
                "text": "You study the tracks and patterns of the {enemy}. You know exactly where it will be.",
                "choices": [
                    {"label": "🗡️ Strike from ambush", "next_node": "ambush_kill"},
                    {"label": "🤝 Try to communicate with it", "next_node": "peaceful_end", "req_stat": "intelligence", "req_val": 10},
                ],
            },
            "direct_assault": {
                "text": "You burst into the lair. The {enemy} is massive and ready. This will hurt.",
                "choices": [
                    {"label": "🛡️ Stand your ground", "next_node": "brutal_victory", "req_stat": "strength", "req_val": 8},
                    {"label": "🏃 Retreat and regroup", "next_node": "retreat_end"},
                ],
            },
            "trap_path": {
                "text": "You spend hours setting a snare near the {setting}. Now — wait.",
                "choices": [
                    {"label": "⏳ Wait patiently", "next_node": "trap_success"},
                    {"label": "💨 Spook it toward the trap", "next_node": "trap_backfire"},
                ],
            },
            "ambush_kill": {
                "text": "Your strike finds the {enemy} before it sees you. You claim the {item} as your trophy.",
                "choices": [], "xp_range": [750, 950], "item_reward_pool": True,
            },
            "peaceful_end": {
                "text": "You speak to the {enemy} calmly. It was fleeing hunters, not attacking. You both part ways and keep the {item} as proof.",
                "choices": [], "xp_range": [600, 800], "item_reward_pool": True,
            },
            "brutal_victory": {
                "text": "Battered and bleeding, you drive the {enemy} back. It retreats to the deep {setting}, never to return.",
                "choices": [], "xp_range": [650, 850], "item_reward_pool": True,
            },
            "retreat_end": {
                "text": "The {enemy} drives you from its lair. You escape with your life but the contract goes unfulfilled.",
                "choices": [], "xp_range": [-300, -200], "item_reward_pool": False,
            },
            "trap_success": {
                "text": "The {enemy} blunders into your trap. Pinned and helpless, you collect your bounty and the {item}.",
                "choices": [], "xp_range": [700, 900], "item_reward_pool": True,
            },
            "trap_backfire": {
                "text": "The noise spooks the {enemy} — it charges straight through your trap and sends you flying.",
                "choices": [], "xp_range": [-350, -200], "item_reward_pool": False,
            },
        },
    },
    # 3. heist
    {
        "id": "heist",
        "title_template": "{title_prefix} {adjective} {setting}",
        "nodes": {
            "start": {
                "text": "The {item} sits inside a vault in the heart of the {adjective} {setting}. Three guards patrol the perimeter.",
                "choices": [
                    {"label": "🤫 Slip in through the roof", "next_node": "roof_entry", "req_stat": "agility", "req_val": 7},
                    {"label": "🎭 Pose as a delivery worker", "next_node": "disguise_entry", "req_stat": "intelligence", "req_val": 6},
                    {"label": "😈 Bribe the weakest guard", "next_node": "corrupt_entry", "req_stat": "degenerate", "req_val": 3},
                ],
            },
            "roof_entry": {
                "text": "You scale the {setting} in silence and drop through a ventilation shaft into the storage corridor.",
                "choices": [
                    {"label": "🔓 Crack the vault lock", "next_node": "vault_cracked"},
                    {"label": "💨 Grab and dash before anyone sees", "next_node": "smash_and_grab"},
                ],
            },
            "disguise_entry": {
                "text": "Your cover holds long enough to get past the main doors. Inside, {npc} eyes you suspiciously.",
                "choices": [
                    {"label": "💬 Improvise a convincing story", "next_node": "vault_cracked", "req_stat": "intelligence", "req_val": 8},
                    {"label": "🏃 Make a break for the vault", "next_node": "smash_and_grab"},
                ],
            },
            "corrupt_entry": {
                "text": "The guard pockets your coin and looks the other way. Easy — but you owe someone now.",
                "choices": [
                    {"label": "🔓 Take what you came for", "next_node": "vault_cracked"},
                    {"label": "📋 Search for additional valuables", "next_node": "greedy_end"},
                ],
            },
            "vault_cracked": {
                "text": "The lock yields. Inside, the {item} gleams in the lamplight. You pocket it and vanish into the night.",
                "choices": [], "xp_range": [700, 900], "item_reward_pool": True,
            },
            "smash_and_grab": {
                "text": "You snatch the {item} and run. The alarm bell rings as you dive out a window into the dark street.",
                "choices": [], "xp_range": [400, 600], "item_reward_pool": True,
            },
            "greedy_end": {
                "text": "You linger too long. The bribed guard's shift ends — the replacement raises the alarm. You escape with nothing.",
                "choices": [], "xp_range": [-300, -200], "item_reward_pool": False,
            },
        },
    },
    # 4. rescue_mission
    {
        "id": "rescue_mission",
        "title_template": "Rescue from the {adjective} {setting}",
        "nodes": {
            "start": {
                "text": "{npc} has been taken prisoner inside the {adjective} {setting}. You have until dawn before they're moved.",
                "choices": [
                    {"label": "⚔️ Storm the entrance", "next_node": "storm_path", "req_stat": "strength", "req_val": 8},
                    {"label": "🎭 Infiltrate in disguise", "next_node": "infiltrate_path", "req_stat": "intelligence", "req_val": 7},
                    {"label": "💰 Negotiate a ransom", "next_node": "negotiate_path"},
                ],
            },
            "storm_path": {
                "text": "You crash through the gates, scattering guards. Inside, chaos gives you cover.",
                "choices": [
                    {"label": "🔍 Find the prisoner's cell", "next_node": "found_prisoner"},
                    {"label": "🗡️ Fight your way to the warden", "next_node": "fight_warden"},
                ],
            },
            "infiltrate_path": {
                "text": "Disguised as a supply runner, you pass the outer checkpoints without incident.",
                "choices": [
                    {"label": "🔑 Steal a key from a guard", "next_node": "found_prisoner"},
                    {"label": "📝 Check the roster for cell location", "next_node": "found_prisoner"},
                ],
            },
            "negotiate_path": {
                "text": "You approach the {enemy} holding {npc} with a bag of coin and a calm face.",
                "choices": [
                    {"label": "💸 Pay the full ransom", "next_node": "peaceful_rescue"},
                    {"label": "🗡️ It's a trap — attack!", "next_node": "fight_warden", "req_stat": "agility", "req_val": 6},
                ],
            },
            "found_prisoner": {
                "text": "{npc} is battered but alive. You cut their bonds and lead them through a back passage to safety.",
                "choices": [], "xp_range": [650, 850], "item_reward_pool": True,
            },
            "fight_warden": {
                "text": "The {enemy} warden is no pushover. You trade blows in a long corridor. In the end, you win — {npc} walks free.",
                "choices": [], "xp_range": [700, 950], "item_reward_pool": True,
            },
            "peaceful_rescue": {
                "text": "The coin changes hands. {npc} walks free and unhurt. Sometimes money is the most elegant solution.",
                "choices": [], "xp_range": [500, 700], "item_reward_pool": False,
            },
        },
    },
    # 5. tavern_brawl
    {
        "id": "tavern_brawl",
        "title_template": "{title_prefix} {adjective} {setting}",
        "nodes": {
            "start": {
                "text": "A {adjective} {enemy} in the {setting} knocks over your drink and laughs in your face. The whole room goes quiet.",
                "choices": [
                    {"label": "👊 Throw the first punch", "next_node": "brawl_start"},
                    {"label": "🗣️ Challenge to a fair duel", "next_node": "formal_duel", "req_stat": "strength", "req_val": 6},
                    {"label": "💬 Defuse it with words", "next_node": "talk_down", "req_stat": "intelligence", "req_val": 7},
                    {"label": "😈 Drag everyone else in", "next_node": "full_riot", "req_stat": "degenerate", "req_val": 5},
                ],
            },
            "brawl_start": {
                "text": "Tables flip. Bottles shatter. The {enemy} is bigger than expected, and their friends pile in.",
                "choices": [
                    {"label": "🏆 Fight to the last person standing", "next_node": "brawl_victory", "req_stat": "strength", "req_val": 8},
                    {"label": "🚪 Break a window and run", "next_node": "brawl_escape"},
                ],
            },
            "formal_duel": {
                "text": "The {enemy} grins and cracks their knuckles. The crowd makes a ring. You take the {item} from the fallen champion.",
                "choices": [], "xp_range": [600, 850], "item_reward_pool": True,
            },
            "talk_down": {
                "text": "You spin a story about the {enemy}'s legendary restraint. The crowd laughs, they laugh, and somehow it's over.",
                "choices": [], "xp_range": [500, 700], "item_reward_pool": False,
            },
            "full_riot": {
                "text": "You shout something incendiary. The whole tavern erupts. In the chaos, you pocket the {item} from the confusion.",
                "choices": [], "xp_range": [600, 800], "item_reward_pool": True,
            },
            "brawl_victory": {
                "text": "The last fighter hits the floor. You stand triumphant — the {item} yours as the crowd erupts in cheers.",
                "choices": [], "xp_range": [700, 900], "item_reward_pool": True,
            },
            "brawl_escape": {
                "text": "You dive through a window into the cold night. Your dignity is somewhere on that taproom floor.",
                "choices": [], "xp_range": [-300, -150], "item_reward_pool": False,
            },
        },
    },
    # 6. puzzle_vault
    {
        "id": "puzzle_vault",
        "title_template": "The {adjective} Puzzle of the {setting}",
        "nodes": {
            "start": {
                "text": "A sealed chamber inside the {adjective} {setting} holds the {item}. Three ancient locks stand between you and it.",
                "choices": [
                    {"label": "🔢 Study the inscriptions carefully", "next_node": "study_path", "req_stat": "intelligence", "req_val": 7},
                    {"label": "🔨 Smash the locks", "next_node": "brute_path", "req_stat": "strength", "req_val": 9},
                    {"label": "🤔 Ask {npc} for a hint", "next_node": "hint_path"},
                ],
            },
            "study_path": {
                "text": "The inscriptions reveal a sequence. Your hands move steadily through the combinations.",
                "choices": [
                    {"label": "✅ Complete the sequence", "next_node": "vault_opened"},
                    {"label": "🎲 Risk a guess on the final lock", "next_node": "gamble_lock"},
                ],
            },
            "brute_path": {
                "text": "The first lock shatters. The second dents. The third triggers an alarm — and a {enemy} emerges from the shadows.",
                "choices": [
                    {"label": "⚔️ Fight the guardian", "next_node": "guardian_slain", "req_stat": "strength", "req_val": 8},
                    {"label": "🏃 Run while you can", "next_node": "flee_end"},
                ],
            },
            "hint_path": {
                "text": "{npc} scrawls a partial solution in the dust. 'That's all I remember,' they say.",
                "choices": [
                    {"label": "🔓 Use the hint to crack it", "next_node": "vault_opened"},
                    {"label": "🗡️ No time — force it", "next_node": "gamble_lock"},
                ],
            },
            "vault_opened": {
                "text": "The final lock clicks open. Inside, the {item} rests on a velvet pedestal — yours at last.",
                "choices": [], "xp_range": [700, 950], "item_reward_pool": True,
            },
            "gamble_lock": {
                "text": "You guess the last combination. A long click — then silence. It opens. Your heart starts again.",
                "choices": [], "xp_range": [500, 750], "item_reward_pool": True,
            },
            "guardian_slain": {
                "text": "The {enemy} collapses. Panting, you grab the {item} from the unlocked vault and flee the {setting}.",
                "choices": [], "xp_range": [700, 900], "item_reward_pool": True,
            },
            "flee_end": {
                "text": "The {enemy} drives you out of the {setting}. The vault stays sealed, the {item} unclaimed.",
                "choices": [], "xp_range": [-350, -200], "item_reward_pool": False,
            },
        },
    },
    # 7. negotiation
    {
        "id": "negotiation",
        "title_template": "The {adjective} Bargain",
        "nodes": {
            "start": {
                "text": "{npc} controls access to the {setting} — and they're not letting anyone through without something in return.",
                "choices": [
                    {"label": "💬 Negotiate a deal", "next_node": "parley_path", "req_stat": "intelligence", "req_val": 6},
                    {"label": "😤 Demand passage", "next_node": "demand_path", "req_stat": "strength", "req_val": 7},
                    {"label": "💰 Offer gold upfront", "next_node": "bribe_path"},
                    {"label": "😈 Threaten them directly", "next_node": "dark_threat", "req_stat": "degenerate", "req_val": 4},
                ],
            },
            "parley_path": {
                "text": "You listen to {npc}'s grievances first. Turns out they need something you can provide.",
                "choices": [
                    {"label": "🤝 Offer a fair exchange", "next_node": "deal_struck"},
                    {"label": "📜 Expose their bluff", "next_node": "bluff_called"},
                ],
            },
            "demand_path": {
                "text": "You loom over {npc}, hand on your hilt. Their voice wavers slightly.",
                "choices": [
                    {"label": "🗡️ Let the steel do the talking", "next_node": "intimidation_win"},
                    {"label": "💬 Back down and try diplomacy", "next_node": "parley_path"},
                ],
            },
            "bribe_path": {
                "text": "{npc} examines the coin bag. They glance around furtively, then pocket it and step aside.",
                "choices": [], "xp_range": [450, 650], "item_reward_pool": False,
            },
            "dark_threat": {
                "text": "{npc} pales. They hand over the {item} without another word. You got what you wanted — at a cost.",
                "choices": [], "xp_range": [700, 900], "item_reward_pool": True,
            },
            "deal_struck": {
                "text": "Both sides leave satisfied. {npc} opens the way to the {setting}, honor intact.",
                "choices": [], "xp_range": [600, 800], "item_reward_pool": False,
            },
            "bluff_called": {
                "text": "You point out that {npc}'s claim is legally worthless. They splutter, then step aside furiously.",
                "choices": [], "xp_range": [550, 750], "item_reward_pool": True,
            },
            "intimidation_win": {
                "text": "{npc} steps aside, muttering curses. The {setting} is yours to enter.",
                "choices": [], "xp_range": [600, 800], "item_reward_pool": False,
            },
        },
    },
    # 8. ambush
    {
        "id": "ambush",
        "title_template": "Ambush in the {adjective} {setting}",
        "nodes": {
            "start": {
                "text": "Without warning, a group of {adjective} {enemy}s drops from the shadows of the {setting}. You're surrounded.",
                "choices": [
                    {"label": "⚔️ Fight back immediately", "next_node": "counterattack", "req_stat": "strength", "req_val": 7},
                    {"label": "💨 Dodge and disappear", "next_node": "evade_path", "req_stat": "agility", "req_val": 7},
                    {"label": "🤲 Surrender and wait", "next_node": "captive_path"},
                ],
            },
            "counterattack": {
                "text": "Adrenaline takes over. You strike back hard before they can regroup.",
                "choices": [
                    {"label": "🏆 Push through to freedom", "next_node": "fight_victory"},
                    {"label": "🛡️ Hold your ground defensively", "next_node": "stalemate"},
                ],
            },
            "evade_path": {
                "text": "You break through a gap in their line and vanish into the dark {setting}.",
                "choices": [
                    {"label": "🔄 Circle back to ambush them", "next_node": "turn_the_tables", "req_stat": "agility", "req_val": 9},
                    {"label": "🏃 Keep running — live to fight another day", "next_node": "clean_escape"},
                ],
            },
            "captive_path": {
                "text": "They bind your hands. {npc} among the group recognizes you and argues for your release.",
                "choices": [
                    {"label": "💬 Appeal to {npc}", "next_node": "negotiated_release"},
                    {"label": "💥 Break free while distracted", "next_node": "breakout", "req_stat": "strength", "req_val": 8},
                ],
            },
            "fight_victory": {
                "text": "The last {enemy} runs. You catch your breath in the {setting}, triumphant. You find the {item} on a fallen attacker.",
                "choices": [], "xp_range": [700, 950], "item_reward_pool": True,
            },
            "stalemate": {
                "text": "Neither side wins. They withdraw, and so do you — bruised, tired, but breathing.",
                "choices": [], "xp_range": [-200, -100], "item_reward_pool": False,
            },
            "turn_the_tables": {
                "text": "You hit them from behind before they realize you looped around. The {item} is yours from the wreckage.",
                "choices": [], "xp_range": [800, 1000], "item_reward_pool": True,
            },
            "clean_escape": {
                "text": "You vanish into the {setting}, safe but empty-handed. Survival is its own reward.",
                "choices": [], "xp_range": [200, 400], "item_reward_pool": False,
            },
            "negotiated_release": {
                "text": "{npc} wins the argument. You're cut free with a stern warning and walk away intact.",
                "choices": [], "xp_range": [300, 500], "item_reward_pool": False,
            },
            "breakout": {
                "text": "You snap the rope and flatten the nearest guard. In the chaos, you recover your gear and bolt — taking the {item} with you.",
                "choices": [], "xp_range": [600, 800], "item_reward_pool": True,
            },
        },
    },
    # 9. exploration
    {
        "id": "exploration",
        "title_template": "Into the {adjective} {setting}",
        "nodes": {
            "start": {
                "text": "You enter the {adjective} {setting}, torch in hand. Something lies within — treasure, danger, or both.",
                "choices": [
                    {"label": "🗺️ Map as you go", "next_node": "careful_path", "req_stat": "intelligence", "req_val": 6},
                    {"label": "🏃 Push deep and fast", "next_node": "bold_path"},
                    {"label": "🤫 Move silently and observe everything", "next_node": "observant_path", "req_stat": "agility", "req_val": 6},
                ],
            },
            "careful_path": {
                "text": "Your map reveals patterns others would miss. You locate a chamber no one has entered in centuries.",
                "choices": [
                    {"label": "🔍 Investigate the chamber", "next_node": "discovery"},
                    {"label": "📐 Document and return another day", "next_node": "scholarly_end"},
                ],
            },
            "bold_path": {
                "text": "You push deep into the {setting}, ignoring caution. The {enemy} finds you before you find anything else.",
                "choices": [
                    {"label": "⚔️ Stand and fight", "next_node": "bold_victory", "req_stat": "strength", "req_val": 7},
                    {"label": "🏃 Retreat to safety", "next_node": "retreat_end"},
                ],
            },
            "observant_path": {
                "text": "Your patience reveals everything: a hidden door, a sleeping {enemy}, and the {item} gleaming beyond.",
                "choices": [
                    {"label": "🤫 Slip past the {enemy}", "next_node": "discovery", "req_stat": "agility", "req_val": 8},
                    {"label": "🗡️ Remove the {enemy} first", "next_node": "bold_victory"},
                ],
            },
            "discovery": {
                "text": "The chamber holds the {item} — and something more: the answer to a question you didn't know you had.",
                "choices": [], "xp_range": [750, 950], "item_reward_pool": True,
            },
            "scholarly_end": {
                "text": "You sketch every detail and seal the passage. The knowledge alone may be worth more than any trinket.",
                "choices": [], "xp_range": [400, 600], "item_reward_pool": False,
            },
            "bold_victory": {
                "text": "The {enemy} falls. Deeper in, you find the {item} in a dusty alcove — your hard-won prize.",
                "choices": [], "xp_range": [650, 850], "item_reward_pool": True,
            },
            "retreat_end": {
                "text": "The {setting} defeats you today. You retreat, empty-handed but wiser.",
                "choices": [], "xp_range": [-250, -100], "item_reward_pool": False,
            },
        },
    },
    # 10. corrupt_deal
    {
        "id": "corrupt_deal",
        "title_template": "{title_prefix} corrupt {adjective} {setting}",
        "nodes": {
            "start": {
                "text": "{npc} sits across the table with a knowing smile. They have what you need. The {adjective} air of the {setting} hangs heavy.",
                "choices": [
                    {"label": "📋 Demand to see the full terms", "next_node": "investigate_path", "req_stat": "intelligence", "req_val": 7},
                    {"label": "🤝 Accept the deal as offered", "next_node": "accept_path"},
                    {"label": "😈 Counter with blackmail", "next_node": "blackmail_path", "req_stat": "degenerate", "req_val": 4},
                    {"label": "⚔️ Take what you need by force", "next_node": "forceful_path", "req_stat": "strength", "req_val": 8},
                ],
            },
            "investigate_path": {
                "text": "Reading between the lines, you spot the hidden clause that would have ruined you.",
                "choices": [
                    {"label": "📢 Expose the clause publicly", "next_node": "expose_end"},
                    {"label": "🔄 Renegotiate on your own terms", "next_node": "own_terms"},
                ],
            },
            "accept_path": {
                "text": "You sign. Later, you realize the fine print cost you far more than you bargained for.",
                "choices": [], "xp_range": [-300, -150], "item_reward_pool": False,
            },
            "blackmail_path": {
                "text": "You slide a sealed letter across the table. 'This reaches the council if things go poorly.' {npc} goes pale.",
                "choices": [
                    {"label": "📦 Take the {item} and leave", "next_node": "corrupt_win"},
                    {"label": "💰 Squeeze for more", "next_node": "overplayed"},
                ],
            },
            "forceful_path": {
                "text": "You grab {npc} by the collar. The {enemy} guards draw weapons — this got complicated fast.",
                "choices": [
                    {"label": "🗡️ Fight your way out", "next_node": "violent_exit", "req_stat": "strength", "req_val": 9},
                    {"label": "🏃 Drop everything and run", "next_node": "empty_escape"},
                ],
            },
            "expose_end": {
                "text": "You read the hidden clause aloud. {npc}'s face falls. The deal dies. Their reputation dies with it. You leave with the {item}.",
                "choices": [], "xp_range": [700, 900], "item_reward_pool": True,
            },
            "own_terms": {
                "text": "Armed with evidence, you rewrite the deal entirely. {npc} grits their teeth and signs. You take the {item}.",
                "choices": [], "xp_range": [600, 800], "item_reward_pool": True,
            },
            "corrupt_win": {
                "text": "You walk out with the {item}. {npc} watches you go, already plotting. That's tomorrow's problem.",
                "choices": [], "xp_range": [700, 900], "item_reward_pool": True,
            },
            "overplayed": {
                "text": "You pushed too hard. {npc} calls your bluff and has you thrown out. You leave with nothing.",
                "choices": [], "xp_range": [-350, -200], "item_reward_pool": False,
            },
            "violent_exit": {
                "text": "You cut through the {enemy}'s guards and bolt. The {item} is gone but you're alive.",
                "choices": [], "xp_range": [-200, 0], "item_reward_pool": False,
            },
            "empty_escape": {
                "text": "You flee the {setting} empty-handed, {npc}'s laughter echoing behind you.",
                "choices": [], "xp_range": [-400, -250], "item_reward_pool": False,
            },
        },
    },
]

TEMPLATE_IDS: list[str] = [t["id"] for t in _TEMPLATES]
_TEMPLATE_MAP: dict[str, dict] = {t["id"]: t for t in _TEMPLATES}


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _fill(template: str, vars: dict) -> str:
    """Fill {placeholder} slots; silently ignores unknown keys."""
    try:
        return template.format_map(vars)
    except (KeyError, ValueError):
        return template


def _pick_xp(rng: _rng_module.Random, lo: int, hi: int) -> int:
    """Pick a reward value in [lo, hi], quantized to multiples of 50."""
    if lo == hi:
        return lo
    if lo >= 0:
        step_lo = (lo // 50) * 50
        step_hi = ((hi + 49) // 50) * 50
        candidates = [v for v in range(step_lo, step_hi + 1, 50) if lo <= v <= hi]
        return rng.choice(candidates) if candidates else lo
    else:
        # Negative range: work with absolute values
        alo, ahi = abs(hi), abs(lo)  # ahi >= alo since lo < hi < 0
        step_lo = (alo // 50) * 50
        step_hi = ((ahi + 49) // 50) * 50
        candidates = [v for v in range(step_lo, step_hi + 1, 50) if alo <= v <= ahi]
        return -(rng.choice(candidates)) if candidates else lo


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def generate_quest(
    quest_id: str,
    theme_key: Optional[str] = None,
    template_id: Optional[str] = None,
    rng: Optional[_rng_module.Random] = None,
) -> dict:
    """Generate a quest dict compatible with QuestView.

    Args:
        quest_id: Used as the top-level key in the returned dict.
        theme_key: One of THEME_KEYS. If None or invalid, picked randomly.
        template_id: One of TEMPLATE_IDS. If None or invalid, picked randomly.
        rng: Optional seeded Random for reproducible generation.

    Returns:
        {quest_id: {"title": str, "nodes": dict}}
    """
    if rng is None:
        rng = _rng_module.Random()

    if theme_key not in THEMES:
        theme_key = rng.choice(THEME_KEYS)
    if template_id not in _TEMPLATE_MAP:
        template_id = rng.choice(TEMPLATE_IDS)

    theme = THEMES[theme_key]
    template = _TEMPLATE_MAP[template_id]

    # Pick one set of flavor words for the whole quest
    setting = rng.choice(theme["settings"])
    adjective = rng.choice(theme["adjectives"])
    enemy = rng.choice(theme["enemies"])
    npc = rng.choice(theme["npcs"])
    item_key = rng.choice(theme["items"])
    title_prefix = rng.choice(theme["title_prefixes"])

    vars: dict = {
        "setting": setting,
        "adjective": adjective,
        "enemy": enemy,
        "npc": npc,
        "item": item_key.replace("_", " "),
        "title_prefix": title_prefix,
    }

    # Build title (capitalize each word)
    title = _fill(template["title_template"], vars)
    title = " ".join(w.capitalize() for w in title.split())

    # Build nodes
    nodes: dict = {}
    for node_key, node_spec in template["nodes"].items():
        node: dict = {"text": _fill(node_spec["text"], vars)}

        choices = []
        for c in node_spec.get("choices", []):
            choice: dict = {
                "label": _fill(c["label"], vars),
                "next_node": c["next_node"],
            }
            if "req_stat" in c:
                choice["req_stat"] = c["req_stat"]
                choice["req_val"] = c["req_val"]
            choices.append(choice)
        node["choices"] = choices

        # Terminal nodes: assign xp_reward and item_reward
        if not choices:
            node["xp_reward"] = _pick_xp(rng, *node_spec.get("xp_range", [100, 500]))
            node["item_reward"] = item_key if node_spec.get("item_reward_pool") else None

        nodes[node_key] = node

    return {quest_id: {"title": title, "nodes": nodes}}
