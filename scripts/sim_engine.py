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
SEASON_LENGTH_DAYS = 49

# Protected coordinate for the original Day 1 Cave / biome starter structure (never deleted on Days 1-49).
CAVE_X = PLAZA_X
CAVE_Y = PLAZA_Y - 125

# (season_name, starter_tech, start_year, landing_label)
SEASON_BIOMES: list[tuple[str, str, int, str]] = [
    ("Earth", "cave", -10000, "Original Cave"),
    ("Mars Colony", "crash_pod", 2090, "Landing Pad"),
    ("Ocean World", "raft", 2200, "Founder Atoll"),
    ("Frostpunk Ice Age", "generator", 1887, "Heat Core"),
    ("Sky Islands", "air_anchor", 2500, "Sky Dock"),
]

# 7 Eras x 7 Days = 49-Day Season: (era_name, years_per_day)
ERAS_7: list[tuple[str, int]] = [
    ("Cave Era", 950),        # Days 1-7   (-10000 -> -3350 BC)
    ("Bronze Age", 360),      # Days 8-14  (-3350  -> -830 BC)
    ("Classical Age", 190),   # Days 15-21 (-830   -> 500 AD)
    ("Medieval Age", 180),    # Days 22-28 (500    -> 1760 AD)
    ("Industrial Age", 28),   # Days 29-35 (1760   -> 1956 AD)
    ("Modern Age", 10),       # Days 36-42 (1956   -> 2026 AD)
    ("Space Age", 9),         # Days 43-49 (2026   -> 2089 AD)
]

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
        "built the Printing Press",
        "raised the Citadel Keep",
        "forged the Knight's Armor",
        "opened the Grand Market",
        "invented the Magnetic Compass",
        "brewed the Plague Cure",
        "built the Great Clocktower",
    ],
    "Industrial Age": [
        "built the Steam Railway",
        "wired the First Power Grid",
        "raised the Iron Foundry",
        "launched the Steel Ocean Liner",
        "flew the First Biplane",
        "built the Suspension Bridge",
        "lit the First City Lamps",
    ],
    "Modern Age": [
        "lit the First Microchip",
        "raised the Glass Skyscraper",
        "wired the Global Network",
        "launched the Solar Grid",
        "built the Bullet Highway",
        "opened the Orbital Tech HQ",
        "trained the First City A I",
    ],
    "Space Age": [
        "launched the First Satellite",
        "ignited the Fusion Core",
        "built the Orbital Launchpad",
        "forged the Colony Hull",
        "charged the Plasma Thrusters",
        "charted the Mars Trajectory",
        "launched the Colony Rocket",
    ],
}

DISASTERS_BY_ERA: dict[str, str] = {
    "Cave Era": "Great Ice Age",
    "Bronze Age": "Sea Raider Siege",
    "Classical Age": "Volcanic Ashfall",
    "Medieval Age": "Great Plague",
    "Industrial Age": "Iron Smog Storm",
    "Modern Age": "Category Five Superstorm",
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
        ("#MILL", "#KNIGHT", "Windmill Fields", "Knight Barracks"),
        ("#PORT", "#BANK", "Caravel Yard", "Royal Treasury"),
    ],
    "Industrial Age": [
        ("#RAIL", "#POWER", "Steam Rail Yard", "Dynamo Plant"),
        ("#MILL", "#LAB", "Brick Factory", "Inventors Lab"),
        ("#BRIDGE", "#PARK", "Steel Depot", "Emerald Park"),
    ],
    "Modern Age": [
        ("#TECH", "#METRO", "Tech HQ Campus", "Highway Hub"),
        ("#SOLAR", "#TOWER", "Solar Array", "Skyline Plaza"),
        ("#STADIUM", "#LAB", "Grand Arena", "Quantum Lab"),
    ],
    "Space Age": [
        ("#ROCKET", "#DOME", "Rocket Launchpad", "Neon Biodome"),
        ("#FUSION", "#ORBIT", "Fusion Reactor", "Orbital Ring"),
        ("#MARS", "#WARP", "Mars Colony Dock", "Starlight Relay"),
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
    },
    "Medieval Age": {
        "statue": "Great Statue",
        "hospital": "Grand Hospital",
        "fountain": "Great Fountain",
        "library": "Royal Archive",
    },
    "Industrial Age": {
        "statue": "Bronze Statue",
        "hospital": "Metro Hospital",
        "fountain": "Civic Fountain",
        "library": "Central Library",
    },
    "Modern Age": {
        "statue": "Glass Spire",
        "hospital": "Med Center",
        "fountain": "Skyline Fountain",
        "library": "Tech Museum",
    },
    "Space Age": {
        "statue": "Star Obelisk",
        "hospital": "Bio-Med Dome",
        "fountain": "Hydro Fountain",
        "library": "Quantum Archive",
    },
}

BUILDING_SPOKEN_BY_ERA: dict[str, dict[int, str]] = {
    "Cave Era": {1: "wooden hut", 2: "mud hut", 3: "longhouse", 4: "stone watchtower"},
    "Bronze Age": {1: "clay hut", 2: "clay home", 3: "courtyard villa", 4: "obelisk tower"},
    "Classical Age": {1: "marble home", 2: "villa", 3: "colonnade manor", 4: "marble tower"},
    "Medieval Age": {1: "cottage", 2: "timber house", 3: "guild manor", 4: "stone castle"},
    "Industrial Age": {1: "brick house", 2: "townhouse", 3: "factory manor", 4: "clock tower"},
    "Modern Age": {1: "studio home", 2: "apartment", 3: "tech campus", 4: "skyscraper"},
    "Space Age": {1: "biodome", 2: "solar villa", 3: "arcology", 4: "neon tower"},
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


def era_index_for_day(day: int) -> int:
    d = max(1, min(SEASON_LENGTH_DAYS, int(day)))
    return (d - 1) // 7


def era_for_day(day: int) -> tuple[str, int]:
    """Returns `(era_name, years_per_day)` for day 1..49 (7 Eras x 7 Days)."""
    return ERAS_7[era_index_for_day(day)]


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

    # Keep active commenters from the final week (days 43-49); fallback to all active if none in week 7.
    recent_active = {
        k: c for k, c in citizens.items()
        if isinstance(c, dict) and c.get("status") == "active" and int(c.get("last_seen_day", 0)) >= SEASON_LENGTH_DAYS - 6
    }
    if not recent_active:
        recent_active = {k: c for k, c in citizens.items() if isinstance(c, dict) and c.get("status") == "active"}

    new_season = old_season + 1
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
        updated["building_name"] = f"{updated['display_name']}'s Shelter"
        updated["gold"] = 0
        updated["season_referrals"] = 0
        updated["last_seen_day"] = 1
        updated["status"] = "active"
        founders[k] = updated

    state["season"] = new_season
    state["season_name"] = new_name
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
    state["great_works"] = []
    state["disasters"] = []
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
        "starter_tech": starter_tech,
        "emperor": emperor_name,
        "founders_count": len(founders),
        "top_3": top3_names,
    }


def _unlock_tech(unlocked: list[str], tech: str) -> bool:
    if tech and tech not in unlocked:
        unlocked.append(tech)
        return True
    return False


def simulate_day(state: dict[str, Any], events: dict[str, Any]) -> dict[str, Any]:
    """Advances one episode day in the 49-day season (auto-rolling over after Day 49)."""
    _ensure_prestige_fields(state)

    rollover_info: dict[str, Any] | None = None
    if int(state.get("day", 0)) >= SEASON_LENGTH_DAYS:
        rollover_info = perform_season_rollover(state)
        print(
            f"[ROLLOVER] Season {rollover_info['from_season']} ({rollover_info['from_season_name']}) -> "
            f"Season {rollover_info['to_season']} ({rollover_info['to_season_name']}); "
            f"Emperor: {rollover_info['emperor']}, Founders carried over: {rollover_info['founders_count']}."
        )

    season = int(state.get("season", 1))
    season_name, starter_tech, _, _ = biome_for_season(season)
    state["season_name"] = season_name
    state["day1_snapshot_path"] = f"state/snapshots/s{season}_day1.png"

    prev_era = str(state.get("era") or "Cave Era")
    day = int(state.get("day", 0)) + 1
    era_idx = era_index_for_day(day)
    era, year_delta = era_for_day(day)
    year = int(state.get("year", -10000)) + (year_delta if season == 1 else max(1, year_delta // 10 if era_idx == 0 else year_delta // 4))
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

    # 14-Day daily micro-unlocks (Week 1 Cave Era + Week 2 Bronze Age).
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
    is_plague_crisis = (day == 27)
    is_season_finale = (day == SEASON_LENGTH_DAYS)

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

    # Disasters: every 7th day (Day 7 Ice Age, Day 14, 21, 28, 35, 42, 49) PLUS Day 27 Medieval Plague Crisis!
    disaster: dict[str, Any] | None = None
    if (day % 7 == 0 and not is_season_finale) or is_plague_crisis:
        d_name = "Great Plague" if is_plague_crisis else DISASTERS_BY_ERA.get(era, "Great Ice Age")
        heroes: list[str] = []
        ruined_names: list[str] = []
        for key, c in citizens.items():
            if not isinstance(c, dict):
                continue
            last_seen = int(c.get("last_seen_day", 0))
            if key in commenters_today or last_seen >= day - 1:
                c["hero_badges"] = int(c.get("hero_badges", 0)) + 1
                c["status"] = "active"
                heroes.append(str(c["display_name"]))
            elif day - last_seen >= 10:
                c["status"] = "ruined"
                ruined_names.append(str(c["display_name"]))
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

    next_vote = state["active_vote"]
    next_id = int(state.get("next_citizen_id", 1))
    milestone = _next_milestone(pop, era, day=day)
    new_list = list(events.get("new_citizens") or [])
    referrals_list = list(events.get("referrals") or [])
    spot_names = [str(n["display_name"]) for n in new_list[:3]]
    if not spot_names and ranked:
        spot_names = [str(c["display_name"]) for _, c in ranked[:3]]
    names_str = _join_names(spot_names) or "our first founders"
    top3_names_str = _join_names([t["display_name"] for t in top3_summary]) or names_str
    leader_name = top3_summary[0]["display_name"] if top3_summary else "our top commenter"
    opt_a_spoken = next_vote["option_a"].lstrip("#").title()
    opt_b_spoken = next_vote["option_b"].lstrip("#").title()
    year_spoken = format_year_label(year)
    next_biome_name = biome_for_season(season + 1)[0]

    is_empty_launch = (day == 1 and pop == 0 and not rollover_info)

    unlock_labels: dict[int, str] = {
        1: "Empty Cave" if is_empty_launch else "Bare Cave",
        2: "Fire",
        3: "Fur Clothes",
        4: "Wood & Huts",
        5: "The Wheel",
        6: "Stone Tools + Ice Age Warning",
        7: "Bronze Age Evolution",
        8: "Bronze Age & River Docks",
        9: "Farming & Granary",
        10: "River Boats & Trade",
        11: "Bronze Walls & Guards",
        12: "First Great Wonder",
        13: "Great Flood Warning",
        14: "Classical Age Evolution",
        15: "Classical Age & Marble Pillars",
        16: "Grand Marble Aqueduct",
        17: "Marble Colosseum",
        18: "High Academy & Scholars",
        19: "Imperial Stone Roads",
        20: "Volcanic Crisis Warning",
    }
    unlock_label = unlock_labels.get(day, (newly_unlocked_tech.replace("_", " ").title() if newly_unlocked_tech else era))

    # Natural CTA — NEVER contains raw "@Name" so edge-tts never speaks "BY AT NAME"!
    cta_line = (
        f"Citizen {next_id} is open right now! "
        f"Comment {opt_a_spoken} or {opt_b_spoken}, or invite a friend to comment your name and earn 25 bonus gold!"
    )

    # Tailored high-retention 4-beat voiceover scripts (~62-74 words -> 22.5-26.5s at +15%, +2Hz).
    # Spoken scripts use "O G" for crisp TTS pronunciation; burned-in captions & banners merge to "OG".
    if is_empty_launch:
        beat1 = "Day 1 of human history—and this freezing cave is completely empty. Zero humans. Zero fire. Zero homes."
        beat2 = "Every comment on this video spawns a real person into this world tomorrow."
        beat3 = "Comment your name right now to become Citizen Number 1, earn the permanent O G badge, and decide who sparks fire on Day 2."
        beat4 = "Follow so you don't miss yourself spawn!"
        hook_toast, hook_icon = "DAY 1: THE EMPTY CAVE", "spark"
        spawn_toast = "0 HUMANS • 0 FIRE • 0 HOMES"
        up_toast = "EVERY COMMENT SPAWNS A HUMAN!"
        gw_toast = "WEEK 1 UNLOCK ROADMAP"
        vote_toast = "CLAIM PERMANENT [OG] BADGE!"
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
        beat4 = f"Citizen {next_id} is open! Comment Trade or War right now, or invite a friend to comment your name and earn 25 bonus gold!"
        hook_toast, hook_icon = "RIVER BOATS LAUNCHED!", "star"
        spawn_toast = f"{pop} CITIZENS AT THE DOCKS!"
        up_toast = "WOODEN SAILBOATS ACTIVE!"
        gw_toast = f"{leader_name.upper()} LEADS THE FLEET!"
        vote_toast = "VOTE #TRADE OR #WAR!"
    elif day == 11:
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
        beat1 = f"The Great Flood crashed over the docks, and {h_cnt} {'commenter' if h_cnt == 1 else 'commenters'} survived as Heroes!"
        beat2 = f"Now the Bronze Age ends—and {pop} citizens unlock gleaming marble pillars in the Classical Age!"
        beat3 = f"Shoutout to {names_str}! Even the Original Cave survived the flood right at the heart of our city!"
        beat4 = cta_line
        hook_toast, hook_icon = "BRONZE AGE FINALE!", "bolt"
        spawn_toast = f"{h_cnt} FLOOD HEROES!"
        up_toast = "MARBLE PILLARS UNLOCKED!"
        gw_toast = "ENTERING CLASSICAL AGE!"
        vote_toast = "WEEK 3: CLASSICAL AGE!"
    elif is_plague_crisis:
        h_cnt = disaster["heroes_count"] if disaster else pop
        beat1 = f"A Great Plague just swept our Medieval kingdom! {h_cnt} active {'commenter' if h_cnt == 1 else 'commenters'} survived as {'a hero' if h_cnt == 1 else 'heroes'}!"
        beat2 = f"Welcome {names_str}! Inactive homes decayed to ruins, but commenting restores them right away."
        beat3 = f"{leader_name} defends the crown while our Grand Hospital leads the cure. Industrial tech arrives soon!"
        beat4 = cta_line
        hook_toast, hook_icon = "MEDIEVAL PLAGUE CRISIS!", "bolt"
        spawn_toast = f"{h_cnt} PLAGUE SURVIVORS!"
        up_toast = "COMMENT TO RESTORE RUINS!"
        gw_toast = f"{leader_name.upper()} LEADS THE CURE!"
        vote_toast = f"{vote_result['winner']} WON THE VOTE!" if vote_result else "INDUSTRIAL AGE SOON!"
    elif is_season_finale:
        beat1 = f"Day 49 Finale! After 7 epic eras on {season_name}, our rocket launches to {next_biome_name}!"
        beat2 = f"All {pop} active commenters board the ship as permanent Founders, keeping every legacy badge forever!"
        beat3 = f"{leader_name} enters the Hall of Fame as Season {season} Emperor! Tomorrow starts Season {season + 1}!"
        beat4 = f"Comment right now to board the ship and claim a permanent Season {season + 1} O G badge!"
        hook_toast, hook_icon = f"FINALE: LAUNCH TO {next_biome_name.upper()}!", "flame"
        spawn_toast = f"{pop} FOUNDERS BOARDING!"
        up_toast = f"S{season} EMPEROR: {leader_name.upper()}!"
        gw_toast = "49 DAYS COMPLETED!"
        vote_toast = f"SEASON {season + 1} TOMORROW!"
    else:
        # Weeks 3-7 standard high-retention script.
        if disaster is not None:
            beat1 = f"A {disaster['name']} just slammed into {pop} commenters, and inactive homes are crumbling!"
            hook_toast, hook_icon = f"{disaster['name'].upper()} STRIKES!", "bolt"
        elif era_changed:
            beat1 = f"We just evolved into the {era}, and {pop} commenters unlocked brand new architecture!"
            hook_toast, hook_icon = f"NEW ERA: {era.upper()}!", "star"
        else:
            beat1 = f"{pop} commenters rule the {era} in {year_spoken}, and {leader_name} holds the crown!"
            hook_toast, hook_icon = f"{leader_name.upper()} LEADS THE {era.upper()}!", "crown"
        up_top = sorted(upgrades_list, key=lambda u: int(u.get("to_level", 1)), reverse=True)[0] if upgrades_list else None
        if up_top:
            beat2 = f"Welcome {names_str}! {len(upgrades_list)} homes upgraded fast, led by {up_top['display_name']}'s level {up_top['to_level']} {_building_spoken_label(era, int(up_top['to_level']))}."
        else:
            beat2 = f"Welcome {names_str}! Our {era} city keeps expanding around the Original Cave."
        if great_work and vote_result:
            beat3 = f"Hero {great_work['display_name']} {great_work['achievement']}, while {vote_result['winner'].lstrip('#').title()} built our {vote_result['district_name']}!"
        elif great_work:
            beat3 = f"Hero {great_work['display_name']} {great_work['achievement']}, claiming the {m_titles['statue']}!"
        else:
            beat3 = f"Top three commenters own permanent landmarks right beside the Original Cave!"
        beat4 = cta_line
        spawn_toast = f"+{len(new_list)} NEW CITIZENS!" if new_list else f"{pop} ACTIVE CITIZENS!"
        up_toast = f"{len(upgrades_list)} HOMES UPGRADED!" if upgrades_list else f"{era.upper()} GROWING!"
        gw_toast = f"{great_work['display_name'].upper()} {great_work['achievement'].upper()}!"[:34] if great_work else f"THE {era.upper()}!"
        vote_toast = f"{vote_result['winner']} WON THE VOTE!" if vote_result else f"VOTE {next_vote['option_a']} OR {next_vote['option_b']}!"

    script = f"{beat1} {beat2} {beat3} {beat4}"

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
            {"t_start": 0.0, "t_end": 4.2, "target_x": CAVE_X - 40, "target_y": CAVE_Y + 35, "zoom": 1.48, "callout": hook_toast, "icon": hook_icon, "beat": "hook", "focus_id": -1},
            {"t_start": 4.2, "t_end": 8.4, "target_x": CAVE_X + 60, "target_y": CAVE_Y + 55, "zoom": 1.76, "callout": spawn_toast, "icon": "bolt", "beat": "spawn", "focus_id": -1},
            {"t_start": 8.4, "t_end": 12.6, "target_x": CAVE_X, "target_y": CAVE_Y + 75, "zoom": 1.56, "callout": up_toast, "icon": "spark", "beat": "upgrade", "focus_id": -1},
            {"t_start": 12.6, "t_end": 16.8, "target_x": CAVE_X, "target_y": CAVE_Y + 60, "zoom": 1.32, "callout": gw_toast, "icon": "star", "beat": "roadmap", "focus_id": -1},
            {"t_start": 16.8, "t_end": 20.8, "target_x": CAVE_X, "target_y": CAVE_Y + 92, "zoom": 1.80, "callout": vote_toast, "icon": "crown", "beat": "monument", "focus_id": -1},
            {"t_start": 20.8, "t_end": 25.0, "target_x": PLAZA_X, "target_y": PLAZA_Y + 120, "zoom": 0.88, "callout": "COMMENT NOW FOR CITIZEN #1!", "icon": "down", "beat": "cta", "focus_id": -1},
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
        waypoints = [
            _with_spotlight({"t_start": 0.0, "t_end": 4.2, "target_x": CAVE_X, "target_y": CAVE_Y + 80, "zoom": 1.24, "callout": hook_toast, "icon": hook_icon, "beat": "hook", "focus_id": leader_id}, hook_spot),
            _with_spotlight({"t_start": 4.2, "t_end": 8.6, "target_x": CAVE_X - 70, "target_y": CAVE_Y + 110, "zoom": 1.88, "callout": spawn_toast, "icon": "spark", "beat": "spawn", "focus_id": spawn_id}, spawn_spot),
            _with_spotlight({"t_start": 8.6, "t_end": 13.0, "target_x": CAVE_X + 75, "target_y": CAVE_Y + 95, "zoom": 1.92, "callout": up_toast, "icon": "flame" if day == 2 else "spark", "beat": "upgrade", "focus_id": cave_up_cid}, cave_up_spot),
            _with_spotlight({"t_start": 13.0, "t_end": 17.4, "target_x": CAVE_X, "target_y": CAVE_Y + 25, "zoom": 1.82, "callout": gw_toast, "icon": "flame", "beat": "great_work", "focus_id": cave_gw_cid}, cave_gw_spot),
            {"t_start": 17.4, "t_end": 21.2, "target_x": PLAZA_X, "target_y": PLAZA_Y + 15, "zoom": 1.48, "callout": vote_toast, "icon": "vote", "beat": "monument", "focus_id": -1},
            {"t_start": 21.2, "t_end": 26.2, "target_x": PLAZA_X, "target_y": PLAZA_Y + 25, "zoom": 1.02, "callout": f"CITIZEN #{next_id} IS OPEN!", "icon": "down", "beat": "cta", "focus_id": -1},
        ]
    else:
        spawn_xy = (int(spawn_pick["x"]), int(spawn_pick["y"])) if spawn_pick else (PLAZA_X + 260, PLAZA_Y - 190)
        up_xy = (int(upgrade_focus_item["x"]), int(upgrade_focus_item["y"])) if upgrade_focus_item else (CAVE_X, CAVE_Y)
        gw_xy = (CAVE_X, CAVE_Y - 75) if day in (7, 8) else ((int(top3_summary[0]["x"]), int(top3_summary[0]["y"])) if top3_summary else (CAVE_X, CAVE_Y))
        if day in (8, 10, 13):
            mon_xy = (PLAZA_X, 1860)  # Showcase Bronze Age river docks / sailing boats / swelling flood river!
        elif day == 16:
            mon_xy = (PLAZA_X, 560)   # Showcase Classical Age elevated white marble Aqueduct!
        elif day == 17:
            mon_xy = (1585, 1345)     # Showcase Classical Age Marble Colosseum amphitheater!
        else:
            mon_xy = (int(vote_result["x"]), int(vote_result["y"])) if vote_result else (PLAZA_X - 235, PLAZA_Y + 10)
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
        waypoints = [
            _with_spotlight({"t_start": 0.0, "t_end": 4.2, "target_x": PLAZA_X, "target_y": PLAZA_Y - 25, "zoom": 1.12, "callout": hook_toast, "icon": hook_icon, "beat": "hook", "focus_id": leader_id}, hook_spot),
            _with_spotlight({"t_start": 4.2, "t_end": 8.6, "target_x": spawn_xy[0], "target_y": spawn_xy[1], "zoom": 1.88, "callout": spawn_toast, "icon": "spark", "beat": "spawn", "focus_id": spawn_id}, spawn_spot),
            _with_spotlight({"t_start": 8.6, "t_end": 13.4, "target_x": up_xy[0], "target_y": up_xy[1], "zoom": 2.00, "callout": up_toast, "icon": "up", "beat": "upgrade", "focus_id": up_id}, up_spot),
            _with_spotlight({"t_start": 13.4, "t_end": 17.6, "target_x": gw_xy[0], "target_y": gw_xy[1], "zoom": 1.44 if day in (7, 8) else 1.72, "callout": gw_toast, "icon": "flame", "beat": "great_work", "focus_id": gw_cid}, gw_spot),
            {"t_start": 17.6, "t_end": 21.4, "target_x": mon_xy[0], "target_y": mon_xy[1], "zoom": 1.56 if day in (8, 10, 13) else 1.66, "callout": vote_toast, "icon": "vote", "beat": "monument", "focus_id": -1},
            {"t_start": 21.4, "t_end": 26.5, "target_x": PLAZA_X, "target_y": PLAZA_Y + 35, "zoom": 0.94, "callout": f"CITIZEN #{next_id} IS OPEN!", "icon": "down", "beat": "cta", "focus_id": -1},
        ]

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
        title = f"S{season} Day 49 Finale: Launching to {next_biome_name}! #Shorts"
    elif is_empty_launch:
        title = f"S{season} Day 1: This Cave Is Completely Empty... Claim Citizen #1! #Shorts"
    elif is_ice_age_warning:
        title = f"S{season} Day 6: Ice Age Hits Tomorrow! Comment Now #Shorts"
    elif is_flood_warning:
        title = f"S{season} Day 13: Great Flood Hits Tomorrow! Comment Now #Shorts"
    elif day == 1:
        title = f"S{season} Day 1: {pop} Comments Wake Up in a Dark Cave #Shorts"
    elif day == 2:
        title = f"S{season} Day 2: {leader_name} Sparks the First Fire! #Shorts"
    elif day == 3:
        title = f"S{season} Day 3: Our Cave Tribe Unlocks Clothes! #Shorts"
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
        title = f"S{season} Day 14: Bronze Age Finale -> Classical Age! #Shorts"
    elif disaster:
        title = f"S{season} Day {day}: {disaster['name']} Hits Our {era}! #Shorts"
    else:
        title = f"S{season} Day {day}: {pop} Comments Build the {era} #Shorts"
    title = title[:98]

    yt_description = (
        f"Season {season} ({season_name}) — Day {day}/49 ({format_year_label(year)} — {era}) of Comment Civilization (@CommentCiv)!\n"
        f"Every comment spawns or evolves a real citizen across 7 eras in 49 days.\n\n"
        f"HOW TO PLAY:\n"
        f"- Comment anything to claim Citizen #{next_id} (Days 1-7 unlock permanent [S{season} OG] badge!)\n"
        f"- Vote on tomorrow's district: {next_vote['option_a']} or {next_vote['option_b']}\n"
        f"- Invite a friend to comment 'Invited by @YourName' so YOU earn +25 GOLD (max 2/day, 10/season)!\n"
        f"- Survive weekly crises (Day 7 Ice Age, Day 14 Great Flood, Day 27 Plague) and reach the Day 49 rocket launch to {next_biome_name}!\n\n"
        f"#Shorts #CommentCivilization #CommentCiv #Simulation #WorldBuilding #Gaming"
    )
    ig_caption = (
        f"S{season} Day {day}/49 ({season_name} • {era}) — Citizen #{next_id} is open!\n"
        f"Vote now: {next_vote['option_a']} or {next_vote['option_b']}?\n\n"
        f"Invite a friend to comment 'Invited by @YourName' to earn +25 bonus gold (max 2/day, 10/season) and follow @CommentCiv to unlock your permanent [OG] badge!\n\n"
        f"#commentcivilization #commentciv #worldbuilding #simulation #indiegames"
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

    return {
        "season": season,
        "season_name": season_name,
        "day": day,
        "season_length": SEASON_LENGTH_DAYS,
        "era_index": era_idx,
        "year": year,
        "year_label": format_year_label(year),
        "era": era,
        "era_changed": era_changed,
        "unlocked_techs": list(unlocked),
        "dog_tamed": has_dog_tamed,
        "newly_unlocked_tech": newly_unlocked_tech,
        "unlock_label": unlock_label,
        "is_empty_launch": is_empty_launch,
        "roadmap_teaser": "FIRE → CLOTHES → HUTS → WHEEL → BRONZE AGE" if is_empty_launch else "",
        "is_ice_age_warning": is_ice_age_warning,
        "is_flood_warning": is_flood_warning,
        "is_plague_crisis": is_plague_crisis,
        "is_season_finale": is_season_finale,
        "rollover": rollover_info,
        "day1_snapshot_path": state["day1_snapshot_path"],
        "date_utc": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d"),
        "total_population": pop,
        "next_citizen_id": next_id,
        "script": script,
        "word_count": len(script.split()),
        "beats": {"hook": beat1, "citizens": beat2, "landmark": beat3, "cta": beat4},
        "waypoints": waypoints,
        "sfx_cues": sfx_cues,
        "new_citizen_ids": [int(n["id"]) for n in new_list],
        "upgraded_citizen_ids": [int(u["id"]) for u in upgrades_list],
        "upgraded_levels": upgraded_levels,
        "spotlight_citizen_ids": spotlight_ids,
        "top3": top3_summary,
        "great_work": great_work,
        "disaster": disaster,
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
    parser = argparse.ArgumentParser(description="Run 49-day multi-season Comment Civilization simulation.")
    parser.add_argument("--state", default=str(DEFAULT_STATE_PATH), help="Path to world_state.json")
    parser.add_argument("--events", default=str(DEFAULT_EVENTS_PATH), help="Path to daily_events.json")
    parser.add_argument("--plan-out", default=str(DEFAULT_PLAN_PATH), help="Path to write episode_plan.json")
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

    plan = simulate_day(state, events)
    save_json_atomic(state_path, state)
    save_json_atomic(plan_path, plan)

    print(
        f"[OK] Simulated S{plan['season']} ({plan['season_name']}) Day {plan['day']}/49 "
        f"({plan['year_label']}, {plan['era']}): techs={plan['unlocked_techs']}, "
        f"pop={plan['total_population']}, words={plan['word_count']}, "
        f"disaster={plan['disaster']['name'] if plan['disaster'] else 'none'}."
    )
    print(f"[SCRIPT] {plan['script']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
