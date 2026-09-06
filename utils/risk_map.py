"""Classic-Risk-inspired world map for the territory-conquest game.

Pure data + a couple of helpers. No game state lives here — the engine
(utils/risk_game.py) owns ownership/army counts; this module only describes the
*world*: 42 territories across 6 continents with the classic adjacency graph and
continent bonus values.

Each territory carries normalized centroid coordinates ``(x, y)`` in ``0..1`` so
the Discord Activity client can position army counters / labels on whatever map
image it renders (origin top-left, x→right, y→down).

Exports:
  TERRITORIES : dict[slug -> {"name", "continent", "adj": [slug,...], "x", "y"}]
  CONTINENTS  : dict[slug -> {"name", "bonus": int, "members": [slug,...]}]
  adjacent(a, b) -> bool

The adjacency graph is the faithful classic-Risk graph, including the map-edge
wraps (alaska↔kamchatka, brazil↔north_africa, etc.). Adjacency is declared once
per territory and made symmetric at import time (a defensive _symmetrize pass),
and the tests independently assert full symmetry + connectivity.
"""

from __future__ import annotations

# Continent bonus values are the classic Risk numbers.
CONTINENTS: dict[str, dict] = {
    "north_america": {"name": "North America", "bonus": 5, "members": [
        "alaska", "northwest_territory", "greenland", "alberta", "ontario",
        "quebec", "western_us", "eastern_us", "central_america",
    ]},
    "south_america": {"name": "South America", "bonus": 2, "members": [
        "venezuela", "peru", "brazil", "argentina",
    ]},
    "europe": {"name": "Europe", "bonus": 5, "members": [
        "iceland", "scandinavia", "great_britain", "northern_europe",
        "western_europe", "southern_europe", "ukraine",
    ]},
    "africa": {"name": "Africa", "bonus": 3, "members": [
        "north_africa", "egypt", "east_africa", "congo", "south_africa",
        "madagascar",
    ]},
    "asia": {"name": "Asia", "bonus": 7, "members": [
        "ural", "siberia", "yakutsk", "kamchatka", "irkutsk", "mongolia",
        "japan", "afghanistan", "china", "middle_east", "india", "siam",
    ]},
    "australia": {"name": "Australia", "bonus": 2, "members": [
        "indonesia", "new_guinea", "western_australia", "eastern_australia",
    ]},
}

# Raw declaration: slug -> (display name, continent, [neighbors], x, y).
# Coordinates are eyeballed normalized centroids on a standard equirectangular
# Risk board (good enough for placing labels; the client can refine).
_RAW: dict[str, tuple] = {
    # ── North America ──────────────────────────────────────────────────────
    "alaska": ("Alaska", "north_america",
               ["northwest_territory", "alberta", "kamchatka"], 0.06, 0.18),
    "northwest_territory": ("Northwest Territory", "north_america",
                            ["alaska", "alberta", "ontario", "greenland"], 0.15, 0.16),
    "greenland": ("Greenland", "north_america",
                  ["northwest_territory", "ontario", "quebec", "iceland"], 0.30, 0.10),
    "alberta": ("Alberta", "north_america",
                ["alaska", "northwest_territory", "ontario", "western_us"], 0.13, 0.26),
    "ontario": ("Ontario", "north_america",
                ["alberta", "northwest_territory", "greenland", "quebec",
                 "western_us", "eastern_us"], 0.20, 0.27),
    "quebec": ("Quebec", "north_america",
               ["ontario", "greenland", "eastern_us"], 0.27, 0.26),
    "western_us": ("Western United States", "north_america",
                   ["alberta", "ontario", "eastern_us", "central_america"], 0.14, 0.36),
    "eastern_us": ("Eastern United States", "north_america",
                   ["western_us", "ontario", "quebec", "central_america"], 0.22, 0.38),
    "central_america": ("Central America", "north_america",
                        ["western_us", "eastern_us", "venezuela"], 0.16, 0.47),
    # ── South America ──────────────────────────────────────────────────────
    "venezuela": ("Venezuela", "south_america",
                  ["central_america", "peru", "brazil"], 0.23, 0.55),
    "peru": ("Peru", "south_america",
             ["venezuela", "brazil", "argentina"], 0.24, 0.66),
    "brazil": ("Brazil", "south_america",
               ["venezuela", "peru", "argentina", "north_africa"], 0.30, 0.64),
    "argentina": ("Argentina", "south_america",
                  ["peru", "brazil"], 0.26, 0.78),
    # ── Europe ─────────────────────────────────────────────────────────────
    "iceland": ("Iceland", "europe",
                ["greenland", "great_britain", "scandinavia"], 0.40, 0.16),
    "scandinavia": ("Scandinavia", "europe",
                    ["iceland", "great_britain", "northern_europe", "ukraine"], 0.48, 0.13),
    "great_britain": ("Great Britain", "europe",
                      ["iceland", "scandinavia", "northern_europe",
                       "western_europe"], 0.40, 0.24),
    "northern_europe": ("Northern Europe", "europe",
                        ["great_britain", "scandinavia", "ukraine",
                         "southern_europe", "western_europe"], 0.48, 0.24),
    "western_europe": ("Western Europe", "europe",
                       ["great_britain", "northern_europe", "southern_europe",
                        "north_africa"], 0.43, 0.33),
    "southern_europe": ("Southern Europe", "europe",
                        ["western_europe", "northern_europe", "ukraine",
                         "middle_east", "egypt", "north_africa"], 0.50, 0.33),
    "ukraine": ("Ukraine", "europe",
                ["scandinavia", "northern_europe", "southern_europe",
                 "ural", "afghanistan", "middle_east"], 0.57, 0.22),
    # ── Africa ─────────────────────────────────────────────────────────────
    "north_africa": ("North Africa", "africa",
                     ["brazil", "western_europe", "southern_europe", "egypt",
                      "east_africa", "congo"], 0.45, 0.50),
    "egypt": ("Egypt", "africa",
              ["north_africa", "southern_europe", "middle_east", "east_africa"], 0.52, 0.47),
    "east_africa": ("East Africa", "africa",
                    ["egypt", "north_africa", "congo", "south_africa",
                     "madagascar", "middle_east"], 0.55, 0.58),
    "congo": ("Congo", "africa",
              ["north_africa", "east_africa", "south_africa"], 0.50, 0.64),
    "south_africa": ("South Africa", "africa",
                     ["congo", "east_africa", "madagascar"], 0.52, 0.74),
    "madagascar": ("Madagascar", "africa",
                   ["east_africa", "south_africa"], 0.60, 0.74),
    # ── Asia ───────────────────────────────────────────────────────────────
    "ural": ("Ural", "asia",
             ["ukraine", "siberia", "china", "afghanistan"], 0.63, 0.20),
    "siberia": ("Siberia", "asia",
                ["ural", "yakutsk", "irkutsk", "mongolia", "china"], 0.70, 0.16),
    "yakutsk": ("Yakutsk", "asia",
                ["siberia", "kamchatka", "irkutsk"], 0.78, 0.12),
    "kamchatka": ("Kamchatka", "asia",
                  ["yakutsk", "irkutsk", "mongolia", "japan", "alaska"], 0.88, 0.15),
    "irkutsk": ("Irkutsk", "asia",
                ["siberia", "yakutsk", "kamchatka", "mongolia"], 0.76, 0.20),
    "mongolia": ("Mongolia", "asia",
                 ["siberia", "irkutsk", "kamchatka", "japan", "china"], 0.78, 0.26),
    "japan": ("Japan", "asia",
              ["kamchatka", "mongolia"], 0.90, 0.30),
    "afghanistan": ("Afghanistan", "asia",
                    ["ukraine", "ural", "china", "india", "middle_east"], 0.64, 0.30),
    "china": ("China", "asia",
              ["ural", "siberia", "mongolia", "afghanistan", "india",
               "siam"], 0.74, 0.34),
    "middle_east": ("Middle East", "asia",
                    ["ukraine", "afghanistan", "india", "southern_europe",
                     "egypt", "east_africa"], 0.60, 0.40),
    "india": ("India", "asia",
              ["middle_east", "afghanistan", "china", "siam"], 0.70, 0.44),
    "siam": ("Siam", "asia",
             ["india", "china", "indonesia"], 0.78, 0.46),
    # ── Australia ──────────────────────────────────────────────────────────
    "indonesia": ("Indonesia", "australia",
                  ["siam", "new_guinea", "western_australia"], 0.82, 0.58),
    "new_guinea": ("New Guinea", "australia",
                   ["indonesia", "western_australia", "eastern_australia"], 0.90, 0.58),
    "western_australia": ("Western Australia", "australia",
                          ["indonesia", "new_guinea", "eastern_australia"], 0.84, 0.72),
    "eastern_australia": ("Eastern Australia", "australia",
                          ["new_guinea", "western_australia"], 0.92, 0.72),
}


def _build() -> dict[str, dict]:
    territories: dict[str, dict] = {}
    for slug, (name, continent, adj, x, y) in _RAW.items():
        territories[slug] = {
            "name": name,
            "continent": continent,
            "adj": list(adj),
            "x": x,
            "y": y,
        }
    # Defensive symmetrize: if A lists B, ensure B lists A.
    for slug, t in territories.items():
        for nb in t["adj"]:
            if nb not in territories:
                raise ValueError(f"{slug} references unknown neighbor {nb!r}")
            back = territories[nb]["adj"]
            if slug not in back:
                back.append(slug)
    # Stable ordering of adjacency lists for deterministic output.
    for t in territories.values():
        t["adj"].sort()
    return territories


TERRITORIES: dict[str, dict] = _build()


def adjacent(a: str, b: str) -> bool:
    """True if territories ``a`` and ``b`` share a border."""
    t = TERRITORIES.get(a)
    return bool(t) and b in t["adj"]
