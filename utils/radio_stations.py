"""Seed radio station definitions for the Radio cog.

Each station is backed by a full-station mix uploaded to YouTube. Stations are
resolved lazily: the first time someone tunes in, the Radio cog runs the
``query`` through a yt-dlp flat search, picks the longest plausible upload and
caches the result in ``data/radio_stations.json`` (so nothing here hardcodes a
video ID that could go stale).

Custom stations imported from YouTube playlists live in the same JSON file,
not here — this module is only the built-in GTA / Saints Row lineup.

Station fields:
    name     Display name shown in embeds.
    game     Grouping label ("GTA V" / "GTA IV" / "Saints Row 2" /
             "Saints Row: The Third").
    genre    Short human description of the format.
    aliases  Extra names accepted by ``!radio <station>`` matching.
    query    YouTube search used to find the full-station mix.

Five Saints Row stations appear in both SR2 and SR3 (GenX, KRhyme, K12,
Klassic, The Mix) with different tracklists. The games write their names in
opposite orders ("89.0 Generation X" vs "GenX 89"), so the names stay
distinct; each also carries one alias starting with the bare shared word so
``!radio genx`` prompts to disambiguate instead of silently picking one.
"""

SEED_STATIONS: dict[str, dict] = {
    # ── GTA V ─────────────────────────────────────────────────────────
    "nonstoppop": {
        "name": "Non-Stop-Pop FM",
        "game": "GTA V",
        "genre": "Pop / dance hits",
        "aliases": ["nonstop", "nsp", "pop"],
        "query": "GTA V Non Stop Pop FM full radio station",
    },
    "lossantosrock": {
        "name": "Los Santos Rock Radio",
        "game": "GTA V",
        "genre": "Classic rock",
        "aliases": ["lsrr", "rock radio", "classic rock"],
        "query": "GTA V Los Santos Rock Radio full radio station",
    },
    "radiolossantos": {
        "name": "Radio Los Santos",
        "game": "GTA V",
        "genre": "Modern hip-hop",
        "aliases": ["rls"],
        "query": "GTA V Radio Los Santos full radio station",
    },
    "westcoastclassics": {
        "name": "West Coast Classics",
        "game": "GTA V",
        "genre": "Classic west coast hip-hop",
        "aliases": ["wcc", "west coast"],
        "query": "GTA V West Coast Classics full radio station",
    },
    "channelx": {
        "name": "Channel X",
        "game": "GTA V",
        "genre": "Punk / hardcore",
        "aliases": ["punk"],
        "query": "GTA V Channel X full radio station",
    },
    "rebelradio": {
        "name": "Rebel Radio",
        "game": "GTA V",
        "genre": "Country / rockabilly",
        "aliases": ["rebel", "country"],
        "query": "GTA V Rebel Radio full radio station",
    },
    "eastlos": {
        "name": "East Los FM",
        "game": "GTA V",
        "genre": "Latin / Mexican",
        "aliases": ["east los"],
        "query": "GTA V East Los FM full radio station",
    },
    "space": {
        "name": "Space 103.2",
        "game": "GTA V",
        "genre": "Funk / boogie",
        "aliases": ["space 103", "funk"],
        "query": "GTA V Space 103.2 full radio station",
    },
    "flylo": {
        "name": "FlyLo FM",
        "game": "GTA V",
        "genre": "Electronic / IDM (Flying Lotus)",
        "aliases": ["flying lotus"],
        "query": "GTA V FlyLo FM full radio station",
    },
    "lowdown": {
        "name": "The Lowdown 91.1",
        "game": "GTA V",
        "genre": "Classic soul / disco",
        "aliases": ["soul"],
        "query": "GTA V The Lowdown 91.1 full radio station",
    },
    "mirrorpark": {
        "name": "Radio Mirror Park",
        "game": "GTA V",
        "genre": "Indie / synth-pop",
        "aliases": ["mirror park", "indie"],
        "query": "GTA V Radio Mirror Park full radio station",
    },
    "vinewood": {
        "name": "Vinewood Boulevard Radio",
        "game": "GTA V",
        "genre": "Alt / garage rock",
        "aliases": ["vbr"],
        "query": "GTA V Vinewood Boulevard Radio full radio station",
    },
    "soulwax": {
        "name": "Soulwax FM",
        "game": "GTA V",
        "genre": "Electro / house",
        "aliases": [],
        "query": "GTA V Soulwax FM full radio station",
    },
    "blueark": {
        "name": "The Blue Ark",
        "game": "GTA V",
        "genre": "Reggae / dancehall / dub",
        "aliases": ["blue ark", "reggae"],
        "query": "GTA V Blue Ark FM full radio station",
    },
    "worldwide": {
        "name": "WorldWide FM",
        "game": "GTA V",
        "genre": "Chill / jazz-funk / global",
        "aliases": ["wwfm"],
        "query": "GTA V WorldWide FM full radio station",
    },
    "thelab": {
        "name": "The Lab",
        "game": "GTA V",
        "genre": "Hip-hop (Alchemist & Oh No)",
        "aliases": ["lab"],
        "query": "GTA V The Lab full radio station",
    },
    "blonded": {
        "name": "blonded Los Santos 97.8",
        "game": "GTA V",
        "genre": "Frank Ocean's station",
        "aliases": ["frank ocean"],
        "query": "GTA V blonded Los Santos 97.8 full radio station",
    },
    "ifruit": {
        "name": "iFruit Radio",
        "game": "GTA V",
        "genre": "Modern rap / trap",
        "aliases": ["trap"],
        "query": "GTA V iFruit Radio full radio station",
    },
    "kult": {
        "name": "Kult FM",
        "game": "GTA V",
        "genre": "Alt rock / post-punk",
        "aliases": [],
        "query": "GTA V Kult FM full radio station",
    },
    "musiclocker": {
        "name": "The Music Locker",
        "game": "GTA V",
        "genre": "House / techno / disco",
        "aliases": ["music locker"],
        "query": "GTA V Music Locker Radio full radio station",
    },

    # ── GTA IV ────────────────────────────────────────────────────────
    "thebeat": {
        "name": "The Beat 102.7",
        "game": "GTA IV",
        "genre": "Hip-hop / rap",
        "aliases": ["beat"],
        "query": "GTA IV The Beat 102.7 full radio station",
    },
    "theclassics": {
        "name": "The Classics 104.1",
        "game": "GTA IV",
        "genre": "Classic hip-hop",
        "aliases": ["classics"],
        "query": "GTA IV The Classics 104.1 full radio station",
    },
    "electrochoc": {
        "name": "Electro-Choc",
        "game": "GTA IV",
        "genre": "Electro house / dance",
        "aliases": ["electro"],
        "query": "GTA IV Electro-Choc full radio station",
    },
    "fusion": {
        "name": "Fusion FM",
        "game": "GTA IV",
        "genre": "Jazz fusion",
        "aliases": [],
        "query": "GTA IV Fusion FM full radio station",
    },
    "if99": {
        "name": "IF99 - International Funk",
        "game": "GTA IV",
        "genre": "Funk / afrobeat",
        "aliases": ["international funk"],
        "query": "GTA IV IF99 International Funk full radio station",
    },
    "jazznation": {
        "name": "Jazz Nation Radio 108.5",
        "game": "GTA IV",
        "genre": "Jazz",
        "aliases": ["jnr", "jazz"],
        "query": "GTA IV Jazz Nation Radio 108.5 full radio station",
    },
    "k109": {
        "name": "K109 The Studio",
        "game": "GTA IV",
        "genre": "Disco",
        "aliases": ["studio", "disco"],
        "query": "GTA IV K109 The Studio full radio station",
    },
    "lchc": {
        "name": "Liberty City Hardcore",
        "game": "GTA IV",
        "genre": "Hardcore punk / metal",
        "aliases": ["hardcore"],
        "query": "GTA IV Liberty City Hardcore LCHC full radio station",
    },
    "libertyrock": {
        "name": "Liberty Rock Radio 97.8",
        "game": "GTA IV",
        "genre": "Classic rock",
        "aliases": ["lrr"],
        "query": "GTA IV Liberty Rock Radio 97.8 full radio station",
    },
    "massiveb": {
        "name": "Massive B Soundsystem 96.9",
        "game": "GTA IV",
        "genre": "Dancehall / reggae",
        "aliases": ["massive b"],
        "query": "GTA IV Massive B Soundsystem 96.9 full radio station",
    },
    "radiobroker": {
        "name": "Radio Broker",
        "game": "GTA IV",
        "genre": "Indie rock",
        "aliases": ["broker"],
        "query": "GTA IV Radio Broker full radio station",
    },
    "sanjuan": {
        "name": "San Juan Sounds",
        "game": "GTA IV",
        "genre": "Latin / reggaeton",
        "aliases": ["san juan"],
        "query": "GTA IV San Juan Sounds full radio station",
    },
    "thejourney": {
        "name": "The Journey",
        "game": "GTA IV",
        "genre": "Ambient / electronic",
        "aliases": ["journey", "ambient"],
        "query": "GTA IV The Journey full radio station",
    },
    "tuffgong": {
        "name": "Tuff Gong Radio",
        "game": "GTA IV",
        "genre": "Bob Marley / reggae",
        "aliases": ["tuff gong", "marley"],
        "query": "GTA IV Tuff Gong Radio full radio station",
    },
    "vladivostok": {
        "name": "Vladivostok FM",
        "game": "GTA IV",
        "genre": "Eastern European pop",
        "aliases": ["vlad"],
        "query": "GTA IV Vladivostok FM full radio station",
    },
    "ramjam": {
        "name": "RamJam FM",
        "game": "GTA IV",
        "genre": "Jungle / drum & bass (TBoGT)",
        "aliases": ["jungle"],
        "query": "GTA IV RamJam FM full radio station",
    },
    "vicecityfm": {
        "name": "Vice City FM",
        "game": "GTA IV",
        "genre": "80s pop (TBoGT)",
        "aliases": ["vcfm", "80s"],
        "query": "GTA IV Vice City FM full radio station",
    },

    # ── Saints Row 2 ──────────────────────────────────────────────────
    # Skipped: My Radio 85.5 (custom playlist), the police/FBI dispatch
    # channels, and 89.0 Ultor FM (a post-mission re-skin of Generation X
    # with the same tracklist).
    "sr2genx": {
        "name": "89.0 Generation X",
        "game": "Saints Row 2",
        "genre": "Modern rock",
        "aliases": ["generation x", "genx 89 0", "sr2 genx"],
        "query": "Saints Row 2 89.0 Generation X full radio station",
    },
    "sr2krhyme": {
        "name": "95.4 KRhyme FM",
        "game": "Saints Row 2",
        "genre": "Hip-hop / rap",
        "aliases": ["krhyme fm", "sr2 krhyme"],
        "query": "Saints Row 2 95.4 KRhyme FM full radio station",
    },
    "sr2k12": {
        "name": "97.6 K12 FM",
        "game": "Saints Row 2",
        "genre": "Electronic / dance",
        "aliases": ["k12 fm", "sr2 k12"],
        "query": "Saints Row 2 97.6 K12 FM full radio station",
    },
    "funk984": {
        "name": "Funk 98.4",
        "game": "Saints Row 2",
        "genre": "Rare funk / soul",
        "aliases": ["funk 98", "sr2 funk"],
        "query": "Saints Row 2 Funk 98.4 full radio station",
    },
    "underground": {
        "name": "99.0 The Underground",
        "game": "Saints Row 2",
        "genre": "College radio / indie",
        "aliases": ["the underground", "underground 99"],
        "query": "Saints Row 2 99.0 The Underground full radio station",
    },
    "sr2klassic": {
        "name": "102.4 Klassic FM",
        "game": "Saints Row 2",
        "genre": "Classical",
        "aliases": ["klassic fm", "sr2 klassic"],
        "query": "Saints Row 2 102.4 Klassic FM full radio station",
    },
    "fourtwenty": {
        "name": "103.6 420 FM",
        "game": "Saints Row 2",
        "genre": "Jamaican / dub",
        "aliases": ["420", "420 fm", "jamaican"],
        "query": "Saints Row 2 103.6 420 FM full radio station",
    },
    "ezzzy": {
        "name": "105.0 Ezzzy FM",
        "game": "Saints Row 2",
        "genre": "Easy listening",
        "aliases": ["ezzzy fm", "easy listening"],
        "query": "Saints Row 2 105.0 Ezzzy FM full radio station",
    },
    "theworld": {
        "name": "105.0 The World",
        "game": "Saints Row 2",
        "genre": "Eclectic world music",
        "aliases": ["the world", "world music"],
        "query": "Saints Row 2 105.0 The World full radio station",
    },
    "krunch": {
        "name": "The Krunch 106.66",
        "game": "Saints Row 2",
        "genre": "Hair / glam metal",
        "aliases": ["the krunch", "krunch 106"],
        "query": "Saints Row 2 The Krunch 106.66 full radio station",
    },
    "sr2mix": {
        "name": "107.77 The Mix FM",
        "game": "Saints Row 2",
        "genre": "80s pop and rock",
        "aliases": ["the mix fm", "sr2 mix"],
        "query": "Saints Row 2 107.77 The Mix FM full radio station",
    },

    # ── Saints Row: The Third ─────────────────────────────────────────
    # Skipped: Mixtape (custom playlist).
    "sr3genx": {
        "name": "GenX 89",
        "game": "Saints Row: The Third",
        "genre": "Modern rock",
        "aliases": ["sr3 genx"],
        "query": "Saints Row The Third GenX 89 full radio station",
    },
    "sr3krhyme": {
        "name": "KRhyme 95.4",
        "game": "Saints Row: The Third",
        "genre": "Hip-hop / rap",
        "aliases": ["sr3 krhyme"],
        "query": "Saints Row The Third KRhyme 95.4 full radio station",
    },
    "sr3k12": {
        "name": "K12 97.6",
        "game": "Saints Row: The Third",
        "genre": "Electronic / dubstep",
        "aliases": ["sr3 k12"],
        "query": "Saints Row The Third K12 97.6 full radio station",
    },
    "sr3klassic": {
        "name": "Klassic 102.4",
        "game": "Saints Row: The Third",
        "genre": "Classical / opera",
        "aliases": ["sr3 klassic"],
        "query": "Saints Row The Third Klassic 102.4 full radio station",
    },
    "kabron": {
        "name": "Kabron 104.2",
        "game": "Saints Row: The Third",
        "genre": "Urban Latin / reggaeton",
        "aliases": ["kabron 104", "reggaeton"],
        "query": "Saints Row The Third Kabron 104.2 full radio station",
    },
    "adultswim": {
        "name": "Adult Swim WDDTCPDG",
        "game": "Saints Row: The Third",
        "genre": "Adult Swim / Cartoon Network",
        "aliases": ["adult swim", "wddtcpdg"],
        "query": "Saints Row The Third Adult Swim radio station full",
    },
    "theblood": {
        "name": "106.66 The Blood",
        "game": "Saints Row: The Third",
        "genre": "Hard rock / metal",
        "aliases": ["the blood", "blood"],
        "query": "Saints Row The Third 106.66 The Blood full radio station",
    },
    "sr3mix": {
        "name": "The Mix 107.77",
        "game": "Saints Row: The Third",
        "genre": "80s and 90s pop and rock",
        "aliases": ["sr3 mix"],
        "query": "Saints Row The Third The Mix 107.77 full radio station",
    },
}
