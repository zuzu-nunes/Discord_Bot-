// GENERATED from utils/risk_map.py — do not edit by hand.
// Regenerate with the python snippet in that module's history if the map changes.

export interface RiskTerritory { name: string; continent: string; adj: string[]; x: number; y: number }
export interface RiskContinent { name: string; bonus: number; members: string[] }

export const TERRITORIES: Record<string, RiskTerritory> = {
  "alaska": {
    "name": "Alaska",
    "continent": "north_america",
    "adj": [
      "alberta",
      "kamchatka",
      "northwest_territory"
    ],
    "x": 0.06,
    "y": 0.18
  },
  "northwest_territory": {
    "name": "Northwest Territory",
    "continent": "north_america",
    "adj": [
      "alaska",
      "alberta",
      "greenland",
      "ontario"
    ],
    "x": 0.15,
    "y": 0.16
  },
  "greenland": {
    "name": "Greenland",
    "continent": "north_america",
    "adj": [
      "iceland",
      "northwest_territory",
      "ontario",
      "quebec"
    ],
    "x": 0.3,
    "y": 0.1
  },
  "alberta": {
    "name": "Alberta",
    "continent": "north_america",
    "adj": [
      "alaska",
      "northwest_territory",
      "ontario",
      "western_us"
    ],
    "x": 0.13,
    "y": 0.26
  },
  "ontario": {
    "name": "Ontario",
    "continent": "north_america",
    "adj": [
      "alberta",
      "eastern_us",
      "greenland",
      "northwest_territory",
      "quebec",
      "western_us"
    ],
    "x": 0.2,
    "y": 0.27
  },
  "quebec": {
    "name": "Quebec",
    "continent": "north_america",
    "adj": [
      "eastern_us",
      "greenland",
      "ontario"
    ],
    "x": 0.27,
    "y": 0.26
  },
  "western_us": {
    "name": "Western United States",
    "continent": "north_america",
    "adj": [
      "alberta",
      "central_america",
      "eastern_us",
      "ontario"
    ],
    "x": 0.14,
    "y": 0.36
  },
  "eastern_us": {
    "name": "Eastern United States",
    "continent": "north_america",
    "adj": [
      "central_america",
      "ontario",
      "quebec",
      "western_us"
    ],
    "x": 0.22,
    "y": 0.38
  },
  "central_america": {
    "name": "Central America",
    "continent": "north_america",
    "adj": [
      "eastern_us",
      "venezuela",
      "western_us"
    ],
    "x": 0.16,
    "y": 0.47
  },
  "venezuela": {
    "name": "Venezuela",
    "continent": "south_america",
    "adj": [
      "brazil",
      "central_america",
      "peru"
    ],
    "x": 0.23,
    "y": 0.55
  },
  "peru": {
    "name": "Peru",
    "continent": "south_america",
    "adj": [
      "argentina",
      "brazil",
      "venezuela"
    ],
    "x": 0.24,
    "y": 0.66
  },
  "brazil": {
    "name": "Brazil",
    "continent": "south_america",
    "adj": [
      "argentina",
      "north_africa",
      "peru",
      "venezuela"
    ],
    "x": 0.3,
    "y": 0.64
  },
  "argentina": {
    "name": "Argentina",
    "continent": "south_america",
    "adj": [
      "brazil",
      "peru"
    ],
    "x": 0.26,
    "y": 0.78
  },
  "iceland": {
    "name": "Iceland",
    "continent": "europe",
    "adj": [
      "great_britain",
      "greenland",
      "scandinavia"
    ],
    "x": 0.4,
    "y": 0.16
  },
  "scandinavia": {
    "name": "Scandinavia",
    "continent": "europe",
    "adj": [
      "great_britain",
      "iceland",
      "northern_europe",
      "ukraine"
    ],
    "x": 0.48,
    "y": 0.13
  },
  "great_britain": {
    "name": "Great Britain",
    "continent": "europe",
    "adj": [
      "iceland",
      "northern_europe",
      "scandinavia",
      "western_europe"
    ],
    "x": 0.4,
    "y": 0.24
  },
  "northern_europe": {
    "name": "Northern Europe",
    "continent": "europe",
    "adj": [
      "great_britain",
      "scandinavia",
      "southern_europe",
      "ukraine",
      "western_europe"
    ],
    "x": 0.48,
    "y": 0.24
  },
  "western_europe": {
    "name": "Western Europe",
    "continent": "europe",
    "adj": [
      "great_britain",
      "north_africa",
      "northern_europe",
      "southern_europe"
    ],
    "x": 0.43,
    "y": 0.33
  },
  "southern_europe": {
    "name": "Southern Europe",
    "continent": "europe",
    "adj": [
      "egypt",
      "middle_east",
      "north_africa",
      "northern_europe",
      "ukraine",
      "western_europe"
    ],
    "x": 0.5,
    "y": 0.33
  },
  "ukraine": {
    "name": "Ukraine",
    "continent": "europe",
    "adj": [
      "afghanistan",
      "middle_east",
      "northern_europe",
      "scandinavia",
      "southern_europe",
      "ural"
    ],
    "x": 0.57,
    "y": 0.22
  },
  "north_africa": {
    "name": "North Africa",
    "continent": "africa",
    "adj": [
      "brazil",
      "congo",
      "east_africa",
      "egypt",
      "southern_europe",
      "western_europe"
    ],
    "x": 0.45,
    "y": 0.5
  },
  "egypt": {
    "name": "Egypt",
    "continent": "africa",
    "adj": [
      "east_africa",
      "middle_east",
      "north_africa",
      "southern_europe"
    ],
    "x": 0.52,
    "y": 0.47
  },
  "east_africa": {
    "name": "East Africa",
    "continent": "africa",
    "adj": [
      "congo",
      "egypt",
      "madagascar",
      "middle_east",
      "north_africa",
      "south_africa"
    ],
    "x": 0.55,
    "y": 0.58
  },
  "congo": {
    "name": "Congo",
    "continent": "africa",
    "adj": [
      "east_africa",
      "north_africa",
      "south_africa"
    ],
    "x": 0.5,
    "y": 0.64
  },
  "south_africa": {
    "name": "South Africa",
    "continent": "africa",
    "adj": [
      "congo",
      "east_africa",
      "madagascar"
    ],
    "x": 0.52,
    "y": 0.74
  },
  "madagascar": {
    "name": "Madagascar",
    "continent": "africa",
    "adj": [
      "east_africa",
      "south_africa"
    ],
    "x": 0.6,
    "y": 0.74
  },
  "ural": {
    "name": "Ural",
    "continent": "asia",
    "adj": [
      "afghanistan",
      "china",
      "siberia",
      "ukraine"
    ],
    "x": 0.63,
    "y": 0.2
  },
  "siberia": {
    "name": "Siberia",
    "continent": "asia",
    "adj": [
      "china",
      "irkutsk",
      "mongolia",
      "ural",
      "yakutsk"
    ],
    "x": 0.7,
    "y": 0.16
  },
  "yakutsk": {
    "name": "Yakutsk",
    "continent": "asia",
    "adj": [
      "irkutsk",
      "kamchatka",
      "siberia"
    ],
    "x": 0.78,
    "y": 0.12
  },
  "kamchatka": {
    "name": "Kamchatka",
    "continent": "asia",
    "adj": [
      "alaska",
      "irkutsk",
      "japan",
      "mongolia",
      "yakutsk"
    ],
    "x": 0.88,
    "y": 0.15
  },
  "irkutsk": {
    "name": "Irkutsk",
    "continent": "asia",
    "adj": [
      "kamchatka",
      "mongolia",
      "siberia",
      "yakutsk"
    ],
    "x": 0.76,
    "y": 0.2
  },
  "mongolia": {
    "name": "Mongolia",
    "continent": "asia",
    "adj": [
      "china",
      "irkutsk",
      "japan",
      "kamchatka",
      "siberia"
    ],
    "x": 0.78,
    "y": 0.26
  },
  "japan": {
    "name": "Japan",
    "continent": "asia",
    "adj": [
      "kamchatka",
      "mongolia"
    ],
    "x": 0.9,
    "y": 0.3
  },
  "afghanistan": {
    "name": "Afghanistan",
    "continent": "asia",
    "adj": [
      "china",
      "india",
      "middle_east",
      "ukraine",
      "ural"
    ],
    "x": 0.64,
    "y": 0.3
  },
  "china": {
    "name": "China",
    "continent": "asia",
    "adj": [
      "afghanistan",
      "india",
      "mongolia",
      "siam",
      "siberia",
      "ural"
    ],
    "x": 0.74,
    "y": 0.34
  },
  "middle_east": {
    "name": "Middle East",
    "continent": "asia",
    "adj": [
      "afghanistan",
      "east_africa",
      "egypt",
      "india",
      "southern_europe",
      "ukraine"
    ],
    "x": 0.6,
    "y": 0.4
  },
  "india": {
    "name": "India",
    "continent": "asia",
    "adj": [
      "afghanistan",
      "china",
      "middle_east",
      "siam"
    ],
    "x": 0.7,
    "y": 0.44
  },
  "siam": {
    "name": "Siam",
    "continent": "asia",
    "adj": [
      "china",
      "india",
      "indonesia"
    ],
    "x": 0.78,
    "y": 0.46
  },
  "indonesia": {
    "name": "Indonesia",
    "continent": "australia",
    "adj": [
      "new_guinea",
      "siam",
      "western_australia"
    ],
    "x": 0.82,
    "y": 0.58
  },
  "new_guinea": {
    "name": "New Guinea",
    "continent": "australia",
    "adj": [
      "eastern_australia",
      "indonesia",
      "western_australia"
    ],
    "x": 0.9,
    "y": 0.58
  },
  "western_australia": {
    "name": "Western Australia",
    "continent": "australia",
    "adj": [
      "eastern_australia",
      "indonesia",
      "new_guinea"
    ],
    "x": 0.84,
    "y": 0.72
  },
  "eastern_australia": {
    "name": "Eastern Australia",
    "continent": "australia",
    "adj": [
      "new_guinea",
      "western_australia"
    ],
    "x": 0.92,
    "y": 0.72
  }
};

export const CONTINENTS: Record<string, RiskContinent> = {
  "north_america": {
    "name": "North America",
    "bonus": 5,
    "members": [
      "alaska",
      "alberta",
      "central_america",
      "eastern_us",
      "greenland",
      "northwest_territory",
      "ontario",
      "quebec",
      "western_us"
    ]
  },
  "south_america": {
    "name": "South America",
    "bonus": 2,
    "members": [
      "argentina",
      "brazil",
      "peru",
      "venezuela"
    ]
  },
  "europe": {
    "name": "Europe",
    "bonus": 5,
    "members": [
      "great_britain",
      "iceland",
      "northern_europe",
      "scandinavia",
      "southern_europe",
      "ukraine",
      "western_europe"
    ]
  },
  "africa": {
    "name": "Africa",
    "bonus": 3,
    "members": [
      "congo",
      "east_africa",
      "egypt",
      "madagascar",
      "north_africa",
      "south_africa"
    ]
  },
  "asia": {
    "name": "Asia",
    "bonus": 7,
    "members": [
      "afghanistan",
      "china",
      "india",
      "irkutsk",
      "japan",
      "kamchatka",
      "middle_east",
      "mongolia",
      "siam",
      "siberia",
      "ural",
      "yakutsk"
    ]
  },
  "australia": {
    "name": "Australia",
    "bonus": 2,
    "members": [
      "eastern_australia",
      "indonesia",
      "new_guinea",
      "western_australia"
    ]
  }
};
