#!/usr/bin/env python3
"""Fast 70-Day Season 1 Screenshot Generator & Telegram Era-Album Sender.

Simulates Days 1-70 against an ISOLATED temporary state (`tmp/sim_70days_state.json`) so live
`state/world_state.json` stays untouched at Season 1, Day 0. Renders a crisp 720x1280 9:16
preview JPEG for every day (no TTS, no FFmpeg video encoding — all 70 days finish in ~3 min
on CPU), builds a bonus 10x7 full-season contact sheet (`all_70_days_grid.jpg`), and streams
10 swipeable Telegram photo albums (1 per Era x 7 days) plus the overview poster via
`sendMediaGroup` / `sendPhoto`.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import random
import re
import sys
import time
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = ROOT_DIR / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import fetch_comments
import sim_engine
import test_batch_8days as batch_mod

PREVIEW_DIR = ROOT_DIR / "output" / "preview_49"
PREVIEW_STATE_PATH = ROOT_DIR / "tmp" / "sim_70days_state.json"

IMG_W = 720
IMG_H = 1280

_TOKEN_REDACT_RE = re.compile(r"(?:bot)?[0-9]{6,15}:[A-Za-z0-9_\-]{20,}")


def _redact(text: Any) -> str:
    return _TOKEN_REDACT_RE.sub("[REDACTED]", str(text or ""))[:320]


def target_pop_for_day(day: int) -> int:
    """Fast visually dense population curve across all 70 days (0 -> 950, sims in ~4s)."""
    if day <= 8:
        return batch_mod.TARGET_POP_BY_DAY[day]
    # 350 (Day 8) -> 950 (Day 70) (~10 new buildings/day fills the entire valley!)
    return 350 + int(round((day - 8) * (600 / 62.0)))


def _build_preview_walkers(
    rv: Any,
    state: dict[str, Any],
    plan: dict[str, Any],
    has_huts: bool,
    has_clothes: bool,
    limit: int = 44,
) -> list[dict[str, Any]]:
    citizens = [
        c for c in (state.get("citizens") or {}).values()
        if isinstance(c, dict) and str(c.get("status") or "active") == "active"
    ]
    top3_ids = {int(t["id"]): int(t["rank"]) for t in (plan.get("top3") or []) if isinstance(t, dict)}
    ordered = sorted(citizens, key=lambda c: (0 if int(c["id"]) in top3_ids else 1, int(c["id"])))[:limit]
    walkers: list[dict[str, Any]] = []
    for idx, c in enumerate(ordered):
        cid = int(c["id"])
        crng = random.Random(cid * 7919 + 13)
        rank = top3_ids.get(cid, 0)
        if not has_huts:
            arc_u = (idx * 0.6180339887) % 1.0
            ring_ang = math.radians(-14.0 + arc_u * 208.0)
            ring_r = 74.0 + (idx % 4) * 24.0
            wx = float(rv.PLAZA_X) + math.cos(ring_ang) * ring_r * 1.18
            wy = max(float(rv.CAVE_Y + 58.0), float(rv.PLAZA_Y) + math.sin(ring_ang) * ring_r * 0.76)
        else:
            wx = float(c["x"])
            wy = float(c["y"]) + 34.0
        job = str(c.get("job") or "Forager")
        streak = int(c.get("streak", 1))
        b_lvl = int(c.get("building_level", 1))
        is_vet = (rank in (1, 2, 3)) or (streak >= 3) or (b_lvl >= 3)
        cape_col = (
            (232, 178, 42)
            if rank == 1
            else (
                (52, 112, 218)
                if rank == 2
                else (
                    (204, 52, 58)
                    if rank == 3
                    else rv._CHIBI_CAPE_COLORS[crng.randrange(len(rv._CHIBI_CAPE_COLORS))]
                )
            )
        )
        walkers.append({
            "id": cid,
            "name": str(c.get("display_name") or f"C{cid}"),
            "gen": int(c.get("dynasty_gen", 1)),
            "job": job,
            "color": rv.JOB_COLORS.get(job, (242, 186, 56)),
            "skin": rv._CHIBI_SKIN_TONES[crng.randrange(len(rv._CHIBI_SKIN_TONES))],
            "hair_color": rv._CHIBI_HAIR_COLORS[crng.randrange(len(rv._CHIBI_HAIR_COLORS))],
            "hair_style": crng.randrange(4),
            "band_color": rv._CHIBI_BAND_COLORS[crng.randrange(len(rv._CHIBI_BAND_COLORS))],
            "outfit_idx": crng.randrange(4),
            "wx": wx,
            "wy": wy,
            "rank": rank,
            "is_veteran": is_vet,
            "cape_color": cape_col,
        })
    return walkers


def render_day_screenshot(
    rv: Any,
    state: dict[str, Any],
    plan: dict[str, Any],
    out_jpg: Path,
    fonts: dict[str, Any],
    season_length: int = 70,
) -> tuple[Path, str]:
    """Bakes a single crisp 720x1280 9:16 overview JPEG for the given simulated day."""
    from PIL import Image, ImageDraw

    season = int(plan.get("season", 1))
    season_name = str(plan.get("season_name") or "Earth")
    day = int(plan.get("day", 1))
    s_len = int(plan.get("season_length") or state.get("season_length") or season_length)
    era = str(plan.get("era") or "Cave Era")
    era_index = int(plan.get("era_index", 0))
    c_era = rv._canonical_era(era)
    year_lbl = str(plan.get("year_label") or "")
    pop = int(plan.get("total_population", 0))
    unlocked = set(plan.get("unlocked_techs") or [])

    has_fire = (era_index >= 1) or (day >= 2) or ("fire" in unlocked)
    has_clothes = (era_index >= 1) or (day >= 3) or ("clothes" in unlocked)
    has_huts = (era_index >= 1) or (day >= 4) or ("huts" in unlocked)
    has_tools = (era_index >= 1) or (day >= 6) or ("tools" in unlocked)
    has_props = has_huts or has_tools
    has_river_boats = (day >= 10) or ("river_boats" in unlocked)
    has_dog_tamed = (day >= 3) or (era_index >= 1) or ("dog_tamed" in unlocked)
    is_empty = bool(plan.get("is_empty_launch")) or (day == 1 and pop == 0)
    is_ice_warn = bool(plan.get("is_ice_age_warning"))
    is_flood_warn = bool(plan.get("is_flood_warning"))
    is_solar_flare = bool(plan.get("is_solar_flare"))
    is_finale = bool(plan.get("is_season_finale")) or (day >= s_len)
    disaster = plan.get("disaster")
    disaster_name = str(disaster.get("name") or "") if isinstance(disaster, dict) else ""
    epidemic_name = str(plan.get("epidemic_name") or "")
    battle = plan.get("battle") if isinstance(plan.get("battle"), dict) else None
    is_ice_active = rv._is_ice_age_active(day, season_name, is_ice_warning=is_ice_warn, disaster_name=disaster_name)
    is_raider_day = "raider" in disaster_name.lower()

    pal = rv._resolve_world_palette(era, season_name, era_index)
    rprof = rv._river_profile(day=day, raw_era=era, season_name=season_name, disaster_name=disaster_name, is_ice_active=is_ice_active)
    meander = float(rprof["meander"])
    world = rv.bake_world_canvas(
        state,
        dynamic_citizen_ids=set(),
        is_ice_age_active=is_ice_active,
        disaster_name_override=disaster_name,
    )

    if not has_huts:
        # Wide enough on Days 1-3 to showcase snowy north peaks + waterfall + cave + green fire-melt ring + frozen river!
        zoom = 0.84
        cam_x, cam_y = float(rv.CAVE_X), float(rv.CAVE_Y + 75.0)
    elif day <= 7:
        zoom = 0.82
        cam_x, cam_y = float(rv.PLAZA_X), float(rv.PLAZA_Y + 15.0)
    else:
        # Full 2400px vertical span shows mountains/volcano, aqueduct, walls, cave, colosseum, railway, docks, boats & bridge!
        zoom = 0.80
        cam_x, cam_y = float(rv.PLAZA_X), float(rv.PLAZA_Y)

    vw = rv.OUT_W / zoom
    vh = rv.OUT_H / zoom
    x0 = rv._clamp(cam_x - vw * 0.5, 0.0, rv.WORLD_SIZE - vw)
    y0 = rv._clamp(cam_y - vh * 0.5, 0.0, rv.WORLD_SIZE - vh)
    x1 = x0 + vw
    y1 = y0 + vh

    frame = world.resize((IMG_W, IMG_H), resample=Image.Resampling.BICUBIC, box=(x0, y0, x1, y1))
    s_sc = IMG_W / vw

    def to_sc(wx: float, wy: float) -> tuple[float, float]:
        return (wx - x0) * s_sc, (wy - y0) * s_sc

    draw = ImageDraw.Draw(frame, "RGBA")

    # Era-authentic riverboats (Day 10+) — or 5 Sea Raider warships on Day 35 — drawn strictly UNDER the bridge overlay!
    if season_name == "Earth" and (not rprof["is_frozen"]) and (has_river_boats or is_raider_day):
        boat_xs = (640.0, 860.0, 1045.0, 1380.0, 1650.0) if is_raider_day else (810.0, 1020.0, 1465.0)
        for b_idx, bx_w in enumerate(boat_xs):
            dir_b = 1 if b_idx % 2 == 0 else -1
            y_jit = (-18.0, 14.0, -6.0, 18.0, -14.0)[b_idx % 5]
            by_w = rv.river_center_y(bx_w, meander=meander) + y_jit
            if x0 - 90 <= bx_w <= x1 + 90:
                bsx, bsy = to_sc(bx_w, by_w)
                in_br_shadow = has_huts and abs(bx_w - rv.PLAZA_X) < 78.0
                rv._draw_era_boat(
                    draw, bsx, bsy, s_sc, dir_b, raw_era=era,
                    shade_b=(0.68 if in_br_shadow else 1.0),
                    is_raider=is_raider_day,
                )

    if has_huts and season_name in ("Earth", "Frostpunk Ice Age"):
        br = rv._make_river_bridge_sprite(pal, era)
        br_sx, br_sy = to_sc(rv.PLAZA_X, rv.river_center_y(rv.PLAZA_X, meander=meander))
        bw_s = max(8, int(round(br.width * s_sc)))
        bh_s = max(8, int(round(br.height * s_sc)))
        scaled_br = br.resize((bw_s, bh_s), Image.Resampling.BICUBIC)
        frame.paste(scaled_br, (int(round(br_sx - bw_s * 0.5)), int(round(br_sy - bh_s * 0.5))), scaled_br)
        draw = ImageDraw.Draw(frame, "RGBA")

    # Empty Day 1 pulsing golden spawn beacon
    if is_empty:
        msx, msy = to_sc(rv.CAVE_X, rv.CAVE_Y + 92.0)
        rv._draw_radial_glow(draw, msx, msy, 68.0 * s_sc, rv.GOLD_HIGHLIGHT, 134)
        rx_i, ry_i = 22.0 * s_sc, 11.0 * s_sc
        draw.ellipse((msx - rx_i, msy - ry_i, msx + rx_i, msy + ry_i), fill=(255, 213, 79, 95), outline=(*rv.GOLD_HIGHLIGHT, 255), width=2)
        draw.text((msx, msy + 28 * s_sc), "CITIZEN #1 SPOT OPEN [OG]", fill=rv.GOLD_HIGHLIGHT, font=fonts["sub"], anchor="mm", stroke_width=3, stroke_fill=(18, 14, 10))

    # Central campfire flame / Cyber-Solarpunk-Space plasma beacon
    if has_fire:
        px, py = to_sc(rv.PLAZA_X, rv.PLAZA_Y)
        if era == "Cyber Age":
            g_rgb = (244, 82, 228)
        elif era == "Solarpunk Age":
            g_rgb = (96, 236, 152)
        elif c_era == "Space Age":
            g_rgb = (92, 238, 255)
        else:
            g_rgb = (255, 152, 42)
        rv._draw_radial_glow(draw, px, py, (124.0 if not has_huts else 78.0) * s_sc, g_rgb, 148)
        if c_era == "Stone Age":
            fh = (34.0 if day == 2 else 24.0) * s_sc
            fw = (18.0 if day == 2 else 13.0) * s_sc
            draw.polygon([(px - fw, py + 4 * s_sc), (px, py - fh), (px + fw, py + 4 * s_sc)], fill=(255, 118, 28, 245))
            draw.polygon([(px - fw * 0.55, py + 3 * s_sc), (px, py - fh * 0.62), (px + fw * 0.55, py + 3 * s_sc)], fill=(255, 238, 132, 250))
        else:
            r_in = 11.0 * s_sc
            draw.ellipse((px - r_in, py - r_in, px + r_in, py + r_in), fill=(*g_rgb, 235) if era in ("Cyber Age", "Solarpunk Age") else ((224, 252, 255, 235) if c_era == "Space Age" else (255, 234, 124, 235)))

    # Wildlife + chibi citizens
    wildlife = rv._build_wildlife_actors(day, season_name, has_dog_tamed=has_dog_tamed, districts=state.get("districts") or [])
    for a in wildlife:
        ax, ay = float(a["hx"]), float(a["hy"])
        if x0 - 40 <= ax <= x1 + 40 and y0 - 40 <= ay <= y1 + 40:
            asx, asy = to_sc(ax, ay)
            sp = a["species"]
            if sp == "mammoth":
                rv._draw_chibi_mammoth(draw, asx, asy, s_sc, 1, 1.0, a["seed"], is_moving=False, is_grazing=False, is_frosted=is_ice_active or day == 1)
            elif sp == "deer":
                rv._draw_chibi_deer(draw, asx, asy, s_sc, -1, 1.0, a["seed"], is_moving=False, is_grazing=True, has_antlers=bool(a.get("antlers")))
            elif sp == "wolf":
                rv._draw_chibi_wolf(draw, asx, asy, s_sc, 1, 1.0, a["seed"], is_moving=False)
            elif sp == "sheep":
                rv._draw_chibi_sheep(draw, asx, asy, s_sc, -1, 1.0, a["seed"], is_moving=False, is_grazing=True)
            elif sp == "ox":
                rv._draw_chibi_ox(draw, asx, asy, s_sc, 1, 1.0, a["seed"], is_moving=False, is_grazing=False)

    walkers = _build_preview_walkers(rv, state, plan, has_huts=has_huts, has_clothes=has_clothes, limit=46)
    for w in sorted(walkers, key=lambda item: item["wy"]):
        if x0 <= w["wx"] <= x1 and y0 <= w["wy"] <= y1:
            wsx, wsy = to_sc(w["wx"], w["wy"])
            is_lead = (w["rank"] == 1)
            rv._draw_chibi_citizen(
                draw, wsx, wsy, max(0.75, s_sc * (1.05 if not has_huts else 0.92)),
                w, era, fidx=12, t_s=1.2, facing=1 if w["id"] % 2 == 0 else -1,
                is_spotlighted=is_lead, has_clothes=has_clothes, has_props=has_props,
                has_fire=has_fire, is_moving=False, is_waving=is_lead, show_spotlight_ring=is_lead,
            )

    # Old-era faction clash / Kings Duel (Days 11, 18, 25, 32 or #WAR vote!)
    if battle is not None:
        rv._draw_faction_battle_scene(draw, to_sc, s_sc * 1.15, battle, t_s=1.2, font_pill=fonts["small"])

    # Space Age final week staged Lunar launchpad/gantry/rocket assembly (Days 64-70 -> Blast Off!)
    if day >= s_len - 6:
        rsx, rsy = to_sc(rv.PLAZA_X + 185.0, rv.PLAZA_Y - 115.0)
        rv._draw_lunar_rocket_stage(draw, rsx, rsy, s_sc * 1.18, day=day, season_length=s_len, t_s=2.4 if is_finale else 1.2)

    # Full 10-disaster, historic epidemic medical pulse, aurora, Day 1 cold snow & atmosphere effects!
    rv._draw_disaster_scene(
        draw,
        IMG_W,
        IMG_H,
        to_sc,
        s_sc,
        day=day,
        raw_era=era,
        season_name=season_name,
        disaster_name=disaster_name,
        t_s=1.35 + (day % 5) * 0.25,
        is_ice_warning=is_ice_warn,
        is_flood_warning=is_flood_warn,
        is_solar_flare=is_solar_flare,
        fade=1.0,
        meander=meander,
        draw_raider_ships=False,
        epidemic_name=epidemic_name,
    )

    # Crisp top HUD ribbon + event pill (auto-fitted font so ZERO battle or history labels ever clip!)
    accent = pal["accent"]
    draw.rounded_rectangle((24, 30, IMG_W - 24, 128), radius=20, fill=(12, 16, 22, 232), outline=(*accent, 246), width=3)
    draw.text((IMG_W // 2, 62), f"S{season} EARTH  •  DAY {day}/{s_len}", fill=(255, 250, 236), font=fonts["title"], anchor="mm")
    draw.text((IMG_W // 2, 99), f"{year_lbl}  •  {era.upper()}  •  POP {pop:,}", fill=accent, font=fonts["sub"], anchor="mm")

    unlock_lbl = str(plan.get("unlock_label") or era)
    if is_finale:
        badge_txt = f"DAY {s_len} FINALE • BLAST OFF TO MOON BASE"
        b_bg, b_bd = (132, 34, 24, 238), (255, 198, 92, 250)
    elif battle is not None:
        b_name = str(battle.get("name") or "Kings Clash").upper()
        f_cnt = int(battle.get("fallen_count", 0))
        prefix = "" if (b_name.startswith("BATTLE") or b_name.startswith("WAR") or b_name.startswith("THE ")) else "CLASH: "
        badge_txt = f"{prefix}{b_name} • {f_cnt} FELL"
        b_bg, b_bd = (128, 22, 30, 238), (255, 208, 72, 250)
    elif disaster is not None:
        badge_txt = f"CRISIS ({year_lbl.upper()}): {disaster_name.upper()}"
        b_bg, b_bd = (138, 28, 28, 238), (255, 120, 96, 250)
    elif epidemic_name:
        badge_txt = f"EPIDEMIC: {epidemic_name.upper()}"
        b_bg, b_bd = (34, 88, 56, 238), (138, 246, 178, 250)
    elif is_solar_flare:
        badge_txt = "2098 AD • CARRINGTON SOLAR FLARE"
        b_bg, b_bd = (46, 22, 86, 238), (112, 248, 224, 250)
    elif is_ice_warn:
        badge_txt = "6,300 BC • 8.2K ICE AGE WARNING"
        b_bg, b_bd = (22, 58, 98, 236), (128, 218, 255, 248)
    elif is_flood_warn:
        badge_txt = "1,900 BC • GREAT FLOOD WARNING"
        b_bg, b_bd = (22, 58, 98, 236), (128, 218, 255, 248)
    else:
        badge_txt = unlock_lbl.upper()
        b_bg, b_bd = (16, 22, 32, 224), (*accent, 236)

    pill_font = fonts["pill"]
    tw_b, _ = rv._measure_text(draw, badge_txt, pill_font)
    if tw_b > IMG_W - 88:
        pill_font = fonts["small"]
        tw_b, _ = rv._measure_text(draw, badge_txt, pill_font)
    pw_b = min(IMG_W - 40, int(tw_b) + 38)
    bx0 = (IMG_W - pw_b) // 2
    draw.rounded_rectangle((bx0, 142, bx0 + pw_b, 178), radius=14, fill=b_bg, outline=b_bd, width=2)
    draw.text((IMG_W // 2, 160), badge_txt, fill=(255, 248, 224), font=pill_font, anchor="mm")

    out_jpg.parent.mkdir(parents=True, exist_ok=True)
    tmp_p = out_jpg.with_suffix(".tmp.jpg")
    frame.convert("RGB").save(tmp_p, format="JPEG", quality=87, optimize=True)
    os.replace(tmp_p, out_jpg)

    if is_finale:
        short_note = "Blast Off to Moon Base!"
    elif battle is not None:
        short_note = f"Battle: {battle['name']} ({battle['fallen_count']} fell)"
    elif disaster is not None:
        short_note = disaster_name
    elif epidemic_name:
        short_note = f"Epidemic: {epidemic_name}"
    elif is_solar_flare:
        short_note = "Carrington-Class Solar Flare"
    else:
        short_note = unlock_lbl
    return out_jpg, f"Day {day}/{s_len} • {year_lbl} • Pop {pop:,} • {short_note}"


def build_contact_sheet(day_paths: list[Path], out_jpg: Path, fonts: dict[str, Any]) -> Path:
    """Stitches all 70 day screenshots into a crisp 10x7 full-season overview poster (1548x3944, <10k px sum for Telegram)."""
    from PIL import Image, ImageDraw

    total = len(day_paths)
    cols = 7
    rows = max(1, (total + cols - 1) // cols)
    if rows >= 10:
        tw, th, gap, header_h = 212, 376, 8, 108
    else:
        tw, th, gap, header_h = 228, 405, 10, 84

    cw = cols * tw + (cols + 1) * gap
    ch = header_h + rows * th + (rows + 1) * gap
    sheet = Image.new("RGB", (cw, ch), (14, 17, 22))
    sd = ImageDraw.Draw(sheet)
    sd.text((cw // 2, 32), f"COMMENT CIVILIZATION (@CommentCiv)  •  10,000 BC TO 2100 AD (DAYS 1–{total})", fill=(255, 213, 79), font=fonts["title"], anchor="mm")
    if rows >= 10:
        sd.text((cw // 2, 66), "R1: Cave (6200 BC)  |  R2: Bronze (1200 BC)  |  R3: Classical (536 AD)  |  R4: Medieval (1347 Black Death)  |  R5: Renaissance (1588 Armada)", fill=(224, 232, 242), font=fonts["small"], anchor="mm")
        sd.text((cw // 2, 91), "R6: Industrial (1918 Flu)  |  R7: Modern (2020 Pandemic)  |  R8: Cyber (2054)  |  R9: Solarpunk (2082)  |  R10: Space (2100 -> Moon)", fill=(166, 224, 255), font=fonts["small"], anchor="mm")
    else:
        sd.text((cw // 2, 66), "Row 1: Cave  |  Row 2: Bronze  |  Row 3: Classical  |  Row 4: Medieval  |  Row 5: Renaissance  |  Row 6: Industrial  |  Row 7: Modern", fill=(224, 232, 242), font=fonts["pill"], anchor="mm")
    for idx, p in enumerate(day_paths[: rows * cols]):
        r, c = divmod(idx, cols)
        x = gap + c * (tw + gap)
        y = header_h + gap + r * (th + gap)
        with Image.open(p) as im:
            tile = im.resize((tw, th), Image.Resampling.LANCZOS)
        sheet.paste(tile, (x, y))
    tmp_p = out_jpg.with_suffix(".tmp.jpg")
    sheet.save(tmp_p, format="JPEG", quality=85, optimize=True)
    os.replace(tmp_p, out_jpg)
    return out_jpg


def send_media_group(
    items: list[tuple[Path, str]],
    album_header: str,
    bot_token: str,
    chat_id: str,
) -> list[int]:
    """Uploads up to 10 photos as a single Telegram album via `sendMediaGroup`."""
    import requests

    url = f"https://api.telegram.org/bot{bot_token}/sendMediaGroup"
    last_err = ""
    for attempt in range(1, 5):
        handles = []
        try:
            media_payload = []
            files_payload = {}
            for idx, (path, cap) in enumerate(items):
                key = f"photo_{idx}"
                fh = path.open("rb")
                handles.append(fh)
                files_payload[key] = (path.name, fh, "image/jpeg")
                entry: dict[str, Any] = {"type": "photo", "media": f"attach://{key}"}
                if idx == 0:
                    entry["caption"] = album_header[:1020]
                media_payload.append(entry)
            resp = requests.post(
                url,
                data={"chat_id": chat_id, "media": json.dumps(media_payload)},
                files=files_payload,
                timeout=120,
            )
            if resp.status_code == 200:
                body = resp.json()
                if body.get("ok"):
                    return [int(m.get("message_id", 0)) for m in (body.get("result") or [])]
                last_err = f"API not ok: {_redact(body)}"
            elif resp.status_code in (429, 500, 502, 503, 504):
                retry_after = 5 * attempt
                try:
                    retry_after = int(((resp.json().get("parameters") or {}).get("retry_after")) or retry_after)
                except Exception:
                    pass
                last_err = f"HTTP {resp.status_code}: {_redact(resp.text)}"
                print(f"[TELEGRAM] Transient error attempt {attempt}/4 ({last_err}); sleeping {retry_after}s...")
                time.sleep(min(45, retry_after + 1))
                continue
            else:
                raise RuntimeError(f"Telegram HTTP {resp.status_code}: {_redact(resp.text)}")
        except requests.RequestException as exc:
            last_err = _redact(exc)
            time.sleep(4 * attempt)
        finally:
            for fh in handles:
                try:
                    fh.close()
                except OSError:
                    pass
    raise RuntimeError(f"sendMediaGroup failed after 4 attempts: {last_err}")


def send_single_photo(photo_path: Path, caption: str, bot_token: str, chat_id: str) -> int:
    """Uploads a single photo via Telegram `sendPhoto` (used for the 10x7 contact sheet poster)."""
    import requests

    url = f"https://api.telegram.org/bot{bot_token}/sendPhoto"
    for attempt in range(1, 4):
        with photo_path.open("rb") as fh:
            resp = requests.post(
                url,
                data={"chat_id": chat_id, "caption": caption[:1020]},
                files={"photo": (photo_path.name, fh, "image/jpeg")},
                timeout=120,
            )
        if resp.status_code == 200 and resp.json().get("ok"):
            return int((resp.json().get("result") or {}).get("message_id", 0))
        if resp.status_code in (429, 500, 502, 503, 504):
            retry_after = 6 * attempt
            try:
                retry_after = int(((resp.json().get("parameters") or {}).get("retry_after")) or retry_after)
            except Exception:
                pass
            time.sleep(min(45, retry_after + 1))
            continue
        raise RuntimeError(f"Telegram sendPhoto HTTP {resp.status_code}: {_redact(resp.text)}")
    raise RuntimeError(f"sendPhoto failed for {photo_path.name}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Generate & send Days 1-70 preview screenshots to Telegram.")
    parser.add_argument("--skip-telegram", action="store_true", help="Render JPEGs only without uploading to Telegram")
    parser.add_argument("--end-day", type=int, default=70, help="Last day to render (default 70)")
    args = parser.parse_args(argv)

    batch_mod._load_dotenv_into_env(ROOT_DIR / ".env")
    bot_token = (os.environ.get("TELEGRAM_BOT_TOKEN") or "").strip()
    chat_id = (os.environ.get("TELEGRAM_CHAT_ID") or "").strip()
    can_telegram = (not args.skip_telegram) and bool(bot_token and chat_id)

    import render_video as rv

    fonts = {
        "title": rv._load_font(26),
        "sub": rv._load_font(18),
        "pill": rv._load_font(15),
        "small": rv._load_font(13),
    }

    PREVIEW_DIR.mkdir(parents=True, exist_ok=True)
    # Clean stale day JPEGs beyond end_day so verification counts are exact.
    end_day = max(1, min(70, int(args.end_day)))
    for old_f in PREVIEW_DIR.glob("day_*.jpg"):
        try:
            old_f.unlink()
        except OSError:
            pass

    state = batch_mod._fresh_season1_day0()
    state["season_length"] = 70
    total_weeks = max(1, (end_day + 6) // 7)

    all_paths: list[Path] = []
    week_buffer: list[tuple[Path, str]] = []
    week_era = ""
    t0 = time.time()

    for day in range(1, end_day + 1):
        t_day = time.time()
        target_pop = target_pop_for_day(day)
        raw_comments = batch_mod.build_escalating_comments(state, day, target_pop)
        events = fetch_comments.process_comments(state, raw_comments) if raw_comments else {
            "new_citizens": [], "returning_citizens": [], "upgrades": [], "referrals": [],
            "revived": [], "commenters_today": [], "votes_added_a": 0, "votes_added_b": 0,
            "skipped_duplicate": 0, "skipped_spam": 0,
        }
        plan = sim_engine.simulate_day(state, events)
        out_jpg = PREVIEW_DIR / f"day_{day:02d}.jpg"
        jpg_path, cap = render_day_screenshot(rv, state, plan, out_jpg, fonts, season_length=70)
        all_paths.append(jpg_path)
        week_buffer.append((jpg_path, cap))
        week_era = str(plan.get("era") or "Cave Era")
        extra = f" | BATTLE={plan['battle']['name']}" if plan.get("battle") else (f" | CRISIS={plan['disaster']['name']}" if plan.get("disaster") else "")
        print(f"[SHOT] Day {day:02d}/{end_day} ({week_era}, pop={plan['total_population']:,}{extra}) -> {jpg_path.name} ({jpg_path.stat().st_size // 1024} KB) in {time.time() - t_day:.2f}s")

        # Stream 1 swipeable 7-day album per Era immediately to Telegram!
        if len(week_buffer) == 7 or day == end_day:
            week_num = (day - 1) // 7 + 1
            d_first = day - len(week_buffer) + 1
            header = f"Week {week_num}/{total_weeks} — {week_era} (Days {d_first}–{day}/{end_day})\n" + "\n".join(c for _, c in week_buffer)
            if can_telegram:
                mids = send_media_group(week_buffer, header, bot_token, chat_id)
                print(f"[TELEGRAM] Sent Album {week_num}/{total_weeks} ({week_era}, Days {d_first}-{day}) -> message_ids={mids[0]}..{mids[-1]}")
                time.sleep(4.2)
            week_buffer = []

    sim_engine.save_json_atomic(PREVIEW_STATE_PATH, state)

    if len(all_paths) >= 70:
        grid_path = build_contact_sheet(all_paths, PREVIEW_DIR / "all_70_days_grid.jpg", fonts)
        print(f"[GRID] Saved 10x7 contact sheet -> {grid_path.name} ({grid_path.stat().st_size // 1024} KB)")
        if can_telegram:
            g_mid = send_single_photo(
                grid_path,
                "Season 1 Full 70-Day Evolution Poster (10 Eras: Cave -> Bronze -> Classical -> Medieval -> Renaissance -> Industrial -> Modern -> Cyber -> Solarpunk -> Space Age -> Moon Base!)",
                bot_token,
                chat_id,
            )
            print(f"[TELEGRAM] Sent 10x7 overview poster -> message_id={g_mid}")

    print(f"[DONE] All {len(all_paths)} screenshots generated in {time.time() - t0:.1f}s. Live state/world_state.json untouched!")
    return 0


if __name__ == "__main__":
    sys.exit(main())
