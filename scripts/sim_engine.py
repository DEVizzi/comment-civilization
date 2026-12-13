#!/usr/bin/env python3
"""Module 3: 7-Day Cave Era & 49-Day Forever Multi-Season Simulation Engine (@CommentCiv).

Timeline (49 days per season = 7 Eras x 7 Days, infinite seasonal rollover):
  Week 1 (Days 1-7):   Cave Era       (daily micro-unlocks: cave -> fire -> clothes -> huts -> wheel -> crisis/tools -> evolution)
  Week 2 (Days 8-14):  Bronze Age     (clay homes, farming, river boats, obelisk/temple)
  Week 3 (Days 15-21): Classical Age  (marble pillars, aqueduct, colosseum, stone roads)
  Week 4 (Days 22-28): Medieval Age   (castles, knights, markets, Day 27 Plague Crisis)
  Week 5 (Days 29-35): Industrial Age (factories, steam rails, brick cities, electricity)
  Week 6 (Days 36-42): Modern Age     (skyscrapers, highways, tech HQs)
  Week 7 (Days 43-49): Space Age      (neon towers, rocket launchpad, Day 49 launch to next biome)

Seasonal Biomes:
  Season 1: Earth -> Season 2: Mars Colony -> Season 3: Ocean World ->
  Season 4: Frostpunk Ice Age -> Season 5: Sky Islands (cycles forever).

Natural TTS: never emits raw `@Name` in spoken script strings so `edge-tts` never says "at name".
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import sys
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parent.parent
DEFAULT_STATE_PATH = ROOT_DIR / "state" / "world_state.json"
DEFAULT_EVENTS_PATH = ROOT_DIR / "tmp" / "daily_events.json"
DEFAULT_PLAN_PATH = ROOT_DIR / "tmp" / "episode_plan.json"

PLAZA_X = 1200
PLAZA_Y = 1200
SEASON_LENGTH_DAYS = 70
MOON_SEASON_LENGTH_DAYS = 35
DEFAULT_PLANET_SEASON_DAYS = 49

# Daily rotating cinematography, choreography, lighting, and narrative-angle presets so consecutive
# Shorts/Reels NEVER look, open, or move identically (anti-repetitive-content & thumbnail variety).
EPISODE_CAMERA_STYLES: tuple[str, ...] = (
    "newcomer_closeup_pullout",
    "harbor_coast_swoop",
    "quadrant_flyover",
    "landmark_crane_push",
    "rival_duo_glide",
    "high_island_plunge",
)
EPISODE_CHOREOGRAPHY_STYLES: tuple[str, ...] = (
    "plaza_festival",
    "neighbor_visits",
    "harbor_promenade",
    "work_commute",
    "buddy_caravans",
    "island_explorers",
)
EPISODE_LIGHTING_MOODS: tuple[str, ...] = (
    "golden_sunrise",
    "crisp_morning",
    "sunlit_afternoon",
    "amber_sunset",
    "twilight_lanterns",
    "emerald_breeze",
)
EPISODE_STORY_ANGLES: tuple[str, ...] = (
    "newcomer_spotlight",
    "crown_rivalry",
    "neighborhood_tour",
    "builder_showcase",
    "milestone_countdown",
    "era_transformation",
)


def choose_episode_camera_style(
    season: int,
    day: int,
    *,
    is_empty_launch: bool = False,
    is_season_finale: bool = False,
    has_battle: bool = False,
    has_huts: bool = True,
) -> str:
    """Picks a distinct daily opening camera framing so thumbnails & first 3s never repeat."""
    if is_empty_launch:
        return "high_island_plunge"
    if is_season_finale:
        return "landmark_crane_push"
    if has_battle:
        return "rival_duo_glide"
    if not has_huts:
        cave_styles = ("newcomer_closeup_pullout", "landmark_crane_push", "rival_duo_glide", "high_island_plunge")
        return cave_styles[(int(season) * 5 + int(day)) % len(cave_styles)]
    return EPISODE_CAMERA_STYLES[(int(season) * 7 + int(day) - 1) % len(EPISODE_CAMERA_STYLES)]


def choose_episode_choreography(season: int, day: int) -> str:
    """Picks a distinct daily crowd movement theme so citizens behave differently every episode."""
    return EPISODE_CHOREOGRAPHY_STYLES[(int(season) * 11 + int(day) * 5 + 2) % len(EPISODE_CHOREOGRAPHY_STYLES)]


def choose_episode_lighting_mood(season: int, day: int) -> str:
    """Picks a distinct daily time-of-day lighting mood (Day 8 stays warm golden sunrise/afternoon)."""
    # Offset ensures consecutive days differ and Day 8 (Bronze dawn) stays warm sunlit.
    idx = (int(season) * 3 + int(day) * 5) % len(EPISODE_LIGHTING_MOODS)
    mood = EPISODE_LIGHTING_MOODS[idx]
    if int(day) == 8 and mood == "twilight_lanterns":
        return "golden_sunrise"
    return mood


def choose_episode_story_angle(season: int, day: int) -> str:
    """Picks a distinct daily storytelling angle for Milo's hook & title framing."""
    return EPISODE_STORY_ANGLES[(int(season) * 13 + int(day) * 3) % len(EPISODE_STORY_ANGLES)]

# Protected coordinate for the original Day 1 Cave / biome starter structure (never deleted during the season).
CAVE_X = PLAZA_X
CAVE_Y = PLAZA_Y - 125

# (season_name, starter_tech, start_year, landing_label)
SEASON_BIOMES: list[tuple[str, str, int, str]] = [
    ("Earth", "cave", -10000, "Original Cave"),
    ("Moon Base", "lunar_lander", 2100, "Lunar Lander"),
    ("Mars Colony", "crash_pod", 2140, "Landing Pad"),
    ("Ocean World", "raft", 2250, "Founder Atoll"),
    ("Frostpunk Ice Age", "generator", 1887, "Heat Core"),
    ("Sky Islands", "air_anchor", 2500, "Sky Dock"),
]

# 10 Eras x 7 Days = 70-Day Earth Season: (era_name, fallback_years_per_day)
ERAS_10: list[tuple[str, int]] = [
    ("Cave Era", 630),        # Days 1-7   (10,000 BC -> 6,200 BC Younger Dryas -> 8.2k Mini Ice Age)
    ("Bronze Age", 380),      # Days 8-14  (3,500 BC  -> 1,200 BC Sumer -> Bronze Age Collapse)
    ("Classical Age", 170),   # Days 15-21 (500 BC    -> 536 AD   Athens/Rome -> 536 AD Volcanic Winter)
    ("Medieval Age", 130),    # Days 22-28 (541 AD    -> 1347 AD  Justinian Plague -> The Black Death)
    ("Renaissance", 25),      # Days 29-35 (1440 AD   -> 1588 AD  Gutenberg Press -> Spanish Armada)
    ("Industrial Age", 25),   # Days 36-42 (1769 AD   -> 1918 AD  Watt Steam Engine -> 1918 Spanish Flu)
    ("Modern Age", 15),       # Days 43-49 (1931 AD   -> 2026 AD  Skyscrapers -> 2020 Pandemic -> 2026)
    ("Cyber Age", 4),         # Days 50-56 (2030 AD   -> 2054 AD  Near-future AI & Neon Grid -> EMP)
    ("Solarpunk Age", 4),     # Days 57-63 (2058 AD   -> 2082 AD  Vertical Forests -> Solar Drought)
    ("Space Age", 3),         # Days 64-70 (2086 AD   -> 2100 AD  Carrington Flare -> Moon Base Launch!)
]
# Backwards-compatible alias for tests/importers
ERAS_7: list[tuple[str, int]] = ERAS_10

# Exact real-world historical timeline for Season 1 Earth:
# day -> (year_int, concise_badge_label, spoken_historical_reference)
HISTORICAL_TIMELINE_70: dict[int, tuple[int, str, str]] = {
    # Week 1 — Cave Era (Last Ice Age -> 8.2-kiloyear Mini Ice Age)
    1: (-10000, "10,000 BC • Younger Dryas Cave", "Earth's Younger Dryas Ice Age"),
    2: (-9500, "First Fire & Snow Melt", "the dawn of the Gobekli Tepe era"),
    3: (-8500, "Holocene Thaw & Fur Clothes", "the great Holocene warming"),
    4: (-7500, "First Neolithic Huts", "the world's first villages like Jericho"),
    5: (-6800, "Early Rollers & Trade Trails", "the first Neolithic trade roads"),
    6: (-6300, "Flint Tools • 8.2k Freeze Warning", "the abrupt freeze of 6200 BC"),
    7: (-6200, "6,200 BC Mini Ice Age", "Earth's real 6200 BC cooling event"),
    # Week 2 — Bronze Age (Sumer -> Pyramids -> Bronze Age Collapse)
    8: (-3500, "Sumer • Wheel & Clay Cities", "ancient Sumer and the city of Uruk"),
    9: (-3200, "Cuneiform Script & Granaries", "the invention of writing in Mesopotamia"),
    10: (-3000, "Nile Sailboats • #TRADE vs #WAR", "the first sails on the Nile and Tigris"),
    11: (-2600, "Battle of the Bronze Gates", "the era of the Great Pyramid of Giza"),
    12: (-2100, "Great Ziggurat of Ur", "the monumental Ziggurat of Ur"),
    13: (-1900, "Tigris Flood Warning", "the great Mesopotamian river floods"),
    14: (-1200, "1,200 BC Great Flood Collapse", "the historic Bronze Age Collapse of 1200 BC"),
    # Week 3 — Classical Age (Athens -> Rome -> 536 AD Volcanic Winter)
    15: (-500, "Golden Age of Athens", "Classical Athens and the Parthenon era"),
    16: (-312, "312 BC • Roman Aqueduct", "Rome's first aqueduct, the Aqua Appia"),
    17: (80, "80 AD • Roman Colosseum", "the grand opening of the Roman Colosseum"),
    18: (106, "Imperial Arena Kings Duel", "Rome at its greatest imperial peak"),
    19: (165, "165 AD • Antonine Plague", "the historic Antonine Plague of 165 AD"),
    20: (476, "476 AD • Fall of Rome", "the fall of the Western Roman Empire"),
    21: (536, "536 AD • Volcanic Winter", "536 AD, the darkest volcanic year in history"),
    # Week 4 — Medieval Age (Justinian Plague -> Crusades -> 1347 Black Death)
    22: (541, "541 AD • Plague of Justinian", "the 541 AD Plague of Justinian"),
    23: (800, "800 AD • Guilds & Windmills", "Charlemagne's empire and medieval guilds"),
    24: (1066, "1066 AD • Stone Keeps & Abbeys", "the rise of towering stone castles in 1066"),
    25: (1191, "War of the Two Crowns", "the royal clashes of 1191 AD"),
    26: (1215, "1215 AD • Knights & Magna Carta", "the signing of the Magna Carta in 1215"),
    27: (1346, "1346 AD • Black Death Warning", "plague ships reaching port in 1346"),
    28: (1347, "1347 AD • The Black Death", "the Black Death pandemic of 1347 AD"),
    # Week 5 — Renaissance (Gutenberg -> Age of Sail -> 1588 Armada)
    29: (1440, "1440 AD • Gutenberg Press", "Gutenberg's printing press of 1440"),
    30: (1492, "1492 AD • Age of Galleons", "the Age of Discovery in 1492"),
    31: (1509, "1509 AD • Gilded Domes & Art", "the peak of Renaissance art and domes"),
    32: (1526, "Battle of the Golden Quay", "early Renaissance naval and cannon clashes"),
    33: (1543, "1543 AD • Star Observatory", "Copernicus publishing his solar model in 1543"),
    34: (1587, "1587 AD • Armada Spotted!", "warships massing on the horizon in 1587"),
    35: (1588, "1588 AD • Sea Raider Armada", "the great naval Armada clash of 1588 AD"),
    # Week 6 — Industrial Age (Steam -> Rail -> 1854 Cholera -> 1918 Spanish Flu)
    36: (1769, "1769 AD • Watt Steam Engine", "James Watt's steam engine of 1769"),
    37: (1825, "1825 AD • First Steam Railway", "the world's first public steam railway in 1825"),
    38: (1838, "1838 AD • Steamships & Bridges", "iron truss bridges and ocean paddle steamers"),
    39: (1854, "1854 AD • Cholera & Sewers", "London's 1854 Broad Street cholera outbreak"),
    40: (1879, "1879 AD • Electric Power Grid", "the incandescent light bulb and power grid"),
    41: (1903, "1903 AD • First Powered Flight", "the Wright brothers' first flight in 1903"),
    42: (1918, "1918 AD • Spanish Flu & Smog", "the 1918 Spanish Flu pandemic and coal smog"),
    # Week 7 — Modern Age (Skyscrapers -> Apollo 11 -> Web -> 2020 Pandemic -> 2026)
    43: (1931, "1931 AD • Glass Skyscrapers", "the Empire State skyscraper boom of 1931"),
    44: (1952, "1952 AD • Highways & Clean Air", "the 1952 Great Smog and modern highways"),
    45: (1969, "1969 AD • Apollo 11 Broadcast", "humanity's 1969 Apollo 11 Moon landing"),
    46: (1989, "1989 AD • World Wide Web", "the invention of the World Wide Web in 1989"),
    47: (2007, "2007 AD • Smartphone Skyline", "the 2007 smartphone revolution"),
    48: (2020, "2020 AD • Global Pandemic", "the 2020 global pandemic lockdown"),
    49: (2026, "2026 AD • Cat 5 Superstorm", "today's extreme 2026 superstorm"),
    # Week 8 — Cyber Age (2030 -> 2054 AD)
    50: (2030, "2030 AD • Cyber Neon Grid", "the dawn of autonomous neon cities"),
    51: (2034, "2034 AD • Maglev & Skimmers", "high-speed maglev river crossings"),
    52: (2038, "2038 AD • Holographic Arch", "city-wide holographic plaza arches"),
    53: (2042, "2042 AD • Drone Sky Swarms", "autonomous urban drone highways"),
    54: (2046, "2046 AD • Neural Data Cores", "quantum neural data monoliths"),
    55: (2050, "2050 AD • EMP Surge Warning", "severe geomagnetic grid warnings"),
    56: (2054, "2054 AD • Global EMP Blackout", "a planet-wide EMP grid blackout"),
    # Week 9 — Solarpunk Age (2058 -> 2082 AD)
    57: (2058, "2058 AD • Vertical Forests", "living emerald vertical forests"),
    58: (2062, "2062 AD • Wind & Solar Canals", "zero-carbon wind and solar canals"),
    59: (2066, "2066 AD • Sky Canopy Gardens", "rooftop biosphere sky gardens"),
    60: (2070, "2070 AD • Solar Petal Spires", "sun-tracking solar petal arcologies"),
    61: (2074, "2074 AD • Eco-Canal Catamarans", "crystal-pure restored waterways"),
    62: (2078, "2078 AD • Heatwave Warning", "a looming planetary heatwave"),
    63: (2082, "2082 AD • Heatwave Drought", "an intense solar heatwave drought"),
    # Week 10 — Space Age (2086 -> 2100 AD -> Moon Base!)
    64: (2086, "2086 AD • Lunar Launchpad", "the first lunar spaceport pad"),
    65: (2089, "2089 AD • Orbital Gantry", "the towering orbital launch gantry"),
    66: (2092, "2092 AD • Heavy Moon Booster", "the heavy-lift lunar booster stage"),
    67: (2094, "2094 AD • Artemis Crew Module", "the pressurized lunar crew capsule"),
    68: (2096, "2096 AD • Fueling & Hovercraft", "cryogenic lunar rocket fueling"),
    69: (2098, "2098 AD • Carrington Flare", "a Carrington-class coronal solar flare"),
    70: (2100, "2100 AD • Blast Off to Moon!", "humanity's permanent launch to the Moon"),
}

# Real-world historic epidemic/pandemic days on Season 1 Earth (rendered with medical/quarantine cues!)
EPIDEMIC_DAYS_EARTH: dict[int, str] = {
    19: "Antonine Plague (165 AD)",
    22: "Plague of Justinian (541 AD)",
    28: "The Black Death (1347 AD)",
    39: "Broad Street Cholera (1854 AD)",
    42: "Spanish Flu Pandemic (1918 AD)",
    48: "Global Pandemic (2020 AD)",
}

# Scheduled historic faction battle days in old eras (also triggered dynamically if #WAR wins a vote on Days 8-35)
BATTLE_TITLES_BY_DAY: dict[int, str] = {
    11: "Battle of the Bronze Gates",
    18: "Imperial Arena Kings Duel",
    25: "War of the Two Crowns",
    32: "Battle of the Golden Quay",
}

GREAT_WORKS_BY_ERA: dict[str, list[str]] = {
    "Cave Era": [
        "found the Sheltered Cave",
        "sparked the First Fire",
        "stitched Warm Fur Clothes",
        "raised the First Timber Hut",
        "carved the First Wooden Wheel",
        "knapped Sharp Stone Tools",
        "led the Tribe Through the Ice",
    ],
    "Bronze Age": [
        "forged the First Bronze Blade",
        "launched the First River Boat",
        "invented Cuneiform Script",
        "minted the First Gold Coin",
        "cast the Bronze Chariot",
        "raised the Sun Obelisk",
        "opened the Amber Road",
    ],
    "Classical Age": [
        "built the Grand Aqueduct",
        "raised the Marble Colosseum",
        "paved the Great Stone Road",
        "founded the High Academy",
        "charted the Mediterranean",
        "sculpted the Dawn Pillar",
        "drafted the First Republic",
    ],
    "Medieval Age": [
        "raised the Citadel Keep",
        "forged the Knight's Armor",
        "opened the Grand Market",
        "crowned the Realm Champion",
        "built the Abbey Spire",
        "brewed the Plague Cure",
        "built the Stone Watchbridge",
    ],
    "Renaissance": [
        "built the Printing Press",
        "launched the Golden Galleon",
        "built the Star Observatory",
        "raised the Grand Clocktower",
        "invented the Brass Compass",
        "painted the Dome Fresco",
        "repelled the Raider Armada",
    ],
    "Industrial Age": [
        "built the Steam Railway",
        "wired the First Power Grid",
        "raised the Iron Foundry",
        "launched the Paddle Steamer",
        "flew the First Biplane",
        "built the Steel Truss Bridge",
        "lit the First Gas Lamps",
    ],
    "Modern Age": [
        "lit the First Microchip",
        "raised the Glass Skyscraper",
        "wired the Global Network",
        "built the Central Park Plaza",
        "built the Bullet Highway",
        "opened the Metro Tech HQ",
        "built the Storm Seawall",
    ],
    "Cyber Age": [
        "booted the City A I Core",
        "lit the Neon Holo-Arch",
        "launched the Drone Grid",
        "built the Maglev Crossing",
        "forged the Quantum Link",
        "raised the Data Monolith",
        "shielded the Grid from EMP",
    ],
    "Solarpunk Age": [
        "planted the Vertical Forest",
        "opened the Solar Petal Spire",
        "built the Sky Wind Turbines",
        "purified the Eco Canal",
        "raised the Canopy Gardens",
        "launched the Solar Catamaran",
        "raised the Heatwave Shield",
    ],
    "Space Age": [
        "cleared the Lunar Launchpad",
        "built the Orbital Gantry",
        "forged the Moon Booster",
        "ignited the Fusion Core",
        "fueled the Artemis Stage",
        "charted the Lunar Orbit",
        "launched the Moon Rocket",
    ],
}

DISASTERS_BY_ERA: dict[str, str] = {
    "Cave Era": "Great Ice Age",
    "Bronze Age": "Great Flood",
    "Classical Age": "Volcanic Ashfall",
    "Medieval Age": "Black Death Plague",
    "Renaissance": "Sea Raider Armada",
    "Industrial Age": "1918 Flu & Iron Smog",
    "Modern Age": "Category Five Superstorm",
    "Cyber Age": "Global EMP Blackout",
    "Solarpunk Age": "Solar Heatwave Drought",
    "Space Age": "Coronal Solar Flare",
}

VOTE_ROTATION_BY_ERA: dict[str, list[tuple[str, str, str, str]]] = {
    "Cave Era": [
        ("#FARM", "#FORT", "Berry & Grain Patch", "Timber Palisade"),
        ("#HUNT", "#FIRE", "Hunter Camp", "Great Hearth"),
        ("#MINE", "#DOCK", "Flint Quarry", "Log Landing"),
    ],
    "Bronze Age": [
        ("#BOAT", "#TEMPLE", "River Boat Dock", "Sun Temple"),
        ("#FORGE", "#WALL", "Bronze Foundry", "Mudbrick Rampart"),
        ("#FARM", "#MARKET", "Irrigated Fields", "Amber Bazaar"),
    ],
    "Classical Age": [
        ("#AQUA", "#ARENA", "Marble Aqueduct", "Grand Colosseum"),
        ("#SENATE", "#PORT", "Marble Forum", "Trireme Harbor"),
        ("#ROAD", "#SCHOOL", "Imperial Highway", "Philosopher Hall"),
    ],
    "Medieval Age": [
        ("#CASTLE", "#MARKET", "High Keep", "Guild Market"),
        ("#MILL", "#WAR", "Windmill Fields", "Knight Barracks"),
        ("#PORT", "#BANK", "Caravel Yard", "Royal Treasury"),
    ],
    "Renaissance": [
        ("#SAIL", "#DOME", "Galleon Shipyard", "Gilded Basilica"),
        ("#ART", "#WAR", "Academy Gallery", "Cannon Bastion"),
        ("#CLOCK", "#BANK", "Clocktower Square", "Medici Vault"),
    ],
    "Industrial Age": [
        ("#RAIL", "#POWER", "Steam Rail Yard", "Dynamo Plant"),
        ("#MILL", "#LAB", "Brick Factory", "Inventors Lab"),
        ("#BRIDGE", "#PARK", "Steel Depot", "Emerald Park"),
    ],
    "Modern Age": [
        ("#TECH", "#METRO", "Tech HQ Campus", "Highway Hub"),
        ("#SOLAR", "#TOWER", "Solar Array", "Skyline Plaza"),
        ("#STADIUM", "#LAB", "Grand Arena", "Research Lab"),
    ],
    "Cyber Age": [
        ("#NEON", "#DRONE", "Holo-Arcade Plaza", "Drone Hangar"),
        ("#AI", "#SHIELD", "Neural Data Core", "EMP Bastion"),
        ("#MAGLEV", "#VAULT", "Maglev Terminal", "Quantum Vault"),
    ],
    "Solarpunk Age": [
        ("#FOREST", "#SOLAR", "Vertical Orchard", "Solar Petal Array"),
        ("#WIND", "#HYDRO", "Wind Turbine Ridge", "Aqua Conservatory"),
        ("#GARDEN", "#DOME", "Canopy Commons", "Bio-Shield Dome"),
    ],
    "Space Age": [
        ("#ROCKET", "#DOME", "Lunar Launchpad", "Orbital Biodome"),
        ("#FUSION", "#ORBIT", "Fusion Reactor", "Orbital Ring"),
        ("#MOON", "#WARP", "Artemis Hangar", "Starlight Relay"),
    ],
}

MONUMENT_TITLES_BY_ERA: dict[str, dict[str, str]] = {
    "Cave Era": {
        "statue": "Stone Monolith",
        "hospital": "Shaman Tent",
        "fountain": "Watering Hole",
        "library": "Stone Circle",
        "forum": "Tribal Totem",
        "observatory": "Sun Stones",
        "citadel": "Elder Cairn",
        "monolith": "Great Menhir",
    },
    "Bronze Age": {
        "statue": "Sun Obelisk",
        "hospital": "Healing Temple",
        "fountain": "Stone Well",
        "library": "Grand Granary",
        "forum": "Sun Plaza",
        "observatory": "Star Ziggurat",
        "citadel": "Bronze Citadel",
        "monolith": "Great Obelisk",
    },
    "Classical Age": {
        "statue": "Marble Pillar",
        "hospital": "Marble Bathhouse",
        "fountain": "Aqueduct Basin",
        "library": "Grand Library",
        "forum": "Marble Forum",
        "observatory": "Athena Dome",
        "citadel": "Acropolis Keep",
        "monolith": "Victory Arch",
    },
    "Medieval Age": {
        "statue": "Great Statue",
        "hospital": "Grand Hospital",
        "fountain": "Great Fountain",
        "library": "Royal Archive",
        "forum": "Guild Square",
        "observatory": "Bell Tower",
        "citadel": "High Castle",
        "monolith": "Crown Obelisk",
    },
    "Renaissance": {
        "statue": "Gilded Statue",
        "hospital": "Palazzo Clinic",
        "fountain": "Medici Fountain",
        "library": "Grand Gallery",
        "forum": "Compass Piazza",
        "observatory": "Star Observatory",
        "citadel": "Star Bastion",
        "monolith": "Grand Clocktower",
    },
    "Industrial Age": {
        "statue": "Bronze Statue",
        "hospital": "Metro Hospital",
        "fountain": "Civic Fountain",
        "library": "Central Library",
        "forum": "Exchange Hall",
        "observatory": "Iron Spire",
        "citadel": "Grand Foundry",
        "monolith": "Steam Monument",
    },
    "Modern Age": {
        "statue": "Glass Spire",
        "hospital": "Med Center",
        "fountain": "Skyline Fountain",
        "library": "Tech Museum",
        "forum": "Civic Plaza",
        "observatory": "Broadcast Tower",
        "citadel": "World Trade Hub",
        "monolith": "Steel Arch",
    },
    "Cyber Age": {
        "statue": "Holo-Monolith",
        "hospital": "Cyber-Med Bay",
        "fountain": "Neon Basin",
        "library": "Data Archive",
        "forum": "Neural Plaza",
        "observatory": "Signal Spire",
        "citadel": "Firewall Core",
        "monolith": "Quantum Obelisk",
    },
    "Solarpunk Age": {
        "statue": "Sun Tree Spire",
        "hospital": "Botanical Clinic",
        "fountain": "Lotus Spring",
        "library": "Seed Conservatory",
        "forum": "Canopy Forum",
        "observatory": "Solar Dome",
        "citadel": "Eco Arcology",
        "monolith": "Wind Monolith",
    },
    "Space Age": {
        "statue": "Star Obelisk",
        "hospital": "Bio-Med Dome",
        "fountain": "Hydro Fountain",
        "library": "Quantum Archive",
        "forum": "Artemis Plaza",
        "observatory": "Deep Space Dish",
        "citadel": "Lunar Command",
        "monolith": "Orbital Beacon",
    },
}

BUILDING_SPOKEN_BY_ERA: dict[str, dict[int, str]] = {
    "Cave Era": {1: "wooden hut", 2: "mud hut", 3: "longhouse", 4: "stone watchtower"},
    "Bronze Age": {1: "clay hut", 2: "clay home", 3: "ziggurat manor", 4: "obelisk tower"},
    "Classical Age": {1: "marble home", 2: "roman villa", 3: "temple manor", 4: "marble tower"},
    "Medieval Age": {1: "cottage", 2: "timber house", 3: "guild manor", 4: "stone castle"},
    "Renaissance": {1: "stucco house", 2: "palazzo", 3: "dome basilica", 4: "clock tower"},
    "Industrial Age": {1: "brick house", 2: "rowhouse", 3: "iron millhouse", 4: "foundry tower"},
    "Modern Age": {1: "studio home", 2: "glass condo", 3: "office tower", 4: "skyscraper"},
    "Cyber Age": {1: "neon pod", 2: "holo loft", 3: "data monolith", 4: "cyber spire"},
    "Solarpunk Age": {1: "eco cottage", 2: "garden villa", 3: "forest tower", 4: "solar arcology"},
    "Space Age": {1: "hab pod", 2: "lunar biodome", 3: "plasma tower", 4: "orbital spire"},
}

DISTRICT_SPOTS: list[tuple[int, int]] = [
    (660, 920),
    (1740, 920),
    (660, 1480),
    (1740, 1480),
    (560, 620),
    (1840, 620),
    (460, 1520),
    (1940, 1420),
]

POP_MILESTONES: list[tuple[int, str, str, int, int]] = [
    (10, "Grand Library", "library", PLAZA_X, PLAZA_Y + 210),
    (25, "Obsidian Forum", "forum", PLAZA_X - 335, PLAZA_Y - 210),
    (50, "Royal Observatory", "observatory", PLAZA_X + 335, PLAZA_Y - 210),
    (100, "Starlight Citadel", "citadel", PLAZA_X + 335, PLAZA_Y + 210),
    (200, "Eternal Monolith", "monolith", PLAZA_X - 335, PLAZA_Y + 210),
]


def _safe_path(path: Path) -> Path:
    resolved = path.resolve()
    root_str = str(ROOT_DIR.resolve()) + os.sep
    if str(resolved) == str(ROOT_DIR.resolve()) or str(resolved).startswith(root_str):
        return resolved
    import tempfile
    tmp_root = str(Path(tempfile.gettempdir()).resolve()) + os.sep
    if str(resolved).startswith(tmp_root):
        return resolved
    raise ValueError(f"Refusing path outside repository boundary: {path}")


def load_json(path: Path) -> dict[str, Any]:
    safe = _safe_path(path)
    with safe.open("r", encoding="utf-8") as fh:
        data = json.load(fh)
    if not isinstance(data, dict):
        raise ValueError(f"Expected JSON object in {safe}")
    return data


def save_json_atomic(path: Path, data: dict[str, Any]) -> None:
    safe = _safe_path(path)
    safe.parent.mkdir(parents=True, exist_ok=True)
    tmp_file = safe.with_suffix(safe.suffix + ".tmp")
    with tmp_file.open("w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=2, ensure_ascii=False)
        fh.write("\n")
    os.replace(tmp_file, safe)


def biome_for_season(season: int) -> tuple[str, str, int, str]:
    idx = (max(1, int(season)) - 1) % len(SEASON_BIOMES)
    return SEASON_BIOMES[idx]


def season_length_for_season(season: int) -> int:
    """Earth (S1) = 70 days (10 eras), Moon Base (S2) = 35 days (5 eras), Mars+ (S3+) = 49 days (7 eras)."""
    s = max(1, int(season))
    if s == 1:
        return SEASON_LENGTH_DAYS
    if s == 2:
        return MOON_SEASON_LENGTH_DAYS
    return DEFAULT_PLANET_SEASON_DAYS


def era_index_for_day(day: int, season_length: int = SEASON_LENGTH_DAYS) -> int:
    d = max(1, min(max(7, int(season_length)), int(day)))
    return min(len(ERAS_10) - 1, (d - 1) // 7)


def era_for_day(day: int, season: int = 1) -> tuple[str, int]:
    """Returns `(era_name, years_per_day)` for day 1..70 (10 Eras x 7 Days on Earth; mapped cleanly on off-world seasons)."""
    if int(season) == 2:
        # 35-day Moon Base stepping stone before Mars (5 eras x 7 days)
        moon_eras = (
            ("Cave Era", 2),        # Lunar Landing (Days 1-7)
            ("Industrial Age", 5),  # Crater Mining (Days 8-14)
            ("Modern Age", 5),      # Pressurized Domes (Days 15-21)
            ("Cyber Age", 6),       # Orbital Foundry (Days 22-28)
            ("Space Age", 8),       # Mars Starship Prep (Days 29-35)
        )
        return moon_eras[min(4, max(0, (max(1, int(day)) - 1) // 7))]
    return ERAS_10[era_index_for_day(day, season_length=SEASON_LENGTH_DAYS)]


def _monument_titles_for_era(era: str) -> dict[str, str]:
    return MONUMENT_TITLES_BY_ERA.get(era) or MONUMENT_TITLES_BY_ERA["Medieval Age"]


def _building_spoken_label(era: str, level: int) -> str:
    table = BUILDING_SPOKEN_BY_ERA.get(era) or BUILDING_SPOKEN_BY_ERA["Medieval Age"]
    return table.get(max(1, min(4, int(level))), "home")


def format_year_label(year: int) -> str:
    y = int(year)
    if y < 0:
        return f"{abs(y):,} BC"
    if y == 0:
        return "1 AD"
    return f"{y:,} AD"


def _district_label_for_tag(tag: str, era: str = "") -> str:
    upper = str(tag or "").strip().upper()
    if era and era in VOTE_ROTATION_BY_ERA:
        for opt_a, opt_b, label_a, label_b in VOTE_ROTATION_BY_ERA[era]:
            if upper == opt_a:
                return label_a
            if upper == opt_b:
                return label_b
    for entries in VOTE_ROTATION_BY_ERA.values():
        for opt_a, opt_b, label_a, label_b in entries:
            if upper == opt_a:
                return label_a
            if upper == opt_b:
                return label_b
    clean = upper.lstrip("#").title() or "Haven"
    return f"{clean} Quarter"


def _pick_next_vote(era: str, day: int, prev_a: str, prev_b: str) -> dict[str, Any]:
    pool = VOTE_ROTATION_BY_ERA.get(era) or VOTE_ROTATION_BY_ERA["Cave Era"]
    for offset in range(len(pool)):
        opt_a, opt_b, _, _ = pool[(day + offset) % len(pool)]
        if {opt_a.upper(), opt_b.upper()} != {prev_a.upper(), prev_b.upper()}:
            return {
                "prompt": f"Comment {opt_a} or {opt_b}",
                "option_a": opt_a,
                "option_b": opt_b,
                "votes_a": 0,
                "votes_b": 0,
            }
    opt_a, opt_b, _, _ = pool[0]
    return {
        "prompt": f"Comment {opt_a} or {opt_b}",
        "option_a": opt_a,
        "option_b": opt_b,
        "votes_a": 0,
        "votes_b": 0,
    }


def rank_citizens(citizens: dict[str, dict[str, Any]]) -> list[tuple[str, dict[str, Any]]]:
    """Ranks citizens by `total_comments + gold` (tie-breakers: comments, streak, earliest id)."""
    return sorted(
        [(k, c) for k, c in citizens.items() if isinstance(c, dict)],
        key=lambda item: (
            int(item[1].get("total_comments", 0)) + int(item[1].get("gold", 0)),
            int(item[1].get("total_comments", 0)),
            int(item[1].get("streak", 0)),
            -int(item[1].get("id", 999999)),
        ),
        reverse=True,
    )


def _upsert_monument(monuments: list[dict[str, Any]], slot: str, name: str, honoree: str, x: int, y: int, era: str, kind: str) -> dict[str, Any]:
    for m in monuments:
        if m.get("slot") == slot:
            m["name"] = name
            m["honoree"] = honoree
            m["kind"] = kind
            m["x"] = x
            m["y"] = y
            return m
    record = {
        "slot": slot,
        "kind": kind,
        "name": name,
        "honoree": honoree,
        "x": x,
        "y": y,
        "era_built": era,
    }
    monuments.append(record)
    return record


def _next_milestone(pop: int, era: str, day: int = 1) -> dict[str, Any]:
    if era in ("Cave Era", "Stone Age") and day <= 7:
        tiers = (5, 15, 25, 50, 100, 250, 500)
        target = next((t for t in tiers if pop < t), max(500, ((pop // 250) + 1) * 250))
        label = "Great Campfire" if day <= 2 else "Tribal Totem"
        return {"target": target, "current": pop, "label": label, "kind": "cave_milestone", "x": PLAZA_X, "y": PLAZA_Y}
    m_titles = _monument_titles_for_era(era)
    for target, label, kind, x, y in POP_MILESTONES:
        if pop < target:
            return {"target": target, "current": pop, "label": m_titles.get(kind, label), "kind": kind, "x": x, "y": y}
    top = POP_MILESTONES[-1]
    next_target = max(top[0], ((pop // 250) + 1) * 250) if pop >= top[0] else top[0]
    return {"target": next_target, "current": pop, "label": m_titles.get(top[2], top[1]), "kind": top[2], "x": top[3], "y": top[4]}


def _join_names(names: list[str]) -> str:
    clean = [n.strip() for n in names if n and n.strip()]
    if not clean:
        return ""
    if len(clean) == 1:
        return clean[0]
    if len(clean) == 2:
        return f"{clean[0]} and {clean[1]}"
    return ", ".join(clean[:-1]) + f", and {clean[-1]}"


def _ensure_prestige_fields(state: dict[str, Any]) -> None:
    """Backfills new multi-season top-level and per-citizen fields on older state files."""
    season = int(state.get("season", 1))
    b_name, _, _, _ = biome_for_season(season)
    state.setdefault("season", season)
    state.setdefault("season_name", b_name)
    state.setdefault("era_index", 0)
    state.setdefault("unlocked_techs", [])
    state.setdefault("hall_of_fame", [])
    state.setdefault("day1_snapshot_path", f"state/snapshots/s{season}_day1.png")
    for c in (state.get("citizens") or {}).values():
        if not isinstance(c, dict):
            continue
        c.setdefault("is_og", int(c.get("last_seen_day", 99)) <= 7)
        c.setdefault("seasons_survived", 1)
        c.setdefault("legacy_badges", [f"S{season} OG"] if c["is_og"] else [])
        c.setdefault("season_referrals", 0)


def perform_season_rollover(state: dict[str, Any]) -> dict[str, Any]:
    """Archives Day 49 Top 3 into `hall_of_fame`, preserves active Founders, and starts Season + 1."""
    _ensure_prestige_fields(state)
    old_season = int(state.get("season", 1))
    old_name = str(state.get("season_name") or biome_for_season(old_season)[0])
    citizens: dict[str, dict[str, Any]] = state.get("citizens") or {}
    ranked = rank_citizens(citizens)

    top3_names = [str(c["display_name"]) for _, c in ranked[:3]]
    emperor_name = top3_names[0] if top3_names else "Founder"
    if ranked:
        emp = ranked[0][1]
        emp_badge = f"S{old_season} EMPEROR"
        badges = list(emp.get("legacy_badges") or [])
        if emp_badge not in badges:
            badges.append(emp_badge)
        emp["legacy_badges"] = badges

    hof: list[dict[str, Any]] = state.setdefault("hall_of_fame", [])
    hof[:] = [h for h in hof if not (isinstance(h, dict) and int(h.get("season", -1)) == old_season)]
    hof.append({
        "season": old_season,
        "season_name": old_name,
        "top_3": top3_names,
    })

    # Keep active commenters from the final week; fallback to all active if none in final week.
    old_len = season_length_for_season(old_season)
    recent_active = {
        k: c for k, c in citizens.items()
        if isinstance(c, dict) and c.get("status") == "active" and int(c.get("last_seen_day", 0)) >= old_len - 6
    }
    if not recent_active:
        recent_active = {k: c for k, c in citizens.items() if isinstance(c, dict) and c.get("status") != "ruined"}

    new_season = old_season + 1
    new_len = season_length_for_season(new_season)
    new_name, starter_tech, start_year, landing_label = biome_for_season(new_season)
    founders: dict[str, dict[str, Any]] = {}
    for k, c in recent_active.items():
        updated = dict(c)
        updated["seasons_survived"] = int(updated.get("seasons_survived", 1)) + 1
        updated["is_og"] = True
        badges = list(updated.get("legacy_badges") or [])
        s_badge = f"S{new_season} OG"
        if s_badge not in badges:
            badges.append(s_badge)
        updated["legacy_badges"] = badges
        updated["building_level"] = 1
        if str(updated.get("house_type") or "").strip().lower() == "stone_burrow" or str(updated.get("material") or "").strip().lower() == "stone":
            updated["house_type"] = "stone_burrow"
            updated["material"] = "stone"
            updated["building_name"] = f"{updated['display_name']}'s Stone Burrow"
        else:
            updated["building_name"] = f"{updated['display_name']}'s Shelter"
        updated["gold"] = 0
        updated["season_referrals"] = 0
        updated["last_seen_day"] = 1
        updated["status"] = "active"
        updated.pop("fallen_day", None)
        updated.pop("fallen_battle", None)
        founders[k] = updated

    state["season"] = new_season
    state["season_name"] = new_name
    state["season_length"] = new_len
    state["day"] = 0
    state["era_index"] = 0
    state["year"] = start_year
    state["era"] = "Cave Era"
    state["dynasty_year_bank"] = 0
    state["unlocked_techs"] = []
    state["day1_snapshot_path"] = f"state/snapshots/s{new_season}_day1.png"
    state["citizens"] = founders
    state["total_population"] = len(founders)
    state["districts"] = []
    state["custom_resources"] = []
    state["great_works"] = []
    state["disasters"] = []
    state["battles"] = []
    state["monuments"] = [{
        "slot": "emperor_landing",
        "kind": "landing_pad",
        "name": f"{emperor_name}'s {landing_label}",
        "honoree": emperor_name,
        "x": PLAZA_X + 245,
        "y": PLAZA_Y - 220,
        "era_built": "Cave Era",
    }]
    state["active_vote"] = {
        "prompt": "Comment #FARM or #FORT",
        "option_a": "#FARM",
        "option_b": "#FORT",
        "votes_a": 0,
        "votes_b": 0,
    }
    return {
        "from_season": old_season,
        "from_season_name": old_name,
        "to_season": new_season,
        "to_season_name": new_name,
        "to_season_length": new_len,
        "starter_tech": starter_tech,
        "emperor": emperor_name,
        "founders_count": len(founders),
        "top_3": top3_names,
    }


def _resolve_faction_battle(
    state: dict[str, Any],
    ranked: list[tuple[str, dict[str, Any]]],
    commenters_today: set[str],
    day: int,
    era: str,
    battle_name: str,
) -> dict[str, Any] | None:
    """Runs a dramatic old-era Kings Clash / group battle; a small group of losing warriors fall (`status='fallen'`)
    and can revive with +15 bonus gold by commenting on any future episode! Never deletes citizens or kills #1/#2."""
    if len(ranked) < 4:
        return None
    king_a_key, king_a = ranked[0]
    king_b_key, king_b = ranked[1]
    group_a: list[tuple[str, dict[str, Any]]] = [(king_a_key, king_a)]
    group_b: list[tuple[str, dict[str, Any]]] = [(king_b_key, king_b)]
    for k, c in ranked[2:]:
        if c.get("status") == "fallen":
            continue
        if len(group_a) <= len(group_b):
            group_a.append((k, c))
        else:
            group_b.append((k, c))
    if len(group_a) < 2 or len(group_b) < 2:
        return None

    pow_a = sum(int(c.get("gold", 0)) + int(c.get("streak", 1)) * 12 for _, c in group_a)
    pow_b = sum(int(c.get("gold", 0)) + int(c.get("streak", 1)) * 12 for _, c in group_b)
    # Deterministic tie/upset swing so the challenger king can win iconic duels too (e.g. Day 25!)
    a_wins = (pow_a >= pow_b) if (day % 2 == 1) else (pow_a > pow_b * 1.18)
    win_key, win_king, win_group = (king_a_key, king_a, group_a) if a_wins else (king_b_key, king_b, group_b)
    lose_key, lose_king, lose_group = (king_b_key, king_b, group_b) if a_wins else (king_a_key, king_a, group_a)
    win_faction = "Crown Guard" if a_wins else "Iron Vanguard"
    lose_faction = "Iron Vanguard" if a_wins else "Crown Guard"

    # Prefer inactive members of the losing faction as casualties; protect both kings & today's commenters.
    candidates = [
        (k, c) for k, c in lose_group
        if k not in (king_a_key, king_b_key) and k not in commenters_today and c.get("status") == "active"
    ]
    if len(candidates) < 2:
        candidates = [
            (k, c) for k, c in lose_group
            if k not in (king_a_key, king_b_key) and c.get("status") == "active"
        ]
    candidates.sort(key=lambda item: (int(item[1].get("last_seen_day", 0)), int(item[1].get("streak", 0)), int(item[1].get("gold", 0))))
    target_fallen = max(2, min(14, max(2, len(lose_group) // 8))) if candidates else 0
    fallen_entries: list[dict[str, Any]] = []
    for fk, fc in candidates[:target_fallen]:
        fc["status"] = "fallen"
        fc["fallen_day"] = day
        fc["fallen_battle"] = battle_name
        fallen_entries.append({"id": int(fc["id"]), "display_name": str(fc["display_name"]), "key": fk})

    win_king["gold"] = int(win_king.get("gold", 0)) + 20
    win_king["hero_badges"] = int(win_king.get("hero_badges", 0)) + 1

    record = {
        "day": day,
        "era": era,
        "name": battle_name,
        "king_a": str(king_a["display_name"]),
        "king_a_id": int(king_a["id"]),
        "king_b": str(king_b["display_name"]),
        "king_b_id": int(king_b["id"]),
        "winner_king": str(win_king["display_name"]),
        "winner_id": int(win_king["id"]),
        "winner_faction": win_faction,
        "loser_king": str(lose_king["display_name"]),
        "loser_id": int(lose_king["id"]),
        "loser_faction": lose_faction,
        "faction_a_count": len(group_a),
        "faction_b_count": len(group_b),
        "fallen_count": len(fallen_entries),
        "fallen_sample": [f["display_name"] for f in fallen_entries[:3]],
        "fallen_ids": [f["id"] for f in fallen_entries],
        "survivors_count": max(0, len(group_a) + len(group_b) - len(fallen_entries)),
    }
    state.setdefault("battles", []).append(record)
    state["battles"] = state["battles"][-40:]
    return record


def _unlock_tech(unlocked: list[str], tech: str) -> bool:
    if tech and tech not in unlocked:
        unlocked.append(tech)
        return True
    return False


def simulate_day(
    state: dict[str, Any],
    events: dict[str, Any],
    *,
    enable_timekeeper_gemini: bool = False,
) -> dict[str, Any]:
    """Advances one episode day in the multi-season timeline (70d Earth -> 35d Moon Base -> 49d Mars+)."""
    _ensure_prestige_fields(state)

    rollover_info: dict[str, Any] | None = None
    cur_season_pre = int(state.get("season", 1))
    cur_len_pre = season_length_for_season(cur_season_pre)
    if int(state.get("day", 0)) >= cur_len_pre:
        rollover_info = perform_season_rollover(state)
        print(
            f"[ROLLOVER] Season {rollover_info['from_season']} ({rollover_info['from_season_name']}) -> "
            f"Season {rollover_info['to_season']} ({rollover_info['to_season_name']}); "
            f"Emperor: {rollover_info['emperor']}, Founders carried over: {rollover_info['founders_count']}."
        )

    season = int(state.get("season", 1))
    season_len = season_length_for_season(season)
    season_name, starter_tech, _, _ = biome_for_season(season)
    state["season_name"] = season_name
    state["season_length"] = season_len
    state["day1_snapshot_path"] = f"state/snapshots/s{season}_day1.png"

    prev_era = str(state.get("era") or "Cave Era")
    day = int(state.get("day", 0)) + 1
    era_idx = era_index_for_day(day, season_length=season_len)
    era, year_delta = era_for_day(day, season=season)
    hist_entry = HISTORICAL_TIMELINE_70.get(day) if season == 1 else None
    if hist_entry is not None:
        year = int(hist_entry[0])
        hist_badge_label, hist_spoken_ref = str(hist_entry[1]), str(hist_entry[2])
    else:
        year = int(state.get("year", -10000)) + (year_delta if season == 1 else max(1, year_delta))
        hist_badge_label, hist_spoken_ref = "", ""
    epidemic_name = EPIDEMIC_DAYS_EARTH.get(day, "") if season == 1 else ""
    era_changed = day > 1 and era != prev_era

    state["day"] = day
    state["era_index"] = era_idx
    state["year"] = year
    state["era"] = era

    citizens: dict[str, dict[str, Any]] = state.setdefault("citizens", {})
    new_keys = {str(n.get("key")) for n in (events.get("new_citizens") or []) if isinstance(n, dict)}
    commenters_today = set(events.get("commenters_today") or [])

    # Guarantee OG flag & legacy badge for any citizen joining during Days 1-7.
    for key, c in citizens.items():
        if not isinstance(c, dict):
            continue
        if key in new_keys and day <= 7:
            c["is_og"] = True
            badges = list(c.get("legacy_badges") or [])
            og_tag = f"S{season} OG"
            if og_tag not in badges:
                badges.append(og_tag)
            c["legacy_badges"] = badges

    # Progressive daily micro-unlocks spanning all 70 days (10 Eras x 7 Days).
    unlocked: list[str] = list(state.get("unlocked_techs") or [])
    newly_unlocked_tech = ""
    daily_unlock_order = [
        (1, starter_tech),
        (2, "fire"),
        (3, "clothes"),
        (4, "huts"),
        (5, "wheel"),
        (6, "tools"),
        (7, "bronze_evolution"),
        (8, "bronze_docks"),
        (9, "granary"),
        (10, "river_boats"),
        (11, "bronze_walls"),
        (12, "great_wonder"),
        (13, "flood_warning"),
        (14, "classical_evolution"),
        (15, "marble_pillars"),
        (16, "aqueduct"),
        (17, "colosseum"),
        (18, "high_academy"),
        (19, "stone_roads"),
        (20, "volcano_warning"),
        (21, "medieval_evolution"),
        (22, "stone_keeps"),
        (24, "grand_abbey"),
        (28, "renaissance_evolution"),
        (29, "gilded_domes"),
        (31, "star_observatory"),
        (35, "industrial_evolution"),
        (36, "brick_factories"),
        (37, "steam_railway"),
        (42, "modern_evolution"),
        (43, "glass_towers"),
        (45, "metro_park"),
        (49, "cyber_evolution"),
        (50, "neon_grid"),
        (52, "holo_arch"),
        (56, "solarpunk_evolution"),
        (57, "vertical_forest"),
        (58, "wind_turbines"),
        (63, "space_evolution"),
        (64, "lunar_launchpad"),
        (65, "launch_gantry"),
        (66, "moon_booster"),
        (68, "rocket_fueling"),
        (69, "solar_flare"),
        (70, "moon_launch"),
    ]
    for req_day, tech_name in daily_unlock_order:
        if day >= req_day and _unlock_tech(unlocked, tech_name) and req_day == day:
            newly_unlocked_tech = tech_name
    if day >= 3:
        _unlock_tech(unlocked, "dog_tamed")
    if day >= 6:
        _unlock_tech(unlocked, "crisis_warning")
    state["unlocked_techs"] = unlocked

    has_dog_tamed = ("dog_tamed" in unlocked) or (day >= 3) or (era_idx >= 1)
    has_huts = ("huts" in unlocked) or (era_idx >= 1)
    has_wheel = ("wheel" in unlocked) or (era_idx >= 1)
    is_ice_age_warning = (day == 6)
    is_flood_warning = (day == 13)
    is_plague_crisis = (day == 28 and season_len >= 28)
    is_solar_flare_day = (season == 1 and day == 69)
    is_season_finale = (day == season_len)

    # Day 5 wheel bonus: active citizens earn +15 bonus gold on the day wheel unlocks!
    upgrades_list = list(events.get("upgrades") or [])
    if day == 5 and newly_unlocked_tech == "wheel":
        for key, c in citizens.items():
            if not isinstance(c, dict) or c.get("status") != "active":
                continue
            old_lvl = int(c.get("building_level", 1))
            c["gold"] = int(c.get("gold", 0)) + 15
            new_lvl = max(1, min(4, 1 + c["gold"] // 30))
            if new_lvl > old_lvl:
                c["building_level"] = new_lvl
                if str(c.get("house_type") or "").strip().lower() == "stone_burrow" or str(c.get("material") or "").strip().lower() == "stone":
                    c["house_type"] = "stone_burrow"
                    c["material"] = "stone"
                    c["building_name"] = f"{c['display_name']}'s Stone Burrow"
                else:
                    c["building_name"] = f"{c['display_name']}'s {_building_spoken_label(era, new_lvl).title()}"
                upgrades_list.append({
                    "key": key,
                    "id": int(c["id"]),
                    "display_name": c["display_name"],
                    "from_level": old_lvl,
                    "to_level": new_lvl,
                    "building_name": c["building_name"],
                    "x": int(c["x"]),
                    "y": int(c["y"]),
                })

    # Dynasty generation advancement whenever accumulated year delta crosses >= 30 years.
    bank = int(state.get("dynasty_year_bank", 0)) + year_delta
    dynasty_tick = bank >= 30
    if dynasty_tick:
        bank = bank % 30 if year_delta < 30 else 0
    state["dynasty_year_bank"] = bank

    if dynasty_tick and day >= 2:
        for key, c in citizens.items():
            if not isinstance(c, dict) or c.get("status") != "active":
                continue
            if key in new_keys and int(c.get("total_comments", 1)) <= 1:
                continue
            c["dynasty_gen"] = int(c.get("dynasty_gen", 1)) + 1

    # Rank citizens & manage permanent monuments.
    # Days 1-3 (bare cave -> fire -> clothes): NO modern/built plaza monuments yet!
    # Day 4+: unlock/update Top 3 plaza monuments & population milestone landmarks.
    # Day 7+: preserve the original Day 1 Cave as a permanent historical monument (`THE ORIGINAL CAVE`).
    ranked = rank_citizens(citizens)
    monuments: list[dict[str, Any]] = state.setdefault("monuments", [])
    m_titles = _monument_titles_for_era(era)
    top3_summary: list[dict[str, Any]] = []
    for idx, (ckey, cdata) in enumerate(ranked[:3]):
        top3_summary.append({
            "rank": idx + 1,
            "key": ckey,
            "id": int(cdata["id"]),
            "display_name": str(cdata["display_name"]),
            "score": int(cdata.get("total_comments", 0)) + int(cdata.get("gold", 0)),
            "gold": int(cdata.get("gold", 0)),
            "monument": "",
            "x": PLAZA_X,
            "y": PLAZA_Y - 400 if idx == 0 else PLAZA_Y + 10,
        })

    if day >= 7:
        cave_label = "THE ORIGINAL CAVE" if season_name == "Earth" else f"THE ORIGINAL {biome_for_season(season)[3].upper()}"
        _upsert_monument(monuments, "original_cave", cave_label, f"Season {season} Day 1", CAVE_X, CAVE_Y, "Cave Era", "original_cave")

    pop = len(citizens)
    state["total_population"] = pop
    unlocked_milestones: list[str] = []

    if has_huts:
        top3_slots = [
            ("top_1", m_titles["statue"], "statue", PLAZA_X, PLAZA_Y - 400),
            ("top_2", m_titles["hospital"], "hospital", PLAZA_X + 235, PLAZA_Y + 10),
            ("top_3", m_titles["fountain"], "fountain", PLAZA_X - 235, PLAZA_Y + 10),
        ]
        for idx, (slot, base_label, kind, mx, my) in enumerate(top3_slots):
            if idx < len(ranked):
                ckey, cdata = ranked[idx]
                cname = str(cdata["display_name"])
                mon = _upsert_monument(monuments, slot, f"{base_label} of {cname}", cname, mx, my, era, kind)
                top3_summary[idx]["monument"] = mon["name"]
                top3_summary[idx]["x"] = mx
                top3_summary[idx]["y"] = my

        existing_slots = {str(m.get("slot")) for m in monuments}
        for target, label, kind, mx, my in POP_MILESTONES:
            slot = f"pop_{target}"
            era_label = m_titles.get(kind, label)
            if pop >= target:
                if slot not in existing_slots:
                    _upsert_monument(monuments, slot, era_label, f"{pop} Citizens", mx, my, era, kind)
                    unlocked_milestones.append(era_label)
                elif era_changed:
                    _upsert_monument(monuments, slot, era_label, f"{pop} Citizens", mx, my, era, kind)

        if day >= 12 and top3_summary:
            t3_label = "/".join(t["display_name"][:8] for t in top3_summary[:3])
            _upsert_monument(monuments, "great_wonder", f"Great Wonder ({t3_label})", t3_label, PLAZA_X, PLAZA_Y + 355, era, "statue")

    # Great Work: 1 active high-streak citizen per day.
    great_works: list[dict[str, Any]] = state.setdefault("great_works", [])
    last_gw_key = str(great_works[-1].get("citizen_key") or "") if great_works else ""
    active_ranked = sorted(
        [(k, c) for k, c in citizens.items() if isinstance(c, dict) and c.get("status") == "active"],
        key=lambda item: (
            0 if (item[0] == last_gw_key and len(citizens) > 1 and day > 2) else 1,
            int(item[1].get("streak", 0)),
            int(item[1].get("total_comments", 0)) + int(item[1].get("gold", 0)),
            -int(item[1].get("id", 999999)),
        ),
        reverse=True,
    )
    great_work: dict[str, Any] | None = None
    if active_ranked:
        gw_key, gw_cit = active_ranked[0]
        era_works = GREAT_WORKS_BY_ERA.get(era) or GREAT_WORKS_BY_ERA["Cave Era"]
        if era == "Cave Era" and 1 <= day <= len(era_works):
            chosen = era_works[day - 1]
        elif is_season_finale:
            chosen = "launched the Colony Rocket"
        else:
            used_titles = {str(g.get("achievement")) for g in great_works}
            chosen = next((w for w in era_works if w not in used_titles), era_works[(day - 1) % len(era_works)])
        great_work = {
            "day": day,
            "era": era,
            "citizen_key": gw_key,
            "citizen_id": int(gw_cit["id"]),
            "display_name": str(gw_cit["display_name"]),
            "dynasty_gen": int(gw_cit.get("dynasty_gen", 1)),
            "achievement": chosen,
            "x": int(gw_cit["x"]) if has_huts else CAVE_X,
            "y": int(gw_cit["y"]) if has_huts else CAVE_Y + 90,
        }
        great_works.append(great_work)
        state["great_works"] = great_works[-120:]

    # Disasters: every 7th day (D7 Ice Age, D14 Great Flood, D21 Volcano, D28 Plague, D35 Sea Raiders,
    # D42 Smog, D49 Superstorm, D56 EMP, D63 Drought) + Day 69 Solar Flare before Day 70 Moon Launch!
    disaster: dict[str, Any] | None = None
    if (day % 7 == 0 and not is_season_finale) or is_solar_flare_day:
        d_name = "Coronal Solar Flare" if is_solar_flare_day else DISASTERS_BY_ERA.get(era, "Great Ice Age")
        heroes: list[str] = []
        ruined_names: list[str] = []
        active_cnt = sum(1 for c in citizens.values() if isinstance(c, dict) and c.get("status") == "active")
        max_new_ruins = max(1, int(active_cnt * 0.20))
        stale_candidates: list[tuple[int, dict[str, Any]]] = []
        for key, c in citizens.items():
            if not isinstance(c, dict) or c.get("status") == "fallen":
                continue
            last_seen = int(c.get("last_seen_day", 0))
            if key in commenters_today or last_seen >= day - 1:
                c["hero_badges"] = int(c.get("hero_badges", 0)) + 1
                c["status"] = "active"
                heroes.append(str(c["display_name"]))
            elif c.get("status") == "active" and day - last_seen >= 18:
                stale_candidates.append((last_seen, c))
        stale_candidates.sort(key=lambda item: item[0])
        for _, sc in stale_candidates[:max_new_ruins]:
            sc["status"] = "ruined"
            ruined_names.append(str(sc["display_name"]))
        disaster = {
            "day": day,
            "era": era,
            "name": d_name,
            "heroes_count": len(heroes),
            "hero_sample": heroes[:3],
            "ruined_count": len(ruined_names),
            "ruined_sample": ruined_names[:3],
        }
        state.setdefault("disasters", []).append(disaster)

    # Tech Vote Resolution: only construct special districts once `huts` are unlocked (Day 4+),
    # preserving early votes cleanly during bare Cave Days 1-3!
    prev_vote = dict(state.get("active_vote") or {})
    opt_a = str(prev_vote.get("option_a") or "#FARM")
    opt_b = str(prev_vote.get("option_b") or "#FORT")
    votes_a = int(prev_vote.get("votes_a", 0))
    votes_b = int(prev_vote.get("votes_b", 0))
    vote_result: dict[str, Any] | None = None
    districts: list[dict[str, Any]] = state.setdefault("districts", [])
    if has_huts and (votes_a + votes_b > 0):
        winner = opt_a if votes_a >= votes_b else opt_b
        winner_votes = votes_a if votes_a >= votes_b else votes_b
        loser = opt_b if winner == opt_a else opt_a
        loser_votes = votes_b if winner == opt_a else votes_a
        d_label = _district_label_for_tag(winner, era=era)
        dx, dy = DISTRICT_SPOTS[len(districts) % len(DISTRICT_SPOTS)]
        districts.append({
            "day": day,
            "tag": winner,
            "name": d_label,
            "era_built": era,
            "x": dx,
            "y": dy,
        })
        vote_result = {
            "winner": winner,
            "winner_votes": winner_votes,
            "loser": loser,
            "loser_votes": loser_votes,
            "district_name": d_label,
            "x": dx,
            "y": dy,
        }
        state["active_vote"] = _pick_next_vote(era, day, opt_a, opt_b)
    else:
        state["active_vote"] = {
            "prompt": f"Comment {opt_a} or {opt_b}",
            "option_a": opt_a,
            "option_b": opt_b,
            "votes_a": votes_a,
            "votes_b": votes_b,
        }

    # Day 10 blueprint lock: always pit #TRADE vs #WAR for the River Boats & Trade vote!
    if day == 10:
        state["active_vote"] = {
            "prompt": "Comment #TRADE or #WAR",
            "option_a": "#TRADE",
            "option_b": "#WAR",
            "votes_a": 0,
            "votes_b": 0,
        }

    # Old-Era Faction Fighting / Kings Clash (Days 11, 18, 25, 32 on Earth, or whenever #WAR wins in Eras 2-5!).
    battle: dict[str, Any] | None = None
    war_vote_won = bool(vote_result and str(vote_result.get("winner") or "").upper() == "#WAR" and 8 <= day <= 35)
    if season == 1 and disaster is None and not is_season_finale and (day in BATTLE_TITLES_BY_DAY or war_vote_won):
        b_title = BATTLE_TITLES_BY_DAY.get(day, f"{era} Crown Clash")
        battle = _resolve_faction_battle(state, ranked, commenters_today, day, era, b_title)

    # Crisis cleanup for older viewer-requested map resources:
    # - Era disasters clear smaller everyday builds, promote top 1-2 iconic "good ones" to clean relics (no nameplate pill),
    #   and cap total relics at 12 so the map stays lively without ever becoming cluttered across 70 days.
    # - Faction wars clear up to 2 fragile props; pure epidemics clear up to 2 abandoned fragile camps/stalls.
    custom_resources: list[dict[str, Any]] = [
        cr for cr in (state.get("custom_resources") or []) if isinstance(cr, dict)
    ]
    state["custom_resources"] = custom_resources
    resource_cleanup: dict[str, Any] | None = None
    _EPIDEMIC_ABANDONABLE = frozenset({
        "hunting_camp", "market_stall", "berry_grove", "wheat_field",
        "timber_camp", "herb_garden", "campfire_ring",
    })

    def _cr_tier(cr: dict[str, Any]) -> int:
        rt = str(cr.get("type") or "").strip().lower()
        cat = str(cr.get("category") or "").strip().lower()
        if rt == "market_stall":
            return 1
        if cat in ("monument", "landmark"):
            return 3
        if cat == "building":
            return 2
        return 1

    def _cr_rank_key(cr: dict[str, Any]) -> tuple[int, int, int, int]:
        return (
            _cr_tier(cr),
            int(cr.get("supporters_count") or 1),
            int(cr.get("total_likes") or 0),
            int(cr.get("day_built") or 0),
        )

    def _clean_tts_name(raw_name: str) -> str:
        return str(raw_name or "").replace(" & ", " and ").strip()

    if custom_resources:
        if disaster is not None:
            old_relics = [cr for cr in custom_resources if bool(cr.get("is_relic"))]
            active_era = [cr for cr in custom_resources if not bool(cr.get("is_relic"))]
            if active_era:
                ranked_active = sorted(active_era, key=_cr_rank_key, reverse=True)
                good_count = sum(1 for cr in ranked_active if _cr_tier(cr) >= 2)
                keep_n = min(2, good_count) if good_count > 0 else 1
                promoted = ranked_active[:keep_n]
                removed = ranked_active[keep_n:]
                for cr in promoted:
                    cr["is_relic"] = True
                    cr["show_label"] = False
                    cr["survived_day"] = day
                for cr in old_relics:
                    cr["is_relic"] = True
                    cr["show_label"] = False
                combined_relics = old_relics + promoted
                if len(combined_relics) > 12:
                    combined_relics = sorted(combined_relics, key=_cr_rank_key, reverse=True)[:12]
                custom_resources = combined_relics
                state["custom_resources"] = custom_resources

                d_name = _clean_tts_name(str(disaster.get("name") or "crisis"))
                d_low = d_name.lower()
                is_plague_d = any(tok in d_low for tok in ("plague", "flu", "black death", "cholera", "pandemic"))
                kept_labels = [
                    f"{cr.get('requested_by', 'Citizen')}'s {_clean_tts_name(str(cr.get('display_name', 'landmark')))}"
                    for cr in promoted[:2]
                ]
                surv_str = " and ".join(kept_labels)
                n_rem = len(removed)
                if n_rem > 0 and kept_labels:
                    if is_plague_d:
                        spoken_cl = (
                            f"During the {d_name}, {n_rem} smaller {'build was' if n_rem == 1 else 'builds were'} "
                            f"abandoned, while {surv_str} endured!"
                        )
                    else:
                        spoken_cl = (
                            f"The {d_name} cleared {n_rem} older {'build' if n_rem == 1 else 'builds'}, "
                            f"while {surv_str} survived!"
                        )
                elif n_rem > 0:
                    spoken_cl = f"The {d_name} cleared {n_rem} older {'build' if n_rem == 1 else 'builds'}, opening room to rebuild!"
                elif kept_labels:
                    spoken_cl = f"{surv_str} survived the {d_name} as a lasting relic!"
                else:
                    spoken_cl = ""
                resource_cleanup = {
                    "cause": d_name,
                    "kind": "disaster",
                    "removed_count": n_rem,
                    "removed_names": [str(r.get("display_name") or "") for r in removed[:6]],
                    "kept_relics": kept_labels,
                    "remaining_total": len(custom_resources),
                    "spoken_line": spoken_cl,
                }
        elif battle is not None:
            fragile = [cr for cr in custom_resources if (not bool(cr.get("is_relic"))) and _cr_tier(cr) == 1]
            if fragile:
                to_drop = sorted(fragile, key=_cr_rank_key)[: min(2, len(fragile))]
                drop_ids = {id(cr) for cr in to_drop}
                custom_resources = [cr for cr in custom_resources if id(cr) not in drop_ids]
                state["custom_resources"] = custom_resources
                n_rem = len(to_drop)
                resource_cleanup = {
                    "cause": _clean_tts_name(str(battle.get("name") or "faction clash")),
                    "kind": "war",
                    "removed_count": n_rem,
                    "removed_names": [str(r.get("display_name") or "") for r in to_drop],
                    "kept_relics": [],
                    "remaining_total": len(custom_resources),
                    "spoken_line": f"{n_rem} fragile {'build was' if n_rem == 1 else 'builds were'} lost in the clash.",
                }
        elif epidemic_name:
            fragile_ep = [
                cr for cr in custom_resources
                if (not bool(cr.get("is_relic"))) and str(cr.get("type") or "").strip().lower() in _EPIDEMIC_ABANDONABLE
            ]
            if fragile_ep:
                to_drop = sorted(fragile_ep, key=_cr_rank_key)[: min(2, len(fragile_ep))]
                drop_ids = {id(cr) for cr in to_drop}
                custom_resources = [cr for cr in custom_resources if id(cr) not in drop_ids]
                state["custom_resources"] = custom_resources
                n_rem = len(to_drop)
                ep_clean = _clean_tts_name(epidemic_name)
                resource_cleanup = {
                    "cause": ep_clean,
                    "kind": "epidemic",
                    "removed_count": n_rem,
                    "removed_names": [str(r.get("display_name") or "") for r in to_drop],
                    "kept_relics": [],
                    "remaining_total": len(custom_resources),
                    "spoken_line": (
                        f"{n_rem} smaller {'camp was' if n_rem == 1 else 'builds were'} "
                        f"abandoned during {ep_clean}."
                    ),
                }

    # Commit validated viewer-requested map resources (up to 3/day, 8 active/era, 22 total on map).
    new_custom_resources: list[dict[str, Any]] = []
    raw_approved_reqs = list(events.get("approved_requests") or [])
    if raw_approved_reqs:
        import analyze_requests as _ar
        max_day_cr = int(_ar.MAX_RESOURCES_PER_DAY)
        max_era_cr = int(_ar.MAX_RESOURCES_PER_ERA)
        max_season_cr = int(_ar.MAX_RESOURCES_PER_SEASON)
        existing_cr_ids = {str(cr.get("id") or "") for cr in custom_resources}
        era_active_cr = sum(
            1 for cr in custom_resources
            if (not bool(cr.get("is_relic"))) and int(cr.get("era_index", era_idx)) == era_idx
        )
        for req in raw_approved_reqs[:max_day_cr]:
            if not isinstance(req, dict) or len(custom_resources) >= max_season_cr or era_active_cr >= max_era_cr:
                break
            rtype = str(req.get("type") or "").strip().lower()
            spec = _ar.RESOURCE_CATALOG.get(rtype)
            if spec is None or era_idx < int(spec["min_era"]):
                continue
            cr_id = str(req.get("id") or f"s{season}_d{day}_{rtype}_{len(custom_resources) + 1}")
            if cr_id in existing_cr_ids:
                continue
            if "x" in req and "y" in req:
                cr_x = max(160, min(_ar.WORLD_SIZE - 160, int(req["x"])))
                cr_y = max(390, min(_ar.WORLD_SIZE - 220, int(req["y"])))
            else:
                cr_x, cr_y = _ar.find_resource_plot(
                    state,
                    zone_hint=str(req.get("zone") or spec["default_zone"]),
                    near_user_key=str(req.get("requested_by_key") or ""),
                    seed_offset=len(custom_resources),
                )
            owner = str(req.get("requested_by") or "Citizen")[:16].strip() or "Citizen"
            cr_record = {
                "id": cr_id,
                "type": rtype,
                "display_name": str(spec["display_name"]),
                "spoken": str(spec["spoken"]),
                "category": str(spec["category"]),
                "zone": str(req.get("zone") or spec["default_zone"]),
                "requested_by": owner,
                "supporters_count": max(1, int(req.get("supporters_count") or 1)),
                "total_likes": max(0, int(req.get("total_likes") or 0)),
                "day_built": day,
                "era_index": era_idx,
                "era_built": era,
                "is_relic": False,
                "show_label": True,
                "x": cr_x,
                "y": cr_y,
            }
            custom_resources.append(cr_record)
            new_custom_resources.append(cr_record)
            existing_cr_ids.add(cr_id)
            era_active_cr += 1
    featured_rejection = events.get("featured_rejection") if isinstance(events.get("featured_rejection"), dict) else None
    if featured_rejection is not None and str(featured_rejection.get("status") or "") != "rejected_era":
        featured_rejection = None

    import fetch_comments as _fc_sim
    if featured_rejection is not None:
        _rej_user = str(featured_rejection.get("requested_by") or featured_rejection.get("requester") or "").strip()
        _rej_norm = _fc_sim._normalize_handle(_rej_user)
        _rej_spk = _fc_sim.spoken_citizen_name(_rej_user).lower()
        for _c_chk in citizens.values():
            if not isinstance(_c_chk, dict):
                continue
            if str(_c_chk.get("house_type") or "").strip().lower() != "stone_burrow":
                continue
            _cn_raw = str(_c_chk.get("display_name") or "").strip()
            if (
                (_rej_norm and _fc_sim._normalize_handle(_cn_raw) == _rej_norm)
                or (_rej_spk and _fc_sim.spoken_citizen_name(_cn_raw).lower() == _rej_spk)
            ):
                featured_rejection = None
                break
    inferred_genders_raw = events.get("inferred_genders") if isinstance(events.get("inferred_genders"), dict) else {}
    inferred_genders_ci = {
        str(k).strip().lower(): str(v).strip().lower()
        for k, v in inferred_genders_raw.items()
        if str(v or "").strip().lower() in ("male", "female", "neutral")
    }
    for c_obj in citizens.values():
        if not isinstance(c_obj, dict):
            continue
        cur_g = str(c_obj.get("gender") or "").strip().lower()
        dn_c = str(c_obj.get("display_name") or "").strip()
        if cur_g not in ("male", "female", "neutral"):
            c_obj["gender"] = inferred_genders_ci.get(dn_c.lower()) or _fc_sim.infer_gender_from_name(dn_c)

    revived_list = list(events.get("revived") or [])
    fallen_total = sum(1 for c in citizens.values() if isinstance(c, dict) and c.get("status") == "fallen")

    next_vote = state["active_vote"]
    next_id = int(state.get("next_citizen_id", 1))
    milestone = _next_milestone(pop, era, day=day)
    new_list = list(events.get("new_citizens") or [])
    returning_list = list(events.get("returning_citizens") or [])
    referrals_list = list(events.get("referrals") or [])

    # Ordered roster of yesterday's real commenters (newest first, then upgraded/returning, then commenters_today)
    # so both narration and the multi-citizen close-up camera tour prioritize fresh voices!
    recent_commenter_ids: list[int] = []
    for _n_item in new_list:
        _nid = int(_n_item.get("id", -1))
        if _nid > 0 and _nid not in recent_commenter_ids:
            recent_commenter_ids.append(_nid)
    for _u_item in upgrades_list:
        _uid = int(_u_item.get("id", -1))
        if _uid > 0 and _uid not in recent_commenter_ids:
            recent_commenter_ids.append(_uid)
    for _r_item in returning_list:
        _rid = int(_r_item.get("id", -1)) if isinstance(_r_item, dict) else -1
        if _rid > 0 and _rid not in recent_commenter_ids:
            recent_commenter_ids.append(_rid)
    for _ck in commenters_today:
        _co = citizens.get(_ck)
        if isinstance(_co, dict) and _co.get("id") is not None:
            _cid_t = int(_co["id"])
            if _cid_t > 0 and _cid_t not in recent_commenter_ids:
                recent_commenter_ids.append(_cid_t)

    # Rotate which newcomers/recent commenters get spoken callouts so every day feels fresh and personal.
    spot_names_raw: list[str] = []
    for _n_item in new_list[:4]:
        _dn = str(_n_item.get("display_name") or "").strip()
        if _dn and _dn not in spot_names_raw:
            spot_names_raw.append(_dn)
    if len(spot_names_raw) < 3:
        for _r_item in returning_list:
            _dn = str(_r_item.get("display_name") or "").strip() if isinstance(_r_item, dict) else ""
            if _dn and _dn not in spot_names_raw:
                spot_names_raw.append(_dn)
            if len(spot_names_raw) >= 3:
                break
    if not spot_names_raw and ranked:
        rot_r = (day * 2) % max(1, len(ranked))
        rotated_ranked = ranked[rot_r:] + ranked[:rot_r]
        spot_names_raw = [str(c["display_name"]) for _, c in rotated_ranked[:3]]
    spot_names = [_fc_sim.spoken_citizen_name(n) for n in spot_names_raw]
    names_str = _join_names(spot_names) or "our first founders"
    top3_names_str = _join_names([_fc_sim.spoken_citizen_name(t["display_name"]) for t in top3_summary]) or names_str
    leader_name = _fc_sim.spoken_citizen_name(top3_summary[0]["display_name"]) if top3_summary else "our top commenter"
    opt_a_spoken = next_vote["option_a"].lstrip("#").title()
    opt_b_spoken = next_vote["option_b"].lstrip("#").title()
    year_spoken = format_year_label(year)
    next_biome_name = biome_for_season(season + 1)[0]

    is_empty_launch = (day == 1 and pop == 0 and not rollover_info)

    unlock_labels: dict[int, str] = {
        1: "Snowy Empty Cave" if is_empty_launch else "Snowy Bare Cave",
        2: "First Fire & Snow Melt",
        3: "Spring Thaw & Fur Clothes",
        4: "Wood & First Huts",
        5: "The Wooden Wheel",
        6: "Stone Tools • Ice Age Warning",
        7: "Great Ice Age • Bronze Ahead",
        8: "Bronze Age & River Docks",
        9: "Irrigated Farming & Granary",
        10: "River Boats & #TRADE vs #WAR",
        11: "Battle of the Bronze Gates",
        12: "First Great Wonder",
        13: "Great Flood Warning",
        14: "Great Flood • Classical Ahead",
        15: "Classical Age & Marble Pillars",
        16: "Grand Marble Aqueduct",
        17: "Marble Colosseum",
        18: "Grand Colosseum Kings Duel",
        19: "Imperial Stone Roads",
        20: "Volcanic Crisis Warning",
        21: "Volcanic Ashfall • Medieval",
        22: "Medieval Age & Stone Keeps",
        23: "Guild Markets & Windmills",
        24: "Grand Abbey & Cathedral",
        25: "War of the Two Crowns",
        26: "Royal Knights & Tournaments",
        27: "Plague Rumors Warning",
        28: "Great Plague • Renaissance",
        29: "Renaissance & Gilded Domes",
        30: "Three-Masted Galleons",
        31: "Star Observatory & Clocktower",
        32: "Battle of the Golden Quay",
        33: "Printing Press & Frescoes",
        34: "Raider Sails Spotted!",
        35: "Sea Raider Armada • Industrial",
        36: "Industrial Age & Brick Mills",
        37: "Steam Railway & Depot",
        38: "Paddle Steamboats & Truss Bridge",
        39: "Dynamo Power Grid",
        40: "Gas-Lit Boulevards",
        41: "Heavy Smog Warning",
        42: "Iron Smog Storm • Modern Age",
        43: "Modern Age & Glass Towers",
        44: "Highway Bridge & Speedboats",
        45: "Central Park & Skyline Plaza",
        46: "Microchips & Global Network",
        47: "Grand Metro Stadium",
        48: "Superstorm Warning",
        49: "Cat 5 Superstorm • Cyber Age",
        50: "Cyber Age & Neon Grid",
        51: "Maglev Bridge & Hydro-Skimmers",
        52: "Holographic Plaza Arch",
        53: "Autonomous Drone Swarms",
        54: "Neural Data Monoliths",
        55: "Solar EMP Surge Warning",
        56: "Global EMP Blackout • Solarpunk",
        57: "Solarpunk Vertical Forests",
        58: "Wind Turbines & Solar Canals",
        59: "Sky Canopy Gardens",
        60: "Solar Petal Arcologies",
        61: "Aqua Eco-Canal & Catamarans",
        62: "Super Heatwave Warning",
        63: "Heatwave Drought • Space Age",
        64: "Space Age & Lunar Launchpad",
        65: "Orbital Gantry Tower",
        66: "Heavy Moon Booster Stage",
        67: "Artemis Crew Module",
        68: "Rocket Fueling & Hovercraft",
        69: "Coronal Solar Flare & Aurora",
        70: "Day 70 Finale • Blast Off to Moon!",
    }
    if season == 1 and hist_badge_label:
        unlock_label = "10,000 BC • Snowy Empty Cave" if is_empty_launch else hist_badge_label
    else:
        unlock_label = unlock_labels.get(day, (newly_unlocked_tech.replace("_", " ").title() if newly_unlocked_tech else era))
    next_hist = HISTORICAL_TIMELINE_70.get(day + 1) if season == 1 else None
    next_unlock_spoken = (
        next_hist[1].split("•")[-1].strip()
        if next_hist is not None
        else unlock_labels.get(day + 1, next_biome_name).split("•")[0].strip()
    )

    # Rotating high-retention episode closures (NEVER spam the referral pitch every episode; zero raw "@Name"!).
    is_warning_day = day in (6, 13, 20, 27, 34, 41, 48, 55, 62)
    ms_rem = max(1, int(milestone.get("target", pop + 10)) - pop)
    ms_lbl_spoken = str(milestone.get("label") or "next landmark")
    if battle is not None and battle.get("fallen_count", 0) > 0:
        cta_line = (
            f"Were you among the {battle['fallen_count']} fallen? "
            f"Comment right now to revive with 15 bonus gold and avenge your king!"
        )
    elif season == 1 and day == 6:
        cta_line = (
            f"Invite a friend to comment invited by your name to earn 15 bonus gold, "
            f"and comment tonight to protect your home as Citizen {next_id}!"
        )
    elif is_warning_day:
        cta_line = (
            f"Crisis hits tomorrow! Comment {opt_a_spoken} or {opt_b_spoken} tonight "
            f"to protect your home and claim Citizen {next_id}."
        )
    elif day % 5 == 3:
        # Referral mention only ~1 in 5 episodes (Days 3, 8, 13, 18, 23...) — kept written in description daily!
        cta_line = (
            f"Citizen {next_id} is open! Comment {opt_a_spoken} or {opt_b_spoken}, "
            f"or invite a friend to comment your name and earn 25 bonus gold!"
        )
    elif fallen_total > 0 and day % 4 == 0:
        cta_line = (
            f"{fallen_total} fallen warriors still rest in the memorial—comment to revive your hero, "
            f"or claim Citizen {next_id} right now!"
        )
    elif day % 3 == 0:
        cta_line = (
            f"Only {ms_rem} citizens left until our {ms_lbl_spoken} rises! "
            f"Comment now to lock in Citizen {next_id}."
        )
    elif day % 6 == 1:
        cta_line = (
            f"Comment {opt_a_spoken} or {opt_b_spoken}—the winning hashtag breaks ground tomorrow! "
            f"Citizen {next_id} is wide open."
        )
    elif day % 6 == 4:
        cta_line = (
            f"Spot yourself in the island? Drop your citizen number or comment a {era} build idea "
            f"for tomorrow as Citizen {next_id}!"
        )
    elif day % 6 == 2:
        cta_line = (
            f"Tomorrow brings {next_unlock_spoken}! "
            f"Drop a comment right now so we zoom in on you tomorrow as Citizen {next_id}."
        )
    else:
        cta_line = (
            f"Tomorrow brings {next_unlock_spoken}! "
            f"Vote {opt_a_spoken} or {opt_b_spoken} and claim Citizen {next_id} before it fills."
        )

    # Tailored high-retention 4-beat voiceover scripts (~62-74 words -> 22.5-26.5s at +15%, +2Hz).
    # Spoken scripts use "O G" for crisp TTS pronunciation; burned-in captions & banners merge to "OG".
    if is_empty_launch:
        beat1 = "This freezing cave is completely empty, zero humans, zero fire!"
        beat2 = (
            "I'm Milo, the Timekeeper, jumping through 70 days of history "
            "from 10,000 BC to the Space Age powered by your comments!"
        )
        beat3 = (
            "One strict rule: nothing spawns before its era. "
            "Ask for fire, done! Ask for a rocket? Denied until 1961!"
        )
        beat4 = (
            "Comment now to become Citizen Number 1 and claim the permanent O G badge, "
            "Follow to watch yourself spawn tomorrow!"
        )
        hook_toast, hook_icon = "DAY 1: THE EMPTY CAVE", "spark"
        spawn_toast = "MEET MILO • TIMEKEEPER"
        up_toast = "70 DAYS TO SPACE"
        gw_toast = "ERA ACCURACY ONLY"
        vote_toast = "NO ROCKETS YET!"
    elif day == 1:
        if rollover_info:
            beat1 = f"Season {season} has begun on {season_name}, and {pop} {'legend' if pop == 1 else 'legends'} just landed!"
            beat2 = f"Welcome {names_str}, our returning founders wearing permanent O G badges!"
            beat3 = f"{rollover_info['emperor']}'s landing pad marks the site. Tomorrow, the top commenter sparks our first heat and power!"
        else:
            beat1 = f"{pop} commenters just woke up in a freezing dark cave in {year_spoken}!"
            beat2 = f"No fire, no huts, no clothes yet. Welcome {names_str}, our permanent Season {season} O G founders!"
            beat3 = f"{leader_name} leads the tribe inside the bare rock cave. Tomorrow, our top commenter sparks the very first fire!"
        beat4 = cta_line
        hook_toast, hook_icon = (f"SEASON {season}: {season_name.upper()}!" if rollover_info else "DAY 1: THE BARE CAVE!"), "spark"
        spawn_toast = f"+{len(new_list)} OG FOUNDERS!" if new_list else f"CLAIM SEASON {season} OG!"
        up_toast = "NO HUTS OR FIRE YET!"
        gw_toast = "FIRE UNLOCKS TOMORROW!"
        vote_toast = f"VOTE {next_vote['option_a']} OR {next_vote['option_b']}!"
    elif day == 2:
        beat1 = f"Our freezing cave tribe was stuck in the dark, until {leader_name} sparked the very first fire!"
        beat2 = f"Warm golden light fills the valley as {pop} commenters gather around the flames, including {names_str}!"
        beat3 = f"Still no huts or fur clothes yet. Tomorrow, our tribe unlocks warm fur tunics to survive the cold!"
        beat4 = cta_line
        hook_toast, hook_icon = f"{leader_name.upper()} SPARKED FIRE!", "flame"
        spawn_toast = f"{pop} OG FOUNDERS AT THE FIRE!"
        up_toast = "TECH UNLOCKED: FIRE!"
        gw_toast = "FUR CLOTHES TOMORROW!"
        vote_toast = f"VOTE {next_vote['option_a']} OR {next_vote['option_b']}!"
    elif day == 3:
        beat1 = f"Freezing winds hit the cave, so {pop} commenters just unlocked their very first fur clothes!"
        beat2 = f"No more bare loincloths for {names_str}. The whole tribe is warm and growing stronger beside the fire!"
        beat3 = f"{leader_name} wears the Chief headdress and even tamed the first wolf! Tomorrow, everyone builds personal huts!"
        beat4 = cta_line
        hook_toast, hook_icon = "TECH UNLOCKED: FUR CLOTHES!", "spark"
        spawn_toast = f"{pop} TRIBESPEOPLE READY!"
        up_toast = "CHIEF HEADDRESS UNLOCKED!"
        gw_toast = "FIRST HUTS TOMORROW!"
        vote_toast = f"VOTE {next_vote['option_a']} OR {next_vote['option_b']}!"
    elif day == 4:
        beat1 = f"Huge glow up! {pop} commenters just left the cave and built their very first personal huts!"
        beat2 = f"Look at that Day 1 flashback! Welcome {names_str}, with {len(upgrades_list)} homes upgraded fast!"
        if vote_result:
            beat3 = f"{leader_name} claimed the {m_titles['statue']}, and {vote_result['winner'].lstrip('#').title()} won the vote to build our {vote_result['district_name']}!"
        else:
            beat3 = f"{leader_name} claimed the {m_titles['statue']} in the plaza. Tomorrow, our tribe invents the wooden wheel!"
        beat4 = cta_line
        hook_toast, hook_icon = "FIRST HUTS BUILT!", "up"
        spawn_toast = f"{pop} OWN PERSONAL HUTS!"
        up_toast = f"{len(upgrades_list)} HOMES UPGRADED!" if upgrades_list else "WOODEN HUTS UNLOCKED!"
        gw_toast = f"{leader_name.upper()} LEADS THE TRIBE!"
        vote_toast = f"{vote_result['winner']} WON THE VOTE!" if vote_result else "WHEELS UNLOCK TOMORROW!"
    elif day == 5:
        beat1 = f"Our village just shifted into overdrive! {leader_name} invented the wooden wheel in {year_spoken}!"
        beat2 = f"Every citizen now moves faster with wooden carts, and {pop} commenters earned 15 bonus gold today!"
        beat3 = f"Shoutout to {names_str} expanding our tribe as level 3 manors rise. Watch out, a brutal warning hits tomorrow!"
        beat4 = cta_line
        hook_toast, hook_icon = "THE WHEEL UNLOCKED!", "star"
        spawn_toast = "1.25X SPEED + BONUS GOLD!"
        up_toast = f"{len(upgrades_list)} HOMES UPGRADED!" if upgrades_list else "CARTS ROLLING OUT!"
        gw_toast = f"{leader_name.upper()} CARVED THE WHEEL!"
        vote_toast = f"{vote_result['winner']} WON THE VOTE!" if vote_result else "CRISIS COMING TOMORROW!"
    elif is_ice_age_warning:
        beat1 = f"Ice Age warning! A brutal freeze slams our village tomorrow, comment now or your hut freezes!"
        beat2 = f"To fight back, {pop} commenters just unlocked sharp stone tools, led by {names_str}!"
        beat3 = f"Anyone active survives to enter the Bronze Age tomorrow. Don't let your streak die tonight!"
        beat4 = cta_line
        hook_toast, hook_icon = "ICE AGE HITS TOMORROW!", "bolt"
        spawn_toast = "COMMENT OR YOUR HUT FREEZES!"
        up_toast = "STONE TOOLS UNLOCKED!"
        gw_toast = f"{leader_name.upper()} PREPARES TRIBE!"
        vote_toast = "BRONZE AGE TOMORROW!"
    elif day == 7:
        h_cnt = disaster["heroes_count"] if disaster else pop
        beat1 = f"The Great Ice Age slammed our village, and {h_cnt} {'commenter' if h_cnt == 1 else 'commenters'} survived to reach the Bronze Age!"
        beat2 = f"Every survivor earned a Hero badge, led by {names_str}. Next episode, clay homes and river docks rise!"
        beat3 = f"Our Day 1 rock cave is now protected forever as the Original Cave monument in the city center!"
        beat4 = cta_line
        hook_toast, hook_icon = "GREAT ICE AGE SURVIVED!", "bolt"
        spawn_toast = f"{h_cnt} HERO SURVIVORS!"
        up_toast = "EVOLVING TO BRONZE AGE!"
        gw_toast = "THE ORIGINAL CAVE SAVED!"
        vote_toast = "WEEK 2: BRONZE AGE!"
    elif day == 8:
        beat1 = f"The Bronze Age has dawned! {pop} commenters just upgraded from straw huts to sunlit clay brick cities!"
        beat2 = f"Welcome {names_str}! Bronze gear, warm golden stone roads, and brand new river docks just transformed the valley!"
        beat3 = f"{leader_name} rules beside the preserved Original Cave, claiming the Sun Obelisk. Tomorrow, golden farming begins!"
        beat4 = cta_line
        hook_toast, hook_icon = "BRONZE AGE DAWNS!", "star"
        spawn_toast = f"{pop} BRONZE AGE CITIZENS!"
        up_toast = "CLAY HOMES & RIVER DOCKS!"
        gw_toast = f"{leader_name.upper()}'S SUN OBELISK!"
        vote_toast = f"{vote_result['winner']} WON THE VOTE!" if vote_result else "GRANARY UNLOCKS TOMORROW!"
    elif day == 9:
        beat1 = f"Golden harvest! {pop} commenters just unlocked Bronze Age farming and {leader_name}'s Grand Granary!"
        beat2 = f"Rolling wheat fields surround the clay brick city as {names_str} push the tribe to new heights!"
        beat3 = f"More food means faster upgrades for active commenters. Tomorrow, wooden boats set sail down the river!"
        beat4 = cta_line
        hook_toast, hook_icon = "FARMING & GRANARY UNLOCKED!", "up"
        spawn_toast = f"{pop} CITIZENS HARVESTING!"
        up_toast = f"{leader_name.upper()}'S GRAND GRANARY!"
        gw_toast = "GOLDEN WHEAT FIELDS!"
        vote_toast = "RIVER BOATS TOMORROW!"
    elif day == 10:
        beat1 = f"Set sail! {pop} commenters just launched our very first wooden river boats in {year_spoken}!"
        beat2 = f"Trading sails glide across the river while {names_str} expand our sunlit Bronze Age empire!"
        beat3 = f"Now you decide our destiny—will this city grow rich through Trade, or conquer through War?"
        beat4 = f"Comment Trade or War right now—will our valley grow rich in peace, or clash in battle tomorrow? Citizen {next_id} is open!"
        hook_toast, hook_icon = "RIVER BOATS LAUNCHED!", "star"
        spawn_toast = f"{pop} CITIZENS AT THE DOCKS!"
        up_toast = "WOODEN SAILBOATS ACTIVE!"
        gw_toast = f"{leader_name.upper()} LEADS THE FLEET!"
        vote_toast = "VOTE #TRADE OR #WAR!"
    elif day == 11 and battle is None:
        beat1 = f"Fortress mode! {pop} commenters just wrapped the entire Bronze Age city in towering defensive walls!"
        beat2 = f"Bronze armored guards patrol the gates beside {names_str}, shielding every active home inside."
        beat3 = f"{leader_name} guards the Sun Obelisk. Tomorrow, our top three legends raise the First Great Wonder!"
        beat4 = cta_line
        hook_toast, hook_icon = "BRONZE WALLS & GUARDS!", "crown"
        spawn_toast = f"{pop} PROTECTED INSIDE WALLS!"
        up_toast = "BRONZE GUARDS PATROLLING!"
        gw_toast = "FIRST GREAT WONDER TOMORROW!"
        vote_toast = f"{vote_result['winner']} WON THE VOTE!" if vote_result else f"VOTE {next_vote['option_a']} OR {next_vote['option_b']}!"
    elif day == 12:
        beat1 = f"History made! {pop} commenters just completed our very first Great Wonder in the Bronze Age!"
        beat2 = f"The monumental Obelisk Temple honors our all-time top three legends: {top3_names_str}!"
        beat3 = f"Welcome {names_str} joining the empire! Enjoy the peace tonight, because storm clouds gather upriver tomorrow!"
        beat4 = cta_line
        hook_toast, hook_icon = "FIRST GREAT WONDER BUILT!", "crown"
        spawn_toast = f"{pop} CITIZENS CELEBRATING!"
        up_toast = "TOP 3 IMMORTALIZED!"
        gw_toast = "GREAT OBELISK TEMPLE!"
        vote_toast = "DANGER COMING TOMORROW!"
    elif is_flood_warning:
        beat1 = f"Great Flood warning! The river is swelling fast—comment right now or your Bronze Age home gets washed away!"
        beat2 = f"{pop} commenters rush to sandbag the docks and walls, led by {names_str}!"
        beat3 = f"Active commenters survive as Heroes tomorrow and evolve our empire into the Classical Age!"
        beat4 = cta_line
        hook_toast, hook_icon = "GREAT FLOOD WARNING!", "bolt"
        spawn_toast = "RIVER SWELLING FAST!"
        up_toast = "COMMENT TO PROTECT YOUR HOME!"
        gw_toast = f"{leader_name.upper()} HOLDS THE DAM!"
        vote_toast = "CLASSICAL AGE TOMORROW!"
    elif day == 14:
        h_cnt = disaster["heroes_count"] if disaster else pop
        beat1 = f"In {year_spoken}, the Great Flood crashed over our Bronze Age docks, echoing {hist_spoken_ref or 'ancient river floods'}, and {h_cnt} {'commenter' if h_cnt == 1 else 'commenters'} survived as Heroes!"
        beat2 = f"Now the Bronze Age ends—and {pop} citizens unlock gleaming marble pillars in the Classical Age!"
        beat3 = f"Shoutout to {names_str}! Even the Original Cave survived the flood right at the heart of our city!"
        beat4 = cta_line
        hook_toast, hook_icon = "1200 BC GREAT FLOOD!", "bolt"
        spawn_toast = f"{h_cnt} FLOOD HEROES!"
        up_toast = "MARBLE PILLARS UNLOCKED!"
        gw_toast = "ENTERING CLASSICAL AGE!"
        vote_toast = "WEEK 3: CLASSICAL AGE!"
    elif is_plague_crisis:
        h_cnt = disaster["heroes_count"] if disaster else pop
        beat1 = f"It is 1347 AD, and the Black Death just swept our Medieval kingdom! {h_cnt} active {'commenter' if h_cnt == 1 else 'commenters'} survived as {'a hero' if h_cnt == 1 else 'heroes'}!"
        beat2 = f"Welcome {names_str}! Dormant homes wait in the green mist, and a single comment restores them right away."
        beat3 = f"{leader_name} defends the crown while our Grand Hospital fights the 1347 plague. Tomorrow, the Renaissance dawns in 1440!"
        beat4 = cta_line
        hook_toast, hook_icon = "1347 AD: THE BLACK DEATH!", "bolt"
        spawn_toast = f"{h_cnt} PLAGUE SURVIVORS!"
        up_toast = "COMMENT TO RESTORE HOMES!"
        gw_toast = f"{leader_name.upper()} LEADS THE CURE!"
        vote_toast = "WEEK 5: RENAISSANCE (1440)!"
    elif is_season_finale:
        num_eras = max(1, season_len // 7)
        beat1 = f"Day {season_len} Finale in {year_spoken}! After {num_eras} epic eras on {season_name}, our rocket blasts off to {next_biome_name}!"
        beat2 = f"All {pop} active commenters board the ship as permanent Founders, keeping every legacy badge forever!"
        beat3 = f"{leader_name} enters the Hall of Fame as Season {season} Emperor! Tomorrow begins Season {season + 1} on {next_biome_name}!"
        beat4 = f"Comment right now to board the ship and claim a permanent Season {season + 1} O G badge!"
        hook_toast, hook_icon = f"FINALE: BLAST OFF TO {next_biome_name.upper()}!", "flame"
        spawn_toast = f"{pop} FOUNDERS BOARDING!"
        up_toast = f"S{season} EMPEROR: {leader_name.upper()}!"
        gw_toast = f"{season_len} DAYS COMPLETED!"
        vote_toast = f"NEXT: {next_biome_name.upper()}!"
    elif battle is not None:
        fallen_str = _join_names(battle["fallen_sample"]) or "brave warriors"
        beat1 = (
            f"War breaks out in {year_spoken}! King {battle['king_a']} and {battle['king_b']} clash in the {battle['name']}!"
        )
        beat2 = (
            f"Crown Guard meets Iron Vanguard as {battle['winner_king']} claims victory—but {battle['fallen_count']} warriors fell, including {fallen_str}!"
        )
        if revived_list:
            rev_str = _join_names([r["display_name"] for r in revived_list[:2]])
            beat3 = f"Meanwhile {rev_str} returned by commenting to revive stronger with 15 bonus gold!"
        else:
            beat3 = f"Every fallen warrior rests at the memorial—until they comment to revive with 15 bonus gold and a Hero badge!"
        beat4 = cta_line
        hook_toast, hook_icon = f"{battle['name'].upper()}!", "bolt"
        spawn_toast = f"{battle['winner_king'].upper()} WINS THE CLASH!"
        up_toast = f"{battle['fallen_count']} WARRIORS FELL!"
        gw_toast = "COMMENT TO REVIVE +15G!"
        vote_toast = f"VOTE {next_vote['option_a']} OR {next_vote['option_b']}!"
    else:
        # Weeks 3-10 historically synced high-retention script.
        if disaster is not None:
            ref_tail = f", echoing {hist_spoken_ref}" if hist_spoken_ref else ""
            beat1 = f"In {year_spoken}, {disaster['name']} slammed into {pop} commenters{ref_tail}!"
            hook_toast, hook_icon = f"{year_spoken.upper()}: {disaster['name'].upper()}!"[:34], "bolt"
        elif epidemic_name:
            beat1 = f"In {year_spoken}, our {era} city faces {hist_spoken_ref or epidemic_name}—and {pop} commenters rally around the hospital!"
            hook_toast, hook_icon = f"{epidemic_name.upper()}"[:34], "bolt"
        elif era_changed:
            ref_tail = f" with {hist_spoken_ref}" if hist_spoken_ref else ""
            beat1 = f"Welcome to {year_spoken}! We just entered the {era}{ref_tail}, unlocking brand new architecture for {pop} commenters!"
            hook_toast, hook_icon = f"{year_spoken.upper()}: {era.upper()}!"[:34], "star"
        elif hist_spoken_ref:
            _hist_hooks = (
                f"It is {year_spoken}, {hist_spoken_ref}—and {pop} commenters expand our {era} island under {leader_name}!",
                f"Welcome to {year_spoken}! Inspired by {hist_spoken_ref}, {pop} commenters are reshaping our {era} city!",
                f"{year_spoken} has arrived! As {hist_spoken_ref} unfolds, look who just moved onto our {era} island!",
                f"Zoom into {year_spoken}: {pop} commenters just brought {hist_spoken_ref} to life in our {era}!",
            )
            beat1 = _hist_hooks[(day + season) % len(_hist_hooks)]
            hook_toast, hook_icon = f"{year_spoken.upper()} • {era.upper()}"[:34], "crown"
        else:
            _gen_hooks = (
                f"{pop} commenters rule the {era} in {year_spoken}, and {leader_name} holds the crown!",
                f"Look how much our {era} island changed overnight in {year_spoken} with {pop} commenters!",
                f"Can anyone dethrone {leader_name}? {pop} commenters battle for the top in {year_spoken}!",
            )
            beat1 = _gen_hooks[(day + season) % len(_gen_hooks)]
            hook_toast, hook_icon = f"{leader_name.upper()} LEADS THE {era.upper()}!", "crown"
        up_top = sorted(upgrades_list, key=lambda u: int(u.get("to_level", 1)), reverse=True)[0] if upgrades_list else None
        if revived_list:
            rev_str = _join_names([r["display_name"] for r in revived_list[:2]])
            beat2 = f"{rev_str} revived from battle by commenting! Welcome {names_str} expanding our {era} city."
        elif up_top:
            beat2 = f"Welcome {names_str}! {len(upgrades_list)} homes upgraded fast, led by {up_top['display_name']}'s level {up_top['to_level']} {_building_spoken_label(era, int(up_top['to_level']))}."
        else:
            _mid_templates = (
                f"Welcome {names_str}! New rooftops rise across our thriving {era} island!",
                f"{names_str} just arrived as trade, crafts, and lantern streets pulse through the {era}!",
                f"Say hello to {names_str}, pushing our {era} skyline further toward the coast!",
                f"Another lively sunrise! {names_str} joined the bustle across our {era} harbors and plazas!",
                f"Cheers to {names_str}, writing the next chapter of our growing {era} kingdom!",
            )
            beat2 = _mid_templates[(day + season) % len(_mid_templates)]
        if great_work and vote_result:
            beat3 = f"Hero {great_work['display_name']} {great_work['achievement']}, while {vote_result['winner'].lstrip('#').title()} built our {vote_result['district_name']}!"
        elif great_work:
            beat3 = f"Hero {great_work['display_name']} {great_work['achievement']}, claiming the {m_titles['statue']}!"
        else:
            beat3 = f"Top three commenters own permanent landmarks right beside the Original Cave!"
        # High-stakes close-race rivalry hook when #2 is within 50 gold of #1!
        if len(top3_summary) >= 2 and not is_season_finale and disaster is None and not epidemic_name:
            _r1 = top3_summary[0]
            _r2 = top3_summary[1]
            _gold_gap = int(_r1.get("gold", 0)) - int(_r2.get("gold", 0))
            if 0 < _gold_gap <= 50:
                _r2_spk = _fc_sim.spoken_citizen_name(_r2["display_name"])
                _r1_spk = _fc_sim.spoken_citizen_name(_r1["display_name"])
                beat3 = f"{beat3} {_r2_spk} is only {_gold_gap} gold away from stealing {_r1_spk}'s crown!"
        beat4 = cta_line
        spawn_toast = f"+{len(new_list)} NEW CITIZENS!" if new_list else f"{pop} ACTIVE CITIZENS!"
        up_toast = f"{len(upgrades_list)} HOMES UPGRADED!" if upgrades_list else f"{era.upper()} GROWING!"
        gw_toast = f"{great_work['display_name'].upper()} {great_work['achievement'].upper()}!"[:34] if great_work else f"THE {era.upper()}!"
        vote_toast = f"{vote_result['winner']} WON THE VOTE!" if vote_result else f"VOTE {next_vote['option_a']} OR {next_vote['option_b']}!"

    # Weave approved viewer-requested map resource(s), crisis cleanup summary, & playful rejection into narration.
    if not is_empty_launch and resource_cleanup is not None:
        cl_line = str(resource_cleanup.get("spoken_line") or "").strip()
        if cl_line:
            beat3 = f"{beat3} {cl_line}"

    if not is_empty_launch and new_custom_resources:
        lead_cr = new_custom_resources[0]
        lead_lbl = str(lead_cr["display_name"]).replace(" & ", " and ")
        if len(new_custom_resources) >= 3:
            c2, c3 = new_custom_resources[1], new_custom_resources[2]
            lbl2 = str(c2["display_name"]).replace(" & ", " and ")
            lbl3 = str(c3["display_name"]).replace(" & ", " and ")
            req_clause = (
                f"New viewer builds: {lead_cr['requested_by']}'s {lead_lbl}, "
                f"{c2['requested_by']}'s {lbl2}, and {c3['requested_by']}'s {lbl3}!"
            )
        elif len(new_custom_resources) == 2:
            second_cr = new_custom_resources[1]
            second_lbl = str(second_cr["display_name"]).replace(" & ", " and ")
            req_clause = (
                f"Viewer requests built: {lead_cr['requested_by']}'s {lead_lbl} "
                f"and {second_cr['requested_by']}'s {second_lbl}!"
            )
        elif int(lead_cr.get("supporters_count", 1)) > 1:
            req_clause = (
                f"{int(lead_cr['supporters_count'])} viewers requested it, so we built "
                f"{lead_cr['requested_by']}'s {lead_lbl}!"
            )
        else:
            req_clause = f"By viewer request, we built {lead_cr['requested_by']}'s {lead_lbl}!"
        beat3 = f"{beat3} {req_clause}"
        vote_toast = f"BUILT: {lead_cr['display_name'].upper()}"[:34]

    burrow_reveal_citizen: dict[str, Any] | None = None
    if not is_empty_launch and has_huts:
        for _bc in citizens.values():
            if (
                isinstance(_bc, dict)
                and str(_bc.get("status") or "active") == "active"
                and str(_bc.get("house_type") or "").strip().lower() == "stone_burrow"
                and not bool(_bc.get("burrow_revealed", True))
            ):
                burrow_reveal_citizen = _bc
                _bc["burrow_revealed"] = True
                break

    _burrow_exact_line = ""
    if burrow_reveal_citizen is not None:
        _burrow_dn = str(burrow_reveal_citizen.get("display_name") or "").strip()
        if _fc_sim._normalize_handle(_burrow_dn) == "pro8450mc":
            _burrow_exact_line = (
                "Pro 8450 just outsmarted the Cave Era with a rot-proof mud-and-stone burrow "
                "that stays the perfect temperature all year round!"
            )
        else:
            _burrow_spoken = _fc_sim.spoken_citizen_name(_burrow_dn)
            _burrow_exact_line = (
                f"{_burrow_spoken} just outsmarted the Cave Era with a rot-proof mud-and-stone burrow "
                f"that stays the perfect temperature all year round!"
            )
        vote_toast = f"{_burrow_dn.upper()}'S STONE BURROW!"[:34]

    script = f"{beat1} {beat2} {beat3} {beat4}"
    if (
        not is_empty_launch
        and not is_season_finale
        and battle is None
        and featured_rejection is not None
        and str(featured_rejection.get("status") or "") == "rejected_era"
        and len(script.split()) <= 92
    ):
        rej_line = str(featured_rejection.get("spoken_line") or "").strip()
        if rej_line:
            beat3 = f"{beat3} {rej_line}"
            script = f"{beat1} {beat2} {beat3} {beat4}"

    # Bounded Timekeeper agent ("Milo"): optional Gemini narration polish + persistent memory + expression mood cues.
    import timekeeper_agent as _tk

    camera_style = choose_episode_camera_style(
        season,
        day,
        is_empty_launch=is_empty_launch,
        is_season_finale=is_season_finale,
        has_battle=(battle is not None),
        has_huts=has_huts,
    )
    choreography_style = choose_episode_choreography(season, day)
    lighting_mood = choose_episode_lighting_mood(season, day)
    story_angle = choose_episode_story_angle(season, day)

    _tk_res = _tk.craft_narration_and_moods(
        state=state,
        day=day,
        season=season,
        season_name=season_name,
        era=era,
        era_index=era_idx,
        year_label=format_year_label(year),
        pop=pop,
        is_empty_launch=is_empty_launch,
        fallback_beats={"hook": beat1, "citizens": beat2, "landmark": beat3, "cta": beat4},
        new_custom_resources=new_custom_resources,
        featured_rejection=featured_rejection,
        disaster=disaster,
        epidemic_name=epidemic_name,
        battle=battle,
        has_warning=bool(is_ice_age_warning or is_flood_warning or is_plague_crisis or is_solar_flare_day),
        enable_gemini=enable_timekeeper_gemini,
        episode_angle=story_angle,
        newcomer_count=len(new_list),
    )
    beat1 = _tk_res["beats"]["hook"]
    beat2 = _tk_res["beats"]["citizens"]
    beat3 = _tk_res["beats"]["landmark"]
    beat4 = _tk_res["beats"]["cta"]
    if _burrow_exact_line:
        _all_low = f"{beat1} {beat2} {beat3} {beat4}".lower()
        if "burrow" not in _all_low:
            beat3 = f"{beat3} {_burrow_exact_line}".strip()
    if season == 1 and day == 6 and "15 bonus gold" not in beat4.lower():
        beat4 = cta_line
    script = f"{beat1} {beat2} {beat3} {beat4}"
    narrator_meta = _tk_res["narrator"]

    # Post-strip digits from citizen handles even if live Gemini restored raw usernames (e.g. `ijju246's` -> `ijju's`).
    import re as _re_spk
    _handle_pool: list[str] = []
    for _c_v in citizens.values():
        if isinstance(_c_v, dict) and _c_v.get("display_name"):
            _handle_pool.append(str(_c_v["display_name"]).strip())
    if isinstance(featured_rejection, dict):
        _rej_name = featured_rejection.get("requested_by") or featured_rejection.get("requester")
        if _rej_name:
            _handle_pool.append(str(_rej_name).strip())
    for _cr_v in (new_custom_resources or ()):
        if isinstance(_cr_v, dict):
            _cr_name = _cr_v.get("requested_by") or _cr_v.get("requester")
            if _cr_name:
                _handle_pool.append(str(_cr_name).strip())
    _digit_pairs: list[tuple[str, str]] = []
    _seen_hp: set[str] = set()
    for _raw_h in sorted(_handle_pool, key=len, reverse=True):
        _rl = _raw_h.lower()
        if not _raw_h or _rl in _seen_hp or not any(ch.isdigit() for ch in _raw_h):
            continue
        _seen_hp.add(_rl)
        _spk_h = _fc_sim.spoken_citizen_name(_raw_h)
        if _spk_h and _spk_h.lower() != _rl:
            _digit_pairs.append((_raw_h, _spk_h))

    def _strip_handles(txt: str) -> str:
        out_t = str(txt or "")
        for _rh, _sh in _digit_pairs:
            out_t = _re_spk.sub(rf"(?<![A-Za-z0-9]){_re_spk.escape(_rh)}(?![A-Za-z0-9])", _sh, out_t, flags=_re_spk.IGNORECASE)
        return out_t

    if _digit_pairs:
        beat1 = _strip_handles(beat1)
        beat2 = _strip_handles(beat2)
        beat3 = _strip_handles(beat3)
        beat4 = _strip_handles(beat4)
        script = _strip_handles(script)
    _tk.record_day_memory(
        state,
        day=day,
        era=era,
        year_label=format_year_label(year),
        pop=pop,
        new_custom_resources=new_custom_resources,
        featured_rejection=featured_rejection,
        disaster=disaster,
        epidemic_name=epidemic_name,
        engine=_tk_res["engine"],
    )

    # Build 6 smooth camera waypoints targeting empty launch trailer, bare cave (Days 1-3), or city (Days 4-49).
    citizens_by_id = {int(c["id"]): c for c in citizens.values() if isinstance(c, dict) and "id" in c}
    leader_id = int(top3_summary[0]["id"]) if top3_summary else -1
    any_upgrade_item = sorted(upgrades_list, key=lambda u: int(u.get("to_level", 1)), reverse=True)[0] if upgrades_list else None
    upgrade_focus_item = any_upgrade_item if has_huts else None
    up_id = int(upgrade_focus_item["id"]) if upgrade_focus_item else -1
    spawn_pick = (
        next((n for n in new_list if int(n["id"]) not in (up_id, leader_id)), None)
        or next((n for n in new_list if int(n["id"]) != up_id), None)
        or (new_list[0] if new_list else None)
    )
    spawn_id = int(spawn_pick["id"]) if spawn_pick else -1
    gw_cid = int(great_work["citizen_id"]) if great_work else -1

    def _make_spotlight(cid: int, tag: str, subtitle: str | None = None) -> dict[str, Any] | None:
        c_obj = citizens_by_id.get(int(cid)) if cid >= 0 else None
        if c_obj is None:
            return None
        gen_n = int(c_obj.get("dynasty_gen", 1))
        job_n = str(c_obj.get("job") or "Forager")
        return {
            "citizen_id": int(cid),
            "tag": tag,
            "subtitle": subtitle if subtitle is not None else f"{job_n} • Gen {gen_n}",
        }

    def _with_spotlight(wp_dict: dict[str, Any], spot: dict[str, Any] | None) -> dict[str, Any]:
        if spot is not None:
            wp_dict["spotlight"] = spot
        return wp_dict

    hook_spot = _make_spotlight(
        leader_id,
        "TRIBAL LEADER",
        f"{int(citizens_by_id[leader_id].get('gold', 0))}g • Gen {int(citizens_by_id[leader_id].get('dynasty_gen', 1))}"
        if leader_id in citizens_by_id
        else None,
    )
    spawn_spot = _make_spotlight(
        spawn_id,
        "NEW CITIZEN",
        f"{str(citizens_by_id[spawn_id].get('job') or 'Forager')} • Gen {int(citizens_by_id[spawn_id].get('dynasty_gen', 1))}"
        if spawn_id in citizens_by_id
        else None,
    )

    if is_empty_launch:
        waypoints = [
            {"t_start": 0.0, "t_end": 4.2, "target_x": PLAZA_X, "target_y": PLAZA_Y - 10, "zoom": 0.90, "callout": hook_toast, "icon": hook_icon, "beat": "hook", "focus_id": -1},
            {"t_start": 4.2, "t_end": 8.4, "target_x": CAVE_X, "target_y": CAVE_Y + 45, "zoom": 1.44, "callout": spawn_toast, "icon": "bolt", "beat": "spawn", "focus_id": -1},
            {"t_start": 8.4, "t_end": 12.6, "target_x": CAVE_X, "target_y": CAVE_Y + 60, "zoom": 1.24, "callout": up_toast, "icon": "spark", "beat": "upgrade", "focus_id": -1},
            {"t_start": 12.6, "t_end": 16.8, "target_x": PLAZA_X, "target_y": PLAZA_Y + 20, "zoom": 0.94, "callout": gw_toast, "icon": "star", "beat": "roadmap", "focus_id": -1},
            {"t_start": 16.8, "t_end": 20.8, "target_x": CAVE_X, "target_y": CAVE_Y + 75, "zoom": 1.46, "callout": vote_toast, "icon": "crown", "beat": "monument", "focus_id": -1},
            {"t_start": 20.8, "t_end": 25.0, "target_x": PLAZA_X, "target_y": PLAZA_Y + 20, "zoom": 0.86, "callout": "COMMENT NOW FOR CITIZEN #1!", "icon": "down", "beat": "cta", "focus_id": -1},
        ]
    elif not has_huts:
        cave_up_cid = int(any_upgrade_item["id"]) if any_upgrade_item else leader_id
        cave_up_sub = (
            f"Lvl {int(any_upgrade_item.get('to_level', 2))} • Gen {int(citizens_by_id[cave_up_cid].get('dynasty_gen', 1))}"
            if (any_upgrade_item and cave_up_cid in citizens_by_id)
            else (
                f"{int(citizens_by_id[cave_up_cid].get('gold', 0))}g • Gen {int(citizens_by_id[cave_up_cid].get('dynasty_gen', 1))}"
                if cave_up_cid in citizens_by_id
                else None
            )
        )
        cave_up_spot = _make_spotlight(cave_up_cid, "UPGRADED", cave_up_sub)
        cave_gw_cid = gw_cid if gw_cid >= 0 else leader_id
        cave_gw_spot = _make_spotlight(
            cave_gw_cid,
            "GREAT WORK",
            f"{int(citizens_by_id[cave_gw_cid].get('gold', 0))}g • Gen {int(citizens_by_id[cave_gw_cid].get('dynasty_gen', 1))}"
            if cave_gw_cid in citizens_by_id
            else None,
        )
        arc_s = 1.0 if (day + season) % 2 == 0 else -1.0
        cave_hook_zoom = 1.48 if camera_style == "newcomer_closeup_pullout" else (1.36 if camera_style == "rival_duo_glide" else 1.04)
        cave_hook_x = CAVE_X + (-68 if camera_style == "newcomer_closeup_pullout" else (64 if camera_style == "rival_duo_glide" else int(arc_s * 40)))
        waypoints = [
            _with_spotlight({"t_start": 0.0, "t_end": 4.2, "target_x": cave_hook_x, "target_y": CAVE_Y + 88, "zoom": cave_hook_zoom, "callout": hook_toast, "icon": hook_icon, "beat": "hook", "focus_id": leader_id, "camera_style": camera_style, "curve_arc": 0.0, "drift_x": round(arc_s * 18.0, 1), "drift_y": -10.0, "zoom_delta": -0.08 if cave_hook_zoom > 1.3 else 0.08}, hook_spot),
            _with_spotlight({"t_start": 4.2, "t_end": 8.6, "target_x": CAVE_X - 70, "target_y": CAVE_Y + 110, "zoom": 1.82, "callout": spawn_toast, "icon": "spark", "beat": "spawn", "focus_id": spawn_id, "camera_style": camera_style, "curve_arc": round(arc_s * 0.16, 3), "drift_x": round(-arc_s * 10.0, 1), "drift_y": 6.0, "zoom_delta": 0.06}, spawn_spot),
            _with_spotlight({"t_start": 8.6, "t_end": 13.0, "target_x": CAVE_X + 75, "target_y": CAVE_Y + 95, "zoom": 1.84, "callout": up_toast, "icon": "flame" if day == 2 else "spark", "beat": "upgrade", "focus_id": cave_up_cid, "camera_style": camera_style, "curve_arc": round(-arc_s * 0.16, 3), "drift_x": round(arc_s * 12.0, 1), "drift_y": -6.0, "zoom_delta": 0.05}, cave_up_spot),
            _with_spotlight({"t_start": 13.0, "t_end": 17.4, "target_x": CAVE_X, "target_y": CAVE_Y + 25, "zoom": 1.62, "callout": gw_toast, "icon": "flame", "beat": "great_work", "focus_id": cave_gw_cid, "camera_style": camera_style, "curve_arc": round(arc_s * 0.14, 3), "drift_x": round(-arc_s * 14.0, 1), "drift_y": 8.0, "zoom_delta": 0.05}, cave_gw_spot),
            {"t_start": 17.4, "t_end": 21.2, "target_x": PLAZA_X, "target_y": PLAZA_Y + 15, "zoom": 1.32, "callout": vote_toast, "icon": "vote", "beat": "monument", "focus_id": -1, "camera_style": camera_style, "curve_arc": round(-arc_s * 0.14, 3), "drift_x": round(arc_s * 14.0, 1), "drift_y": -8.0, "zoom_delta": 0.04},
            {"t_start": 21.2, "t_end": 26.2, "target_x": PLAZA_X + int(arc_s * 36), "target_y": PLAZA_Y + 25, "zoom": 0.90, "callout": f"CITIZEN #{next_id} IS OPEN!", "icon": "down", "beat": "cta", "focus_id": -1, "camera_style": camera_style, "curve_arc": round(arc_s * 0.12, 3), "drift_x": round(-arc_s * 16.0, 1), "drift_y": 8.0, "zoom_delta": -0.04},
        ]
    else:
        spawn_xy = (int(spawn_pick["x"]), int(spawn_pick["y"])) if spawn_pick else (PLAZA_X + 260, PLAZA_Y - 190)
        up_xy = (int(upgrade_focus_item["x"]), int(upgrade_focus_item["y"])) if upgrade_focus_item else (CAVE_X, CAVE_Y)
        gw_xy = (CAVE_X, CAVE_Y - 75) if day in (7, 8) else ((int(top3_summary[0]["x"]), int(top3_summary[0]["y"])) if top3_summary else (CAVE_X, CAVE_Y))
        if day in (8, 10, 13):
            mon_xy = (PLAZA_X, 1780)  # Showcase Bronze Age archipelago harbor docks, fishers & sailing boats!
        elif day == 16:
            mon_xy = (PLAZA_X, 795)   # Showcase Classical Age elevated white marble Aqueduct!
        elif day == 17:
            mon_xy = (1585, 1345)     # Showcase Classical Age Marble Colosseum amphitheater!
        elif new_custom_resources:
            mon_xy = (int(new_custom_resources[0]["x"]), int(new_custom_resources[0]["y"]))
        elif burrow_reveal_citizen is not None:
            mon_xy = (int(burrow_reveal_citizen["x"]), int(burrow_reveal_citizen["y"]))
        else:
            mon_xy = (int(vote_result["x"]), int(vote_result["y"])) if vote_result else (PLAZA_X - 235, PLAZA_Y + 10)
        burrow_cid = int(burrow_reveal_citizen["id"]) if burrow_reveal_citizen is not None else -1
        burrow_spot = (
            _make_spotlight(burrow_cid, "STONE BURROW", "Rot-Proof • All-Year Temps")
            if burrow_cid >= 0
            else None
        )
        up_spot = _make_spotlight(
            up_id,
            "UPGRADED",
            f"Lvl {int(upgrade_focus_item.get('to_level', 2))} • Gen {int(citizens_by_id[up_id].get('dynasty_gen', 1))}"
            if (upgrade_focus_item and up_id in citizens_by_id)
            else None,
        )
        gw_spot = _make_spotlight(
            gw_cid,
            "GREAT WORK",
            f"{int(citizens_by_id[gw_cid].get('gold', 0))}g • Gen {int(citizens_by_id[gw_cid].get('dynasty_gen', 1))}"
            if gw_cid in citizens_by_id
            else None,
        )
        rocket_xy = (PLAZA_X + 265, PLAZA_Y - 95)  # 266px clearance from Original Cave (1200, 1075).
        battle_xy = (PLAZA_X, PLAZA_Y + 260)       # Exact midpoint of _draw_faction_battle_scene armies.

        # Pick a visually distinct opening shot (Frame 0 / thumbnail!) based on today's rotating camera_style
        # so consecutive Reels NEVER share the exact same wide dead-center island thumbnail!
        rival_cid = int(top3_summary[1]["id"]) if len(top3_summary) >= 2 else (up_id if up_id > 0 else leader_id)
        rival_c = citizens_by_id.get(rival_cid)
        leader_c = citizens_by_id.get(leader_id)
        star_new_c = citizens_by_id.get(spawn_id) if spawn_id in citizens_by_id else (citizens_by_id.get(up_id) if up_id in citizens_by_id else leader_c)
        quadrant_anchors = (
            (PLAZA_X - 245, PLAZA_Y - 190),
            (PLAZA_X + 245, PLAZA_Y - 175),
            (PLAZA_X - 230, PLAZA_Y + 195),
            (PLAZA_X + 235, PLAZA_Y + 185),
        )
        q_xy = quadrant_anchors[(day + season * 3) % len(quadrant_anchors)]
        if is_season_finale:
            hook_xy = rocket_xy
            hook_zoom = 1.24
        elif battle is not None:
            hook_xy = battle_xy
            hook_zoom = 1.16
        elif camera_style == "newcomer_closeup_pullout" and star_new_c is not None:
            hook_xy = (int(star_new_c["x"]), int(star_new_c["y"]))
            hook_zoom = 2.08
        elif camera_style == "harbor_coast_swoop":
            hook_xy = (PLAZA_X - 110 + ((day * 73) % 220), 1665)
            hook_zoom = 1.48
        elif camera_style == "quadrant_flyover":
            hook_xy = q_xy
            hook_zoom = 1.56
        elif camera_style == "landmark_crane_push":
            hook_xy = (mon_xy[0] + (85 if day % 2 == 0 else -85), mon_xy[1] - 45)
            hook_zoom = 1.46
        elif camera_style == "rival_duo_glide" and rival_c is not None:
            hook_xy = (int(rival_c["x"]), int(rival_c["y"]))
            hook_zoom = 1.98
        else:
            # Shifted panoramic plunge (never dead-center identical across days!)
            shift_ang = (day * 2.39996 + season * 1.1) % 6.28318
            hook_xy = (
                int(PLAZA_X + 165 * __import__("math").cos(shift_ang)),
                int(PLAZA_Y - 10 + 115 * __import__("math").sin(shift_ang)),
            )
            hook_zoom = 1.04

        cta_shift_x = ((day * 89 + season * 37) % 190) - 95
        cta_xy = rocket_xy if is_season_finale else (PLAZA_X + cta_shift_x, PLAZA_Y + 25)
        cta_zoom = 0.94 if is_season_finale else (0.90 if day % 2 == 0 else 0.98)
        arc_sign = 1.0 if (day + season) % 2 == 0 else -1.0
        waypoints = [
            _with_spotlight({
                "t_start": 0.0, "t_end": 4.2, "target_x": hook_xy[0], "target_y": hook_xy[1], "zoom": hook_zoom,
                "callout": hook_toast, "icon": hook_icon, "beat": "hook", "focus_id": leader_id,
                "entity_hint": ("rocket" if is_season_finale else (battle["name"] if battle else leader_name)),
                "camera_style": camera_style, "curve_arc": 0.0,
                "drift_x": round(arc_sign * 26.0, 1), "drift_y": round(-14.0 if day % 2 == 0 else 14.0, 1),
                "zoom_delta": -0.14 if camera_style == "newcomer_closeup_pullout" else (0.12 if camera_style == "high_island_plunge" else 0.06),
            }, hook_spot),
            _with_spotlight({
                "t_start": 4.2, "t_end": 8.6, "target_x": spawn_xy[0], "target_y": spawn_xy[1], "zoom": 1.82,
                "callout": spawn_toast, "icon": "spark", "beat": "spawn", "focus_id": spawn_id,
                "entity_hint": (str(spawn_pick["display_name"]) if spawn_pick else ""),
                "camera_style": camera_style, "curve_arc": round(arc_sign * 0.19, 3),
                "drift_x": round(-arc_sign * 14.0, 1), "drift_y": -8.0, "zoom_delta": 0.07,
            }, spawn_spot),
            _with_spotlight({
                "t_start": 8.6, "t_end": 13.4, "target_x": up_xy[0], "target_y": up_xy[1], "zoom": 1.86,
                "callout": up_toast, "icon": "up", "beat": "upgrade", "focus_id": up_id,
                "entity_hint": (str(upgrade_focus_item["display_name"]) if upgrade_focus_item else ""),
                "camera_style": camera_style, "curve_arc": round(-arc_sign * 0.18, 3),
                "drift_x": round(arc_sign * 12.0, 1), "drift_y": 8.0, "zoom_delta": 0.06,
            }, up_spot),
            _with_spotlight({
                "t_start": 13.4, "t_end": 17.6, "target_x": gw_xy[0], "target_y": gw_xy[1],
                "zoom": 1.38 if day in (7, 8) else 1.66,
                "callout": gw_toast, "icon": "flame", "beat": "great_work", "focus_id": gw_cid,
                "entity_hint": (str(great_work["display_name"]) if great_work else "cave"),
                "camera_style": camera_style, "curve_arc": round(arc_sign * 0.16, 3),
                "drift_x": round(-arc_sign * 16.0, 1), "drift_y": -6.0, "zoom_delta": 0.05,
            }, gw_spot),
            _with_spotlight(
                {
                    "t_start": 17.6,
                    "t_end": 21.4,
                    "target_x": (battle_xy[0] if (battle is not None and not new_custom_resources and burrow_reveal_citizen is None) else mon_xy[0]),
                    "target_y": (battle_xy[1] if (battle is not None and not new_custom_resources and burrow_reveal_citizen is None) else mon_xy[1]),
                    "zoom": 1.24 if (battle is not None and not new_custom_resources and burrow_reveal_citizen is None) else (1.84 if burrow_reveal_citizen is not None else (1.24 if day in (8, 10, 13) else 1.56)),
                    "callout": vote_toast,
                    "icon": "spark" if burrow_reveal_citizen is not None else "vote",
                    "beat": "monument",
                    "focus_id": burrow_cid if (burrow_reveal_citizen is not None and not new_custom_resources) else -1,
                    "entity_hint": (
                        str(new_custom_resources[0]["display_name"])
                        if new_custom_resources
                        else (
                            str(burrow_reveal_citizen.get("display_name") or "stone burrow")
                            if burrow_reveal_citizen is not None
                            else ("aqueduct" if day == 16 else ("colosseum" if day == 17 else (str(vote_result["district_name"]) if vote_result else "")))
                        )
                    ),
                    "camera_style": camera_style, "curve_arc": round(-arc_sign * 0.17, 3),
                    "drift_x": round(arc_sign * 18.0, 1), "drift_y": -10.0, "zoom_delta": 0.06,
                },
                burrow_spot if (burrow_reveal_citizen is not None and not new_custom_resources) else None,
            ),
            {
                "t_start": 21.4, "t_end": 26.5, "target_x": cta_xy[0], "target_y": cta_xy[1], "zoom": cta_zoom,
                "callout": f"CITIZEN #{next_id} IS OPEN!", "icon": "down", "beat": "cta", "focus_id": -1,
                "entity_hint": ("rocket" if is_season_finale else ""),
                "camera_style": camera_style, "curve_arc": round(arc_sign * 0.15, 3),
                "drift_x": round(-arc_sign * 22.0, 1), "drift_y": 10.0, "zoom_delta": -0.05,
            },
        ]

    # Build explicit entity_targets table so render_video.py can snap waypoint arrival to exact edge-tts word timestamps.
    entity_targets: list[dict[str, Any]] = [
        {"token": "Original Cave", "x": CAVE_X, "y": CAVE_Y, "zoom": 1.56, "kind": "monument", "focus_id": -1},
        {"token": "cave", "x": CAVE_X, "y": CAVE_Y, "zoom": 1.54, "kind": "monument", "focus_id": -1},
    ]
    if is_season_finale or day >= season_len - 6:
        entity_targets.append({"token": "rocket", "x": PLAZA_X + 265, "y": PLAZA_Y - 95, "zoom": 1.52, "kind": "monument", "focus_id": -1})
        entity_targets.append({"token": "blast", "x": PLAZA_X + 265, "y": PLAZA_Y - 95, "zoom": 1.48, "kind": "monument", "focus_id": -1})
    if day >= 16 and season_name == "Earth":
        entity_targets.append({"token": "aqueduct", "x": PLAZA_X, "y": 560, "zoom": 1.55, "kind": "monument", "focus_id": -1})
    if day >= 17 and season_name == "Earth":
        entity_targets.append({"token": "colosseum", "x": 1585, "y": 1345, "zoom": 1.62, "kind": "monument", "focus_id": -1})
    if battle is not None:
        entity_targets.append({"token": "battle", "x": PLAZA_X, "y": PLAZA_Y + 260, "zoom": 1.38, "kind": "battle", "focus_id": -1})
        entity_targets.append({"token": "clash", "x": PLAZA_X, "y": PLAZA_Y + 260, "zoom": 1.38, "kind": "battle", "focus_id": -1})
    for m_ent in (state.get("monuments") or []):
        if isinstance(m_ent, dict) and m_ent.get("name"):
            mkind = str(m_ent.get("kind") or "")
            mname = str(m_ent["name"])
            mx_e, my_e = int(m_ent.get("x", CAVE_X)), int(m_ent.get("y", CAVE_Y))
            entity_targets.append({"token": mname, "x": mx_e, "y": my_e, "zoom": 1.60, "kind": "monument", "focus_id": -1})
            if mkind == "hospital":
                for alias in ("hospital", "healing temple", "lab"):
                    entity_targets.append({"token": alias, "x": mx_e, "y": my_e, "zoom": 1.60, "kind": "monument", "focus_id": -1})
    for cr_ent in (new_custom_resources or [])[:3]:
        entity_targets.append({
            "token": str(cr_ent.get("display_name") or ""),
            "x": int(cr_ent.get("x", PLAZA_X)),
            "y": int(cr_ent.get("y", PLAZA_Y)),
            "zoom": 1.62,
            "kind": "building",
            "focus_id": -1,
        })
    import fetch_comments as _fc_ent
    rej_citizens: list[dict[str, Any]] = []
    if isinstance(featured_rejection, dict):
        rej_who = str(featured_rejection.get("requested_by") or featured_rejection.get("requester") or "").strip().lower()
        rej_spoken = _fc_ent.spoken_citizen_name(rej_who).lower()
        for c_all in citizens_by_id.values():
            cdn = str(c_all.get("display_name") or "").strip().lower()
            if rej_who and (cdn == rej_who or _fc_ent.spoken_citizen_name(cdn).lower() == rej_spoken):
                rej_citizens.append(c_all)
                break
    seen_ent_tokens: set[tuple[int, str]] = set()
    if burrow_reveal_citizen is not None:
        for _btok in ("Pro 8450", "stone burrow"):
            entity_targets.append({
                "token": _btok,
                "x": int(burrow_reveal_citizen["x"]),
                "y": int(burrow_reveal_citizen["y"]),
                "zoom": 1.82,
                "kind": "citizen",
                "focus_id": int(burrow_reveal_citizen["id"]),
            })
    for c_ent in (
        ([citizens_by_id[leader_id]] if leader_id in citizens_by_id else [])
        + ([citizens_by_id[spawn_id]] if spawn_id in citizens_by_id else [])
        + ([citizens_by_id[up_id]] if up_id in citizens_by_id else [])
        + ([citizens_by_id[gw_cid]] if gw_cid in citizens_by_id else [])
        + ([burrow_reveal_citizen] if burrow_reveal_citizen is not None else [])
        + [citizens_by_id[int(t["id"])] for t in top3_summary[:3] if int(t["id"]) in citizens_by_id]
        + [citizens_by_id[int(n["id"])] for n in new_list[:10] if int(n.get("id", -1)) in citizens_by_id]
        + [citizens_by_id[cid_r] for cid_r in recent_commenter_ids[:12] if cid_r in citizens_by_id]
        + rej_citizens
    ):
        cid_e = int(c_ent["id"])
        raw_dn = str(c_ent.get("display_name") or "").strip()
        spk_dn = _fc_ent.spoken_citizen_name(raw_dn).strip()
        for tok_cand in (spk_dn, raw_dn):
            t_key = (cid_e, tok_cand.lower())
            if not tok_cand or t_key in seen_ent_tokens:
                continue
            seen_ent_tokens.add(t_key)
            entity_targets.append({
                "token": tok_cand,
                "x": int(c_ent.get("x", PLAZA_X)),
                "y": int(c_ent.get("y", PLAZA_Y)),
                "zoom": 2.45,
                "kind": "citizen",
                "focus_id": cid_e,
            })

    has_rumble = bool(disaster or is_ice_age_warning or is_flood_warning)
    sfx_cues = [
        {"sfx": "disaster_rumble.wav" if has_rumble else "whoosh.wav", "t_norm": 0.01, "volume": 0.34 if has_rumble else 0.20},
        {"sfx": "whoosh.wav", "t_norm": 0.16, "volume": 0.18},
        {"sfx": "pop.wav", "t_norm": 0.18, "volume": 0.28},
        {"sfx": "whoosh.wav", "t_norm": 0.32, "volume": 0.18},
        {"sfx": "level_up.wav" if (upgrades_list or newly_unlocked_tech in ("fire", "clothes", "huts", "wheel", "tools", "bronze_docks", "granary", "river_boats", "bronze_walls", "great_wonder")) else "pop.wav", "t_norm": 0.35, "volume": 0.28},
        {"sfx": "level_up.wav", "t_norm": 0.52, "volume": 0.30},
        {"sfx": "whoosh.wav", "t_norm": 0.67, "volume": 0.18},
        {"sfx": "pop.wav", "t_norm": 0.81, "volume": 0.26},
    ]

    if is_season_finale:
        title = f"S{season} Day {season_len} Finale: Blast Off to {next_biome_name}! #Shorts"
    elif is_empty_launch:
        title = f"S{season} Day 1: This Snowy Cave Is Empty... Claim Citizen #1! #Shorts"
    elif battle is not None:
        title = f"S{season} Day {day}: {battle['name']}! {battle['fallen_count']} Fell #Shorts"
    elif is_ice_age_warning:
        title = f"S{season} Day 6: Ice Age Hits Tomorrow! Comment Now #Shorts"
    elif is_flood_warning:
        title = f"S{season} Day 13: Great Flood Hits Tomorrow! Comment Now #Shorts"
    elif day == 1:
        title = f"S{season} Day 1: {pop} Comments Wake Up in a Snowy Cave #Shorts"
    elif day == 2:
        _day_pfx = f"Day {day}" if season <= 1 else f"S{season} Day {day}"
        title = f"{_day_pfx}: {leader_name} Sparks Fire & Melts the Snow! #Shorts"
    elif day == 3:
        title = f"S{season} Day 3: Spring Thaw & First Fur Clothes! #Shorts"
    elif day == 4:
        title = f"S{season} Day 4: Leaving the Cave for First Huts! #Shorts"
    elif day == 5:
        title = f"S{season} Day 5: We Invented the Wooden Wheel! #Shorts"
    elif day == 8:
        title = f"S{season} Day 8: Bronze Age Dawns! {pop} Comments Build Clay Cities #Shorts"
    elif day == 9:
        title = f"S{season} Day 9: Farming & Granary Unlocked! #Shorts"
    elif day == 10:
        title = f"S{season} Day 10: River Boats & #TRADE vs #WAR! #Shorts"
    elif day == 11:
        title = f"S{season} Day 11: Bronze Walls & Guards Rise! #Shorts"
    elif day == 12:
        title = f"S{season} Day 12: First Great Wonder Built! #Shorts"
    elif day == 14:
        title = f"S{season} Day 14: Great Flood Hits -> Classical Age! #Shorts"
    elif disaster:
        title = f"S{season} Day {day} ({format_year_label(year)}): {disaster['name']} Hits! #Shorts"
    elif epidemic_name:
        title = f"S{season} Day {day}: {epidemic_name} Hits Our {era}! #Shorts"
    else:
        _title_pfx = f"Day {day}" if season <= 1 else f"S{season} Day {day}"
        _star_new_name = str(spawn_pick["display_name"]) if spawn_pick else leader_name
        _chal_name = str(top3_summary[1]["display_name"]) if len(top3_summary) >= 2 else _star_new_name
        _title_variants = (
            f"{_title_pfx} ({format_year_label(year)}): {len(new_list) or pop} New Commenters Transform {era}! #Shorts",
            f"{_title_pfx}: Can {_chal_name} Steal {leader_name}'s {era} Crown? #Shorts",
            f"{_title_pfx} ({format_year_label(year)}): Zooming In on {era} Commenters! #Shorts",
            f"{_title_pfx}: {_star_new_name} Just Arrived in {format_year_label(year)} {era}! #Shorts",
            f"{_title_pfx} ({format_year_label(year)}): {pop} Comments Evolve the {era} Island #Shorts",
            f"{_title_pfx}: {ms_rem} Comments Left Until {milestone.get('label', 'Next Landmark')}! #Shorts",
        )
        title = _title_variants[(day + season * 3) % len(_title_variants)]
    title = title[:98]

    num_eras_desc = max(1, season_len // 7)
    hist_desc_line = f"History Sync ({format_year_label(year)}): Inspired by {hist_spoken_ref}.\n" if hist_spoken_ref else ""
    req_desc_line = (
        "Viewer Requests Built: "
        + ", ".join(f"{r['requested_by']}'s {r['display_name']}" for r in new_custom_resources)
        + ".\n"
        if new_custom_resources
        else ""
    )
    cleanup_desc_line = (
        f"Map Update: {resource_cleanup['spoken_line']}\n"
        if (resource_cleanup and resource_cleanup.get("spoken_line"))
        else ""
    )
    yt_description = (
        f"Season {season} ({season_name}) — Day {day}/{season_len} ({format_year_label(year)} — {era}) of Comment Civilization (@CommentCiv)!\n"
        f"{hist_desc_line}"
        f"{req_desc_line}"
        f"{cleanup_desc_line}"
        f"Every comment spawns or evolves a real citizen across {num_eras_desc} eras in {season_len} days — guided by Milo, the Timekeeper!\n\n"
        f"HOW TO PLAY:\n"
        f"- Comment anything to claim Citizen #{next_id} (Days 1-7 unlock permanent [S{season} OG] badge!)\n"
        f"- Ask Milo to add a resource or landmark (e.g. 'add a pond', 'build a lighthouse') — ONLY era-accurate ideas can spawn (no rockets in the Cave Era!).\n"
        f"- Vote on tomorrow's district: {next_vote['option_a']} or {next_vote['option_b']}\n"
        f"- Fell in a Kings Clash battle? Comment again to REVIVE with +15 BONUS GOLD & a Hero badge!\n"
        f"- Invite a friend to comment 'Invited by @YourName' so YOU earn +25 GOLD (max 2/day, 10/season)!\n"
        f"- Survive historic crises (6,200 BC Ice Age, 1,200 BC Great Flood, 536 AD Volcanic Winter, 1347 AD Black Death, 1588 AD Armada, 1918 Flu & Smog, 2020 Pandemic, 2026 Superstorm) and blast off on Day {season_len} to {next_biome_name}!\n\n"
        f"#Shorts #CommentCivilization #CommentCiv #History #Simulation #WorldBuilding #Gaming"
    )
    ig_caption = (
        f"S{season} Day {day}/{season_len} ({format_year_label(year)} • {era}) — Citizen #{next_id} is open!\n"
        f"{hist_desc_line}"
        f"{req_desc_line}"
        f"{cleanup_desc_line}"
        f"Vote now: {next_vote['option_a']} or {next_vote['option_b']}?\n\n"
        f"Comment to spawn, request a map resource ('add a berry grove' / 'build a fountain'), revive a fallen warrior (+15g), or invite a friend ('Invited by @YourName' for +25g, max 2/day, 10/season)!\n\n"
        f"#commentcivilization #commentciv #history #worldbuilding #simulation #indiegames"
    )

    wp_spotlight_ids = [
        int(w["spotlight"]["citizen_id"])
        for w in waypoints
        if isinstance(w.get("spotlight"), dict) and w["spotlight"].get("citizen_id") is not None
    ]
    spotlight_ids = list(dict.fromkeys(
        wp_spotlight_ids
        + [int(n["id"]) for n in new_list[:6]]
        + [int(u["id"]) for u in upgrades_list[:4]]
        + [int(t["id"]) for t in top3_summary]
        + ([int(great_work["citizen_id"])] if great_work else [])
    ))
    upgraded_levels = {
        str(int(u["id"])): {"from": int(u.get("from_level", 1)), "to": int(u.get("to_level", 2))}
        for u in upgrades_list
    }
    # Prioritized multi-newcomer camera tour list (yesterday's new & returning commenters first, then rotated roster)
    newcomer_tour_ids: list[int] = list(recent_commenter_ids[:8])
    if len(newcomer_tour_ids) < 6 and ranked:
        rot_t = (day * 3 + season * 2) % len(ranked)
        for _, c_rot in (ranked[rot_t:] + ranked[:rot_t]):
            cid_rot = int(c_rot.get("id", -1))
            if cid_rot > 0 and cid_rot not in newcomer_tour_ids and str(c_rot.get("status") or "active") == "active":
                newcomer_tour_ids.append(cid_rot)
            if len(newcomer_tour_ids) >= 6:
                break
    # Pick a varied hero thumbnail timestamp (in ms) for Instagram Reels cover selection (never always 0ms!)
    thumb_offset_candidates = (400, 4800, 9200, 14100, 18200)
    thumb_offset_ms = 0 if is_empty_launch else thumb_offset_candidates[(day + season * 2) % len(thumb_offset_candidates)]

    return {
        "season": season,
        "season_name": season_name,
        "day": day,
        "season_length": season_len,
        "era_index": era_idx,
        "year": year,
        "year_label": format_year_label(year),
        "era": era,
        "era_changed": era_changed,
        "camera_style": camera_style,
        "choreography_style": choreography_style,
        "lighting_mood": lighting_mood,
        "episode_angle": story_angle,
        "thumb_offset_ms": thumb_offset_ms,
        "recent_commenter_ids": recent_commenter_ids,
        "newcomer_tour_ids": newcomer_tour_ids,
        "historical_event": hist_badge_label,
        "historical_note": hist_spoken_ref,
        "epidemic_name": epidemic_name,
        "is_epidemic_day": bool(epidemic_name),
        "unlocked_techs": list(unlocked),
        "dog_tamed": has_dog_tamed,
        "newly_unlocked_tech": newly_unlocked_tech,
        "unlock_label": unlock_label,
        "is_empty_launch": is_empty_launch,
        "roadmap_teaser": "FIRE → CLOTHES → HUTS → WHEEL → BRONZE AGE" if is_empty_launch else "",
        "is_ice_age_warning": is_ice_age_warning,
        "is_flood_warning": is_flood_warning,
        "is_plague_crisis": is_plague_crisis,
        "is_solar_flare": is_solar_flare_day,
        "is_season_finale": is_season_finale,
        "rollover": rollover_info,
        "day1_snapshot_path": state["day1_snapshot_path"],
        "date_utc": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d"),
        "total_population": pop,
        "fallen_total": fallen_total,
        "next_citizen_id": next_id,
        "script": script,
        "word_count": len(script.split()),
        "beats": {"hook": beat1, "citizens": beat2, "landmark": beat3, "cta": beat4},
        "dialogue_turns": [
            {"speaker": "mascot", "beat": "hook", "text": beat1},
            {"speaker": "mascot", "beat": "citizens", "text": beat2},
            {"speaker": "mascot", "beat": "landmark", "text": beat3},
            {"speaker": "mascot", "beat": "cta", "text": beat4},
        ],
        "narrator": narrator_meta,
        "waypoints": waypoints,
        "entity_targets": entity_targets,
        "sfx_cues": sfx_cues,
        "new_citizen_ids": list(dict.fromkeys([int(n["id"]) for n in new_list] + ([int(burrow_reveal_citizen["id"])] if burrow_reveal_citizen is not None else []))),
        "upgraded_citizen_ids": [int(u["id"]) for u in upgrades_list],
        "upgraded_levels": upgraded_levels,
        "spotlight_citizen_ids": spotlight_ids,
        "top3": top3_summary,
        "great_work": great_work,
        "disaster": disaster,
        "battle": battle,
        "revived": revived_list,
        "new_custom_resources": new_custom_resources,
        "custom_resources_total": len(custom_resources),
        "resource_cleanup": resource_cleanup,
        "featured_rejection": featured_rejection,
        "vote_result": vote_result,
        "prev_vote_tally": {"option_a": opt_a, "option_b": opt_b, "votes_a": votes_a, "votes_b": votes_b},
        "active_vote": next_vote,
        "next_milestone": milestone,
        "unlocked_milestones": unlocked_milestones,
        "referrals": referrals_list,
        "title": title,
        "youtube_description": yt_description,
        "instagram_caption": ig_caption,
        "tags": [
            "comment civilization",
            "commentciv",
            f"season {season}",
            season_name.lower(),
            era.lower(),
            "comments build a city",
            "interactive youtube shorts",
            "gaming shorts",
        ],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run 70-day multi-season Comment Civilization simulation.")
    parser.add_argument("--state", default=str(DEFAULT_STATE_PATH), help="Path to world_state.json")
    parser.add_argument("--events", default=str(DEFAULT_EVENTS_PATH), help="Path to daily_events.json")
    parser.add_argument("--plan-out", default=str(DEFAULT_PLAN_PATH), help="Path to write episode_plan.json")
    parser.add_argument("--no-gemini", action="store_true", help="Disable Timekeeper Gemini narration polish")
    args = parser.parse_args(argv)

    state_path = Path(args.state)
    events_path = Path(args.events)
    plan_path = Path(args.plan_out)

    state = load_json(state_path)
    events: dict[str, Any] = {}
    if _safe_path(events_path).is_file():
        events = load_json(events_path)
    else:
        print("[INFO] tmp/daily_events.json not found; simulating quiet day with existing citizens.")

    plan = simulate_day(state, events, enable_timekeeper_gemini=not args.no_gemini)
    save_json_atomic(state_path, state)
    save_json_atomic(plan_path, plan)

    s_len = int(plan.get("season_length") or season_length_for_season(int(plan.get("season", 1))))
    n_meta = plan.get("narrator") or {}
    print(
        f"[OK] Simulated S{plan['season']} ({plan['season_name']}) Day {plan['day']}/{s_len} "
        f"({plan['year_label']}, {plan['era']}): techs={plan['unlocked_techs']}, "
        f"pop={plan['total_population']}, words={plan['word_count']}, "
        f"narrator={n_meta.get('name', 'Milo')}({n_meta.get('engine', 'template')}), "
        f"disaster={plan['disaster']['name'] if plan['disaster'] else 'none'}."
    )
    print(f"[SCRIPT] {plan['script']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
