#!/usr/bin/env python3
"""Module 4: Era-Accurate Golden-Hour 2.5D Renderer, Procedural Music & Video Assembler.

Features:
- Strict era-accurate 2.5D sprites for buildings (L1-L4), monuments, plazas, and vote districts
  (Stone Age -> Bronze & Iron -> Medieval & Renaissance -> Industrial & Modern -> Space Age).
- Elastic pop-in build animations (0.2 -> 1.15 -> 1.0 over 0.4s) with expanding golden blueprint
  rings and 8-particle sparkle bursts on newly spawned and upgraded plots.
- Living walking citizens with sin(frame * 0.4) * 2px vertical bobbing and overhead role dots.
- Ambient motion: horizontal river shimmer lines, pulsing radial campfire/torch glow, watering
  hole / fountain ripples, and Medieval+ rotating windmill sails.
- Zero-clipping dynamic screen-space labels measured with `textbbox` (+14px horizontal padding)
  and unified bounding-box collision avoidance across spotlighted citizens, monuments & tags.
- Phrase-aware viral captions aligned to script punctuation (., !, ?, ,), max 2-3 words/chunk,
  bright gold (#FFD54F) active word highlight, thick black outline, and 0.92 -> 1.0 3-frame pop.
- Seamless 35-second procedural era-tailored background music bed (NumPy/wave) mixed at -20 dB
  (`volume=0.10`) with 1s fade-in/fade-out underneath `edge-tts` (+15%, +2Hz) and warm SFX.
- Top-right `@CommentCiv` watermark at 45% opacity below HUD + dynamic vector-icon event toasts.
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
import wave
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image, ImageDraw, ImageFont

ROOT_DIR = Path(__file__).resolve().parent.parent
DEFAULT_STATE_PATH = ROOT_DIR / "state" / "world_state.json"
DEFAULT_PLAN_PATH = ROOT_DIR / "tmp" / "episode_plan.json"
DEFAULT_VOICE_PATH = ROOT_DIR / "tmp" / "voice.mp3"
DEFAULT_OUT_PATH = ROOT_DIR / "output" / "short.mp4"
DEFAULT_SNAPSHOT_DIR = ROOT_DIR / "state" / "snapshots"
DEFAULT_TIMELAPSE_DIR = ROOT_DIR / "state" / "timelapse"
DEFAULT_RECAP_PATH = ROOT_DIR / "output" / "season_recap.mp4"
SFX_DIR = ROOT_DIR / "assets" / "sfx"

WORLD_SIZE = 2400
PLAZA_X = 1200
PLAZA_Y = 1200
CAVE_X = PLAZA_X
CAVE_Y = PLAZA_Y - 125
OUT_W = 1080
OUT_H = 1920
FPS = 30
SPEECH_BUBBLE_SCALE = 1.3

VOICES = ("en-US-AndrewNeural", "en-US-ChristopherNeural", "en-GB-RyanNeural")
TTS_RATE = "+15%"
TTS_PITCH = "+2Hz"

GOLD_HIGHLIGHT = (255, 213, 79)  # #FFD54F
SPRITE_W = 220
SPRITE_H = 240
SPRITE_AX = 110
SPRITE_AY = 166

ERA_PALETTES: dict[str, dict[str, Any]] = {
    "Stone Age": {
        "grass_lo": (82, 116, 54),
        "grass_hi": (146, 170, 80),
        "hill_tint": (166, 150, 90),
        "road": (164, 134, 92),
        "road_edge": (122, 98, 66),
        "plaza_a": (176, 148, 104),
        "plaza_b": (152, 126, 86),
        "water_deep": (36, 102, 120),
        "water_shallow": (78, 158, 164),
        "sand": (210, 182, 126),
        "wall_l": (210, 178, 134),
        "wall_r": (158, 126, 88),
        "roof_l": (196, 142, 68),
        "roof_r": (146, 98, 42),
        "roof_hi": (214, 166, 86),
        "tree_a": (44, 88, 40),
        "tree_b": (72, 122, 50),
        "tree_hi": (118, 156, 66),
        "accent": (255, 213, 79),
        "sun_tint": (255, 212, 132),
        "grid_alpha": 14,
        "window": (255, 198, 92),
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
        "wall_l": (234, 206, 162),
        "wall_r": (184, 152, 110),
        "roof_l": (196, 104, 62),
        "roof_r": (146, 68, 38),
        "roof_hi": (218, 158, 72),
        "tree_a": (44, 88, 44),
        "tree_b": (68, 118, 54),
        "tree_hi": (116, 152, 72),
        "accent": (255, 213, 79),
        "sun_tint": (255, 206, 122),
        "grid_alpha": 20,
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
        "accent": (255, 213, 79),
        "sun_tint": (255, 216, 140),
        "grid_alpha": 22,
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
        "roof_hi": (128, 182, 212),
        "tree_a": (42, 78, 46),
        "tree_b": (66, 106, 56),
        "tree_hi": (108, 138, 74),
        "accent": (255, 213, 79),
        "sun_tint": (255, 198, 128),
        "grid_alpha": 24,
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
        "grid_alpha": 30,
        "window": (132, 244, 255),
    },
}

_ERA_CANONICAL_MAP: dict[str, str] = {
    "Cave Era": "Stone Age",
    "Stone Age": "Stone Age",
    "Bronze Age": "Bronze & Iron Age",
    "Classical Age": "Bronze & Iron Age",
    "Bronze & Iron Age": "Bronze & Iron Age",
    "Medieval Age": "Medieval & Renaissance",
    "Medieval & Renaissance": "Medieval & Renaissance",
    "Industrial Age": "Industrial & Modern",
    "Modern Age": "Industrial & Modern",
    "Industrial & Modern": "Industrial & Modern",
    "Space Age": "Space Age",
}

BIOME_OVERRIDES: dict[str, dict[str, Any]] = {
    "Earth": {},
    "Mars Colony": {
        "grass_lo": (132, 56, 36),
        "grass_hi": (188, 86, 52),
        "hill_tint": (164, 72, 44),
        "road": (146, 82, 56),
        "road_edge": (102, 52, 34),
        "plaza_a": (176, 108, 76),
        "plaza_b": (138, 76, 52),
        "water_deep": (76, 40, 30),
        "water_shallow": (118, 62, 42),
        "sand": (208, 122, 78),
        "tree_a": (44, 102, 58),
        "tree_b": (68, 138, 72),
        "tree_hi": (116, 182, 96),
        "accent": (96, 232, 255),
        "sun_tint": (255, 188, 136),
    },
    "Ocean World": {
        "grass_lo": (18, 96, 126),
        "grass_hi": (38, 154, 178),
        "hill_tint": (54, 174, 194),
        "road": (156, 114, 70),
        "road_edge": (98, 68, 40),
        "plaza_a": (184, 142, 92),
        "plaza_b": (142, 106, 66),
        "water_deep": (12, 68, 106),
        "water_shallow": (48, 184, 204),
        "sand": (222, 210, 164),
        "accent": (96, 240, 232),
        "sun_tint": (204, 246, 255),
    },
    "Frostpunk Ice Age": {
        "grass_lo": (176, 196, 214),
        "grass_hi": (224, 236, 246),
        "hill_tint": (146, 168, 192),
        "road": (114, 124, 136),
        "road_edge": (76, 86, 100),
        "plaza_a": (132, 122, 112),
        "plaza_b": (96, 96, 104),
        "water_deep": (44, 92, 132),
        "water_shallow": (136, 196, 224),
        "sand": (204, 220, 236),
        "tree_a": (40, 72, 78),
        "tree_b": (76, 116, 122),
        "tree_hi": (226, 240, 250),
        "accent": (255, 158, 56),
        "sun_tint": (196, 226, 255),
    },
    "Sky Islands": {
        "grass_lo": (126, 184, 234),
        "grass_hi": (184, 220, 248),
        "hill_tint": (236, 246, 255),
        "road": (226, 216, 192),
        "road_edge": (166, 156, 136),
        "plaza_a": (238, 230, 212),
        "plaza_b": (202, 194, 176),
        "water_deep": (96, 168, 226),
        "water_shallow": (172, 220, 252),
        "sand": (242, 248, 255),
        "accent": (255, 218, 98),
        "sun_tint": (255, 246, 210),
    },
}


def _canonical_era(era: str) -> str:
    """Maps 7-era names (`Cave Era`, `Bronze Age`, `Classical Age`, etc.) to sprite/music families."""
    return _ERA_CANONICAL_MAP.get(str(era or "").strip(), "Stone Age")


def _lerp_rgb(a: tuple[int, int, int], b: tuple[int, int, int], t: float) -> tuple[int, int, int]:
    u = max(0.0, min(1.0, float(t)))
    return (
        int(round(a[0] + (b[0] - a[0]) * u)),
        int(round(a[1] + (b[1] - a[1]) * u)),
        int(round(a[2] + (b[2] - a[2]) * u)),
    )


def _resolve_world_palette(era: str, season_name: str = "Earth", era_index: int = 0) -> dict[str, Any]:
    """Builds a fresh palette combining the 7-era look with the active seasonal biome."""
    raw_era = str(era or "Cave Era").strip()
    c_era = _canonical_era(raw_era)
    pal = dict(ERA_PALETTES.get(c_era) or ERA_PALETTES["Stone Age"])

    # Subtle visual distinction for Classical Age (brighter marble) & Modern Age (sleek steel/glass).
    if raw_era == "Classical Age":
        pal["wall_l"] = (244, 238, 224)
        pal["wall_r"] = (198, 192, 178)
        pal["roof_l"] = (188, 92, 58)
        pal["road"] = (218, 210, 192)
    elif raw_era == "Modern Age":
        pal["wall_l"] = (182, 206, 224)
        pal["wall_r"] = (122, 146, 172)
        pal["roof_l"] = (72, 92, 118)
        pal["roof_hi"] = (138, 214, 242)

    overrides = BIOME_OVERRIDES.get(str(season_name or "Earth"), {})
    if overrides:
        pal.update(overrides)

    # Gradual green terraforming across Mars Colony (era_index 0..6).
    if season_name == "Mars Colony" and era_index > 0:
        terra = max(0.0, min(1.0, float(era_index) / 6.0)) * 0.62
        pal["grass_lo"] = _lerp_rgb(pal["grass_lo"], (76, 126, 62), terra)
        pal["grass_hi"] = _lerp_rgb(pal["grass_hi"], (126, 172, 82), terra)
        pal["water_deep"] = _lerp_rgb(pal["water_deep"], (34, 108, 148), min(1.0, terra * 1.3))
        pal["water_shallow"] = _lerp_rgb(pal["water_shallow"], (74, 176, 198), min(1.0, terra * 1.3))

    return pal

JOB_COLORS: dict[str, tuple[int, int, int]] = {
    "Forager": (76, 214, 114),
    "Farmer": (255, 204, 64),
    "Builder": (238, 126, 62),
    "Guard": (236, 72, 78),
    "Scholar": (84, 156, 255),
    "Engineer": (68, 228, 246),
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
_CLAUSE_PUNCT_RE = re.compile(r"[.!?,;:—–]+$")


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
                return ImageFont.truetype(path, max(8, int(size)))
            except OSError:
                continue
    return ImageFont.load_default()


def _ascii_safe_ui(text: str) -> str:
    """Strips non-BMP emojis that render as tofu boxes in DejaVuSans while keeping bullets/arrows."""
    return "".join(ch for ch in str(text or "") if ord(ch) <= 0x2BFF).strip()


def river_center_y(x: float) -> float:
    return 1965.0 - 0.095 * (x - PLAZA_X) + 88.0 * math.sin(x / 340.0)


def _clamp(v: float, lo: float, hi: float) -> float:
    return lo if v < lo else (hi if v > hi else v)


def _ease_in_out_cubic(t: float) -> float:
    u = _clamp(t, 0.0, 1.0)
    return 4.0 * u * u * u if u < 0.5 else 1.0 - ((-2.0 * u + 2.0) ** 3) / 2.0


def pop_in_scale(elapsed_s: float, duration_s: float = 0.40) -> float:
    """Elastic pop-in build curve: 0.20 -> 1.15 -> 1.00 over `duration_s` (0.4s)."""
    if elapsed_s <= 0.0:
        return 0.20
    if elapsed_s >= duration_s:
        return 1.00
    u = elapsed_s / duration_s
    if u < 0.60:
        p = u / 0.60
        e = 1.0 - (1.0 - p) ** 3
        return 0.20 + (1.15 - 0.20) * e
    p = (u - 0.60) / 0.40
    e = _ease_in_out_cubic(p)
    return 1.15 + (1.00 - 1.15) * e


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


# ---------------------------------------------------------------------------
# Voiceover & Phrase-Aware Caption Alignment
# ---------------------------------------------------------------------------
async def _synthesize_edge_tts(script: str, voice: str, out_mp3: Path) -> list[dict[str, Any]]:
    import edge_tts

    try:
        comm = edge_tts.Communicate(script, voice=voice, rate=TTS_RATE, pitch=TTS_PITCH, boundary="WordBoundary")
    except TypeError:
        try:
            comm = edge_tts.Communicate(script, voice=voice, rate=TTS_RATE, pitch=TTS_PITCH)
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
                        "end": max(start_s + 0.07, start_s + dur_s),
                    })
    return word_events


def _fallback_word_timings(script: str, duration_s: float) -> list[dict[str, Any]]:
    tokens = [w.strip() for w in script.split() if w.strip()]
    if not tokens:
        return []
    weights = []
    for tok in tokens:
        w = max(2.0, float(len(re.sub(r"[^A-Za-z0-9]", "", tok)))) + 1.6
        if tok.endswith((".", "!", "?")):
            w += 3.0
        elif tok.endswith((",", ":", ";", "—", "–")):
            w += 1.6
        weights.append(w)
    total_w = sum(weights)
    usable = max(1.0, duration_s - 0.12)
    cursor = 0.05
    out: list[dict[str, Any]] = []
    for tok, wt in zip(tokens, weights):
        seg = usable * (wt / total_w)
        out.append({"text": tok, "start": cursor, "end": cursor + max(0.07, seg * 0.96)})
        cursor += seg
    return out


def generate_voiceover(script: str, out_mp3: Path) -> tuple[float, list[dict[str, Any]]]:
    """Generates `tmp/voice.mp3` via `edge-tts` (+15% rate, +2Hz pitch) with voice fallback."""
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
                    print(f"[TTS] Generated {safe_mp3.name} ({dur:.2f}s, {len(events)} word timings, voice={voice}, rate={TTS_RATE}, pitch={TTS_PITCH}).")
                    return dur, events
            except Exception as exc:
                last_err = exc
                print(f"[WARN] edge-tts ({voice}, try {attempt}) failed: {str(exc)[:140]}")
                time.sleep(1.5)
    raise RuntimeError(f"Failed to synthesize voiceover via edge-tts: {last_err}")


def _norm_tok(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", str(s or "").lower())


def attach_script_punctuation(word_events: list[dict[str, Any]], raw_script: str = "") -> list[dict[str, Any]]:
    """Marks `break_after` on word events using punctuation from `raw_script` (since edge-tts strips it)."""
    enriched = [dict(ev, break_after=bool(_CLAUSE_PUNCT_RE.search(str(ev.get("text") or "").strip()))) for ev in word_events]
    if not raw_script or not enriched:
        return enriched

    # Expand em-dashes surrounded by words into trailing pause markers so phrases always split cleanly.
    prepared = re.sub(r"(\w)[—–]+(\w)", r"\1, \2", raw_script)
    script_tokens: list[tuple[str, bool]] = []
    for raw_tok in prepared.split():
        has_break = bool(_CLAUSE_PUNCT_RE.search(raw_tok))
        clean = _norm_tok(raw_tok)
        if clean:
            script_tokens.append((clean, has_break))

    si = 0
    n_s = len(script_tokens)
    for ev in enriched:
        wn = _norm_tok(ev.get("text", ""))
        if not wn:
            continue
        # Search small lookahead window in raw_script tokens (handles split numbers/contractions like "9,300" or "Rahul's").
        matched = -1
        for look in range(si, min(n_s, si + 4)):
            st_word, st_brk = script_tokens[look]
            if st_word == wn or (len(wn) >= 2 and st_word.endswith(wn)):
                matched = look
                if st_brk:
                    ev["break_after"] = True
                break
        if matched >= 0:
            si = matched + 1
        elif si < n_s and script_tokens[si][0].startswith(wn):
            # Partial first half of a hyphenated/comma-number token (e.g. "9" of "9,300") — don't break mid-token.
            pass
    return enriched


def _merge_spoken_initialisms(events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Merges TTS-spaced initialisms (`O` + `G` -> `OG`, `A` + `I` -> `AI`) for crisp burned-in captions."""
    out: list[dict[str, Any]] = []
    i = 0
    n = len(events)
    while i < n:
        cur = events[i]
        t0 = str(cur.get("text") or "").strip()
        if i + 1 < n and not cur.get("break_after"):
            nxt = events[i + 1]
            t1 = str(nxt.get("text") or "").strip()
            t1_core = _CLAUSE_PUNCT_RE.sub("", t1)
            t1_punct = t1[len(t1_core):]
            pair = (t0.upper(), t1_core.upper())
            if pair in (("O", "G"), ("A", "I")):
                merged = dict(cur)
                merged["text"] = f"{pair[0]}{pair[1]}{t1_punct}"
                merged["end"] = float(nxt.get("end", cur.get("end", 0.0)))
                merged["break_after"] = bool(nxt.get("break_after", False))
                out.append(merged)
                i += 2
                continue
        out.append(cur)
        i += 1
    return out


def build_caption_chunks(
    word_events: list[dict[str, Any]],
    raw_script: str = "",
    max_words: int = 3,
    max_chars: int = 19,
) -> list[dict[str, Any]]:
    """Splits strictly at punctuation boundaries (., !, ?, ,) first, then groups into 2–3 word chunks."""
    enriched = _merge_spoken_initialisms(attach_script_punctuation(word_events, raw_script=raw_script))

    # 1. Partition into isolated phrase segments — never cross a punctuation boundary!
    phrases: list[list[dict[str, Any]]] = []
    cur_phrase: list[dict[str, Any]] = []
    for ev in enriched:
        txt = str(ev.get("text") or "").strip()
        if not txt:
            continue
        cur_phrase.append(ev)
        if ev.get("break_after"):
            phrases.append(cur_phrase)
            cur_phrase = []
    if cur_phrase:
        phrases.append(cur_phrase)

    # 2. Split each phrase into balanced 2–3 word chunks (avoids 3+1 orphans when length is 4).
    chunks: list[dict[str, Any]] = []
    for phrase in phrases:
        n = len(phrase)
        idx = 0
        while idx < n:
            rem = n - idx
            take = min(max_words, rem)
            if rem == 4 and max_words >= 3:
                take = 2
            # Shrink if characters would overflow the caption safe width.
            while take > 1:
                piece = " ".join(str(w["text"]).strip() for w in phrase[idx:idx + take])
                if len(piece) <= max_chars:
                    break
                take -= 1
            seg = phrase[idx:idx + take]
            chunks.append({
                "start": float(seg[0]["start"]),
                "end": float(seg[-1]["end"]),
                "words": seg,
                "phrase_end": (idx + take >= n),
            })
            idx += take

    # Smooth only tiny intra-phrase gaps so words flow; keep brief crisp break between sentences.
    for i in range(len(chunks) - 1):
        gap = chunks[i + 1]["start"] - chunks[i]["end"]
        max_fill = 0.06 if chunks[i].get("phrase_end") else 0.28
        if 0.0 < gap < max_fill:
            chunks[i]["end"] = chunks[i + 1]["start"]
    return chunks


# ---------------------------------------------------------------------------
# Procedural Seamless 35-Second Era Background Music Bed (NumPy + wave)
# ---------------------------------------------------------------------------
def _smooth_lowpass_np(x: np.ndarray, kernel_size: int) -> np.ndarray:
    if kernel_size <= 1:
        return x
    k = np.hanning(kernel_size + 2)[1:-1].astype(np.float32)
    k /= np.sum(k)
    return np.convolve(x, k, mode="same").astype(np.float32)


def generate_era_music_bed(era: str, out_wav: Path, duration_s: float = 35.0, sample_rate: int = 44100) -> Path:
    """Synthesizes a seamless 35-second warm, rhythmic era-tailored background loop in <0.25s."""
    era = _canonical_era(era)
    safe_wav = _safe_path(out_wav)
    safe_wav.parent.mkdir(parents=True, exist_ok=True)
    n_samples = int(round(duration_s * sample_rate))
    t = np.arange(n_samples, dtype=np.float32) / float(sample_rate)
    mix = np.zeros(n_samples, dtype=np.float32)
    rng = np.random.default_rng(104729)

    def add_tone(start_s: float, dur_s: float, freq: float, amp: float, decay: float, overtone: float = 0.22, attack: float = 0.012) -> None:
        si = int(round(start_s * sample_rate))
        ln = int(round(dur_s * sample_rate))
        if ln <= 0 or si >= n_samples:
            return
        ei = min(n_samples, si + ln)
        lt = np.arange(ei - si, dtype=np.float32) / float(sample_rate)
        env = np.minimum(1.0, lt / max(0.002, attack)) * np.exp(-lt * decay)
        sig = (1.0 - overtone) * np.sin(2.0 * np.pi * freq * lt) + overtone * np.sin(4.0 * np.pi * freq * lt)
        mix[si:ei] += (sig * env * amp).astype(np.float32)

    def add_drum(start_s: float, f_hi: float, f_lo: float, dur_s: float, amp: float) -> None:
        si = int(round(start_s * sample_rate))
        ln = int(round(dur_s * sample_rate))
        if ln <= 0 or si >= n_samples:
            return
        ei = min(n_samples, si + ln)
        lt = np.arange(ei - si, dtype=np.float32) / float(sample_rate)
        freq = f_lo + (f_hi - f_lo) * np.exp(-lt * 22.0)
        phase = 2.0 * np.pi * np.cumsum(freq) / float(sample_rate)
        env = np.minimum(1.0, lt / 0.006) * np.exp(-lt * 11.5)
        mix[si:ei] += (np.sin(phase) * env * amp).astype(np.float32)

    if era == "Stone Age":
        # Soft low tribal hand-drum pulse + gentle D-minor pentatonic wooden marimba pluck + warm drone.
        bpm = 96.0
        beat = 60.0 / bpm
        mix += 0.14 * np.sin(2.0 * np.pi * 73.42 * t) * (0.82 + 0.18 * np.sin(2.0 * np.pi * t / (beat * 8.0)))
        mix += 0.06 * np.sin(2.0 * np.pi * 110.0 * t)
        penta = [146.83, 174.61, 196.00, 220.00, 261.63, 293.66, 349.23]
        pattern = [0, 2, 3, 2, 5, 3, 4, 2, 0, 3, 4, 5, 6, 4, 3, 1]
        total_beats = int(duration_s / beat)
        for b in range(total_beats):
            bt = b * beat
            step = b % 4
            if step == 0:
                add_drum(bt, 98.0, 52.0, 0.28, 0.44)
            elif step == 2:
                add_drum(bt, 118.0, 62.0, 0.22, 0.28)
            if step in (1, 3):
                add_drum(bt + beat * 0.5, 146.0, 78.0, 0.16, 0.16)
            # Gentle wooden marimba plucks on musical pulses
            note_f = penta[pattern[b % len(pattern)]]
            add_tone(bt, 0.48, note_f, 0.22, decay=6.8, overtone=0.14, attack=0.008)
            if b % 2 == 0:
                add_tone(bt + beat * 0.5, 0.36, penta[pattern[(b + 3) % len(pattern)]] * 2.0, 0.09, decay=9.5, overtone=0.08)
        # Soft brushed gourd shaker
        shaker = _smooth_lowpass_np(rng.uniform(-1.0, 1.0, n_samples).astype(np.float32), 25)
        sh_env = np.maximum(0.0, np.sin(np.pi * t / (beat * 0.5))) ** 8
        mix += shaker * sh_env * 0.07
        mix = _smooth_lowpass_np(mix, 13)
    elif era == "Bronze & Iron Age":
        # Warm desert lyre/harp pluck + steady frame drum + A-E fifth drone.
        beat = 60.0 / 100.0
        mix += 0.13 * np.sin(2.0 * np.pi * 110.0 * t) + 0.08 * np.sin(2.0 * np.pi * 164.81 * t)
        scale = [220.0, 246.94, 261.63, 293.66, 329.63, 369.99, 440.0]
        pat = [0, 4, 2, 4, 5, 4, 3, 1, 0, 2, 4, 6, 4, 3, 2, 0]
        for b in range(int(duration_s / beat)):
            bt = b * beat
            if b % 4 == 0:
                add_drum(bt, 106.0, 56.0, 0.26, 0.36)
            elif b % 4 in (2, 3):
                add_drum(bt, 148.0, 76.0, 0.18, 0.20)
            add_tone(bt, 0.65, scale[pat[b % len(pat)]], 0.22, decay=4.6, overtone=0.26)
        mix = _smooth_lowpass_np(mix, 11)
    elif era == "Medieval & Renaissance":
        # Warm mellow string pad chords (G - Em - C - D) + gentle lute arpeggio.
        chords = [
            (196.00, 246.94, 293.66, 392.00),
            (164.81, 196.00, 246.94, 329.63),
            (130.81, 196.00, 261.63, 329.63),
            (146.83, 220.00, 293.66, 369.99),
        ]
        bar_s = 2.5
        for bar in range(int(math.ceil(duration_s / bar_s))):
            ch = chords[bar % len(chords)]
            bs = bar * bar_s
            for f in ch[:3]:
                add_tone(bs, bar_s + 0.25, f, 0.14, decay=0.65, overtone=0.18, attack=0.22)
            for k in range(4):
                add_tone(bs + k * (bar_s / 4.0), 0.72, ch[k % 4] * 1.0, 0.15, decay=4.2, overtone=0.24, attack=0.01)
        mix = _smooth_lowpass_np(mix, 15)
    elif era == "Industrial & Modern":
        # Warm rhythmic cello ostinato + hopeful major-7th Rhodes swells.
        beat = 60.0 / 108.0
        chords = [(130.81, 196.00, 246.94, 329.63), (110.00, 164.81, 220.00, 261.63), (174.61, 220.00, 261.63, 329.63), (196.00, 246.94, 293.66, 392.00)]
        for b in range(int(duration_s / beat)):
            bt = b * beat
            ch = chords[(b // 4) % len(chords)]
            if b % 4 == 0:
                add_drum(bt, 88.0, 44.0, 0.22, 0.34)
                for f in ch:
                    add_tone(bt, beat * 4.1, f, 0.11, decay=0.95, overtone=0.12, attack=0.08)
            add_tone(bt, 0.36, ch[0], 0.18, decay=5.8, overtone=0.20)
        mix = _smooth_lowpass_np(mix, 11)
    else:
        # Space Age: lush atmospheric warm synth pad + shimmering arpeggiated bell pulse.
        beat = 60.0 / 104.0
        chords = [(110.0, 164.81, 246.94, 329.63), (87.31, 130.81, 196.00, 261.63), (130.81, 196.00, 293.66, 392.00), (98.00, 146.83, 220.00, 293.66)]
        for b in range(int(duration_s / beat)):
            bt = b * beat
            ch = chords[(b // 4) % len(chords)]
            if b % 4 == 0:
                for f in ch[:3]:
                    add_tone(bt, beat * 4.2, f, 0.13, decay=0.55, overtone=0.16, attack=0.28)
            add_tone(bt, 0.42, ch[b % 4] * 2.0, 0.11, decay=5.2, overtone=0.10, attack=0.015)
            add_drum(bt, 68.0, 38.0, 0.20, 0.18 if b % 2 == 0 else 0.08)
        mix = _smooth_lowpass_np(mix, 9)

    # Seamless loop edge crossfade (0.5s).
    xf = min(int(0.5 * sample_rate), n_samples // 10)
    ramp = np.linspace(0.0, 1.0, xf, dtype=np.float32)
    mix[:xf] = mix[:xf] * ramp + mix[-xf:] * (1.0 - ramp)

    peak = float(np.max(np.abs(mix))) or 1.0
    pcm = np.clip(mix * (0.82 / peak) * 32767.0, -32767.0, 32767.0).astype("<i2")
    with wave.open(str(safe_wav), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(pcm.tobytes())
    return safe_wav


# ---------------------------------------------------------------------------
# Strict Era-Accurate 2.5D Isometric Sprites & World Baking
# ---------------------------------------------------------------------------
def _smooth_noise_2d(size: int, grid: int, seed: int) -> np.ndarray:
    rng = np.random.default_rng(seed)
    coarse = rng.random((grid, grid), dtype=np.float32)
    img = Image.fromarray((coarse * 255.0).astype(np.uint8), mode="L")
    up = img.resize((size, size), Image.Resampling.BICUBIC)
    return np.asarray(up, dtype=np.float32) / 255.0


def _build_terrain_base(pal: dict[str, Any], seed: int) -> Image.Image:
    n1 = _smooth_noise_2d(WORLD_SIZE, 10, seed)
    n2 = _smooth_noise_2d(WORLD_SIZE, 28, seed + 17)
    n3 = _smooth_noise_2d(WORLD_SIZE, 72, seed + 53)
    n4 = _smooth_noise_2d(WORLD_SIZE, 200, seed + 101)
    elev = 0.56 * n1 + 0.28 * n2 + 0.11 * n3 + 0.05 * n4

    dx = np.roll(elev, -3, axis=1) - np.roll(elev, 3, axis=1)
    dy = np.roll(elev, -3, axis=0) - np.roll(elev, 3, axis=0)
    shade = np.clip(1.0 - (dx + dy) * 3.1, 0.78, 1.20)

    g_lo = np.array(pal["grass_lo"], dtype=np.float32)
    g_hi = np.array(pal["grass_hi"], dtype=np.float32)
    h_tint = np.array(pal["hill_tint"], dtype=np.float32)

    t = np.clip((elev - 0.18) / 0.68, 0.0, 1.0)[..., None]
    rgb = g_lo * (1.0 - t) + g_hi * t
    hill_w = np.clip((elev - 0.60) / 0.28, 0.0, 1.0)[..., None] * 0.44
    rgb = rgb * (1.0 - hill_w) + h_tint * hill_w
    # Subtle painterly grass grain variation breaks up flat digital smoothness
    grain = ((n4 - 0.5) * 14.0)[..., None]
    rgb = rgb * shade[..., None] + grain

    yy, xx = np.indices((WORLD_SIZE, WORLD_SIZE), dtype=np.int32)
    iso_a = (xx + 2 * yy) % 128
    iso_b = (xx - 2 * yy) % 128
    grid_mask = (iso_a < 2) | (iso_b < 2)
    # Keep tactical grid whisper-soft so terrain reads like a lush illustrated storybook map
    ga = (float(pal["grid_alpha"]) / 255.0) * 0.36
    rgb[grid_mask] = rgb[grid_mask] * (1.0 - ga) + np.array([255.0, 248, 224.0], dtype=np.float32) * ga

    xs = np.arange(WORLD_SIZE, dtype=np.float32)
    rcy = 1965.0 - 0.095 * (xs - PLAZA_X) + 88.0 * np.sin(xs / 340.0)
    dist_r = np.abs(yy.astype(np.float32) - rcy[None, :])
    width_var = 96.0 + 18.0 * np.sin(xs / 210.0 + 1.1)
    dist_norm = dist_r / width_var[None, :]

    sand_mask = (dist_norm >= 0.92) & (dist_norm < 1.34)
    sand_col = np.array(pal["sand"], dtype=np.float32)
    sand_blend = np.clip((1.34 - dist_norm) / 0.42, 0.0, 1.0)[..., None]
    # Darker wet-sand rim right along the water's edge
    wet_factor = np.where((dist_norm < 1.06)[..., None], 0.80, 1.0)
    rgb = np.where(sand_mask[..., None], rgb * (1.0 - sand_blend * 0.88) + (sand_col * wet_factor) * (sand_blend * 0.88), rgb)

    water_mask = dist_norm < 0.98
    w_depth = np.clip(1.0 - dist_norm, 0.0, 1.0)[..., None]
    w_deep = np.array(pal["water_deep"], dtype=np.float32)
    w_shal = np.array(pal["water_shallow"], dtype=np.float32)
    w_col = w_shal * (1.0 - w_depth * 0.80) + w_deep * (w_depth * 0.80)
    ripple = (np.sin(xx * 0.045 + yy * 0.16 + n2 * 5.0) * 0.5 + 0.5)
    caustic = (np.sin(xx * 0.09 - yy * 0.12 + n3 * 6.0) * 0.5 + 0.5) ** 3
    foam = ((dist_norm > 0.86) & (dist_norm < 0.97)).astype(np.float32) * (0.36 + 0.24 * n3)
    w_col += (ripple[..., None] * 14.0) + (caustic[..., None] * 16.0) + foam[..., None] * np.array([224.0, 246.0, 250.0], dtype=np.float32)
    rgb = np.where(water_mask[..., None], w_col, rgb)

    sun_g = np.clip(1.0 - (xx + yy) / (WORLD_SIZE * 1.90), 0.0, 1.0)[..., None] * 0.14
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
            fill=(18, 22, 16, 72),
        )
    draw.polygon([(cx - hw, cy), (cx, cy + hd), (cx, cy + hd - height), (cx - hw, cy - height)], fill=col_left, outline=outline)
    draw.polygon([(cx, cy + hd), (cx + hw, cy), (cx + hw, cy - height), (cx, cy + hd - height)], fill=col_right, outline=outline)
    draw.polygon([(cx, cy - hd - height), (cx + hw, cy - height), (cx, cy + hd - height), (cx - hw, cy - height)], fill=col_top, outline=outline)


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


def _draw_tree(
    draw: ImageDraw.ImageDraw,
    x: float,
    y: float,
    scale: float,
    pal: dict[str, Any],
    variant: int,
    is_frosted: bool = False,
) -> None:
    r = 16 * scale
    ow = max(1, int(round(1.8 * min(1.5, scale))))
    tree_out = (24, 34, 22, 195)
    # Soft grounded ambient shadow ellipse + cast directional shadow
    draw.ellipse((x - r * 0.65, y - r * 0.25, x + r * 0.72, y + r * 0.36), fill=(14, 22, 14, 78))
    draw.ellipse((x - r * 0.15, y - r * 0.22, x + r * 2.15, y + r * 0.86), fill=(18, 28, 16, 56))
    # Flared trunk with sunlit left bark & shaded right bark
    draw.polygon(
        [(x - 4.4 * scale, y + 3.0 * scale), (x + 4.4 * scale, y + 3.0 * scale), (x + 3.0 * scale, y - 11.0 * scale), (x - 3.0 * scale, y - 11.0 * scale)],
        fill=(96, 62, 38), outline=(42, 28, 18, 210), width=max(1, ow - 1),
    )
    draw.polygon(
        [(x, y + 3.0 * scale), (x + 4.4 * scale, y + 3.0 * scale), (x + 3.0 * scale, y - 11.0 * scale), (x, y - 11.0 * scale)],
        fill=(68, 44, 26),
    )
    if variant % 2 == 0:
        for ty, tw, th, col in ((-8, 1.18, 1.38, pal["tree_a"]), (-18, 0.94, 1.28, pal["tree_b"]), (-27, 0.68, 1.14, pal["tree_hi"])):
            by = y + ty * scale
            draw.polygon([(x - r * tw, by), (x + r * tw, by), (x, by - r * th)], fill=col, outline=tree_out, width=ow)
            # Subtle shaded right slope for crisp 2.5D volume
            draw.polygon([(x, by), (x + r * tw * 0.94, by), (x, by - r * th * 0.94)], fill=(12, 24, 14, 42))
            if is_frosted:
                draw.polygon(
                    [(x - r * tw * 0.56, by - r * th * 0.44), (x + r * tw * 0.56, by - r * th * 0.44), (x, by - r * th)],
                    fill=(242, 250, 255, 224),
                )
    else:
        # Multi-lobed fluffy deciduous canopy with crisp outline & sunlit rim highlight
        draw.ellipse((x - r * 1.10, y - r * 1.98, x + r * 1.10, y - r * 0.14), fill=pal["tree_a"], outline=tree_out, width=ow)
        draw.ellipse((x - r * 1.18, y - r * 1.56, x - r * 0.12, y - r * 0.36), fill=pal["tree_a"], outline=tree_out, width=max(1, ow - 1))
        draw.ellipse((x + r * 0.10, y - r * 1.58, x + r * 1.16, y - r * 0.34), fill=pal["tree_a"], outline=tree_out, width=max(1, ow - 1))
        draw.ellipse((x - r * 1.00, y - r * 2.10, x + r * 0.94, y - r * 0.32), fill=pal["tree_a"])
        draw.ellipse((x - r * 0.96, y - r * 2.28, x + r * 0.72, y - r * 0.58), fill=pal["tree_b"])
        draw.ellipse((x - r * 0.74, y - r * 2.18, x + r * 0.24, y - r * 1.18), fill=pal["tree_hi"])
        # Warm golden-green leaf crown highlight dots
        draw.ellipse((x - r * 0.54, y - r * 2.02, x - r * 0.08, y - r * 1.60), fill=(255, 252, 206, 46))
        if is_frosted:
            draw.ellipse((x - r * 0.88, y - r * 2.24, x + r * 0.74, y - r * 1.26), fill=(240, 249, 255, 220))
            draw.ellipse((x - r * 0.58, y - r * 2.28, x + r * 0.26, y - r * 1.62), fill=(250, 254, 255, 234))


def _draw_roads_and_plaza(draw: ImageDraw.ImageDraw, pal: dict[str, Any], era: str) -> None:
    era = _canonical_era(era)
    road = pal["road"]
    edge = pal["road_edge"]
    draw.rectangle((PLAZA_X - 48, 120, PLAZA_X + 48, WORLD_SIZE - 120), fill=edge)
    draw.rectangle((PLAZA_X - 40, 120, PLAZA_X + 40, WORLD_SIZE - 120), fill=road)
    draw.rectangle((120, PLAZA_Y - 48, WORLD_SIZE - 120, PLAZA_Y + 48), fill=edge)
    draw.rectangle((120, PLAZA_Y - 40, WORLD_SIZE - 120, PLAZA_Y + 40), fill=road)

    draw.ellipse((PLAZA_X - 246, PLAZA_Y - 246, PLAZA_X + 246, PLAZA_Y + 246), fill=edge)
    draw.ellipse((PLAZA_X - 234, PLAZA_Y - 234, PLAZA_X + 234, PLAZA_Y + 234), fill=pal["plaza_b"])
    draw.ellipse((PLAZA_X - 144, PLAZA_Y - 144, PLAZA_X + 144, PLAZA_Y + 144), fill=pal["plaza_a"])

    if era == "Stone Age":
        # Natural earthen tribal circle lined with river stones + split logs around the central bonfire!
        for k in range(16):
            ang = k * (2.0 * math.pi / 16.0)
            sx = PLAZA_X + 128 * math.cos(ang)
            sy = PLAZA_Y + 128 * math.sin(ang)
            draw.ellipse((sx - 12, sy - 9, sx + 12, sy + 9), fill=(124, 116, 104), outline=(66, 60, 52), width=2)
        for k in range(10):
            ang = k * (2.0 * math.pi / 10.0)
            sx = PLAZA_X + 34 * math.cos(ang)
            sy = PLAZA_Y + 34 * math.sin(ang)
            draw.ellipse((sx - 9, sy - 7, sx + 9, sy + 7), fill=(112, 104, 94), outline=(56, 50, 44), width=2)
        # Crossed firewood logs in center hearth
        draw.line((PLAZA_X - 18, PLAZA_Y - 10, PLAZA_X + 18, PLAZA_Y + 10), fill=(92, 54, 28), width=8)
        draw.line((PLAZA_X + 18, PLAZA_Y - 10, PLAZA_X - 18, PLAZA_Y + 10), fill=(76, 44, 22), width=8)
        # Log seating benches around the fire
        for ang_d in (35, 145, 215, 325):
            r = math.radians(ang_d)
            lx, ly = PLAZA_X + 76 * math.cos(r), PLAZA_Y + 76 * math.sin(r)
            px, py = -math.sin(r) * 18, math.cos(r) * 18
            draw.line((lx - px, ly - py, lx + px, ly + py), fill=(116, 76, 42), width=11)
    else:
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

    if era in ("Industrial & Modern", "Space Age"):
        dash_col = (246, 214, 110) if era == "Industrial & Modern" else (112, 242, 255)
        for p in range(180, WORLD_SIZE - 180, 62):
            if abs(p - PLAZA_Y) > 250:
                draw.rectangle((PLAZA_X - 3, p, PLAZA_X + 3, p + 28), fill=dash_col)
            if abs(p - PLAZA_X) > 250:
                draw.rectangle((p, PLAZA_Y - 3, p + 28, PLAZA_Y + 3), fill=dash_col)

    # Era-appropriate river crossing (also overlaid dynamically OVER animated riverboats in render_episode!).
    _draw_river_bridge(draw, float(PLAZA_X), river_center_y(PLAZA_X), pal, era)


def _draw_river_bridge(
    draw: ImageDraw.ImageDraw,
    bx: float,
    by: float,
    pal: dict[str, Any],
    era: str,
) -> None:
    """Draws the solid era-accurate river bridge deck, railings, bollards & cast water shadow."""
    era = _canonical_era(era)
    if era == "Stone Age":
        # Cast drop shadow onto the water under & east of the log bridge
        draw.rectangle((bx - 64, by - 96, bx + 72, by + 98), fill=(10, 28, 38, 76))
        # Main heavy timber frame & log deck
        draw.rectangle((bx - 56, by - 118, bx + 56, by + 118), fill=(86, 54, 30, 255), outline=(36, 22, 12, 255), width=4)
        for py in range(int(by - 110), int(by + 112), 14):
            draw.rounded_rectangle((bx - 48, py, bx + 48, py + 11), radius=4, fill=(142, 96, 56, 255), outline=(72, 46, 24, 255), width=2)
            draw.line((bx - 42, py + 3, bx + 18, py + 3), fill=(176, 128, 82, 155), width=2)
        # Rope-lashed side rail beams + timber corner posts
        for sx in (bx - 53, bx + 53):
            draw.rectangle((sx - 4, by - 116, sx + 4, by + 116), fill=(106, 68, 36, 255), outline=(36, 22, 12, 255), width=2)
            for post_y in (-112, -56, 0, 56, 112):
                draw.ellipse((sx - 7, by + post_y - 7, sx + 7, by + post_y + 7), fill=(128, 84, 46, 255), outline=(36, 22, 12, 255), width=2)
    else:
        draw.rectangle((bx - 70, by - 96, bx + 78, by + 98), fill=(10, 28, 38, 82))
        draw.rectangle((bx - 60, by - 118, bx + 60, by + 118), fill=(98, 72, 48, 255), outline=(42, 30, 18, 255), width=4)
        draw.rectangle((bx - 48, by - 114, bx + 48, by + 114), fill=(*pal["plaza_a"], 255))
        for py in range(int(by - 104), int(by + 106), 18):
            draw.line((bx - 46, py, bx + 46, py), fill=(116, 92, 66, 130), width=2)
        # Raised stone/metallic side parapets & bollards
        for sx in (bx - 54, bx + 54):
            draw.rectangle((sx - 6, by - 118, sx + 6, by + 118), fill=(*pal["road_edge"], 255), outline=(42, 30, 18, 255), width=2)
            for post_y in (-112, -56, 0, 56, 112):
                draw.rounded_rectangle((sx - 8, by + post_y - 8, sx + 8, by + post_y + 8), radius=3, fill=(*pal["accent"], 255), outline=(42, 30, 18, 255), width=2)


def _make_river_bridge_sprite(pal: dict[str, Any], era: str) -> Image.Image:
    """Renders a transparent RGBA river bridge overlay sprite (`176x268`) composited OVER riverboats."""
    w, h = 176, 268
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(img, "RGBA")
    _draw_river_bridge(d, w * 0.5, h * 0.5, pal, era)
    return img


def _draw_plot_pad(draw: ImageDraw.ImageDraw, x: float, y: float, level: int, era: str) -> None:
    era = _canonical_era(era)
    pad_w = 48 + level * 5
    pad_d = 28 + level * 4
    if era == "Stone Age":
        draw.ellipse((x - pad_w, y - pad_d, x + pad_w, y + pad_d), fill=(142, 124, 82, 125), outline=(198, 178, 130, 95), width=2)
    else:
        draw.polygon(
            [(x, y - pad_d), (x + pad_w, y), (x, y + pad_d), (x - pad_w, y)],
            fill=(152, 134, 92, 135) if era != "Space Age" else (52, 82, 108, 175),
            outline=(232, 214, 168, 115),
        )


def _draw_building_body(draw: ImageDraw.ImageDraw, x: float, y: float, level: int, status: str, pal: dict[str, Any], era: str) -> None:
    """Draws strict era-accurate building geometry centered at anchor `(x, y)` (without yard pad)."""
    era = _canonical_era(era)
    level = max(1, min(4, int(level)))
    if status == "ruined":
        _draw_iso_box(draw, x - 6, y + 2, 24, 14, 14, (96, 88, 82), (68, 62, 58), (82, 76, 70))
        _draw_iso_box(draw, x + 14, y - 4, 14, 9, 9, (84, 78, 72), (58, 52, 48), (72, 66, 62))
        for rx, ry in ((-22, 10), (18, 14), (-8, 18), (24, 2)):
            draw.ellipse((x + rx - 6, y + ry - 4, x + rx + 6, y + ry + 4), fill=(76, 70, 64))
        return

    wl, wr = pal["wall_l"], pal["wall_r"]
    rl, rr, rhi = pal["roof_l"], pal["roof_r"], pal["roof_hi"]
    win = pal["window"]

    if era == "Stone Age":
        if level == 1:
            # Hide teepee tent with crossed wooden poles & ochre trim
            draw.polygon([(x - 24, y + 5), (x + 42, y + 14), (x + 26, y - 6)], fill=(18, 22, 16, 72))
            draw.polygon([(x - 28, y + 6), (x, y + 16), (x, y - 38)], fill=(216, 184, 136), outline=(66, 44, 24, 195))
            draw.polygon([(x, y + 16), (x + 28, y + 6), (x, y - 38)], fill=(172, 136, 92), outline=(66, 44, 24, 195))
            draw.line((x - 16, y - 10, x, y - 4), fill=(174, 82, 42), width=3)
            draw.line((x, y - 4, x + 16, y - 10), fill=(134, 62, 32), width=3)
            draw.line((x - 7, y - 47, x + 4, y - 30), fill=(96, 64, 34), width=3)
            draw.line((x + 7, y - 47, x - 4, y - 30), fill=(96, 64, 34), width=3)
            draw.polygon([(x - 7, y + 13), (x + 3, y + 15), (x - 2, y - 3)], fill=(58, 34, 20))
        elif level == 2:
            # Rounded mud-brick & thatched-straw dome hut
            draw.ellipse((x - 26, y - 4, x + 48, y + 22), fill=(18, 22, 16, 74))
            draw.pieslice((x - 32, y - 28, x + 32, y + 22), 0, 180, fill=(168, 130, 88), outline=(68, 46, 26), width=2)
            draw.rectangle((x - 32, y - 14, x + 32, y + 6), fill=(186, 148, 104), outline=(68, 46, 26), width=2)
            draw.rectangle((x, y - 14, x + 32, y + 6), fill=(156, 120, 80))
            # Layered golden straw thatched conical roof
            draw.polygon([(x - 39, y - 12), (x, y - 48), (x + 39, y - 12)], fill=(208, 158, 66), outline=(88, 60, 22), width=2)
            draw.polygon([(x, y - 48), (x + 39, y - 12), (x, y - 6)], fill=(168, 122, 44))
            draw.ellipse((x - 8, y - 6, x + 6, y + 14), fill=(62, 36, 18))
            draw.ellipse((x - 5, y + 2, x + 3, y + 10), fill=(255, 164, 52, 180))
        elif level == 3:
            # Tribal timber & thatch longhouse with hide awning & bone totems
            draw.polygon([(x - 34, y + 8), (x + 56, y + 20), (x + 38, y - 12)], fill=(18, 22, 16, 74))
            _draw_iso_box(draw, x, y + 6, 40, 22, 24, (162, 118, 72), (124, 86, 50), (146, 102, 60), shadow=False)
            _draw_pitched_roof(draw, x, y + 6, 42, 23, 24, 28, (206, 152, 58), (156, 110, 38))
            # Ridge poles & small smoke vent
            draw.line((x - 20, y - 34, x + 20, y - 34), fill=(104, 68, 34), width=5)
            draw.ellipse((x - 7, y - 55, x + 7, y - 44), fill=(76, 52, 30))
            draw.rectangle((x - 22, y - 8, x - 12, y + 2), fill=(255, 186, 72))
            draw.rectangle((x + 10, y - 10, x + 20, y + 2), fill=(58, 36, 20))
        else:
            # Level 4 Stone Age: Stacked megalith stone watch-totem tower with blazing fire brazier!
            draw.polygon([(x - 28, y + 8), (x + 68, y + 22), (x + 48, y - 10)], fill=(18, 22, 16, 82))
            # Wide rough boulder base
            _draw_iso_box(draw, x, y + 8, 38, 22, 24, (148, 138, 122), (108, 100, 88), (168, 158, 140), shadow=False)
            # Mid rough-hewn stone tier with carved ochre/gold tribal bands
            _draw_iso_box(draw, x, y - 12, 28, 16, 36, (162, 152, 136), (118, 110, 96), (178, 168, 150), shadow=False)
            draw.line((x - 26, y - 24, x, y - 10), fill=(214, 152, 46), width=4)
            draw.line((x, y - 10, x + 26, y - 24), fill=(168, 112, 28), width=4)
            # Upper timber & megalith lookout platform
            _draw_iso_box(draw, x, y - 46, 24, 14, 24, (138, 98, 58), (102, 70, 40), (166, 124, 76), shadow=False)
            # Stone fire bowl + glowing embers on crown (live flame flicker drawn in frame loop!)
            draw.ellipse((x - 16, y - 82, x + 16, y - 66), fill=(72, 64, 56), outline=(44, 38, 32), width=2)
            draw.ellipse((x - 11, y - 79, x + 11, y - 69), fill=(255, 142, 32))
            draw.polygon([(x - 8, y - 74), (x, y - 96), (x + 8, y - 74)], fill=(255, 222, 86))
        return

    if era == "Bronze & Iron Age":
        # Flat-roofed sun-baked clay brick houses, courtyard villas, bronze-capped obelisk tower
        if level == 1:
            _draw_iso_box(draw, x, y + 2, 26, 15, 24, wl, wr, (218, 192, 148))
            draw.rectangle((x - 14, y - 12, x - 6, y - 3), fill=win)
            draw.rectangle((x + 8, y - 10, x + 16, y + 1), fill=(86, 54, 30))
        elif level == 2:
            _draw_iso_box(draw, x, y + 4, 34, 20, 30, wl, wr, (224, 198, 154))
            _draw_iso_box(draw, x - 6, y - 22, 18, 11, 14, wl, wr, rl, shadow=False)
            draw.rectangle((x - 22, y - 14, x - 12, y - 4), fill=win)
            draw.rectangle((x - 8, y - 8, x, y + 2), fill=win)
        elif level == 3:
            _draw_iso_box(draw, x, y + 6, 42, 24, 32, wl, wr, (226, 202, 160))
            _draw_iso_box(draw, x, y - 22, 28, 16, 26, wl, wr, rl, shadow=False)
            draw.rectangle((x - 28, y - 12, x - 18, y - 2), fill=win)
            draw.rectangle((x - 12, y - 36, x - 4, y - 26), fill=win)
        else:
            _draw_iso_box(draw, x, y + 6, 38, 22, 28, wl, wr, (224, 198, 154))
            _draw_iso_box(draw, x, y - 18, 26, 15, 56, wl, wr, rhi, shadow=False)
            draw.polygon([(x - 22, y - 74), (x, y - 116), (x + 22, y - 74)], fill=(238, 188, 56), outline=(124, 86, 18), width=2)
        return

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

    # Medieval & Renaissance / Industrial & Modern
    if level == 1:
        _draw_iso_box(draw, x, y + 2, 26, 15, 22, wl, wr, rl)
        _draw_pitched_roof(draw, x, y + 2, 26, 15, 22, 18, rl, rr)
        draw.rectangle((x - 15, y - 12, x - 7, y - 4), fill=win)
    elif level == 2:
        _draw_iso_box(draw, x, y + 4, 34, 20, 30, wl, wr, rl)
        _draw_pitched_roof(draw, x, y + 4, 34, 20, 30, 24, rl, rr)
        draw.rectangle((x + 12, y - 48, x + 20, y - 28), fill=(116, 86, 68), outline=(42, 30, 22))
        draw.rectangle((x - 22, y - 16, x - 12, y - 6), fill=win)
        draw.rectangle((x - 9, y - 9, x - 1, y + 1), fill=win)
    elif level == 3:
        _draw_iso_box(draw, x - 10, y + 4, 34, 20, 42, wl, wr, rhi)
        _draw_pitched_roof(draw, x - 10, y + 4, 34, 20, 42, 24, rhi, rr)
        _draw_iso_box(draw, x + 18, y + 8, 22, 14, 32, wl, wr, rl)
        _draw_pitched_roof(draw, x + 18, y + 8, 22, 14, 32, 18, rl, rr)
        for wx, wy in ((-28, -26), (-16, -20), (-28, -10), (-16, -4), (10, -14)):
            draw.rectangle((x + wx, y + wy, x + wx + 7, y + wy + 8), fill=win)
    else:
        if era == "Industrial & Modern":
            _draw_iso_box(draw, x, y + 6, 36, 21, 90, wl, wr, rhi)
            for wy in (-74, -58, -42, -26, -10):
                for wx in (-24, -12, 8, 20):
                    draw.rectangle((x + wx, y + wy, x + wx + 6, y + wy + 9), fill=rhi if wy % 32 == 0 else win)
            draw.line((x, y - 118, x, y - 88), fill=(214, 226, 238), width=3)
        else:
            _draw_iso_box(draw, x, y + 6, 38, 22, 34, wl, wr, rhi)
            _draw_iso_box(draw, x, y - 2, 24, 14, 74, wl, wr, rhi)
            _draw_pitched_roof(draw, x, y - 2, 26, 15, 74, 30, rhi, rr)
            for wy in (-62, -46, -30, -14):
                draw.rectangle((x - 14, y + wy, x - 6, y + wy + 9), fill=win)
                draw.rectangle((x + 6, y + wy, x + 14, y + wy + 9), fill=win)
            draw.line((x, y - 122, x, y - 100), fill=(255, 228, 128), width=3)
            draw.polygon([(x, y - 122), (x + 22, y - 115), (x, y - 108)], fill=(238, 68, 62))


def _make_building_sprite(level: int, status: str, pal: dict[str, Any], era: str, is_frosted: bool = False) -> Image.Image:
    """Renders a building body onto a reusable transparent RGBA sprite for smooth pop-in scaling."""
    img = Image.new("RGBA", (SPRITE_W, SPRITE_H), (0, 0, 0, 0))
    d = ImageDraw.Draw(img, "RGBA")
    _draw_building_body(d, SPRITE_AX, SPRITE_AY, level, status, pal, era)
    if is_frosted:
        _draw_roof_frost(d, SPRITE_AX, SPRITE_AY, level, status, era)
    return img


def _draw_monument(draw: ImageDraw.ImageDraw, m: dict[str, Any], pal: dict[str, Any], era: str, season_name: str = "Earth") -> None:
    """Draws strict era-accurate hero monuments (nameplates rendered dynamically in screen space!)."""
    x = float(m["x"])
    y = float(m["y"])
    kind = str(m.get("kind") or "statue")
    if kind == "original_cave":
        _draw_rocky_cave(draw, x, y, season_name=season_name, is_preserved=True, has_fire=True)
        return
    if kind == "landing_pad":
        _draw_landing_pad(draw, x, y, season_name=season_name, pal=pal)
        return
    era = _canonical_era(era)

    if era == "Stone Age":
        # Mossy earthen mound (no modern marble pad!)
        draw.ellipse((x - 60, y - 36, x + 60, y + 36), fill=(134, 126, 86), outline=(88, 82, 56), width=3)
        if kind == "statue":
            # Towering carved Stone Monolith + flanking standing stones (trilithon vibe)
            draw.polygon([(x - 20, y + 10), (x + 56, y + 22), (x + 36, y - 10)], fill=(18, 22, 16, 78))
            draw.polygon([(x - 42, y + 10), (x - 26, y + 12), (x - 30, y - 40), (x - 40, y - 36)], fill=(128, 122, 112), outline=(58, 54, 48), width=2)
            draw.polygon([(x + 26, y + 12), (x + 42, y + 10), (x + 38, y - 38), (x + 28, y - 42)], fill=(116, 110, 100), outline=(58, 54, 48), width=2)
            draw.polygon([(x - 20, y + 12), (x + 18, y + 12), (x + 13, y - 82), (x - 2, y - 96), (x - 16, y - 80)], fill=(154, 148, 136), outline=(54, 50, 44), width=3)
            draw.polygon([(x, y + 12), (x + 18, y + 12), (x + 13, y - 82), (x - 2, y - 96)], fill=(120, 114, 104))
            # Carved glowing gold sun glyph etched onto the monolith
            draw.ellipse((x - 11, y - 64, x + 9, y - 44), outline=(255, 213, 79), width=3)
            draw.ellipse((x - 4, y - 57, x + 2, y - 51), fill=(255, 213, 79))
            draw.line((x - 1, y - 38, x - 1, y - 16), fill=(255, 213, 79), width=3)
        elif kind == "hospital":
            # Shaman Healing Tent — warm painted hide pavilion with turquoise/amber stripes & herb rack!
            draw.polygon([(x - 40, y + 10), (x + 58, y + 20), (x + 40, y - 12)], fill=(18, 22, 16, 74))
            draw.polygon([(x - 46, y + 10), (x, y + 24), (x, y - 62)], fill=(228, 198, 152), outline=(74, 48, 26), width=3)
            draw.polygon([(x, y + 24), (x + 46, y + 10), (x, y - 62)], fill=(186, 148, 104), outline=(74, 48, 26), width=3)
            # Painted tribal healing bands (turquoise & terracotta — NO Red Cross!)
            draw.line((x - 32, y - 10, x, y + 2), fill=(52, 178, 168), width=5)
            draw.line((x, y + 2, x + 32, y - 10), fill=(38, 138, 130), width=5)
            draw.line((x - 20, y - 32, x, y - 24), fill=(208, 92, 46), width=4)
            draw.line((x, y - 24, x + 20, y - 32), fill=(162, 68, 32), width=4)
            # Crossed wooden poles + herbal feather charms
            draw.line((x - 10, y - 76, x + 6, y - 52), fill=(98, 64, 34), width=4)
            draw.line((x + 10, y - 76, x - 6, y - 52), fill=(98, 64, 34), width=4)
            draw.polygon([(x - 11, y + 19), (x + 7, y + 21), (x - 2, y - 6)], fill=(64, 36, 20))
            draw.ellipse((x - 6, y + 6, x + 3, y + 15), fill=(255, 172, 56))
        elif kind == "fountain":
            # Natural Watering Hole / Oasis Spring lined with mossy boulders & green reeds!
            draw.ellipse((x - 54, y - 32, x + 54, y + 32), fill=(184, 158, 112))
            draw.ellipse((x - 45, y - 26, x + 45, y + 26), fill=(42, 148, 164), outline=(88, 178, 186), width=3)
            draw.ellipse((x - 30, y - 17, x + 26, y + 15), fill=(30, 112, 136))
            # Natural mossy boulders around spring edge
            for bx, by, br in ((-44, -8, 11), (-30, -24, 10), (14, -26, 12), (42, -10, 11), (36, 16, 9), (-28, 22, 10)):
                draw.ellipse((x + bx - br, y + by - br * 0.75, x + bx + br, y + by + br * 0.75), fill=(122, 118, 106), outline=(62, 60, 52), width=2)
            # Reeds / grass tufts
            for rx, ry in ((-40, 12), (44, 6), (26, -24)):
                draw.line((x + rx, y + ry, x + rx - 4, y + ry - 18), fill=(58, 126, 48), width=3)
                draw.line((x + rx, y + ry, x + rx + 5, y + ry - 15), fill=(76, 146, 56), width=3)
        else:
            # Ancient Stone Circle (milestone monument)
            for k in range(7):
                ang = k * (2.0 * math.pi / 7.0) - 0.3
                sx = x + 38 * math.cos(ang)
                sy = y + 22 * math.sin(ang)
                draw.rectangle((sx - 7, sy - 30, sx + 7, sy + 4), fill=(144, 138, 126), outline=(58, 54, 48), width=2)
            draw.ellipse((x - 16, y - 10, x + 16, y + 10), fill=(108, 98, 86), outline=(255, 198, 76), width=2)
        return

    if era == "Bronze & Iron Age":
        draw.ellipse((x - 62, y - 38, x + 62, y + 38), fill=(214, 194, 154), outline=pal["accent"], width=3)
        if kind == "statue":
            _draw_iso_box(draw, x, y + 6, 28, 16, 22, (226, 202, 160), (176, 152, 112), (236, 214, 174))
            draw.polygon([(x - 14, y - 14), (x + 14, y - 14), (x + 8, y - 84), (x - 8, y - 84)], fill=(236, 212, 172), outline=(116, 92, 58), width=2)
            draw.polygon([(x - 10, y - 84), (x, y - 106), (x + 10, y - 84)], fill=(246, 196, 58), outline=(128, 88, 16), width=2)
        elif kind == "fountain":
            # Cut-stone well with timber roof pulley
            draw.ellipse((x - 34, y - 18, x + 34, y + 20), fill=(176, 164, 144), outline=(88, 78, 66), width=3)
            draw.ellipse((x - 24, y - 12, x + 24, y + 12), fill=(44, 154, 182))
            draw.line((x - 26, y - 4, x - 26, y - 46), fill=(118, 76, 42), width=6)
            draw.line((x + 26, y - 4, x + 26, y - 46), fill=(118, 76, 42), width=6)
            draw.polygon([(x - 36, y - 44), (x, y - 68), (x + 36, y - 44)], fill=(192, 92, 54), outline=(92, 42, 24), width=2)
        elif kind == "hospital":
            _draw_iso_box(draw, x, y + 6, 44, 24, 34, (236, 212, 172), (186, 160, 120), (196, 96, 56))
            _draw_pitched_roof(draw, x, y + 6, 44, 24, 34, 22, (196, 96, 56), (144, 64, 36))
        else:
            # Grand Granary
            _draw_iso_box(draw, x, y + 6, 44, 24, 30, (226, 198, 152), (176, 148, 108), (214, 186, 142))
            draw.pieslice((x - 28, y - 58, x + 4, y - 18), 180, 360, fill=(214, 164, 72), outline=(116, 82, 28), width=2)
            draw.pieslice((x - 2, y - 58, x + 30, y - 18), 180, 360, fill=(198, 148, 62), outline=(116, 82, 28), width=2)
        return

    # Medieval, Industrial & Space Age
    draw.ellipse((x - 62, y - 38, x + 62, y + 38), fill=(214, 204, 182) if era != "Space Age" else (62, 86, 114), outline=pal["accent"], width=4)
    if kind == "statue":
        _draw_iso_box(draw, x, y + 4, 30, 18, 28, (238, 232, 218), (192, 184, 168), (248, 244, 232))
        col_g = (96, 238, 255) if era == "Space Age" else (242, 194, 62)
        draw.polygon([(x - 14, y - 24), (x + 14, y - 24), (x + 9, y - 72), (x - 9, y - 72)], fill=col_g, outline=(72, 62, 34), width=2)
        draw.ellipse((x - 12, y - 96, x + 12, y - 72), fill=col_g, outline=(72, 62, 34), width=2)
    elif kind == "hospital":
        _draw_iso_box(draw, x, y + 6, 44, 25, 38, (246, 244, 238), (206, 204, 198), (222, 226, 234))
        draw.pieslice((x - 26, y - 64, x + 26, y - 24), 180, 360, fill=(64, 196, 224) if era == "Space Age" else (216, 72, 68), outline=(92, 36, 34), width=2)
        draw.rectangle((x - 26, y - 22, x - 18, y - 4), fill=(220, 48, 48))
        draw.rectangle((x - 31, y - 17, x - 13, y - 9), fill=(220, 48, 48))
    elif kind == "fountain":
        draw.ellipse((x - 46, y - 28, x + 46, y + 28), fill=(228, 224, 214), outline=(136, 132, 122), width=3)
        draw.ellipse((x - 38, y - 22, x + 38, y + 22), fill=(58, 176, 212))
        draw.ellipse((x - 20, y - 18, x + 20, y + 6), fill=(242, 238, 228), outline=(146, 142, 132), width=2)
        draw.ellipse((x - 14, y - 14, x + 14, y + 2), fill=(116, 224, 246))
        draw.rectangle((x - 5, y - 34, x + 5, y - 8), fill=(246, 242, 232))
    else:
        _draw_iso_box(draw, x, y + 6, 48, 28, 44, (236, 226, 202), (186, 174, 148), pal["accent"])
        _draw_pitched_roof(draw, x, y + 6, 48, 28, 44, 28, (76, 108, 168), (48, 72, 122))
        for px in (-34, -22, -10):
            draw.line((x + px, y - 32, x + px, y + 6), fill=(252, 248, 236), width=4)


def _draw_district(draw: ImageDraw.ImageDraw, d: dict[str, Any], pal: dict[str, Any], era: str) -> None:
    """Draws strict era-accurate special vote districts (labels rendered dynamically in screen space!)."""
    era = _canonical_era(era)
    x = float(d["x"])
    y = float(d["y"])
    tag = str(d.get("tag") or "").upper()
    is_farm = any(k in tag for k in ("FARM", "MILL", "HUNT"))
    is_fort = any(k in tag for k in ("FORT", "WALL", "CASTLE"))

    if era == "Stone Age":
        if is_farm:
            # Berry bushes & wild golden grain patch with split-log fence & harvest baskets (NO windmill!)
            draw.ellipse((x - 110, y - 78, x + 110, y + 78), fill=(116, 132, 64, 185), outline=(104, 72, 40), width=5)
            # Two wild golden grain patches
            for gx, gy in ((-78, -36), (12, -32)):
                draw.rounded_rectangle((x + gx, y + gy, x + gx + 68, y + gy + 44), radius=10, fill=(138, 102, 58), outline=(88, 62, 32), width=2)
                for row in range(6, 40, 8):
                    draw.line((x + gx + 6, y + gy + row, x + gx + 62, y + gy + row), fill=(224, 186, 72), width=4)
            # Lush berry bushes dotted with bright crimson & indigo berries
            for bx, by, br in ((-56, 30, 18), (-22, 38, 16), (22, 34, 19), (58, 24, 17), (-10, 8, 15)):
                draw.ellipse((x + bx - br, y + by - br * 0.85, x + bx + br, y + by + br * 0.85), fill=(42, 98, 44), outline=(24, 58, 24), width=2)
                draw.ellipse((x + bx - br * 0.7, y + by - br * 0.8, x + bx + br * 0.4, y + by + br * 0.2), fill=(68, 134, 54))
                b_col = (224, 58, 68) if int(bx) % 2 == 0 else (98, 92, 212)
                for dx, dy in ((-6, -4), (4, -2), (-2, 5), (7, 4)):
                    draw.ellipse((x + bx + dx - 3, y + by + dy - 3, x + bx + dx + 3, y + by + dy + 3), fill=b_col)
            # Wooden drying rack & woven grain baskets
            draw.line((x - 18, y - 2, x - 18, y - 28), fill=(104, 66, 34), width=4)
            draw.line((x + 14, y - 2, x + 14, y - 28), fill=(104, 66, 34), width=4)
            draw.line((x - 22, y - 24, x + 18, y - 24), fill=(128, 86, 46), width=4)
            draw.ellipse((x + 42, y - 6, x + 56, y + 6), fill=(198, 152, 74), outline=(98, 68, 28), width=2)
            draw.ellipse((x + 56, y + 2, x + 70, y + 14), fill=(214, 168, 84), outline=(98, 68, 28), width=2)
        elif is_fort:
            # Wooden sharpened-log palisade stockade
            draw.rounded_rectangle((x - 90, y - 62, x + 90, y + 62), radius=14, fill=(142, 118, 82), outline=(94, 58, 30), width=10)
            for px in range(int(x - 84), int(x + 86), 14):
                draw.rectangle((px - 4, y - 76, px + 4, y - 54), fill=(128, 84, 46), outline=(64, 40, 20))
                draw.rectangle((px - 4, y + 48, px + 4, y + 68), fill=(116, 74, 38), outline=(64, 40, 20))
            _draw_iso_box(draw, x, y + 6, 26, 15, 34, (136, 94, 54), (98, 66, 36), (168, 126, 78))
        else:
            draw.ellipse((x - 86, y - 58, x + 86, y + 58), fill=(146, 128, 92), outline=(92, 76, 52), width=4)
            draw.polygon([(x - 42, y + 10), (x - 16, y + 14), (x - 28, y - 34)], fill=(210, 178, 134), outline=(66, 44, 24), width=2)
            draw.polygon([(x + 14, y + 14), (x + 42, y + 10), (x + 28, y - 34)], fill=(196, 164, 120), outline=(66, 44, 24), width=2)
        return

    if era == "Bronze & Iron Age" and is_farm:
        for fx, fy in ((-85, -35), (15, -35), (-85, 25), (15, 25)):
            draw.rounded_rectangle((x + fx, y + fy, x + fx + 74, y + fy + 48), radius=8, fill=(214, 176, 68), outline=(146, 112, 34), width=3)
            for row in range(8, 44, 9):
                draw.line((x + fx + 6, y + fy + row, x + fx + 68, y + fy + row), fill=(176, 136, 42), width=3)
        # Mud-brick domed granary
        _draw_iso_box(draw, x, y + 12, 32, 18, 24, (226, 198, 152), (176, 148, 108), (214, 186, 142))
        draw.pieslice((x - 26, y - 38, x + 26, y - 4), 180, 360, fill=(214, 164, 72), outline=(116, 82, 28), width=2)
        return

    if is_farm:
        for fx, fy in ((-85, -35), (15, -35), (-85, 25), (15, 25)):
            draw.rounded_rectangle((x + fx, y + fy, x + fx + 74, y + fy + 48), radius=8, fill=(214, 176, 68), outline=(146, 112, 34), width=3)
            for row in range(8, 44, 9):
                draw.line((x + fx + 6, y + fy + row, x + fx + 68, y + fy + row), fill=(176, 136, 42), width=3)
        _draw_iso_box(draw, x - 35, y + 8, 28, 16, 26, (186, 64, 52), (138, 42, 34), (156, 52, 42))
        _draw_pitched_roof(draw, x - 35, y + 8, 28, 16, 26, 20, (124, 48, 38), (92, 32, 26))
        draw.polygon([(x + 36, y + 18), (x + 62, y + 18), (x + 54, y - 54), (x + 44, y - 54)], fill=(238, 228, 208), outline=(72, 54, 38), width=2)
        draw.pieslice((x + 41, y - 66, x + 57, y - 46), 180, 360, fill=(176, 64, 52))
    elif is_fort:
        draw.rounded_rectangle((x - 90, y - 64, x + 90, y + 64), radius=10, fill=(142, 136, 128), outline=(78, 74, 68), width=6)
        draw.rounded_rectangle((x - 74, y - 48, x + 74, y + 48), radius=6, fill=pal["plaza_b"])
        for cx, cy in ((-82, -56), (82, -56), (-82, 56), (82, 56)):
            _draw_iso_box(draw, x + cx, y + cy, 18, 12, 46, (186, 180, 172), (136, 130, 124), (206, 200, 192))
        _draw_iso_box(draw, x, y + 8, 32, 18, 52, (198, 192, 184), (146, 140, 134), (168, 62, 54))
    else:
        draw.rounded_rectangle((x - 86, y - 58, x + 86, y + 58), radius=14, fill=pal["plaza_b"], outline=pal["accent"], width=4)
        _draw_iso_box(draw, x - 34, y + 8, 26, 16, 36, pal["wall_l"], pal["wall_r"], pal["roof_hi"])
        _draw_iso_box(draw, x + 32, y + 8, 26, 16, 44, pal["wall_l"], pal["wall_r"], pal["roof_l"])


def _draw_rocky_cave(
    draw: ImageDraw.ImageDraw,
    x: float,
    y: float,
    season_name: str = "Earth",
    is_preserved: bool = False,
    has_fire: bool = False,
    is_frosted: bool = False,
) -> None:
    """Draws the iconic Day 1 starter landmark (Earth rocky cave or seasonal biome hub)."""
    if season_name == "Mars Colony":
        # Half-buried crashed colonization pod + translucent oxygen dome
        draw.ellipse((x - 108, y - 34, x + 114, y + 48), fill=(92, 38, 24, 155), outline=(146, 68, 42, 185), width=4)
        # Solar panel wings
        draw.polygon([(x - 98, y - 4), (x - 42, y - 16), (x - 36, y + 12), (x - 92, y + 20)], fill=(38, 68, 128), outline=(22, 34, 62), width=3)
        draw.polygon([(x + 42, y - 18), (x + 100, y - 4), (x + 92, y + 20), (x + 36, y + 10)], fill=(38, 68, 128), outline=(22, 34, 62), width=3)
        # Tilted white/orange pod hull
        draw.pieslice((x - 54, y - 66, x + 54, y + 36), 180, 360, fill=(228, 232, 238), outline=(48, 44, 42), width=3)
        draw.rectangle((x - 54, y - 18, x + 54, y + 12), fill=(212, 218, 226), outline=(48, 44, 42), width=3)
        draw.rectangle((x - 52, y - 8, x + 52, y + 2), fill=(228, 108, 42))
        # Glowing cyan airlock hatch
        draw.rounded_rectangle((x - 18, y - 28, x + 18, y + 12), radius=8, fill=(24, 34, 46), outline=(92, 234, 255), width=3)
        draw.ellipse((x - 7, y - 18, x + 7, y - 4), fill=(96, 236, 255))
        # Translucent oxygen dome rim
        draw.arc((x - 76, y - 92, x + 76, y + 38), 180, 360, fill=(138, 236, 255, 195), width=4)
        if is_preserved:
            draw.ellipse((x - 118, y - 44, x + 118, y + 54), outline=(*GOLD_HIGHLIGHT, 225), width=4)
        return

    if season_name == "Ocean World":
        # Floating timber founder raft & mooring dock + bio-canopy when preserved
        draw.ellipse((x - 106, y - 48, x + 106, y + 56), fill=(196, 246, 252, 92))
        draw.rounded_rectangle((x - 86, y - 34, x + 86, y + 38), radius=14, fill=(132, 88, 48), outline=(58, 36, 18), width=4)
        for py in range(int(y - 26), int(y + 34), 12):
            draw.line((x - 80, py, x + 80, py), fill=(86, 54, 28), width=2)
        # Rope-lashed shelter tarp mast
        draw.line((x, y + 4, x, y - 78), fill=(98, 62, 30), width=7)
        draw.polygon([(x - 62, y - 22), (x, y - 76), (x + 62, y - 22)], fill=(238, 224, 186), outline=(96, 76, 46), width=3)
        draw.polygon([(x, y - 76), (x + 62, y - 22), (x, y - 14)], fill=(208, 192, 154))
        if is_preserved:
            draw.arc((x - 94, y - 96, x + 94, y + 48), 180, 360, fill=(116, 244, 248, 210), width=4)
            draw.ellipse((x - 104, y - 44, x + 104, y + 52), outline=(*GOLD_HIGHLIGHT, 220), width=3)
        return

    if season_name == "Frostpunk Ice Age":
        # Towering iron Heat Generator furnace core with glowing orange grate!
        draw.ellipse((x - 112, y - 46, x + 112, y + 58), fill=(86, 76, 68, 210), outline=(54, 48, 44), width=4)
        draw.ellipse((x - 72, y - 30, x + 72, y + 36), fill=(62, 64, 70), outline=(32, 34, 38), width=4)
        # Riveted furnace tower base & rings
        draw.polygon([(x - 50, y + 18), (x + 50, y + 18), (x + 34, y - 88), (x - 34, y - 88)], fill=(74, 78, 86), outline=(28, 30, 34), width=4)
        draw.polygon([(x, y + 18), (x + 50, y + 18), (x + 34, y - 88), (x, y - 88)], fill=(54, 58, 66))
        for ry in (-68, -42, -16):
            draw.line((x - 42, y + ry, x + 42, y + ry), fill=(196, 148, 66), width=5)
        # Glowing fiery furnace core grate
        draw.rounded_rectangle((x - 24, y - 34, x + 24, y + 14), radius=10, fill=(255, 132, 28), outline=(44, 24, 14), width=3)
        draw.rounded_rectangle((x - 14, y - 24, x + 14, y + 6), radius=6, fill=(255, 224, 92))
        for gx in (-10, 0, 10):
            draw.line((x + gx, y - 34, x + gx, y + 14), fill=(52, 34, 24), width=3)
        # Chimney crown
        draw.ellipse((x - 38, y - 100, x + 38, y - 78), fill=(92, 96, 106), outline=(28, 30, 34), width=3)
        draw.ellipse((x - 24, y - 95, x + 24, y - 83), fill=(255, 148, 36))
        if is_preserved:
            draw.ellipse((x - 116, y - 50, x + 116, y + 62), outline=(*GOLD_HIGHLIGHT, 220), width=4)
        return

    if season_name == "Sky Islands":
        # Ancient brass & stone Air Anchor spire with hovering glowing crystal
        draw.ellipse((x - 94, y - 38, x + 94, y + 48), fill=(166, 162, 148), outline=(92, 88, 76), width=4)
        draw.polygon([(x - 34, y + 16), (x + 34, y + 16), (x + 18, y - 72), (x - 18, y - 72)], fill=(216, 208, 188), outline=(66, 62, 52), width=3)
        draw.polygon([(x, y - 118), (x + 22, y - 84), (x, y - 54), (x - 22, y - 84)], fill=(96, 236, 255), outline=(36, 102, 128), width=3)
        draw.line((x - 76, y + 14, x - 18, y - 54), fill=(198, 152, 56), width=4)
        draw.line((x + 76, y + 14, x + 18, y - 54), fill=(198, 152, 56), width=4)
        if is_preserved:
            draw.ellipse((x - 98, y - 42, x + 98, y + 52), outline=(*GOLD_HIGHLIGHT, 225), width=4)
        return

    # Earth: Iconic towering 2.5D Rocky Cave cliff & dark stone archway!
    # Packed dirt entrance apron & soft cliff cast shadow
    draw.ellipse((x - 134, y - 16, x + 158, y + 72), fill=(18, 22, 16, 86))
    draw.ellipse((x - 116, y - 8, x + 116, y + 68), fill=(134, 114, 82, 210), outline=(94, 78, 54, 140), width=3)

    # Secondary flanking rock crags (back layer)
    draw.polygon(
        [(x - 132, y + 26), (x - 112, y - 56), (x - 66, y - 92), (x - 16, y - 72), (x - 20, y + 26)],
        fill=(104, 98, 90), outline=(44, 40, 36), width=3,
    )
    draw.polygon(
        [(x + 18, y + 26), (x + 26, y - 78), (x + 76, y - 90), (x + 118, y - 48), (x + 132, y + 26)],
        fill=(86, 82, 76), outline=(44, 40, 36), width=3,
    )

    # Main central stratified granite cave mountain overhang
    draw.polygon(
        [
            (x - 118, y + 32),
            (x - 102, y - 48),
            (x - 64, y - 98),
            (x - 8, y - 116),
            (x + 56, y - 102),
            (x + 100, y - 54),
            (x + 118, y + 32),
        ],
        fill=(124, 118, 108), outline=(40, 36, 32), width=4,
    )
    # Lit upper-left cliff facet & shaded right cliff facet for crisp 2.5D depth
    draw.polygon(
        [(x - 102, y - 48), (x - 64, y - 98), (x - 8, y - 116), (x + 16, y - 78), (x - 36, y - 54), (x - 74, y - 24)],
        fill=(152, 146, 134),
    )
    draw.polygon(
        [(x - 8, y - 116), (x + 56, y - 102), (x + 100, y - 54), (x + 118, y + 32), (x + 42, y + 32), (x + 28, y - 54)],
        fill=(94, 88, 82),
    )
    # Subtle stratified rock crack lines
    draw.line((x - 86, y - 44, x - 34, y - 62), fill=(68, 64, 58), width=3)
    draw.line((x + 32, y - 66, x + 88, y - 42), fill=(60, 56, 50), width=3)
    draw.line((x - 44, y - 92, x + 12, y - 82), fill=(172, 166, 154), width=3)

    # Mossy turf tufts crowning the top ridge (snow-dusted during Ice Age!)
    for mx, my, mr in ((-52, -92, 19), (-16, -108, 22), (24, -101, 18), (62, -88, 15)):
        draw.ellipse((x + mx - mr, y + my - mr * 0.52, x + mx + mr, y + my + mr * 0.52), fill=(62, 104, 48), outline=(36, 62, 28), width=2)
        draw.ellipse((x + mx - mr * 0.65, y + my - mr * 0.45, x + mx + mr * 0.25, y + my + mr * 0.12), fill=(92, 134, 62))
        if is_frosted:
            draw.ellipse((x + mx - mr * 0.92, y + my - mr * 0.54, x + mx + mr * 0.88, y + my + mr * 0.10), fill=(244, 251, 255, 228))

    # Recessed dark stone archway mouth (deep cavernous interior!)
    arch_outer = (x - 56, y - 48, x + 56, y + 66)
    draw.pieslice(arch_outer, 180, 360, fill=(68, 64, 58), outline=(34, 30, 28), width=4)
    draw.rectangle((x - 56, y + 8, x + 56, y + 34), fill=(68, 64, 58))
    arch_inner = (x - 42, y - 36, x + 42, y + 58)
    draw.pieslice(arch_inner, 180, 360, fill=(14, 12, 18), outline=(28, 24, 24), width=3)
    draw.rectangle((x - 42, y + 10, x + 42, y + 34), fill=(14, 12, 18))
    # Subtle interior stalactites & depth shadow inside the cave mouth
    for sx_t, sw_t, sh_t in ((-24, 5, 13), (-8, 4, 9), (12, 5, 15), (26, 4, 10)):
        draw.polygon([(x + sx_t - sw_t, y - 27), (x + sx_t + sw_t, y - 27), (x + sx_t, y - 27 + sh_t)], fill=(48, 44, 42))
    # Hanging mossy vines draping softly over the stone arch lip
    vine_col = (196, 224, 236) if is_frosted else (64, 114, 48)
    vine_hi = (232, 246, 252) if is_frosted else (102, 154, 66)
    for vx_o, vy_o, vl_o in ((-36, -34, 18), (-18, -42, 14), (4, -44, 19), (24, -40, 15), (38, -32, 12)):
        draw.line((x + vx_o, y + vy_o, x + vx_o + (2 if vx_o > 0 else -2), y + vy_o + vl_o), fill=vine_col, width=3)
        draw.ellipse((x + vx_o - 3, y + vy_o + vl_o * 0.45 - 2, x + vx_o + 3, y + vy_o + vl_o * 0.45 + 2), fill=vine_hi)
    # Inner rocky floor strip + warm amber bounce light when fire exists outside
    if has_fire:
        draw.pieslice((x - 38, y - 20, x + 38, y + 50), 180, 360, fill=(138, 66, 22, 82))
        draw.pieslice((x - 28, y - 6, x + 28, y + 46), 180, 360, fill=(212, 112, 34, 54))
        draw.ellipse((x - 38, y + 24, x + 38, y + 40), fill=(116, 76, 42, 210))
    else:
        draw.ellipse((x - 38, y + 24, x + 38, y + 40), fill=(32, 30, 38, 220))

    # Flanking chunky framing boulders beside cave mouth (with subtle lit highlight + firelight bounce rim)
    for bx, by, rx, ry, col in (
        (-62, 22, 20, 14, (132, 126, 116)),
        (64, 24, 22, 15, (108, 102, 94)),
        (-88, 32, 14, 10, (118, 112, 102)),
        (92, 34, 13, 9, (96, 90, 82)),
        (-46, -24, 13, 10, (140, 134, 122)),
        (46, -22, 13, 10, (112, 106, 96)),
    ):
        draw.ellipse((x + bx - rx, y + by - ry, x + bx + rx, y + by + ry), fill=col, outline=(42, 38, 34), width=2)
        draw.ellipse((x + bx - rx * 0.65, y + by - ry * 0.72, x + bx + rx * 0.25, y + by - ry * 0.15), fill=(182, 176, 164, 92))
        if has_fire and by > 0:
            draw.arc((x + bx - rx + 1, y + by - ry + 1, x + bx + rx - 1, y + by + ry - 1), 15, 165, fill=(255, 168, 72, 135), width=2)
        if is_frosted:
            draw.ellipse((x + bx - rx * 0.78, y + by - ry * 0.92, x + bx + rx * 0.72, y + by - ry * 0.10), fill=(242, 250, 255, 212))
    # Scattered small entrance apron pebbles
    for px_o, py_o, pr_o in ((-52, 46, 4.5), (-26, 52, 3.2), (18, 50, 3.8), (48, 44, 4.2), (76, 48, 3.0), (-78, 46, 3.2)):
        draw.ellipse((x + px_o - pr_o, y + py_o - pr_o * 0.6, x + px_o + pr_o, y + py_o + pr_o * 0.6), fill=(112, 104, 92), outline=(58, 52, 46), width=1)

    # Preserved historical heritage border, gold stanchions & bronze plaque (Day 7-49 `THE ORIGINAL CAVE`!)
    if is_preserved:
        draw.arc((x - 128, y - 18, x + 128, y + 76), 0, 180, fill=(*GOLD_HIGHLIGHT, 230), width=4)
        for ang_d in (18, 52, 90, 128, 162):
            rad = math.radians(ang_d)
            px = x + 128 * math.cos(rad)
            py = y + 29 + 47 * math.sin(rad)
            draw.rectangle((px - 3, py - 14, px + 3, py + 2), fill=(116, 86, 42), outline=(42, 30, 18), width=1)
            draw.ellipse((px - 4, py - 18, px + 4, py - 10), fill=GOLD_HIGHLIGHT, outline=(62, 44, 16), width=1)
        # Mounted miniature bronze-and-gold monument plaque at front center pedestal
        draw.rounded_rectangle((x - 36, y + 54, x + 36, y + 72), radius=5, fill=(44, 34, 22), outline=GOLD_HIGHLIGHT, width=3)
        draw.line((x - 24, y + 61, x + 24, y + 61), fill=GOLD_HIGHLIGHT, width=2)
        draw.line((x - 16, y + 66, x + 16, y + 66), fill=(248, 232, 168), width=2)


def _draw_landing_pad(draw: ImageDraw.ImageDraw, x: float, y: float, season_name: str, pal: dict[str, Any]) -> None:
    """Draws the permanent Emperor's Landing Pad monument created on Season 2+ rollover."""
    if season_name == "Ocean World":
        draw.rounded_rectangle((x - 56, y - 34, x + 56, y + 34), radius=12, fill=(148, 104, 58), outline=GOLD_HIGHLIGHT, width=4)
        draw.ellipse((x - 24, y - 14, x + 24, y + 14), outline=GOLD_HIGHLIGHT, width=3)
        return
    draw.ellipse((x - 64, y - 38, x + 64, y + 38), fill=(66, 72, 82), outline=(36, 40, 48), width=4)
    draw.ellipse((x - 50, y - 29, x + 50, y + 29), fill=(88, 94, 106), outline=GOLD_HIGHLIGHT, width=3)
    # Painted gold H landing beacon
    draw.line((x - 16, y - 13, x - 16, y + 13), fill=GOLD_HIGHLIGHT, width=5)
    draw.line((x + 16, y - 13, x + 16, y + 13), fill=GOLD_HIGHLIGHT, width=5)
    draw.line((x - 16, y, x + 16, y), fill=GOLD_HIGHLIGHT, width=5)
    for bx, by in ((-48, -14), (48, -14), (-48, 14), (48, 14)):
        draw.ellipse((x + bx - 5, y + by - 5, x + bx + 5, y + by + 5), fill=(92, 238, 255))


def _draw_wooden_cart(draw: ImageDraw.ImageDraw, x: float, y: float, facing: int = 1) -> None:
    """Draws a chunky wooden wheeled hand-cart unlocked on Day 5 (`wheel`)."""
    f = float(facing)
    draw.ellipse((x - 22, y + 2, x + 22, y + 12), fill=(20, 16, 12, 78))
    # Pull handles
    draw.line((x + f * 12, y - 4, x + f * 26, y - 2), fill=(112, 72, 36), width=3)
    draw.line((x + f * 12, y + 1, x + f * 25, y + 3), fill=(96, 60, 28), width=3)
    # Timber cart bed & supply crates
    draw.rounded_rectangle((x - 16, y - 14, x + 16, y + 2), radius=3, fill=(158, 108, 56), outline=(56, 36, 18), width=2)
    draw.rectangle((x - 11, y - 21, x - 1, y - 12), fill=(198, 152, 78), outline=(66, 44, 22), width=2)
    draw.rectangle((x + 1, y - 19, x + 11, y - 12), fill=(176, 128, 66), outline=(66, 44, 22), width=2)
    # Two spoked wooden wheels
    for wx in (-9, 9):
        wy = y + 3
        draw.ellipse((x + wx - 7, wy - 7, x + wx + 7, wy + 7), fill=(118, 76, 38), outline=(42, 26, 14), width=2)
        draw.line((x + wx - 5, wy, x + wx + 5, wy), fill=(196, 152, 86), width=2)
        draw.line((x + wx, wy - 5, x + wx, wy + 5), fill=(196, 152, 86), width=2)
        draw.ellipse((x + wx - 2, wy - 2, x + wx + 2, wy + 2), fill=(52, 34, 18))


def _draw_bare_campfire_ring(draw: ImageDraw.ImageDraw, x: float, y: float) -> None:
    """Draws a rustic stone-ring campfire pit + firewood logs + 4 log seats (Days 2-3 outside cave)."""
    draw.ellipse((x - 76, y - 48, x + 76, y + 48), fill=(138, 114, 78, 155))
    for k in range(10):
        ang = k * (2.0 * math.pi / 10.0)
        sx = x + 32 * math.cos(ang)
        sy = y + 26 * math.sin(ang)
        draw.ellipse((sx - 8, sy - 6, sx + 8, sy + 6), fill=(116, 108, 98), outline=(52, 46, 40), width=2)
    draw.line((x - 17, y - 9, x + 17, y + 9), fill=(92, 54, 28), width=8)
    draw.line((x + 17, y - 9, x - 17, y + 9), fill=(76, 44, 22), width=8)
    for ang_d in (30, 150, 210, 330):
        r = math.radians(ang_d)
        lx, ly = x + 74 * math.cos(r), y + 54 * math.sin(r)
        px, py = -math.sin(r) * 16, math.cos(r) * 16
        draw.line((lx - px, ly - py, lx + px, ly + py), fill=(116, 76, 42), width=10)


def _draw_biome_environment(
    draw: ImageDraw.ImageDraw,
    season_name: str,
    era_index: int,
    pal: dict[str, Any],
    has_huts: bool,
) -> None:
    """Draws biome-distinctive terrain overlays for Seasons 2-5 (Mars, Ocean, Frostpunk, Sky)."""
    if season_name == "Earth":
        return
    rng = random.Random(7711 + len(season_name) * 97)
    if season_name == "Mars Colony":
        # Impact craters across dusty red regolith
        for _ in range(36):
            cx = rng.uniform(140, WORLD_SIZE - 140)
            cy = rng.uniform(140, WORLD_SIZE - 140)
            if math.hypot(cx - PLAZA_X, cy - PLAZA_Y) < 340:
                continue
            cr = rng.uniform(34, 96)
            draw.ellipse((cx - cr, cy - cr * 0.65, cx + cr, cy + cr * 0.65), fill=(112, 48, 32, 135), outline=(212, 124, 82, 145), width=4)
            draw.ellipse((cx - cr * 0.72, cy - cr * 0.44, cx + cr * 0.58, cy + cr * 0.36), fill=(86, 36, 24, 110))
        # Gradual green terraforming turf patches + cyan oxygen domes as era_index rises
        if era_index >= 1:
            t_rad = 240.0 + era_index * 115.0
            t_alpha = min(135, 28 + era_index * 19)
            draw.ellipse((PLAZA_X - t_rad, PLAZA_Y - t_rad * 0.82, PLAZA_X + t_rad, PLAZA_Y + t_rad * 0.82), fill=(72, 146, 76, t_alpha))
        n_domes = min(6, 1 + era_index) if has_huts else 1
        dome_pts = [(880, 1020), (1520, 1020), (880, 1420), (1520, 1420), (1200, 640), (1200, 1620)]
        for dx, dy in dome_pts[:n_domes]:
            draw.ellipse((dx - 64, dy - 38, dx + 64, dy + 38), fill=(64, 138, 72, 165), outline=(126, 232, 255, 210), width=4)
            draw.arc((dx - 52, dy - 42, dx + 52, dy + 28), 200, 320, fill=(230, 252, 255, 175), width=3)
    elif season_name == "Ocean World":
        # Open turquoise wave crests + central floating timber atoll ring
        for _ in range(95):
            wx = rng.uniform(80, WORLD_SIZE - 80)
            wy = rng.uniform(80, WORLD_SIZE - 80)
            wlen = rng.uniform(36, 86)
            draw.arc((wx - wlen, wy - 14, wx + wlen, wy + 14), 195, 345, fill=(176, 242, 248, 92), width=3)
        atoll_r = 560 if has_huts else 285
        draw.ellipse((PLAZA_X - atoll_r - 36, PLAZA_Y - atoll_r * 0.84 - 28, PLAZA_X + atoll_r + 36, PLAZA_Y + atoll_r * 0.84 + 28), fill=(182, 244, 248, 118))
        draw.ellipse((PLAZA_X - atoll_r, PLAZA_Y - atoll_r * 0.84, PLAZA_X + atoll_r, PLAZA_Y + atoll_r * 0.84), fill=(216, 202, 152), outline=(146, 112, 68), width=8)
        draw.ellipse((PLAZA_X - atoll_r * 0.86, PLAZA_Y - atoll_r * 0.72, PLAZA_X + atoll_r * 0.86, PLAZA_Y + atoll_r * 0.72), fill=(86, 152, 84, 195))
    elif season_name == "Frostpunk Ice Age":
        # Concentric thermal heat-zone rings melting snow around the central Heat Generator
        for rad, col in ((460, (152, 174, 194, 105)), (330, (124, 118, 112, 138)), (220, (98, 86, 76, 178))):
            draw.ellipse((CAVE_X - rad, CAVE_Y + 35 - rad * 0.76, CAVE_X + rad, CAVE_Y + 35 + rad * 0.76), fill=col, outline=(255, 162, 68, 72), width=3)
        # Ice fissures & snowdrifts outside the heated zone
        for _ in range(38):
            ix = rng.uniform(120, WORLD_SIZE - 120)
            iy = rng.uniform(120, WORLD_SIZE - 120)
            if math.hypot(ix - CAVE_X, iy - CAVE_Y) < 420:
                continue
            draw.line((ix, iy, ix + rng.uniform(-75, 75), iy + rng.uniform(-35, 35)), fill=(96, 146, 186, 128), width=3)
    elif season_name == "Sky Islands":
        # Soft sunlit cloud banks across the blue sky backdrop
        for _ in range(55):
            cx = rng.uniform(40, WORLD_SIZE - 40)
            cy = rng.uniform(40, WORLD_SIZE - 40)
            rx = rng.uniform(80, 190)
            ry = rx * 0.44
            draw.ellipse((cx - rx, cy - ry, cx + rx, cy + ry), fill=(246, 250, 255, 138))
        # Main floating green rock island plateau + satellite quadrant islands with rocky undersides
        islands = [(PLAZA_X, PLAZA_Y + 10, 650 if has_huts else 360, 500 if has_huts else 265)]
        if has_huts:
            islands.extend([(660, 920, 210, 150), (1740, 920, 210, 150), (660, 1480, 210, 150), (1740, 1480, 210, 150)])
        for ix, iy, rx, ry in islands:
            # Jagged floating cliff underside
            draw.polygon(
                [(ix - rx * 0.92, iy + ry * 0.18), (ix - rx * 0.56, iy + ry * 1.16), (ix, iy + ry * 1.32),
                 (ix + rx * 0.52, iy + ry * 1.14), (ix + rx * 0.92, iy + ry * 0.18)],
                fill=(108, 96, 84), outline=(58, 50, 44), width=5,
            )
            draw.ellipse((ix - rx, iy - ry, ix + rx, iy + ry), fill=(88, 154, 68), outline=(146, 128, 92), width=10)
            draw.ellipse((ix - rx * 0.86, iy - ry * 0.84, ix + rx * 0.86, iy + ry * 0.84), fill=(116, 176, 82))


MIN_CAVE_MONUMENT_CLEARANCE = 220.0
MAX_ROAD_SEG_LEN = 185.0


def _is_ice_age_active(
    day: int,
    season_name: str,
    is_ice_warning: bool = False,
    disaster_name: str = "",
) -> bool:
    """Returns True whenever an Ice Age crisis/warning (Days 6-7 Earth) or Frostpunk Ice Age biome is active."""
    if is_ice_warning or season_name == "Frostpunk Ice Age":
        return True
    if season_name == "Earth" and day in (6, 7):
        return True
    dl = disaster_name.lower()
    return any(tok in dl for tok in ("ice", "blizzard", "frost", "freeze"))


def _resolve_monument_pos(m: dict[str, Any]) -> tuple[float, float]:
    """Locks `original_cave` at (CAVE_X, CAVE_Y) and guarantees >=220px clearance for every other monument."""
    if str(m.get("kind")) == "original_cave":
        return float(CAVE_X), float(CAVE_Y)
    mx = float(m.get("x", PLAZA_X))
    my = float(m.get("y", PLAZA_Y))
    dx = mx - float(CAVE_X)
    dy = my - float(CAVE_Y)
    dist = math.hypot(dx, dy)
    if dist < MIN_CAVE_MONUMENT_CLEARANCE:
        push_r = 265.0
        if dist < 1e-3:
            return float(CAVE_X), float(CAVE_Y) - push_r
        scale = push_r / dist
        return float(CAVE_X) + dx * scale, float(CAVE_Y) + dy * scale
    return mx, my


def _segment_clear_of_hazards(
    x0: float,
    y0: float,
    x1: float,
    y1: float,
    season_name: str,
) -> bool:
    """Rejects road connector segments that intrude on the Original Cave or cut across the southern river."""
    check_river = season_name in ("Earth", "Frostpunk Ice Age")
    for k in range(1, 6):
        f = k / 5.0
        mx = x0 + (x1 - x0) * f
        my = y0 + (y1 - y0) * f
        if (mx - CAVE_X) ** 2 + (my - CAVE_Y) ** 2 < 158.0 * 158.0:
            return False
        if check_river and abs(my - river_center_y(mx)) < 98.0:
            return False
    return True


def _draw_local_road_connectors(
    draw: ImageDraw.ImageDraw,
    baked_citizens: list[dict[str, Any]],
    pal: dict[str, Any],
    season_name: str,
    max_seg_len: float = MAX_ROAD_SEG_LEN,
) -> list[tuple[float, float, float, float]]:
    """Draws clean, short (<=185px) local path connectors strictly underneath all buildings, cave & citizens."""
    connected_nodes: list[tuple[float, float]] = [
        (PLAZA_X + 232.0 * math.cos(a * (2.0 * math.pi / 24.0)), PLAZA_Y + 232.0 * math.sin(a * (2.0 * math.pi / 24.0)))
        for a in range(24)
    ]
    ordered = sorted(
        baked_citizens[:380],
        key=lambda c: (float(c["x"]) - PLAZA_X) ** 2 + (float(c["y"]) - PLAZA_Y) ** 2,
    )
    segments: list[tuple[float, float, float, float]] = []
    for c in ordered:
        cx, cy = float(c["x"]), float(c["y"])
        if math.hypot(cx - PLAZA_X, cy - PLAZA_Y) < 236.0:
            continue
        if math.hypot(cx - CAVE_X, cy - CAVE_Y) < 180.0:
            continue
        best_target: tuple[float, float] | None = None
        best_dist = max_seg_len + 0.001

        # 1. Clean short orthogonal tap into N-S or E-W cardinal avenue (only if within max_seg_len!).
        d_ns = abs(cx - PLAZA_X)
        if 40.0 < d_ns < best_dist and _segment_clear_of_hazards(cx, cy, float(PLAZA_X), cy, season_name):
            best_dist = d_ns
            best_target = (float(PLAZA_X), cy)
        d_ew = abs(cy - PLAZA_Y)
        if 40.0 < d_ew < best_dist and _segment_clear_of_hazards(cx, cy, cx, float(PLAZA_Y), season_name):
            best_dist = d_ew
            best_target = (cx, float(PLAZA_Y))

        # 2. Shortest direct lane to an adjacent already-connected plaza rim or neighbor plot (<= max_seg_len).
        for nx, ny in connected_nodes:
            d_n = math.hypot(cx - nx, cy - ny)
            if 18.0 < d_n < best_dist and _segment_clear_of_hazards(cx, cy, nx, ny, season_name):
                best_dist = d_n
                best_target = (nx, ny)

        if best_target is not None and best_dist <= max_seg_len:
            segments.append((cx, cy, best_target[0], best_target[1]))
            connected_nodes.append((cx, cy))

    edge_col = (*pal["road_edge"], 142)
    fill_col = (*pal["road"], 168)
    for x0, y0, x1, y1 in segments:
        draw.line((x0, y0, x1, y1), fill=edge_col, width=14)
    for x0, y0, x1, y1 in segments:
        draw.line((x0, y0, x1, y1), fill=fill_col, width=10)
        draw.ellipse((x0 - 5, y0 - 5, x0 + 5, y0 + 5), fill=fill_col)
        draw.ellipse((x1 - 5, y1 - 5, x1 + 5, y1 + 5), fill=fill_col)
    return segments


def _draw_roof_frost(
    draw: ImageDraw.ImageDraw,
    x: float,
    y: float,
    level: int,
    status: str,
    era: str,
) -> None:
    """Adds crisp pale frosted snow highlights on building roofs during Ice Age / Frostpunk episodes."""
    if status == "ruined":
        draw.ellipse((x - 16, y - 12, x + 12, y - 4), fill=(238, 248, 255, 200))
        return
    c_era = _canonical_era(era)
    lvl = max(1, min(4, int(level)))
    snow_hi = (244, 251, 255, 224)
    snow_sh = (204, 230, 248, 175)
    if c_era == "Stone Age":
        if lvl == 1:
            draw.polygon([(x - 14, y - 16), (x, y - 38), (x + 12, y - 18), (x, y - 12)], fill=snow_hi)
        elif lvl == 2:
            draw.polygon([(x - 24, y - 26), (x, y - 48), (x + 22, y - 26), (x, y - 20)], fill=snow_hi)
            draw.arc((x - 32, y - 24, x + 32, y - 8), 10, 170, fill=snow_sh, width=4)
        elif lvl == 3:
            draw.ellipse((x - 28, y - 46, x + 28, y - 26), fill=snow_hi)
            draw.ellipse((x - 18, y - 50, x + 18, y - 34), fill=(250, 254, 255, 232))
        else:
            draw.ellipse((x - 26, y - 54, x + 26, y - 40), fill=snow_hi)
    else:
        ry_off = 28 + lvl * 12
        rw = 18 + lvl * 4
        draw.ellipse((x - rw, y - ry_off - 8, x + rw, y - ry_off + 6), fill=snow_hi)


def bake_world_canvas(
    state: dict[str, Any],
    dynamic_citizen_ids: set[int],
    is_ice_age_active: bool | None = None,
    out_trees: list[tuple[float, float, float, int]] | None = None,
) -> Image.Image:
    """Pre-bakes the 2400x2400 progressive era & biome world canvas."""
    era = str(state.get("era") or "Cave Era")
    c_era = _canonical_era(era)
    season = int(state.get("season", 1))
    season_name = str(state.get("season_name") or "Earth")
    day = int(state.get("day", 1))
    era_index = int(state.get("era_index", max(0, (day - 1) // 7)))
    unlocked = set(state.get("unlocked_techs") or [])

    has_fire = (era_index >= 1) or (day >= 2) or ("fire" in unlocked)
    has_huts = (era_index >= 1) or (day >= 4) or ("huts" in unlocked)
    has_wheel = (era_index >= 1) or (day >= 5) or ("wheel" in unlocked)
    has_docks = (era_index >= 1) or ("bronze_docks" in unlocked)
    has_walls = (day >= 11) or ("bronze_walls" in unlocked)

    if is_ice_age_active is None:
        last_dis = (state.get("disasters") or [{}])[-1] if state.get("disasters") else {}
        dis_today = str(last_dis.get("name") or "") if int(last_dis.get("day", -1)) == day else ""
        ice_active = _is_ice_age_active(day, season_name, is_ice_warning=(day == 6 and season_name == "Earth"), disaster_name=dis_today)
    else:
        ice_active = bool(is_ice_age_active)

    pal = _resolve_world_palette(era, season_name, era_index)
    world = _build_terrain_base(pal, seed=42 + season * 31)
    draw = ImageDraw.Draw(world, "RGBA")

    _draw_biome_environment(draw, season_name, era_index, pal, has_huts)

    # Apply subtle cool icy-slate terrain grade (~22%) + frosted white snow patches during Earth Ice Age (Days 6-7).
    if ice_active and season_name != "Frostpunk Ice Age":
        arr_w = np.asarray(world, dtype=np.float32)
        frost_tint = np.array([170.0, 214.0, 240.0], dtype=np.float32)
        arr_w = np.clip(arr_w * 0.76 + frost_tint * 0.24, 0.0, 255.0).astype(np.uint8)
        world = Image.fromarray(arr_w, mode="RGB")
        draw = ImageDraw.Draw(world, "RGBA")
        frng = random.Random(607 + season * 29 + day)
        for _ in range(110):
            fx = frng.uniform(70, WORLD_SIZE - 70)
            fy = frng.uniform(70, WORLD_SIZE - 70)
            if abs(fy - river_center_y(fx)) < 96:
                continue
            rx_s = frng.uniform(28.0, 92.0)
            ry_s = rx_s * frng.uniform(0.38, 0.62)
            draw.ellipse((fx - rx_s, fy - ry_s, fx + rx_s, fy + ry_s), fill=(236, 248, 255, frng.randint(58, 112)))

    citizens = list((state.get("citizens") or {}).values())
    if len(citizens) <= 850:
        baked_citizens = citizens
    else:
        core_c = citizens[:450]
        outer_c = citizens[450:]
        stride = max(1, len(outer_c) // 400)
        sampled = outer_c[::stride][:400]
        seen_ids = {int(c["id"]) for c in core_c}
        baked_citizens = list(core_c)
        for c in sampled:
            if int(c["id"]) not in seen_ids:
                baked_citizens.append(c)
                seen_ids.add(int(c["id"]))
        for c in citizens:
            if int(c["id"]) in dynamic_citizen_ids and int(c["id"]) not in seen_ids:
                baked_citizens.append(c)
                seen_ids.add(int(c["id"]))

    has_aqueduct = (day >= 16) or ("aqueduct" in unlocked)
    has_colosseum = (day >= 17) or ("colosseum" in unlocked)

    all_monuments = list(state.get("monuments") or [])
    monuments = all_monuments if has_huts else [m for m in all_monuments if str(m.get("kind")) in ("original_cave", "landing_pad")]
    districts = list(state.get("districts") or []) if has_huts else []

    if has_huts:
        _draw_roads_and_plaza(draw, pal, c_era)
        # Draw short capped (<=185px) local lane connectors strictly UNDERNEATH docks, walls, districts, buildings & cave!
        _draw_local_road_connectors(draw, baked_citizens, pal, season_name)
        if has_docks and season_name == "Earth":
            # Wooden Bronze Age river docks & mooring piers flanking the central bridge
            for side in (-1, 1):
                dx = PLAZA_X + side * 195.0
                dy_shore = river_center_y(dx) - 86.0
                draw.rounded_rectangle((dx - 68, dy_shore - 14, dx + 68, dy_shore + 18), radius=6, fill=(138, 92, 50), outline=(58, 36, 18), width=3)
                for px in (dx - 44, dx, dx + 44):
                    draw.rectangle((px - 10, dy_shore + 14, px + 10, dy_shore + 76), fill=(152, 104, 58), outline=(58, 36, 18), width=2)
                    for py in range(int(dy_shore + 22), int(dy_shore + 74), 10):
                        draw.line((px - 9, py, px + 9, py), fill=(92, 58, 28), width=2)
                    draw.ellipse((px - 6, dy_shore + 70, px + 6, dy_shore + 80), fill=(92, 60, 32), outline=(42, 26, 14), width=2)
                draw.rectangle((dx - 48, dy_shore - 10, dx - 32, dy_shore + 4), fill=(196, 148, 72), outline=(66, 44, 22), width=2)
                draw.ellipse((dx + 28, dy_shore - 9, dx + 42, dy_shore + 5), fill=(194, 98, 58), outline=(66, 34, 18), width=2)
                draw.ellipse((dx + 44, dy_shore - 6, dx + 56, dy_shore + 6), fill=(210, 114, 72), outline=(66, 34, 18), width=2)
        if has_walls and season_name == "Earth":
            # Defensive perimeter bronze-crested stone wall ring with 4 cardinal gate openings
            wr = 490.0
            for start_a, end_a in ((14, 76), (104, 166), (194, 256), (284, 346)):
                pts = [
                    (PLAZA_X + wr * math.cos(math.radians(a)), PLAZA_Y + wr * math.sin(math.radians(a)))
                    for a in range(start_a, end_a + 1, 6)
                ]
                draw.line(pts, fill=(96, 84, 68), width=22)
                draw.line(pts, fill=(198, 178, 142), width=14)
                draw.line(pts, fill=(214, 164, 64), width=4)
                for gx, gy in (pts[0], pts[-1]):
                    draw.ellipse((gx - 18, gy - 18, gx + 18, gy + 18), fill=(186, 166, 132), outline=(66, 54, 40), width=3)
                    draw.ellipse((gx - 8, gy - 8, gx + 8, gy + 8), fill=(226, 178, 66))
        if has_aqueduct and season_name == "Earth":
            # Classical Age elevated white marble Aqueduct spanning the northern valley!
            aq_y = 485
            draw.rectangle((140, aq_y + 18, WORLD_SIZE - 140, aq_y + 38), fill=(22, 26, 20, 68))
            draw.rectangle((140, aq_y - 42, WORLD_SIZE - 140, aq_y + 16), fill=(232, 226, 212), outline=(104, 98, 86), width=3)
            for ax in range(172, WORLD_SIZE - 172, 68):
                draw.pieslice((ax - 22, aq_y - 24, ax + 22, aq_y + 22), 180, 360, fill=(84, 92, 78))
                draw.rectangle((ax - 22, aq_y - 1, ax + 22, aq_y + 16), fill=(84, 92, 78))
            # Flowing turquoise water channel along top of aqueduct
            draw.rectangle((140, aq_y - 48, WORLD_SIZE - 140, aq_y - 36), fill=(244, 240, 228), outline=(112, 106, 94), width=2)
            draw.rectangle((144, aq_y - 45, WORLD_SIZE - 144, aq_y - 39), fill=(58, 188, 216))
    else:
        # Days 1-3: wild bare valley with a soft worn dirt clearing outside the cave mouth (NO roads/plaza/huts!).
        if season_name == "Earth":
            draw.ellipse((CAVE_X - 185, CAVE_Y - 10, CAVE_X + 185, PLAZA_Y + 115), fill=(138, 122, 84, 112))
        if has_fire:
            _draw_bare_campfire_ring(draw, PLAZA_X, PLAZA_Y)

    avoid: list[tuple[float, float, float]] = [
        (PLAZA_X, PLAZA_Y, 275.0 if has_huts else 195.0),
        (CAVE_X, CAVE_Y, 205.0),
        (PLAZA_X, PLAZA_Y - 400.0, 115.0),
    ]
    if has_colosseum and season_name == "Earth":
        avoid.append((1585.0, 1345.0, 165.0))
    if has_huts:
        for c in baked_citizens[:420]:
            avoid.append((float(c["x"]), float(c["y"]), 88.0))
    for m in monuments:
        rmx, rmy = _resolve_monument_pos(m)
        avoid.append((rmx, rmy, 108.0))
    for d in districts:
        avoid.append((float(d["x"]), float(d["y"]), 155.0))
    # Keep trees and rocks completely clear of every wildlife actor's roaming corridor!
    has_dog_baked = ("dog_tamed" in unlocked) or (day >= 3) or (era_index >= 1)
    for w_act in _build_wildlife_actors(day, season_name, has_dog_tamed=has_dog_baked, districts=districts):
        w_sp = str(w_act.get("species") or "")
        w_rad = 86.0 if w_sp == "mammoth" else (68.0 if w_sp in ("deer", "ox") else 62.0)
        whx, why = float(w_act["hx"]), float(w_act["hy"])
        wtx, wty = float(w_act["tx"]), float(w_act["ty"])
        for k_s in range(5):
            f_s = k_s / 4.0
            avoid.append((whx + (wtx - whx) * f_s, why + (wty - why) * f_s, w_rad))

    for d in districts:
        _draw_district(draw, d, pal, c_era)

    if has_huts:
        for c in baked_citizens:
            cx_p, cy_p = float(c["x"]), float(c["y"])
            if math.hypot(cx_p - CAVE_X, cy_p - CAVE_Y) < 180.0:
                continue
            _draw_plot_pad(draw, cx_p, cy_p, int(c.get("building_level", 1)), c_era)

    rng = random.Random(2026 + season * 17)
    render_queue: list[tuple[float, str, Any]] = []
    tree_count = 440 if season_name not in ("Ocean World", "Sky Islands") else 180
    for i in range(tree_count):
        tx = rng.uniform(70, WORLD_SIZE - 70)
        ty = rng.uniform(70, WORLD_SIZE - 70)
        if has_huts and (abs(tx - PLAZA_X) < 76 or abs(ty - PLAZA_Y) < 76):
            continue
        if has_aqueduct and abs(ty - 485.0) < 75:
            continue
        if season_name in ("Earth", "Frostpunk Ice Age") and abs(ty - river_center_y(tx)) < 126:
            continue
        if season_name == "Ocean World" and math.hypot(tx - PLAZA_X, (ty - PLAZA_Y) / 0.84) > (460 if has_huts else 220):
            continue
        if season_name == "Sky Islands" and math.hypot(tx - PLAZA_X, (ty - PLAZA_Y) / 0.78) > (540 if has_huts else 290):
            continue
        if any((tx - ax) ** 2 + (ty - ay) ** 2 < ar * ar for ax, ay, ar in avoid):
            continue
        if math.hypot(tx - PLAZA_X, ty - PLAZA_Y) < 520 and rng.random() < (0.42 if not has_huts else 0.52):
            continue
        if season_name == "Mars Colony" and era_index < 3:
            render_queue.append((ty, "mars_rock", (tx, ty, rng.uniform(0.8, 1.5), i)))
        else:
            t_entry = (tx, ty, rng.uniform(0.78, 1.42), i)
            render_queue.append((ty, "tree", t_entry))
            if out_trees is not None:
                out_trees.append(t_entry)

    # Always keep the central Rocky Cave / biome starter in the world (Days 1-6 direct; Day 7+ via `original_cave` monument).
    has_orig_cave_mon = any(str(m.get("kind")) == "original_cave" for m in monuments)
    if not has_orig_cave_mon:
        render_queue.append((float(CAVE_Y), "cave", (CAVE_X, CAVE_Y)))

    if has_huts:
        for idx_bc, c in enumerate(baked_citizens):
            cx_b, cy_b = float(c["x"]), float(c["y"])
            if math.hypot(cx_b - CAVE_X, cy_b - CAVE_Y) < 180.0:
                continue
            if has_colosseum and season_name == "Earth" and math.hypot(cx_b - 1585.0, cy_b - 1345.0) < 140.0:
                continue
            if int(c["id"]) not in dynamic_citizen_ids:
                render_queue.append((cy_b, "building", c))
            if has_wheel and era_index <= 3 and idx_bc < 90 and c.get("status") != "ruined" and int(c["id"]) % 3 == 1:
                cx_w, cy_w = cx_b + 52.0, cy_b + 18.0
                if math.hypot(cx_w - CAVE_X, cy_w - CAVE_Y) >= 165.0:
                    render_queue.append((cy_w, "cart", (cx_w, cy_w, 1 if int(c["id"]) % 2 == 1 else -1)))
        if has_wheel and era_index <= 3:
            render_queue.append((float(PLAZA_Y + 72.0), "cart", (PLAZA_X - 148.0, PLAZA_Y + 72.0, 1)))
            render_queue.append((float(PLAZA_Y + 76.0), "cart", (PLAZA_X + 152.0, PLAZA_Y + 76.0, -1)))
        if has_colosseum and season_name == "Earth":
            # Classical Age Marble Colosseum amphitheater (drawn slightly elevated above nearby plots)
            col_x, col_y = 1585.0, 1345.0
            draw.ellipse((col_x - 134, col_y - 68, col_x + 152, col_y + 94), fill=(20, 24, 18, 86))
            draw.ellipse((col_x - 128, col_y - 62, col_x + 128, col_y + 84), fill=(196, 186, 168), outline=(72, 64, 52), width=4)
            draw.ellipse((col_x - 128, col_y - 98, col_x + 128, col_y + 46), fill=(238, 230, 214), outline=(72, 64, 52), width=4)
            draw.ellipse((col_x - 98, col_y - 78, col_x + 98, col_y + 28), fill=(208, 198, 178), outline=(104, 96, 82), width=3)
            draw.ellipse((col_x - 66, col_y - 54, col_x + 66, col_y + 12), fill=(224, 194, 138), outline=(126, 98, 62), width=3)
            for k_a in range(12):
                ang = math.radians(15 + k_a * 14)
                ax = col_x + 114 * math.cos(ang)
                ay = col_y + 16 + 56 * math.sin(ang)
                draw.rounded_rectangle((ax - 5, ay - 12, ax + 5, ay + 6), radius=3, fill=(84, 74, 62))

    for m in monuments:
        rmx, rmy = _resolve_monument_pos(m)
        m_draw = m if (rmx == float(m.get("x", rmx)) and rmy == float(m.get("y", rmy))) else {**m, "x": rmx, "y": rmy}
        render_queue.append((rmy, "monument", m_draw))

    render_queue.sort(key=lambda item: item[0])
    for _, kind, obj in render_queue:
        if kind == "tree":
            _draw_tree(draw, obj[0], obj[1], obj[2], pal, obj[3], is_frosted=ice_active)
        elif kind == "mars_rock":
            rx, ry, rsc, rvar = obj
            rw, rh = 14.0 * rsc, 9.5 * rsc
            col_r = (144, 68, 44) if rvar % 2 == 0 else (118, 56, 38)
            draw.ellipse((rx - rw, ry - rh, rx + rw, ry + rh), fill=col_r, outline=(68, 30, 20), width=2)
        elif kind == "cave":
            _draw_rocky_cave(draw, obj[0], obj[1], season_name=season_name, is_preserved=(day >= 7), has_fire=has_fire, is_frosted=ice_active)
        elif kind == "cart":
            _draw_wooden_cart(draw, obj[0], obj[1], facing=obj[2])
        elif kind == "building":
            bx_o, by_o = float(obj["x"]), float(obj["y"])
            blvl_o = int(obj.get("building_level", 1))
            bst_o = str(obj.get("status") or "active")
            _draw_building_body(draw, bx_o, by_o, blvl_o, bst_o, pal, c_era)
            if ice_active:
                _draw_roof_frost(draw, bx_o, by_o, blvl_o, bst_o, c_era)
        elif kind == "monument":
            if str(obj.get("kind")) == "original_cave":
                _draw_rocky_cave(draw, float(obj["x"]), float(obj["y"]), season_name=season_name, is_preserved=True, has_fire=True, is_frosted=ice_active)
            else:
                _draw_monument(draw, obj, pal, c_era, season_name=season_name)

    if season_name == "Earth":
        # Rich organic meadow details: painted grass blade tufts, mossy pebbles & wildflowers (avoiding plaza/cave/river/roads).
        for k_g in range(360):
            gx = rng.uniform(90, WORLD_SIZE - 90)
            gy = rng.uniform(90, WORLD_SIZE - 90)
            if abs(gy - river_center_y(gx)) < 118 or math.hypot(gx - PLAZA_X, gy - PLAZA_Y) < 252:
                continue
            if math.hypot(gx - CAVE_X, gy - CAVE_Y) < 155:
                continue
            if has_huts and (abs(gx - PLAZA_X) < 62 or abs(gy - PLAZA_Y) < 62):
                continue
            if k_g % 4 == 0:
                # Tiny multi-petal wildflower or frost crystal cluster
                if ice_active:
                    fcol = rng.choice(((242, 250, 255, 210), (206, 234, 252, 195)))
                    draw.ellipse((gx - 3.5, gy - 2.5, gx + 3.5, gy + 2.5), fill=fcol)
                else:
                    petal = rng.choice(((255, 224, 88, 210), (255, 248, 230, 205), (218, 178, 255, 195), (255, 152, 162, 195)))
                    for pox, poy in ((-2.2, 0.0), (2.2, 0.0), (0.0, -2.0), (0.0, 2.0)):
                        draw.ellipse((gx + pox - 1.4, gy + poy - 1.4, gx + pox + 1.4, gy + poy + 1.4), fill=petal)
                    draw.ellipse((gx - 1.0, gy - 1.0, gx + 1.0, gy + 1.0), fill=(255, 196, 48, 230))
            elif k_g % 4 == 1:
                # Subtle mossy ground pebble pair with tiny shadow
                pr = rng.uniform(3.2, 6.2)
                pcol = (182, 202, 218, 175) if ice_active else rng.choice(((136, 132, 118, 170), (118, 116, 104, 165)))
                draw.ellipse((gx - pr + 1.5, gy - pr * 0.45 + 1.5, gx + pr + 1.5, gy + pr * 0.55 + 1.5), fill=(18, 26, 16, 52))
                draw.ellipse((gx - pr, gy - pr * 0.55, gx + pr, gy + pr * 0.45), fill=pcol)
                draw.ellipse((gx - pr * 0.55, gy - pr * 0.45, gx + pr * 0.15, gy - pr * 0.05), fill=(228, 234, 226, 110))
            else:
                # 3-blade stylized grass tuft (`\|/`) giving lush illustrated depth
                b_col = (152, 186, 194, 130) if ice_active else rng.choice(((58, 96, 42, 145), (146, 182, 78, 145), (72, 112, 48, 138)))
                bh = rng.uniform(5.5, 9.5)
                draw.line((gx, gy, gx - 4.2, gy - bh * 0.85), fill=b_col, width=2)
                draw.line((gx, gy, gx, gy - bh), fill=b_col, width=2)
                draw.line((gx, gy, gx + 4.2, gy - bh * 0.82), fill=b_col, width=2)

    return world


def _build_vignette_overlay() -> Image.Image:
    yy, xx = np.mgrid[0:OUT_H, 0:OUT_W].astype(np.float32)
    nx = (xx / OUT_W - 0.5) * 2.0
    ny = (yy / OUT_H - 0.5) * 2.0
    rad = np.sqrt(nx * nx * 0.9 + ny * ny * 0.85)
    dark_a = np.clip((rad - 0.56) / 0.72, 0.0, 1.0) ** 1.75 * 108.0
    cap_band = np.exp(-((yy - 1350.0) / 200.0) ** 2) * 56.0
    alpha = np.clip(dark_a + cap_band, 0.0, 148.0).astype(np.uint8)
    arr = np.zeros((OUT_H, OUT_W, 4), dtype=np.uint8)
    arr[..., 0] = 16
    arr[..., 1] = 14
    arr[..., 2] = 12
    arr[..., 3] = alpha
    return Image.fromarray(arr, mode="RGBA")


def _sample_camera(t_s: float, waypoints: list[dict[str, Any]]) -> tuple[float, float, float, dict[str, Any]]:
    """Snappy 0.6s cubic ease-in-out camera pan followed by a rock-steady hold with subtle 1% slow zoom."""
    if not waypoints:
        return PLAZA_X, PLAZA_Y, 1.15, {}
    n = len(waypoints)
    for idx, wp in enumerate(waypoints):
        ts = float(wp["t_start"])
        te = float(wp["t_end"])
        if t_s <= te or idx == n - 1:
            span = max(0.001, te - ts)
            elapsed = _clamp(t_s - ts, 0.0, span)
            trans_s = min(0.60, span * 0.45) if idx > 0 else 0.0
            tgt_x = float(wp["target_x"])
            tgt_y = float(wp["target_y"])
            tgt_z = float(wp["zoom"])
            if idx > 0 and elapsed < trans_s:
                prev = waypoints[idx - 1]
                prev_z_end = float(prev["zoom"]) * 1.01
                e = _ease_in_out_cubic(elapsed / max(0.001, trans_s))
                cx = float(prev["target_x"]) + (tgt_x - float(prev["target_x"])) * e
                cy = float(prev["target_y"]) + (tgt_y - float(prev["target_y"])) * e
                zm = prev_z_end + (tgt_z - prev_z_end) * e
            else:
                hold_u = _clamp((elapsed - trans_s) / max(0.001, span - trans_s), 0.0, 1.0)
                cx = tgt_x
                cy = tgt_y
                zm = tgt_z * (1.0 + 0.01 * hold_u)
            return cx, cy, _clamp(zm, 0.86, 2.35), wp
    last = waypoints[-1]
    return float(last["target_x"]), float(last["target_y"]), _clamp(float(last["zoom"]) * 1.01, 0.86, 2.35), last


def _draw_toast_icon(draw: ImageDraw.ImageDraw, icon: str, cx: float, cy: float) -> None:
    """Draws crisp vector mini-icons inside the event toast pill (zero emoji tofu boxes!)."""
    if icon == "flame":
        draw.polygon([(cx, cy - 13), (cx + 9, cy + 1), (cx + 5, cy + 11), (cx - 5, cy + 11), (cx - 9, cy + 1)], fill=(255, 118, 36))
        draw.polygon([(cx, cy - 5), (cx + 4, cy + 4), (cx, cy + 10), (cx - 4, cy + 4)], fill=(255, 224, 92))
    elif icon == "up":
        draw.polygon([(cx, cy - 12), (cx + 10, cy + 1), (cx + 4, cy + 1), (cx + 4, cy + 11), (cx - 4, cy + 11), (cx - 4, cy + 1), (cx - 10, cy + 1)], fill=(84, 232, 128))
    elif icon == "down":
        draw.polygon([(cx, cy + 12), (cx + 10, cy - 1), (cx + 4, cy - 1), (cx + 4, cy - 11), (cx - 4, cy - 11), (cx - 4, cy - 1), (cx - 10, cy - 1)], fill=GOLD_HIGHLIGHT)
    elif icon == "crown":
        draw.polygon([(cx - 11, cy + 8), (cx - 11, cy - 5), (cx - 4, cy + 1), (cx, cy - 10), (cx + 4, cy + 1), (cx + 11, cy - 5), (cx + 11, cy + 8)], fill=GOLD_HIGHLIGHT)
    elif icon == "vote":
        draw.rounded_rectangle((cx - 10, cy - 9, cx + 10, cy + 10), radius=3, fill=(88, 196, 255))
        draw.line((cx - 5, cy + 1, cx - 1, cy + 5, cx + 6, cy - 4), fill=(14, 22, 32), width=3)
    elif icon == "bolt":
        draw.polygon([(cx + 2, cy - 12), (cx - 8, cy + 1), (cx - 1, cy + 1), (cx - 3, cy + 12), (cx + 8, cy - 1), (cx + 1, cy - 1)], fill=(255, 222, 74))
    else:  # spark / star
        draw.polygon([(cx, cy - 12), (cx + 4, cy - 4), (cx + 12, cy), (cx + 4, cy + 4), (cx, cy + 12), (cx - 4, cy + 4), (cx - 12, cy), (cx - 4, cy - 4)], fill=(96, 236, 255))


def _measure_text(draw: ImageDraw.ImageDraw, text: str, font: Any) -> tuple[float, float]:
    bb = draw.textbbox((0, 0), text, font=font)
    return float(bb[2] - bb[0]), float(bb[3] - bb[1])


def _draw_pill_label(
    draw: ImageDraw.ImageDraw,
    cx: float,
    bottom_y: float,
    label: str,
    font: Any,
    fill_bg: tuple[int, int, int, int],
    border_col: tuple[int, int, int, int],
    text_col: tuple[int, int, int],
    placed_boxes: list[tuple[float, float, float, float]],
    pad_x: float = 14.0,
    pad_y: float = 6.0,
    min_y: float = 354.0,
    max_y: float = 1235.0,
    badge_text: str = "",
    badge_col: tuple[int, int, int] = GOLD_HIGHLIGHT,
) -> bool:
    """Measures exact textbbox (+14px horizontal padding) including optional gold `[OG]` tag; skips on overlap."""
    clean = _ascii_safe_ui(label)
    if not clean:
        return False
    badge_clean = _ascii_safe_ui(badge_text)
    main_w, main_h = _measure_text(draw, clean, font)
    if badge_clean:
        gap = 7.0
        badge_w, badge_h = _measure_text(draw, badge_clean, font)
        tw = main_w + gap + badge_w
        th = max(main_h, badge_h)
    else:
        gap = 0.0
        badge_w = 0.0
        tw, th = main_w, main_h
    bw = tw + pad_x * 2.0
    bh = max(28.0, th + pad_y * 2.0)
    bx0 = _clamp(cx - bw * 0.5, 22.0, OUT_W - 22.0 - bw)
    by0 = _clamp(bottom_y - bh, min_y, max_y - bh)
    bx1 = bx0 + bw
    by1 = by0 + bh
    # Strict collision avoidance with breathing margin.
    for ox0, oy0, ox1, oy1 in placed_boxes:
        if not (bx1 + 8.0 < ox0 or bx0 - 8.0 > ox1 or by1 + 6.0 < oy0 or by0 - 6.0 > oy1):
            return False
    placed_boxes.append((bx0, by0, bx1, by1))
    draw.rounded_rectangle((bx0, by0, bx1, by1), radius=10, fill=fill_bg, outline=border_col, width=2)
    mid_y = (by0 + by1) * 0.5
    if badge_clean:
        start_x = (bx0 + bx1 - tw) * 0.5
        draw.text((start_x, mid_y), clean, fill=text_col, font=font, anchor="lm")
        draw.text((start_x + main_w + gap, mid_y), badge_clean, fill=badge_col, font=font, anchor="lm")
    else:
        draw.text(((bx0 + bx1) * 0.5, mid_y), clean, fill=text_col, font=font, anchor="mm")
    return True


def _draw_hud(
    draw: ImageDraw.ImageDraw,
    plan: dict[str, Any],
    pal: dict[str, Any],
    wp: dict[str, Any],
    t_s: float,
    fonts: dict[str, Any],
) -> None:
    """High-contrast top HUD bar + 45% opacity top-right `@CommentCiv` watermark + event toast."""
    accent = pal["accent"]
    season = int(plan.get("season", 1))
    season_name = str(plan.get("season_name") or "Earth")
    day = int(plan.get("day", 1))
    year_lbl = str(plan.get("year_label") or "9,050 BC")
    era = str(plan.get("era") or "Cave Era").upper()
    pop = int(plan.get("total_population", 0))
    ms = plan.get("next_milestone") or {"current": pop, "target": 10, "label": "Stone Circle"}
    ms_cur = int(ms.get("current", pop))
    ms_tgt = max(1, int(ms.get("target", 10)))
    ms_lbl = str(ms.get("label") or "Landmark").upper()

    # Main top glass HUD panel
    draw.rounded_rectangle((42, 86, OUT_W - 42, 244), radius=28, fill=(14, 18, 24, 214), outline=(*accent, 218), width=3)
    header = f"S{season} DAY {day}  •  {year_lbl}  •  {era}"
    title_font = fonts["hud_title"]
    hw, _ = _measure_text(draw, header, title_font)
    if hw > (OUT_W - 132) and "hud_title_sm" in fonts:
        title_font = fonts["hud_title_sm"]
    draw.text((OUT_W // 2, 124), header, fill=(255, 250, 236), font=title_font, anchor="mm")

    vote = plan.get("active_vote") or {}
    vote_str = f"VOTE: {vote.get('option_a', '#FARM')} vs {vote.get('option_b', '#FORT')}"
    pop_str = f"POP: {pop}" if season <= 1 else f"POP: {pop}  •  {season_name.split()[0].upper()}"
    draw.text((76, 166), pop_str, fill=accent, font=fonts["hud_sub"], anchor="lm")
    draw.text((OUT_W - 76, 166), vote_str, fill=(224, 238, 255), font=fonts["hud_sub"], anchor="rm")

    bx0, by0, bx1, by1 = 74, 192, OUT_W - 74, 224
    draw.rounded_rectangle((bx0, by0, bx1, by1), radius=14, fill=(38, 46, 58, 235), outline=(92, 106, 126, 180), width=2)
    frac = _clamp(ms_cur / float(ms_tgt), 0.0, 1.0)
    if frac > 0:
        fill_w = max(24, int((bx1 - bx0) * frac))
        draw.rounded_rectangle((bx0 + 2, by0 + 2, bx0 + fill_w - 2, by1 - 2), radius=12, fill=accent)
    bar_text = f"{ms_cur} / {ms_tgt}  →  {ms_lbl}"
    draw.text((OUT_W // 2, (by0 + by1) // 2), bar_text, fill=(255, 255, 255), font=fonts["hud_bar"], anchor="mm", stroke_width=3, stroke_fill=(14, 18, 24))

    # Top-right `@CommentCiv` watermark just below HUD bar at 45% opacity (alpha=115) — safe from YT/IG bottom chrome!
    wm_text = "@CommentCiv"
    draw.text(
        (OUT_W - 48, 262),
        wm_text,
        fill=(255, 255, 255, 115),
        font=fonts["watermark"],
        anchor="rm",
        stroke_width=2,
        stroke_fill=(0, 0, 0, 95),
    )

    # Dynamic event toast banner (exclusive punchy event callouts — never repeats date/era).
    callout = re.sub(r"\bO\s+G\b", "OG", _ascii_safe_ui(str(wp.get("callout") or "")), flags=re.IGNORECASE)
    if callout:
        icon = str(wp.get("icon") or "spark")
        cu = callout.upper()
        is_ice_warn = (
            ("ICE AGE" in cu and "WARNING" in cu)
            or ("FLOOD" in cu and "WARNING" in cu)
            or ((bool(plan.get("is_ice_age_warning")) or bool(plan.get("is_flood_warning"))) and icon == "bolt")
        )
        is_disaster = icon == "bolt" or "STRIKES" in cu or "PLAGUE" in cu
        if is_ice_warn:
            bg = (22, 58, 98, 234)
            border = (128, 218, 255, 246)
        elif is_disaster:
            bg = (146, 28, 28, 226)
            border = (255, 112, 92, 238)
        else:
            bg = (18, 24, 34, 214)
            border = (*accent, 228)
        tw, _ = _measure_text(draw, callout, fonts["banner"])
        icon_slot = 34.0
        pw = min(OUT_W - 88, int(tw + icon_slot + 52))
        px0 = (OUT_W - pw) // 2
        ty0, ty1 = 286, 342
        draw.rounded_rectangle((px0, ty0, px0 + pw, ty1), radius=22, fill=bg, outline=border, width=3)
        content_w = icon_slot + tw
        start_x = (OUT_W - content_w) * 0.5
        _draw_toast_icon(draw, icon, start_x + 12.0, (ty0 + ty1) * 0.5)
        draw.text((start_x + icon_slot, (ty0 + ty1) * 0.5), callout, fill=(255, 248, 220), font=fonts["banner"], anchor="lm")


def _draw_captions(draw: ImageDraw.ImageDraw, t_s: float, chunks: list[dict[str, Any]], fonts: dict[str, Any]) -> None:
    """Phrase-aware pop-in captions (0.92 -> 1.00 over 3 frames) with #FFD54F gold active highlight."""
    active_chunk = None
    for ch in chunks:
        if ch["start"] - 0.03 <= t_s <= ch["end"] + 0.06:
            active_chunk = ch
            break
    if active_chunk is None:
        return

    words = active_chunk["words"]
    # Subtle 3-frame pop-in scale: frame 0 -> 0.92, frame 1 -> 0.96, frame 2+ -> 1.00.
    age_frames = max(0, int(round((t_s - active_chunk["start"]) * FPS)))
    scale_idx = min(2, age_frames)
    font_norm = fonts["cap_norm_steps"][scale_idx]
    font_hi = fonts["cap_hi_steps"][scale_idx]
    cy = 1350 + (6 - scale_idx * 3)

    space_w = 22.0 * (0.92 + 0.04 * scale_idx)
    rendered: list[tuple[str, Any, float, bool]] = []
    total_w = 0.0
    for idx, w in enumerate(words):
        txt = _ascii_safe_ui(str(w["text"]).upper())
        is_active = w["start"] - 0.02 <= t_s <= w["end"] + 0.04
        fnt = font_hi if is_active else font_norm
        ww, _ = _measure_text(draw, txt, fnt)
        rendered.append((txt, fnt, ww, is_active))
        total_w += ww + (space_w if idx > 0 else 0.0)

    # Stay safely clear of right-side YT/IG action icons (~920px max x).
    center_x = OUT_W * 0.48
    cursor_x = max(48.0, min(center_x - total_w * 0.5, 932.0 - total_w))
    for txt, fnt, ww, is_active in rendered:
        wy = cy - (5 if is_active else 0)
        draw.text((cursor_x + 4, wy + 7), txt, fill=(0, 0, 0, 185), font=fnt, anchor="lm")
        fill_col = GOLD_HIGHLIGHT if is_active else (255, 255, 255)
        draw.text((cursor_x, wy), txt, fill=fill_col, font=fnt, anchor="lm", stroke_width=8, stroke_fill=(10, 12, 16))
        cursor_x += ww + space_w


def _mix_audio_with_music_and_sfx(
    voice_mp3: Path,
    music_wav: Path,
    total_dur: float,
    sfx_cues: list[dict[str, Any]],
    out_wav: Path,
) -> Path:
    """Mixes voiceover + procedural era music bed (-20 dB, 1s fade in/out) + warm timed SFX."""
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
        vol = _clamp(float(cue.get("volume", 0.24)), 0.05, 0.60)
        valid_cues.append((p, delay_ms, vol))

    cmd = [
        ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
        "-i", str(voice_mp3),
        "-stream_loop", "-1", "-i", str(music_wav),
    ]
    for p, _, _ in valid_cues:
        cmd.extend(["-i", str(p)])

    fade_out_st = max(0.0, total_dur - 1.0)
    filters = [
        f"[0:a]aformat=sample_rates=44100:channel_layouts=stereo,apad=whole_dur={total_dur:.3f},volume=1.14[v0]",
        (
            f"[1:a]aformat=sample_rates=44100:channel_layouts=stereo,atrim=0:{total_dur:.3f},"
            f"volume=0.10,afade=t=in:st=0:d=1.0,afade=t=out:st={fade_out_st:.3f}:d=1.0[m0]"
        ),
    ]
    mix_labels = ["[v0]", "[m0]"]
    for idx, (_, delay_ms, vol) in enumerate(valid_cues, start=2):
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


def _draw_radial_glow(draw: ImageDraw.ImageDraw, sx: float, sy: float, radius: float, rgb: tuple[int, int, int], max_alpha: int) -> None:
    """Soft concentric pulsing radial glow for campfires, torches, and Stone Age signal braziers."""
    for frac, a_mult in ((1.0, 0.22), (0.68, 0.38), (0.40, 0.65)):
        rx = radius * frac
        ry = rx * 0.74
        draw.ellipse((sx - rx, sy - ry, sx + rx, sy + ry), fill=(*rgb, int(max_alpha * a_mult)))


# ---------------------------------------------------------------------------
# Stylized Chunky Chibi Citizen Renderer (RimWorld-meets-WorldBox)
# ---------------------------------------------------------------------------
_CHIBI_OUTLINE = (30, 27, 24, 255)      # #1E1B18 dark charcoal outline
_CHIBI_SHADOW = (20, 15, 10, 90)        # rgba(20, 15, 10, 90) contact shadow
_CHIBI_EYE = (26, 26, 26, 255)          # #1A1A1A crisp dark eyes
_CHIBI_SKIN_TONES = (
    (245, 208, 181),  # #F5D0B5
    (232, 184, 150),  # #E8B896
    (209, 154, 114),  # #D19A72
    (166, 110, 78),   # #A66E4E
    (110, 68, 48),    # #6E4430
)
_CHIBI_HAIR_COLORS = (
    (36, 30, 28),     # charcoal black
    (68, 44, 30),     # espresso brown
    (112, 68, 38),    # warm chestnut
    (148, 66, 36),    # auburn
    (152, 112, 62),   # warm bronze-brown
)
_CHIBI_BAND_COLORS = (
    (194, 68, 52),    # rust crimson
    (52, 154, 146),   # turquoise
    (216, 168, 56),   # ochre gold
    (92, 134, 72),    # sage
)
_CHIBI_CAPE_COLORS = (
    (204, 52, 58),    # crimson
    (52, 112, 218),   # royal blue
    (232, 178, 42),   # gold
)
_STONE_AGE_TUNICS = (
    (198, 148, 66),   # ochre pelt
    (176, 86, 54),    # rust hide
    (102, 134, 78),   # sage tunic
    (138, 92, 58),    # warm brown fur
)
_BRONZE_AGE_TUNICS = (
    (226, 206, 168),  # warm linen
    (186, 88, 58),    # terracotta
    (56, 134, 148),   # aegean teal
    (94, 76, 148),    # tyrian indigo
)
_MEDIEVAL_TUNICS = (
    (132, 114, 96),   # wool brown
    (78, 96, 126),    # slate cloth
    (112, 82, 68),    # russet
    (84, 112, 86),    # forest wool
)
_INDUSTRIAL_COATS = (
    (68, 92, 128),    # denim overalls
    (106, 84, 68),    # tweed coat
    (74, 82, 92),     # charcoal vest
    (96, 108, 86),    # olive canvas
)
_SPACE_SUITS = (
    (226, 234, 244),  # titanium white
    (188, 202, 222),  # silver alloy
    (210, 224, 238),  # pearl suit
    (168, 186, 210),  # orbital slate
)


def _draw_outlined_line(
    draw: ImageDraw.ImageDraw,
    p0: tuple[float, float],
    p1: tuple[float, float],
    color: tuple[int, int, int],
    width: int,
    ow: int,
) -> None:
    draw.line((p0[0], p0[1], p1[0], p1[1]), fill=_CHIBI_OUTLINE, width=width + ow * 2)
    draw.line((p0[0], p0[1], p1[0], p1[1]), fill=color, width=width)


def _draw_chibi_prop(
    draw: ImageDraw.ImageDraw,
    hx: float,
    hy: float,
    facing: int,
    s: float,
    ow: int,
    era: str,
    job: str,
    t_s: float,
    cid: int,
) -> None:
    """Draws an era- & job-accurate held right-hand prop with dark charcoal outline."""
    c_era = _canonical_era(era)
    f = float(facing)
    sw = max(2, int(round(2.4 * s)))

    if c_era == "Stone Age":
        if job == "Forager":
            # Tiny woven berry basket filled with crimson/indigo berries
            bx, by = hx + f * 3.8 * s, hy + 1.5 * s
            rx, ry = 4.6 * s, 3.6 * s
            draw.pieslice((bx - rx, by - ry, bx + rx, by + ry), 0, 180, fill=(198, 146, 72), outline=_CHIBI_OUTLINE, width=ow)
            draw.arc((bx - rx * 0.78, by - ry * 1.4, bx + rx * 0.78, by + ry * 0.4), 180, 360, fill=_CHIBI_OUTLINE, width=max(1, ow))
            for dx, dy, bc in ((-2.0, -0.5, (226, 56, 68)), (0.2, -1.3, (112, 82, 214)), (2.1, -0.4, (226, 56, 68))):
                br = max(1.3, 1.55 * s)
                draw.ellipse((bx + dx * s - br, by + dy * s - br, bx + dx * s + br, by + dy * s + br), fill=bc)
        elif job == "Builder":
            # Chunky wooden mallet / club
            tx, ty = hx + f * 4.8 * s, hy - 9.2 * s
            _draw_outlined_line(draw, (hx - f * 1.0 * s, hy + 2.2 * s), (tx, ty), (132, 86, 44), sw, max(1, ow - 1))
            draw.rounded_rectangle(
                (tx - 4.4 * s, ty - 2.9 * s, tx + 4.4 * s, ty + 2.9 * s),
                radius=max(1, int(2 * s)), fill=(156, 108, 60), outline=_CHIBI_OUTLINE, width=ow,
            )
        elif job == "Guard":
            # Wooden spear with grey flint arrowhead
            bx, by = hx - f * 2.0 * s, hy + 6.5 * s
            tx, ty = hx + f * 4.2 * s, hy - 14.5 * s
            _draw_outlined_line(draw, (bx, by), (tx, ty), (124, 80, 40), max(2, int(round(2.0 * s))), max(1, ow - 1))
            draw.polygon(
                [
                    (tx + f * 1.6 * s, ty - 5.5 * s),
                    (tx - f * 2.4 * s, ty + 0.5 * s),
                    (tx + f * 3.2 * s, ty + 1.2 * s),
                ],
                fill=(188, 194, 202), outline=_CHIBI_OUTLINE, width=max(1, ow - 1),
            )
        elif job == "Scholar":
            # Glowing mini torch with flickering radial glow & flame dot
            tx, ty = hx + f * 3.8 * s, hy - 9.5 * s
            _draw_outlined_line(draw, (hx, hy + 2.5 * s), (tx, ty), (118, 72, 36), max(2, int(round(2.1 * s))), max(1, ow - 1))
            flk = 1.0 + 0.22 * math.sin(t_s * 16.0 + cid)
            _draw_radial_glow(draw, tx, ty - 2.0 * s, 9.5 * s * flk, (255, 162, 46), 125)
            fr = 3.2 * s * flk
            draw.polygon(
                [(tx - fr, ty + 0.5 * s), (tx, ty - fr * 1.9), (tx + fr, ty + 0.5 * s)],
                fill=(255, 126, 32), outline=_CHIBI_OUTLINE, width=max(1, ow - 1),
            )
            ir = max(1.2, 1.5 * s * flk)
            draw.ellipse((tx - ir, ty - ir * 1.6, tx + ir, ty + ir * 0.2), fill=(255, 240, 126))
        else:
            # Farmer: angled wooden digging stick
            _draw_outlined_line(
                draw, (hx - f * 1.5 * s, hy - 8.5 * s), (hx + f * 6.0 * s, hy + 6.5 * s),
                (142, 96, 52), max(2, int(round(2.1 * s))), max(1, ow - 1),
            )
        return

    if c_era == "Bronze & Iron Age":
        if job == "Guard":
            # Round bronze shield + spear
            _draw_outlined_line(draw, (hx - f * 1.0 * s, hy + 6.0 * s), (hx + f * 3.5 * s, hy - 14.0 * s), (126, 84, 44), max(2, int(round(1.9 * s))), 1)
            sr = 4.6 * s
            draw.ellipse((hx + f * 2.2 * s - sr, hy - sr, hx + f * 2.2 * s + sr, hy + sr), fill=(214, 164, 62), outline=_CHIBI_OUTLINE, width=ow)
            draw.ellipse((hx + f * 2.2 * s - 1.5 * s, hy - 1.5 * s, hx + f * 2.2 * s + 1.5 * s, hy + 1.5 * s), fill=(246, 214, 118))
        elif job in ("Forager", "Farmer"):
            # Terracotta clay amphora
            ax, ay = hx + f * 3.4 * s, hy + 0.5 * s
            draw.ellipse((ax - 3.4 * s, ay - 4.0 * s, ax + 3.4 * s, ay + 4.4 * s), fill=(196, 102, 64), outline=_CHIBI_OUTLINE, width=ow)
            draw.rectangle((ax - 1.8 * s, ay - 6.0 * s, ax + 1.8 * s, ay - 3.2 * s), fill=(214, 118, 76), outline=_CHIBI_OUTLINE, width=max(1, ow - 1))
        elif job == "Builder":
            # Chisel / bronze hammer
            tx, ty = hx + f * 4.5 * s, hy - 8.5 * s
            _draw_outlined_line(draw, (hx, hy + 2.0 * s), (tx, ty), (124, 80, 42), sw, 1)
            draw.rectangle((tx - 4.0 * s, ty - 2.4 * s, tx + 4.0 * s, ty + 2.4 * s), fill=(208, 158, 68), outline=_CHIBI_OUTLINE, width=ow)
        else:
            # Rolled parchment scroll with crimson ribbon
            sx_p, sy_p = hx + f * 3.6 * s, hy - 1.2 * s
            draw.rounded_rectangle((sx_p - 2.6 * s, sy_p - 4.8 * s, sx_p + 2.6 * s, sy_p + 4.8 * s), radius=max(1, int(1.5 * s)), fill=(244, 232, 198), outline=_CHIBI_OUTLINE, width=ow)
            draw.line((sx_p - 2.2 * s, sy_p, sx_p + 2.2 * s, sy_p), fill=(198, 52, 48), width=max(2, int(1.8 * s)))
        return

    if c_era == "Medieval & Renaissance":
        if job == "Guard":
            # Iron sword + heater shield
            tx, ty = hx + f * 4.5 * s, hy - 13.0 * s
            _draw_outlined_line(draw, (hx, hy), (tx, ty), (206, 214, 224), max(2, int(round(2.4 * s))), 1)
            draw.line((hx - f * 2.5 * s, hy - 2.5 * s, hx + f * 3.5 * s, hy - 1.0 * s), fill=(226, 182, 64), width=max(2, int(2.2 * s)))
            draw.polygon([(hx - f * 1.0 * s, hy - 2.5 * s), (hx + f * 5.0 * s, hy - 2.5 * s), (hx + f * 5.0 * s, hy + 2.8 * s), (hx + f * 2.0 * s, hy + 6.2 * s), (hx - f * 1.0 * s, hy + 2.8 * s)], fill=(74, 118, 196), outline=_CHIBI_OUTLINE, width=ow)
        elif job == "Builder":
            tx, ty = hx + f * 4.4 * s, hy - 8.5 * s
            _draw_outlined_line(draw, (hx, hy + 2.0 * s), (tx, ty), (118, 76, 38), sw, 1)
            draw.rectangle((tx - 4.2 * s, ty - 2.6 * s, tx + 4.2 * s, ty + 2.6 * s), fill=(166, 174, 184), outline=_CHIBI_OUTLINE, width=ow)
        elif job == "Scholar":
            bx, by = hx + f * 3.8 * s, hy - 0.5 * s
            draw.rectangle((bx - 4.0 * s, by - 3.8 * s, bx + 4.0 * s, by + 3.8 * s), fill=(142, 52, 48), outline=_CHIBI_OUTLINE, width=ow)
            draw.rectangle((bx - 2.4 * s, by - 2.6 * s, bx + 2.4 * s, by + 2.4 * s), fill=(248, 240, 214))
        else:
            # Golden wheat sheaf
            wx, wy = hx + f * 3.8 * s, hy - 1.5 * s
            draw.polygon([(wx - 3.6 * s, wy - 7.0 * s), (wx + 3.6 * s, wy - 7.0 * s), (wx + 2.2 * s, wy + 5.5 * s), (wx - 2.2 * s, wy + 5.5 * s)], fill=(238, 194, 62), outline=_CHIBI_OUTLINE, width=ow)
            draw.line((wx - 2.6 * s, wy + 0.5 * s, wx + 2.6 * s, wy + 0.5 * s), fill=(176, 86, 42), width=max(2, int(1.8 * s)))
        return

    if c_era == "Industrial & Modern":
        if job in ("Builder", "Engineer"):
            tx, ty = hx + f * 4.5 * s, hy - 8.5 * s
            _draw_outlined_line(draw, (hx, hy + 2.0 * s), (tx, ty), (184, 194, 206), max(2, int(round(2.4 * s))), 1)
            draw.pieslice((tx - 3.6 * s, ty - 3.6 * s, tx + 3.6 * s, ty + 3.6 * s), 45, 315, fill=(194, 204, 216), outline=_CHIBI_OUTLINE, width=max(1, ow - 1))
        else:
            bx, by = hx + f * 3.8 * s, hy + 1.8 * s
            draw.rounded_rectangle((bx - 4.4 * s, by - 3.2 * s, bx + 4.4 * s, by + 3.4 * s), radius=max(1, int(1.5 * s)), fill=(108, 68, 42), outline=_CHIBI_OUTLINE, width=ow)
            draw.rectangle((bx - 1.2 * s, by - 0.8 * s, bx + 1.2 * s, by + 0.8 * s), fill=GOLD_HIGHLIGHT)
        return

    # Space Age: glowing holo-tablet or energy tool
    if job in ("Scholar", "Farmer", "Forager"):
        tx, ty = hx + f * 4.0 * s, hy - 1.0 * s
        draw.rounded_rectangle((tx - 3.8 * s, ty - 4.6 * s, tx + 3.8 * s, ty + 4.6 * s), radius=max(1, int(1.5 * s)), fill=(56, 74, 98), outline=_CHIBI_OUTLINE, width=ow)
        draw.rectangle((tx - 2.4 * s, ty - 3.2 * s, tx + 2.4 * s, ty + 2.8 * s), fill=(96, 242, 255))
    else:
        tx, ty = hx + f * 4.6 * s, hy - 9.2 * s
        _draw_outlined_line(draw, (hx, hy + 2.0 * s), (tx, ty), (176, 196, 218), max(2, int(round(2.3 * s))), 1)
        _draw_radial_glow(draw, tx, ty, 7.5 * s, (86, 240, 255), 115)
        draw.ellipse((tx - 2.8 * s, ty - 2.8 * s, tx + 2.8 * s, ty + 2.8 * s), fill=(164, 252, 255), outline=_CHIBI_OUTLINE, width=max(1, ow - 1))


def spotlight_pop_scale(beat_elapsed_s: float, beat_duration_s: float) -> float:
    """Elastic spotlight pop: 1.0x -> 1.40x -> 1.28x over 0.30s, hold 1.28x, ease back to 1.0x over final 0.25s."""
    if beat_duration_s <= 0.0 or beat_elapsed_s < 0.0 or beat_elapsed_s > beat_duration_s:
        return 1.0
    in_dur = min(0.30, beat_duration_s * 0.45)
    out_dur = min(0.25, beat_duration_s * 0.40)
    if beat_elapsed_s < in_dur:
        peak_t = in_dur * 0.60  # 0.18s peak on standard 0.30s pop-in
        if beat_elapsed_s <= peak_t:
            u = _clamp(beat_elapsed_s / max(1e-5, peak_t), 0.0, 1.0)
            e = 1.0 - (1.0 - u) ** 3
            return 1.0 + 0.40 * e
        u = _clamp((beat_elapsed_s - peak_t) / max(1e-5, in_dur - peak_t), 0.0, 1.0)
        return 1.40 - 0.12 * _ease_in_out_cubic(u)
    remaining = beat_duration_s - beat_elapsed_s
    if remaining < out_dur:
        u = _clamp(remaining / max(1e-5, out_dur), 0.0, 1.0)
        return 1.0 + 0.28 * _ease_in_out_cubic(u)
    return 1.28


def _draw_chibi_citizen(
    draw: ImageDraw.ImageDraw,
    sx: float,
    sy: float,
    zoom: float,
    w: dict[str, Any],
    era: str,
    fidx: int,
    t_s: float,
    facing: int,
    is_spotlighted: bool = False,
    show_new_glint: bool = False,
    has_clothes: bool = True,
    has_props: bool = True,
    has_fire: bool = True,
    is_moving: bool = True,
    scale_mult: float = 1.0,
    is_waving: bool = False,
    show_spotlight_ring: bool = False,
    draw_ground_shadow: bool = True,
    show_leader_aura: bool = True,
    steady_scale_mult: float = 1.0,
) -> float:
    """Draws a chunky 2.5D chibi citizen (~30–34px tall @ 1.0x) and returns a steady non-bouncing top Y."""
    c_era = _canonical_era(era)
    cid = w["id"]
    rank = w["rank"]
    job = w["job"]
    eff_facing = 1 if is_waving else facing
    f = float(eff_facing)
    base_scale = 1.12 if (w["is_veteran"] and (has_clothes or rank == 1)) else 1.0
    s = max(0.75, zoom) * base_scale * max(0.5, scale_mult)
    ow = max(2, int(round(2.0 * min(1.65, s))))

    if is_moving and not is_waving:
        # Bouncy squash-and-stretch stroll cycle matched to gentle walking speed
        p = fidx * 0.24 + cid * 1.7
        sin_p = math.sin(p)
        hop_n = abs(sin_p)
        hop_y = hop_n * 3.6 * s
        sq = max(0.0, 1.0 - hop_n * 3.6)
        wx_stretch = 1.0 + 0.06 * sq
        wy_stretch = 1.0 - 0.06 * sq
        sway_x = math.cos(p) * 0.9 * s
    else:
        # Stationary working / frozen spotlight: gentle idle breathing bob only, zero X/Y drift
        p = t_s * 3.2 + cid * 1.7
        sin_p = math.sin(p) * 0.35
        idle_b = 0.5 + 0.5 * math.sin(p)
        hop_n = idle_b * 0.18
        hop_y = idle_b * 1.2 * s
        wx_stretch = 1.0 + 0.024 * (1.0 - idle_b)
        wy_stretch = 1.0 - 0.024 * (1.0 - idle_b)
        sway_x = 0.0

    # 1. Pulsing bright gold/white highlight ring beneath actively spotlighted citizen
    if show_spotlight_ring:
        sp_pulse = 0.5 + 0.5 * math.sin(t_s * 7.2)
        grx = (22.5 + 3.5 * sp_pulse) * s
        gry = grx * 0.48
        draw.ellipse((sx - grx, sy - gry, sx + grx, sy + gry), fill=(255, 224, 102, int(56 + 38 * sp_pulse)))
        orx = (20.5 + 4.8 * sp_pulse) * s
        ory = orx * 0.48
        draw.ellipse((sx - orx, sy - ory, sx + orx, sy + ory), outline=(*GOLD_HIGHLIGHT, int(195 + 60 * sp_pulse)), width=max(3, int(round(3.1 * s))))
        irx = (15.0 + 2.0 * sp_pulse) * s
        iry = irx * 0.47
        draw.ellipse((sx - irx, sy - iry, sx + irx, sy + iry), outline=(255, 252, 236, int(215 + 40 * sp_pulse)), width=max(2, int(round(2.0 * s))))
    elif show_leader_aura and rank == 1:
        # Subtle pulsing golden ground aura ring under #1 Ranked Leader
        pulse = 0.5 + 0.5 * math.sin(t_s * 5.2)
        arx = (15.5 + 4.0 * pulse) * s
        ary = arx * 0.48
        draw.ellipse((sx - arx, sy - ary, sx + arx, sy + ary), outline=(*GOLD_HIGHLIGHT, int(115 + 100 * pulse)), width=max(2, int(2.4 * s)))
        irx = 12.2 * s
        iry = irx * 0.46
        draw.ellipse((sx - irx, sy - iry, sx + irx, sy + iry), fill=(255, 213, 79, 44))

    # 2. Ground contact shadow directly under the feet: rgba(20, 15, 10, 90)
    if draw_ground_shadow:
        sh_scale = 1.0 - 0.16 * hop_n
        sh_rx = 9.8 * s * sh_scale
        sh_ry = 4.3 * s * sh_scale
        draw.ellipse((sx - sh_rx, sy - sh_ry, sx + sh_rx, sy + sh_ry), fill=_CHIBI_SHADOW)

    cx = sx + sway_x
    body_bot = sy - 2.4 * s - hop_y
    torso_h = 12.8 * s * wy_stretch
    torso_hw = 7.6 * s * wx_stretch
    body_top = body_bot - torso_h

    # 3. Flowing colored cape behind torso for Top 3 & veterans (unlocked once `clothes` exist on Day 3+)
    if w["is_veteran"] and has_clothes:
        cape_sway = math.sin(p * 0.85) * (2.6 if (is_moving and not is_waving) else 1.2) * s
        cape_pts = [
            (cx - f * 2.5 * s, body_top + 1.8 * s),
            (cx + f * 3.2 * s, body_top + 2.2 * s),
            (cx - f * (10.5 * s) + cape_sway, body_bot + 1.8 * s),
            (cx - f * (12.8 * s) + cape_sway, body_bot - 1.2 * s),
        ]
        draw.polygon(cape_pts, fill=w["cape_color"], outline=_CHIBI_OUTLINE, width=ow)

    # 4. Alternating tiny foot dots with charcoal outline (planted cleanly when working/frozen)
    anim_walk = is_moving and not is_waving
    stride_x = (sin_p * 3.0 * s) if anim_walk else 0.0
    foot_l_lift = (max(0.0, -sin_p) * 2.0 * s) if anim_walk else 0.0
    foot_r_lift = (max(0.0, sin_p) * 2.0 * s) if anim_walk else 0.0
    frx, fry = 2.8 * s, 2.0 * s
    if not has_clothes and c_era == "Stone Age":
        foot_col = tuple(max(0, ch - 18) for ch in w["skin"])
    else:
        foot_col = (58, 44, 34) if c_era != "Space Age" else (82, 98, 122)
    fx_l = sx - 3.3 * s - stride_x
    fy_l = sy - 1.2 * s - foot_l_lift
    fx_r = sx + 3.3 * s + stride_x
    fy_r = sy - 1.2 * s - foot_r_lift
    draw.ellipse((fx_l - frx, fy_l - fry, fx_l + frx, fy_l + fry), fill=foot_col, outline=_CHIBI_OUTLINE, width=ow)
    draw.ellipse((fx_r - frx, fy_r - fry, fx_r + frx, fy_r + fry), fill=foot_col, outline=_CHIBI_OUTLINE, width=ow)

    # 5. Back hand (opposite facing direction; holds any era prop/torch when right arm is raised waving!)
    hand_r = 2.6 * s
    bhx = cx - f * (torso_hw + 0.6 * s)
    bhy = body_top + torso_h * 0.56 - sin_p * 1.4 * s
    if is_waving:
        if has_props:
            _draw_chibi_prop(draw, bhx, bhy, -eff_facing, s, ow, c_era, job, t_s, cid)
        elif has_fire and rank == 1 and c_era == "Stone Age":
            _draw_chibi_prop(draw, bhx, bhy, -eff_facing, s, ow, "Stone Age", "Scholar", t_s, cid)
    draw.ellipse((bhx - hand_r, bhy - hand_r, bhx + hand_r, bhy + hand_r), fill=w["skin"], outline=_CHIBI_OUTLINE, width=ow)

    # 6. Chunky rounded torso: minimal cave loincloth on Days 1-2 (`not has_clothes`), era tunic on Day 3+
    oidx = w["outfit_idx"]
    sleeve_col = w["skin"]
    if not has_clothes and c_era == "Stone Age":
        draw.rounded_rectangle(
            (cx - torso_hw, body_top, cx + torso_hw, body_bot),
            radius=max(3, int(round(4.6 * s))),
            fill=w["skin"], outline=_CHIBI_OUTLINE, width=ow,
        )
        # Wrapped rough-leather waist loincloth covering bottom ~46% of torso (no fur tunic yet!)
        waist_y = body_bot - torso_h * 0.48
        cloth_col = (118, 78, 44) if (oidx % 2 == 0) else (98, 66, 38)
        draw.rounded_rectangle(
            (cx - torso_hw, waist_y, cx + torso_hw, body_bot),
            radius=max(2, int(round(3.0 * s))),
            fill=cloth_col, outline=_CHIBI_OUTLINE, width=max(1, ow - 1),
        )
        draw.line((cx - torso_hw + 1, waist_y, cx + torso_hw - 1, waist_y), fill=(62, 40, 22), width=max(2, int(round(1.9 * s))))
    else:
        if c_era == "Stone Age":
            tunic = _STONE_AGE_TUNICS[oidx]
        elif c_era == "Bronze & Iron Age":
            tunic = _BRONZE_AGE_TUNICS[oidx]
        elif c_era == "Medieval & Renaissance":
            tunic = _MEDIEVAL_TUNICS[oidx]
        elif c_era == "Industrial & Modern":
            tunic = _INDUSTRIAL_COATS[oidx]
        else:
            tunic = _SPACE_SUITS[oidx]
        sleeve_col = tunic

        draw.rounded_rectangle(
            (cx - torso_hw, body_top, cx + torso_hw, body_bot),
            radius=max(3, int(round(4.6 * s))),
            fill=tunic, outline=_CHIBI_OUTLINE, width=ow,
        )

        # Era-specific outfit detailing on chest
        if c_era == "Stone Age":
            # Diagonal fur/leather sash strap across chest
            draw.line(
                (cx - f * (torso_hw * 0.68), body_top + 1.5 * s, cx + f * (torso_hw * 0.68), body_bot - 1.6 * s),
                fill=(74, 46, 26), width=max(2, int(round(2.4 * s))),
            )
            # Subtle warm fur trim accent on bottom hem
            draw.line((cx - torso_hw * 0.72, body_bot - 1.8 * s, cx + torso_hw * 0.72, body_bot - 1.8 * s), fill=(232, 212, 176), width=max(1, int(round(1.6 * s))))
        elif c_era == "Bronze & Iron Age":
            by_b = body_bot - torso_h * 0.34
            draw.line((cx - torso_hw + 1, by_b, cx + torso_hw - 1, by_b), fill=(92, 58, 32), width=max(2, int(round(2.2 * s))))
            draw.rectangle((cx + f * 0.8 * s - 2.3 * s, by_b - 1.8 * s, cx + f * 0.8 * s + 2.3 * s, by_b + 1.8 * s), fill=(228, 178, 62), outline=_CHIBI_OUTLINE, width=1)
        elif c_era == "Medieval & Renaissance":
            # Colored tabard strip indicating job color
            tw_t = torso_hw * 0.48
            draw.rectangle((cx - tw_t, body_top + 1.0 * s, cx + tw_t, body_bot - 1.0 * s), fill=w["color"], outline=_CHIBI_OUTLINE, width=max(1, ow - 1))
        elif c_era == "Industrial & Modern":
            # Overall straps / coat collar + brass buttons
            draw.line((cx - 3.0 * s, body_top + 1.0 * s, cx - 3.0 * s, body_bot - 2.0 * s), fill=w["color"], width=max(2, int(round(1.8 * s))))
            draw.line((cx + 3.0 * s, body_top + 1.0 * s, cx + 3.0 * s, body_bot - 2.0 * s), fill=w["color"], width=max(2, int(round(1.8 * s))))
            draw.ellipse((cx - 3.7 * s, body_top + 4.8 * s, cx - 2.1 * s, body_top + 6.4 * s), fill=GOLD_HIGHLIGHT)
            draw.ellipse((cx + 2.1 * s, body_top + 4.8 * s, cx + 3.7 * s, body_top + 6.4 * s), fill=GOLD_HIGHLIGHT)
        else:
            # Space Age sleek glowing jumpsuit stripe
            draw.line((cx - torso_hw + 2, body_top + torso_h * 0.42, cx + torso_hw - 2, body_top + torso_h * 0.42), fill=(86, 238, 255), width=max(2, int(round(2.4 * s))))

    # 7. Oversized round chibi head (~50% of total height!)
    head_rx = 8.4 * s * wx_stretch
    head_ry = 8.0 * s * wy_stretch
    head_cy = body_top - head_ry * 0.80
    head_top = head_cy - head_ry

    # Back ponytail / bun silhouette when hair_style == 2 (drawn behind head for natural overlap)
    h_style = w["hair_style"]
    h_col = w["hair_color"]
    if h_style == 2 and cid % 2 == 1:
        px_b = cx - f * (head_rx + 1.8 * s)
        py_b = head_cy - 1.2 * s
        pr = 3.8 * s
        draw.ellipse((px_b - pr, py_b - pr, px_b + pr, py_b + pr), fill=h_col, outline=_CHIBI_OUTLINE, width=ow)

    draw.ellipse(
        (cx - head_rx, head_cy - head_ry, cx + head_rx, head_cy + head_ry),
        fill=w["skin"], outline=_CHIBI_OUTLINE, width=ow,
    )

    # Expressive directional eyes (#1A1A1A) — cheerful happy ^ ^ arcs + smile when waving!
    eye_shift = f * 2.2 * s
    eye_y = head_cy + 1.0 * s
    if is_waving:
        arc_rx = max(1.6, 1.95 * s)
        arc_ry = max(1.4, 1.75 * s)
        eye_w = max(2, int(round(1.9 * s)))
        for side in (-1.0, 1.0):
            ex = cx + eye_shift + side * 2.9 * s
            draw.arc((ex - arc_rx, eye_y - arc_ry * 0.9, ex + arc_rx, eye_y + arc_ry * 1.1), 195, 345, fill=_CHIBI_EYE, width=eye_w)
        # Cheerful open smile cue right between rosy cheeks
        mx = cx + eye_shift
        my = eye_y + 2.35 * s
        mrx = max(1.9, 2.35 * s)
        mry = max(1.3, 1.85 * s)
        if s >= 1.55:
            draw.pieslice((mx - mrx, my - mry * 0.7, mx + mrx, my + mry * 1.0), 0, 180, fill=(208, 74, 82), outline=_CHIBI_EYE, width=max(1, int(round(1.1 * s))))
        else:
            draw.arc((mx - mrx, my - mry * 0.7, mx + mrx, my + mry * 0.95), 15, 165, fill=_CHIBI_EYE, width=max(2, int(round(1.5 * s))))
    else:
        eye_rx = max(1.2, 1.35 * s)
        eye_ry = max(1.6, 2.0 * s)
        for side in (-1.0, 1.0):
            ex = cx + eye_shift + side * 2.9 * s
            draw.ellipse((ex - eye_rx, eye_y - eye_ry, ex + eye_rx, eye_y + eye_ry), fill=_CHIBI_EYE)
            hl_r = max(0.85, 0.72 * s)
            hx_e = ex - 0.35 * s + f * 0.25 * s
            hy_e = eye_y - 0.75 * s
            draw.ellipse((hx_e - hl_r, hy_e - hl_r, hx_e + hl_r, hy_e + hl_r), fill=(255, 255, 255, 245))

    # Subtle rosy cheek dots on spotlighted / waving citizens
    if is_spotlighted or is_waving:
        crx, cry = (1.9 * s, 1.2 * s) if is_waving else (1.65 * s, 1.05 * s)
        cy_ck = eye_y + 2.3 * s
        cheek_a = 168 if is_waving else 138
        for side in (-1.0, 1.0):
            ckx = cx + eye_shift + side * 4.5 * s
            draw.ellipse((ckx - crx, cy_ck - cry, ckx + crx, cy_ck + cry), fill=(242, 114, 122, cheek_a))

    # Space Age sleek visor stripe across the eyes
    if c_era == "Space Age":
        vx0 = cx + eye_shift - 6.0 * s
        vx1 = cx + eye_shift + 6.0 * s
        draw.rounded_rectangle((vx0, eye_y - 2.6 * s, vx1, eye_y + 2.2 * s), radius=max(1, int(2 * s)), fill=(78, 224, 248, 175), outline=_CHIBI_OUTLINE, width=max(1, ow - 1))
        draw.line((vx0 + 1.6 * s, eye_y - 1.1 * s, vx0 + 4.4 * s, eye_y - 1.1 * s), fill=(255, 255, 255, 210), width=max(1, int(1.2 * s)))

    top_y = head_top

    # Deterministic hair / head styles (4 silhouettes) or Medieval Guard helmet cap
    if c_era == "Medieval & Renaissance" and job == "Guard" and rank != 1:
        draw.pieslice((cx - head_rx * 1.04, head_cy - head_ry * 1.12, cx + head_rx * 1.04, head_cy + head_ry * 0.65), 185, 355, fill=(168, 178, 190), outline=_CHIBI_OUTLINE, width=ow)
        draw.rectangle((cx + eye_shift - 1.1 * s, head_cy - 2.5 * s, cx + eye_shift + 1.1 * s, head_cy + 1.8 * s), fill=(152, 162, 174), outline=_CHIBI_OUTLINE, width=1)
        top_y = head_cy - head_ry * 1.12
    elif h_style == 0:
        draw.pieslice((cx - head_rx * 1.02, head_cy - head_ry * 1.08, cx + head_rx * 1.02, head_cy + head_ry * 0.55), 188, 352, fill=h_col, outline=_CHIBI_OUTLINE, width=ow)
        top_y = head_cy - head_ry * 1.08
    elif h_style == 1:
        draw.pieslice((cx - head_rx * 1.0, head_cy - head_ry * 1.02, cx + head_rx * 1.0, head_cy + head_ry * 0.45), 192, 348, fill=h_col, outline=_CHIBI_OUTLINE, width=ow)
        draw.polygon(
            [
                (cx - 5.2 * s, head_top + 2.2 * s),
                (cx - 4.0 * s, head_top - 4.2 * s),
                (cx - 1.0 * s, head_top + 0.5 * s),
                (cx + 0.8 * s, head_top - 5.4 * s),
                (cx + 3.2 * s, head_top + 0.6 * s),
                (cx + 5.6 * s, head_top - 3.4 * s),
                (cx + 5.5 * s, head_top + 2.6 * s),
            ],
            fill=h_col, outline=_CHIBI_OUTLINE, width=ow,
        )
        top_y = head_top - 5.4 * s
    elif h_style == 2:
        draw.pieslice((cx - head_rx * 1.02, head_cy - head_ry * 1.05, cx + head_rx * 1.02, head_cy + head_ry * 0.48), 190, 350, fill=h_col, outline=_CHIBI_OUTLINE, width=ow)
        if cid % 2 == 0:
            br = 3.7 * s
            draw.ellipse((cx - br, head_top - br * 1.45, cx + br, head_top + br * 0.55), fill=h_col, outline=_CHIBI_OUTLINE, width=ow)
            top_y = head_top - br * 1.45
        else:
            top_y = head_cy - head_ry * 1.05
    else:
        draw.arc((cx - head_rx * 0.52, head_top + 1.5 * s, cx + head_rx * 0.25, head_top + 5.2 * s), 200, 315, fill=(255, 255, 255, 110), width=max(1, int(1.4 * s)))
        by_h = head_cy - 3.3 * s
        draw.line((cx - head_rx * 0.94, by_h, cx + head_rx * 0.94, by_h), fill=_CHIBI_OUTLINE, width=max(3, int(round(3.4 * s))))
        draw.line((cx - head_rx * 0.90, by_h, cx + head_rx * 0.90, by_h), fill=w["band_color"], width=max(2, int(round(2.0 * s))))
        draw.line((cx - f * head_rx * 0.92, by_h, cx - f * (head_rx + 3.6 * s), by_h + 2.8 * s), fill=w["band_color"], width=max(2, int(round(1.8 * s))))

    # 8. #1 Ranked Leader: gold headband on Days 1-2, full 5-feather Chief Headdress on Day 3+, or 3-point gold crown!
    if rank == 1:
        if c_era == "Stone Age":
            band_y = head_top + 2.4 * s
            if has_clothes:
                feather_cols = ((220, 62, 54), (255, 213, 79), (248, 242, 224), (255, 213, 79), (58, 196, 184))
                for idx_f, ang_deg in enumerate((-56, -28, 0, 28, 56)):
                    rad = math.radians(ang_deg - 90)
                    flen = (10.8 if ang_deg == 0 else (9.6 if abs(ang_deg) == 28 else 8.2)) * s
                    fx_b = cx + math.sin(math.radians(ang_deg)) * 5.2 * s
                    fy_b = band_y
                    fx_t = fx_b + math.cos(rad) * flen
                    fy_t = fy_b + math.sin(rad) * flen
                    nx, ny = -math.sin(rad) * 2.2 * s, math.cos(rad) * 2.2 * s
                    draw.polygon(
                        [(fx_b - nx * 0.6, fy_b - ny * 0.6), (fx_t, fy_t), (fx_b + nx * 0.6, fy_b + ny * 0.6)],
                        fill=feather_cols[idx_f], outline=_CHIBI_OUTLINE, width=max(1, ow - 1),
                    )
                top_y = min(top_y, band_y - 11.2 * s)
            draw.rounded_rectangle(
                (cx - head_rx * 0.96, band_y - 2.0 * s, cx + head_rx * 0.96, band_y + 2.2 * s),
                radius=max(1, int(1.5 * s)), fill=GOLD_HIGHLIGHT, outline=_CHIBI_OUTLINE, width=ow,
            )
            top_y = min(top_y, band_y - 2.4 * s)
        else:
            cy_cr = head_top + 1.2 * s
            draw.polygon(
                [
                    (cx - 6.6 * s, cy_cr),
                    (cx - 7.2 * s, cy_cr - 7.6 * s),
                    (cx - 2.6 * s, cy_cr - 3.6 * s),
                    (cx, cy_cr - 9.4 * s),
                    (cx + 2.6 * s, cy_cr - 3.6 * s),
                    (cx + 7.2 * s, cy_cr - 7.6 * s),
                    (cx + 6.6 * s, cy_cr),
                ],
                fill=GOLD_HIGHLIGHT, outline=_CHIBI_OUTLINE, width=ow,
            )
            draw.ellipse((cx - 1.3 * s, cy_cr - 3.4 * s, cx + 1.3 * s, cy_cr - 0.8 * s), fill=(224, 52, 56))
            top_y = min(top_y, cy_cr - 9.6 * s)

    # 9. Front (right) arm/hand: raised & waving smoothly when spotlighted (`sin(frame * 0.55) * 28 deg`), else resting with prop
    if is_waving:
        sh_x = cx + (torso_hw - 1.4 * s)
        sh_y = body_top + 2.6 * s
        wave_deg = math.sin(fidx * 0.55) * 28.0
        arm_rad = math.radians(-56.0 + wave_deg)
        arm_len = 13.0 * s
        mid_x = sh_x + math.cos(arm_rad) * (arm_len * 0.48)
        mid_y = sh_y + math.sin(arm_rad) * (arm_len * 0.48)
        whx = sh_x + math.cos(arm_rad) * arm_len
        why = sh_y + math.sin(arm_rad) * arm_len
        arm_w_out = max(4, int(round(5.6 * s)))
        arm_w_in = max(2, int(round(3.2 * s)))
        # Outlined plump raised arm (sleeve base + skin forearm + rounded waving hand)
        draw.line((sh_x, sh_y, whx, why), fill=_CHIBI_OUTLINE, width=arm_w_out)
        sh_r = 2.4 * s
        draw.ellipse((sh_x - sh_r, sh_y - sh_r, sh_x + sh_r, sh_y + sh_r), fill=sleeve_col, outline=_CHIBI_OUTLINE, width=max(1, ow - 1))
        draw.line((sh_x, sh_y, mid_x, mid_y), fill=sleeve_col, width=arm_w_in)
        draw.line((mid_x, mid_y, whx, why), fill=w["skin"], width=arm_w_in)
        wh_r = hand_r * 1.15
        draw.ellipse((whx - wh_r, why - wh_r, whx + wh_r, why + wh_r), fill=w["skin"], outline=_CHIBI_OUTLINE, width=ow)
        # Subtle golden-white motion accent arcs beside the raised waving hand
        mot = abs(math.cos(fidx * 0.55))
        if mot > 0.25:
            ma = int(130 + 110 * mot)
            mr = wh_r + 3.2 * s
            draw.arc((whx - mr, why - mr, whx + mr, why + mr), 312, 358, fill=(255, 246, 186, ma), width=max(1, int(round(1.5 * s))))
            draw.arc((whx - mr * 1.32, why - mr * 1.32, whx + mr * 1.32, why + mr * 1.32), 318, 352, fill=(*GOLD_HIGHLIGHT, int(ma * 0.78)), width=max(1, int(round(1.3 * s))))
    else:
        fhx = cx + f * (torso_hw + 0.5 * s)
        fhy = body_top + torso_h * 0.56 + sin_p * 1.4 * s
        if has_props:
            _draw_chibi_prop(draw, fhx, fhy, eff_facing, s, ow, c_era, job, t_s, cid)
        elif has_fire and rank == 1 and c_era == "Stone Age":
            _draw_chibi_prop(draw, fhx, fhy, eff_facing, s, ow, "Stone Age", "Scholar", t_s, cid)
        draw.ellipse((fhx - hand_r, fhy - hand_r, fhx + hand_r, fhy + hand_r), fill=w["skin"], outline=_CHIBI_OUTLINE, width=ow)

    # 10. Newly spawned citizen subtle bright 4-point sparkle/star glint near shoulder
    if show_new_glint:
        gl = 0.55 + 0.45 * math.sin(t_s * 10.5 + cid * 1.3)
        gx = cx - f * (head_rx + 3.0 * s)
        gy = body_top - 1.5 * s
        gr = (5.4 * gl) * s
        ga = int(175 + 75 * gl)
        draw.polygon(
            [(gx, gy - gr), (gx + gr * 0.34, gy - gr * 0.34), (gx + gr, gy), (gx + gr * 0.34, gy + gr * 0.34),
             (gx, gy + gr), (gx - gr * 0.34, gy + gr * 0.34), (gx - gr, gy), (gx - gr * 0.34, gy - gr * 0.34)],
            fill=(255, 246, 152, ga), outline=(30, 27, 24, int(ga * 0.8)), width=1,
        )

    return compute_steady_nameplate_y(sy, zoom, w["is_veteran"], has_clothes, rank, era, h_style, cid, scale_mult=steady_scale_mult)


WALKER_CYCLE_S = 6.0
WALKER_STROLL_S = 2.0
WALKER_SPEED_FACTOR = 0.35
ICE_SNOW_PARTICLE_COUNT = 56


def compute_steady_nameplate_y(
    sy: float,
    zoom: float,
    is_veteran: bool,
    has_clothes: bool,
    rank: int,
    era: str,
    hair_style: int,
    cid: int,
    scale_mult: float = 1.0,
) -> float:
    """Returns a strictly steady (non-bouncing) Y-offset above ground `sy` for floating nameplates & bubbles."""
    c_era = _canonical_era(era)
    base_scale = 1.12 if (is_veteran and (has_clothes or rank == 1)) else 1.0
    s = max(0.75, zoom) * base_scale * max(0.5, scale_mult)
    # Base rest head top (zero hop_y, zero squash/stretch wobble) plus constant max-hop clearance (3.8 * s).
    body_bot = sy - 2.4 * s
    body_top = body_bot - 12.8 * s
    head_ry = 8.0 * s
    head_cy = body_top - head_ry * 0.80
    head_top = head_cy - head_ry
    top = head_top - 0.8 * s
    if hair_style == 1:
        top = min(top, head_top - 5.4 * s)
    elif hair_style == 2 and cid % 2 == 0:
        top = min(top, head_top - 5.4 * s)
    if rank == 1:
        if c_era == "Stone Age":
            top = min(top, head_top - (8.8 if has_clothes else 0.4) * s)
        else:
            top = min(top, head_top - 8.4 * s)
    return top - 3.8 * s


def _eval_walker_cycle(
    eff_t: float,
    speed: float,
    phase_rad: float,
    cycle_offset_s: float,
) -> tuple[float, float, bool]:
    """Deterministic 6s staggered Stroll & Work cycle: 2s slow stroll, 4s stationary working (zero drift)."""
    shifted = max(0.0, eff_t) + cycle_offset_s
    cycle_idx = math.floor(shifted / WALKER_CYCLE_S)
    in_cycle = shifted - cycle_idx * WALKER_CYCLE_S
    if in_cycle < WALKER_STROLL_S:
        frac = in_cycle / WALKER_STROLL_S
        smooth_s = WALKER_STROLL_S * _ease_in_out_cubic(frac)
        walk_time = cycle_idx * WALKER_STROLL_S + smooth_s
        vel_factor = 6.0 * frac * (1.0 - frac)
        is_moving = True
    else:
        walk_time = (cycle_idx + 1.0) * WALKER_STROLL_S
        vel_factor = 0.0
        is_moving = False
    arg = walk_time * speed * math.pi + phase_rad
    u = 0.5 - 0.5 * math.cos(arg)
    du_dt = math.sin(arg) * vel_factor
    return u, du_dt, is_moving


def _build_wildlife_actors(
    day: int,
    season_name: str,
    has_dog_tamed: bool,
    districts: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Builds the deterministic Chunky Chibi wildlife roster (Earth Cave Era wildlife -> Day 8+ farm animals)."""
    if season_name != "Earth":
        return []
    actors: list[dict[str, Any]] = []
    if day <= 7:
        # 2 chunky Woolly Mammoths slowly roaming valley outskirts (Days 1-7 Cave Era only).
        actors.extend([
            {
                "species": "mammoth", "seed": 11,
                "hx": 875.0, "hy": 860.0, "tx": 965.0, "ty": 900.0,
                "cycle_s": 10.0, "move_s": 2.6, "speed": 0.055, "offset_s": 0.8,
            },
            {
                "species": "mammoth", "seed": 23,
                "hx": 1520.0, "hy": 1445.0, "tx": 1440.0, "ty": 1485.0,
                "cycle_s": 10.5, "move_s": 2.5, "speed": 0.050, "offset_s": 4.9,
            },
        ])
        # 3 small warm-tan grazing deer near grassy meadow & river edges (Days 1-7 Cave Era only).
        actors.extend([
            {
                "species": "deer", "seed": 31, "antlers": True,
                "hx": 950.0, "hy": 1335.0, "tx": 995.0, "ty": 1360.0,
                "cycle_s": 8.0, "move_s": 1.8, "speed": 0.070, "offset_s": 1.6,
            },
            {
                "species": "deer", "seed": 47, "antlers": False,
                "hx": 1465.0, "hy": 1150.0, "tx": 1510.0, "ty": 1175.0,
                "cycle_s": 8.5, "move_s": 1.7, "speed": 0.065, "offset_s": 5.2,
            },
            {
                "species": "deer", "seed": 59, "antlers": False,
                "hx": 1065.0, "hy": 1575.0, "tx": 1120.0, "ty": 1565.0,
                "cycle_s": 9.0, "move_s": 1.9, "speed": 0.062, "offset_s": 3.1,
            },
        ])
        # 2 grey wild wolves prowling slowly near the outer perimeter of the dark cave on Days 1-2 only!
        if not has_dog_tamed and day <= 2:
            actors.extend([
                {
                    "species": "wolf", "seed": 71,
                    "hx": float(CAVE_X - 205.0), "hy": float(CAVE_Y + 46.0),
                    "tx": float(CAVE_X - 150.0), "ty": float(CAVE_Y + 118.0),
                    "cycle_s": 7.0, "move_s": 2.8, "speed": 0.095, "offset_s": 0.4,
                },
                {
                    "species": "wolf", "seed": 83,
                    "hx": float(CAVE_X + 198.0), "hy": float(CAVE_Y + 58.0),
                    "tx": float(CAVE_X + 148.0), "ty": float(CAVE_Y + 128.0),
                    "cycle_s": 7.2, "move_s": 2.6, "speed": 0.090, "offset_s": 3.6,
                },
            ])
    else:
        # Day 8+ (Bronze Age onward): swap Stone Age mammoths & deer for 3 farm sheep/oxen near fields/granary.
        farm_d = next(
            (d for d in districts if any(k in str(d.get("tag") or "").upper() for k in ("FARM", "MILL", "HUNT"))),
            None,
        )
        fx, fy = (float(farm_d["x"]), float(farm_d["y"])) if farm_d else (float(PLAZA_X - 310.0), float(PLAZA_Y + 265.0))
        actors.extend([
            {
                "species": "sheep", "seed": 101,
                "hx": fx - 54.0, "hy": fy + 76.0, "tx": fx - 14.0, "ty": fy + 86.0,
                "cycle_s": 8.0, "move_s": 1.8, "speed": 0.065, "offset_s": 1.2,
            },
            {
                "species": "sheep", "seed": 113,
                "hx": fx + 46.0, "hy": fy + 72.0, "tx": fx + 84.0, "ty": fy + 62.0,
                "cycle_s": 8.4, "move_s": 1.7, "speed": 0.060, "offset_s": 4.6,
            },
            {
                "species": "ox", "seed": 127,
                "hx": float(PLAZA_X + 265.0), "hy": float(PLAZA_Y + 145.0),
                "tx": float(PLAZA_X + 318.0), "ty": float(PLAZA_Y + 158.0),
                "cycle_s": 9.5, "move_s": 2.2, "speed": 0.052, "offset_s": 2.5,
            },
        ])
    return actors


def _build_solid_obstacles(
    citizens: list[dict[str, Any]],
    monuments: list[dict[str, Any]],
    trees: list[tuple[float, float, float, int]],
    has_huts: bool,
    has_fire: bool,
    has_colosseum: bool = False,
) -> list[tuple[float, float, float, float]]:
    """Builds elliptical ground-footprint obstacles `(ox, oy, rx, ry)` for collision-free movement."""
    obs: list[tuple[float, float, float, float]] = [
        # Central Rocky Cave cliff overhang (walkable dirt apron begins cleanly south of CAVE_Y + 46).
        (float(CAVE_X), float(CAVE_Y - 22.0), 124.0, 66.0),
    ]
    if has_fire:
        # Roaring central campfire stone pit (citizens & animals walk AROUND the fire, never through it!).
        obs.append((float(PLAZA_X), float(PLAZA_Y), 42.0, 28.0))
    if has_colosseum:
        obs.append((1585.0, 1345.0, 136.0, 88.0))
    if has_huts:
        for c in citizens[:850]:
            bx, by = float(c["x"]), float(c["y"])
            if math.hypot(bx - CAVE_X, by - CAVE_Y) < 180.0:
                continue
            if has_colosseum and math.hypot(bx - 1585.0, by - 1345.0) < 140.0:
                continue
            lvl = max(1, min(4, int(c.get("building_level", 1))))
            rx_b = 42.0 if lvl >= 3 else 35.0
            ry_b = 26.0 if lvl >= 3 else 21.0
            obs.append((bx, by - 6.0, rx_b, ry_b))
    for m in monuments:
        if str(m.get("kind")) == "original_cave":
            continue
        rmx, rmy = _resolve_monument_pos(m)
        obs.append((rmx, rmy - 4.0, 56.0, 34.0))
    for tx, ty, tsc, _ in trees:
        # Tree trunk + lower canopy footprint so animals and citizens steer cleanly around every tree.
        obs.append((float(tx), float(ty - 10.0), 19.0 * float(tsc) + 6.0, 13.0 * float(tsc) + 5.0))
    return obs


def is_point_clear_of_obstacles(
    x: float,
    y: float,
    obstacles: list[tuple[float, float, float, float]],
    erx: float = 0.0,
    ery: float = 0.0,
) -> bool:
    """Returns True if `(x, y)` lies strictly outside every elliptical obstacle `(ox, oy, rx, ry)`."""
    for ox, oy, rx, ry in obstacles:
        ax = rx + erx
        ay = ry + ery
        dx = x - ox
        if abs(dx) >= ax:
            continue
        dy = y - oy
        if abs(dy) >= ay:
            continue
        if (dx / ax) ** 2 + (dy / ay) ** 2 < 0.96:
            return False
    return True


def _push_point_clear(
    x: float,
    y: float,
    obstacles: list[tuple[float, float, float, float]],
    erx: float,
    ery: float,
    season_name: str,
    has_bridge: bool = False,
    max_iters: int = 8,
) -> tuple[float, float]:
    """Iteratively pushes `(x, y)` outside all solid obstacles and river banks (except the river bridge deck)."""
    px, py = float(x), float(y)
    check_river = season_name in ("Earth", "Frostpunk Ice Age")
    for _ in range(max_iters):
        moved = False
        for ox, oy, rx, ry in obstacles:
            ax = rx + erx
            ay = ry + ery
            dx = px - ox
            if abs(dx) >= ax:
                continue
            dy = py - oy
            if abs(dy) >= ay:
                continue
            nx = dx / ax
            ny = dy / ay
            d2 = nx * nx + ny * ny
            if d2 < 1.0:
                if d2 < 1e-6:
                    px = ox
                    py = oy + ay * 1.04
                else:
                    inv = 1.04 / math.sqrt(d2)
                    px = ox + dx * inv
                    py = oy + dy * inv
                moved = True
        if check_river and not (has_bridge and abs(px - PLAZA_X) <= 34.0):
            rcy = river_center_y(px)
            safe_r = 104.0 + ery
            if abs(py - rcy) < safe_r:
                py = (rcy - safe_r) if py <= rcy else (rcy + safe_r)
                moved = True
        px = _clamp(px, 60.0, WORLD_SIZE - 60.0)
        py = _clamp(py, 60.0, WORLD_SIZE - 60.0)
        if not moved:
            break
    return px, py


def _sample_polyline_path(path: list[tuple[float, float]], u: float) -> tuple[float, float, float]:
    """Samples normalized `u` in `[0, 1]` along a polyline, returning `(wx, wy, tangent_dx)`."""
    n = len(path)
    if n == 0:
        return float(PLAZA_X), float(PLAZA_Y), 1.0
    if n == 1:
        return path[0][0], path[0][1], 1.0
    uc = _clamp(u, 0.0, 1.0)
    pos = uc * (n - 1)
    idx = min(n - 2, int(pos))
    frac = pos - idx
    x0, y0 = path[idx]
    x1, y1 = path[idx + 1]
    return x0 + (x1 - x0) * frac, y0 + (y1 - y0) * frac, (x1 - x0)


def _build_safe_entity_path(
    hx: float,
    hy: float,
    tx: float,
    ty: float,
    obstacles: list[tuple[float, float, float, float]],
    erx: float,
    ery: float,
    season_name: str,
    has_bridge: bool = False,
    steps: int = 20,
    via: list[tuple[float, float]] | None = None,
) -> list[tuple[float, float]]:
    """Builds a smooth collision-free polyline from `(hx, hy)` to `(tx, ty)` avoiding all solid obstacles."""
    sx, sy = _push_point_clear(hx, hy, obstacles, erx, ery, season_name, has_bridge=has_bridge)
    ex, ey = _push_point_clear(tx, ty, obstacles, erx, ery, season_name, has_bridge=has_bridge)
    ctrl: list[tuple[float, float]] = [(sx, sy)]
    if via:
        for vx, vy in via:
            ctrl.append(_push_point_clear(vx, vy, obstacles, erx, ery, season_name, has_bridge=has_bridge))
    ctrl.append((ex, ey))

    # Resample control polyline uniformly by arc length.
    seg_lens: list[float] = []
    total_len = 0.0
    for i in range(len(ctrl) - 1):
        dl = math.hypot(ctrl[i + 1][0] - ctrl[i][0], ctrl[i + 1][1] - ctrl[i][1])
        seg_lens.append(dl)
        total_len += dl
    if total_len < 1e-3:
        return [(sx, sy), (sx, sy)]

    pts: list[tuple[float, float]] = []
    steps = max(4, steps)
    for k in range(steps + 1):
        target_d = (k / float(steps)) * total_len
        acc = 0.0
        px, py = ex, ey
        for i, dl in enumerate(seg_lens):
            if dl > 1e-6 and acc + dl >= target_d - 1e-6:
                f = _clamp((target_d - acc) / dl, 0.0, 1.0)
                px = ctrl[i][0] + (ctrl[i + 1][0] - ctrl[i][0]) * f
                py = ctrl[i][1] + (ctrl[i + 1][1] - ctrl[i][1]) * f
                break
            acc += dl
        pts.append((px, py))

    # Iterative obstacle deflection + gentle Laplacian smoothing for natural curved movement around houses & trees.
    for _ in range(4):
        pts = [
            _push_point_clear(px, py, obstacles, erx, ery, season_name, has_bridge=has_bridge, max_iters=6)
            for px, py in pts
        ]
        if len(pts) >= 3:
            smoothed = [pts[0]]
            for i in range(1, len(pts) - 1):
                smoothed.append((
                    0.25 * pts[i - 1][0] + 0.50 * pts[i][0] + 0.25 * pts[i + 1][0],
                    0.25 * pts[i - 1][1] + 0.50 * pts[i][1] + 0.25 * pts[i + 1][1],
                ))
            smoothed.append(pts[-1])
            pts = smoothed

    # Final hard projection guarantees zero vertices remain inside any obstacle.
    pts = [
        _push_point_clear(px, py, obstacles, erx, ery, season_name, has_bridge=has_bridge, max_iters=10)
        for px, py in pts
    ]
    return pts


def _build_safe_walker_path(
    hx: float,
    hy: float,
    tx: float,
    ty: float,
    obstacles: list[tuple[float, float, float, float]],
    season_name: str,
    has_huts: bool,
    has_fire: bool,
) -> list[tuple[float, float]]:
    """Routes citizens along open avenues/plaza lanes (Day 4+) or campfire arcs (Days 1-3) avoiding all roofs & fire."""
    via: list[tuple[float, float]] = []
    if not has_huts:
        if has_fire:
            mx, my = (hx + tx) * 0.5, (hy + ty) * 0.5
            df = math.hypot(mx - PLAZA_X, my - PLAZA_Y)
            if df < 64.0:
                ang = math.atan2(my - PLAZA_Y, mx - PLAZA_X) if df > 1e-3 else (math.pi * 0.5)
                via.append((PLAZA_X + math.cos(ang) * 78.0, max(CAVE_Y + 56.0, PLAZA_Y + math.sin(ang) * 62.0)))
    else:
        # Hug the nearest wide cardinal avenue so village citizens walk down streets instead of cutting over roofs!
        dist_ns = abs(hx - PLAZA_X) + abs(tx - PLAZA_X)
        dist_ew = abs(hy - PLAZA_Y) + abs(ty - PLAZA_Y)
        if math.hypot(tx - hx, ty - hy) > 120.0:
            if dist_ns <= dist_ew:
                lane_x = PLAZA_X + (18.0 if hx >= PLAZA_X else -18.0)
                via.append((lane_x, hy))
                via.append((lane_x, ty))
            else:
                lane_y = PLAZA_Y + (18.0 if hy >= PLAZA_Y else -18.0)
                via.append((hx, lane_y))
                via.append((tx, lane_y))
    return _build_safe_entity_path(
        hx, hy, tx, ty, obstacles, erx=9.0, ery=6.5,
        season_name=season_name, has_bridge=has_huts, steps=24, via=via,
    )


def _eval_wildlife_pose(actor: dict[str, Any], t_s: float) -> tuple[float, float, int, bool, bool]:
    """Returns `(wx, wy, facing, is_moving, is_grazing)` using slow stroll + long stationary grazing pauses."""
    cyc = float(actor["cycle_s"])
    mv = float(actor["move_s"])
    shifted = max(0.0, t_s) + float(actor["offset_s"])
    cidx = math.floor(shifted / cyc)
    in_c = shifted - cidx * cyc
    if in_c < mv:
        frac = in_c / mv
        wt = cidx * mv + mv * _ease_in_out_cubic(frac)
        is_moving = True
        is_grazing = False
    else:
        wt = (cidx + 1.0) * mv
        is_moving = False
        is_grazing = True
    arg = wt * float(actor["speed"]) * math.pi + (int(actor["seed"]) * 0.41)
    u = 0.5 - 0.5 * math.cos(arg)
    path = actor.get("path")
    if isinstance(path, list) and len(path) >= 2:
        wx, wy, path_dx = _sample_polyline_path(path, u)
        dx = path_dx * math.sin(arg)
    else:
        wx = float(actor["hx"]) + (float(actor["tx"]) - float(actor["hx"])) * u
        wy = float(actor["hy"]) + (float(actor["ty"]) - float(actor["hy"])) * u
        dx = (float(actor["tx"]) - float(actor["hx"])) * math.sin(arg)
    facing = 1 if dx >= 0.0 else -1
    return wx, wy, facing, is_moving, is_grazing


def _draw_chibi_mammoth(
    draw: ImageDraw.ImageDraw,
    sx: float,
    sy: float,
    zoom: float,
    facing: int,
    t_s: float,
    seed: int,
    is_moving: bool = False,
    is_grazing: bool = True,
    is_frosted: bool = False,
) -> None:
    """Chunky Chibi Woolly Mammoth (~48px tall @ 1.0x): shaggy brown coat, curved ivory tusks, small trunk & ears."""
    s = max(0.75, zoom)
    ow = max(2, int(round(2.0 * min(1.35, s))))
    f = float(facing)
    phase = t_s * (4.6 if is_moving else 1.8) + seed
    stride = math.sin(phase) * (2.6 * s if is_moving else 0.0)
    bob = (abs(math.sin(phase)) * 2.2 if is_moving else (0.5 + 0.5 * math.sin(phase)) * 0.8) * s
    graze_dip = (2.6 + 1.0 * math.sin(t_s * 2.4 + seed)) * s if is_grazing else 0.0

    # Ground contact shadow
    draw.ellipse((sx - 23.0 * s, sy - 7.8 * s, sx + 23.0 * s, sy + 7.8 * s), fill=_CHIBI_SHADOW)

    coat_dark = (82, 50, 30)
    coat_mid = (114, 72, 44)
    coat_hi = (142, 92, 56)
    ivory = (248, 240, 218)

    # Tiny tufted tail on rump
    tx0, ty0 = sx - f * 17.5 * s, sy - 16.0 * s - bob
    tx1, ty1 = sx - f * 22.8 * s, sy - 10.5 * s - bob + math.sin(t_s * 3.5 + seed) * 1.4 * s
    _draw_outlined_line(draw, (tx0, ty0), (tx1, ty1), coat_dark, max(2, int(round(2.6 * s))), 1)

    # 4 stubby pillar legs (back pair darker, front pair lit)
    for lx_off, dir_s, col_l in ((-12.0, -1.0, coat_dark), (7.5, 1.0, coat_dark), (-9.0, 1.0, coat_mid), (10.5, -1.0, coat_mid)):
        lx = sx + f * lx_off * s + dir_s * stride
        draw.rounded_rectangle((lx - 3.6 * s, sy - 11.5 * s, lx + 3.6 * s, sy - 0.6 * s), radius=max(2, int(2.5 * s)), fill=col_l, outline=_CHIBI_OUTLINE, width=ow)
        draw.ellipse((lx + f * 0.8 * s - 1.3 * s, sy - 2.6 * s, lx + f * 0.8 * s + 1.3 * s, sy - 0.6 * s), fill=(214, 198, 172))

    # Shaggy rounded body + scalloped wool skirt tufts
    by = sy - 18.5 * s - bob
    draw.ellipse((sx - 19.5 * s, by - 13.5 * s, sx + 19.5 * s, by + 11.5 * s), fill=coat_mid, outline=_CHIBI_OUTLINE, width=ow)
    draw.pieslice((sx - 18.0 * s, by - 12.2 * s, sx + 14.0 * s, by + 6.0 * s), 190, 355, fill=coat_hi)
    for k_t in (-12.5, -4.5, 3.5, 11.5):
        draw.ellipse((sx + k_t * s - 4.6 * s, by + 5.5 * s, sx + k_t * s + 4.6 * s, by + 11.6 * s), fill=coat_dark, outline=_CHIBI_OUTLINE, width=max(1, ow - 1))

    # High domed shaggy head & topknot
    hx = sx + f * 14.2 * s
    hy = by - 5.2 * s + graze_dip
    draw.ellipse((hx - 11.2 * s, hy - 11.5 * s, hx + 11.2 * s, hy + 9.5 * s), fill=coat_mid, outline=_CHIBI_OUTLINE, width=ow)
    draw.ellipse((hx - 7.4 * s, hy - 14.6 * s, hx + 6.8 * s, hy - 5.2 * s), fill=coat_hi, outline=_CHIBI_OUTLINE, width=ow)
    # Tiny rounded ear
    ex_ear = hx - f * 7.8 * s
    draw.ellipse((ex_ear - 3.6 * s, hy - 4.8 * s, ex_ear + 3.6 * s, hy + 2.8 * s), fill=coat_dark, outline=_CHIBI_OUTLINE, width=max(1, ow - 1))

    # Subtle snow frosting on woolly back & crown during Ice Age (Days 6-7)
    if is_frosted:
        draw.ellipse((sx - 13.5 * s, by - 13.0 * s, sx + 10.5 * s, by - 6.0 * s), fill=(242, 250, 255, 220))
        draw.ellipse((hx - 5.5 * s, hy - 14.0 * s, hx + 5.0 * s, hy - 9.0 * s), fill=(246, 252, 255, 230))

    # Small curling trunk
    tr_sway = math.sin(t_s * 2.8 + seed) * 2.0 * s
    tr_pts = [
        (hx + f * 7.2 * s, hy + 1.5 * s),
        (hx + f * 12.2 * s + tr_sway * 0.4, hy + 9.5 * s),
        (hx + f * 9.8 * s + tr_sway, hy + 15.8 * s),
        (hx + f * 13.4 * s + tr_sway, hy + 16.4 * s),
    ]
    _draw_outlined_line(draw, tr_pts[0], tr_pts[1], coat_mid, max(3, int(round(5.2 * s))), max(1, ow - 1))
    _draw_outlined_line(draw, tr_pts[1], tr_pts[2], coat_mid, max(3, int(round(4.2 * s))), max(1, ow - 1))
    draw.ellipse((tr_pts[2][0] - 2.4 * s, tr_pts[2][1] - 2.0 * s, tr_pts[2][0] + 2.4 * s, tr_pts[2][1] + 2.0 * s), fill=coat_dark, outline=_CHIBI_OUTLINE, width=1)

    # Prominent curved ivory tusks!
    tusk_pts = [
        (hx + f * 5.2 * s, hy + 5.2 * s),
        (hx + f * 14.0 * s, hy + 10.8 * s),
        (hx + f * 22.8 * s, hy + 4.4 * s),
        (hx + f * 20.6 * s, hy + 1.6 * s),
        (hx + f * 13.4 * s, hy + 6.6 * s),
        (hx + f * 6.4 * s, hy + 2.4 * s),
    ]
    draw.polygon(tusk_pts, fill=ivory, outline=_CHIBI_OUTLINE, width=max(1, ow - 1))

    # Cute dark eye + white specular highlight
    ex = hx + f * 4.4 * s
    ey = hy - 2.6 * s
    er = max(1.4, 1.8 * s)
    draw.ellipse((ex - er, ey - er, ex + er, ey + er), fill=_CHIBI_EYE)
    draw.ellipse((ex - 0.6 * s, ey - 0.9 * s, ex + 0.5 * s, ey + 0.2 * s), fill=(255, 255, 255))


def _draw_chibi_deer(
    draw: ImageDraw.ImageDraw,
    sx: float,
    sy: float,
    zoom: float,
    facing: int,
    t_s: float,
    seed: int,
    is_moving: bool = False,
    is_grazing: bool = True,
    has_antlers: bool = False,
) -> None:
    """Small warm-tan Chunky Chibi deer (~24px tall @ 1.0x) with cute ears, speckles & grazing dip."""
    s = max(0.75, zoom)
    ow = max(2, int(round(2.0 * min(1.35, s))))
    f = float(facing)
    phase = t_s * (6.2 if is_moving else 2.2) + seed
    stride = math.sin(phase) * (2.4 * s if is_moving else 0.0)
    hop = abs(math.sin(phase)) * (1.8 * s if is_moving else 0.0)

    tan_mid = (196, 142, 86)
    tan_dark = (158, 108, 60)
    cream = (242, 228, 198)

    draw.ellipse((sx - 11.8 * s, sy - 4.4 * s, sx + 11.8 * s, sy + 4.4 * s), fill=_CHIBI_SHADOW)

    # 4 slender-chunky legs with dark hooves
    for lx_off, dir_s, col_l in ((-6.2, -1.0, tan_dark), (4.8, 1.0, tan_dark), (-4.2, 1.0, tan_mid), (6.6, -1.0, tan_mid)):
        lx = sx + f * lx_off * s + dir_s * stride
        _draw_outlined_line(draw, (lx, sy - 9.0 * s - hop), (lx, sy - 1.0 * s), col_l, max(2, int(round(2.4 * s))), 1)
        draw.ellipse((lx - 1.4 * s, sy - 2.0 * s, lx + 1.4 * s, sy), fill=(52, 38, 28))

    # Fluffy white bobtail
    draw.ellipse((sx - f * 10.6 * s - 2.6 * s, sy - 14.5 * s - hop, sx - f * 10.6 * s + 2.6 * s, sy - 9.8 * s - hop), fill=cream, outline=_CHIBI_OUTLINE, width=1)

    # Plump warm-tan body + dorsal cream speckles
    by = sy - 11.2 * s - hop
    draw.ellipse((sx - 10.2 * s, by - 5.4 * s, sx + 10.2 * s, by + 5.2 * s), fill=tan_mid, outline=_CHIBI_OUTLINE, width=ow)
    for sp_x, sp_y in ((-4.2, -2.0), (-0.4, -2.6), (3.0, -1.4)):
        draw.ellipse((sx + sp_x * s - 1.1 * s, by + sp_y * s - 0.8 * s, sx + sp_x * s + 1.1 * s, by + sp_y * s + 0.8 * s), fill=cream)

    # Neck & head (dips toward grass while grazing!)
    if is_grazing:
        hx = sx + f * 12.6 * s
        hy = sy - 5.2 * s + math.sin(t_s * 3.0 + seed) * 1.1 * s
    else:
        hx = sx + f * 9.8 * s
        hy = by - 8.2 * s
    _draw_outlined_line(draw, (sx + f * 6.2 * s, by - 2.2 * s), (hx - f * 1.5 * s, hy + 1.5 * s), tan_mid, max(3, int(round(4.4 * s))), 1)

    # Optional forked brown antlers on the stag
    if has_antlers:
        ax0, ay0 = hx - f * 1.0 * s, hy - 4.6 * s
        draw.line((ax0, ay0, ax0 - f * 3.8 * s, ay0 - 6.8 * s), fill=(96, 62, 34), width=max(2, int(round(1.9 * s))))
        draw.line((ax0 - f * 2.0 * s, ay0 - 3.6 * s, ax0 + f * 2.0 * s, ay0 - 6.2 * s), fill=(96, 62, 34), width=max(1, int(round(1.5 * s))))

    # Pointed ear
    ear_pts = [(hx - f * 2.4 * s, hy - 3.4 * s), (hx - f * 6.8 * s, hy - 8.4 * s), (hx + f * 0.4 * s, hy - 4.8 * s)]
    draw.polygon(ear_pts, fill=tan_mid, outline=_CHIBI_OUTLINE, width=max(1, ow - 1))

    # Rounded head + dark button nose + glossy chibi eye
    draw.ellipse((hx - 5.4 * s, hy - 4.6 * s, hx + 5.8 * s, hy + 4.4 * s), fill=tan_mid, outline=_CHIBI_OUTLINE, width=ow)
    nx = hx + f * 5.2 * s
    draw.ellipse((nx - 1.5 * s, hy - 0.6 * s, nx + 1.5 * s, hy + 2.0 * s), fill=(42, 32, 26))
    ex = hx + f * 2.0 * s
    ey = hy - 1.2 * s
    draw.ellipse((ex - 1.4 * s, ey - 1.6 * s, ex + 1.4 * s, ey + 1.6 * s), fill=_CHIBI_EYE)
    draw.ellipse((ex - 0.5 * s, ey - 0.8 * s, ex + 0.4 * s, ey + 0.1 * s), fill=(255, 255, 255))


def _draw_chibi_wolf(
    draw: ImageDraw.ImageDraw,
    sx: float,
    sy: float,
    zoom: float,
    facing: int,
    t_s: float,
    seed: int,
    is_moving: bool = False,
) -> None:
    """Grey wild wolf (~21px tall @ 1.0x) with pointy ears, bushy tail & alert amber eyes (Days 1-2)."""
    s = max(0.75, zoom)
    ow = max(2, int(round(2.0 * min(1.35, s))))
    f = float(facing)
    phase = t_s * (6.8 if is_moving else 2.6) + seed
    stride = math.sin(phase) * (2.6 * s if is_moving else 0.0)
    crouch = (1.6 * s) if not is_moving else (abs(math.sin(phase)) * -1.4 * s)

    fur_grey = (106, 114, 126)
    fur_dark = (74, 80, 90)
    fur_light = (182, 188, 196)

    draw.ellipse((sx - 12.6 * s, sy - 4.4 * s, sx + 12.6 * s, sy + 4.4 * s), fill=_CHIBI_SHADOW)

    # Bushy dark-tipped tail
    tw = math.sin(t_s * 3.8 + seed) * 1.8 * s
    tail_pts = [
        (sx - f * 9.0 * s, sy - 10.5 * s + crouch),
        (sx - f * 18.6 * s, sy - 12.6 * s + crouch + tw),
        (sx - f * 15.8 * s, sy - 7.2 * s + crouch + tw),
    ]
    draw.polygon(tail_pts, fill=fur_dark, outline=_CHIBI_OUTLINE, width=max(1, ow - 1))

    # 4 prowling paws
    for lx_off, dir_s, col_l in ((-6.6, -1.0, fur_dark), (5.0, 1.0, fur_dark), (-4.4, 1.0, fur_grey), (6.8, -1.0, fur_grey)):
        lx = sx + f * lx_off * s + dir_s * stride
        _draw_outlined_line(draw, (lx, sy - 7.6 * s + crouch), (lx, sy - 0.8 * s), col_l, max(2, int(round(2.6 * s))), 1)

    # Sleek-chunky grey body + pale chest ruff
    by = sy - 9.8 * s + crouch
    draw.ellipse((sx - 10.4 * s, by - 5.4 * s, sx + 10.4 * s, by + 5.0 * s), fill=fur_grey, outline=_CHIBI_OUTLINE, width=ow)
    draw.ellipse((sx + f * 3.8 * s - 4.4 * s, by - 3.6 * s, sx + f * 3.8 * s + 4.4 * s, by + 4.2 * s), fill=fur_light)

    # Pointy triangular ears + wedge chibi head + snout
    hx = sx + f * 9.8 * s
    hy = by - 4.6 * s
    for e_ox in (-2.8, 1.0):
        e_pts = [(hx + f * (e_ox - 2.0) * s, hy - 2.6 * s), (hx + f * (e_ox - 0.8) * s, hy - 9.4 * s), (hx + f * (e_ox + 2.2) * s, hy - 3.2 * s)]
        draw.polygon(e_pts, fill=fur_dark, outline=_CHIBI_OUTLINE, width=max(1, ow - 1))
    draw.ellipse((hx - 5.8 * s, hy - 4.8 * s, hx + 5.8 * s, hy + 4.8 * s), fill=fur_grey, outline=_CHIBI_OUTLINE, width=ow)
    draw.polygon([(hx + f * 3.2 * s, hy - 1.2 * s), (hx + f * 9.4 * s, hy + 1.4 * s), (hx + f * 3.0 * s, hy + 3.6 * s)], fill=fur_light, outline=_CHIBI_OUTLINE, width=max(1, ow - 1))
    draw.ellipse((hx + f * 8.6 * s - 1.4 * s, hy + 0.1 * s, hx + f * 8.6 * s + 1.4 * s, hy + 2.5 * s), fill=(26, 24, 24))

    # Alert amber-gold wolf eye
    ex = hx + f * 2.2 * s
    ey = hy - 1.0 * s
    draw.ellipse((ex - 1.6 * s, ey - 1.4 * s, ex + 1.6 * s, ey + 1.4 * s), fill=(248, 196, 56), outline=_CHIBI_OUTLINE, width=1)
    draw.ellipse((ex - 0.6 * s, ey - 0.6 * s, ex + 0.6 * s, ey + 0.6 * s), fill=_CHIBI_EYE)


def _draw_chibi_tamed_dog(
    draw: ImageDraw.ImageDraw,
    sx: float,
    sy: float,
    zoom: float,
    facing: int,
    t_s: float,
    is_moving: bool = False,
) -> None:
    """Loyal Chunky Chibi tamed wolf-dog (Day 3+ status flex) with wagging tail & red/gold collar."""
    s = max(0.75, zoom)
    ow = max(2, int(round(2.0 * min(1.35, s))))
    f = float(facing)
    trot_p = t_s * (8.5 if is_moving else 3.4)
    hop = (abs(math.sin(trot_p)) * 2.2 if is_moving else (0.5 + 0.5 * math.sin(trot_p)) * 0.7) * s
    stride = math.sin(trot_p) * (2.2 * s if is_moving else 0.0)

    coat = (146, 138, 128)
    coat_dark = (112, 104, 96)
    cream = (232, 222, 204)

    draw.ellipse((sx - 10.4 * s, sy - 3.9 * s, sx + 10.4 * s, sy + 3.9 * s), fill=_CHIBI_SHADOW)

    # Happy upright wagging bushy tail!
    wag = math.sin(t_s * 14.0) * 3.2 * s
    tx0, ty0 = sx - f * 7.6 * s, sy - 9.8 * s - hop
    tx1, ty1 = sx - f * 13.8 * s + wag * 0.4, sy - 16.4 * s - hop + wag * 0.5
    _draw_outlined_line(draw, (tx0, ty0), (tx1, ty1), cream, max(3, int(round(3.6 * s))), max(1, ow - 1))

    # 4 paws
    for lx_off, dir_s, col_l in ((-5.4, -1.0, coat_dark), (4.2, 1.0, coat_dark), (-3.6, 1.0, coat), (5.6, -1.0, coat)):
        lx = sx + f * lx_off * s + dir_s * stride
        _draw_outlined_line(draw, (lx, sy - 6.8 * s - hop), (lx, sy - 0.8 * s), col_l, max(2, int(round(2.4 * s))), 1)

    # Plump friendly body + cream chest
    by = sy - 8.6 * s - hop
    draw.ellipse((sx - 8.6 * s, by - 4.8 * s, sx + 8.6 * s, by + 4.4 * s), fill=coat, outline=_CHIBI_OUTLINE, width=ow)
    draw.ellipse((sx + f * 3.0 * s - 3.8 * s, by - 3.0 * s, sx + f * 3.0 * s + 3.8 * s, by + 3.8 * s), fill=cream)

    # Bright RED leather collar + gleaming GOLD tag!
    cx_col = sx + f * 5.6 * s
    cy_col = by - 2.6 * s
    _draw_outlined_line(draw, (cx_col - f * 2.8 * s, cy_col - 2.0 * s), (cx_col + f * 2.8 * s, cy_col + 2.4 * s), (226, 46, 46), max(3, int(round(3.4 * s))), 1)
    gx_tag = cx_col + f * 2.4 * s
    gy_tag = cy_col + 3.2 * s
    draw.ellipse((gx_tag - 2.2 * s, gy_tag - 2.2 * s, gx_tag + 2.2 * s, gy_tag + 2.2 * s), fill=GOLD_HIGHLIGHT, outline=_CHIBI_OUTLINE, width=1)

    # Perky ears + cute rounded head + happy specular eye + tiny pink tongue
    hx = sx + f * 8.0 * s
    hy = by - 5.2 * s
    for e_ox in (-2.4, 1.2):
        draw.polygon(
            [(hx + f * (e_ox - 1.8) * s, hy - 2.2 * s), (hx + f * (e_ox - 0.6) * s, hy - 8.0 * s), (hx + f * (e_ox + 1.8) * s, hy - 2.8 * s)],
            fill=coat_dark, outline=_CHIBI_OUTLINE, width=max(1, ow - 1),
        )
    draw.ellipse((hx - 5.2 * s, hy - 4.5 * s, hx + 5.2 * s, hy + 4.3 * s), fill=coat, outline=_CHIBI_OUTLINE, width=ow)
    draw.ellipse((hx + f * 2.4 * s - 2.6 * s, hy - 0.4 * s, hx + f * 2.4 * s + 3.4 * s, hy + 3.8 * s), fill=cream)
    draw.ellipse((hx + f * 5.4 * s - 1.3 * s, hy - 0.2 * s, hx + f * 5.4 * s + 1.3 * s, hy + 2.0 * s), fill=(28, 24, 24))
    draw.ellipse((hx + f * 4.4 * s - 1.0 * s, hy + 2.2 * s, hx + f * 4.4 * s + 1.0 * s, hy + 4.0 * s), fill=(242, 114, 128))
    ex = hx + f * 1.8 * s
    ey = hy - 1.2 * s
    draw.ellipse((ex - 1.5 * s, ey - 1.6 * s, ex + 1.5 * s, ey + 1.6 * s), fill=_CHIBI_EYE)
    draw.ellipse((ex - 0.5 * s, ey - 0.8 * s, ex + 0.5 * s, ey + 0.1 * s), fill=(255, 255, 255))


def _draw_chibi_sheep(
    draw: ImageDraw.ImageDraw,
    sx: float,
    sy: float,
    zoom: float,
    facing: int,
    t_s: float,
    seed: int,
    is_moving: bool = False,
    is_grazing: bool = True,
) -> None:
    """Fluffy cream-wool Chunky Chibi farm sheep (Day 8+ Bronze Age+)."""
    s = max(0.75, zoom)
    ow = max(2, int(round(2.0 * min(1.35, s))))
    f = float(facing)
    phase = t_s * (5.8 if is_moving else 2.0) + seed
    stride = math.sin(phase) * (1.8 * s if is_moving else 0.0)
    bob = (abs(math.sin(phase)) * 1.5 if is_moving else (0.5 + 0.5 * math.sin(phase)) * 0.5) * s
    graze_y = (2.4 + 0.8 * math.sin(t_s * 2.8 + seed)) * s if is_grazing else 0.0

    draw.ellipse((sx - 11.4 * s, sy - 4.4 * s, sx + 11.4 * s, sy + 4.4 * s), fill=_CHIBI_SHADOW)
    for lx_off, dir_s in ((-5.2, -1.0), (4.4, 1.0), (-3.2, 1.0), (6.0, -1.0)):
        lx = sx + f * lx_off * s + dir_s * stride
        _draw_outlined_line(draw, (lx, sy - 6.6 * s - bob), (lx, sy - 0.6 * s), (62, 56, 52), max(2, int(round(2.3 * s))), 1)

    by = sy - 9.8 * s - bob
    wool = (248, 244, 234)
    wool_sh = (218, 210, 194)
    # Fluffy scalloped wool cloud
    for ox, oy, rx, ry in ((-6.8, 0.5, 5.4, 5.0), (6.4, 0.4, 5.2, 4.8), (0.0, -3.4, 7.6, 5.6), (-3.8, 2.2, 5.4, 4.2), (3.8, 2.2, 5.2, 4.2)):
        draw.ellipse((sx + ox * s - rx * s, by + oy * s - ry * s, sx + ox * s + rx * s, by + oy * s + ry * s), fill=wool, outline=_CHIBI_OUTLINE, width=ow)
    draw.ellipse((sx - 8.2 * s, by - 4.4 * s, sx + 8.2 * s, by + 3.8 * s), fill=wool)
    draw.arc((sx - 7.8 * s, by - 1.5 * s, sx + 7.8 * s, by + 5.2 * s), 15, 165, fill=wool_sh, width=max(2, int(2.2 * s)))

    # Dark charcoal face + wool poof + cute bright-dotted eye
    hx = sx + f * 9.2 * s
    hy = by - 0.6 * s + graze_y
    draw.ellipse((hx - f * 2.4 * s - 2.6 * s, hy - 2.0 * s, hx - f * 2.4 * s + 2.6 * s, hy + 1.8 * s), fill=(54, 48, 44), outline=_CHIBI_OUTLINE, width=1)
    draw.ellipse((hx - 4.8 * s, hy - 4.2 * s, hx + 4.8 * s, hy + 4.2 * s), fill=(64, 58, 54), outline=_CHIBI_OUTLINE, width=ow)
    draw.ellipse((hx - 3.6 * s, hy - 6.0 * s, hx + 3.2 * s, hy - 2.2 * s), fill=wool, outline=_CHIBI_OUTLINE, width=1)
    ex = hx + f * 1.8 * s
    ey = hy - 0.4 * s
    draw.ellipse((ex - 1.3 * s, ey - 1.4 * s, ex + 1.3 * s, ey + 1.4 * s), fill=(18, 16, 16))
    draw.ellipse((ex - 0.5 * s, ey - 0.7 * s, ex + 0.5 * s, ey + 0.3 * s), fill=(255, 255, 255))


def _draw_chibi_ox(
    draw: ImageDraw.ImageDraw,
    sx: float,
    sy: float,
    zoom: float,
    facing: int,
    t_s: float,
    seed: int,
    is_moving: bool = False,
    is_grazing: bool = True,
) -> None:
    """Sturdy horned russet-brown Chunky Chibi farm ox (Day 8+ Bronze Age+)."""
    s = max(0.75, zoom)
    ow = max(2, int(round(2.0 * min(1.35, s))))
    f = float(facing)
    phase = t_s * (4.8 if is_moving else 1.8) + seed
    stride = math.sin(phase) * (2.2 * s if is_moving else 0.0)
    bob = (abs(math.sin(phase)) * 1.6 if is_moving else (0.5 + 0.5 * math.sin(phase)) * 0.6) * s
    graze_y = (2.8 + 0.9 * math.sin(t_s * 2.2 + seed)) * s if is_grazing else 0.0

    hide = (138, 82, 48)
    hide_dark = (102, 58, 34)
    muzzle = (218, 188, 152)
    horn = (244, 234, 208)

    draw.ellipse((sx - 16.8 * s, sy - 6.2 * s, sx + 16.8 * s, sy + 6.2 * s), fill=_CHIBI_SHADOW)

    # Swishing tufted tail
    tw = math.sin(t_s * 3.4 + seed) * 2.0 * s
    _draw_outlined_line(draw, (sx - f * 13.0 * s, sy - 13.0 * s - bob), (sx - f * 17.5 * s, sy - 6.8 * s + tw), hide_dark, max(2, int(round(2.0 * s))), 1)

    # 4 stout hooved legs
    for lx_off, dir_s, col_l in ((-9.2, -1.0, hide_dark), (6.4, 1.0, hide_dark), (-6.8, 1.0, hide), (9.0, -1.0, hide)):
        lx = sx + f * lx_off * s + dir_s * stride
        draw.rounded_rectangle((lx - 2.6 * s, sy - 9.6 * s, lx + 2.6 * s, sy - 0.6 * s), radius=max(1, int(1.6 * s)), fill=col_l, outline=_CHIBI_OUTLINE, width=ow)

    # Broad chunky body & shoulder hump
    by = sy - 13.8 * s - bob
    draw.ellipse((sx - 14.2 * s, by - 8.4 * s, sx + 14.2 * s, by + 7.6 * s), fill=hide, outline=_CHIBI_OUTLINE, width=ow)
    draw.ellipse((sx + f * 3.5 * s - 7.8 * s, by - 10.6 * s, sx + f * 3.5 * s + 7.8 * s, by - 1.2 * s), fill=hide_dark, outline=_CHIBI_OUTLINE, width=max(1, ow - 1))

    # Head, pale muzzle, brass nose ring & curved ivory horns
    hx = sx + f * 12.6 * s
    hy = by - 2.4 * s + graze_y
    draw.polygon(
        [(hx - f * 1.5 * s, hy - 5.2 * s), (hx - f * 5.8 * s, hy - 11.4 * s), (hx - f * 2.2 * s, hy - 10.2 * s), (hx + f * 0.8 * s, hy - 5.4 * s)],
        fill=horn, outline=_CHIBI_OUTLINE, width=max(1, ow - 1),
    )
    draw.polygon(
        [(hx + f * 2.0 * s, hy - 5.2 * s), (hx + f * 7.8 * s, hy - 11.0 * s), (hx + f * 4.4 * s, hy - 10.4 * s), (hx + f * 0.6 * s, hy - 5.4 * s)],
        fill=horn, outline=_CHIBI_OUTLINE, width=max(1, ow - 1),
    )
    draw.rounded_rectangle((hx - 6.8 * s, hy - 6.0 * s, hx + 6.8 * s, hy + 5.8 * s), radius=max(2, int(4.2 * s)), fill=hide, outline=_CHIBI_OUTLINE, width=ow)
    draw.ellipse((hx + f * 1.8 * s - 4.4 * s, hy + 0.6 * s, hx + f * 1.8 * s + 4.8 * s, hy + 6.4 * s), fill=muzzle, outline=_CHIBI_OUTLINE, width=max(1, ow - 1))
    draw.arc((hx + f * 3.6 * s - 1.8 * s, hy + 4.4 * s, hx + f * 3.6 * s + 1.8 * s, hy + 7.8 * s), 0, 210, fill=GOLD_HIGHLIGHT, width=max(1, int(1.6 * s)))
    ex = hx + f * 2.6 * s
    ey = hy - 1.4 * s
    draw.ellipse((ex - 1.5 * s, ey - 1.6 * s, ex + 1.5 * s, ey + 1.6 * s), fill=_CHIBI_EYE)
    draw.ellipse((ex - 0.5 * s, ey - 0.8 * s, ex + 0.5 * s, ey + 0.1 * s), fill=(255, 255, 255))


def _draw_micro_speech_bubble(
    draw: ImageDraw.ImageDraw,
    sx: float,
    head_top_y: float,
    icon: str,
    pop_scale: float,
    zoom: float,
    placed_boxes: list[tuple[float, float, float, float]],
) -> bool:
    """Draws a crisp 1-second comic micro speech bubble (1.3x scale) with procedural vector icon."""
    sc = max(0.75, min(1.35, zoom * 0.82)) * SPEECH_BUBBLE_SCALE * pop_scale
    bw = 38.0 * sc
    bh = 30.0 * sc
    tail_h = 7.0 * sc
    if bw < 16.0 or bh < 14.0:
        return False

    # Try straight above head first, then slight up-right / up-left / higher offset if colliding with own tag.
    chosen = None
    for ox, oy in ((0.0, -5.0), (34.0 * sc, -10.0), (-34.0 * sc, -10.0), (0.0, -46.0)):
        bx0 = _clamp(sx + ox - bw * 0.5, 26.0, OUT_W - 26.0 - bw)
        by1 = head_top_y + oy - tail_h
        by0 = by1 - bh
        bx1 = bx0 + bw
        if by0 < 354.0 or by1 + tail_h > 1235.0:
            continue
        if any(not (bx1 + 6.0 < rx0 or bx0 - 6.0 > rx1 or by1 + tail_h + 4.0 < ry0 or by0 - 4.0 > ry1) for rx0, ry0, rx1, ry1 in placed_boxes):
            continue
        chosen = (bx0, by0, bx1, by1, _clamp(sx, bx0 + 10.0, bx1 - 10.0))
        break
    if chosen is None:
        return False

    bx0, by0, bx1, by1, tx = chosen
    placed_boxes.append((bx0, by0, bx1, by1 + tail_h))
    ow = max(2, int(round(2.1 * min(1.4, sc))))
    rad = max(6, int(round(9.0 * sc)))
    # Rounded comic bubble + small pointer tail
    draw.rounded_rectangle((bx0, by0, bx1, by1), radius=rad, fill=(255, 255, 255, 248), outline=_CHIBI_OUTLINE, width=ow)
    draw.polygon(
        [(tx - 4.5 * sc, by1 - 1.5), (tx + 4.5 * sc, by1 - 1.5), (tx, by1 + tail_h)],
        fill=(255, 255, 255, 248), outline=_CHIBI_OUTLINE, width=ow,
    )
    # Cover internal seam line where tail meets bubble bottom
    draw.line((tx - 3.3 * sc, by1 - 1.0, tx + 3.3 * sc, by1 - 1.0), fill=(255, 255, 255, 255), width=max(3, int(round(3.5 * sc))))

    icx = (bx0 + bx1) * 0.5
    icy = (by0 + by1) * 0.5
    r = 9.0 * sc
    if icon == "flame":
        draw.polygon(
            [(icx, icy - r * 1.05), (icx + r * 0.72, icy + r * 0.12), (icx + r * 0.42, icy + r * 0.92),
             (icx - r * 0.42, icy + r * 0.92), (icx - r * 0.72, icy + r * 0.12)],
            fill=(238, 76, 36), outline=_CHIBI_OUTLINE, width=1,
        )
        draw.polygon(
            [(icx, icy - r * 0.35), (icx + r * 0.36, icy + r * 0.42), (icx, icy + r * 0.85), (icx - r * 0.36, icy + r * 0.42)],
            fill=(255, 224, 76),
        )
    elif icon == "coin":
        draw.ellipse((icx - r * 0.88, icy - r * 0.88, icx + r * 0.88, icy + r * 0.88), fill=GOLD_HIGHLIGHT, outline=_CHIBI_OUTLINE, width=2)
        draw.ellipse((icx - r * 0.48, icy - r * 0.48, icx + r * 0.48, icy + r * 0.48), outline=(188, 128, 18), width=max(1, int(1.5 * sc)))
        draw.line((icx, icy - r * 0.36, icx, icy + r * 0.36), fill=(188, 128, 18), width=max(1, int(1.6 * sc)))
        draw.ellipse((icx - r * 0.46, icy - r * 0.52, icx - r * 0.16, icy - r * 0.22), fill=(255, 252, 220))
    elif icon == "hammer":
        draw.line((icx - r * 0.65, icy + r * 0.72, icx + r * 0.38, icy - r * 0.32), fill=(128, 82, 40), width=max(2, int(2.6 * sc)))
        draw.polygon(
            [(icx - r * 0.08, icy - r * 0.82), (icx + r * 0.78, icy + r * 0.02),
             (icx + r * 0.42, icy + r * 0.38), (icx - r * 0.44, icy - r * 0.46)],
            fill=(136, 146, 158), outline=_CHIBI_OUTLINE, width=1,
        )
        draw.ellipse((icx - r * 0.82, icy - r * 0.62, icx - r * 0.42, icy - r * 0.22), fill=GOLD_HIGHLIGHT)
    else:  # crown / star
        draw.polygon(
            [(icx - r * 0.82, icy + r * 0.56), (icx - r * 0.86, icy - r * 0.48), (icx - r * 0.30, icy + r * 0.04),
             (icx, icy - r * 0.78), (icx + r * 0.30, icy + r * 0.04), (icx + r * 0.86, icy - r * 0.48), (icx + r * 0.82, icy + r * 0.56)],
            fill=GOLD_HIGHLIGHT, outline=_CHIBI_OUTLINE, width=1,
        )
        draw.ellipse((icx - r * 0.16, icy + r * 0.12, icx + r * 0.16, icy + r * 0.42), fill=(224, 52, 56))
    return True


def _format_og_badge(is_og: bool, legacy_badges: list[str] | None, season: int) -> str:
    """Returns permanent gold OG nameplate badge (`[OG]` in S1, `[S1 OG]` etc. in S2+)."""
    badges = [str(b).strip() for b in (legacy_badges or []) if str(b).strip()]
    og_badges = [b for b in badges if b.upper().endswith("OG")]
    if not is_og and not og_badges:
        return ""
    if season <= 1:
        return "[OG]"
    if og_badges:
        return f"[{og_badges[0].upper()}]"
    return f"[S{season} OG]"


def _cave_starter_label(season_name: str) -> str:
    if season_name == "Mars Colony":
        return "CRASHED POD"
    if season_name == "Ocean World":
        return "FOUNDER RAFT"
    if season_name == "Frostpunk Ice Age":
        return "HEAT GENERATOR"
    if season_name == "Sky Islands":
        return "AIR ANCHOR"
    return "THE CAVE"


def _draw_day1_flashback_pip(
    frame: Image.Image,
    pip_img: Image.Image,
    t_s: float,
    fonts: dict[str, Any],
) -> None:
    """Composites a crisp framed 240x240 `DAY 1` flashback PiP in the upper-left for 1.5s (0.3s fade 1.2s->1.5s)."""
    if t_s < 0.0 or t_s > 1.50:
        return
    if t_s <= 1.20:
        alpha_f = 1.0
        pop = 0.94 + 0.06 * _ease_in_out_cubic(_clamp(t_s / 0.10, 0.0, 1.0)) if t_s < 0.10 else 1.0
    else:
        alpha_f = _clamp((1.50 - t_s) / 0.30, 0.0, 1.0)
        pop = 1.0

    box_w, box_h = 240, 240
    pad = 8
    card = Image.new("RGBA", (box_w + pad * 2, box_h + pad * 2), (0, 0, 0, 0))
    cd = ImageDraw.Draw(card, "RGBA")
    # High-contrast drop shadow
    cd.rounded_rectangle((pad + 5, pad + 7, pad + box_w + 5, pad + box_h + 7), radius=18, fill=(8, 10, 14, 180))
    # Dark outer rim so the gold border stays razor-sharp against bright snow or grass
    cd.rounded_rectangle((pad - 2, pad - 2, pad + box_w + 2, pad + box_h + 2), radius=17, fill=(22, 20, 18, 250))
    # Crisp 240x240 framed card with thick rounded gold border
    cd.rounded_rectangle((pad, pad, pad + box_w, pad + box_h), radius=15, fill=(16, 20, 28, 252), outline=(*GOLD_HIGHLIGHT, 255), width=4)
    # Bright solid gold top `DAY 1` label bar with dark bold text for instant phone readability
    cd.rounded_rectangle((pad + 4, pad + 4, pad + box_w - 4, pad + 38), radius=10, fill=(*GOLD_HIGHLIGHT, 255))
    cd.rectangle((pad + 4, pad + 26, pad + box_w - 4, pad + 38), fill=(*GOLD_HIGHLIGHT, 255))
    cd.text((pad + box_w // 2, pad + 21), "DAY 1", fill=(20, 16, 10, 255), font=fonts["pip_label"], anchor="mm")
    # Gently brightened inner Day 1 snapshot thumbnail (224x190) so the dark cave reads unmistakably
    thumb_raw = pip_img.convert("RGB").resize((box_w - 16, box_h - 50), Image.Resampling.BILINEAR)
    arr_t = np.asarray(thumb_raw, dtype=np.float32)
    arr_t = np.clip((arr_t - 128.0) * 1.10 + 128.0 * 1.18 + 6.0, 0.0, 255.0).astype(np.uint8)
    thumb = Image.fromarray(arr_t, mode="RGB")
    card.paste(thumb, (pad + 8, pad + 42))
    cd.rectangle((pad + 8, pad + 42, pad + box_w - 8, pad + box_h - 8), outline=(255, 226, 120, 220), width=2)

    if pop < 0.999:
        nw = max(24, int(round(card.width * pop)))
        nh = max(24, int(round(card.height * pop)))
        card = card.resize((nw, nh), Image.Resampling.BILINEAR)
    if alpha_f < 0.999:
        r, g, b, a = card.split()
        a = a.point(lambda v: int(v * alpha_f))
        card = Image.merge("RGBA", (r, g, b, a))

    px = 42 - pad + (box_w + pad * 2 - card.width) // 2
    py = 360 - pad + (box_h + pad * 2 - card.height) // 2
    frame.paste(card, (px, py), card)


SHOUTOUT_CARD_W = 326
SHOUTOUT_CARD_H = 118
SHOUTOUT_CARD_X = 42
SHOUTOUT_CARD_Y = 362
_PORTRAIT_CIRCLE_MASK_CACHE: dict[int, Image.Image] = {}


def _get_portrait_circle_mask(diam: int) -> Image.Image:
    """Returns a cached 2x-supersampled antialiased circular mask for the RPG Shoutout Card portrait."""
    mask = _PORTRAIT_CIRCLE_MASK_CACHE.get(diam)
    if mask is None:
        hi = Image.new("L", (diam * 2, diam * 2), 0)
        md = ImageDraw.Draw(hi)
        md.ellipse((2, 2, diam * 2 - 3, diam * 2 - 3), fill=255)
        mask = hi.resize((diam, diam), Image.Resampling.LANCZOS)
        _PORTRAIT_CIRCLE_MASK_CACHE[diam] = mask
    return mask


def compute_shoutout_card_state(
    t_s: float,
    beat_start: float,
    beat_end: float,
    is_first_beat: bool = False,
    has_day1_pip: bool = False,
) -> tuple[bool, float, float]:
    """Computes (visible, alpha, slide_u) for the RPG Shoutout Card.

    Delays past t > 1.65s on Beat 1 whenever the 1.5s DAY 1 Flashback PiP is active so they never overlap.
    Slides in over 0.22s (cubic ease-out), holds steady for 1.8s, and fades/slides out over 0.22s.
    """
    in_dur = 0.22
    hold_dur = 1.80
    out_dur = 0.22
    card_start = max(beat_start + 0.08, 1.66) if (is_first_beat and has_day1_pip) else (beat_start + 0.08)
    avail = beat_end - card_start - 0.04
    if avail < 0.60:
        return (False, 0.0, 0.0)
    eff_hold = max(0.16, min(hold_dur, avail - in_dur - out_dur))
    total_d = in_dur + eff_hold + out_dur
    dt = t_s - card_start
    if dt < 0.0 or dt > total_d:
        return (False, 0.0, 0.0)
    if dt < in_dur:
        u = _clamp(dt / in_dur, 0.0, 1.0)
        e = 1.0 - (1.0 - u) ** 3  # cubic ease-out
        return (True, e, e)
    if dt <= in_dur + eff_hold:
        return (True, 1.0, 1.0)
    u = _clamp((dt - (in_dur + eff_hold)) / out_dur, 0.0, 1.0)
    e = 1.0 - (u ** 3)  # smooth slide/fade out
    return (True, e, e)


def _draw_spotlight_shoutout_card(
    frame: Image.Image,
    walker: dict[str, Any],
    spotlight: dict[str, Any],
    era: str,
    fidx: int,
    t_s: float,
    alpha: float,
    slide_u: float,
    fonts: dict[str, Any],
    has_clothes: bool = True,
    has_props: bool = True,
    has_fire: bool = True,
) -> tuple[float, float, float, float] | None:
    """Composites a sleek ~326x118px mini RPG Shoutout Card with a 2.2x waving chibi portrait in the upper-left."""
    if alpha <= 0.01:
        return None

    cw, ch = SHOUTOUT_CARD_W, SHOUTOUT_CARD_H
    pad = 10
    card = Image.new("RGBA", (cw + pad * 2, ch + pad * 2), (0, 0, 0, 0))
    cd = ImageDraw.Draw(card, "RGBA")

    # Subtle drop shadow & dark translucent charcoal body (#1A1714 @ 88% = alpha 224) with crisp #FFD54F gold border
    cd.rounded_rectangle((pad + 4, pad + 6, pad + cw + 4, pad + ch + 6), radius=19, fill=(6, 5, 4, 152))
    cd.rounded_rectangle(
        (pad - 1, pad - 1, pad + cw + 1, pad + ch + 1),
        radius=18,
        fill=(14, 12, 10, 210),
    )
    cd.rounded_rectangle(
        (pad, pad, pad + cw, pad + ch),
        radius=17,
        fill=(26, 23, 20, 224),
        outline=(*GOLD_HIGHLIGHT, 255),
        width=3,
    )
    # Subtle inner warm highlight bevel along top/edges
    cd.rounded_rectangle(
        (pad + 3, pad + 3, pad + cw - 3, pad + ch - 3),
        radius=14,
        outline=(255, 238, 178, 56),
        width=1,
    )

    # Left side: 92x92 circular portrait frame containing 2.2x zoomed waving procedural chibi portrait
    diam = 90
    p_left = pad + 14
    p_top = pad + (ch - diam) // 2
    p_cx = p_left + diam // 2
    p_cy = p_top + diam // 2

    portrait = Image.new("RGBA", (diam, diam), (0, 0, 0, 0))
    pd = ImageDraw.Draw(portrait, "RGBA")
    pd.ellipse((0, 0, diam - 1, diam - 1), fill=(42, 36, 30, 248))
    _draw_radial_glow(pd, diam * 0.5, diam * 0.46, diam * 0.48, GOLD_HIGHLIGHT, 78)

    # Normalize veteran scale slightly so even #1 leader's tall feather headdress / crown fits cleanly at 2.2x
    base_sc = 1.12 if (walker.get("is_veteran") and (has_clothes or int(walker.get("rank", 0)) == 1)) else 1.0
    p_zoom = 2.2 / base_sc
    has_tall_hat = int(walker.get("rank", 0)) == 1 and (has_clothes or _canonical_era(era) != "Stone Age")
    p_sy = 95.0 if has_tall_hat else (91.0 if int(walker.get("hair_style", 0)) in (1, 2) else 89.0)
    _draw_chibi_citizen(
        pd,
        diam * 0.44,  # nudge slightly left so the raised waving right hand has generous room inside the circle
        p_sy,
        p_zoom,
        walker,
        era,
        fidx,
        t_s,
        facing=1,
        is_spotlighted=True,
        show_new_glint=False,
        has_clothes=has_clothes,
        has_props=has_props,
        has_fire=has_fire,
        is_moving=False,
        scale_mult=1.0,
        is_waving=True,
        show_spotlight_ring=False,
        draw_ground_shadow=False,
        show_leader_aura=False,
    )
    circ_mask = _get_portrait_circle_mask(diam)
    card.paste(portrait, (p_left, p_top), circ_mask)
    cd.ellipse((p_left, p_top, p_left + diam, p_top + diam), outline=(*GOLD_HIGHLIGHT, 232), width=2)
    cd.ellipse((p_left - 2, p_top - 2, p_left + diam + 2, p_top + diam + 2), outline=(255, 248, 214, 72), width=1)

    # Right side text column (x = 116 .. cw - 14)
    rx = pad + 116
    max_tw = cw - 116 - 14

    # 1. Small gold pill tag label (e.g., TRIBAL LEADER, NEW CITIZEN, UPGRADED, GREAT WORK)
    tag_txt = _ascii_safe_ui(str(spotlight.get("tag") or "SPOTLIGHT")).upper()[:18]
    f_tag = fonts.get("card_tag") or fonts["plot_label"]
    tw_tag, th_tag = _measure_text(cd, tag_txt, f_tag)
    pill_w = min(max_tw, int(tw_tag) + 18)
    pill_h = max(21, int(th_tag) + 7)
    pill_y0 = pad + 16
    cd.rounded_rectangle((rx, pill_y0, rx + pill_w, pill_y0 + pill_h), radius=8, fill=(*GOLD_HIGHLIGHT, 248))
    cd.text((rx + pill_w * 0.5, pill_y0 + pill_h * 0.5), tag_txt, fill=(24, 20, 14, 255), font=f_tag, anchor="mm")

    # 2. Main bold white `#ID DisplayName` + gold `[OG]` badge if is_og
    cid = int(walker.get("id", spotlight.get("citizen_id", 0)))
    cname = _ascii_safe_ui(str(walker.get("name") or f"Citizen {cid}"))
    main_txt = f"#{cid} {cname}"
    og_txt = str(walker.get("og_badge") or ("[OG]" if walker.get("is_og") else "")).strip()
    f_main = fonts.get("card_name") or fonts["tag"]
    f_main_sm = fonts.get("card_name_sm") or fonts["plot_label"]
    f_og = fonts.get("card_og") or f_main_sm

    chosen_f = f_main
    mw, _ = _measure_text(cd, main_txt, chosen_f)
    og_gap = 6.0 if og_txt else 0.0
    og_w = _measure_text(cd, og_txt, f_og)[0] if og_txt else 0.0
    if mw + og_gap + og_w > max_tw:
        chosen_f = f_main_sm
        mw, _ = _measure_text(cd, main_txt, chosen_f)
    while len(main_txt) > 4 and (mw + og_gap + og_w > max_tw):
        main_txt = main_txt[:-2].rstrip() + "…"
        mw, _ = _measure_text(cd, main_txt, chosen_f)

    name_y = pad + 61
    cd.text((rx, name_y), main_txt, fill=(255, 252, 246, 255), font=chosen_f, anchor="lm")
    if og_txt:
        cd.text((rx + mw + og_gap, name_y), og_txt, fill=(*GOLD_HIGHLIGHT, 255), font=f_og, anchor="lm")

    # 3. Subtext in warm light grey: `Job • Gen N` (e.g., `Builder • Gen 2`)
    job_lbl = _ascii_safe_ui(str(walker.get("job") or "")).strip()
    gen_num = int(walker.get("gen", 1))
    if job_lbl:
        sub_txt = f"{job_lbl} • Gen {gen_num}"
    else:
        sub_txt = _ascii_safe_ui(str(spotlight.get("subtitle") or f"Gen {gen_num}"))
    f_sub = fonts.get("card_sub") or fonts["plot_label"]
    cd.text((rx, pad + 91), sub_txt[:26], fill=(216, 208, 196, 242), font=f_sub, anchor="lm")

    if alpha < 0.999:
        r, g, b, a = card.split()
        a = a.point(lambda v: int(v * alpha))
        card = Image.merge("RGBA", (r, g, b, a))

    slide_off_x = int(round((1.0 - _clamp(slide_u, 0.0, 1.0)) * -84.0))
    px = SHOUTOUT_CARD_X + slide_off_x - pad
    py = SHOUTOUT_CARD_Y - pad
    frame.paste(card, (px, py), card)
    return (float(SHOUTOUT_CARD_X + slide_off_x), float(SHOUTOUT_CARD_Y), float(SHOUTOUT_CARD_X + slide_off_x + cw), float(SHOUTOUT_CARD_Y + ch))


def _draw_finale_rocket(
    draw: ImageDraw.ImageDraw,
    sx: float,
    sy: float,
    zoom: float,
    t_s: float,
) -> None:
    """Draws the Day 49 Space Age rocket lifting off toward the next seasonal planet."""
    launch_t = max(0.0, t_s - 2.0)
    lift = (launch_t ** 2.15) * 14.5 * zoom
    shake = math.sin(t_s * 55.0) * (3.2 * zoom if launch_t < 2.2 else 1.2 * zoom)
    rx = sx + shake
    ry = sy - lift

    # Launchpad blast ring on ground
    pad_r = 46.0 * zoom
    draw.ellipse((sx - pad_r, sy - pad_r * 0.48, sx + pad_r, sy + pad_r * 0.48), fill=(52, 62, 78, 225), outline=(92, 238, 255, 220), width=max(2, int(3 * zoom)))
    draw.line((sx - 34 * zoom, sy - 6 * zoom, sx - 34 * zoom, sy - 98 * zoom), fill=(116, 128, 146, 235), width=max(2, int(4 * zoom)))

    # Billowing exhaust cloud at pad while ascending
    if t_s >= 1.2 and launch_t < 11.0:
        smoke_fade = _clamp(1.0 - max(0.0, launch_t - 6.0) / 5.0, 0.0, 1.0)
        for k in range(7):
            ang = k * 0.9 + t_s * 1.4
            dist = (14.0 + min(launch_t, 3.5) * 18.0) * zoom * (0.65 + 0.35 * math.sin(ang * 2.0))
            cx_s = sx + math.cos(ang) * dist
            cy_s = sy + math.sin(ang) * dist * 0.42
            sr = (14.0 + (k % 3) * 7.0 + min(launch_t, 2.5) * 6.0) * zoom
            draw.ellipse((cx_s - sr, cy_s - sr * 0.72, cx_s + sr, cy_s + sr * 0.72), fill=(232, 236, 244, int(145 * smoke_fade)))

    if ry < -260:
        return

    # Exhaust flame plume
    if t_s >= 1.0:
        flk = 1.0 + 0.24 * math.sin(t_s * 34.0)
        plen = (42.0 + min(launch_t, 4.0) * 18.0) * zoom * flk
        _draw_radial_glow(draw, rx, ry + 18 * zoom, 52.0 * zoom * flk, (255, 148, 42), 165)
        draw.polygon([(rx - 14 * zoom, ry), (rx, ry + plen), (rx + 14 * zoom, ry)], fill=(255, 118, 28, 245))
        draw.polygon([(rx - 8 * zoom, ry), (rx, ry + plen * 0.65), (rx + 8 * zoom, ry)], fill=(255, 242, 152, 250))

    # Multi-stage metallic rocket fuselage, fins, porthole, and nose cone
    bw = 16.0 * zoom
    bh = 82.0 * zoom
    draw.polygon([(rx - bw, ry - 4 * zoom), (rx - bw * 1.9, ry + 12 * zoom), (rx - bw, ry - 26 * zoom)], fill=(224, 62, 54), outline=_CHIBI_OUTLINE, width=2)
    draw.polygon([(rx + bw, ry - 4 * zoom), (rx + bw * 1.9, ry + 12 * zoom), (rx + bw, ry - 26 * zoom)], fill=(178, 44, 38), outline=_CHIBI_OUTLINE, width=2)
    draw.rounded_rectangle((rx - bw, ry - bh, rx + bw, ry), radius=max(3, int(6 * zoom)), fill=(238, 244, 252), outline=_CHIBI_OUTLINE, width=2)
    draw.rectangle((rx, ry - bh, rx + bw, ry), fill=(196, 208, 224))
    draw.polygon([(rx - bw, ry - bh + 4 * zoom), (rx, ry - bh - 34 * zoom), (rx + bw, ry - bh + 4 * zoom)], fill=(228, 66, 56), outline=_CHIBI_OUTLINE, width=2)
    draw.ellipse((rx - 7 * zoom, ry - bh * 0.66 - 7 * zoom, rx + 7 * zoom, ry - bh * 0.66 + 7 * zoom), fill=(86, 232, 255), outline=_CHIBI_OUTLINE, width=2)


def save_day1_snapshot(
    world: Image.Image,
    state: dict[str, Any],
    plan: dict[str, Any],
    pal: dict[str, Any],
    walkers: list[dict[str, Any]],
    out_path: Path,
) -> Path:
    """Saves a clean 360x360 square overview snapshot of Day 1 for the Day 4+ Flashback PiP."""
    safe_p = _safe_path(out_path)
    safe_p.parent.mkdir(parents=True, exist_ok=True)
    era = str(plan.get("era") or state.get("era") or "Cave Era")
    season_name = str(plan.get("season_name") or state.get("season_name") or "Earth")
    unlocked = set(plan.get("unlocked_techs") or state.get("unlocked_techs") or [])
    has_fire = ("fire" in unlocked)
    has_clothes = ("clothes" in unlocked)

    span = 680.0
    cx, cy = float(CAVE_X), float(CAVE_Y + 62.0)
    x0 = _clamp(cx - span * 0.5, 0.0, WORLD_SIZE - span)
    y0 = _clamp(cy - span * 0.5, 0.0, WORLD_SIZE - span)
    crop = world.crop((int(x0), int(y0), int(x0 + span), int(y0 + span))).resize((360, 360), Image.Resampling.BILINEAR)
    draw = ImageDraw.Draw(crop, "RGBA")
    sc = 360.0 / span

    if has_fire:
        px, py = (PLAZA_X - x0) * sc, (PLAZA_Y - y0) * sc
        _draw_radial_glow(draw, px, py, 56.0 * sc, (255, 152, 42), 118)

    # Render gathered chibi citizens at Day 1 cave mouth (zoom tuned for 360px preview)
    vis = []
    for w in walkers[:18]:
        wx, wy = float(w["hx"]), float(w["hy"])
        if x0 <= wx <= x0 + span and y0 <= wy <= y0 + span:
            vis.append((wy, w, (wx - x0) * sc, (wy - y0) * sc))
    vis.sort(key=lambda item: item[0])
    for _, w, sx, sy in vis:
        facing = 1 if w["id"] % 2 == 0 else -1
        _draw_chibi_citizen(
            draw, sx, sy, 0.85, w, era, fidx=12, t_s=0.4, facing=facing,
            is_spotlighted=(w["rank"] == 1), show_new_glint=False,
            has_clothes=has_clothes, has_props=False, has_fire=has_fire,
        )

    if not has_fire and season_name == "Earth":
        draw.rectangle((0, 0, 360, 360), fill=(16, 28, 60, 38))
    elif season_name == "Frostpunk Ice Age":
        gx, gy = (CAVE_X - x0) * sc, (CAVE_Y - 12 - y0) * sc
        _draw_radial_glow(draw, gx, gy, 88.0 * sc, (255, 136, 38), 96)

    tmp_p = safe_p.with_suffix(".tmp.png")
    crop.save(tmp_p, format="PNG")
    os.replace(tmp_p, safe_p)
    return safe_p


def save_timelapse_keyframe(
    world: Image.Image,
    state: dict[str, Any],
    plan: dict[str, Any],
    pal: dict[str, Any],
    walkers: list[dict[str, Any]],
    out_path: Path,
    fonts: dict[str, Any],
    has_fire: bool,
    has_clothes: bool,
    has_props: bool,
    has_huts: bool,
    dynamic_citizen_ids: set[int] | None = None,
) -> Path:
    """Saves a lightweight 540x960 daily overview keyframe PNG for the 49-day season timelapse recap."""
    safe_p = _safe_path(out_path)
    safe_p.parent.mkdir(parents=True, exist_ok=True)
    era = str(plan.get("era") or state.get("era") or "Cave Era")
    season = int(plan.get("season", state.get("season", 1)))
    season_name = str(plan.get("season_name") or state.get("season_name") or "Earth")
    day = int(plan.get("day", state.get("day", 1)))
    year_lbl = str(plan.get("year_label") or "")

    zoom = 1.02 if not has_huts else 0.88
    vw = OUT_W / zoom
    vh = OUT_H / zoom
    x0 = _clamp(PLAZA_X - vw * 0.5, 0.0, WORLD_SIZE - vw)
    y0 = _clamp((PLAZA_Y - 25.0) - vh * 0.5, 0.0, WORLD_SIZE - vh)
    kw, kh = 540, 960
    img = world.crop((int(x0), int(y0), int(round(x0 + vw)), int(round(y0 + vh)))).resize((kw, kh), Image.Resampling.BILINEAR)
    draw = ImageDraw.Draw(img, "RGBA")
    sx_s = kw / vw
    sy_s = kh / vh

    if has_huts:
        c_era = _canonical_era(era)
        for c in sorted((state.get("citizens") or {}).values(), key=lambda item: float(item["y"])):
            if dynamic_citizen_ids is not None and int(c["id"]) not in dynamic_citizen_ids:
                continue
            bx, by = float(c["x"]), float(c["y"])
            if x0 - 120 <= bx <= x0 + vw + 120 and y0 - 120 <= by <= y0 + vh + 120:
                sp = _make_building_sprite(int(c.get("building_level", 1)), str(c.get("status") or "active"), pal, c_era)
                es = sx_s
                sw, sh = max(6, int(round(SPRITE_W * es))), max(6, int(round(SPRITE_H * es)))
                scaled = sp.resize((sw, sh), Image.Resampling.BILINEAR)
                img.paste(scaled, (int(round((bx - x0) * sx_s - SPRITE_AX * es)), int(round((by - y0) * sy_s - SPRITE_AY * es))), scaled)

    if has_fire:
        px, py = (PLAZA_X - x0) * sx_s, (PLAZA_Y - y0) * sy_s
        _draw_radial_glow(draw, px, py, 60.0 * sx_s, (92, 238, 255) if _canonical_era(era) == "Space Age" else (255, 152, 42), 118)
    elif season_name == "Earth":
        draw.rectangle((0, 0, kw, kh), fill=(14, 24, 54, 62))

    for w in sorted(walkers[:45], key=lambda item: float(item["hy"])):
        wx, wy = float(w["hx"]), float(w["hy"])
        if x0 <= wx <= x0 + vw and y0 <= wy <= y0 + vh:
            _draw_chibi_citizen(
                draw, (wx - x0) * sx_s, (wy - y0) * sy_s, max(0.75, sx_s * 1.15),
                w, era, fidx=10, t_s=1.0, facing=1 if w["id"] % 2 == 0 else -1,
                has_clothes=has_clothes, has_props=has_props, has_fire=has_fire,
            )

    # Compact timelapse HUD ribbon
    accent = pal["accent"]
    draw.rounded_rectangle((22, 38, kw - 22, 114), radius=16, fill=(14, 18, 24, 224), outline=(*accent, 230), width=2)
    f_hi = fonts.get("timelapse_title") or _load_font(20)
    f_lo = fonts.get("timelapse_sub") or _load_font(14)
    draw.text((kw // 2, 64), f"S{season} {season_name.upper()}  •  DAY {day}/49", fill=(255, 250, 236), font=f_hi, anchor="mm")
    draw.text((kw // 2, 92), f"{year_lbl}  •  {era.upper()}  •  POP {int(plan.get('total_population', len(walkers)))}", fill=accent, font=f_lo, anchor="mm")

    tmp_p = safe_p.with_suffix(".tmp.png")
    img.save(tmp_p, format="PNG")
    os.replace(tmp_p, safe_p)
    return safe_p


def build_season_recap_video(
    season: int,
    timelapse_dir: Path,
    out_mp4: Path,
    era: str = "Space Age",
    seconds_per_day: float = 1.0,
) -> Path | None:
    """Stitches daily `s{season}_day*.png` keyframes into a 9:16 '49 Days in 49 Seconds' recap MP4."""
    safe_dir = _safe_path(timelapse_dir)
    if not safe_dir.is_dir():
        return None
    frames = sorted(safe_dir.glob(f"s{int(season)}_day*.png"))
    if len(frames) < 2:
        return None
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise RuntimeError("ffmpeg not found on PATH.")

    safe_out = _safe_path(out_mp4)
    safe_out.parent.mkdir(parents=True, exist_ok=True)
    dur_s = max(2.0, len(frames) * float(seconds_per_day))

    concat_txt = _safe_path(safe_out.parent / f".recap_s{int(season)}_list.txt")
    lines: list[str] = []
    for fp in frames:
        esc = str(fp.resolve()).replace("'", "'\\''")
        lines.append(f"file '{esc}'")
        lines.append(f"duration {float(seconds_per_day):.3f}")
    # Repeat final frame per FFmpeg concat demuxer spec so its full duration is preserved.
    last_esc = str(frames[-1].resolve()).replace("'", "'\\''")
    lines.append(f"file '{last_esc}'")
    concat_txt.write_text("\n".join(lines) + "\n", encoding="utf-8")

    music_wav = _safe_path(safe_out.parent / f".recap_s{int(season)}_music.wav")
    generate_era_music_bed(era, music_wav, duration_s=min(55.0, max(12.0, dur_s + 1.0)))

    fade_out_st = max(0.0, dur_s - 1.2)
    cmd = [
        ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
        "-f", "concat", "-safe", "0", "-i", str(concat_txt),
        "-stream_loop", "-1", "-i", str(music_wav),
        "-vf", f"scale={OUT_W}:{OUT_H}:flags=lanczos,fps={FPS},format=yuv420p",
        "-af", f"atrim=0:{dur_s:.3f},volume=0.38,afade=t=in:st=0:d=0.8,afade=t=out:st={fade_out_st:.3f}:d=1.2",
        "-c:v", "libx264", "-preset", "fast", "-crf", "19",
        "-movflags", "+faststart",
        "-c:a", "aac", "-b:a", "128k", "-ar", "44100", "-ac", "2",
        "-t", f"{dur_s:.3f}",
        str(safe_out),
    ]
    try:
        subprocess.run(cmd, check=True, timeout=180)
    finally:
        for tmp_f in (concat_txt, music_wav):
            try:
                if tmp_f.is_file():
                    tmp_f.unlink()
            except OSError:
                pass
    print(f"[RECAP] Exported {len(frames)}-day timelapse recap to {safe_out} ({dur_s:.1f}s).")
    return safe_out


def render_episode(
    state: dict[str, Any],
    plan: dict[str, Any],
    voice_mp3: Path,
    out_mp4: Path,
    snapshot_path: Path | None = None,
    timelapse_dir: Path | None = None,
    save_artifacts: bool = True,
    recap_out: Path | None = None,
) -> Path:
    t0 = time.time()
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise RuntimeError("ffmpeg not found on PATH.")

    script = str(plan.get("script") or "").strip()
    if not script:
        raise ValueError("episode_plan.json is missing `script`.")

    season = int(plan.get("season", state.get("season", 1)))
    season_name = str(plan.get("season_name") or state.get("season_name") or "Earth")
    day = int(plan.get("day", state.get("day", 1)))
    era = str(plan.get("era") or state.get("era") or "Cave Era")
    c_era = _canonical_era(era)
    era_index = int(plan.get("era_index", state.get("era_index", max(0, (day - 1) // 7))))
    unlocked = set(plan.get("unlocked_techs") or state.get("unlocked_techs") or [])

    has_fire = (era_index >= 1) or (day >= 2) or ("fire" in unlocked)
    has_clothes = (era_index >= 1) or (day >= 3) or ("clothes" in unlocked)
    has_huts = (era_index >= 1) or (day >= 4) or ("huts" in unlocked)
    has_wheel = (era_index >= 1) or (day >= 5) or ("wheel" in unlocked)
    has_tools = (era_index >= 1) or (day >= 6) or ("tools" in unlocked)
    has_props = has_huts or has_tools

    is_ice_warning = bool(plan.get("is_ice_age_warning"))
    is_flood_warning = bool(plan.get("is_flood_warning"))
    is_plague = bool(plan.get("is_plague_crisis"))
    is_finale = bool(plan.get("is_season_finale"))
    has_river_boats = (day >= 10) or ("river_boats" in unlocked)

    pal = _resolve_world_palette(era, season_name, era_index)

    voice_dur, word_events = generate_voiceover(script, voice_mp3)
    # Keep natural breathing tail safely inside the 22–30s target window.
    total_dur = max(voice_dur + 0.55, 22.2)
    total_frames = int(round(total_dur * FPS))

    raw_wps = list(plan.get("waypoints") or [])
    orig_end = max((float(w.get("t_end", 0.0)) for w in raw_wps), default=26.5) or 26.5
    scale_t = total_dur / orig_end
    waypoints = [
        {
            **w,
            "t_start": float(w.get("t_start", 0.0)) * scale_t,
            "t_end": float(w.get("t_end", orig_end)) * scale_t,
        }
        for w in raw_wps
    ]
    chunks = build_caption_chunks(word_events, raw_script=script, max_words=3, max_chars=19)

    # Generate seamless 35-second procedural era music bed & mix with voice + warm SFX.
    t_mus = time.time()
    music_wav = _safe_path(voice_mp3.parent / "music_bed.wav")
    generate_era_music_bed(era, music_wav, duration_s=35.0)
    mixed_wav = _safe_path(voice_mp3.parent / "mixed_audio.wav")
    _mix_audio_with_music_and_sfx(voice_mp3, music_wav, total_dur, list(plan.get("sfx_cues") or []), mixed_wav)
    print(f"[AUDIO] Synthesized 35s '{era}' music bed (-20 dB) + mixed voice/SFX in {time.time() - t_mus:.2f}s.")

    citizens = list((state.get("citizens") or {}).values())
    is_empty_launch = bool(plan.get("is_empty_launch")) or (day == 1 and len(citizens) == 0)
    roadmap_teaser = str(plan.get("roadmap_teaser") or ("FIRE → CLOTHES → HUTS → WHEEL → BRONZE AGE" if is_empty_launch else ""))
    districts = list(state.get("districts") or []) if has_huts else []
    all_monuments = list(state.get("monuments") or [])
    monuments = all_monuments if has_huts else [m for m in all_monuments if str(m.get("kind")) in ("original_cave", "landing_pad")]
    new_ids = set(int(x) for x in (plan.get("new_citizen_ids") or []))
    up_ids = set(int(x) for x in (plan.get("upgraded_citizen_ids") or []))
    up_levels = dict(plan.get("upgraded_levels") or {})
    spot_ids = set(int(x) for x in (plan.get("spotlight_citizen_ids") or []))
    top3_ids = {int(t["id"]): int(t["rank"]) for t in (plan.get("top3") or []) if isinstance(t, dict)}
    gw = plan.get("great_work")
    gw_id = int(gw["citizen_id"]) if isinstance(gw, dict) and gw.get("citizen_id") else -1
    has_disaster = bool(plan.get("disaster"))
    disaster_name = str((plan.get("disaster") or {}).get("name") or "")
    has_dog_tamed = bool(plan.get("dog_tamed")) or ("dog_tamed" in unlocked) or (day >= 3) or (era_index >= 1)
    is_ice_age_active = _is_ice_age_active(day, season_name, is_ice_warning=is_ice_warning, disaster_name=disaster_name)
    has_colosseum = (day >= 17) or ("colosseum" in unlocked)

    beat_starts = {str(w.get("beat")): float(w["t_start"]) for w in waypoints}
    t_spawn_beat = beat_starts.get("spawn", total_dur * 0.16)
    t_up_beat = beat_starts.get("upgrade", total_dur * 0.33)
    t_roadmap_start = beat_starts.get("roadmap", total_dur * 0.50) + 0.35
    spawn_focus_id = next((int(w.get("focus_id", -1)) for w in waypoints if w.get("beat") == "spawn"), -1)
    up_focus_id = next((int(w.get("focus_id", -1)) for w in waypoints if w.get("beat") == "upgrade"), -1)
    all_focus_ids = {int(w.get("focus_id", -1)) for w in waypoints if int(w.get("focus_id", -1)) >= 0}
    for w_sp in waypoints:
        sp_meta = w_sp.get("spotlight")
        if isinstance(sp_meta, dict) and sp_meta.get("citizen_id") is not None:
            sp_cid = int(sp_meta["citizen_id"])
            if sp_cid >= 0:
                all_focus_ids.add(sp_cid)

    # Pre-render reusable sprites for animated newly spawned / upgraded buildings (Day 4+ only).
    # Cap active pop-in sprites at 32 prioritized plots so 230-350 citizen days stay fast on CPU!
    if has_huts:
        raw_dyn = new_ids | up_ids
        if len(raw_dyn) > 32:
            prio_dyn: list[int] = []
            for pid in (spawn_focus_id, up_focus_id, gw_id, *top3_ids.keys(), *spot_ids, *sorted(up_ids), *sorted(new_ids)):
                if pid in raw_dyn and pid not in prio_dyn:
                    prio_dyn.append(pid)
                if len(prio_dyn) >= 32:
                    break
            dynamic_ids = set(prio_dyn)
        else:
            dynamic_ids = raw_dyn
    else:
        dynamic_ids = set()
    sprite_cache: dict[tuple[int, str], Image.Image] = {}
    if has_huts:
        for lvl in (1, 2, 3, 4):
            sprite_cache[(lvl, "active")] = _make_building_sprite(lvl, "active", pal, c_era, is_frosted=is_ice_age_active)
        sprite_cache[(1, "ruined")] = _make_building_sprite(1, "ruined", pal, c_era, is_frosted=is_ice_age_active)

    dynamic_buildings: list[dict[str, Any]] = []
    building_label_plots: list[tuple[int, str, float, float, bool]] = []
    if has_huts:
        for c in sorted(citizens, key=lambda item: float(item["y"])):
            cid = int(c["id"])
            cx_b, cy_b = float(c["x"]), float(c["y"])
            if math.hypot(cx_b - CAVE_X, cy_b - CAVE_Y) < 180.0:
                continue
            if has_colosseum and season_name == "Earth" and math.hypot(cx_b - 1585.0, cy_b - 1345.0) < 140.0:
                continue
            if len(building_label_plots) < 600 or cid in all_focus_ids or cid in top3_ids or cid in spot_ids or cid in up_ids:
                is_vip_b = (cid in top3_ids) or (cid in spot_ids) or (cid in up_ids) or (cid == gw_id)
                building_label_plots.append((cid, str(c.get("display_name") or f"C{cid}"), cx_b, cy_b, is_vip_b))
            if cid not in dynamic_ids:
                continue
            cur_lvl = max(1, min(4, int(c.get("building_level", 1))))
            info_u = up_levels.get(str(cid))
            from_lvl = int(info_u.get("from", 1)) if isinstance(info_u, dict) else 1
            is_up = cid in up_ids
            is_new = cid in new_ids
            # Focused plot triggers shortly after the camera lands so viewer catches the entire 0.4s pop!
            spawn_t = t_spawn_beat + (0.28 if cid == spawn_focus_id else 0.18 + (cid % 5) * 0.08)
            up_t = t_up_beat + (0.30 if cid == up_focus_id else 0.20 + (cid % 4) * 0.09)
            dynamic_buildings.append({
                "id": cid,
                "x": cx_b,
                "y": cy_b,
                "status": str(c.get("status") or "active"),
                "from_lvl": from_lvl,
                "to_lvl": cur_lvl,
                "is_new": is_new,
                "is_up": is_up,
                "spawn_t": spawn_t,
                "up_t": up_t,
            })

    print(f"[RENDER] Baking 2400x2400 world (S{season} {season_name}, Day {day}/49, {era}, huts={has_huts}, fire={has_fire}, wheel={has_wheel}, ice={is_ice_age_active}, dog={has_dog_tamed})...")
    t_bake = time.time()
    placed_trees: list[tuple[float, float, float, int]] = []
    world = bake_world_canvas(
        state,
        dynamic_citizen_ids=dynamic_ids,
        is_ice_age_active=is_ice_age_active,
        out_trees=placed_trees,
    )
    bridge_sprite: Image.Image | None = (
        _make_river_bridge_sprite(pal, c_era)
        if (has_huts and season_name in ("Earth", "Frostpunk Ice Age"))
        else None
    )
    vignette = _build_vignette_overlay()
    print(f"[RENDER] World baked in {time.time() - t_bake:.2f}s ({len(placed_trees)} trees). Streaming {total_frames} frames ({total_dur:.2f}s @ {FPS}fps)...")

    # Spatial obstacle list (cave cliff, campfire, buildings, monuments, colosseum, trees) so people & animals NEVER clip through structures!
    solid_obstacles = _build_solid_obstacles(
        citizens=citizens,
        monuments=monuments,
        trees=placed_trees,
        has_huts=has_huts,
        has_fire=has_fire,
        has_colosseum=(has_colosseum and season_name == "Earth"),
    )
    baked_buildings_index: list[tuple[float, float, int, str]] = []
    if has_huts:
        for c in citizens[:850]:
            cid_bi = int(c["id"])
            if cid_bi in dynamic_ids:
                continue
            bx_bi, by_bi = float(c["x"]), float(c["y"])
            if math.hypot(bx_bi - CAVE_X, by_bi - CAVE_Y) < 180.0:
                continue
            if has_colosseum and season_name == "Earth" and math.hypot(bx_bi - 1585.0, by_bi - 1345.0) < 140.0:
                continue
            baked_buildings_index.append((
                bx_bi,
                by_bi,
                max(1, min(4, int(c.get("building_level", 1)))),
                str(c.get("status") or "active"),
            ))

    fonts = {
        "hud_title": _load_font(28),
        "hud_title_sm": _load_font(23),
        "hud_sub": _load_font(21),
        "hud_bar": _load_font(19),
        "watermark": _load_font(20),
        "banner": _load_font(24),
        "mon_label": _load_font(17),
        "plot_label": _load_font(15),
        "tag": _load_font(18),
        "pop": _load_font(22),
        "pip_label": _load_font(18),
        "card_tag": _load_font(12),
        "card_name": _load_font(20),
        "card_name_sm": _load_font(16),
        "card_og": _load_font(14),
        "card_sub": _load_font(15),
        "roadmap": _load_font(18),
        "timelapse_title": _load_font(20),
        "timelapse_sub": _load_font(14),
        # 3-frame pop-in caption font steps: 0.92 -> 0.96 -> 1.00
        "cap_norm_steps": (_load_font(57), _load_font(60), _load_font(62)),
        "cap_hi_steps": (_load_font(63), _load_font(66), _load_font(68)),
    }

    # Always include spotlight/focus, Top 3, and Great Work citizens in walkers even when pop > 120.
    walker_source: list[dict[str, Any]] = []
    seen_w_ids: set[int] = set()
    priority_w_ids = set(all_focus_ids) | set(top3_ids.keys()) | ({gw_id} if gw_id >= 0 else set())
    for c in citizens:
        cid = int(c["id"])
        if cid in priority_w_ids and cid not in seen_w_ids and c.get("status") != "ruined":
            walker_source.append(c)
            seen_w_ids.add(cid)
    for c in citizens:
        if len(walker_source) >= 120:
            break
        cid = int(c["id"])
        if cid not in seen_w_ids and c.get("status") != "ruined":
            walker_source.append(c)
            seen_w_ids.add(cid)

    # Cut walking speed by ~65% (WALKER_SPEED_FACTOR = 0.35); keep Day 5 Wheel speed bonus gentle (1.15x).
    speed_mult = 1.15 if has_wheel else 1.0
    walkers: list[dict[str, Any]] = []
    for idx_c, c in enumerate(walker_source):
        cid = int(c["id"])
        crng = random.Random(cid * 7919 + 13)
        rank = top3_ids.get(cid, 0)
        if not has_huts:
            # Days 1-3: citizens gather strictly IN FRONT of the cave mouth & AROUND the campfire stone ring!
            if cid == spawn_focus_id:
                hx, hy = float(CAVE_X - 102.0), float(PLAZA_Y - 6.0)
                tx, ty = float(CAVE_X - 82.0), float(PLAZA_Y + 44.0)
            elif rank == 1:
                hx, hy = float(PLAZA_X + 74.0), float(PLAZA_Y - 8.0)
                tx, ty = float(PLAZA_X + 94.0), float(PLAZA_Y + 34.0)
            else:
                # Natural arc strictly south & flanking the campfire (never onto the rocky cave face or through flames!)
                arc_u = ((idx_c * 0.6180339887) % 1.0)
                ring_ang = math.radians(-18.0 + arc_u * 216.0)
                ring_r = 72.0 + (idx_c % 4) * 26.0
                hx = float(PLAZA_X) + math.cos(ring_ang) * ring_r * 1.18
                hy = max(float(CAVE_Y + 56.0), float(PLAZA_Y) + math.sin(ring_ang) * ring_r * 0.78)
                t_ang = ring_ang + (0.34 if idx_c % 2 == 0 else -0.34)
                t_ang = _clamp(t_ang, math.radians(-22.0), math.radians(202.0))
                tx = float(PLAZA_X) + math.cos(t_ang) * ring_r * 1.18
                ty = max(float(CAVE_Y + 56.0), float(PLAZA_Y) + math.sin(t_ang) * ring_r * 0.78)
        else:
            # Start cleanly on the front door apron south of the citizen's hut (never inside the house roof!)
            hx, hy = float(c["x"]), float(c["y"]) + 32.0
            if districts and cid % 3 == 0:
                dist = districts[cid % len(districts)]
                tx, ty = float(dist["x"]) + ((cid * 29) % 70 - 35), float(dist["y"]) + 68.0 + ((cid * 17) % 24 - 12)
            else:
                ang = (cid * 1.17) % (2.0 * math.pi)
                tx, ty = PLAZA_X + 118.0 * math.cos(ang), PLAZA_Y + 118.0 * math.sin(ang)

        w_path = _build_safe_walker_path(
            hx, hy, tx, ty, solid_obstacles, season_name, has_huts=has_huts, has_fire=has_fire,
        )
        hx, hy = w_path[0]
        tx, ty = w_path[-1]
        job = str(c.get("job") or "Forager")
        streak = int(c.get("streak", 1))
        b_lvl = int(c.get("building_level", 1))
        is_veteran = (rank in (1, 2, 3)) or (streak >= 3) or (b_lvl >= 3)
        if rank == 1:
            cape_col = (232, 178, 42)     # gold
        elif rank == 2:
            cape_col = (52, 112, 218)     # royal blue
        elif rank == 3:
            cape_col = (204, 52, 58)      # crimson
        else:
            cape_col = _CHIBI_CAPE_COLORS[crng.randrange(len(_CHIBI_CAPE_COLORS))]
        is_og = bool(c.get("is_og", False))
        legacy_badges = list(c.get("legacy_badges") or [])
        init_facing = 1 if (w_path[min(1, len(w_path) - 1)][0] - hx) >= 0.0 else -1
        walkers.append({
            "id": cid,
            "name": str(c.get("display_name") or f"C{cid}"),
            "gen": int(c.get("dynasty_gen", 1)),
            "job": job,
            "color": JOB_COLORS.get(job, (242, 186, 56)),
            "skin": _CHIBI_SKIN_TONES[crng.randrange(len(_CHIBI_SKIN_TONES))],
            "hair_color": _CHIBI_HAIR_COLORS[crng.randrange(len(_CHIBI_HAIR_COLORS))],
            "hair_style": crng.randrange(4),   # 0=short crop, 1=spiky tuft, 2=bun/ponytail, 3=headband/bald
            "band_color": _CHIBI_BAND_COLORS[crng.randrange(len(_CHIBI_BAND_COLORS))],
            "outfit_idx": crng.randrange(4),
            "hx": hx,
            "hy": hy,
            "tx": tx,
            "ty": ty,
            "path": w_path,
            "speed": (0.14 + (cid % 5) * 0.024) * WALKER_SPEED_FACTOR * speed_mult,
            "phase": 0.0 if (cid in all_focus_ids or rank == 1) else ((cid * 0.73) % (2.0 * math.pi)),
            "cycle_offset_s": 2.2 if (cid in all_focus_ids) else ((cid * 1.37) % WALKER_CYCLE_S),
            "eff_t": 0.0,
            "facing": init_facing,
            "hero": int(c.get("hero_badges", 0)) > 0,
            "rank": rank,
            "streak": streak,
            "building_level": b_lvl,
            "gold": int(c.get("gold", 0)),
            "is_veteran": is_veteran,
            "cape_color": cape_col,
            "is_new": cid in new_ids,
            "is_up": cid in up_ids,
            "is_og": is_og,
            "legacy_badges": legacy_badges,
            "og_badge": _format_og_badge(is_og, legacy_badges, season),
        })

    walkers_by_id: dict[int, dict[str, Any]] = {int(w_item["id"]): w_item for w_item in walkers}

    # Precompute frozen citizen IDs per camera beat (active focus_id + spotlight citizen_id + named in callout).
    beat_frozen_ids: list[set[int]] = []
    for wp_item in waypoints:
        f_set: set[int] = set()
        fid = int(wp_item.get("focus_id", -1))
        if fid >= 0:
            f_set.add(fid)
        sp_meta = wp_item.get("spotlight")
        if isinstance(sp_meta, dict) and sp_meta.get("citizen_id") is not None:
            sp_cid = int(sp_meta["citizen_id"])
            if sp_cid >= 0:
                f_set.add(sp_cid)
        callout_txt = str(wp_item.get("callout") or "").upper()
        if callout_txt:
            callout_tokens = set(re.findall(r"[A-Z0-9]+", callout_txt))
            for w_item in walkers:
                wname_u = re.sub(r"[^A-Z0-9]", "", str(w_item["name"]).upper())
                if len(wname_u) >= 3 and wname_u in callout_tokens:
                    f_set.add(int(w_item["id"]))
        beat_frozen_ids.append(f_set)

    # Procedural Chunky Chibi wildlife roster routed cleanly around all trees, houses, cave, fire, monuments & river!
    wildlife_actors = _build_wildlife_actors(day, season_name, has_dog_tamed=has_dog_tamed, districts=districts)
    for animal in wildlife_actors:
        sp_k = str(animal.get("species") or "")
        arx, ary = (24.0, 14.0) if sp_k == "mammoth" else ((18.0, 10.0) if sp_k == "ox" else (14.0, 9.0))
        a_path = _build_safe_entity_path(
            float(animal["hx"]), float(animal["hy"]),
            float(animal["tx"]), float(animal["ty"]),
            solid_obstacles, arx, ary, season_name, has_bridge=False, steps=18,
        )
        animal["path"] = a_path
        animal["hx"], animal["hy"] = a_path[0]
        animal["tx"], animal["ty"] = a_path[-1]

    # Resolve Day 1 Flashback snapshot path (save on Day 1, load on Day 4+ for 1.5s PiP!).
    rel_snap = str(plan.get("day1_snapshot_path") or state.get("day1_snapshot_path") or f"state/snapshots/s{season}_day1.png")
    eff_snap_path = snapshot_path if snapshot_path is not None else (ROOT_DIR / rel_snap)
    if save_artifacts and day == 1:
        try:
            saved_snap = save_day1_snapshot(world, state, plan, pal, walkers, eff_snap_path)
            print(f"[SNAPSHOT] Saved Day 1 360x360 snapshot to {saved_snap}")
        except Exception as exc:
            print(f"[WARN] Could not save Day 1 snapshot: {exc}")

    day1_pip_img: Image.Image | None = None
    if day >= 4:
        try:
            safe_snap = _safe_path(eff_snap_path)
            if safe_snap.is_file():
                day1_pip_img = Image.open(safe_snap).convert("RGB")
                print(f"[PIP] Loaded Day 1 flashback snapshot from {safe_snap}")
        except Exception as exc:
            print(f"[WARN] Could not load Day 1 flashback snapshot: {exc}")

    # Save daily timelapse keyframe (`state/timelapse/s{season}_day{day:02d}.png`).
    eff_tl_dir = timelapse_dir if timelapse_dir is not None else DEFAULT_TIMELAPSE_DIR
    if save_artifacts:
        try:
            tl_file = eff_tl_dir / f"s{season}_day{day:02d}.png"
            save_timelapse_keyframe(
                world, state, plan, pal, walkers, tl_file, fonts,
                has_fire=has_fire, has_clothes=has_clothes, has_props=has_props, has_huts=has_huts,
                dynamic_citizen_ids=dynamic_ids,
            )
            print(f"[TIMELAPSE] Saved daily keyframe {tl_file}")
        except Exception as exc:
            print(f"[WARN] Could not save timelapse keyframe: {exc}")

    # Rotating windmills ONLY in Medieval / Industrial / Modern / Space (never Cave/Bronze/Classical!).
    windmills = [
        (float(d["x"]) + 49.0, float(d["y"]) - 50.0)
        for d in districts
        if c_era not in ("Stone Age", "Bronze & Iron Age")
        and any(k in str(d.get("tag") or "").upper() for k in ("FARM", "MILL", "HUNT"))
    ]
    water_pools = [_resolve_monument_pos(m) for m in monuments if str(m.get("kind")) == "fountain"]

    # Corner plaza torches only exist once plaza/huts unlock (Day 4+); braziers on L4 Stone Age towers.
    torch_spots: list[tuple[float, float, float]] = []
    if has_fire and has_huts:
        torch_spots.extend([
            (PLAZA_X - 112.0, PLAZA_Y - 112.0, 26.0),
            (PLAZA_X + 112.0, PLAZA_Y - 112.0, 26.0),
            (PLAZA_X - 112.0, PLAZA_Y + 112.0, 26.0),
            (PLAZA_X + 112.0, PLAZA_Y + 112.0, 26.0),
        ])
        if c_era == "Stone Age":
            for c in citizens:
                if int(c.get("building_level", 1)) >= 4 and c.get("status") != "ruined":
                    torch_spots.append((float(c["x"]), float(c["y"]) - 78.0, 24.0))

    # Horizontal river shimmer ripple streaks.
    river_streaks = [
        (float(80 + i * 74), river_center_y(80 + i * 74) + ((i * 29) % 108 - 54), 34.0 + (i % 4) * 14.0, 18.0 + (i % 3) * 8.0, i * 0.71)
        for i in range(32)
    ]

    # Pre-baked radial directions for 8-particle sparkle burst.
    burst_angles = [k * (2.0 * math.pi / 8.0) + 0.25 for k in range(8)]
    has_orig_cave_monument = any(str(m.get("kind")) == "original_cave" for m in monuments)

    safe_out = _safe_path(out_mp4)
    safe_out.parent.mkdir(parents=True, exist_ok=True)
    ff_cmd = [
        ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
        "-f", "rawvideo", "-vcodec", "rawvideo",
        "-pix_fmt", "rgb24", "-s", f"{OUT_W}x{OUT_H}", "-r", str(FPS),
        "-i", "pipe:0",
        "-i", str(mixed_wav),
        "-map", "0:v:0", "-map", "1:a:0",
        "-c:v", "libx264", "-preset", "fast", "-crf", "18",
        "-maxrate", "16M", "-bufsize", "28M",
        "-pix_fmt", "yuv420p", "-r", str(FPS),
        "-movflags", "+faststart",
        "-c:a", "aac", "-b:a", "192k", "-ar", "44100", "-ac", "2",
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
            cam_x, cam_y, zoom, wp = _sample_camera(t_s, waypoints)
            active_focus_id = int(wp.get("focus_id", -1))

            if has_disaster and t_s < 2.6:
                amp = 4.5 * (1.0 - t_s / 2.6)
                cam_x += amp * math.sin(t_s * 38.0)
                cam_y += amp * math.cos(t_s * 33.0)
            elif is_finale and 1.8 <= t_s <= 6.2:
                amp = 5.5 * (1.0 - (t_s - 1.8) / 4.4)
                cam_x += amp * math.sin(t_s * 49.0)
                cam_y += amp * math.cos(t_s * 41.0)

            vw = OUT_W / zoom
            vh = OUT_H / zoom
            x0 = _clamp(cam_x - vw * 0.5, 0.0, WORLD_SIZE - vw)
            y0 = _clamp(cam_y - vh * 0.5, 0.0, WORLD_SIZE - vh)
            x1 = x0 + vw
            y1 = y0 + vh

            # Subpixel floating-point BICUBIC resize eliminates staircase micro-jitter and keeps terrain/lines razor-sharp!
            frame = world.resize(
                (OUT_W, OUT_H), resample=Image.Resampling.BICUBIC, box=(x0, y0, x1, y1),
            )
            sx_scale = OUT_W / vw
            sy_scale = OUT_H / vh

            def to_screen(wx: float, wy: float) -> tuple[float, float]:
                return (wx - x0) * sx_scale, (wy - y0) * sy_scale

            draw = ImageDraw.Draw(frame, "RGBA")

            # 0b. Slow drifting cloud shadows gliding across the valley floor for rich 2.5D depth.
            if season_name in ("Earth", "Sky Islands", "Ocean World") and not is_empty_launch:
                for cl_i in range(2):
                    cl_wx = ((cl_i * 1280.0 + t_s * (18.0 + cl_i * 7.0)) % (WORLD_SIZE + 800.0)) - 400.0
                    cl_wy = 760.0 + cl_i * 680.0 + math.sin(t_s * 0.12 + cl_i) * 45.0
                    csx, csy = to_screen(cl_wx, cl_wy)
                    crx, cry = (285.0 + cl_i * 55.0) * zoom, (112.0 + cl_i * 22.0) * zoom
                    if -crx <= csx <= OUT_W + crx and -cry <= csy <= OUT_H + cry:
                        draw.ellipse((csx - crx, csy - cry, csx + crx, csy + cry), fill=(12, 20, 14, 15))
                        draw.ellipse((csx - crx * 0.65, csy - cry * 0.62, csx + crx * 0.65, csy + cry * 0.62), fill=(12, 20, 14, 11))

            # 1. Subtle horizontal animated shimmer/ripple lines on the river (Earth/Ocean/Frostpunk).
            if season_name not in ("Mars Colony", "Sky Islands") or era_index >= 4:
                for rx0, ry0, rlen, rspd, rph in river_streaks:
                    gx = ((rx0 + t_s * rspd) % (WORLD_SIZE - 120)) + 60.0
                    gy = river_center_y(gx) + (ry0 - river_center_y(rx0))
                    if x0 - 90 <= gx <= x1 + 90 and y0 - 40 <= gy <= y1 + 40:
                        shimmer = 0.45 + 0.55 * math.sin(t_s * 3.4 + rph)
                        sx, sy = to_screen(gx, gy)
                        half_l = rlen * 0.5 * zoom
                        alpha = int(125 * shimmer)
                        draw.line((sx - half_l, sy, sx + half_l, sy), fill=(238, 250, 245, alpha), width=max(2, int(2.6 * zoom)))
                        draw.line((sx - half_l * 0.55, sy + 5 * zoom, sx + half_l * 0.55, sy + 5 * zoom), fill=(255, 244, 210, int(alpha * 0.65)), width=max(1, int(1.6 * zoom)))

            # 1b. Animated wooden Bronze Age river sailboats (Day 10+ `river_boats` unlock!) — drawn UNDER the bridge!
            if has_river_boats and season_name == "Earth":
                for b_idx in range(3):
                    dir_b = 1 if b_idx % 2 == 0 else -1
                    bx_w = ((420.0 + b_idx * 740.0 + dir_b * t_s * (46.0 + b_idx * 10.0)) % (WORLD_SIZE - 260)) + 130.0
                    by_w = river_center_y(bx_w) + (-18.0 if b_idx == 0 else (16.0 if b_idx == 1 else -4.0))
                    if x0 - 110 <= bx_w <= x1 + 110 and y0 - 80 <= by_w <= y1 + 80:
                        bsx, bsy = to_screen(bx_w, by_w)
                        bob_b = math.sin(t_s * 3.8 + b_idx * 2.1) * 2.2 * zoom
                        bsy += bob_b
                        # Subtle shadow darkening as the boat glides under the river bridge shadow apron
                        in_br_shadow = has_huts and abs(bx_w - PLAZA_X) < 78.0
                        shade_b = 0.68 if in_br_shadow else 1.0
                        hull_col = (int(128 * shade_b), int(80 * shade_b), int(40 * shade_b))
                        sail_col = (int(248 * shade_b), int(238 * shade_b), int(210 * shade_b))
                        # Soft water shadow under hull + trailing white wake
                        draw.ellipse((bsx - 24 * zoom, bsy + 3 * zoom, bsx + 24 * zoom, bsy + 12 * zoom), fill=(12, 34, 48, 86))
                        draw.line((bsx - dir_b * 26 * zoom, bsy + 5 * zoom, bsx - dir_b * 62 * zoom, bsy + 9 * zoom), fill=(228, 248, 255, int(130 * shade_b)), width=max(2, int(2.2 * zoom)))
                        # Wooden hull
                        hw_b, hh_b = 26.0 * zoom, 8.5 * zoom
                        draw.polygon([(bsx - hw_b, bsy), (bsx + hw_b, bsy), (bsx + hw_b * 0.72, bsy + hh_b), (bsx - hw_b * 0.72, bsy + hh_b)], fill=hull_col, outline=_CHIBI_OUTLINE, width=2)
                        # Mast + billowed cream triangular sail
                        draw.line((bsx, bsy, bsx, bsy - 36 * zoom), fill=(84, 52, 26), width=max(2, int(3.0 * zoom)))
                        draw.polygon([(bsx, bsy - 34 * zoom), (bsx + dir_b * 24 * zoom, bsy - 10 * zoom), (bsx, bsy - 7 * zoom)], fill=sail_col, outline=(86, 68, 44), width=2)

            # 1b-overlay. Composite solid river bridge deck & railings OVER boats/ripples (and UNDER walking citizens!).
            if bridge_sprite is not None:
                br_wy = river_center_y(PLAZA_X)
                if x0 - 120 <= PLAZA_X <= x1 + 120 and y0 - 160 <= br_wy <= y1 + 160:
                    br_sx, br_sy = to_screen(PLAZA_X, br_wy)
                    bw_s = max(8, int(round(bridge_sprite.width * zoom)))
                    bh_s = max(8, int(round(bridge_sprite.height * zoom)))
                    scaled_br = bridge_sprite.resize((bw_s, bh_s), Image.Resampling.BICUBIC)
                    frame.paste(scaled_br, (int(round(br_sx - bw_s * 0.5)), int(round(br_sy - bh_s * 0.5))), scaled_br)

            # 1c. Empty Day 1 launch mode: pulsing golden beacon marker right at cave entrance!
            if is_empty_launch and x0 - 160 <= CAVE_X <= x1 + 160 and y0 - 160 <= CAVE_Y + 92 <= y1 + 160:
                msx, msy = to_screen(CAVE_X, CAVE_Y + 92.0)
                pulse = 0.5 + 0.5 * math.sin(t_s * 4.4)
                ring_a = (t_s * 0.75) % 1.0
                _draw_radial_glow(draw, msx, msy, (64.0 + 16.0 * pulse) * zoom, GOLD_HIGHLIGHT, 134)
                rx_e = (22.0 + ring_a * 48.0) * zoom
                ry_e = rx_e * 0.50
                draw.ellipse((msx - rx_e, msy - ry_e, msx + rx_e, msy + ry_e), outline=(*GOLD_HIGHLIGHT, int(235 * (1.0 - ring_a))), width=max(3, int(3.8 * zoom)))
                rx_i = (18.0 + 3.0 * pulse) * zoom
                ry_i = rx_i * 0.50
                draw.ellipse((msx - rx_i, msy - ry_i, msx + rx_i, msy + ry_i), fill=(255, 213, 79, 86), outline=(*GOLD_HIGHLIGHT, 250), width=max(2, int(3.0 * zoom)))
                # Bobbing golden downward chevron arrow right above spot
                ay = msy - (28.0 + 9.0 * pulse) * zoom
                aw = 13.0 * zoom
                draw.polygon([(msx, ay + 14 * zoom), (msx - aw, ay - 6 * zoom), (msx, ay), (msx + aw, ay - 6 * zoom)], fill=GOLD_HIGHLIGHT, outline=_CHIBI_OUTLINE, width=2)

            # 2. Frostpunk glowing orange central Heat Generator core pulse.
            if season_name == "Frostpunk Ice Age" and x0 - 160 <= CAVE_X <= x1 + 160 and y0 - 160 <= CAVE_Y <= y1 + 160:
                gx, gy = to_screen(CAVE_X, CAVE_Y - 12.0)
                flk_g = 1.0 + 0.14 * math.sin(t_s * 7.5)
                _draw_radial_glow(draw, gx, gy, 118.0 * zoom * flk_g, (255, 132, 34), 108 if has_fire else 76)

            # 2b. Pulsing radial glow on central campfire / beacon + warm cave bounce light + rising embers & smoke!
            if has_fire and x0 - 150 <= PLAZA_X <= x1 + 150 and y0 - 150 <= PLAZA_Y <= y1 + 150:
                px, py = to_screen(PLAZA_X, PLAZA_Y)
                flk = 1.0 + 0.16 * math.sin(t_s * 11.5) + 0.06 * math.sin(t_s * 23.0)
                g_rgb = (92, 238, 255) if c_era == "Space Age" else (255, 152, 42)
                glow_r = (112.0 if not has_huts else 78.0) * zoom * flk
                _draw_radial_glow(draw, px, py, glow_r, g_rgb, 148 if not has_huts else 122)
                if c_era == "Stone Age":
                    # Warm flickering firelight bouncing up onto the cave archway on Days 2-3
                    if not has_huts:
                        cx_gl, cy_gl = to_screen(CAVE_X, CAVE_Y + 18.0)
                        _draw_radial_glow(draw, cx_gl, cy_gl, 94.0 * zoom * flk, (255, 146, 48), 54)
                    # Soft curling campfire smoke puffs drifting upward
                    for sm_i in range(5):
                        sm_u = (t_s * 0.38 + sm_i * 0.20) % 1.0
                        sm_x = px + math.sin(t_s * 1.9 + sm_i * 1.7 + sm_u * 4.0) * (10.0 + sm_u * 14.0) * zoom + sm_u * 12.0 * zoom
                        sm_y = py - (18.0 + sm_u * 68.0) * zoom
                        sm_r = (5.0 + sm_u * 10.5) * zoom
                        sm_a = int(52 * (1.0 - sm_u) * min(1.0, sm_u * 4.0))
                        draw.ellipse((sm_x - sm_r, sm_y - sm_r * 0.78, sm_x + sm_r, sm_y + sm_r * 0.78), fill=(228, 222, 214, sm_a))
                    # Layered flickering campfire flames (outer crimson-orange, mid amber, bright cream-gold core)
                    fh = (30.0 if day == 2 else 23.0) * zoom * flk
                    fw = (16.0 if day == 2 else 13.0) * zoom
                    sway_f = 2.6 * math.sin(t_s * 16.5) * zoom
                    draw.polygon([(px - fw, py + 5 * zoom), (px - fw * 0.5 + sway_f * 0.5, py - fh * 0.74), (px + sway_f, py - fh), (px + fw * 0.55, py - fh * 0.68), (px + fw, py + 5 * zoom)], fill=(255, 96, 22, 238))
                    draw.polygon([(px - fw * 0.72, py + 4 * zoom), (px + sway_f * 0.8, py - fh * 0.84), (px + fw * 0.72, py + 4 * zoom)], fill=(255, 166, 36, 244))
                    draw.polygon([(px - fw * 0.40, py + 3 * zoom), (px + sway_f * 0.4, py - fh * 0.54), (px + fw * 0.40, py + 3 * zoom)], fill=(255, 244, 152, 250))
                    # 12 rising glowing ember sparks floating gently upward
                    for em_i in range(12):
                        em_u = (t_s * (0.55 + (em_i % 3) * 0.14) + em_i * 0.083) % 1.0
                        em_x = px + math.sin(em_u * 7.5 + em_i * 2.1) * (8.0 + (em_i % 4) * 5.0) * zoom + (em_i - 5.5) * 1.4 * zoom
                        em_y = py - (6.0 + em_u * (74.0 if day == 2 else 54.0)) * zoom
                        em_r = max(1.2, (2.4 * (1.0 - em_u * 0.65)) * zoom)
                        em_a = int(240 * (1.0 - em_u) ** 0.8)
                        em_col = (255, 232, 112, em_a) if em_i % 2 == 0 else (255, 138, 38, em_a)
                        draw.ellipse((em_x - em_r, em_y - em_r, em_x + em_r, em_y + em_r), fill=em_col)
                else:
                    r_in = 12.0 * zoom * flk
                    draw.ellipse((px - r_in, py - r_in, px + r_in, py + r_in), fill=(224, 252, 255, 238) if c_era == "Space Age" else (255, 234, 124, 238))

            for tidx, (tx_w, ty_w, tr_base) in enumerate(torch_spots):
                if x0 - 60 <= tx_w <= x1 + 60 and y0 - 60 <= ty_w <= y1 + 60:
                    sx, sy = to_screen(tx_w, ty_w)
                    flk = 1.0 + 0.15 * math.sin(t_s * 10.2 + tidx * 1.9)
                    _draw_radial_glow(draw, sx, sy, tr_base * zoom * flk, (92, 238, 255) if c_era == "Space Age" else (255, 168, 52), 95)
                    cr = 4.2 * zoom * flk
                    draw.ellipse((sx - cr, sy - cr, sx + cr, sy + cr), fill=(255, 236, 136, 235))

            # 3. Animated watering hole / fountain ripples & Medieval+ windmill sails.
            for fx, fy in water_pools:
                if x0 - 80 <= fx <= x1 + 80 and y0 - 80 <= fy <= y1 + 80:
                    sx, sy = to_screen(fx, fy - 2)
                    cyc = (t_s * 0.85) % 1.0
                    rr = (10 + cyc * 30) * zoom
                    draw.ellipse((sx - rr, sy - rr * 0.56, sx + rr, sy + rr * 0.56), outline=(218, 250, 255, int(175 * (1.0 - cyc))), width=max(2, int(2.5 * zoom)))

            for wmx, wmy in windmills:
                if x0 - 120 <= wmx <= x1 + 120 and y0 - 120 <= wmy <= y1 + 120:
                    sx, sy = to_screen(wmx, wmy)
                    blen = 36.0 * zoom
                    for k in range(4):
                        ang = t_s * 1.9 + k * (math.pi * 0.5)
                        draw.line((sx, sy, sx + blen * math.cos(ang), sy + blen * math.sin(ang)), fill=(252, 244, 224, 240), width=max(3, int(5 * zoom)))
                    draw.ellipse((sx - 5 * zoom, sy - 5 * zoom, sx + 5 * zoom, sy + 5 * zoom), fill=(116, 62, 34))

            # 4b. Day 49 Space Age Finale rocket launch!
            if is_finale:
                r_wx, r_wy = PLAZA_X + 185.0, PLAZA_Y - 115.0
                if x0 - 180 <= r_wx <= x1 + 180:
                    rsx, rsy = to_screen(r_wx, r_wy)
                    _draw_finale_rocket(draw, rsx, rsy, zoom, t_s)

            # 5. Unified 2.5D Y-sorted pass: dynamic buildings + foreground occluding houses/trees + citizens + wildlife + tamed dog!
            wp_idx = next((i for i, item in enumerate(waypoints) if item is wp), 0)
            active_frozen_ids = beat_frozen_ids[wp_idx] if wp_idx < len(beat_frozen_ids) else set()
            dt_frame = 1.0 / float(FPS)
            draw_entities: list[tuple[float, str, Any]] = []
            mover_positions: list[tuple[float, float]] = []
            leader_dog_pose: tuple[float, float, int, bool] | None = None

            # Include dynamic popping/upgrading buildings right inside the Y-sorted queue so people walk BEHIND/IN FRONT properly.
            for db in dynamic_buildings:
                bx, by = db["x"], db["y"]
                if x0 - 160 <= bx <= x1 + 160 and y0 - 180 <= by <= y1 + 160:
                    draw_entities.append((by, "dyn_building", db))

            for w in walkers:
                cid = w["id"]
                is_frozen = cid in active_frozen_ids
                if not is_frozen:
                    w["eff_t"] += dt_frame
                u, du_dt, cycle_moving = _eval_walker_cycle(
                    w["eff_t"], w["speed"], w["phase"], w["cycle_offset_s"],
                )
                is_moving = (not is_frozen) and cycle_moving
                wx, wy, path_dx = _sample_polyline_path(w["path"], u)
                if is_moving:
                    dx_step = path_dx * du_dt
                    if abs(dx_step) > 1e-4:
                        w["facing"] = 1 if dx_step >= 0.0 else -1
                facing = w["facing"]
                if has_dog_tamed and w["rank"] == 1:
                    raw_dx, raw_dy = wx - facing * 24.0, wy + 6.0
                    d_wx, d_wy = _push_point_clear(
                        raw_dx, raw_dy, solid_obstacles, 12.0, 8.0, season_name, has_bridge=has_huts,
                    )
                    leader_dog_pose = (d_wx, d_wy, facing, is_moving)
                if not (x0 - 55 <= wx <= x1 + 55 and y0 - 55 <= wy <= y1 + 55):
                    continue
                mover_positions.append((wx, wy))
                draw_entities.append((wy, "walker", (w, wx, wy, facing, is_moving)))

            if leader_dog_pose is not None:
                d_wx, d_wy, d_facing, d_moving = leader_dog_pose
                if x0 - 60 <= d_wx <= x1 + 60 and y0 - 60 <= d_wy <= y1 + 60:
                    mover_positions.append((d_wx, d_wy))
                    draw_entities.append((d_wy, "tamed_dog", (d_wx, d_wy, d_facing, d_moving)))

            for animal in wildlife_actors:
                a_wx, a_wy, a_facing, a_moving, a_grazing = _eval_wildlife_pose(animal, t_s)
                if x0 - 90 <= a_wx <= x1 + 90 and y0 - 90 <= a_wy <= y1 + 90:
                    mover_positions.append((a_wx, a_wy))
                    draw_entities.append((a_wy, "wildlife", (animal, a_wx, a_wy, a_facing, a_moving, a_grazing)))

            # True 2.5D foreground occlusion: re-draw any baked tree or baked building strictly SOUTH of a nearby mover!
            if mover_positions:
                if placed_trees:
                    for t_info in placed_trees:
                        tx_t, ty_t, tsc_t, tvar_t = t_info
                        if not (x0 - 60 <= tx_t <= x1 + 60 and y0 - 80 <= ty_t <= y1 + 80):
                            continue
                        if any(0.0 < (ty_t - ey) < 58.0 * tsc_t and abs(tx_t - ex) < 38.0 * tsc_t for ex, ey in mover_positions):
                            draw_entities.append((ty_t, "fg_tree", t_info))
                if has_huts and baked_buildings_index:
                    for b_info in baked_buildings_index:
                        bx_i, by_i, blvl_i, bst_i = b_info
                        if not (x0 - 90 <= bx_i <= x1 + 90 and y0 - 110 <= by_i <= y1 + 90):
                            continue
                        if any(0.0 < (by_i - ey) < 76.0 and abs(bx_i - ex) < 54.0 for ex, ey in mover_positions):
                            draw_entities.append((by_i, "fg_building", b_info))

            draw_entities.sort(key=lambda item: item[0])

            tag_candidates: list[tuple[float, float, float, str, str, bool, int]] = []
            bubble_candidates: list[tuple[float, float, float, str, float, float]] = []
            in_spawn_glint = (t_spawn_beat - 0.35) <= t_s <= (t_spawn_beat + 4.4)
            active_beat = str(wp.get("beat") or "")

            for _, ent_kind, payload in draw_entities:
                if ent_kind == "dyn_building":
                    db = payload
                    bx, by = db["x"], db["y"]
                    sx, sy = to_screen(bx, by)
                    draw_lvl = db["to_lvl"]
                    b_scale = 1.0
                    burst_u = -1.0
                    if db["is_up"]:
                        if t_s < db["up_t"]:
                            draw_lvl = db["from_lvl"]
                            if db["is_new"] and db["spawn_t"] <= t_s <= db["spawn_t"] + 0.40:
                                b_scale = pop_in_scale(t_s - db["spawn_t"], 0.40)
                            if db["is_new"] and db["spawn_t"] <= t_s <= db["spawn_t"] + 1.05:
                                burst_u = (t_s - db["spawn_t"]) / 1.05
                        else:
                            draw_lvl = db["to_lvl"]
                            dt_u = t_s - db["up_t"]
                            if dt_u <= 0.40:
                                b_scale = pop_in_scale(dt_u, 0.40)
                            if dt_u <= 1.25:
                                burst_u = dt_u / 1.25
                    elif db["is_new"]:
                        dt_s = t_s - db["spawn_t"]
                        if 0.0 <= dt_s <= 0.40:
                            b_scale = pop_in_scale(dt_s, 0.40)
                        if 0.0 <= dt_s <= 1.10:
                            burst_u = dt_s / 1.10

                    if burst_u >= 0.0:
                        ring_rx = (28.0 + burst_u * 66.0) * zoom
                        ring_ry = ring_rx * 0.58
                        ra = int(245 * (1.0 - burst_u))
                        draw.ellipse((sx - ring_rx, sy - ring_ry, sx + ring_rx, sy + ring_ry), outline=(*GOLD_HIGHLIGHT, ra), width=max(3, int(4.5 * zoom)))
                        inner_rx = ring_rx * 0.68
                        inner_ry = ring_ry * 0.68
                        draw.ellipse((sx - inner_rx, sy - inner_ry, sx + inner_rx, sy + inner_ry), outline=(255, 248, 198, int(ra * 0.7)), width=max(2, int(2.5 * zoom)))

                    sp_key = (1, "ruined") if db["status"] == "ruined" else (draw_lvl, "active")
                    sp = sprite_cache[sp_key]
                    eff_scale = zoom * b_scale
                    sw = max(8, int(round(SPRITE_W * eff_scale)))
                    sh = max(8, int(round(SPRITE_H * eff_scale)))
                    scaled_sp = sp.resize((sw, sh), Image.Resampling.BILINEAR)
                    paste_x = int(round(sx - SPRITE_AX * eff_scale))
                    paste_y = int(round(sy - SPRITE_AY * eff_scale))
                    frame.paste(scaled_sp, (paste_x, paste_y), scaled_sp)

                    if 0.0 <= burst_u <= 0.95:
                        pa = int(250 * (1.0 - burst_u))
                        for k, ang in enumerate(burst_angles):
                            dist_p = (18.0 + burst_u * (68.0 + (k % 2) * 18.0)) * zoom
                            px_p = sx + math.cos(ang) * dist_p
                            py_p = sy - 26.0 * zoom + math.sin(ang) * dist_p * 0.62 - burst_u * 38.0 * zoom
                            pr = max(2.5, (6.0 * (1.0 - burst_u * 0.7)) * zoom)
                            pcol = GOLD_HIGHLIGHT if k % 2 == 0 else (255, 250, 214)
                            draw.ellipse((px_p - pr, py_p - pr, px_p + pr, py_p + pr), fill=(*pcol, pa))

                    if db["is_up"] and t_s >= db["up_t"] + 0.12 and zoom > 1.35:
                        bob = math.sin(t_s * 4.2 + db["id"]) * 4.0
                        by_l = sy - (58 + draw_lvl * 18) * zoom + bob
                        draw.text((sx, by_l), f"LVL {draw_lvl} ▲", fill=GOLD_HIGHLIGHT, font=fonts["pop"], anchor="mm", stroke_width=4, stroke_fill=(18, 14, 10))
                    continue

                if ent_kind == "fg_building":
                    bx_i, by_i, blvl_i, bst_i = payload
                    bsx, bsy = to_screen(bx_i, by_i)
                    sp_key = (1, "ruined") if bst_i == "ruined" else (blvl_i, "active")
                    sp = sprite_cache.get(sp_key)
                    if sp is not None:
                        sw = max(8, int(round(SPRITE_W * zoom)))
                        sh = max(8, int(round(SPRITE_H * zoom)))
                        scaled_sp = sp.resize((sw, sh), Image.Resampling.BILINEAR)
                        frame.paste(scaled_sp, (int(round(bsx - SPRITE_AX * zoom)), int(round(bsy - SPRITE_AY * zoom))), scaled_sp)
                    continue

                if ent_kind == "fg_tree":
                    tx_t, ty_t, tsc_t, tvar_t = payload
                    tsx, tsy = to_screen(tx_t, ty_t)
                    _draw_tree(draw, tsx, tsy, tsc_t * zoom, pal, tvar_t, is_frosted=is_ice_age_active)
                    continue

                if ent_kind == "wildlife":
                    animal, a_wx, a_wy, a_facing, a_moving, a_grazing = payload
                    asx, asy = to_screen(a_wx, a_wy)
                    sp_kind = animal["species"]
                    if sp_kind == "mammoth":
                        _draw_chibi_mammoth(
                            draw, asx, asy, zoom, a_facing, t_s, animal["seed"],
                            is_moving=a_moving, is_grazing=a_grazing, is_frosted=is_ice_age_active,
                        )
                    elif sp_kind == "deer":
                        _draw_chibi_deer(
                            draw, asx, asy, zoom, a_facing, t_s, animal["seed"],
                            is_moving=a_moving, is_grazing=a_grazing, has_antlers=bool(animal.get("antlers")),
                        )
                    elif sp_kind == "wolf":
                        _draw_chibi_wolf(
                            draw, asx, asy, zoom, a_facing, t_s, animal["seed"],
                            is_moving=a_moving,
                        )
                    elif sp_kind == "sheep":
                        _draw_chibi_sheep(
                            draw, asx, asy, zoom, a_facing, t_s, animal["seed"],
                            is_moving=a_moving, is_grazing=a_grazing,
                        )
                    elif sp_kind == "ox":
                        _draw_chibi_ox(
                            draw, asx, asy, zoom, a_facing, t_s, animal["seed"],
                            is_moving=a_moving, is_grazing=a_grazing,
                        )
                    continue

                if ent_kind == "tamed_dog":
                    d_wx, d_wy, d_facing, d_moving = payload
                    dsx, dsy = to_screen(d_wx, d_wy)
                    _draw_chibi_tamed_dog(draw, dsx, dsy, zoom, d_facing, t_s, is_moving=d_moving)
                    continue

                w, wx, wy, facing, is_moving = payload
                sx, sy = to_screen(wx, wy)
                cid = w["id"]
                active_spotlight = wp.get("spotlight") if isinstance(wp.get("spotlight"), dict) else None
                spot_cid = (
                    int(active_spotlight["citizen_id"])
                    if (active_spotlight is not None and active_spotlight.get("citizen_id") is not None)
                    else active_focus_id
                )
                is_active_spotlight = (
                    spot_cid >= 0
                    and cid == spot_cid
                    and (active_spotlight is not None or active_beat in ("hook", "spawn", "upgrade", "great_work"))
                )
                is_spot = is_active_spotlight or (cid == active_focus_id) or (w["rank"] == 1) or (cid == gw_id) or (cid in active_frozen_ids)
                if is_active_spotlight:
                    b_start = float(wp.get("t_start", 0.0))
                    b_end = float(wp.get("t_end", b_start + 4.0))
                    pop_mult = spotlight_pop_scale(t_s - b_start, max(0.01, b_end - b_start))
                    steady_mult = 1.28
                else:
                    pop_mult = 1.0
                    steady_mult = 1.0
                show_glint = w["is_new"] and in_spawn_glint
                # Returns a STEADY, non-bouncing Y-anchor above the ground base position `sy`.
                steady_top_y = _draw_chibi_citizen(
                    draw, sx, sy, zoom, w, era, fidx, t_s, facing,
                    is_spotlighted=is_spot,
                    show_new_glint=show_glint,
                    has_clothes=has_clothes,
                    has_props=has_props,
                    has_fire=has_fire,
                    is_moving=(False if is_active_spotlight else is_moving),
                    scale_mult=pop_mult,
                    is_waving=is_active_spotlight,
                    show_spotlight_ring=is_active_spotlight,
                    steady_scale_mult=steady_mult,
                )

                if 365 < sy < 1235 and 55 < sx < OUT_W - 55:
                    dist_center = math.hypot(sx - OUT_W * 0.5, sy - OUT_H * 0.44)
                    is_vip = is_active_spotlight or (cid == active_focus_id) or (cid in active_frozen_ids) or (cid in spot_ids) or (w["rank"] > 0) or w["hero"]
                    if is_vip or (zoom >= 1.25 and dist_center < 440):
                        if is_active_spotlight or cid == active_focus_id:
                            prio = -1000.0
                        elif cid in active_frozen_ids:
                            prio = -650.0 + dist_center * 0.1
                        else:
                            prio = dist_center - (260.0 if is_vip else 0.0)
                        lbl = f"#{cid} {w['name']}" if day <= 1 else f"#{cid} {w['name']} • Gen {w['gen']}"
                        tag_candidates.append((prio, sx, steady_top_y - 6.0, lbl, w["og_badge"], is_vip, cid))

                    # Deterministic staggered 1-second (30-frame) comic micro speech bubbles (1.3x scale!).
                    cycle_len = 135  # 4.5s per citizen slot, staggered cleanly
                    slot_frame = (fidx + cid * 37) % cycle_len
                    if slot_frame < 30 and 410 < steady_top_y < 1205:
                        if slot_frame < 4:
                            b_pop = pop_in_scale(slot_frame / 4.0 * 0.40, 0.40)
                        elif slot_frame >= 27:
                            b_pop = max(0.35, (30 - slot_frame) / 3.0)
                        else:
                            b_pop = 1.0
                        if active_beat == "great_work" and (cid == gw_id or w["rank"] == 1):
                            b_icon = "flame" if has_fire else "crown"
                        elif w["rank"] == 1 or w["hero"]:
                            b_icon = "crown" if (not has_fire or (fidx // 90) % 2 == 0) else "flame"
                        elif w["is_up"] or w["gold"] >= 30:
                            b_icon = "coin" if (active_beat == "upgrade" or cid % 2 == 0) else "hammer"
                        elif w["job"] == "Builder":
                            b_icon = "hammer"
                        elif (w["job"] == "Scholar" or cid == gw_id) and has_fire:
                            b_icon = "flame"
                        else:
                            b_icon = ("coin", "hammer", "flame" if has_fire else "coin", "crown")[cid % 4]
                        b_prio = dist_center - (220.0 if is_vip else 0.0)
                        bubble_candidates.append((b_prio, sx, steady_top_y, b_icon, b_pop, zoom))

            # 5b. Subtle cool twilight lighting on Day 1 before fire is discovered (keeps cave mood mysterious!).
            if not has_fire and season_name == "Earth":
                draw.rectangle((0, 0, OUT_W, OUT_H), fill=(14, 24, 52, 68))

            # Evaluate mini RPG Shoutout Card visibility (delays past t > 1.65s on Beat 1 if Day 1 PiP is active).
            wp_spotlight = wp.get("spotlight") if isinstance(wp.get("spotlight"), dict) else None
            card_walker: dict[str, Any] | None = None
            card_visible, card_alpha, card_slide_u = False, 0.0, 0.0
            if wp_spotlight is not None and wp_spotlight.get("citizen_id") is not None:
                cand_w = walkers_by_id.get(int(wp_spotlight["citizen_id"]))
                if cand_w is not None:
                    card_visible, card_alpha, card_slide_u = compute_shoutout_card_state(
                        t_s,
                        float(wp.get("t_start", 0.0)),
                        float(wp.get("t_end", total_dur)),
                        is_first_beat=(wp_idx == 0),
                        has_day1_pip=(day1_pip_img is not None),
                    )
                    if card_visible and card_alpha > 0.01:
                        card_walker = cand_w

            # 6. Unified dynamic screen-space labels (textbbox + 14px padding) with STRICT collision avoidance!
            placed_boxes: list[tuple[float, float, float, float]] = []
            # Reserve upper-left zone while the 1.5s 240x240 `DAY 1` flashback PiP is visible on Day 4+.
            if day1_pip_img is not None and 0.0 <= t_s <= 1.50:
                placed_boxes.append((34.0, 352.0, 298.0, 616.0))
            # Reserve upper-left zone while the mini RPG Shoutout Card is visible so labels/bubbles never clip behind it.
            if card_walker is not None:
                placed_boxes.append((
                    float(SHOUTOUT_CARD_X - 8),
                    float(SHOUTOUT_CARD_Y - 8),
                    float(SHOUTOUT_CARD_X + SHOUTOUT_CARD_W + 10),
                    float(SHOUTOUT_CARD_Y + SHOUTOUT_CARD_H + 10),
                ))

            for prio, sx, sy_top, lbl, og_badge, is_vip, cid in tag_candidates:
                if cid == active_focus_id:
                    _draw_pill_label(
                        draw, sx, sy_top, lbl, fonts["tag"],
                        fill_bg=(16, 20, 28, 228), border_col=(*GOLD_HIGHLIGHT, 245),
                        text_col=(255, 248, 220), placed_boxes=placed_boxes, pad_x=14.0, pad_y=6.0,
                        badge_text=og_badge, badge_col=GOLD_HIGHLIGHT,
                    )

            # Prioritize the permanent `THE ORIGINAL CAVE` monument plaque (Day 7+) / bare cave label (Days 1-6)
            # BEFORE all other monuments so it is ALWAYS visible and never suppressed by collision avoidance.
            if not has_orig_cave_monument and x0 - 40 <= CAVE_X <= x1 + 40 and y0 - 40 <= CAVE_Y <= y1 + 40:
                csx, csy = to_screen(CAVE_X, CAVE_Y - 114.0)
                if 366 < csy < 1180:
                    _draw_pill_label(
                        draw, csx, csy, _cave_starter_label(season_name), fonts["mon_label"],
                        fill_bg=(24, 20, 16, 212), border_col=(*pal["accent"], 220),
                        text_col=(255, 240, 186), placed_boxes=placed_boxes, pad_x=14.0, pad_y=5.0,
                    )
            if is_empty_launch and x0 - 120 <= CAVE_X <= x1 + 120 and y0 - 120 <= CAVE_Y + 92 <= y1 + 120:
                msx, msy = to_screen(CAVE_X, CAVE_Y + 92.0)
                if 366 < msy < 1180:
                    _draw_pill_label(
                        draw, msx, msy + 56.0,
                        "CITIZEN #1 SPOT OPEN", fonts["tag"],
                        fill_bg=(28, 22, 10, 238), border_col=(*GOLD_HIGHLIGHT, 255),
                        text_col=GOLD_HIGHLIGHT, placed_boxes=placed_boxes, pad_x=16.0, pad_y=7.0,
                        badge_text="[OG]", badge_col=(255, 250, 228),
                    )

            ordered_monuments = sorted(monuments, key=lambda item: 0 if str(item.get("kind")) == "original_cave" else 1)
            for m in ordered_monuments:
                mx, my = _resolve_monument_pos(m)
                is_cave_mon = str(m.get("kind")) == "original_cave"
                if x0 - 40 <= mx <= x1 + 40 and y0 - 40 <= my <= y1 + 40:
                    y_off = -118.0 if is_cave_mon else 46.0
                    sx, sy = to_screen(mx, my + y_off)
                    if 360 < sy < 1235:
                        _draw_pill_label(
                            draw, sx, sy + (0.0 if is_cave_mon else 28.0), str(m.get("name") or "").upper(), fonts["mon_label"],
                            fill_bg=(26, 20, 14, 232) if is_cave_mon else (26, 20, 14, 220),
                            border_col=(*GOLD_HIGHLIGHT, 250) if is_cave_mon else (*pal["accent"], 235),
                            text_col=GOLD_HIGHLIGHT if is_cave_mon else (255, 238, 178),
                            placed_boxes=placed_boxes, pad_x=14.0, pad_y=5.0,
                        )

            for d in districts:
                dx_w, dy_w = float(d["x"]), float(d["y"])
                if x0 - 50 <= dx_w <= x1 + 50 and y0 - 50 <= dy_w <= y1 + 50:
                    sx, sy = to_screen(dx_w, dy_w + 88.0)
                    if 360 < sy < 1235:
                        _draw_pill_label(
                            draw, sx, sy + 28.0, str(d.get("name") or d.get("tag") or "").upper(), fonts["mon_label"],
                            fill_bg=(18, 34, 22, 218), border_col=(118, 234, 148, 235),
                            text_col=(224, 255, 228), placed_boxes=placed_boxes, pad_x=14.0, pad_y=5.0,
                        )

            # Cap floating citizen nameplates to top 4 spotlighted/nearest on Day 4+ (max 5 on Days 1-3) for crispness.
            max_floating_tags = 4 if has_huts else 5
            tag_candidates.sort(key=lambda item: item[0])
            drawn_citizens = 1 if active_focus_id >= 0 and any(c[6] == active_focus_id for c in tag_candidates) else 0
            for _, sx, sy_top, lbl, og_badge, is_vip, cid in tag_candidates:
                if cid == active_focus_id or drawn_citizens >= max_floating_tags:
                    continue
                ok = _draw_pill_label(
                    draw, sx, sy_top, lbl, fonts["tag"],
                    fill_bg=(14, 18, 24, 208),
                    border_col=(*GOLD_HIGHLIGHT, 235) if is_vip else (225, 232, 240, 165),
                    text_col=(255, 248, 224) if is_vip else (240, 244, 248),
                    placed_boxes=placed_boxes, pad_x=14.0, pad_y=5.0,
                    badge_text=og_badge, badge_col=GOLD_HIGHLIGHT,
                )
                if ok:
                    drawn_citizens += 1

            # 6a. Stationary plot/building labels (Day 4+ once huts unlock, e.g. `#42 Priya`) directly below owned homes.
            if has_huts and building_label_plots:
                plot_candidates: list[tuple[float, float, float, str, bool]] = []
                for cid_b, cname_b, bx_w, by_w, is_vip_b in building_label_plots:
                    if not (x0 + 40 <= bx_w <= x1 - 40 and y0 + 50 <= by_w <= y1 - 50):
                        continue
                    bsx, bsy = to_screen(bx_w, by_w + 32.0)
                    if not (395 < bsy < 1228 and 64 < bsx < OUT_W - 64):
                        continue
                    dc_b = math.hypot(bsx - OUT_W * 0.5, bsy - OUT_H * 0.46)
                    if cid_b == active_focus_id:
                        p_b = -500.0
                    elif is_vip_b:
                        p_b = dc_b - 220.0
                    else:
                        p_b = dc_b
                    plot_candidates.append((p_b, bsx, bsy + 22.0, f"#{cid_b} {cname_b}", is_vip_b or cid_b == active_focus_id))
                plot_candidates.sort(key=lambda item: item[0])
                max_plot_labels = 8 if zoom >= 1.28 else 4
                drawn_plots = 0
                for _, bsx, bsy_bot, plbl, pv_vip in plot_candidates:
                    if drawn_plots >= max_plot_labels:
                        break
                    ok_pl = _draw_pill_label(
                        draw, bsx, bsy_bot, plbl, fonts["plot_label"],
                        fill_bg=(22, 18, 14, 192),
                        border_col=(*GOLD_HIGHLIGHT, 215) if pv_vip else (208, 190, 148, 165),
                        text_col=(255, 246, 216) if pv_vip else (244, 238, 224),
                        placed_boxes=placed_boxes, pad_x=10.0, pad_y=3.0,
                    )
                    if ok_pl:
                        drawn_plots += 1

            # 6b. Comic micro speech bubbles (1.3x scale, max 2 visible at once; zero overlap with labels/PiP).
            bubble_candidates.sort(key=lambda item: item[0])
            bubbles_drawn = 0
            for _, bsx, btop_y, b_icon, b_pop, bzoom in bubble_candidates:
                if bubbles_drawn >= 2:
                    break
                if _draw_micro_speech_bubble(draw, bsx, btop_y, b_icon, b_pop, bzoom, placed_boxes):
                    bubbles_drawn += 1

            # 7. Weather, crisis, Ice Age frost/snow & empty-cave launch overlays.
            if is_ice_age_active:
                # Cool icy-blue/cyan color grade (~22% alpha on Earth Days 6-7) + 56 falling snow particles ALL episode!
                base_tint_a = 56 if season_name != "Frostpunk Ice Age" else 34
                if has_disaster and t_s < 6.5:
                    gust_fade = _clamp(1.0 - max(0.0, t_s - 4.0) / 2.5, 0.0, 1.0)
                    tint_a = min(72, int(base_tint_a + 18 * gust_fade))
                else:
                    gust_fade = 0.0
                    tint_a = base_tint_a
                draw.rectangle((0, 0, OUT_W, OUT_H), fill=(116, 184, 236, tint_a))
                if gust_fade > 0.01:
                    streak_col = (228, 248, 255, int(158 * gust_fade))
                    for s_i in range(28):
                        sx_l = ((s_i * 197 + int(t_s * 760)) % (OUT_W + 240)) - 120
                        sy_l = ((s_i * 263 + int(t_s * 1080)) % (OUT_H + 240)) - 120
                        draw.line((sx_l, sy_l, sx_l - 34, sy_l + 60), fill=streak_col, width=2)
                for s_i in range(ICE_SNOW_PARTICLE_COUNT):
                    drift_vx = 92.0 + (s_i % 5) * 24.0
                    fall_vy = 148.0 + (s_i % 6) * 28.0
                    sway_x = math.sin(t_s * (1.8 + (s_i % 4) * 0.45) + s_i * 1.13) * (14.0 + (s_i % 3) * 6.0)
                    sx_f = ((s_i * 193 + t_s * drift_vx + sway_x) % (OUT_W + 48)) - 24.0
                    sy_f = ((s_i * 229 + t_s * fall_vy) % (OUT_H + 48)) - 24.0
                    fr = 2.4 + (s_i % 4) * 1.25
                    halo_r = fr * 1.85
                    draw.ellipse((sx_f - halo_r, sy_f - halo_r, sx_f + halo_r, sy_f + halo_r), fill=(208, 238, 255, 86))
                    draw.ellipse((sx_f - fr, sy_f - fr, sx_f + fr, sy_f + fr), fill=(250, 253, 255, 224 if s_i % 2 == 0 else 192))
            elif has_disaster and t_s < 6.5:
                fade = _clamp(1.0 - max(0.0, t_s - 4.0) / 2.5, 0.0, 1.0)
                dl = disaster_name.lower()
                is_wet = "storm" in dl or "flood" in dl
                if is_plague or "plague" in dl:
                    tint = (84, 128, 62, int(44 * fade))
                    streak_col = (188, 232, 134, int(145 * fade))
                elif is_wet:
                    tint = (116, 188, 248, int(48 * fade))
                    streak_col = (224, 246, 255, int(172 * fade))
                else:
                    tint = (255, 86, 42, int(48 * fade))
                    streak_col = (255, 196, 86, int(175 * fade))
                draw.rectangle((0, 0, OUT_W, OUT_H), fill=tint)
                for s_i in range(38):
                    sx_l = ((s_i * 197 + int(t_s * 980)) % (OUT_W + 240)) - 120
                    sy_l = ((s_i * 263 + int(t_s * 1450)) % (OUT_H + 240)) - 120
                    draw.line((sx_l, sy_l, sx_l - 38, sy_l + 68), fill=streak_col, width=3)
            elif is_flood_warning:
                draw.rectangle((0, 0, OUT_W, OUT_H), fill=(32, 92, 146, 30))
                for s_i in range(34):
                    sx_r = ((s_i * 191 + int(t_s * 420)) % (OUT_W + 120)) - 60
                    sy_r = ((s_i * 251 + int(t_s * 1120)) % (OUT_H + 120)) - 60
                    draw.line((sx_r, sy_r, sx_r - 16, sy_r + 38), fill=(196, 234, 255, 135), width=2)
            elif is_empty_launch:
                # Subtle cool moonlight mist bands, drifting wind wisps & glowing twilight fireflies!
                draw.polygon([(0, 0), (540, 0), (260, 1280), (0, 960)], fill=(142, 184, 242, 14))
                draw.polygon([(260, 0), (760, 0), (490, 1360), (90, 1180)], fill=(156, 198, 250, 10))
                for d_i in range(28):
                    dx_p = ((d_i * 173 + t_s * (46.0 + (d_i % 4) * 18.0)) % (OUT_W + 80)) - 40
                    dy_p = ((d_i * 227 + math.sin(t_s * 1.3 + d_i) * 28.0 + t_s * 12.0) % (OUT_H - 360)) + 260
                    pulse_f = 0.5 + 0.5 * math.sin(t_s * 2.6 + d_i * 1.9)
                    if d_i % 3 == 0:
                        # Warm pale-gold firefly with soft halo
                        hr = 7.5 + 3.5 * pulse_f
                        draw.ellipse((dx_p - hr, dy_p - hr, dx_p + hr, dy_p + hr), fill=(255, 232, 138, int(36 * pulse_f)))
                        draw.ellipse((dx_p - 2.3, dy_p - 2.3, dx_p + 2.3, dy_p + 2.3), fill=(255, 248, 196, int(130 + 115 * pulse_f)))
                    else:
                        dr = 1.9 + (d_i % 3) * 1.0
                        da = int(56 + 46 * pulse_f)
                        draw.ellipse((dx_p - dr, dy_p - dr, dx_p + dr, dy_p + dr), fill=(214, 228, 248, da))
                for w_i in range(6):
                    wx_s = ((w_i * 317 + t_s * (155.0 + w_i * 16.0)) % (OUT_W + 320)) - 160
                    wy_s = 440.0 + w_i * 145.0 + math.sin(t_s * 1.5 + w_i) * 20.0
                    draw.line((wx_s, wy_s, wx_s + 125.0, wy_s - 10.0), fill=(208, 226, 248, 44), width=2)
            elif has_fire and season_name in ("Earth", "Ocean World", "Sky Islands"):
                # Subtle warm golden-hour diagonal sunbeams + soft gliding valley birds for cinematic depth!
                beam_shift = math.sin(t_s * 0.25) * 18.0
                draw.polygon([(0, 0), (420 + beam_shift, 0), (140 + beam_shift, 1220), (0, 880)], fill=(255, 240, 192, 15))
                draw.polygon([(260 + beam_shift, 0), (660 + beam_shift, 0), (360 + beam_shift, 1320), (40 + beam_shift, 1140)], fill=(255, 244, 204, 11))
                # Soft floating golden pollen motes catching sunlight
                for m_i in range(16):
                    mx_p = ((m_i * 211 + t_s * (22.0 + (m_i % 3) * 9.0)) % (OUT_W + 40)) - 20
                    my_p = ((m_i * 193 + math.sin(t_s * 1.1 + m_i * 1.7) * 24.0 + t_s * 6.0) % (OUT_H - 460)) + 320
                    mp = 0.4 + 0.6 * math.sin(t_s * 2.2 + m_i * 2.3)
                    mr = 2.0 + (m_i % 2) * 1.1
                    draw.ellipse((mx_p - mr * 2.2, my_p - mr * 2.2, mx_p + mr * 2.2, my_p + mr * 2.2), fill=(255, 242, 184, int(24 * mp)))
                    draw.ellipse((mx_p - mr, my_p - mr, mx_p + mr, my_p + mr), fill=(255, 250, 224, int(72 * mp)))
                # 3 tiny gliding V-wing valley birds soaring high across clear skies
                for b_i in range(3):
                    bx_bird = ((b_i * 410 + t_s * (68.0 + b_i * 11.0)) % (OUT_W + 260)) - 130.0
                    by_bird = 385.0 + b_i * 135.0 + math.sin(t_s * 0.9 + b_i * 2.0) * 28.0 - (bx_bird * 0.08)
                    flap = math.sin(t_s * (6.2 + b_i * 0.7) + b_i * 1.9) * 4.5
                    span_b = 11.0 - b_i * 1.2
                    # Soft shadow underneath far below
                    draw.line(
                        (bx_bird + 22 - span_b * 0.6, by_bird + 68, bx_bird + 22 + span_b * 0.6, by_bird + 68),
                        fill=(18, 24, 16, 34), width=2,
                    )
                    draw.line(
                        [(bx_bird - span_b, by_bird + flap), (bx_bird, by_bird), (bx_bird + span_b, by_bird + flap)],
                        fill=(38, 42, 48, 155), width=2,
                    )

            # 8. Warm vignette + HUD + top-right watermark + event toast + 1.5s Day 1 Flashback PiP + Shoutout Card + roadmap + captions.
            frame.paste(vignette, (0, 0), vignette)
            pip_active_now = day1_pip_img is not None and 0.0 <= t_s <= 1.50
            if pip_active_now:
                _draw_day1_flashback_pip(frame, day1_pip_img, t_s, fonts)
            elif card_walker is not None and wp_spotlight is not None:
                _draw_spotlight_shoutout_card(
                    frame,
                    card_walker,
                    wp_spotlight,
                    era,
                    fidx,
                    t_s,
                    card_alpha,
                    card_slide_u,
                    fonts,
                    has_clothes=has_clothes,
                    has_props=has_props,
                    has_fire=has_fire,
                )
            draw_ui = ImageDraw.Draw(frame, "RGBA")
            if is_empty_launch and roadmap_teaser and (t_roadmap_start <= t_s <= t_roadmap_start + 2.2):
                # 2.2-second high-retention Week 1 unlock roadmap flash banner!
                dt_r = t_s - t_roadmap_start
                fade_r = _clamp(min(dt_r / 0.18, (2.2 - dt_r) / 0.25), 0.0, 1.0)
                by0, by1 = 1045, 1188
                draw_ui.rounded_rectangle(
                    (46, by0, OUT_W - 46, by1),
                    radius=22,
                    fill=(12, 16, 24, int(236 * fade_r)),
                    outline=(*GOLD_HIGHLIGHT, int(248 * fade_r)),
                    width=3,
                )
                draw_ui.text(
                    (OUT_W // 2, by0 + 34),
                    "WEEK 1 UNLOCK ROADMAP",
                    fill=(*GOLD_HIGHLIGHT, int(255 * fade_r)),
                    font=fonts["hud_bar"],
                    anchor="mm",
                )
                steps_r = ["FIRE", "CLOTHES", "HUTS", "WHEEL", "BRONZE AGE"]
                active_idx = min(len(steps_r) - 1, int(dt_r / 0.40))
                f_step = fonts["roadmap"]
                arrow_w, _ = _measure_text(draw_ui, " → ", f_step)
                widths = [_measure_text(draw_ui, st_lbl, f_step)[0] + 22.0 for st_lbl in steps_r]
                tot_w = sum(widths) + arrow_w * (len(steps_r) - 1)
                cx_r = (OUT_W - tot_w) * 0.5
                cy_r = by0 + 96
                for idx_s, (st_lbl, pw_s) in enumerate(zip(steps_r, widths)):
                    is_lit = idx_s <= active_idx
                    fill_s = (*GOLD_HIGHLIGHT, int(240 * fade_r)) if is_lit else (36, 46, 62, int(225 * fade_r))
                    txt_s = (16, 18, 24, int(255 * fade_r)) if is_lit else (216, 228, 242, int(235 * fade_r))
                    draw_ui.rounded_rectangle((cx_r, cy_r - 23, cx_r + pw_s, cy_r + 23), radius=11, fill=fill_s)
                    draw_ui.text((cx_r + pw_s * 0.5, cy_r), st_lbl, fill=txt_s, font=f_step, anchor="mm")
                    cx_r += pw_s
                    if idx_s < len(steps_r) - 1:
                        draw_ui.text((cx_r + arrow_w * 0.5, cy_r), "→", fill=(*GOLD_HIGHLIGHT, int(235 * fade_r)), font=f_step, anchor="mm")
                        cx_r += arrow_w
            _draw_hud(draw_ui, plan, pal, wp, t_s, fonts)
            _draw_captions(draw_ui, t_s, chunks, fonts)

            proc.stdin.write(frame.tobytes())

            if (fidx + 1) % 150 == 0 or fidx == total_frames - 1:
                print(f"[RENDER] Frame {fidx + 1}/{total_frames} ({(fidx + 1) * 100 // total_frames}%) — {time.time() - t0:.1f}s elapsed")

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

    # On Day 49 Finale, automatically stitch '49 Days in 49 Seconds' season recap if keyframes exist.
    if is_finale and save_artifacts:
        try:
            build_season_recap_video(
                season=season,
                timelapse_dir=eff_tl_dir,
                out_mp4=recap_out if recap_out is not None else DEFAULT_RECAP_PATH,
                era=era,
                seconds_per_day=1.0,
            )
        except Exception as exc:
            print(f"[WARN] Auto-timelapse recap generation skipped: {exc}")

    size_mb = safe_out.stat().st_size / (1024 * 1024)
    print(f"[OK] Exported {safe_out} ({size_mb:.2f} MB, {total_dur:.2f}s) in {time.time() - t0:.1f}s total.")
    return safe_out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Render 1080x1920 30FPS Comment Civilization Short.")
    parser.add_argument("--state", default=str(DEFAULT_STATE_PATH), help="Path to world_state.json")
    parser.add_argument("--plan", default=str(DEFAULT_PLAN_PATH), help="Path to episode_plan.json")
    parser.add_argument("--voice", default=str(DEFAULT_VOICE_PATH), help="Path to temporary voice.mp3")
    parser.add_argument("--out", default=str(DEFAULT_OUT_PATH), help="Path to output/short.mp4")
    parser.add_argument("--snapshot-path", default="", help="Optional override path for Day 1 360x360 snapshot PNG")
    parser.add_argument("--timelapse-dir", default="", help="Optional override directory for daily timelapse PNGs")
    parser.add_argument("--no-save-snapshots", action="store_true", help="Skip writing Day 1 snapshot & timelapse PNGs")
    parser.add_argument("--recap", action="store_true", help="Stitch saved season timelapse PNGs into output/season_recap.mp4 and exit")
    parser.add_argument("--season", type=int, default=1, help="Season number for --recap mode")
    parser.add_argument("--recap-out", default=str(DEFAULT_RECAP_PATH), help="Output path for season timelapse recap MP4")
    args = parser.parse_args(argv)

    tl_dir = Path(args.timelapse_dir) if args.timelapse_dir else DEFAULT_TIMELAPSE_DIR
    if args.recap:
        res = build_season_recap_video(args.season, tl_dir, Path(args.recap_out))
        if res is None:
            print(f"[WARN] Fewer than 2 timelapse frames found for Season {args.season} in {tl_dir}.")
        return 0

    with _safe_path(Path(args.state)).open("r", encoding="utf-8") as fh:
        state = json.load(fh)
    with _safe_path(Path(args.plan)).open("r", encoding="utf-8") as fh:
        plan = json.load(fh)

    snap_p = Path(args.snapshot_path) if args.snapshot_path else None
    render_episode(
        state,
        plan,
        Path(args.voice),
        Path(args.out),
        snapshot_path=snap_p,
        timelapse_dir=tl_dir,
        save_artifacts=not args.no_save_snapshots,
        recap_out=Path(args.recap_out),
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
