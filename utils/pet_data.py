# utils/pet_data.py
# Static pet species definitions, type chart, and move data.
# Imported by cogs/pets.py and utils/pet_models.py.

# ---------------------------------------------------------------------------
# Type system
# ---------------------------------------------------------------------------

TYPES = ("fire", "water", "nature", "electric", "earth", "ice", "wind", "normal")

TYPE_EMOJIS = {
    "fire": "🔥",
    "water": "💧",
    "nature": "🌿",
    "electric": "⚡",
    "earth": "🪨",
    "ice": "❄️",
    "wind": "💨",
    "normal": "🐾",
}

# Damage multipliers: TYPE_CHART[attacker_type][defender_type]
# 1.5 = super effective, 0.67 = not very effective, 1.0 = neutral
TYPE_CHART: dict[str, dict[str, float]] = {
    "fire":     {"fire": 1.0, "water": 0.67, "nature": 1.5,  "electric": 1.0, "earth": 0.67, "ice": 1.5,  "wind": 1.0, "normal": 1.0},
    "water":    {"fire": 1.5, "water": 1.0,  "nature": 0.67, "electric": 0.67,"earth": 1.5,  "ice": 1.0,  "wind": 1.0, "normal": 1.0},
    "nature":   {"fire": 0.67,"water": 1.5,  "nature": 1.0,  "electric": 1.0, "earth": 1.5,  "ice": 0.67, "wind": 1.0, "normal": 1.0},
    "electric": {"fire": 1.0, "water": 1.5,  "nature": 1.0,  "electric": 1.0, "earth": 0.67, "ice": 1.0,  "wind": 1.5, "normal": 1.0},
    "earth":    {"fire": 1.5, "water": 0.67, "nature": 0.67, "electric": 1.5, "earth": 1.0,  "ice": 0.67, "wind": 1.0, "normal": 1.0},
    "ice":      {"fire": 0.67,"water": 1.0,  "nature": 1.5,  "electric": 1.0, "earth": 1.5,  "ice": 1.0,  "wind": 1.5, "normal": 1.0},
    "wind":     {"fire": 1.0, "water": 1.0,  "nature": 1.5,  "electric": 0.67,"earth": 0.67, "ice": 1.5,  "wind": 1.0, "normal": 1.0},
    "normal":   {"fire": 1.0, "water": 1.0,  "nature": 1.0,  "electric": 1.0, "earth": 1.0,  "ice": 1.0,  "wind": 1.0, "normal": 1.0},
}

def get_type_multiplier(move_type: str, defender_type: str) -> float:
    return TYPE_CHART.get(move_type, {}).get(defender_type, 1.0)


# ---------------------------------------------------------------------------
# Moves
# ---------------------------------------------------------------------------

MOVES: dict[str, dict] = {
    # Universal
    "tackle":       {"name": "Tackle",       "type": "nature",   "power": 35, "accuracy": 95, "category": "attack",  "effect": None, "effect_chance": 0, "description": "A full-body charge."},
    "growl":        {"name": "Growl",         "type": "nature",   "power": 0,  "accuracy": 100,"category": "status",  "effect": "attack_down", "effect_chance": 100, "description": "Lowers the foe's attack."},
    "harden":       {"name": "Harden",        "type": "earth",    "power": 0,  "accuracy": 100,"category": "status",  "effect": "defense_up", "effect_chance": 100, "description": "Raises your defense."},
    "quick_strike": {"name": "Quick Strike",  "type": "wind",     "power": 30, "accuracy": 100,"category": "attack",  "effect": None, "effect_chance": 0, "description": "Always strikes first."},
    # Fire
    "ember":        {"name": "Ember",         "type": "fire",     "power": 40, "accuracy": 100,"category": "attack",  "effect": "burn", "effect_chance": 10, "description": "Launches a small fireball."},
    "fire_fang":    {"name": "Fire Fang",     "type": "fire",     "power": 55, "accuracy": 90, "category": "attack",  "effect": "burn", "effect_chance": 20, "description": "A blazing bite."},
    "flame_burst":  {"name": "Flame Burst",   "type": "fire",     "power": 70, "accuracy": 85, "category": "attack",  "effect": "burn", "effect_chance": 15, "description": "An explosive fireball."},
    "inferno":      {"name": "Inferno",       "type": "fire",     "power": 90, "accuracy": 75, "category": "attack",  "effect": "burn", "effect_chance": 30, "description": "A devastating wall of fire."},
    # Water
    "splash":       {"name": "Splash",        "type": "water",    "power": 40, "accuracy": 100,"category": "attack",  "effect": None, "effect_chance": 0, "description": "A jet of water."},
    "aqua_jet":     {"name": "Aqua Jet",      "type": "water",    "power": 50, "accuracy": 95, "category": "attack",  "effect": None, "effect_chance": 0, "description": "A high-pressure water blast."},
    "tidal_wave":   {"name": "Tidal Wave",    "type": "water",    "power": 75, "accuracy": 85, "category": "attack",  "effect": "speed_down", "effect_chance": 20, "description": "A crashing wave."},
    "hydro_cannon": {"name": "Hydro Cannon",  "type": "water",    "power": 95, "accuracy": 70, "category": "attack",  "effect": None, "effect_chance": 0, "description": "A massive pressurized blast."},
    # Nature
    "vine_whip":    {"name": "Vine Whip",     "type": "nature",   "power": 40, "accuracy": 100,"category": "attack",  "effect": None, "effect_chance": 0, "description": "Lashing vines."},
    "razor_leaf":   {"name": "Razor Leaf",    "type": "nature",   "power": 55, "accuracy": 90, "category": "attack",  "effect": None, "effect_chance": 0, "description": "Sharp leaves slice the foe."},
    "thorn_barrage":{"name": "Thorn Barrage", "type": "nature",   "power": 70, "accuracy": 85, "category": "attack",  "effect": None, "effect_chance": 0, "description": "A storm of thorns."},
    "solar_beam":   {"name": "Solar Beam",    "type": "nature",   "power": 90, "accuracy": 80, "category": "attack",  "effect": None, "effect_chance": 0, "description": "Concentrated sunlight."},
    # Electric
    "spark":        {"name": "Spark",         "type": "electric", "power": 40, "accuracy": 100,"category": "attack",  "effect": "stun", "effect_chance": 10, "description": "A small jolt."},
    "thunderbolt":  {"name": "Thunderbolt",   "type": "electric", "power": 60, "accuracy": 90, "category": "attack",  "effect": "stun", "effect_chance": 15, "description": "A powerful lightning bolt."},
    "volt_rush":    {"name": "Volt Rush",     "type": "electric", "power": 75, "accuracy": 85, "category": "attack",  "effect": "stun", "effect_chance": 20, "description": "A surging electric charge."},
    "thunder_storm":{"name": "Thunder Storm", "type": "electric", "power": 95, "accuracy": 70, "category": "attack",  "effect": "stun", "effect_chance": 30, "description": "A devastating electrical storm."},
    # Earth
    "rock_throw":   {"name": "Rock Throw",    "type": "earth",    "power": 40, "accuracy": 95, "category": "attack",  "effect": None, "effect_chance": 0, "description": "Hurls a heavy rock."},
    "earthquake":   {"name": "Earthquake",    "type": "earth",    "power": 65, "accuracy": 90, "category": "attack",  "effect": "speed_down", "effect_chance": 15, "description": "The ground shakes violently."},
    "boulder_crush":{"name": "Boulder Crush", "type": "earth",    "power": 80, "accuracy": 80, "category": "attack",  "effect": "defense_down", "effect_chance": 20, "description": "A massive boulder falls."},
    "tectonic_slam":{"name": "Tectonic Slam", "type": "earth",    "power": 95, "accuracy": 75, "category": "attack",  "effect": "speed_down", "effect_chance": 25, "description": "The earth splits open."},
    # Ice
    "frost_bite":   {"name": "Frost Bite",    "type": "ice",      "power": 40, "accuracy": 100,"category": "attack",  "effect": "speed_down", "effect_chance": 15, "description": "A chilling nip."},
    "ice_shard":    {"name": "Ice Shard",     "type": "ice",      "power": 55, "accuracy": 90, "category": "attack",  "effect": "speed_down", "effect_chance": 20, "description": "Sharp frozen shards."},
    "blizzard":     {"name": "Blizzard",      "type": "ice",      "power": 75, "accuracy": 80, "category": "attack",  "effect": "speed_down", "effect_chance": 25, "description": "A howling snowstorm."},
    "absolute_zero":{"name": "Absolute Zero", "type": "ice",      "power": 95, "accuracy": 70, "category": "attack",  "effect": "speed_down", "effect_chance": 40, "description": "Temperature drops to nothing."},
    # Wind
    "gust":         {"name": "Gust",          "type": "wind",     "power": 40, "accuracy": 100,"category": "attack",  "effect": None, "effect_chance": 0, "description": "A quick blast of wind."},
    "air_slash":    {"name": "Air Slash",     "type": "wind",     "power": 55, "accuracy": 90, "category": "attack",  "effect": None, "effect_chance": 0, "description": "Blades of compressed air."},
    "cyclone":      {"name": "Cyclone",       "type": "wind",     "power": 75, "accuracy": 85, "category": "attack",  "effect": "defense_down", "effect_chance": 20, "description": "A spiraling vortex."},
    "hurricane":    {"name": "Hurricane",     "type": "wind",     "power": 95, "accuracy": 70, "category": "attack",  "effect": "defense_down", "effect_chance": 30, "description": "A cataclysmic windstorm."},
    # Normal (real animals)
    "scratch":      {"name": "Scratch",       "type": "normal",   "power": 35, "accuracy": 100,"category": "attack",  "effect": None, "effect_chance": 0, "description": "A quick claw swipe."},
    "bite":         {"name": "Bite",          "type": "normal",   "power": 50, "accuracy": 90, "category": "attack",  "effect": None, "effect_chance": 0, "description": "A determined chomping bite."},
    "pounce":       {"name": "Pounce",        "type": "normal",   "power": 55, "accuracy": 90, "category": "attack",  "effect": "speed_down", "effect_chance": 15, "description": "Leaps and tackles the foe."},
    "headbutt":     {"name": "Headbutt",      "type": "normal",   "power": 60, "accuracy": 85, "category": "attack",  "effect": None, "effect_chance": 0, "description": "A solid headbutt."},
    "dig":          {"name": "Dig",           "type": "normal",   "power": 65, "accuracy": 85, "category": "attack",  "effect": None, "effect_chance": 0, "description": "Burrows under and strikes from below."},
    "lunge":        {"name": "Lunge",         "type": "normal",   "power": 45, "accuracy": 95, "category": "attack",  "effect": "attack_down", "effect_chance": 20, "description": "Charges forward and weakens the foe."},
    "body_slam":    {"name": "Body Slam",     "type": "normal",   "power": 80, "accuracy": 80, "category": "attack",  "effect": None, "effect_chance": 0, "description": "Drops full body weight on the foe."},
    "gnaw":         {"name": "Gnaw",          "type": "normal",   "power": 40, "accuracy": 95, "category": "attack",  "effect": "defense_down", "effect_chance": 20, "description": "Relentlessly gnaws until armor cracks."},
    "nuzzle":       {"name": "Nuzzle",        "type": "normal",   "power": 0,  "accuracy": 100,"category": "status",  "effect": "defense_up",  "effect_chance": 100, "description": "A sweet nuzzle that somehow steels resolve."},
    "fetch":        {"name": "Fetch",         "type": "normal",   "power": 0,  "accuracy": 100,"category": "status",  "effect": "attack_up",   "effect_chance": 100, "description": "Retrieves power from somewhere."},
}


# ---------------------------------------------------------------------------
# Pet species
# ---------------------------------------------------------------------------

# Rarity tiers determine shop availability and drop weights
RARITY_TIERS = {
    "common":   {"weight": 60, "color": 0x95a5a6},  # grey
    "uncommon": {"weight": 30, "color": 0x3498db},  # blue
    "rare":     {"weight": 10, "color": 0x9b59b6},  # purple
    "epic":     {"weight": 0,  "color": 0xe67e22},  # orange (future)
    "legendary":{"weight": 0,  "color": 0xf1c40f},  # gold (future)
}

SPECIES: dict[str, dict] = {
    # ---- Common starters ----
    "flamepup":   {"name": "Flamepup",   "type": "fire",     "rarity": "common", "base_stats": {"hp": 45, "attack": 55, "defense": 40, "speed": 50}, "moves": ["tackle", "ember", "growl", "fire_fang"],       "evolution": {"into": "blazehound",  "level": 16}, "description": "A scrappy pup with a fiery temper.",       "emoji": "🐕🔥"},
    "bubblefish": {"name": "Bubblefish", "type": "water",    "rarity": "common", "base_stats": {"hp": 50, "attack": 45, "defense": 50, "speed": 45}, "moves": ["tackle", "splash", "growl", "aqua_jet"],       "evolution": {"into": "torrentfin",  "level": 16}, "description": "A cheerful fish that blows bubbles.",      "emoji": "🐟💧"},
    "sproutling": {"name": "Sproutling", "type": "nature",   "rarity": "common", "base_stats": {"hp": 50, "attack": 45, "defense": 55, "speed": 40}, "moves": ["tackle", "vine_whip", "growl", "razor_leaf"],  "evolution": {"into": "thornvine",   "level": 16}, "description": "A tiny seedling full of determination.",     "emoji": "🌱🌿"},
    "zapkit":     {"name": "Zapkit",     "type": "electric", "rarity": "common", "base_stats": {"hp": 40, "attack": 50, "defense": 35, "speed": 65}, "moves": ["tackle", "spark", "quick_strike", "thunderbolt"],"evolution": {"into": "boltlynx",   "level": 16}, "description": "A hyperactive kit crackling with static.",   "emoji": "🐱⚡"},
    "pebblit":    {"name": "Pebblit",    "type": "earth",    "rarity": "common", "base_stats": {"hp": 55, "attack": 50, "defense": 60, "speed": 25}, "moves": ["tackle", "rock_throw", "harden", "earthquake"], "evolution": {"into": "bouldron",    "level": 16}, "description": "A sturdy little rock creature.",             "emoji": "🪨"},
    "frostkit":   {"name": "Frostkit",   "type": "ice",      "rarity": "common", "base_stats": {"hp": 45, "attack": 45, "defense": 45, "speed": 55}, "moves": ["tackle", "frost_bite", "growl", "ice_shard"],   "evolution": {"into": "glaciax",     "level": 16}, "description": "A playful kit that leaves frost prints.",     "emoji": "🐾❄️"},
    "breezling":  {"name": "Breezling",  "type": "wind",     "rarity": "common", "base_stats": {"hp": 40, "attack": 45, "defense": 40, "speed": 65}, "moves": ["tackle", "gust", "quick_strike", "air_slash"],  "evolution": {"into": "galeclaw",    "level": 16}, "description": "A feathery creature that rides the wind.",    "emoji": "🐦💨"},
    # ---- Uncommon ----
    "emberfox":   {"name": "Emberfox",   "type": "fire",     "rarity": "uncommon","base_stats": {"hp": 50, "attack": 65, "defense": 45, "speed": 55}, "moves": ["ember", "fire_fang", "quick_strike", "flame_burst"],  "evolution": {"into": "infernovis", "level": 24}, "description": "A cunning fox wreathed in flame.",         "emoji": "🦊🔥"},
    "coralshark": {"name": "Coralshark", "type": "water",    "rarity": "uncommon","base_stats": {"hp": 55, "attack": 60, "defense": 55, "speed": 45}, "moves": ["aqua_jet", "tidal_wave", "tackle", "splash"],          "evolution": {"into": "abyssharke", "level": 24}, "description": "A reef predator with coral armor.",          "emoji": "🦈💧"},
    "mossgolem":  {"name": "Mossgolem",  "type": "nature",   "rarity": "uncommon","base_stats": {"hp": 65, "attack": 55, "defense": 65, "speed": 30}, "moves": ["vine_whip", "razor_leaf", "harden", "thorn_barrage"], "evolution": {"into": "eldergrove", "level": 24}, "description": "An ancient golem covered in moss.",          "emoji": "🗿🌿"},
    "sparkhare":  {"name": "Sparkhare",  "type": "electric", "rarity": "uncommon","base_stats": {"hp": 45, "attack": 55, "defense": 40, "speed": 75}, "moves": ["spark", "thunderbolt", "quick_strike", "volt_rush"],   "evolution": {"into": "thunderjack","level": 24}, "description": "A lightning-quick hare.",                   "emoji": "🐇⚡"},
    "ironmole":   {"name": "Ironmole",   "type": "earth",    "rarity": "uncommon","base_stats": {"hp": 60, "attack": 60, "defense": 70, "speed": 25}, "moves": ["rock_throw", "earthquake", "harden", "boulder_crush"], "evolution": {"into": "steelbore",  "level": 24}, "description": "Burrows through solid iron ore.",            "emoji": "🦔🪨"},
    "sleetowl":   {"name": "Sleetowl",   "type": "ice",      "rarity": "uncommon","base_stats": {"hp": 50, "attack": 55, "defense": 50, "speed": 60}, "moves": ["frost_bite", "ice_shard", "gust", "blizzard"],         "evolution": {"into": "blizzowl",   "level": 24}, "description": "A silent hunter of frozen skies.",           "emoji": "🦉❄️"},
    "dusthawk":   {"name": "Dusthawk",   "type": "wind",     "rarity": "uncommon","base_stats": {"hp": 45, "attack": 60, "defense": 45, "speed": 65}, "moves": ["gust", "air_slash", "quick_strike", "cyclone"],        "evolution": {"into": "stormraptor","level": 24}, "description": "Kicks up dust storms with every wingbeat.",  "emoji": "🦅💨"},
    # ---- Rare ----
    "magmawyrm":  {"name": "Magmawyrm",  "type": "fire",     "rarity": "rare", "base_stats": {"hp": 65, "attack": 80, "defense": 60, "speed": 50}, "moves": ["fire_fang", "flame_burst", "inferno", "harden"],       "evolution": None, "description": "A serpentine wyrm born in magma.",         "emoji": "🐉🔥"},
    "leviapod":   {"name": "Leviapod",   "type": "water",    "rarity": "rare", "base_stats": {"hp": 75, "attack": 70, "defense": 65, "speed": 45}, "moves": ["tidal_wave", "hydro_cannon", "aqua_jet", "harden"],    "evolution": None, "description": "An ancient sea beast with crushing jaws.", "emoji": "🐙💧"},
    "jungletitan":{"name": "Jungletitan","type": "nature",    "rarity": "rare", "base_stats": {"hp": 80, "attack": 70, "defense": 75, "speed": 30}, "moves": ["thorn_barrage", "solar_beam", "vine_whip", "harden"],  "evolution": None, "description": "A towering guardian of the deep jungle.",  "emoji": "🦕🌿"},
    "voltdrake":  {"name": "Voltdrake",  "type": "electric", "rarity": "rare", "base_stats": {"hp": 60, "attack": 75, "defense": 55, "speed": 65}, "moves": ["volt_rush", "thunder_storm", "thunderbolt", "quick_strike"],"evolution": None, "description": "A drake that crackles with lightning.",  "emoji": "🐲⚡"},
    "quartzion":  {"name": "Quartzion",  "type": "earth",    "rarity": "rare", "base_stats": {"hp": 80, "attack": 70, "defense": 80, "speed": 25}, "moves": ["boulder_crush", "tectonic_slam", "earthquake", "harden"],"evolution": None, "description": "A crystalline titan of living quartz.",   "emoji": "💎🪨"},
    "permafraust":{"name": "Permafraust","type": "ice",       "rarity": "rare", "base_stats": {"hp": 65, "attack": 70, "defense": 65, "speed": 55}, "moves": ["blizzard", "absolute_zero", "ice_shard", "harden"],    "evolution": None, "description": "An entity of eternal frost.",             "emoji": "🏔️❄️"},
    "cyclonix":   {"name": "Cyclonix",   "type": "wind",     "rarity": "rare", "base_stats": {"hp": 55, "attack": 75, "defense": 50, "speed": 75}, "moves": ["cyclone", "hurricane", "air_slash", "quick_strike"],   "evolution": None, "description": "A living whirlwind that never stops.",    "emoji": "🌪️💨"},
    # ---- Evolved forms (not directly purchasable) ----
    "blazehound":  {"name": "Blazehound",  "type": "fire",     "rarity": "uncommon","base_stats": {"hp": 60, "attack": 72, "defense": 52, "speed": 65}, "moves": ["ember", "fire_fang", "flame_burst", "inferno", "tackle", "quick_strike"],     "evolution": None, "description": "A fierce hound wreathed in flames.",    "emoji": "🐕‍🦺🔥"},
    "torrentfin":  {"name": "Torrentfin",  "type": "water",    "rarity": "uncommon","base_stats": {"hp": 65, "attack": 58, "defense": 65, "speed": 58}, "moves": ["splash", "aqua_jet", "tidal_wave", "hydro_cannon", "tackle", "growl"],       "evolution": None, "description": "Rides powerful ocean currents.",          "emoji": "🐠💧"},
    "thornvine":   {"name": "Thornvine",   "type": "nature",   "rarity": "uncommon","base_stats": {"hp": 65, "attack": 58, "defense": 72, "speed": 52}, "moves": ["vine_whip", "razor_leaf", "thorn_barrage", "solar_beam", "tackle", "harden"], "evolution": None, "description": "Covered in razor-sharp thorns.",          "emoji": "🌹🌿"},
    "boltlynx":    {"name": "Boltlynx",    "type": "electric", "rarity": "uncommon","base_stats": {"hp": 52, "attack": 65, "defense": 45, "speed": 82}, "moves": ["spark", "thunderbolt", "volt_rush", "thunder_storm", "quick_strike", "tackle"],"evolution": None, "description": "Faster than a lightning strike.",          "emoji": "🐆⚡"},
    "bouldron":    {"name": "Bouldron",     "type": "earth",    "rarity": "uncommon","base_stats": {"hp": 72, "attack": 65, "defense": 78, "speed": 32}, "moves": ["rock_throw", "earthquake", "boulder_crush", "tectonic_slam", "harden", "tackle"],"evolution": None, "description": "An immovable mountain of stone.",        "emoji": "⛰️🪨"},
    "glaciax":     {"name": "Glaciax",      "type": "ice",      "rarity": "uncommon","base_stats": {"hp": 58, "attack": 58, "defense": 58, "speed": 72}, "moves": ["frost_bite", "ice_shard", "blizzard", "absolute_zero", "growl", "quick_strike"],"evolution": None, "description": "Leaves a trail of permafrost.",           "emoji": "🦌❄️"},
    "galeclaw":    {"name": "Galeclaw",     "type": "wind",     "rarity": "uncommon","base_stats": {"hp": 52, "attack": 58, "defense": 52, "speed": 82}, "moves": ["gust", "air_slash", "cyclone", "hurricane", "quick_strike", "tackle"],        "evolution": None, "description": "Talons that cut like gale-force winds.",  "emoji": "🦅💨"},
    "infernovis":  {"name": "Infernovis",   "type": "fire",     "rarity": "rare",   "base_stats": {"hp": 65, "attack": 82, "defense": 58, "speed": 70}, "moves": ["ember", "fire_fang", "flame_burst", "inferno", "quick_strike", "harden"],     "evolution": None, "description": "A nine-tailed fox of living flame.",      "emoji": "🦊🔥"},
    "abyssharke":  {"name": "Abyssharke",   "type": "water",    "rarity": "rare",   "base_stats": {"hp": 70, "attack": 78, "defense": 68, "speed": 58}, "moves": ["aqua_jet", "tidal_wave", "hydro_cannon", "splash", "tackle", "harden"],       "evolution": None, "description": "Terror of the deep abyss.",              "emoji": "🦈💧"},
    "eldergrove":  {"name": "Eldergrove",   "type": "nature",   "rarity": "rare",   "base_stats": {"hp": 82, "attack": 70, "defense": 82, "speed": 38}, "moves": ["vine_whip", "razor_leaf", "thorn_barrage", "solar_beam", "harden", "growl"],  "evolution": None, "description": "An ancient tree spirit.",                 "emoji": "🌳🌿"},
    "thunderjack": {"name": "Thunderjack",  "type": "electric", "rarity": "rare",   "base_stats": {"hp": 58, "attack": 70, "defense": 52, "speed": 92}, "moves": ["spark", "thunderbolt", "volt_rush", "thunder_storm", "quick_strike", "tackle"],"evolution": None, "description": "Outruns its own lightning bolts.",        "emoji": "🐇⚡"},
    "steelbore":   {"name": "Steelbore",    "type": "earth",    "rarity": "rare",   "base_stats": {"hp": 78, "attack": 78, "defense": 88, "speed": 32}, "moves": ["rock_throw", "earthquake", "boulder_crush", "tectonic_slam", "harden", "tackle"],"evolution": None, "description": "Armor-plated and unstoppable.",          "emoji": "🦔🪨"},
    "blizzowl":    {"name": "Blizzowl",     "type": "ice",      "rarity": "rare",   "base_stats": {"hp": 65, "attack": 70, "defense": 65, "speed": 75}, "moves": ["frost_bite", "ice_shard", "blizzard", "absolute_zero", "gust", "quick_strike"],"evolution": None, "description": "Its gaze brings winter.",                "emoji": "🦉❄️"},
    "stormraptor": {"name": "Stormraptor",  "type": "wind",     "rarity": "rare",   "base_stats": {"hp": 58, "attack": 78, "defense": 58, "speed": 82}, "moves": ["gust", "air_slash", "cyclone", "hurricane", "quick_strike", "tackle"],        "evolution": None, "description": "Commands the fury of the storm.",        "emoji": "🦅🌪️"},
    # ---- Real animals (Normal type) — Common ----
    "tabby_cat":    {"name": "Tabby Cat",      "type": "normal", "rarity": "common",   "base_stats": {"hp": 40, "attack": 45, "defense": 40, "speed": 65}, "moves": ["scratch", "quick_strike", "nuzzle", "pounce"],    "evolution": None, "description": "A striped tabby who judges everything with quiet authority.",     "emoji": "🐱"},
    "labrador":     {"name": "Labrador",       "type": "normal", "rarity": "common",   "base_stats": {"hp": 60, "attack": 50, "defense": 50, "speed": 40}, "moves": ["bite", "headbutt", "nuzzle", "dig"],              "evolution": None, "description": "Enthusiastic, loyal, and always ready to play fetch.",          "emoji": "🐶"},
    "holland_lop":  {"name": "Holland Lop",    "type": "normal", "rarity": "common",   "base_stats": {"hp": 35, "attack": 35, "defense": 40, "speed": 75}, "moves": ["scratch", "lunge", "quick_strike", "gnaw"],       "evolution": None, "description": "A fluffy lop with velvety ears and boundless energy.",         "emoji": "🐇"},
    "hamster":      {"name": "Hamster",        "type": "normal", "rarity": "common",   "base_stats": {"hp": 30, "attack": 35, "defense": 35, "speed": 80}, "moves": ["scratch", "gnaw", "quick_strike", "pounce"],      "evolution": None, "description": "Tiny, fearless, and running its wheel at 3am.",                "emoji": "🐹"},
    "guinea_pig":   {"name": "Guinea Pig",     "type": "normal", "rarity": "common",   "base_stats": {"hp": 45, "attack": 30, "defense": 50, "speed": 50}, "moves": ["scratch", "gnaw", "nuzzle", "lunge"],             "evolution": None, "description": "Emits little wheeks of excitement at everything.",             "emoji": "🐾"},
    # ---- Real animals — Uncommon ----
    "persian_cat":  {"name": "Persian Cat",    "type": "normal", "rarity": "uncommon", "base_stats": {"hp": 50, "attack": 55, "defense": 55, "speed": 60}, "moves": ["scratch", "pounce", "nuzzle", "body_slam"],       "evolution": None, "description": "Judges you constantly but graciously accepts chin scratches.", "emoji": "🐈"},
    "golden_retriever": {"name": "Golden Retriever", "type": "normal", "rarity": "uncommon", "base_stats": {"hp": 70, "attack": 60, "defense": 60, "speed": 45}, "moves": ["bite", "fetch", "headbutt", "body_slam"], "evolution": None, "description": "Scientifically proven to be perfect in every way.",            "emoji": "🐕"},
    "border_collie":{"name": "Border Collie",  "type": "normal", "rarity": "uncommon", "base_stats": {"hp": 55, "attack": 65, "defense": 50, "speed": 70}, "moves": ["bite", "lunge", "pounce", "body_slam"],           "evolution": None, "description": "Needs a job or will redecorate your home unilaterally.",      "emoji": "🐕‍🦺"},
    "chinchilla":   {"name": "Chinchilla",     "type": "normal", "rarity": "uncommon", "base_stats": {"hp": 40, "attack": 45, "defense": 50, "speed": 80}, "moves": ["scratch", "gnaw", "quick_strike", "pounce"],      "evolution": None, "description": "The softest creature alive. Jumps to absurd heights.",         "emoji": "🐭"},
    # ---- Real animals — Rare ----
    "maine_coon":   {"name": "Maine Coon",     "type": "normal", "rarity": "rare",     "base_stats": {"hp": 70, "attack": 70, "defense": 70, "speed": 55}, "moves": ["scratch", "pounce", "body_slam", "fetch"],        "evolution": None, "description": "Dog-like loyalty wrapped in magnificent fur.",                 "emoji": "🐈‍⬛"},
    "german_shepherd": {"name": "German Shepherd", "type": "normal", "rarity": "rare", "base_stats": {"hp": 75, "attack": 80, "defense": 65, "speed": 60}, "moves": ["bite", "headbutt", "lunge", "body_slam"],         "evolution": None, "description": "Noble, fiercely loyal, and slightly dramatic.",               "emoji": "🐺"},
    "flemish_giant":{"name": "Flemish Giant",  "type": "normal", "rarity": "rare",     "base_stats": {"hp": 80, "attack": 65, "defense": 75, "speed": 40}, "moves": ["headbutt", "gnaw", "body_slam", "nuzzle"],        "evolution": None, "description": "A rabbit the size of a toddler. Surprisingly chill.",         "emoji": "🐰"},
}


def get_species(species_id: str) -> dict | None:
    return SPECIES.get(species_id)


def get_species_by_rarity(rarity: str) -> list[str]:
    """Return species IDs that match the given rarity and are NOT evolved forms."""
    evolved_ids = set()
    for sp in SPECIES.values():
        if sp.get("evolution") and sp["evolution"].get("into"):
            evolved_ids.add(sp["evolution"]["into"])
    return [
        sid for sid, sp in SPECIES.items()
        if sp["rarity"] == rarity and sid not in evolved_ids
    ]


def get_move(move_id: str) -> dict | None:
    return MOVES.get(move_id)
