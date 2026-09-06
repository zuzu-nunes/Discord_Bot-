"""Five-letter word bank for Daily Wordle.

Two distinct sets, mirroring the real game:

* ``WORDLE_ANSWERS`` — the curated, common words eligible to be *the daily
  answer*. The daily word is selected deterministically from this list by date.
* ``WORDLE_VALID_GUESSES`` — the much larger dictionary of words accepted *as a
  guess*. Loaded from ``wordle_guesses.txt`` (the canonical Wordle allowed-guess
  list, ~14.8k words). Every answer is guaranteed to be a member.

Use ``is_valid_guess()`` to gate input so players can only enter real words,
just like the real Wordle.
"""

import os

WORDLE_WORDS = [
    "about", "above", "abuse", "actor", "acute", "admit", "adopt", "adult",
    "after", "again", "agent", "agree", "ahead", "alarm", "album", "alert",
    "alien", "align", "alike", "alive", "alley", "allow", "alone", "along",
    "alter", "among", "angel", "anger", "angle", "angry", "anime", "ankle",
    "apart", "apple", "apply", "arena", "argue", "arise", "armor", "array",
    "aside", "asset", "avoid", "award", "aware", "awful", "badge", "badly",
    "baker", "basic", "basis", "beach", "began", "begin", "being", "belly",
    "bench", "birth", "black", "blade", "blame", "bland", "blank", "blast",
    "blaze", "bleed", "blend", "bless", "blind", "blink", "bliss", "block",
    "blood", "bloom", "blown", "blues", "bluff", "blunt", "board", "boast",
    "bonus", "boost", "booth", "bound", "brain", "brand", "brave", "bread",
    "break", "breed", "brick", "bride", "brief", "bring", "broad", "broke",
    "brown", "brush", "build", "burst", "buyer", "cabin", "cable", "camel",
    "candy", "cargo", "carry", "catch", "cause", "cease", "chain", "chair",
    "chalk", "chaos", "charm", "chart", "chase", "cheap", "check", "cheek",
    "cheer", "chess", "chest", "chief", "child", "chill", "china", "choir",
    "chunk", "civic", "claim", "clash", "class", "clean", "clear", "clerk",
    "click", "cliff", "climb", "cling", "clock", "clone", "close", "cloth",
    "cloud", "clown", "coach", "coast", "color", "comet", "comic", "coral",
    "count", "court", "cover", "crack", "craft", "crane", "crash", "crawl",
    "crazy", "cream", "creek", "crews", "crime", "cross", "crowd", "crown",
    "cruel", "crush", "curve", "cycle", "daily", "dance", "debut", "decay",
    "delay", "delta", "dense", "depot", "depth", "derby", "devil", "diary",
    "dirty", "donor", "doubt", "draft", "drain", "drake", "drama", "drank",
    "drawn", "dream", "dress", "dried", "drift", "drill", "drink", "drive",
    "drone", "drove", "drown", "dusty", "dying", "eager", "eagle", "early",
    "earth", "eight", "elder", "elect", "elite", "email", "empty", "enemy",
    "enjoy", "enter", "entry", "equal", "equip", "error", "essay", "event",
    "every", "exact", "exams", "exist", "extra", "fable", "faith", "false",
    "fancy", "fatal", "fault", "feast", "fence", "fever", "fiber", "field",
    "fifth", "fifty", "fight", "final", "first", "flame", "flash", "fleet",
    "flesh", "float", "flood", "floor", "flour", "fluid", "flush", "focal",
    "focus", "force", "forge", "forth", "forum", "found", "frame", "frank",
    "fraud", "fresh", "front", "frost", "froze", "fruit", "funds", "funny",
    "ghost", "giant", "given", "gland", "glass", "globe", "gloom", "glory",
    "glove", "going", "grace", "grade", "grain", "grand", "grant", "graph",
    "grasp", "grass", "grave", "great", "green", "greet", "grief", "grill",
    "grind", "groan", "gross", "group", "grove", "grown", "guard", "guess",
    "guest", "guide", "guilt", "habit", "happy", "harsh", "haunt", "heart",
    "heavy", "hence", "herbs", "honey", "honor", "horse", "hotel", "house",
    "human", "humor", "hurry", "ideal", "image", "imply", "index", "indie",
    "inner", "input", "intro", "irony", "ivory", "jewel", "joint", "joker",
    "judge", "juice", "juicy", "jumbo", "knack", "kneel", "knife",
    "knock", "known", "label", "labor", "lance", "large", "laser", "later",
    "laugh", "layer", "learn", "lease", "least", "leave", "legal", "lemon",
    "level", "light", "limit", "linen", "liver", "local", "logic", "login",
    "loose", "lover", "lower", "loyal", "lucky", "lunch", "lunar", "lying",
    "magic", "major", "maker", "manor", "march", "marry", "match", "mayor",
    "medal", "media", "mercy", "merit", "metal", "meter", "might", "miner",
    "minor", "minus", "mixed", "model", "money", "month", "moral", "mount",
    "mouse", "mouth", "movie", "music", "naked", "nasty", "naval", "nerve",
    "never", "night", "noble", "noise", "north", "noted", "novel", "nurse",
    "nylon", "occur", "ocean", "offer", "often", "olive", "onset", "opera",
    "orbit", "order", "organ", "other", "ought", "outer", "owner", "oxide",
    "ozone", "paint", "panel", "panic", "paper", "party", "pasta", "paste",
    "patch", "pause", "peace", "pearl", "penny", "phase", "phone", "photo",
    "piano", "piece", "pilot", "pinch", "pixel", "pizza", "place", "plain",
    "plane", "plant", "plate", "plaza", "plead", "pluck", "plumb", "plume",
    "point", "polar", "pound", "power", "press", "price", "pride", "prime",
    "print", "prior", "prize", "probe", "prone", "proof", "prose", "proud",
    "prove", "proxy", "pulse", "punch", "pupil", "purse", "queen", "query",
    "quest", "queue", "quick", "quiet", "quota", "quote", "radar", "radio",
    "raise", "rally", "ranch", "range", "rapid", "ratio", "reach", "ready",
    "realm", "rebel", "reign", "relax", "relay", "rider", "ridge", "rifle",
    "right", "rigid", "risky", "rival", "river", "robin", "robot", "rocky",
    "rogue", "roman", "rough", "round", "route", "royal", "rugby", "ruler",
    "rural", "sadly", "saint", "salad", "sauce", "scale", "scare", "scene",
    "scope", "score", "scout", "screw", "seeds", "seize", "sense", "serve",
    "seven", "shade", "shake", "shall", "shame", "shape", "share", "shark",
    "sharp", "sheet", "shelf", "shell", "shift", "shine", "shirt", "shock",
    "shoot", "shore", "short", "shout", "sight", "since", "sixty", "sized",
    "skill", "skull", "slash", "sleep", "slice", "slide", "slope", "smart",
    "smell", "smile", "smoke", "snake", "solar", "solid", "solve", "sorry",
    "sound", "south", "space", "spare", "spark", "speak", "speed", "spend",
    "spice", "spine", "spite", "split", "spoke", "spoon", "sport", "spray",
    "squad", "stack", "staff", "stage", "stain", "stake", "stale", "stall",
    "stamp", "stand", "stark", "start", "state", "stays", "steak", "steal",
    "steam", "steel", "steep", "steer", "stern", "stick", "stiff", "still",
    "stock", "stone", "stood", "store", "storm", "story", "stove", "strap",
    "straw", "strip", "stuck", "study", "stuff", "style", "sugar", "suite",
    "sunny", "super", "surge", "swamp", "swear", "sweep", "sweet", "swept",
    "swift", "swing", "sword", "table", "taste", "teach", "tears", "teeth",
    "tempo", "thank", "theme", "thick", "thing", "think", "third", "those",
    "three", "threw", "throw", "thumb", "tight", "timer", "tired", "title",
    "today", "token", "total", "touch", "tough", "tower", "toxic", "trace",
    "track", "trade", "trail", "train", "trait", "trash", "treat", "trend",
    "trial", "tribe", "trick", "tried", "troop", "truck", "truly", "trump",
    "trunk", "trust", "truth", "tumor", "tuned", "twist", "ultra", "under",
    "union", "unite", "unity", "until", "upper", "upset", "urban", "usage",
    "usual", "utter", "vague", "valid", "value", "valve", "vault", "venue",
    "verse", "video", "vigor", "viral", "virus", "visit", "vital", "vivid",
    "vocal", "voice", "voter", "waste", "watch", "water", "weary", "weigh",
    "weird", "wheat", "wheel", "where", "which", "while", "white", "whole",
    "whose", "width", "witch", "woman", "world", "worry", "worse", "worst",
    "worth", "would", "wound", "wrist", "write", "wrong", "wrote", "yacht",
    "yield", "young", "youth",
]

# De-duplicate and uppercase
_seen = set()
WORDLE_ANSWERS = []
for _w in WORDLE_WORDS:
    _up = _w.upper()
    if _up not in _seen and len(_up) == 5 and _up.isalpha():
        _seen.add(_up)
        WORDLE_ANSWERS.append(_up)
del _seen, _w, _up


def _load_valid_guesses() -> frozenset:
    """Load the allowed-guess dictionary (uppercased). Every answer is folded in
    so the daily word is always a legal guess even if the file ever drifts."""
    path = os.path.join(os.path.dirname(__file__), "wordle_guesses.txt")
    words = set(WORDLE_ANSWERS)
    try:
        with open(path, encoding="utf-8") as fh:
            for line in fh:
                word = line.strip().upper()
                if len(word) == 5 and word.isalpha():
                    words.add(word)
    except OSError:
        # Missing/unreadable dictionary — fall back to answers-only so the game
        # still runs (just stricter than real Wordle) rather than crashing.
        pass
    return frozenset(words)


WORDLE_VALID_GUESSES = _load_valid_guesses()


def is_valid_guess(word: str) -> bool:
    """True if ``word`` is a real 5-letter word accepted as a guess."""
    return word.strip().upper() in WORDLE_VALID_GUESSES
