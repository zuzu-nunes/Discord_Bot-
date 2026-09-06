"""Curated word bank for the Codenames-style word game.

Classic Codenames vibe: common single-word nouns that carry multiple meanings,
so a single clue can plausibly point at several of them (BANK, MERCURY, SPRING,
CASINO, DRAGON, SERVER...). A handful of Discord/gaming-flavored words are mixed
in for table flavor. Curated (not generated) so games are deterministic and
testable.

Export: WORDS — a list of unique, uppercase, single-token strings.
"""

from __future__ import annotations

_RAW: list[str] = [
    # Classic ambiguous nouns (multiple meanings make for good clues)
    "BANK", "MERCURY", "SPRING", "CASINO", "DRAGON", "SERVER", "BUG", "CRANE",
    "FALL", "PALM", "FAIR", "PITCH", "PLATE", "DUCK", "TABLE", "BATTERY",
    "BOND", "STRING", "CHANGE", "PRESS", "SCREEN", "SLIP", "STICK", "TRUNK",
    "CHEST", "RING", "BOLT", "ROW", "PIN", "PUPIL", "RULER", "SCALE", "SEAL",
    "SPELL", "STAR", "STATE", "STRAW", "TICK", "WAVE", "WELL", "YARD", "BAT",
    "BEAM", "BERRY", "BLOCK", "BOARD", "BOOM", "BOW", "BRUSH", "BUCK", "BUTTON",
    "CABLE", "CAP", "CAST", "CELL", "CHAIN", "CHARGE", "CHIP", "CLUB", "COMPOUND",
    "CONTRACT", "COTTON", "COURT", "COVER", "CRASH", "CROWN", "CURRENT", "DECK",
    "DICE", "DISK", "DRAFT", "DRILL", "DROP", "EYE", "FACE", "FIELD", "FILE",
    "FIRE", "FISH", "FLAT", "FLY", "FOOT", "FORCE", "FORK", "FRAME", "GAME",
    "GAS", "GEAR", "GLASS", "GRACE", "GREEN", "GUARD", "HAND", "HEAD", "HEART",
    "HOOK", "HORN", "ICE", "IRON", "JACK", "JAM", "JET", "KEY", "KING", "KNIGHT",
    "LAP", "LEAD", "LIGHT", "LINE", "LINK", "LOCK", "LOG", "MAIL", "MARCH",
    "MARK", "MASS", "MATCH", "MINE", "MINT", "MISS", "MOLE", "MOUNT", "MOUSE",
    "NAIL", "NEEDLE", "NET", "NIGHT", "NOTE", "NUT", "ORGAN", "PACK", "PAD",
    "PAGE", "PARK", "PART", "PATCH", "PEN", "PIPE", "PLANT", "PLAY", "POINT",
    "POLE", "POOL", "PORT", "POST", "POUND", "POWER", "PUMP", "PUNCH", "QUEEN",
    "RACKET", "RAIL", "RANGE", "RECORD", "REST", "RICE", "RIGHT", "ROCK", "ROLL",
    "ROOT", "ROPE", "RUST", "SACK", "SAW", "SCRATCH", "SECOND", "SHADOW",
    "SHARP", "SHEET", "SHELL", "SHIP", "SHOCK", "SHOE", "SHOT", "SIGN", "SINK",
    "SIZE", "SKETCH", "SLIDE", "SLUG", "SNAP", "SOLE", "SOUND", "SPACE", "SPARK",
    "SPEAKER", "SPIKE", "SPINE", "SPOT", "SPRAY", "SQUARE", "STAFF", "STAGE",
    "STAMP", "STAND", "STEM", "STEP", "STITCH", "STOCK", "STORY", "STREAM",
    "SUIT", "SWING", "SWITCH", "TANK", "TAP", "TEMPLE", "TENDER", "THUMB",
    "TIE", "TIP", "TOAST", "TOKEN", "TONE", "TOOTH", "TORCH", "TOWER", "TRACK",
    "TRAIN", "TRAP", "TREAD", "TRIP", "TUBE", "TURN", "VAN", "VAULT", "WAGON",
    "WATCH", "WHIP", "WIND", "WING", "WIRE", "WOOD", "WORM", "WRENCH",
    # People / roles / professions
    "ANGEL", "AUTHOR", "DANCER", "DOCTOR", "DRIVER", "GHOST", "GIANT", "HERO",
    "HUNTER", "JUDGE", "KNIGHT", "MASTER", "NINJA", "NURSE", "PILOT", "PIRATE",
    "PRINCE", "ROBOT", "SCIENTIST", "SOLDIER", "SPY", "THIEF", "WIZARD",
    # Places / geography
    "AFRICA", "AMAZON", "ATLANTIS", "BEACH", "BERLIN", "BRIDGE", "CAPITAL",
    "CHINA", "CHURCH", "CITY", "COUNTRY", "DESERT", "EGYPT", "EUROPE", "FOREST",
    "GREECE", "HOLLYWOOD", "INDIA", "ISLAND", "JUPITER", "LONDON", "MARS",
    "MEXICO", "MOON", "MOSCOW", "MUSEUM", "OASIS", "OCEAN", "PARIS", "PLANET",
    "ROME", "SCHOOL", "SPACE", "STATION", "THEATER", "TOKYO", "VALLEY", "WORLD",
    # Animals
    "ANT", "BEAR", "BEE", "BIRD", "CAT", "COW", "CROW", "DEER", "DINOSAUR",
    "DOG", "DOLPHIN", "EAGLE", "ELEPHANT", "FOX", "FROG", "HAWK", "HORSE",
    "KIWI", "LION", "LIZARD", "OCTOPUS", "OWL", "PENGUIN", "RABBIT", "SHARK",
    "SNAKE", "SPIDER", "TIGER", "TURTLE", "WHALE", "WOLF",
    # Objects / tools / things
    "ANCHOR", "ARROW", "BELL", "BOOT", "BOTTLE", "BUCKET", "CAMERA", "CANDLE",
    "CHAIR", "CLOCK", "COMB", "COMPASS", "CROSS", "DIAMOND", "DRESS", "ENGINE",
    "FAN", "FENCE", "GLOVE", "HAMMER", "HELMET", "KETTLE", "LADDER", "LAMP",
    "LASER", "LENS", "MAGNET", "MAP", "MASK", "MEDAL", "MICROPHONE", "MIRROR",
    "MISSILE", "NAPKIN", "PARACHUTE", "PEARL", "PENCIL", "PIANO", "PILLOW",
    "POTION", "PUZZLE", "QUILT", "RADIO", "ROCKET", "SADDLE", "SCISSORS",
    "SHIELD", "SHOVEL", "SKULL", "SPOON", "SWORD", "TELESCOPE", "TENT",
    "TROPHY", "UMBRELLA", "VACUUM", "WHISTLE",
    # Food / drink / nature
    "APPLE", "BREAD", "BUTTER", "CANDY", "CHEESE", "CHOCOLATE", "COFFEE",
    "COOKIE", "CREAM", "EGG", "GRAPE", "HONEY", "LEMON", "MAPLE", "MELON",
    "MUSHROOM", "ONION", "PEPPER", "PIE", "PIZZA", "PUMPKIN", "SALT", "SOUP",
    "SUGAR", "TEA", "TOMATO", "WINE",
    # Concepts / abstract / misc
    "ALIEN", "ATOM", "CARBON", "CARNIVAL", "CIRCLE", "CIRCUS", "CLOUD", "COMET",
    "CYCLE", "DEATH", "DEGREE", "DREAM", "ECHO", "EMBER", "FEVER", "FLOOD",
    "FORTUNE", "GENIUS", "HOLIDAY", "LUCK", "MAGIC", "MAMMOTH", "MAZE", "MYTH",
    "NEBULA", "NOVEL", "OLIVE", "OPERA", "ORBIT", "PALACE", "PARADE", "PHOENIX",
    "PLAGUE", "PRESSURE", "PRISM", "PYRAMID", "RAINBOW", "RIDDLE", "SATELLITE",
    "SHADOW", "SLED", "SLOTH", "SMUGGLER", "SPRINT", "STORM", "SUNSET",
    "THUNDER", "TORNADO", "TREASURE", "TUNNEL", "VOLCANO", "VOYAGE", "ZOMBIE",
    # Discord / gaming flavored
    "AVATAR", "BOOST", "CHANNEL", "COMBO", "CONSOLE", "CONTROLLER", "COOLDOWN",
    "EMOJI", "GUILD", "HEALER", "LAG", "LEVEL", "LOADOUT", "LOBBY", "LOOT",
    "MEME", "MINION", "MOD", "NITRO", "NOOB", "PATCH", "PING", "PIXEL",
    "PORTAL", "QUEST", "RAID", "RESPAWN", "ROLE", "STREAK", "STREAMER", "TANK",
    "TROLL", "WARP", "WIDGET",
]


def _dedupe_upper(words: list[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for w in words:
        u = w.strip().upper()
        if u and u not in seen:
            seen.add(u)
            out.append(u)
    return out


WORDS: list[str] = _dedupe_upper(_RAW)
