#!/usr/bin/env python3
"""Module 4: Golden-Hour 2.5D Procedural World Renderer & Video Assembler for Comment Civilization.

1. Generates voiceover (`tmp/voice.mp3`) with `edge-tts` (+12% rate) and captures word-level timestamps.
2. Pre-bakes a rich golden-hour 2.5D isometric/top-down `2400x2400` tilemap tailored to the current era
   (terrain elevation shading, meandering river + bridge, radial avenues, town square, trees/props,
   permanent Top-3 & milestone monuments, special vote districts, and multi-level citizen buildings).
3. Streams `1080x1920` @ 30 FPS raw RGB24 frames directly into `ffmpeg` stdin with:
   - Smooth cubic ease-in-out camera interpolated across `tmp/episode_plan.json` waypoints
   - Walking citizens with job-colored tunics, bobbing stride, shadows, Top-3 crowns & collision-free name tags
   - Glowing pulse rings, sparkles & floating callouts for newly spawned & upgraded plots
   - Animated river shimmer, torch flicker, fountain ripples & spinning windmill sails
   - Disaster weather overlay (ice streaks / embers / micro-shake) on every 7th day
   - High-contrast top HUD bar (`DAY X | YEAR Y | ERA`, population, vote pill, landmark progress bar)
   - Bold, word-synced pop-in captions in the lower-middle safe zone
4. Mixes `tmp/voice.mp3` with procedural SFX from `assets/sfx/` and exports `output/short.mp4`
   (`1080x1920`, `H.264`, `yuv420p`, `30fps`, `AAC 128k`).
"""
from __future__ import annotations

import argparse
import asyncio
import json
import math
import os
import random
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image, ImageDraw, ImageFont

ROOT_DIR = Path(__file__).resolve().parent.parent
DEFAULT_STATE_PATH = ROOT_DIR / "state" / "world_state.json"
DEFAULT_PLAN_PATH = ROOT_DIR / "tmp" / "episode_plan.json"
DEFAULT_VOICE_PATH = ROOT_DIR / "tmp" / "voice.mp3"
DEFAULT_OUT_PATH = ROOT_DIR / "output" / "short.mp4"
SFX_DIR = ROOT_DIR / "assets" / "sfx"

WORLD_SIZE = 2400
PLAZA_X = 1200
PLAZA_Y = 1200
OUT_W = 1080
OUT_H = 1920
FPS = 30

VOICES = ("en-US-AndrewNeural", "en-US-ChristopherNeural", "en-GB-RyanNeural")
TTS_RATE = "+12%"

ERA_PALETTES: dict[str, dict[str, Any]] = {
    "Stone Age": {
        "grass_lo": (84, 118, 56),
        "grass_hi": (146, 172, 82),
        "hill_tint": (168, 152, 92),
        "road": (176, 146, 102),
        "road_edge": (132, 106, 70),
        "plaza_a": (196, 168, 122),
        "plaza_b": (174, 144, 98),
        "water_deep": (38, 104, 124),
        "water_shallow": (78, 156, 166),
        "sand": (214, 186, 128),
        "wall_l": (214, 184, 142),
        "wall_r": (166, 134, 96),
        "roof_l": (198, 136, 62),
        "roof_r": (152, 94, 38),
        "roof_hi": (218, 162, 82),
        "tree_a": (48, 92, 42),
        "tree_b": (76, 124, 52),
        "tree_hi": (122, 156, 68),
        "accent": (255, 198, 76),
        "sun_tint": (255, 212, 132),
        "grid_alpha": 20,
        "window": (255, 206, 102),
    },
    "Bronze & Iron Age": {
        "grass_lo": (92, 122, 58),
        "grass_hi": (164, 176, 86),
        "hill_tint": (192, 160, 104),
        "road": (204, 182, 140),
        "road_edge": (152, 132, 94),
        "plaza_a": (224, 202, 162),
        "plaza_b": (196, 170, 126),
        "water_deep": (28, 98, 134),
        "water_shallow": (64, 162, 182),
        "sand": (226, 198, 138),
        "wall_l": (236, 214, 176),
        "wall_r": (186, 160, 120),
        "roof_l": (198, 92, 58),
        "roof_r": (146, 58, 36),
        "roof_hi": (216, 142, 68),
        "tree_a": (44, 88, 44),
        "tree_b": (68, 118, 54),
        "tree_hi": (116, 152, 72),
        "accent": (255, 192, 68),
        "sun_tint": (255, 206, 122),
        "grid_alpha": 22,
        "window": (255, 214, 112),
    },
    "Medieval & Renaissance": {
        "grass_lo": (66, 114, 56),
        "grass_hi": (124, 166, 78),
        "hill_tint": (144, 148, 96),
        "road": (162, 154, 142),
        "road_edge": (112, 106, 98),
        "plaza_a": (198, 190, 174),
        "plaza_b": (168, 160, 146),
        "water_deep": (32, 88, 128),
        "water_shallow": (66, 142, 172),
        "sand": (198, 182, 138),
        "wall_l": (228, 220, 202),
        "wall_r": (168, 162, 148),
        "roof_l": (176, 62, 58),
        "roof_r": (122, 38, 38),
        "roof_hi": (66, 98, 148),
        "tree_a": (36, 82, 42),
        "tree_b": (58, 114, 52),
        "tree_hi": (106, 148, 68),
        "accent": (255, 208, 72),
        "sun_tint": (255, 216, 140),
        "grid_alpha": 24,
        "window": (255, 222, 124),
    },
    "Industrial & Modern": {
        "grass_lo": (72, 108, 64),
        "grass_hi": (126, 154, 88),
        "hill_tint": (140, 138, 116),
        "road": (96, 102, 110),
        "road_edge": (156, 154, 146),
        "plaza_a": (184, 182, 176),
        "plaza_b": (150, 150, 146),
        "water_deep": (34, 78, 112),
        "water_shallow": (64, 124, 152),
        "sand": (178, 170, 148),
        "wall_l": (196, 118, 92),
        "wall_r": (142, 78, 60),
        "roof_l": (88, 98, 112),
        "roof_r": (58, 66, 78),
        "roof_hi": (194, 158, 86),
        "tree_a": (42, 78, 46),
        "tree_b": (66, 106, 56),
        "tree_hi": (108, 138, 74),
        "accent": (255, 198, 64),
        "sun_tint": (255, 198, 128),
        "grid_alpha": 26,
        "window": (255, 232, 150),
    },
    "Space Age": {
        "grass_lo": (28, 74, 84),
        "grass_hi": (56, 126, 128),
        "hill_tint": (72, 92, 124),
        "road": (58, 72, 96),
        "road_edge": (82, 212, 238),
        "plaza_a": (92, 112, 142),
        "plaza_b": (66, 84, 112),
        "water_deep": (18, 46, 86),
        "water_shallow": (48, 148, 196),
        "sand": (108, 138, 162),
        "wall_l": (222, 234, 246),
        "wall_r": (146, 168, 196),
        "roof_l": (64, 186, 224),
        "roof_r": (38, 118, 168),
        "roof_hi": (118, 242, 255),
        "tree_a": (24, 96, 88),
        "tree_b": (44, 142, 122),
        "tree_hi": (96, 214, 186),
        "accent": (92, 238, 255),
        "sun_tint": (180, 228, 255),
        "grid_alpha": 34,
        "window": (132, 244, 255),
    },
}

JOB_COLORS: dict[str, tuple[int, int, int]] = {
    "Forager": (68, 196, 104),
    "Farmer": (242, 186, 56),
    "Builder": (226, 116, 62),
    "Guard": (222, 68, 72),
    "Scholar": (78, 142, 242),
    "Engineer": (64, 216, 236),
}

_FONT_CANDIDATES = (
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    "/usr/share/fonts/truetype/noto/NotoSans-Bold.ttf",
    "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
    "/System/Library/Fonts/Supplemental/Trebuchet MS Bold.ttf",
    "/Library/Fonts/Arial Bold.ttf",
)

_ALLOWED_SFX = frozenset({"pop.wav", "whoosh.wav", "level_up.wav", "disaster_rumble.wav"})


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


def _load_font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for path in _FONT_CANDIDATES:
        if os.path.isfile(path):
            try:
                return ImageFont.truetype(path, size)
            except OSError:
                continue
    return ImageFont.load_default()


def river_center_y(x: float) -> float:
    return 1965.0 - 0.095 * (x - PLAZA_X) + 88.0 * math.sin(x / 340.0)


def _clamp(v: float, lo: float, hi: float) -> float:
    return lo if v < lo else (hi if v > hi else v)


def _ease_in_out_cubic(t: float) -> float:
    u = _clamp(t, 0.0, 1.0)
    return 4.0 * u * u * u if u < 0.5 else 1.0 - ((-2.0 * u + 2.0) ** 3) / 2.0


def probe_audio_duration(audio_path: Path) -> float:
    ffprobe = shutil.which("ffprobe")
    if not ffprobe:
        raise RuntimeError("ffprobe not found on PATH.")
    res = subprocess.run(
        [
            ffprobe, "-v", "error",
            "-show_entries", "format=duration",
            "-of", "default=noprint_wrappers=1:nokey=1",
            str(audio_path),
        ],
        capture_output=True, text=True, timeout=20, check=True,
    )
    return max(1.0, float((res.stdout or "25.0").strip()))


async def _synthesize_edge_tts(script: str, voice: str, out_mp3: Path) -> list[dict[str, Any]]:
    import edge_tts

    try:
        comm = edge_tts.Communicate(script, voice=voice, rate=TTS_RATE, boundary="WordBoundary")
    except TypeError:
        comm = edge_tts.Communicate(script, voice=voice, rate=TTS_RATE)

    word_events: list[dict[str, Any]] = []
    out_mp3.parent.mkdir(parents=True, exist_ok=True)
    with out_mp3.open("wb") as fh:
        async for chunk in comm.stream():
            ctype = chunk.get("type")
            if ctype == "audio":
                fh.write(chunk["data"])
            elif ctype == "WordBoundary":
                start_s = float(chunk.get("offset", 0)) / 1e7
                dur_s = float(chunk.get("duration", 0)) / 1e7
                txt = str(chunk.get("text") or "").strip()
                if txt:
                    word_events.append({
                        "text": txt,
                        "start": start_s,
                        "end": max(start_s + 0.08, start_s + dur_s),
                    })
    return word_events


def _fallback_word_timings(script: str, duration_s: float) -> list[dict[str, Any]]:
    tokens = [w.strip() for w in script.split() if w.strip()]
    if not tokens:
        return []
    weights = []
    for tok in tokens:
        w = max(2.0, float(len(re.sub(r"[^A-Za-z0-9]", "", tok)))) + 1.8
        if tok.endswith((".", "!", "?")):
            w += 3.2
        elif tok.endswith((",", ":", ";")):
            w += 1.6
        weights.append(w)
    total_w = sum(weights)
    usable = max(1.0, duration_s - 0.15)
    cursor = 0.05
    out: list[dict[str, Any]] = []
    for tok, wt in zip(tokens, weights):
        seg = usable * (wt / total_w)
        out.append({"text": tok, "start": cursor, "end": cursor + max(0.08, seg * 0.96)})
        cursor += seg
    return out


def generate_voiceover(script: str, out_mp3: Path) -> tuple[float, list[dict[str, Any]]]:
    """Generates `tmp/voice.mp3` via `edge-tts` with retry across energetic voices."""
    safe_mp3 = _safe_path(out_mp3)
    last_err: Exception | None = None
    for voice in VOICES:
        for attempt in (1, 2):
            try:
                events = asyncio.run(_synthesize_edge_tts(script, voice, safe_mp3))
                if safe_mp3.is_file() and safe_mp3.stat().st_size > 4000:
                    dur = probe_audio_duration(safe_mp3)
                    if len(events) < max(4, len(script.split()) // 3):
                        events = _fallback_word_timings(script, dur)
                    print(f"[TTS] Generated {safe_mp3.name} ({dur:.2f}s, {len(events)} word timings, voice={voice}).")
                    return dur, events
            except Exception as exc:
                last_err = exc
                print(f"[WARN] edge-tts ({voice}, try {attempt}) failed: {str(exc)[:140]}")
                time.sleep(1.5)
    raise RuntimeError(f"Failed to synthesize voiceover via edge-tts: {last_err}")


def build_caption_chunks(word_events: list[dict[str, Any]], max_words: int = 3, max_chars: int = 19) -> list[dict[str, Any]]:
    """Groups word-level timestamps into crisp 2–3 word kinetic caption pages."""
    chunks: list[dict[str, Any]] = []
    cur: list[dict[str, Any]] = []
    cur_len = 0
    for ev in word_events:
        txt = str(ev["text"]).strip()
        if not txt:
            continue
        add_len = len(txt) + (1 if cur else 0)
        if cur and (len(cur) >= max_words or cur_len + add_len > max_chars):
            chunks.append({"start": cur[0]["start"], "end": cur[-1]["end"], "words": cur})
            cur = []
            cur_len = 0
        cur.append(ev)
        cur_len += len(txt) + (1 if len(cur) > 1 else 0)
        if txt.endswith((".", "!", "?", ":")):
            chunks.append({"start": cur[0]["start"], "end": cur[-1]["end"], "words": cur})
            cur = []
            cur_len = 0
    if cur:
        chunks.append({"start": cur[0]["start"], "end": cur[-1]["end"], "words": cur})
    # Smooth tiny gaps between consecutive chunks so captions stay punchy and readable.
    for i in range(len(chunks) - 1):
        gap = chunks[i + 1]["start"] - chunks[i]["end"]
        if 0.0 < gap < 0.35:
            chunks[i]["end"] = chunks[i + 1]["start"]
    return chunks


# ---------------------------------------------------------------------------
# Pre-Baked 2.5D Golden-Hour World Canvas (2400 x 2400)
# ---------------------------------------------------------------------------
def _smooth_noise_2d(size: int, grid: int, seed: int) -> np.ndarray:
    rng = np.random.default_rng(seed)
    coarse = rng.random((grid, grid), dtype=np.float32)
    img = Image.fromarray((coarse * 255.0).astype(np.uint8), mode="L")
    up = img.resize((size, size), Image.Resampling.BICUBIC)
    return np.asarray(up, dtype=np.float32) / 255.0


def _build_terrain_base(pal: dict[str, Any], seed: int) -> Image.Image:
    """Fast vectorized golden-hour sunlit terrain with elevation shading, river, sandbars & soft grid."""
    n1 = _smooth_noise_2d(WORLD_SIZE, 10, seed)
    n2 = _smooth_noise_2d(WORLD_SIZE, 28, seed + 17)
    n3 = _smooth_noise_2d(WORLD_SIZE, 72, seed + 53)
    elev = 0.58 * n1 + 0.30 * n2 + 0.12 * n3

    # Directional golden-hour slope shading (low sun from top-left).
    dx = np.roll(elev, -3, axis=1) - np.roll(elev, 3, axis=1)
    dy = np.roll(elev, -3, axis=0) - np.roll(elev, 3, axis=0)
    shade = np.clip(1.0 - (dx + dy) * 2.8, 0.80, 1.18)

    g_lo = np.array(pal["grass_lo"], dtype=np.float32)
    g_hi = np.array(pal["grass_hi"], dtype=np.float32)
    h_tint = np.array(pal["hill_tint"], dtype=np.float32)

    t = np.clip((elev - 0.18) / 0.68, 0.0, 1.0)[..., None]
    rgb = g_lo * (1.0 - t) + g_hi * t

    # Sunlit ridge highlights & subtle meadow patches.
    hill_w = np.clip((elev - 0.62) / 0.28, 0.0, 1.0)[..., None] * 0.42
    rgb = rgb * (1.0 - hill_w) + h_tint * hill_w
    rgb *= shade[..., None]

    # Subtle isometric diamond tile grid for crisp strategy-game texture.
    yy, xx = np.indices((WORLD_SIZE, WORLD_SIZE), dtype=np.int32)
    iso_a = (xx + 2 * yy) % 128
    iso_b = (xx - 2 * yy) % 128
    grid_mask = (iso_a < 2) | (iso_b < 2)
    ga = float(pal["grid_alpha"]) / 255.0
    rgb[grid_mask] = rgb[grid_mask] * (1.0 - ga) + np.array([255.0, 248.0, 224.0], dtype=np.float32) * ga

    # Meandering golden-hour river across the southern valley.
    xs = np.arange(WORLD_SIZE, dtype=np.float32)
    rcy = 1965.0 - 0.095 * (xs - PLAZA_X) + 88.0 * np.sin(xs / 340.0)
    dist_r = np.abs(yy.astype(np.float32) - rcy[None, :])
    width_var = 96.0 + 18.0 * np.sin(xs / 210.0 + 1.1)
    dist_norm = dist_r / width_var[None, :]

    sand_mask = (dist_norm >= 0.92) & (dist_norm < 1.30)
    sand_col = np.array(pal["sand"], dtype=np.float32)
    sand_blend = np.clip((1.30 - dist_norm) / 0.38, 0.0, 1.0)[..., None]
    rgb = np.where(sand_mask[..., None], rgb * (1.0 - sand_blend * 0.88) + sand_col * (sand_blend * 0.88), rgb)

    water_mask = dist_norm < 0.98
    w_depth = np.clip(1.0 - dist_norm, 0.0, 1.0)[..., None]
    w_deep = np.array(pal["water_deep"], dtype=np.float32)
    w_shal = np.array(pal["water_shallow"], dtype=np.float32)
    w_col = w_shal * (1.0 - w_depth * 0.78) + w_deep * (w_depth * 0.78)
    # Soft sunlit water ripple bands.
    ripple = (np.sin(xx * 0.055 + yy * 0.14 + n2 * 6.0) * 0.5 + 0.5)
    foam = ((dist_norm > 0.85) & (dist_norm < 0.96)).astype(np.float32) * 0.45
    w_col += (ripple[..., None] * 18.0) + foam[..., None] * np.array([210.0, 235.0, 238.0], dtype=np.float32)
    rgb = np.where(water_mask[..., None], w_col, rgb)

    # Gentle warm upper-left sunlight gradient across the entire map.
    sun_g = np.clip(1.0 - (xx + yy) / (WORLD_SIZE * 1.95), 0.0, 1.0)[..., None] * 0.11
    sun_rgb = np.array(pal["sun_tint"], dtype=np.float32)
    rgb = rgb * (1.0 - sun_g) + sun_rgb * sun_g

    return Image.fromarray(np.clip(rgb, 0, 255).astype(np.uint8), mode="RGB")


def _draw_iso_box(
    draw: ImageDraw.ImageDraw,
    cx: float,
    cy: float,
    hw: float,
    hd: float,
    height: float,
    col_left: tuple[int, int, int],
    col_right: tuple[int, int, int],
    col_top: tuple[int, int, int],
    outline: tuple[int, int, int, int] = (28, 22, 16, 175),
    shadow: bool = True,
) -> None:
    """Draws a crisp 2.5D isometric extruded block with diagonal golden-hour cast shadow."""
    if shadow:
        sh_dx = height * 0.52 + 8
        sh_dy = height * 0.24 + 4
        draw.polygon(
            [
                (cx, cy + hd),
                (cx + hw, cy),
                (cx + hw + sh_dx, cy + sh_dy),
                (cx + sh_dx, cy + hd + sh_dy),
                (cx - hw * 0.55 + sh_dx * 0.5, cy + hd * 0.7 + sh_dy * 0.5),
            ],
            fill=(18, 22, 16, 76),
        )
    # Left sunlit wall
    draw.polygon(
        [(cx - hw, cy), (cx, cy + hd), (cx, cy + hd - height), (cx - hw, cy - height)],
        fill=col_left, outline=outline,
    )
    # Right shaded wall
    draw.polygon(
        [(cx, cy + hd), (cx + hw, cy), (cx + hw, cy - height), (cx, cy + hd - height)],
        fill=col_right, outline=outline,
    )
    # Top face
    draw.polygon(
        [(cx, cy - hd - height), (cx + hw, cy - height), (cx, cy + hd - height), (cx - hw, cy - height)],
        fill=col_top, outline=outline,
    )


def _draw_pitched_roof(
    draw: ImageDraw.ImageDraw,
    cx: float,
    cy: float,
    hw: float,
    hd: float,
    base_h: float,
    peak_h: float,
    col_l: tuple[int, int, int],
    col_r: tuple[int, int, int],
    outline: tuple[int, int, int, int] = (34, 22, 14, 185),
) -> None:
    oh = hw * 1.14
    od = hd * 1.14
    y0 = cy - base_h
    peak = (cx, y0 - peak_h)
    draw.polygon([(cx - oh, y0), (cx, y0 + od), peak], fill=col_l, outline=outline)
    draw.polygon([(cx + oh, y0), (cx, y0 + od), peak], fill=col_r, outline=outline)
    draw.polygon([(cx - oh, y0), (cx, y0 - od), peak], fill=tuple(min(255, c + 16) for c in col_l), outline=outline)
    draw.polygon([(cx + oh, y0), (cx, y0 - od), peak], fill=col_l, outline=outline)


def _draw_tree(draw: ImageDraw.ImageDraw, x: float, y: float, scale: float, pal: dict[str, Any], variant: int) -> None:
    r = 16 * scale
    # Elongated golden-hour shadow
    draw.ellipse((x - r * 0.2, y - r * 0.2, x + r * 2.1, y + r * 0.9), fill=(18, 28, 16, 62))
    # Trunk
    draw.rectangle((x - 3 * scale, y - 10 * scale, x + 3 * scale, y + 3 * scale), fill=(88, 58, 36))
    if variant % 2 == 0:
        # Layered 2.5D pine
        for tier, (ty, tw, th, col) in enumerate((
            (-8, 1.15, 1.35, pal["tree_a"]),
            (-18, 0.92, 1.25, pal["tree_b"]),
            (-27, 0.65, 1.10, pal["tree_hi"]),
        )):
            by = y + ty * scale
            draw.polygon(
                [(x - r * tw, by), (x + r * tw, by), (x, by - r * th)],
                fill=col, outline=(22, 42, 22, 110),
            )
    else:
        # Sunlit round canopy oak
        draw.ellipse((x - r * 1.05, y - r * 2.0, x + r * 1.05, y - r * 0.15), fill=pal["tree_a"])
        draw.ellipse((x - r * 0.95, y - r * 2.25, x + r * 0.72, y - r * 0.55), fill=pal["tree_b"])
        draw.ellipse((x - r * 0.70, y - r * 2.15, x + r * 0.22, y - r * 1.22), fill=pal["tree_hi"])


def _draw_roads_and_plaza(draw: ImageDraw.ImageDraw, pal: dict[str, Any], era: str) -> None:
    road = pal["road"]
    edge = pal["road_edge"]
    # Cardinal avenues radiating N/S/E/W from the town square.
    draw.rectangle((PLAZA_X - 50, 120, PLAZA_X + 50, WORLD_SIZE - 120), fill=edge)
    draw.rectangle((PLAZA_X - 42, 120, PLAZA_X + 42, WORLD_SIZE - 120), fill=road)
    draw.rectangle((120, PLAZA_Y - 50, WORLD_SIZE - 120, PLAZA_Y + 50), fill=edge)
    draw.rectangle((120, PLAZA_Y - 42, WORLD_SIZE - 120, PLAZA_Y + 42), fill=road)

    # Ring boulevard framing the inner plaza & monument promenade.
    draw.ellipse((PLAZA_X - 246, PLAZA_Y - 246, PLAZA_X + 246, PLAZA_Y + 246), fill=edge)
    draw.ellipse((PLAZA_X - 234, PLAZA_Y - 234, PLAZA_X + 234, PLAZA_Y + 234), fill=pal["plaza_b"])
    draw.ellipse((PLAZA_X - 148, PLAZA_Y - 148, PLAZA_X + 148, PLAZA_Y + 148), fill=pal["plaza_a"])

    # Ornate compass mosaic inside central plaza.
    for angle_deg in range(0, 360, 45):
        rad = math.radians(angle_deg)
        rad_l = math.radians(angle_deg - 12)
        rad_r = math.radians(angle_deg + 12)
        col = pal["accent"] if angle_deg % 90 == 0 else pal["road_edge"]
        draw.polygon(
            [
                (PLAZA_X, PLAZA_Y),
                (PLAZA_X + 28 * math.cos(rad_l), PLAZA_Y + 28 * math.sin(rad_l)),
                (PLAZA_X + 86 * math.cos(rad), PLAZA_Y + 86 * math.sin(rad)),
                (PLAZA_X + 28 * math.cos(rad_r), PLAZA_Y + 28 * math.sin(rad_r)),
            ],
            fill=col,
        )
    draw.ellipse((PLAZA_X - 26, PLAZA_Y - 26, PLAZA_X + 26, PLAZA_Y + 26), fill=(76, 56, 40), outline=pal["accent"], width=4)

    # Space/Industrial center lane dashes.
    if era in ("Industrial & Modern", "Space Age"):
        dash_col = (246, 214, 110) if era == "Industrial & Modern" else (112, 242, 255)
        for p in range(180, WORLD_SIZE - 180, 62):
            if abs(p - PLAZA_Y) > 250:
                draw.rectangle((PLAZA_X - 3, p, PLAZA_X + 3, p + 28), fill=dash_col)
            if abs(p - PLAZA_X) > 250:
                draw.rectangle((p, PLAZA_Y - 3, p + 28, PLAZA_Y + 3), fill=dash_col)

    # Wooden/Stone arch bridge where the southern avenue crosses the river.
    by = river_center_y(PLAZA_X)
    draw.rectangle((PLAZA_X - 60, by - 118, PLAZA_X + 60, by + 118), fill=(98, 72, 48), outline=(48, 34, 22), width=4)
    draw.rectangle((PLAZA_X - 48, by - 112, PLAZA_X + 48, by + 112), fill=pal["plaza_a"])
    for py in range(int(by - 104), int(by + 106), 18):
        draw.line((PLAZA_X - 46, py, PLAZA_X + 46, py), fill=(116, 92, 66, 120), width=2)


def _draw_citizen_building(draw: ImageDraw.ImageDraw, c: dict[str, Any], pal: dict[str, Any], era: str) -> None:
    x = float(c["x"])
    y = float(c["y"])
    level = max(1, min(4, int(c.get("building_level", 1))))
    status = str(c.get("status") or "active")

    # Warm plot yard / foundation pad.
    pad_w = 50 + level * 6
    pad_d = 30 + level * 4
    draw.polygon(
        [(x, y - pad_d), (x + pad_w, y), (x, y + pad_d), (x - pad_w, y)],
        fill=(152, 134, 92, 135) if era != "Space Age" else (52, 82, 108, 175),
        outline=(232, 214, 168, 120),
    )

    if status == "ruined":
        # Cracked collapsed ruins.
        _draw_iso_box(draw, x - 6, y + 2, 24, 14, 14, (96, 88, 82), (68, 62, 58), (82, 76, 70))
        _draw_iso_box(draw, x + 14, y - 4, 14, 9, 9, (84, 78, 72), (58, 52, 48), (72, 66, 62))
        for rx, ry in ((-22, 10), (18, 14), (-8, 18), (24, 2)):
            draw.ellipse((x + rx - 6, y + ry - 4, x + rx + 6, y + ry + 4), fill=(76, 70, 64))
        return

    wl, wr = pal["wall_l"], pal["wall_r"]
    rl, rr, rhi = pal["roof_l"], pal["roof_r"], pal["roof_hi"]
    win = pal["window"]

    if era == "Space Age":
        if level == 1:
            draw.ellipse((x - 28, y - 10, x + 36, y + 18), fill=(12, 24, 38, 90))
            draw.pieslice((x - 30, y - 34, x + 30, y + 18), 180, 360, fill=wl, outline=rhi, width=2)
            draw.ellipse((x - 30, y - 14, x + 30, y + 14), fill=rl, outline=rhi, width=2)
        elif level == 2:
            _draw_iso_box(draw, x, y, 34, 20, 28, wl, wr, rl)
            draw.ellipse((x - 22, y - 42, x + 22, y - 18), fill=rhi, outline=wl, width=2)
        elif level == 3:
            _draw_iso_box(draw, x, y, 42, 24, 46, wl, wr, rl)
            draw.ellipse((x - 46, y - 42, x + 46, y - 14), outline=rhi, width=4)
            draw.polygon([(x, y - 82), (x - 16, y - 46), (x + 16, y - 46)], fill=rhi)
        else:
            _draw_iso_box(draw, x, y, 38, 22, 76, wl, wr, rl)
            draw.ellipse((x - 44, y - 68, x + 44, y - 44), outline=rhi, width=4)
            draw.polygon([(x, y - 122), (x - 14, y - 76), (x + 14, y - 76)], fill=rhi)
        return

    if level == 1:
        # Level 1: Hut / Starter Teepee (Stone Age gets iconic warm hide teepee!).
        if era == "Stone Age":
            draw.polygon([(x - 26, y + 4), (x + 42, y + 14), (x + 28, y - 6)], fill=(18, 22, 16, 72))
            draw.polygon([(x - 28, y + 6), (x, y + 16), (x, y - 38)], fill=wl, outline=(52, 34, 20, 180))
            draw.polygon([(x, y + 16), (x + 28, y + 6), (x, y - 38)], fill=wr, outline=(52, 34, 20, 180))
            # Crossed wooden poles at apex & doorway
            draw.line((x - 6, y - 46, x + 4, y - 30), fill=(98, 66, 38), width=3)
            draw.line((x + 6, y - 46, x - 4, y - 30), fill=(98, 66, 38), width=3)
            draw.polygon([(x - 8, y + 13), (x + 3, y + 15), (x - 2, y - 4)], fill=(58, 36, 22))
        else:
            _draw_iso_box(draw, x, y + 2, 26, 15, 22, wl, wr, rl)
            _draw_pitched_roof(draw, x, y + 2, 26, 15, 22, 18, rl, rr)
            draw.rectangle((x - 15, y - 12, x - 7, y - 4), fill=win)
    elif level == 2:
        # Level 2: House (expanded gable home with glowing windows + chimney)
        _draw_iso_box(draw, x, y + 4, 34, 20, 30, wl, wr, rl)
        _draw_pitched_roof(draw, x, y + 4, 34, 20, 30, 24, rl, rr)
        draw.rectangle((x + 12, y - 48, x + 20, y - 28), fill=(116, 86, 68), outline=(42, 30, 22))
        draw.rectangle((x - 22, y - 16, x - 12, y - 6), fill=win)
        draw.rectangle((x - 9, y - 9, x - 1, y + 1), fill=win)
        draw.rectangle((x + 8, y - 12, x + 18, y - 2), fill=(86, 52, 28))
    elif level == 3:
        # Level 3: Manor (multi-wing compound with golden banner)
        _draw_iso_box(draw, x - 10, y + 4, 34, 20, 42, wl, wr, rhi)
        _draw_pitched_roof(draw, x - 10, y + 4, 34, 20, 42, 24, rhi, rr)
        _draw_iso_box(draw, x + 18, y + 8, 22, 14, 32, wl, wr, rl)
        _draw_pitched_roof(draw, x + 18, y + 8, 22, 14, 32, 18, rl, rr)
        for wx, wy in ((-28, -26), (-16, -20), (-28, -10), (-16, -4), (10, -14)):
            draw.rectangle((x + wx, y + wy, x + wx + 7, y + wy + 8), fill=win)
        draw.line((x - 10, y - 82, x - 10, y - 62), fill=(72, 52, 34), width=3)
        draw.polygon([(x - 10, y - 82), (x + 10, y - 76), (x - 10, y - 70)], fill=pal["accent"])
    else:
        # Level 4: Tower / Castle Keep / Skyscraper Spire
        _draw_iso_box(draw, x, y + 6, 38, 22, 34, wl, wr, rhi)
        _draw_iso_box(draw, x, y - 2, 24, 14, 74, wl, wr, rhi)
        _draw_pitched_roof(draw, x, y - 2, 26, 15, 74, 30, rhi, rr)
        for wy in (-62, -46, -30, -14):
            draw.rectangle((x - 14, y + wy, x - 6, y + wy + 9), fill=win)
            draw.rectangle((x + 6, y + wy, x + 14, y + wy + 9), fill=win)
        draw.line((x, y - 122, x, y - 100), fill=(255, 228, 128), width=3)
        draw.polygon([(x, y - 122), (x + 22, y - 115), (x, y - 108)], fill=(238, 68, 62))


def _draw_monument(draw: ImageDraw.ImageDraw, m: dict[str, Any], pal: dict[str, Any], font_tiny: ImageFont.ImageFont) -> None:
    x = float(m["x"])
    y = float(m["y"])
    kind = str(m.get("kind") or "statue")
    # Marble terrace dais
    draw.ellipse((x - 62, y - 38, x + 62, y + 38), fill=(214, 204, 182), outline=pal["accent"], width=4)
    if kind == "statue":
        _draw_iso_box(draw, x, y + 4, 30, 18, 28, (238, 232, 218), (192, 184, 168), (248, 244, 232))
        # Golden hero monolith figure
        draw.polygon([(x - 14, y - 24), (x + 14, y - 24), (x + 9, y - 72), (x - 9, y - 72)], fill=(242, 194, 62), outline=(146, 102, 18), width=2)
        draw.ellipse((x - 12, y - 96, x + 12, y - 72), fill=(255, 218, 92), outline=(146, 102, 18), width=2)
        draw.ellipse((x - 20, y - 102, x + 20, y - 64), outline=(255, 236, 148, 175), width=3)
    elif kind == "hospital":
        _draw_iso_box(draw, x, y + 6, 44, 25, 38, (246, 244, 238), (206, 204, 198), (222, 226, 234))
        draw.pieslice((x - 26, y - 64, x + 26, y - 24), 180, 360, fill=(216, 72, 68), outline=(138, 36, 34), width=2)
        # Crimson cross badge
        draw.rectangle((x - 26, y - 22, x - 18, y - 4), fill=(220, 48, 48))
        draw.rectangle((x - 31, y - 17, x - 13, y - 9), fill=(220, 48, 48))
    elif kind == "fountain":
        draw.ellipse((x - 46, y - 28, x + 46, y + 28), fill=(228, 224, 214), outline=(136, 132, 122), width=3)
        draw.ellipse((x - 38, y - 22, x + 38, y + 22), fill=(58, 176, 212))
        draw.ellipse((x - 20, y - 18, x + 20, y + 6), fill=(242, 238, 228), outline=(146, 142, 132), width=2)
        draw.ellipse((x - 14, y - 14, x + 14, y + 2), fill=(116, 224, 246))
        draw.rectangle((x - 5, y - 34, x + 5, y - 8), fill=(246, 242, 232))
    else:
        # Grand Library / Forum / Observatory / Citadel
        _draw_iso_box(draw, x, y + 6, 48, 28, 44, (236, 226, 202), (186, 174, 148), pal["accent"])
        _draw_pitched_roof(draw, x, y + 6, 48, 28, 44, 28, (76, 108, 168), (48, 72, 122))
        for px in (-34, -22, -10):
            draw.line((x + px, y - 32, x + px, y + 6), fill=(252, 248, 236), width=4)

    # Subtle bronze nameplate beneath the monument.
    label = str(m.get("name") or "")[:24].upper()
    if label:
        tw = draw.textlength(label, font=font_tiny)
        bx0 = x - tw / 2 - 10
        by0 = y + 36
        draw.rounded_rectangle((bx0, by0, x + tw / 2 + 10, by0 + 24), radius=8, fill=(24, 20, 16, 195), outline=pal["accent"], width=2)
        draw.text((x, by0 + 12), label, fill=(255, 236, 172), font=font_tiny, anchor="mm")


def _draw_district(draw: ImageDraw.ImageDraw, d: dict[str, Any], pal: dict[str, Any], font_tiny: ImageFont.ImageFont) -> None:
    x = float(d["x"])
    y = float(d["y"])
    tag = str(d.get("tag") or "").upper()
    if any(k in tag for k in ("FARM", "MILL", "HUNT")):
        # Golden furrowed wheat fields + red timber barn + windmill tower base.
        for fx, fy in ((-85, -35), (15, -35), (-85, 25), (15, 25)):
            draw.rounded_rectangle((x + fx, y + fy, x + fx + 74, y + fy + 48), radius=8, fill=(214, 176, 68), outline=(146, 112, 34), width=3)
            for row in range(8, 44, 9):
                draw.line((x + fx + 6, y + fy + row, x + fx + 68, y + fy + row), fill=(176, 136, 42), width=3)
        _draw_iso_box(draw, x - 35, y + 8, 28, 16, 26, (186, 64, 52), (138, 42, 34), (156, 52, 42))
        _draw_pitched_roof(draw, x - 35, y + 8, 28, 16, 26, 20, (124, 48, 38), (92, 32, 26))
        # Windmill tower (animated blades drawn per frame!).
        draw.polygon([(x + 36, y + 18), (x + 62, y + 18), (x + 54, y - 54), (x + 44, y - 54)], fill=(238, 228, 208), outline=(72, 54, 38), width=2)
        draw.pieslice((x + 41, y - 66, x + 57, y - 46), 180, 360, fill=(176, 64, 52))
    elif any(k in tag for k in ("FORT", "WALL", "CASTLE")):
        draw.rounded_rectangle((x - 90, y - 64, x + 90, y + 64), radius=10, fill=(142, 136, 128), outline=(78, 74, 68), width=6)
        draw.rounded_rectangle((x - 74, y - 48, x + 74, y + 48), radius=6, fill=pal["plaza_b"])
        for cx, cy in ((-82, -56), (82, -56), (-82, 56), (82, 56)):
            _draw_iso_box(draw, x + cx, y + cy, 18, 12, 46, (186, 180, 172), (136, 130, 124), (206, 200, 192))
        _draw_iso_box(draw, x, y + 8, 32, 18, 52, (198, 192, 184), (146, 140, 134), (168, 62, 54))
    else:
        # Guild/Forge/Orbital monumental district square.
        draw.rounded_rectangle((x - 86, y - 58, x + 86, y + 58), radius=14, fill=pal["plaza_b"], outline=pal["accent"], width=4)
        _draw_iso_box(draw, x - 34, y + 8, 26, 16, 36, pal["wall_l"], pal["wall_r"], pal["roof_hi"])
        _draw_iso_box(draw, x + 32, y + 8, 26, 16, 44, pal["wall_l"], pal["wall_r"], pal["roof_l"])

    label = str(d.get("name") or tag).upper()[:24]
    tw = draw.textlength(label, font=font_tiny)
    draw.rounded_rectangle((x - tw / 2 - 10, y + 72, x + tw / 2 + 10, y + 96), radius=8, fill=(20, 32, 24, 195), outline=(124, 234, 152), width=2)
    draw.text((x, y + 84), label, fill=(224, 255, 228), font=font_tiny, anchor="mm")


def bake_world_canvas(state: dict[str, Any]) -> Image.Image:
    """Pre-bakes the full 2400x2400 golden-hour 2.5D city tilemap once (~1.2s)."""
    era = str(state.get("era") or "Stone Age")
    pal = ERA_PALETTES.get(era) or ERA_PALETTES["Stone Age"]
    world = _build_terrain_base(pal, seed=42 + int(state.get("day", 1)) * 0)
    draw = ImageDraw.Draw(world, "RGBA")
    font_tiny = _load_font(15)

    _draw_roads_and_plaza(draw, pal, era)

    citizens = list((state.get("citizens") or {}).values())
    monuments = list(state.get("monuments") or [])
    districts = list(state.get("districts") or [])

    # Soft gravel footpaths connecting every citizen plot toward the town square / nearest avenue.
    for c in citizens:
        cx, cy = float(c["x"]), float(c["y"])
        if abs(cx - PLAZA_X) < abs(cy - PLAZA_Y):
            draw.line((cx, cy, PLAZA_X, cy), fill=(*pal["road"], 175), width=16)
        else:
            draw.line((cx, cy, cx, PLAZA_Y), fill=(*pal["road"], 175), width=16)

    # Collect occupied zones so decorative trees & boulders never overlap buildings/roads/river.
    avoid: list[tuple[float, float, float]] = [(PLAZA_X, PLAZA_Y, 275.0)]
    for c in citizens:
        avoid.append((float(c["x"]), float(c["y"]), 88.0))
    for m in monuments:
        avoid.append((float(m["x"]), float(m["y"]), 105.0))
    for d in districts:
        avoid.append((float(d["x"]), float(d["y"]), 145.0))

    # Draw districts first (flat fields + structures).
    for d in districts:
        _draw_district(draw, d, pal, font_tiny)

    # Generate deterministic decorative forest groves & boulders, depth-sorted with buildings & monuments!
    rng = random.Random(2026)
    render_queue: list[tuple[float, str, Any]] = []
    for i in range(440):
        tx = rng.uniform(70, WORLD_SIZE - 70)
        ty = rng.uniform(70, WORLD_SIZE - 70)
        if abs(tx - PLAZA_X) < 76 or abs(ty - PLAZA_Y) < 76:
            continue
        if abs(ty - river_center_y(tx)) < 126:
            continue
        if any((tx - ax) ** 2 + (ty - ay) ** 2 < ar * ar for ax, ay, ar in avoid):
            continue
        # Favor lush clusters around outer perimeter & hills.
        if math.hypot(tx - PLAZA_X, ty - PLAZA_Y) < 520 and rng.random() < 0.52:
            continue
        scale = rng.uniform(0.78, 1.42)
        render_queue.append((ty, "tree", (tx, ty, scale, i)))

    for c in citizens:
        render_queue.append((float(c["y"]), "building", c))
    for m in monuments:
        render_queue.append((float(m["y"]), "monument", m))

    # Painter's algorithm (north-to-south Y sort) gives authentic 2.5D overlap depth!
    render_queue.sort(key=lambda item: item[0])
    for _, kind, obj in render_queue:
        if kind == "tree":
            _draw_tree(draw, obj[0], obj[1], obj[2], pal, obj[3])
        elif kind == "building":
            _draw_citizen_building(draw, obj, pal, era)
        elif kind == "monument":
            _draw_monument(draw, obj, pal, font_tiny)

    # Subtle decorative golden wildflowers / rocks near meadow edges.
    for _ in range(180):
        wx = rng.uniform(120, WORLD_SIZE - 120)
        wy = rng.uniform(120, WORLD_SIZE - 120)
        if abs(wy - river_center_y(wx)) < 115 or math.hypot(wx - PLAZA_X, wy - PLAZA_Y) < 255:
            continue
        col = rng.choice(((255, 224, 96, 175), (255, 248, 224, 165), (146, 138, 126, 175)))
        draw.ellipse((wx - 3, wy - 2, wx + 3, wy + 2), fill=col)

    return world


def _build_vignette_overlay() -> Image.Image:
    """Pre-computes a warm cinematic vignette + subtle upper-left sun glow (1080x1920 RGBA)."""
    yy, xx = np.mgrid[0:OUT_H, 0:OUT_W].astype(np.float32)
    nx = (xx / OUT_W - 0.5) * 2.0
    ny = (yy / OUT_H - 0.5) * 2.0
    rad = np.sqrt(nx * nx * 0.9 + ny * ny * 0.85)
    dark_a = np.clip((rad - 0.56) / 0.72, 0.0, 1.0) ** 1.75 * 112.0
    # Slight darkening near bottom safe zone so bold captions pop even over sunlit wheat.
    cap_band = np.exp(-((yy - 1355.0) / 210.0) ** 2) * 52.0
    alpha = np.clip(dark_a + cap_band, 0.0, 150.0).astype(np.uint8)
    arr = np.zeros((OUT_H, OUT_W, 4), dtype=np.uint8)
    arr[..., 0] = 16
    arr[..., 1] = 14
    arr[..., 2] = 12
    arr[..., 3] = alpha
    return Image.fromarray(arr, mode="RGBA")


def _sample_camera(t_s: float, waypoints: list[dict[str, Any]], total_dur: float) -> tuple[float, float, float, str]:
    """Smooth cubic ease-in-out camera position `(x, y, zoom)` & active callout text at time `t_s`."""
    if not waypoints:
        return PLAZA_X, PLAZA_Y, 1.15, ""
    n = len(waypoints)
    for idx, wp in enumerate(waypoints):
        ts = float(wp["t_start"])
        te = float(wp["t_end"])
        if t_s <= te or idx == n - 1:
            span = max(0.001, te - ts)
            local = _clamp((t_s - ts) / span, 0.0, 1.0)
            trans_frac = 0.36
            if idx > 0 and local < trans_frac:
                prev = waypoints[idx - 1]
                e = _ease_in_out_cubic(local / trans_frac)
                cx = float(prev["target_x"]) + (float(wp["target_x"]) - float(prev["target_x"])) * e
                cy = float(prev["target_y"]) + (float(wp["target_y"]) - float(prev["target_y"])) * e
                zm = float(prev["zoom"]) + (float(wp["zoom"]) - float(prev["zoom"])) * e
            else:
                cx = float(wp["target_x"])
                cy = float(wp["target_y"])
                # Gentle breathing zoom drift so every shot feels alive and cinematic.
                zm = float(wp["zoom"]) + 0.055 * (local - 0.5)
            # Subtle slow floating drift
            cx += 10.0 * math.sin(t_s * 0.7 + idx)
            cy += 7.0 * math.cos(t_s * 0.55 + idx)
            zm = _clamp(zm, 0.86, 2.35)
            return cx, cy, zm, str(wp.get("callout") or "")
    last = waypoints[-1]
    return float(last["target_x"]), float(last["target_y"]), _clamp(float(last["zoom"]), 0.86, 2.35), str(last.get("callout") or "")


def _draw_hud(
    draw: ImageDraw.ImageDraw,
    plan: dict[str, Any],
    pal: dict[str, Any],
    callout: str,
    t_s: float,
    fonts: dict[str, Any],
) -> None:
    """Draws high-contrast top HUD bar + milestone progress bar + contextual beat banner."""
    accent = pal["accent"]
    day = int(plan.get("day", 1))
    year_lbl = str(plan.get("year_label") or "9,300 BC")
    era = str(plan.get("era") or "Stone Age").upper()
    pop = int(plan.get("total_population", 0))
    ms = plan.get("next_milestone") or {"current": pop, "target": 10, "label": "Grand Library"}
    ms_cur = int(ms.get("current", pop))
    ms_tgt = max(1, int(ms.get("target", 10)))
    ms_lbl = str(ms.get("label") or "Landmark").upper()

    # Main top glass panel (kept clear of phone status bar y=0..82)
    draw.rounded_rectangle((42, 86, OUT_W - 42, 246), radius=28, fill=(14, 18, 24, 212), outline=(*accent, 215), width=3)
    header = f"DAY {day}  •  {year_lbl}  •  {era}"
    draw.text((OUT_W // 2, 126), header, fill=(255, 250, 236), font=fonts["hud_title"], anchor="mm")

    # Population & active vote mini-row
    vote = plan.get("active_vote") or {}
    vote_str = f"VOTE: {vote.get('option_a', '#FARM')} vs {vote.get('option_b', '#FORT')}"
    draw.text((78, 168), f"POP: {pop}", fill=accent, font=fonts["hud_sub"], anchor="lm")
    draw.text((OUT_W - 78, 168), vote_str, fill=(224, 238, 255), font=fonts["hud_sub"], anchor="rm")

    # Milestone progress bar
    bx0, by0, bx1, by1 = 76, 194, OUT_W - 76, 226
    draw.rounded_rectangle((bx0, by0, bx1, by1), radius=14, fill=(38, 46, 58, 235), outline=(92, 106, 126, 180), width=2)
    frac = _clamp(ms_cur / float(ms_tgt), 0.0, 1.0)
    fill_w = max(24, int((bx1 - bx0) * frac))
    if frac > 0:
        draw.rounded_rectangle((bx0 + 2, by0 + 2, bx0 + fill_w - 2, by1 - 2), radius=12, fill=accent)
    bar_text = f"{ms_cur} / {ms_tgt}  →  {ms_lbl}"
    draw.text((OUT_W // 2, (by0 + by1) // 2), bar_text, fill=(255, 255, 255), font=fonts["hud_bar"], anchor="mm", stroke_width=3, stroke_fill=(14, 18, 24))

    # Contextual beat callout pill below HUD
    if callout:
        pulse = 1.0 + 0.025 * math.sin(t_s * 6.0)
        is_disaster = "DISASTER" in callout
        bg = (146, 28, 28, 224) if is_disaster else (20, 26, 36, 208)
        border = (255, 112, 92, 235) if is_disaster else (*accent, 225)
        tw = draw.textlength(callout, font=fonts["banner"])
        pw = min(OUT_W - 96, int((tw + 56) * pulse))
        px0 = (OUT_W - pw) // 2
        draw.rounded_rectangle((px0, 266, px0 + pw, 326), radius=22, fill=bg, outline=border, width=3)
        draw.text((OUT_W // 2, 296), callout, fill=(255, 246, 212), font=fonts["banner"], anchor="mm")

    # Subtle bottom-left channel badge (safely above YouTube/IG title block)
    draw.rounded_rectangle((42, 1510, 272, 1554), radius=16, fill=(14, 18, 24, 165), outline=(255, 255, 255, 70), width=2)
    draw.text((157, 1532), "@CommentCiv", fill=(244, 244, 240, 220), font=fonts["hud_bar"], anchor="mm")


def _draw_captions(draw: ImageDraw.ImageDraw, t_s: float, chunks: list[dict[str, Any]], fonts: dict[str, Any]) -> None:
    """Draws bold, centered, pop-in word-synced captions in the lower-middle safe zone."""
    active_chunk = None
    for ch in chunks:
        if ch["start"] - 0.04 <= t_s <= ch["end"] + 0.08:
            active_chunk = ch
            break
    if active_chunk is None:
        return

    words = active_chunk["words"]
    cy = 1350
    # Slight vertical pop-in ease on chunk entry
    age = max(0.0, t_s - active_chunk["start"])
    if age < 0.09:
        cy += int((1.0 - age / 0.09) * 14)

    font_norm = fonts["cap_norm"]
    font_hi = fonts["cap_hi"]
    space_w = 22.0
    rendered: list[tuple[str, Any, float, bool]] = []
    total_w = 0.0
    for idx, w in enumerate(words):
        txt = str(w["text"]).upper()
        is_active = w["start"] - 0.02 <= t_s <= w["end"] + 0.04
        fnt = font_hi if is_active else font_norm
        ww = float(draw.textlength(txt, font=fnt))
        rendered.append((txt, fnt, ww, is_active))
        total_w += ww + (space_w if idx > 0 else 0.0)

    # Keep safely away from right-side YouTube/IG icon column (max x ~ 910).
    center_x = OUT_W * 0.48
    cursor_x = max(56.0, min(center_x - total_w / 2.0, 920.0 - total_w))
    for txt, fnt, ww, is_active in rendered:
        wy = cy - (5 if is_active else 0)
        # Soft ground shadow
        draw.text((cursor_x + 4, wy + 7), txt, fill=(0, 0, 0, 175), font=fnt, anchor="lm")
        fill_col = (255, 216, 72) if is_active else (255, 255, 255)
        draw.text((cursor_x, wy), txt, fill=fill_col, font=fnt, anchor="lm", stroke_width=8, stroke_fill=(12, 14, 18))
        cursor_x += ww + space_w


def _mix_audio_with_sfx(voice_mp3: Path, total_dur: float, sfx_cues: list[dict[str, Any]], out_wav: Path) -> Path:
    """Mixes `tmp/voice.mp3` with timed procedural SFX WAV cues into a broadcast-clean audio track."""
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise RuntimeError("ffmpeg not found on PATH.")
    valid_cues: list[tuple[Path, int, float]] = []
    for cue in (sfx_cues or [])[:10]:
        fname = os.path.basename(str(cue.get("sfx") or ""))
        if fname not in _ALLOWED_SFX:
            continue
        p = SFX_DIR / fname
        if not p.is_file():
            continue
        delay_ms = max(0, int(round(float(cue.get("t_norm", 0.0)) * total_dur * 1000.0)))
        vol = _clamp(float(cue.get("volume", 0.30)), 0.05, 0.80)
        valid_cues.append((p, delay_ms, vol))

    cmd = [ffmpeg, "-y", "-hide_banner", "-loglevel", "error", "-i", str(voice_mp3)]
    for p, _, _ in valid_cues:
        cmd.extend(["-i", str(p)])

    filters = [f"[0:a]apad=whole_dur={total_dur:.3f},volume=1.12[v0]"]
    mix_labels = ["[v0]"]
    for idx, (_, delay_ms, vol) in enumerate(valid_cues, start=1):
        lbl = f"[s{idx}]"
        filters.append(f"[{idx}:a]aformat=sample_rates=44100:channel_layouts=stereo,volume={vol:.2f},adelay={delay_ms}|{delay_ms}{lbl}")
        mix_labels.append(lbl)

    mix_expr = "".join(mix_labels) + f"amix=inputs={len(mix_labels)}:duration=first:dropout_transition=0:normalize=0,alimiter=limit=0.95[aout]"
    filters.append(mix_expr)

    cmd.extend([
        "-filter_complex", ";".join(filters),
        "-map", "[aout]",
        "-ar", "44100", "-ac", "2",
        "-t", f"{total_dur:.3f}",
        str(out_wav),
    ])
    subprocess.run(cmd, check=True, timeout=60)
    return out_wav


def render_episode(state: dict[str, Any], plan: dict[str, Any], voice_mp3: Path, out_mp4: Path) -> Path:
    t0 = time.time()
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise RuntimeError("ffmpeg not found on PATH.")

    script = str(plan.get("script") or "").strip()
    if not script:
        raise ValueError("episode_plan.json is missing `script`.")

    voice_dur, word_events = generate_voiceover(script, voice_mp3)
    # Add brief breathing tail so the final CTA lands cleanly (keep inside 20–32s).
    total_dur = max(voice_dur + 0.55, 20.5)
    total_frames = int(round(total_dur * FPS))

    # Proportionally rescale camera waypoints from plan duration to exact voiceover duration.
    raw_wps = list(plan.get("waypoints") or [])
    orig_end = max((float(w.get("t_end", 0.0)) for w in raw_wps), default=27.5) or 27.5
    scale_t = total_dur / orig_end
    waypoints = [
        {
            **w,
            "t_start": float(w.get("t_start", 0.0)) * scale_t,
            "t_end": float(w.get("t_end", orig_end)) * scale_t,
        }
        for w in raw_wps
    ]
    chunks = build_caption_chunks(word_events)

    # Mix voiceover + procedural SFX into a clean stereo track first.
    mixed_wav = _safe_path(voice_mp3.parent / "mixed_audio.wav")
    _mix_audio_with_sfx(voice_mp3, total_dur, list(plan.get("sfx_cues") or []), mixed_wav)

    print(f"[RENDER] Baking 2400x2400 golden-hour 2.5D world ({plan.get('era')})...")
    t_bake = time.time()
    world = bake_world_canvas(state)
    vignette = _build_vignette_overlay()
    print(f"[RENDER] World baked in {time.time() - t_bake:.2f}s. Streaming {total_frames} frames ({total_dur:.2f}s @ {FPS}fps)...")

    era = str(plan.get("era") or "Stone Age")
    pal = ERA_PALETTES.get(era) or ERA_PALETTES["Stone Age"]
    fonts = {
        "hud_title": _load_font(31),
        "hud_sub": _load_font(22),
        "hud_bar": _load_font(19),
        "banner": _load_font(26),
        "tag": _load_font(18),
        "pop": _load_font(22),
        "cap_norm": _load_font(62),
        "cap_hi": _load_font(68),
    }

    citizens = list((state.get("citizens") or {}).values())
    districts = list(state.get("districts") or [])
    monuments = list(state.get("monuments") or [])
    new_ids = set(int(x) for x in (plan.get("new_citizen_ids") or []))
    up_ids = set(int(x) for x in (plan.get("upgraded_citizen_ids") or []))
    spot_ids = set(int(x) for x in (plan.get("spotlight_citizen_ids") or []))
    top3_ids = {int(t["id"]): int(t["rank"]) for t in (plan.get("top3") or []) if isinstance(t, dict)}
    gw = plan.get("great_work")
    gw_id = int(gw["citizen_id"]) if isinstance(gw, dict) and gw.get("citizen_id") else -1
    has_disaster = bool(plan.get("disaster"))
    disaster_name = str((plan.get("disaster") or {}).get("name") or "")

    # Pre-build deterministic walking citizen loops (home <-> plaza or workplace).
    walkers: list[dict[str, Any]] = []
    for c in citizens[:120]:
        if c.get("status") == "ruined":
            continue
        cid = int(c["id"])
        hx, hy = float(c["x"]), float(c["y"]) + 16.0
        if districts and cid % 3 == 0:
            dist = districts[cid % len(districts)]
            tx, ty = float(dist["x"]) + ((cid * 29) % 70 - 35), float(dist["y"]) + ((cid * 17) % 44 - 22)
        else:
            ang = (cid * 1.17) % (2.0 * math.pi)
            tx, ty = PLAZA_X + 112.0 * math.cos(ang), PLAZA_Y + 112.0 * math.sin(ang)
        walkers.append({
            "id": cid,
            "name": str(c.get("display_name") or f"C{cid}"),
            "gen": int(c.get("dynasty_gen", 1)),
            "color": JOB_COLORS.get(str(c.get("job") or ""), (242, 186, 56)),
            "hx": hx,
            "hy": hy,
            "tx": tx,
            "ty": ty,
            "speed": 0.14 + (cid % 5) * 0.025,
            "phase": (cid * 0.73) % (2.0 * math.pi),
            "hero": int(c.get("hero_badges", 0)) > 0,
            "rank": top3_ids.get(cid, 0),
        })

    # Pre-build farm windmills & fountains for cheap animated overlays.
    windmills = [
        (float(d["x"]) + 49.0, float(d["y"]) - 50.0)
        for d in districts
        if any(k in str(d.get("tag") or "").upper() for k in ("FARM", "MILL", "HUNT"))
    ]
    fountains = [(float(m["x"]), float(m["y"])) for m in monuments if str(m.get("kind")) == "fountain"]

    # Pre-seed sparkle particles around newly spawned & upgraded plots.
    sparkle_hosts = [c for c in citizens if int(c["id"]) in new_ids or int(c["id"]) in up_ids or int(c["id"]) == gw_id]
    river_glints = [(110 + i * 76, river_center_y(110 + i * 76) + ((i * 31) % 76 - 38), i * 0.6) for i in range(30)]

    safe_out = _safe_path(out_mp4)
    safe_out.parent.mkdir(parents=True, exist_ok=True)
    ff_cmd = [
        ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
        "-f", "rawvideo", "-vcodec", "rawvideo",
        "-pix_fmt", "rgb24", "-s", f"{OUT_W}x{OUT_H}", "-r", str(FPS),
        "-i", "pipe:0",
        "-i", str(mixed_wav),
        "-map", "0:v:0", "-map", "1:a:0",
        "-c:v", "libx264", "-preset", "fast", "-crf", "19",
        "-pix_fmt", "yuv420p", "-r", str(FPS),
        "-movflags", "+faststart",
        "-c:a", "aac", "-b:a", "128k", "-ar", "44100", "-ac", "2",
        "-shortest",
        str(safe_out),
    ]

    proc = subprocess.Popen(
        ff_cmd,
        stdin=subprocess.PIPE,
        stderr=subprocess.PIPE,
        bufsize=OUT_W * OUT_H * 3 * 2,
    )
    assert proc.stdin is not None and proc.stderr is not None

    try:
        for fidx in range(total_frames):
            t_s = fidx / float(FPS)
            cam_x, cam_y, zoom, callout = _sample_camera(t_s, waypoints, total_dur)

            # Subtle dramatic camera micro-shake during the opening disaster beat.
            if has_disaster and t_s < 4.4:
                amp = 10.0 * (1.0 - t_s / 4.4)
                cam_x += amp * math.sin(t_s * 43.0)
                cam_y += amp * math.cos(t_s * 37.0)

            vw = OUT_W / zoom
            vh = OUT_H / zoom
            x0 = _clamp(cam_x - vw * 0.5, 0.0, WORLD_SIZE - vw)
            y0 = _clamp(cam_y - vh * 0.5, 0.0, WORLD_SIZE - vh)
            x1 = x0 + vw
            y1 = y0 + vh

            frame = world.crop((int(x0), int(y0), int(round(x1)), int(round(y1)))).resize(
                (OUT_W, OUT_H), Image.Resampling.BILINEAR,
            )
            sx_scale = OUT_W / vw
            sy_scale = OUT_H / vh

            def to_screen(wx: float, wy: float) -> tuple[float, float]:
                return (wx - x0) * sx_scale, (wy - y0) * sy_scale

            draw = ImageDraw.Draw(frame, "RGBA")

            # 1. Animated river sunlit sparkles.
            for gx, gy, gph in river_glints:
                if x0 - 30 <= gx <= x1 + 30 and y0 - 30 <= gy <= y1 + 30:
                    shimmer = 0.5 + 0.5 * math.sin(t_s * 3.8 + gph)
                    if shimmer > 0.35:
                        sx, sy = to_screen(gx + math.sin(t_s + gph) * 6.0, gy)
                        rw = (10 + 14 * shimmer) * zoom * 0.5
                        draw.ellipse((sx - rw, sy - 2.5, sx + rw, sy + 2.5), fill=(255, 250, 224, int(155 * shimmer)))

            # 2. Central plaza roaring campfire / energy beacon flicker.
            if x0 - 80 <= PLAZA_X <= x1 + 80 and y0 - 80 <= PLAZA_Y <= y1 + 80:
                px, py = to_screen(PLAZA_X, PLAZA_Y)
                flk = 1.0 + 0.18 * math.sin(t_s * 14.0)
                r_glow = 34.0 * zoom * flk
                glow_col = (92, 238, 255, 86) if era == "Space Age" else (255, 166, 48, 92)
                core_col = (210, 252, 255, 235) if era == "Space Age" else (255, 234, 124, 240)
                draw.ellipse((px - r_glow, py - r_glow * 0.72, px + r_glow, py + r_glow * 0.72), fill=glow_col)
                r_in = 13.0 * zoom * flk
                draw.ellipse((px - r_in, py - r_in * 1.15, px + r_in, py + r_in * 0.7), fill=core_col)

            # 3. Animated fountain ripples & spinning farm windmill blades.
            for fx, fy in fountains:
                if x0 - 80 <= fx <= x1 + 80 and y0 - 80 <= fy <= y1 + 80:
                    sx, sy = to_screen(fx, fy - 4)
                    cyc = (t_s * 0.9) % 1.0
                    rr = (10 + cyc * 32) * zoom
                    draw.ellipse((sx - rr, sy - rr * 0.56, sx + rr, sy + rr * 0.56), outline=(218, 250, 255, int(190 * (1.0 - cyc))), width=3)

            for wmx, wmy in windmills:
                if x0 - 120 <= wmx <= x1 + 120 and y0 - 120 <= wmy <= y1 + 120:
                    sx, sy = to_screen(wmx, wmy)
                    blen = 36.0 * zoom
                    for k in range(4):
                        ang = t_s * 1.9 + k * (math.pi * 0.5)
                        ex = sx + blen * math.cos(ang)
                        ey = sy + blen * math.sin(ang)
                        draw.line((sx, sy, ex, ey), fill=(252, 244, 224, 240), width=max(3, int(5 * zoom)))
                    draw.ellipse((sx - 5 * zoom, sy - 5 * zoom, sx + 5 * zoom, sy + 5 * zoom), fill=(116, 62, 34))

            # 4. Glowing blueprint / upgrade pulse rings + rising golden sparkles!
            for c in sparkle_hosts:
                cx_w, cy_w = float(c["x"]), float(c["y"])
                if not (x0 - 140 <= cx_w <= x1 + 140 and y0 - 140 <= cy_w <= y1 + 140):
                    continue
                cid = int(c["id"])
                sx, sy = to_screen(cx_w, cy_w)
                is_up = cid in up_ids or cid == gw_id
                ring_rgb = (255, 214, 64) if is_up else (96, 236, 255)
                cyc = (t_s * 0.85 + cid * 0.21) % 1.0
                rx = (34.0 + cyc * 48.0) * zoom
                ry = rx * 0.58
                draw.ellipse((sx - rx, sy - ry, sx + rx, sy + ry), outline=(*ring_rgb, int(225 * (1.0 - cyc))), width=max(3, int(4 * zoom)))
                # Subtle rising sparkle dots
                for p in range(4):
                    pc = (t_s * 1.15 + cid * 0.37 + p * 0.25) % 1.0
                    px = sx + math.sin(pc * 6.0 + p * 1.8) * 28.0 * zoom
                    py = sy - (18.0 + pc * 76.0) * zoom
                    pr = max(2.5, (5.5 * (1.0 - pc)) * zoom)
                    draw.ellipse((px - pr, py - pr, px + pr, py + pr), fill=(*ring_rgb, int(235 * (1.0 - pc))))
                # Floating badge pop on upgraded buildings when close to camera
                if is_up and zoom > 1.35:
                    lvl = int(c.get("building_level", 1))
                    bob = math.sin(t_s * 4.5 + cid) * 5.0
                    badge = f"LVL {lvl} ▲" if cid in up_ids else "★ HERO"
                    by = sy - (64 + lvl * 18) * zoom + bob
                    draw.text((sx, by), badge, fill=(255, 224, 88), font=fonts["pop"], anchor="mm", stroke_width=4, stroke_fill=(18, 14, 10))

            # 5. Living citizens walking smoothly along paths + floating name tags!
            tag_candidates: list[tuple[float, float, float, str, bool]] = []
            for w in walkers:
                # Smooth back-and-forth ping-pong walk between home and town square/district.
                u = 0.5 - 0.5 * math.cos(t_s * w["speed"] * math.pi + w["phase"])
                wx = w["hx"] + (w["tx"] - w["hx"]) * u
                wy = w["hy"] + (w["ty"] - w["hy"]) * u
                if not (x0 - 40 <= wx <= x1 + 40 and y0 - 40 <= wy <= y1 + 40):
                    continue
                sx, sy = to_screen(wx, wy)
                stride = abs(math.sin(t_s * 9.5 + w["phase"])) * 4.0 * zoom
                s = max(0.7, zoom)
                # Shadow
                draw.ellipse((sx - 7 * s, sy - 2 * s, sx + 7 * s, sy + 5 * s), fill=(12, 16, 12, 115))
                # Body tunic
                draw.rounded_rectangle(
                    (sx - 6 * s, sy - 16 * s - stride, sx + 6 * s, sy - 2 * s - stride),
                    radius=max(2, int(3 * s)), fill=w["color"], outline=(24, 20, 16, 210), width=max(1, int(1.4 * s)),
                )
                # Head
                draw.ellipse(
                    (sx - 5.2 * s, sy - 26 * s - stride, sx + 5.2 * s, sy - 15.5 * s - stride),
                    fill=(248, 214, 178), outline=(28, 22, 16, 210), width=max(1, int(1.2 * s)),
                )
                # Golden crown for Top 3
                if w["rank"] in (1, 2, 3):
                    cr_col = (255, 216, 56) if w["rank"] == 1 else ((220, 228, 238) if w["rank"] == 2 else (228, 152, 82))
                    cy_c = sy - 27 * s - stride
                    draw.polygon(
                        [(sx - 5 * s, cy_c), (sx - 5 * s, cy_c - 6 * s), (sx - 1.5 * s, cy_c - 3 * s),
                         (sx, cy_c - 7.5 * s), (sx + 1.5 * s, cy_c - 3 * s), (sx + 5 * s, cy_c - 6 * s), (sx + 5 * s, cy_c)],
                        fill=cr_col,
                    )
                # Queue crisp name tag for spotlighted or camera-centered citizens.
                if 340 < sy < 1260 and 70 < sx < OUT_W - 70:
                    dist_center = math.hypot(sx - OUT_W * 0.5, sy - OUT_H * 0.44)
                    is_vip = (w["id"] in spot_ids) or (w["rank"] > 0) or w["hero"]
                    if is_vip or (zoom >= 1.35 and dist_center < 420):
                        priority = dist_center - (260.0 if is_vip else 0.0)
                        lbl = f"#{w['id']} {w['name']} • Gen {w['gen']}"
                        tag_candidates.append((priority, sx, sy - 34 * s - stride, lbl, is_vip))

            # Render up to 7 non-overlapping crisp floating name tags per frame.
            tag_candidates.sort(key=lambda item: item[0])
            placed_boxes: list[tuple[float, float, float, float]] = []
            for _, sx, sy, lbl, is_vip in tag_candidates:
                if len(placed_boxes) >= 7:
                    break
                tw = float(draw.textlength(lbl, font=fonts["tag"]))
                bw = tw + 18.0
                bh = 28.0
                bx0 = _clamp(sx - bw * 0.5, 26.0, OUT_W - 26.0 - bw)
                by0 = _clamp(sy - bh, 336.0, 1245.0)
                bx1, by1 = bx0 + bw, by0 + bh
                if any(not (bx1 + 8 < ox0 or bx0 - 8 > ox1 or by1 + 6 < oy0 or by0 - 6 > oy1) for ox0, oy0, ox1, oy1 in placed_boxes):
                    continue
                placed_boxes.append((bx0, by0, bx1, by1))
                border_col = (255, 214, 72, 235) if is_vip else (225, 232, 240, 165)
                draw.rounded_rectangle((bx0, by0, bx1, by1), radius=10, fill=(14, 18, 24, 198), outline=border_col, width=2)
                draw.text(((bx0 + bx1) * 0.5, (by0 + by1) * 0.5), lbl, fill=(255, 248, 224) if is_vip else (240, 244, 248), font=fonts["tag"], anchor="mm")

            # 6. Disaster weather overlay (opening 6s on every 7th day).
            if has_disaster and t_s < 6.5:
                fade = _clamp(1.0 - max(0.0, t_s - 4.0) / 2.5, 0.0, 1.0)
                is_ice = "ice" in disaster_name.lower() or "storm" in disaster_name.lower()
                tint = (140, 204, 255, int(44 * fade)) if is_ice else (255, 86, 42, int(48 * fade))
                draw.rectangle((0, 0, OUT_W, OUT_H), fill=tint)
                streak_col = (224, 246, 255, int(165 * fade)) if is_ice else (255, 196, 86, int(175 * fade))
                for s_i in range(38):
                    sx_l = ((s_i * 197 + int(t_s * 980)) % (OUT_W + 240)) - 120
                    sy_l = ((s_i * 263 + int(t_s * 1450)) % (OUT_H + 240)) - 120
                    draw.line((sx_l, sy_l, sx_l - 38, sy_l + 68), fill=streak_col, width=3)

            # 7. Warm cinematic vignette + HUD + kinetic word-synced captions.
            frame.paste(vignette, (0, 0), vignette)
            draw_ui = ImageDraw.Draw(frame, "RGBA")
            _draw_hud(draw_ui, plan, pal, callout, t_s, fonts)
            _draw_captions(draw_ui, t_s, chunks, fonts)

            proc.stdin.write(frame.tobytes())

            if (fidx + 1) % 150 == 0 or fidx == total_frames - 1:
                elapsed = time.time() - t0
                print(f"[RENDER] Frame {fidx + 1}/{total_frames} ({(fidx + 1) * 100 // total_frames}%) — {elapsed:.1f}s elapsed")

        proc.stdin.close()
        stderr_bytes = proc.stderr.read()
        rc = proc.wait(timeout=120)
        if rc != 0:
            raise RuntimeError(f"ffmpeg exited with code {rc}: {stderr_bytes.decode('utf-8', 'ignore')[:400]}")
    finally:
        if proc.stdin and not proc.stdin.closed:
            try:
                proc.stdin.close()
            except OSError:
                pass
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=10)

    size_mb = safe_out.stat().st_size / (1024 * 1024)
    print(f"[OK] Exported {safe_out} ({size_mb:.2f} MB, {total_dur:.2f}s) in {time.time() - t0:.1f}s total.")
    return safe_out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Render 1080x1920 30FPS Comment Civilization Short.")
    parser.add_argument("--state", default=str(DEFAULT_STATE_PATH), help="Path to world_state.json")
    parser.add_argument("--plan", default=str(DEFAULT_PLAN_PATH), help="Path to episode_plan.json")
    parser.add_argument("--voice", default=str(DEFAULT_VOICE_PATH), help="Path to temporary voice.mp3")
    parser.add_argument("--out", default=str(DEFAULT_OUT_PATH), help="Path to output/short.mp4")
    args = parser.parse_args(argv)

    with _safe_path(Path(args.state)).open("r", encoding="utf-8") as fh:
        state = json.load(fh)
    with _safe_path(Path(args.plan)).open("r", encoding="utf-8") as fh:
        plan = json.load(fh)

    render_episode(state, plan, Path(args.voice), Path(args.out))
    return 0


if __name__ == "__main__":
    sys.exit(main())
