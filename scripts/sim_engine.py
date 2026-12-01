#!/usr/bin/env python3
"""Module 3: Simulation & Script Engine for Comment Civilization (@CommentCiv).

Advances `state/world_state.json` by 1 episode day with era-based time scaling (100-day season),
dynasty generations, Top 3 permanent monuments, population milestones, daily Great Works,
every-7th-day disasters, and tech vote resolution. Outputs `tmp/episode_plan.json` with a
fast-paced 25–28s (~65–75 word) 4-beat voiceover script and smooth camera waypoints.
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

# (max_day, era_name, years_per_day)
ERA_SCHEDULE: list[tuple[int, str, int]] = [
    (10, "Stone Age", 700),
    (30, "Bronze & Iron Age", 175),
    (55, "Medieval & Renaissance", 50),
    (85, "Industrial & Modern", 9),
    (10000, "Space Age", 100),
]

GREAT_WORKS_BY_ERA: dict[str, list[str]] = {
    "Stone Age": [
        "tamed Wild Fire",
        "invented the Stone Wheel",
        "carved the First Spear",
        "woven the Dawn Sail",
        "painted the Sun Cavern",
        "planted the First Harvest",
        "built the Timber Bridge",
        "shaped Clay Pottery",
        "charted the Star Circle",
        "forged the Bone Flute",
    ],
    "Bronze & Iron Age": [
        "forged the First Bronze Blade",
        "built the Grand Aqueduct",
        "invented Written Script",
        "minted the First Gold Coin",
        "raised the Sun Lighthouse",
        "cast the Iron Chariot",
        "opened the Spice Road",
        "founded the First Senate",
    ],
    "Medieval & Renaissance": [
        "built the Printing Press",
        "raised the Great Clocktower",
        "charted the Western Ocean",
        "crafted the Star Telescope",
        "forged the Citadel Gate",
        "opened the Royal University",
        "invented the Magnetic Compass",
    ],
    "Industrial & Modern": [
        "built the Steam Railway",
        "wired the First Power Grid",
        "flew the First Biplane",
        "broadcast the Global Radio",
        "launched the Ocean Liner",
        "built the Suspension Bridge",
        "lit the First Microchip",
    ],
    "Space Age": [
        "launched the First Satellite",
        "ignited the Fusion Core",
        "built the Lunar Elevator",
        "terraformed the Glass Crater",
        "opened the Warp Relay",
        "launched the Deep Star Probe",
    ],
}

DISASTERS_BY_ERA: dict[str, str] = {
    "Stone Age": "Great Ice Storm",
    "Bronze & Iron Age": "Iron Raider Siege",
    "Medieval & Renaissance": "Shadow Plague",
    "Industrial & Modern": "Category Five Superstorm",
    "Space Age": "Coronal Solar Flare",
}

VOTE_ROTATION_BY_ERA: dict[str, list[tuple[str, str, str, str]]] = {
    "Stone Age": [
        ("#FARM", "#FORT", "Golden Farmstead", "Stone Bastion"),
        ("#HUNT", "#FIRE", "Hunter Lodge", "Great Hearth"),
        ("#MINE", "#DOCK", "Flint Quarry", "River Dock"),
    ],
    "Bronze & Iron Age": [
        ("#FORGE", "#TEMPLE", "Bronze Foundry", "Sun Temple"),
        ("#MARKET", "#WALL", "Grand Bazaar", "Bronze Rampart"),
        ("#PORT", "#SCHOOL", "Amber Harbor", "Scroll Academy"),
    ],
    "Medieval & Renaissance": [
        ("#CASTLE", "#GUILD", "High Keep", "Artisan Guild"),
        ("#MILL", "#BANK", "Windmill Fields", "Royal Treasury"),
        ("#SHIP", "#TOWER", "Caravel Yard", "Watcher Spire"),
    ],
    "Industrial & Modern": [
        ("#RAIL", "#LAB", "Central Station", "Steam Lab"),
        ("#POWER", "#PARK", "Turbine Plant", "Emerald Park"),
        ("#AERO", "#METRO", "Airship Field", "Metro Hub"),
    ],
    "Space Age": [
        ("#ORBIT", "#DOME", "Launchpad Array", "Emerald Biodome"),
        ("#SOLAR", "#WARP", "Orbital Solar Ring", "Starlight Relay"),
        ("#AI", "#MARS", "Quantum Nexus", "Mars Colony Dock"),
    ],
}

DISTRICT_SPOTS: list[tuple[int, int]] = [
    (680, 1200),
    (1720, 1200),
    (1200, 680),
    (1200, 1650),
    (700, 740),
    (1700, 740),
    (700, 1620),
    (1700, 1620),
]

POP_MILESTONES: list[tuple[int, str, str, int, int]] = [
    (10, "Grand Library", "library", PLAZA_X, PLAZA_Y + 195),
    (25, "Obsidian Forum", "forum", PLAZA_X - 315, PLAZA_Y - 195),
    (50, "Royal Observatory", "observatory", PLAZA_X + 315, PLAZA_Y - 195),
    (100, "Starlight Citadel", "citadel", PLAZA_X + 315, PLAZA_Y + 195),
    (200, "Eternal Monolith", "monolith", PLAZA_X - 315, PLAZA_Y + 195),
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


def era_for_day(day: int) -> tuple[str, int]:
    """Returns `(era_name, years_per_day)` for the given episode day."""
    d = max(1, int(day))
    for max_day, era_name, step in ERA_SCHEDULE:
        if d <= max_day:
            return era_name, step
    return "Space Age", 100


def format_year_label(year: int) -> str:
    y = int(year)
    if y < 0:
        return f"{abs(y):,} BC"
    if y == 0:
        return "1 AD"
    return f"{y:,} AD"


def format_year_spoken(year: int) -> str:
    y = int(year)
    if y < 0:
        return f"{abs(y)} B C"
    if y == 0:
        return "year 1"
    return f"{y}"


def _district_label_for_tag(tag: str) -> str:
    upper = str(tag or "").strip().upper()
    for entries in VOTE_ROTATION_BY_ERA.values():
        for opt_a, opt_b, label_a, label_b in entries:
            if upper == opt_a:
                return label_a
            if upper == opt_b:
                return label_b
    clean = upper.lstrip("#").title() or "Haven"
    return f"{clean} Quarter"


def _pick_next_vote(era: str, day: int, prev_a: str, prev_b: str) -> dict[str, Any]:
    pool = VOTE_ROTATION_BY_ERA.get(era) or VOTE_ROTATION_BY_ERA["Stone Age"]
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


def _next_milestone(pop: int) -> dict[str, Any]:
    for target, label, kind, x, y in POP_MILESTONES:
        if pop < target:
            return {"target": target, "current": pop, "label": label, "kind": kind, "x": x, "y": y}
    top = POP_MILESTONES[-1]
    return {"target": max(top[0], pop), "current": pop, "label": top[1], "kind": top[2], "x": top[3], "y": top[4]}


def _join_names(names: list[str]) -> str:
    clean = [n.strip() for n in names if n and n.strip()]
    if not clean:
        return ""
    if len(clean) == 1:
        return clean[0]
    if len(clean) == 2:
        return f"{clean[0]} and {clean[1]}"
    return ", ".join(clean[:-1]) + f", and {clean[-1]}"


def simulate_day(state: dict[str, Any], events: dict[str, Any]) -> dict[str, Any]:
    """Runs one full day of world simulation and returns the `episode_plan` dictionary."""
    prev_era = str(state.get("era") or "Stone Age")
    day = int(state.get("day", 0)) + 1
    era, year_delta = era_for_day(day)
    year = int(state.get("year", -10000)) + year_delta
    era_changed = day > 1 and era != prev_era

    state["day"] = day
    state["year"] = year
    state["era"] = era

    citizens: dict[str, dict[str, Any]] = state.setdefault("citizens", {})
    new_keys = {str(n.get("key")) for n in (events.get("new_citizens") or []) if isinstance(n, dict)}
    commenters_today = set(events.get("commenters_today") or [])

    # Dynasty generation advancement whenever accumulated year delta crosses >= 30 years.
    bank = int(state.get("dynasty_year_bank", 0)) + year_delta
    dynasty_tick = bank >= 30
    if dynasty_tick:
        bank = bank % 30 if year_delta < 30 else 0
    state["dynasty_year_bank"] = bank

    if dynasty_tick:
        for key, c in citizens.items():
            if not isinstance(c, dict) or c.get("status") != "active":
                continue
            # Brand-new 1-comment citizens stay Gen 1 on their founding episode so dynasties show progression.
            if key in new_keys and int(c.get("total_comments", 1)) <= 1:
                continue
            c["dynasty_gen"] = int(c.get("dynasty_gen", 1)) + 1

    # Top 3 commentators -> unlock/update permanent plaza landmarks.
    ranked = rank_citizens(citizens)
    monuments: list[dict[str, Any]] = state.setdefault("monuments", [])
    top3_slots = [
        ("top_1", "Great Statue", "statue", PLAZA_X, PLAZA_Y - 195),
        ("top_2", "Grand Hospital", "hospital", PLAZA_X + 205, PLAZA_Y),
        ("top_3", "Great Fountain", "fountain", PLAZA_X - 205, PLAZA_Y),
    ]
    top3_summary: list[dict[str, Any]] = []
    for idx, (slot, base_label, kind, mx, my) in enumerate(top3_slots):
        if idx < len(ranked):
            ckey, cdata = ranked[idx]
            cname = str(cdata["display_name"])
            mon = _upsert_monument(monuments, slot, f"{base_label} of {cname}", cname, mx, my, era, kind)
            top3_summary.append({
                "rank": idx + 1,
                "key": ckey,
                "id": int(cdata["id"]),
                "display_name": cname,
                "score": int(cdata.get("total_comments", 0)) + int(cdata.get("gold", 0)),
                "gold": int(cdata.get("gold", 0)),
                "monument": mon["name"],
                "x": mx,
                "y": my,
            })

    # Unlock population milestone landmarks.
    pop = len(citizens)
    state["total_population"] = pop
    unlocked_milestones: list[str] = []
    existing_slots = {str(m.get("slot")) for m in monuments}
    for target, label, kind, mx, my in POP_MILESTONES:
        slot = f"pop_{target}"
        if pop >= target and slot not in existing_slots:
            _upsert_monument(monuments, slot, label, f"{pop} Citizens", mx, my, era, kind)
            unlocked_milestones.append(label)

    # Great Work: pick 1 active high-streak citizen (avoid repeating yesterday's honoree if possible).
    great_works: list[dict[str, Any]] = state.setdefault("great_works", [])
    last_gw_key = str(great_works[-1].get("citizen_key") or "") if great_works else ""
    active_ranked = sorted(
        [(k, c) for k, c in citizens.items() if isinstance(c, dict) and c.get("status") == "active"],
        key=lambda item: (
            0 if (item[0] == last_gw_key and len(citizens) > 1) else 1,
            int(item[1].get("streak", 0)),
            int(item[1].get("total_comments", 0)) + int(item[1].get("gold", 0)),
            -int(item[1].get("id", 999999)),
        ),
        reverse=True,
    )
    great_work: dict[str, Any] | None = None
    if active_ranked:
        gw_key, gw_cit = active_ranked[0]
        era_works = GREAT_WORKS_BY_ERA.get(era) or GREAT_WORKS_BY_ERA["Stone Age"]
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
            "x": int(gw_cit["x"]),
            "y": int(gw_cit["y"]),
        }
        great_works.append(great_work)
        state["great_works"] = great_works[-120:]

    # Weekly Disaster on every 7th day.
    disaster: dict[str, Any] | None = None
    if day % 7 == 0:
        d_name = DISASTERS_BY_ERA.get(era, "Great Ice Storm")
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

    # Tech Vote Resolution -> spawn permanent district if votes exist, then rotate tomorrow's vote.
    prev_vote = dict(state.get("active_vote") or {})
    opt_a = str(prev_vote.get("option_a") or "#FARM")
    opt_b = str(prev_vote.get("option_b") or "#FORT")
    votes_a = int(prev_vote.get("votes_a", 0))
    votes_b = int(prev_vote.get("votes_b", 0))
    vote_result: dict[str, Any] | None = None
    districts: list[dict[str, Any]] = state.setdefault("districts", [])
    if votes_a + votes_b > 0:
        winner = opt_a if votes_a >= votes_b else opt_b
        winner_votes = votes_a if votes_a >= votes_b else votes_b
        loser = opt_b if winner == opt_a else opt_a
        loser_votes = votes_b if winner == opt_a else votes_a
        d_label = _district_label_for_tag(winner)
        dx, dy = DISTRICT_SPOTS[len(districts) % len(DISTRICT_SPOTS)]
        district_rec = {
            "day": day,
            "tag": winner,
            "name": d_label,
            "era_built": era,
            "x": dx,
            "y": dy,
        }
        districts.append(district_rec)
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
            "votes_a": 0,
            "votes_b": 0,
        }

    next_vote = state["active_vote"]
    next_id = int(state.get("next_citizen_id", 1))
    milestone = _next_milestone(pop)

    # Build fast-paced 25–28s (~65–75 word) 4-beat voiceover script.
    new_list = list(events.get("new_citizens") or [])
    upgrades_list = list(events.get("upgrades") or [])
    referrals_list = list(events.get("referrals") or [])

    year_spoken = format_year_spoken(year)
    if disaster is not None:
        beat1 = f"Day {day}, {year_spoken}: a {disaster['name']} strikes our {era} city, testing every citizen!"
    elif era_changed:
        beat1 = f"Day {day}, {year_spoken}: Comment Civilization enters the {era}, with {pop} citizens!"
    elif top3_summary:
        leader = top3_summary[0]
        beat1 = f"Day {day}, {year_spoken}: {leader['display_name']} leads our {era} empire as {pop} citizens rise!"
    else:
        beat1 = f"Day {day}, {year_spoken}: the {era} begins, and our empty valley awaits its very first founder!"

    # Beat 2: New citizens & upgrades (spotlight 3–4 specific names + dynasty gens).
    spot_names: list[str] = []
    for n in new_list[:3]:
        ck = n.get("key")
        cobj = citizens.get(ck, {})
        gen = int(cobj.get("dynasty_gen", 1))
        spot_names.append(f"{n['display_name']} Gen {gen}")
    if new_list and upgrades_list:
        up_top = sorted(upgrades_list, key=lambda u: int(u.get("to_level", 1)), reverse=True)[0]
        ref_note = f" thanks to {referrals_list[0]['invitee']}'s referral bonus" if referrals_list else ""
        beat2 = (
            f"{len(new_list)} new citizens joined today, including {_join_names(spot_names)}. "
            f"{len(upgrades_list)} homes upgraded, led by {up_top['display_name']}'s level {up_top['to_level']} "
            f"{up_top['building_name'].split()[-1]}{ref_note}!"
        )
    elif new_list:
        beat2 = (
            f"{len(new_list)} new citizens settled around the square today, welcoming {_join_names(spot_names)} "
            f"to build our growing village!"
        )
    elif upgrades_list:
        up_top = upgrades_list[0]
        beat2 = (
            f"Returning legends powered {len(upgrades_list)} building upgrades today, "
            f"raising {up_top['building_name']} to level {up_top['to_level']}!"
        )
    else:
        beat2 = (
            "The campfire burns brightly beside the river, with starter huts ready for our first founding dynasty "
            "and a brand new town square."
        )

    # Beat 3: Great Work / Top 3 Monument / Winning Vote.
    if great_work and vote_result and top3_summary:
        beat3 = (
            f"Today's hero {great_work['display_name']} {great_work['achievement']}! "
            f"{vote_result['winner'].lstrip('#')} won the vote, building our {vote_result['district_name']}, "
            f"while {top3_summary[0]['display_name']} claimed the Great Statue."
        )
    elif great_work and top3_summary:
        beat3 = (
            f"In a historic breakthrough, {great_work['display_name']} {great_work['achievement']}, "
            f"while {top3_summary[0]['display_name']} claims the permanent Great Statue in the plaza."
        )
    elif vote_result:
        beat3 = (
            f"{vote_result['winner'].lstrip('#')} won the vote {vote_result['winner_votes']} to "
            f"{vote_result['loser_votes']}, unlocking our new {vote_result['district_name']}!"
        )
    else:
        beat3 = (
            "Our Top three commentators earn permanent statues, hospitals, and fountains right in the plaza, "
            "remembered all the way to the Space Age."
        )

    # Beat 4: CTA.
    opt_a_spoken = next_vote["option_a"].lstrip("#")
    opt_b_spoken = next_vote["option_b"].lstrip("#")
    beat4 = (
        f"Citizen number {next_id} is open! Comment hashtag {opt_a_spoken} or hashtag {opt_b_spoken} to join tomorrow, "
        f"or say invited by at Name for fifty bonus gold."
    )

    script = f"{beat1} {beat2} {beat3} {beat4}"

    # Build smooth 6-waypoint cinematic camera choreography across the 2400x2400 world.
    spawn_focus = (int(new_list[0]["x"]), int(new_list[0]["y"]), str(new_list[0]["display_name"])) if new_list else (PLAZA_X + 260, PLAZA_Y - 190, "Starter Plots")
    upgrade_focus_item = sorted(upgrades_list, key=lambda u: int(u.get("to_level", 1)), reverse=True)[0] if upgrades_list else None
    upgrade_focus = (int(upgrade_focus_item["x"]), int(upgrade_focus_item["y"]), f"LVL {upgrade_focus_item['to_level']} • {upgrade_focus_item['display_name']}") if upgrade_focus_item else (PLAZA_X - 240, PLAZA_Y + 150, "Village Plots")
    gw_focus = (int(great_work["x"]), int(great_work["y"]), f"{great_work['display_name']}: {great_work['achievement'].title()}") if great_work else (PLAZA_X, PLAZA_Y - 195, "Great Statue Plot")
    mon_focus = (
        (int(vote_result["x"]), int(vote_result["y"]), f"{vote_result['winner']} WON • {vote_result['district_name'].upper()}")
        if vote_result
        else (PLAZA_X, PLAZA_Y - 170, f"#1 {top3_summary[0]['display_name'].upper()}" if top3_summary else "PLAZA MONUMENTS")
    )

    hook_callout = f"DISASTER: {disaster['name'].upper()}" if disaster else (f"NEW ERA: {era.upper()}" if era_changed else f"DAY {day} • {format_year_label(year)}")
    waypoints = [
        {"t_start": 0.0, "t_end": 4.2, "target_x": PLAZA_X, "target_y": PLAZA_Y - 30, "zoom": 1.18, "callout": hook_callout, "beat": "hook"},
        {"t_start": 4.2, "t_end": 9.2, "target_x": spawn_focus[0], "target_y": spawn_focus[1], "zoom": 1.92, "callout": f"+{len(new_list)} NEW CITIZENS" if new_list else "OPEN FOUNDER PLOTS", "beat": "spawn"},
        {"t_start": 9.2, "t_end": 14.2, "target_x": upgrade_focus[0], "target_y": upgrade_focus[1], "zoom": 2.02, "callout": upgrade_focus[2].upper(), "beat": "upgrade"},
        {"t_start": 14.2, "t_end": 18.4, "target_x": gw_focus[0], "target_y": gw_focus[1], "zoom": 1.88, "callout": f"GREAT WORK • {gw_focus[2][:26].upper()}", "beat": "great_work"},
        {"t_start": 18.4, "t_end": 22.2, "target_x": mon_focus[0], "target_y": mon_focus[1], "zoom": 1.65, "callout": mon_focus[2][:32].upper(), "beat": "monument"},
        {"t_start": 22.2, "t_end": 27.5, "target_x": PLAZA_X, "target_y": PLAZA_Y + 40, "zoom": 0.96, "callout": f"CITIZEN #{next_id} IS OPEN!", "beat": "cta"},
    ]

    sfx_cues = [
        {"sfx": "disaster_rumble.wav" if disaster else "whoosh.wav", "t_norm": 0.01, "volume": 0.42 if disaster else 0.28},
        {"sfx": "pop.wav", "t_norm": 0.16, "volume": 0.36},
        {"sfx": "whoosh.wav", "t_norm": 0.33, "volume": 0.24},
        {"sfx": "level_up.wav" if upgrades_list else "pop.wav", "t_norm": 0.37, "volume": 0.36},
        {"sfx": "level_up.wav", "t_norm": 0.54, "volume": 0.38},
        {"sfx": "whoosh.wav", "t_norm": 0.69, "volume": 0.24},
        {"sfx": "pop.wav", "t_norm": 0.83, "volume": 0.34},
    ]

    # Publishing copy (YouTube Shorts + Instagram Reels).
    if disaster:
        title = f"Day {day}: {disaster['name']} Hits Our City! #Shorts"
    elif era_changed:
        title = f"Day {day}: We Reached the {era}! #Shorts"
    elif pop > 0:
        title = f"Day {day}: {pop} Comments Built This {era} City #Shorts"
    else:
        title = f"Day {day}: Comment to Build a Civilization! #Shorts"
    title = title[:98]

    yt_description = (
        f"Day {day} ({format_year_label(year)} — {era}) of Comment Civilization (@CommentCiv)!\n"
        f"Every comment spawns or levels up a real citizen in our 100-day civilization.\n\n"
        f"HOW TO PLAY:\n"
        f"- Comment anything to claim Citizen #{next_id} (Starter Hut)\n"
        f"- Vote on tomorrow's district: {next_vote['option_a']} or {next_vote['option_b']}\n"
        f"- Comment 'Invited by @Name' so BOTH of you earn +50 GOLD (instant upgrade!)\n"
        f"- Comment every episode to grow your streak (+10 gold), upgrade to a Tower, and survive Day 7 disasters!\n\n"
        f"#Shorts #CommentCivilization #CommentCiv #Simulation #WorldBuilding #Gaming"
    )
    ig_caption = (
        f"Day {day} ({format_year_label(year)}) — Citizen #{next_id} is open!\n"
        f"Vote now: {next_vote['option_a']} or {next_vote['option_b']}?\n\n"
        f"Comment 'Invited by @Name' for +50 gold each and follow @CommentCiv to watch your dynasty reach the Space Age.\n\n"
        f"#commentcivilization #commentciv #worldbuilding #simulation #indiegames"
    )

    spotlight_ids = list(dict.fromkeys(
        [int(n["id"]) for n in new_list[:6]]
        + [int(u["id"]) for u in upgrades_list[:4]]
        + [int(t["id"]) for t in top3_summary]
        + ([int(great_work["citizen_id"])] if great_work else [])
    ))

    return {
        "day": day,
        "year": year,
        "year_label": format_year_label(year),
        "era": era,
        "era_changed": era_changed,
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
            "comments build a city",
            "interactive youtube shorts",
            "city builder simulation",
            era.lower(),
            "gaming shorts",
        ],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run daily Comment Civilization simulation and generate episode_plan.json.")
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
        f"[OK] Simulated Day {plan['day']} ({plan['year_label']}, {plan['era']}): "
        f"pop={plan['total_population']}, words={plan['word_count']}, "
        f"disaster={plan['disaster']['name'] if plan['disaster'] else 'none'}, "
        f"vote_winner={plan['vote_result']['winner'] if plan['vote_result'] else 'pending'}."
    )
    print(f"[SCRIPT] {plan['script']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
