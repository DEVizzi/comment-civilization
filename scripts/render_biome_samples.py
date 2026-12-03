#!/usr/bin/env python3
"""Renders two standalone Medieval Age (Day 25) illustrated-backdrop sample Shorts:
  1. Ocean Archipelago (`assets/backdrops/ocean_archipelago_medieval.jpg`)
  2. Concentric Crater Basin (`assets/backdrops/concentric_crater_medieval.jpg`)

Reuses the production `render_video.py` TTS, music bed, SFX mixer, chibi villagers,
faction knight clash, HUD, Milo (Medieval knight) talking medallion, and `ffmpeg` H.264
encoding settings so GitHub Actions timing and MP4 file sizes accurately reflect production.
"""
from __future__ import annotations

import math
import os
import random
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

SCRIPT_DIR = Path(__file__).resolve().parent
ROOT_DIR = SCRIPT_DIR.parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import publish
import render_video as rv
import timekeeper_agent as tk

MAP_SIZE = 2400
CANVAS_W = 2400
CANVAS_H = 4400
MAP_Y_OFF = 960  # Places the 2400x2400 illustrated map vertically centered with seamless ocean/forest padding.
OUT_DIR = ROOT_DIR / "output" / "biome_samples"
TMP_DIR = ROOT_DIR / "tmp" / "biome_samples"


def _build_extended_canvas(backdrop_path: Path, top_tint: tuple[int, int, int], bot_tint: tuple[int, int, int]) -> Image.Image:
    """Loads a 1:1 illustrated backdrop at 2400x2400 and seamlessly extends top/bottom edge bands to 2400x4400."""
    with Image.open(backdrop_path) as im:
        sq = im.convert("RGB").resize((MAP_SIZE, MAP_SIZE), Image.Resampling.LANCZOS)

    arr = np.asarray(sq, dtype=np.float32)
    # Build smooth vertical top & bottom edge extensions from blurred edge strips fading into deep mood tint.
    top_strip = arr[:28, :, :].mean(axis=0, keepdims=True)  # (1, W, 3)
    bot_strip = arr[-28:, :, :].mean(axis=0, keepdims=True)

    t_top = np.linspace(0.0, 1.0, MAP_Y_OFF, dtype=np.float32)[:, None, None]  # 0 at very top -> 1 at seam
    top_rgb = np.array(top_tint, dtype=np.float32)[None, None, :]
    top_pad = top_rgb * (1.0 - t_top ** 1.45) + top_strip * (t_top ** 1.45)

    bot_h = CANVAS_H - (MAP_Y_OFF + MAP_SIZE)
    t_bot = np.linspace(0.0, 1.0, bot_h, dtype=np.float32)[:, None, None]  # 0 at seam -> 1 at very bottom
    bot_rgb = np.array(bot_tint, dtype=np.float32)[None, None, :]
    bot_pad = bot_strip * (1.0 - t_bot ** 1.35) + bot_rgb * (t_bot ** 1.35)

    full = np.concatenate([top_pad, arr, bot_pad], axis=0)
    full_img = Image.fromarray(np.clip(full, 0, 255).astype(np.uint8))

    # Feather the two horizontal seam bands so the transition is invisible on wide zoom-outs.
    seam_blur_h = 90
    for seam_y in (MAP_Y_OFF, MAP_Y_OFF + MAP_SIZE):
        band = full_img.crop((0, seam_y - seam_blur_h, CANVAS_W, seam_y + seam_blur_h))
        blurred = band.filter(ImageFilter.GaussianBlur(radius=18))
        ys = np.abs(np.linspace(-1.0, 1.0, seam_blur_h * 2, dtype=np.float32))
        alpha_1d = np.clip((1.0 - ys) ** 1.8 * 255.0, 0, 255).astype(np.uint8)
        mask = Image.fromarray(np.repeat(alpha_1d[:, None], CANVAS_W, axis=1))
        full_img.paste(blurred, (0, seam_y - seam_blur_h), mask)

    return full_img


def _make_sample_walkers(paths_norm: list[list[tuple[float, float]]], names: list[str], seed: int) -> list[dict[str, Any]]:
    """Creates production-compatible chibi villager dicts patrolling exact walkable paths on the backdrop."""
    rng = random.Random(seed)
    jobs = ("Knight", "Merchant", "Blacksmith", "Builder", "Scholar", "Baker", "Mason", "Bard")
    walkers: list[dict[str, Any]] = []
    for idx, p_norm in enumerate(paths_norm):
        cid = idx + 1
        pts = [(px * MAP_SIZE, py * MAP_SIZE) for px, py in p_norm]
        job = jobs[idx % len(jobs)]
        is_og = idx < 6
        rank = (idx + 1) if idx < 3 else 0
        walkers.append({
            "id": cid,
            "name": names[idx % len(names)],
            "gen": 2 if idx < 8 else 1,
            "job": job,
            "color": rv.JOB_COLORS.get(job, (218, 66, 66)),
            "skin": rv._CHIBI_SKIN_TONES[rng.randrange(len(rv._CHIBI_SKIN_TONES))],
            "hair_color": rv._CHIBI_HAIR_COLORS[rng.randrange(len(rv._CHIBI_HAIR_COLORS))],
            "hair_style": rng.randrange(4),
            "band_color": rv._CHIBI_BAND_COLORS[rng.randrange(len(rv._CHIBI_BAND_COLORS))],
            "outfit_idx": rng.randrange(4),
            "pts": pts,
            "speed": 0.14 + (idx % 5) * 0.035,
            "phase": rng.uniform(0.0, math.tau),
            "hero": idx in (0, 1, 3),
            "rank": rank,
            "streak": 20 if is_og else rng.randint(2, 12),
            "gold": 480 - idx * 14,
            "is_veteran": rank in (1, 2, 3),
            "cape_color": (232, 178, 42) if rank == 1 else ((204, 58, 58) if rank == 2 else (64, 122, 224)),
            "is_new": idx in (len(paths_norm) - 1, len(paths_norm) - 2),
            "is_up": False,
            "is_og": is_og,
            "legacy_badges": [],
            "og_badge": "[OG]" if is_og else "",
        })
    return walkers


def _sample_polyline(pts: list[tuple[float, float]], u: float) -> tuple[float, float, int]:
    """Ping-pong interpolates along a polyline for `u` in [0, inf); returns `(x, y, facing)`."""
    if len(pts) == 1:
        return pts[0][0], pts[0][1], 1
    cyc = u % 2.0
    ping = cyc if cyc <= 1.0 else (2.0 - cyc)
    seg_f = ping * (len(pts) - 1)
    si = min(len(pts) - 2, int(seg_f))
    frac = seg_f - si
    x0, y0 = pts[si]
    x1, y1 = pts[si + 1]
    x = x0 + (x1 - x0) * frac
    y = y0 + (y1 - y0) * frac
    dx = (x1 - x0) * (1.0 if cyc <= 1.0 else -1.0)
    return x, y, (1 if dx >= 0.0 else -1)


def _draw_fire_fx(draw: ImageDraw.ImageDraw, sx: float, sy: float, zoom: float, t_s: float, seed: int, scale: float = 1.0) -> None:
    """Adds subtle flickering firelight halo + animated flame tongue + rising golden embers."""
    flick = 0.88 + 0.14 * math.sin(t_s * 11.3 + seed) + 0.08 * math.cos(t_s * 19.7 + seed * 2.1)
    r_outer = 96.0 * zoom * scale * flick
    draw.ellipse((sx - r_outer, sy - r_outer * 0.80, sx + r_outer, sy + r_outer * 0.72), fill=(255, 166, 48, 44))
    r_mid = 48.0 * zoom * scale * flick
    draw.ellipse((sx - r_mid, sy - r_mid * 0.85, sx + r_mid, sy + r_mid * 0.70), fill=(255, 206, 76, 72))
    # Tiny dancing flame tip highlight
    fh = 24.0 * zoom * scale * flick
    fw = 13.0 * zoom * scale
    sway = math.sin(t_s * 14.0 + seed) * 4.0 * zoom * scale
    draw.polygon(
        [(sx - fw, sy + 4 * zoom * scale), (sx + sway, sy - fh), (sx + fw, sy + 4 * zoom * scale)],
        fill=(255, 224, 92, 165),
    )
    # Rising ember sparks
    for ei in range(6):
        eu = (t_s * 0.52 + ei * 0.17 + seed * 0.11) % 1.0
        ex = sx + math.sin(t_s * 3.8 + ei * 2.1 + seed) * 24.0 * zoom * scale * eu
        ey = sy - eu * 95.0 * zoom * scale
        ea = int(235 * (1.0 - eu) ** 1.2)
        er = max(1.5, (3.8 - 2.0 * eu) * zoom * scale)
        draw.ellipse((ex - er, ey - er, ex + er, ey + er), fill=(255, 222, 108, ea))


def _draw_water_glints(draw: ImageDraw.ImageDraw, to_screen: Any, zoom: float, t_s: float, glints_norm: list[tuple[float, float, float]]) -> None:
    """Draws delicate animated sunlit wave glints across turquoise ocean/moat water."""
    for idx, (gx, gy, phase) in enumerate(glints_norm):
        pulse = 0.5 + 0.5 * math.sin(t_s * 2.6 + phase)
        if pulse < 0.35:
            continue
        sx, sy = to_screen(gx * MAP_SIZE, gy * MAP_SIZE)
        if not (-60 <= sx <= rv.OUT_W + 60 and -60 <= sy <= rv.OUT_H + 60):
            continue
        alpha = int(145 * ((pulse - 0.35) / 0.65))
        lw = (18.0 + (idx % 3) * 8.0) * zoom * (0.7 + 0.4 * pulse)
        drift = math.sin(t_s * 1.4 + phase) * 8.0 * zoom
        draw.rounded_rectangle(
            (sx - lw + drift, sy - 2.0 * zoom, sx + lw + drift, sy + 2.0 * zoom),
            radius=max(1, int(2 * zoom)),
            fill=(230, 252, 255, alpha),
        )


def _draw_clouds_and_birds(draw: ImageDraw.ImageDraw, t_s: float, seed: int) -> None:
    """Adds subtle drifting cloud wisps & soaring tiny storybook birds for ambient life."""
    for ci in range(3):
        cx = ((t_s * (18.0 + ci * 7.0) + ci * 420.0 + seed * 97.0) % (rv.OUT_W + 380.0)) - 190.0
        cy = 340.0 + ci * 310.0 + math.sin(t_s * 0.4 + ci) * 14.0
        for ox, oy, rx, ry in ((-46, 6, 56, 22), (0, -8, 70, 28), (48, 8, 52, 20)):
            draw.ellipse((cx + ox - rx, cy + oy - ry, cx + ox + rx, cy + oy + ry), fill=(255, 252, 240, 28))
    for bi in range(4):
        bx = ((t_s * (46.0 + bi * 9.0) + bi * 290.0 + seed * 53.0) % (rv.OUT_W + 200.0)) - 100.0
        by = 390.0 + (bi % 3) * 185.0 + math.sin(t_s * 1.6 + bi * 1.4) * 26.0
        flap = math.sin(t_s * 11.5 + bi * 1.9) * 5.0
        draw.line([(bx - 9, by - flap), (bx, by), (bx + 9, by - flap)], fill=(34, 28, 22, 165), width=2)


def _interpolate_camera(t_s: float, wps: list[dict[str, Any]]) -> tuple[float, float, float, dict[str, Any]]:
    """Smoothly interpolates `(cam_x_map, cam_y_map, zoom, active_wp)` across waypoints."""
    active = wps[-1]
    idx = len(wps) - 1
    for i, w in enumerate(wps):
        if w["t_start"] <= t_s <= w["t_end"] + 1e-6:
            active = w
            idx = i
            break
    span = max(0.01, active["t_end"] - active["t_start"])
    u = rv._ease_in_out_cubic(rv._clamp((t_s - active["t_start"]) / span, 0.0, 1.0))
    x = active["x0"] + (active["x1"] - active["x0"]) * u
    y = active["y0"] + (active["y1"] - active["y0"]) * u
    z = active["z0"] + (active["z1"] - active["z0"]) * u
    _ = idx
    return x, y, z, active


def render_sample(cfg: dict[str, Any], voice_mp3: Path, mixed_wav: Path, voice_dur: float, word_events: list[dict[str, Any]], chunks: list[dict[str, Any]], plan: dict[str, Any], mascot_pack: dict[str, Any] | None) -> dict[str, Any]:
    t_start = time.time()
    name = cfg["label"]
    out_mp4 = OUT_DIR / cfg["filename"]
    out_mp4.parent.mkdir(parents=True, exist_ok=True)

    t_bg = time.time()
    canvas = _build_extended_canvas(cfg["backdrop"], cfg["top_tint"], cfg["bot_tint"])
    bg_s = time.time() - t_bg

    total_dur = max(voice_dur + 0.55, 22.2)
    total_frames = int(round(total_dur * rv.FPS))
    speech_end_s = max((float(w.get("end", 0.0)) for w in word_events), default=voice_dur) or voice_dur

    # Scale camera waypoints cleanly to match actual TTS duration.
    raw_wps = cfg["waypoints"]
    orig_end = raw_wps[-1]["t_end"]
    sc = total_dur / orig_end
    wps = [{**w, "t_start": w["t_start"] * sc, "t_end": w["t_end"] * sc} for w in raw_wps]

    walkers = _make_sample_walkers(cfg["paths"], cfg.get("names") or ["Rahul", "Maya", "Kaito", "Priya", "Leo", "Nina", "Freya", "Zane", "Aarav", "Elena", "Omar", "Sofia", "Liam", "Chloe", "Dev", "Hana"], seed=cfg["seed"])
    pal = rv._resolve_world_palette("Medieval Age", "Earth", 3)
    vignette = rv._build_vignette_overlay()
    fonts = {
        "hud_title": rv._load_font(28),
        "hud_title_sm": rv._load_font(23),
        "hud_sub": rv._load_font(21),
        "hud_bar": rv._load_font(19),
        "watermark": rv._load_font(20),
        "banner": rv._load_font(24),
        "tag": rv._load_font(17),
        "cap_norm_steps": (rv._load_font(57), rv._load_font(60), rv._load_font(62)),
        "cap_hi_steps": (rv._load_font(63), rv._load_font(66), rv._load_font(68)),
        "cap_norm_sm_steps": (rv._load_font(45), rv._load_font(47), rv._load_font(49)),
        "cap_hi_sm_steps": (rv._load_font(50), rv._load_font(52), rv._load_font(54)),
        "mascot_name": rv._load_font(15),
    }

    battle = plan["battle"]
    bx_target = cfg["battle_xy"][0] * MAP_SIZE
    by_target = cfg["battle_xy"][1] * MAP_SIZE
    mood_cues = list((plan.get("narrator") or {}).get("mood_cues") or [])

    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise RuntimeError("ffmpeg not found on PATH")
    ff_cmd = [
        ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
        "-f", "rawvideo", "-vcodec", "rawvideo",
        "-pix_fmt", "rgb24", "-s", f"{rv.OUT_W}x{rv.OUT_H}", "-r", str(rv.FPS),
        "-i", "pipe:0",
        "-i", str(mixed_wav),
        "-map", "0:v:0", "-map", "1:a:0",
        "-c:v", "libx264", "-preset", "fast", "-crf", "18",
        "-maxrate", "16M", "-bufsize", "28M",
        "-pix_fmt", "yuv420p", "-r", str(rv.FPS),
        "-movflags", "+faststart",
        "-c:a", "aac", "-b:a", "192k", "-ar", "44100", "-ac", "2",
        "-shortest",
        str(out_mp4),
    ]

    t_render = time.time()
    proc = subprocess.Popen(ff_cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
    assert proc.stdin is not None and proc.stderr is not None
    try:
        for fidx in range(total_frames):
            t_s = fidx / float(rv.FPS)
            cam_mx, cam_my, zoom, wp = _interpolate_camera(t_s, wps)
            cam_cx = cam_mx * MAP_SIZE
            cam_cy = MAP_Y_OFF + cam_my * MAP_SIZE

            vw = rv.OUT_W / zoom
            vh = rv.OUT_H / zoom
            x0 = rv._clamp(cam_cx - vw * 0.5, 0.0, max(0.0, CANVAS_W - vw))
            y0 = rv._clamp(cam_cy - vh * 0.5, 0.0, max(0.0, CANVAS_H - vh))
            x1 = min(float(CANVAS_W), x0 + vw)
            y1 = min(float(CANVAS_H), y0 + vh)
            eff_zx = rv.OUT_W / max(1.0, x1 - x0)
            eff_zy = rv.OUT_H / max(1.0, y1 - y0)

            frame = canvas.crop((x0, y0, x1, y1)).resize((rv.OUT_W, rv.OUT_H), Image.Resampling.BILINEAR)
            draw = ImageDraw.Draw(frame, "RGBA")

            def to_screen(wx: float, wy: float) -> tuple[float, float]:
                return ((wx - x0) * eff_zx, (MAP_Y_OFF + wy - y0) * eff_zy)

            # 1. Animated water shimmer glints.
            _draw_water_glints(draw, to_screen, zoom, t_s, cfg["glints"])

            # 2. Flickering campfire / beacon flames + rising ember sparks.
            for fi, (fx, fy, fsc) in enumerate(cfg["fires"]):
                fsx, fsy = to_screen(fx * MAP_SIZE, fy * MAP_SIZE)
                _draw_fire_fx(draw, fsx, fsy, zoom, t_s, seed=cfg["seed"] + fi * 17, scale=fsc)

            # Optional rotating warm lighthouse beam (Ocean Archipelago).
            if cfg.get("lighthouse_xy") is not None:
                lx, ly = cfg["lighthouse_xy"]
                lsx, lsy = to_screen(lx * MAP_SIZE, ly * MAP_SIZE)
                ang = math.sin(t_s * 1.15) * 0.85 - 2.35
                blen = 340.0 * zoom
                spread = 0.24
                draw.polygon(
                    [
                        (lsx, lsy),
                        (lsx + math.cos(ang - spread) * blen, lsy + math.sin(ang - spread) * blen),
                        (lsx + math.cos(ang + spread) * blen, lsy + math.sin(ang + spread) * blen),
                    ],
                    fill=(255, 236, 150, 52),
                )
                lr = (26.0 + 6.0 * math.sin(t_s * 5.0)) * zoom
                draw.ellipse((lsx - lr, lsy - lr, lsx + lr, lsy + lr), fill=(255, 240, 165, 110))

            # 3. Animated chibi villagers strolling strictly on verified stone/grass paths (depth-sorted by y).
            positioned = []
            for w in walkers:
                wx, wy, facing = _sample_polyline(w["pts"], t_s * w["speed"] + w["phase"])
                positioned.append((wy, wx, facing, w))
            positioned.sort(key=lambda row: row[0])
            for wy, wx, facing, w in positioned:
                sx, sy = to_screen(wx, wy)
                if -80 <= sx <= rv.OUT_W + 80 and -80 <= sy <= rv.OUT_H + 80:
                    rv._draw_chibi_citizen(
                        draw, sx, sy, zoom * 1.15, w, "Medieval Age", fidx, t_s, facing,
                        is_spotlighted=(w["rank"] in (1, 2)),
                        has_clothes=True, has_props=True, has_fire=True, is_moving=True,
                        scale_mult=1.0,
                    )

            # 4. Production `Rahul vs Maya` medieval knight duel centered directly in the sunlit plaza!
            def battle_to_screen(wx: float, wy: float) -> tuple[float, float]:
                mapped_x = bx_target + (wx - float(rv.PLAZA_X)) * cfg["battle_scale"]
                mapped_y = by_target + (wy - float(rv.PLAZA_Y + 260.0)) * cfg["battle_scale"]
                return to_screen(mapped_x, mapped_y)

            rv._draw_faction_battle_scene(
                draw, battle_to_screen, zoom * cfg["battle_scale"], battle, t_s=t_s, font_pill=fonts["tag"],
            )

            # 5. Drifting translucent clouds & tiny soaring birds.
            _draw_clouds_and_birds(draw, t_s, seed=cfg["seed"])

            # 6. Vignette + production HUD + Milo (Medieval knight) talking badge + bold captions.
            frame.paste(vignette, (0, 0), vignette)
            draw_ui = ImageDraw.Draw(frame, "RGBA")
            rv._draw_hud(draw_ui, plan, pal, wp, t_s, fonts)
            if mascot_pack is not None:
                rv._draw_narrator_badge(
                    frame, draw_ui, t_s, speech_end_s, word_events, mood_cues, mascot_pack, fonts, narrator_name="MILO",
                )
            rv._draw_captions(draw_ui, t_s, chunks, fonts, mascot_active=(mascot_pack is not None))

            proc.stdin.write(frame.tobytes())
            if (fidx + 1) % 200 == 0 or fidx == total_frames - 1:
                print(f"[SAMPLE:{cfg['slug']}] Frame {fidx + 1}/{total_frames} ({(fidx + 1) * 100 // total_frames}%) — {time.time() - t_render:.1f}s")

        proc.stdin.close()
        stderr_b = proc.stderr.read()
        rc = proc.wait(timeout=120)
        if rc != 0:
            raise RuntimeError(f"ffmpeg failed ({rc}): {stderr_b.decode('utf-8', 'ignore')[:400]}")
    finally:
        if proc.stdin and not proc.stdin.closed:
            proc.stdin.close()
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=10)

    render_s = time.time() - t_render
    total_s = time.time() - t_start
    size_mb = out_mp4.stat().st_size / (1024.0 * 1024.0)
    print(f"[OK] {name}: {out_mp4.name} | {size_mb:.2f} MB | {total_dur:.2f}s | backdrop={bg_s:.2f}s | render+encode={render_s:.1f}s | total={total_s:.1f}s")
    return {
        "slug": cfg["slug"],
        "label": name,
        "path": out_mp4,
        "size_mb": size_mb,
        "duration_s": total_dur,
        "backdrop_s": bg_s,
        "render_s": render_s,
        "total_s": total_s,
    }


def main() -> int:
    TMP_DIR.mkdir(parents=True, exist_ok=True)
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    beats = {
        "hook": "War just broke out inside our Medieval kingdom! Crown Guard versus Iron Vanguard right in the center square!",
        "citizens": "515 citizens now live across our stone walls, red-roofed cottages, watchtowers, and bustling bridges!",
        "landmark": "Rahul rallied the red banners against Maya in a fierce clash! Nice try Kaito, a jet plane in eleven ninety-one A D is denied until the Modern Age!",
        "cta": "Vote #CASTLE or #HARBOR below and drop a comment so I spawn you tomorrow as Citizen 516!",
    }
    beat_moods = {"hook": "shocked", "citizens": "talking", "landmark": "smug", "cta": "talking"}
    rej_tail = "Nice try Kaito, a jet plane in eleven ninety-one A D is denied until the Modern Age!"
    mood_cues = tk.build_mood_cues(beats, beat_moods, rejection_tail=rej_tail)
    script = f"{beats['hook']} {beats['citizens']} {beats['landmark']} {beats['cta']}"

    plan: dict[str, Any] = {
        "season": 1,
        "season_name": "Earth",
        "day": 25,
        "era": "Medieval Age",
        "era_index": 3,
        "year_label": "1,191 AD",
        "total_population": 515,
        "next_milestone": {"current": 515, "target": 600, "label": "Grand Cathedral"},
        "active_vote": {"option_a": "#CASTLE", "option_b": "#HARBOR"},
        "battle": {
            "name": "War of the Two Crowns",
            "king_a": "Rahul",
            "king_b": "Maya",
            "loser_faction": "Iron Vanguard",
            "fallen_count": 14,
        },
        "narrator": {"name": "Milo", "era_key": "era_3_medieval", "mood_cues": mood_cues},
    }

    t_audio = time.time()
    voice_mp3 = TMP_DIR / "sample_voice.mp3"
    voice_dur, word_events = rv.generate_voiceover(script, voice_mp3)
    tts_s = time.time() - t_audio
    chunks = rv.build_caption_chunks(word_events, raw_script=script, max_words=3, max_chars=19)

    music_wav = TMP_DIR / "medieval_bed.wav"
    rv.generate_era_music_bed("Medieval Age", music_wav, duration_s=35.0)
    mixed_wav = TMP_DIR / "mixed_audio.wav"
    total_dur = max(voice_dur + 0.55, 22.2)
    rv._mix_audio_with_music_and_sfx(
        voice_mp3, music_wav, total_dur,
        [{"sfx": "disaster_rumble.wav", "t_norm": 0.02, "volume": 0.22}, {"sfx": "whoosh.wav", "t_norm": 0.28, "volume": 0.20}, {"sfx": "pop.wav", "t_norm": 0.62, "volume": 0.22}],
        mixed_wav,
    )
    audio_s = time.time() - t_audio
    print(f"[AUDIO] Shared TTS ({tts_s:.1f}s, {voice_dur:.2f}s voice) + music/SFX mix finished in {audio_s:.1f}s")

    mascot_pack = rv.load_mascot_pack(3, diameter=132, pad=24)
    print(f"[MASCOT] Loaded: {mascot_pack['era_key'] if mascot_pack else 'NONE'}")

    names = [
        "Rahul", "Maya", "Kaito", "Priya", "Leo", "Nina", "Freya", "Zane",
        "Aarav", "Elena", "Omar", "Sofia", "Liam", "Chloe", "Dev", "Hana",
        "Noah", "Aria", "Sam", "Tara",
    ]

    # Pre-build water glints for both maps (placed strictly over turquoise water regions).
    ocean_glints = [
        (0.08, 0.36, 0.2), (0.12, 0.52, 1.4), (0.09, 0.68, 2.7), (0.14, 0.84, 3.9),
        (0.88, 0.34, 0.8), (0.91, 0.49, 2.1), (0.86, 0.66, 3.3), (0.89, 0.82, 4.7),
        (0.42, 0.06, 1.1), (0.59, 0.09, 2.9), (0.37, 0.14, 4.2), (0.64, 0.15, 5.1),
        (0.49, 0.84, 0.5), (0.54, 0.89, 1.9), (0.44, 0.94, 3.6), (0.71, 0.92, 4.8),
    ]
    crater_glints: list[tuple[float, float, float]] = []
    for k in range(14):
        ang = k * (math.tau / 14.0) + 0.22
        # Skip bridge intersections near N/S/E/W
        if min(abs(math.sin(ang)), abs(math.cos(ang))) < 0.20:
            continue
        crater_glints.append((0.50 + math.cos(ang) * 0.208, 0.505 + math.sin(ang) * 0.172, k * 0.7))
        crater_glints.append((0.50 + math.cos(ang) * 0.365, 0.520 + math.sin(ang) * 0.305, k * 0.9 + 1.5))

    samples = [
        {
            "slug": "ocean",
            "label": "Idea 2 — Ocean Archipelago (Medieval Day 25)",
            "filename": "sample_ocean_archipelago_day25.mp4",
            "backdrop": ROOT_DIR / "assets" / "backdrops" / "ocean_archipelago_medieval.jpg",
            "top_tint": (11, 108, 128),
            "bot_tint": (8, 96, 118),
            "seed": 202,
            "battle_xy": (0.505, 0.495),
            "battle_scale": 0.64,
            "fires": [(0.514, 0.304, 1.0)],
            "lighthouse_xy": (0.625, 0.772),
            "glints": ocean_glints,
            "paths": [
                [(0.45, 0.48), (0.55, 0.48)],
                [(0.47, 0.54), (0.54, 0.53)],
                [(0.43, 0.53), (0.43, 0.62), (0.44, 0.67)],
                [(0.44, 0.67), (0.52, 0.67), (0.61, 0.67)],
                [(0.37, 0.72), (0.45, 0.68)],
                [(0.59, 0.67), (0.67, 0.68)],
                [(0.41, 0.755), (0.52, 0.745)],
                [(0.48, 0.76), (0.58, 0.78)],
                [(0.22, 0.22), (0.30, 0.25)],
                [(0.69, 0.25), (0.78, 0.21)],
                [(0.56, 0.51), (0.62, 0.48)],
                [(0.40, 0.49), (0.44, 0.58)],
                [(0.34, 0.83), (0.41, 0.79)],
                [(0.46, 0.36), (0.56, 0.36)],
                [(0.63, 0.58), (0.66, 0.65)],
                [(0.26, 0.58), (0.31, 0.62)],
            ],
            "waypoints": [
                {"t_start": 0.0, "t_end": 5.8, "x0": 0.50, "y0": 0.56, "z0": 0.48, "x1": 0.505, "y1": 0.50, "z1": 1.02, "callout": "SAMPLE 1: OCEAN ARCHIPELAGO", "icon": "bolt"},
                {"t_start": 5.8, "t_end": 12.2, "x0": 0.505, "y0": 0.50, "z0": 1.02, "x1": 0.51, "y1": 0.34, "z1": 0.88, "callout": "515 CITIZENS • STORYBOOK CHIBI", "icon": "crown"},
                {"t_start": 12.2, "t_end": 18.2, "x0": 0.51, "y0": 0.34, "z0": 0.88, "x1": 0.50, "y1": 0.72, "z1": 0.82, "callout": "NO JET PLANES IN 1,191 AD!", "icon": "spark"},
                {"t_start": 18.2, "t_end": 24.0, "x0": 0.50, "y0": 0.72, "z0": 0.82, "x1": 0.50, "y1": 0.56, "z1": 0.47, "callout": "VOTE #CASTLE OR #HARBOR!", "icon": "vote"},
            ],
        },
        {
            "slug": "crater",
            "label": "Idea 6 — Concentric Crater Basin (Medieval Day 25)",
            "filename": "sample_concentric_crater_day25.mp4",
            "backdrop": ROOT_DIR / "assets" / "backdrops" / "concentric_crater_medieval.jpg",
            "top_tint": (38, 68, 34),
            "bot_tint": (24, 46, 26),
            "seed": 606,
            "battle_xy": (0.50, 0.525),
            "battle_scale": 0.66,
            "fires": [(0.50, 0.468, 0.78), (0.50, 0.148, 0.92)],
            "lighthouse_xy": None,
            "glints": crater_glints,
            "paths": [
                [(0.43, 0.52), (0.57, 0.52)],
                [(0.46, 0.56), (0.54, 0.56)],
                [(0.50, 0.25), (0.50, 0.34)],
                [(0.50, 0.63), (0.50, 0.76)],
                [(0.16, 0.50), (0.32, 0.50)],
                [(0.68, 0.50), (0.84, 0.50)],
                [(0.37, 0.36), (0.45, 0.30), (0.55, 0.30)],
                [(0.55, 0.30), (0.64, 0.36), (0.71, 0.45)],
                [(0.72, 0.55), (0.65, 0.66), (0.55, 0.71)],
                [(0.45, 0.71), (0.35, 0.66), (0.28, 0.55)],
                [(0.28, 0.45), (0.34, 0.37)],
                [(0.38, 0.49), (0.41, 0.42)],
                [(0.59, 0.42), (0.62, 0.49)],
                [(0.42, 0.59), (0.50, 0.61), (0.58, 0.59)],
                [(0.50, 0.74), (0.50, 0.80)],
                [(0.46, 0.26), (0.54, 0.26)],
            ],
            "waypoints": [
                {"t_start": 0.0, "t_end": 5.8, "x0": 0.50, "y0": 0.56, "z0": 0.48, "x1": 0.50, "y1": 0.52, "z1": 1.05, "callout": "SAMPLE 2: CONCENTRIC CRATER", "icon": "bolt"},
                {"t_start": 5.8, "t_end": 12.2, "x0": 0.50, "y0": 0.52, "z0": 1.05, "x1": 0.50, "y1": 0.28, "z1": 0.84, "callout": "515 CITIZENS • RING FORTRESS", "icon": "crown"},
                {"t_start": 12.2, "t_end": 18.2, "x0": 0.50, "y0": 0.28, "z0": 0.84, "x1": 0.50, "y1": 0.68, "z1": 0.80, "callout": "NO JET PLANES IN 1,191 AD!", "icon": "spark"},
                {"t_start": 18.2, "t_end": 24.0, "x0": 0.50, "y0": 0.68, "z0": 0.80, "x1": 0.50, "y1": 0.56, "z1": 0.47, "callout": "VOTE #CASTLE OR #HARBOR!", "icon": "vote"},
            ],
        },
    ]

    for cfg in samples:
        res = render_sample(cfg, voice_mp3, mixed_wav, voice_dur, word_events, chunks, plan, mascot_pack)
        cap = (
            f"🧪 [STYLE SAMPLE • MEDIEVAL DAY 25]\n"
            f"{res['label']}\n"
            f"⏱️ Duration: {res['duration_s']:.2f}s (1080×1920 @ 30fps)\n"
            f"📦 Size: {res['size_mb']:.2f} MB\n"
            f"⚡ GitHub render time: {res['render_s']:.1f}s (backdrop: {res['backdrop_s']:.2f}s, TTS+mix: {audio_s:.1f}s)"
        )
        ok = publish.send_telegram_preview(res["path"], cap, filename=cfg["filename"])
        print(f"[TELEGRAM] {cfg['filename']} sent={ok}")

    return 0


if __name__ == "__main__":
    sys.exit(main())
