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
from PIL import Image, ImageDraw, ImageFilter, ImageFont


class _ScaledDraw:
    """Lightweight ImageDraw proxy that scales all vector coords/radii/widths by `scale`
    so existing procedural sprite drawers render at 2x supersampled resolution before LANCZOS downscale."""

    __slots__ = ("_d", "_s")

    def __init__(self, draw: ImageDraw.ImageDraw, scale: float = 2.0) -> None:
        self._d = draw
        self._s = float(scale)

    def _sc_xy(self, xy: Any) -> Any:
        s = self._s
        if isinstance(xy, (tuple, list)):
            if xy and isinstance(xy[0], (tuple, list)):
                return [(float(p[0]) * s, float(p[1]) * s) for p in xy]
            return tuple(float(v) * s for v in xy)
        return xy

    def _sc_kw(self, kw: dict[str, Any]) -> dict[str, Any]:
        if not kw:
            return kw
        out = dict(kw)
        s = self._s
        if "width" in out and out["width"] is not None:
            out["width"] = max(1, int(round(float(out["width"]) * s)))
        if "radius" in out and out["radius"] is not None:
            out["radius"] = max(0, float(out["radius"]) * s)
        return out

    def polygon(self, xy: Any, *args: Any, **kw: Any) -> None:
        self._d.polygon(self._sc_xy(xy), *args, **self._sc_kw(kw))

    def rectangle(self, xy: Any, *args: Any, **kw: Any) -> None:
        self._d.rectangle(self._sc_xy(xy), *args, **self._sc_kw(kw))

    def rounded_rectangle(self, xy: Any, *args: Any, **kw: Any) -> None:
        self._d.rounded_rectangle(self._sc_xy(xy), *args, **self._sc_kw(kw))

    def ellipse(self, xy: Any, *args: Any, **kw: Any) -> None:
        self._d.ellipse(self._sc_xy(xy), *args, **self._sc_kw(kw))

    def pieslice(self, xy: Any, *args: Any, **kw: Any) -> None:
        self._d.pieslice(self._sc_xy(xy), *args, **self._sc_kw(kw))

    def chord(self, xy: Any, *args: Any, **kw: Any) -> None:
        self._d.chord(self._sc_xy(xy), *args, **self._sc_kw(kw))

    def arc(self, xy: Any, *args: Any, **kw: Any) -> None:
        self._d.arc(self._sc_xy(xy), *args, **self._sc_kw(kw))

    def line(self, xy: Any, *args: Any, **kw: Any) -> None:
        self._d.line(self._sc_xy(xy), *args, **self._sc_kw(kw))

    def point(self, xy: Any, *args: Any, **kw: Any) -> None:
        self._d.point(self._sc_xy(xy), *args, **kw)


ROOT_DIR = Path(__file__).resolve().parent.parent
DEFAULT_STATE_PATH = ROOT_DIR / "state" / "world_state.json"
DEFAULT_PLAN_PATH = ROOT_DIR / "tmp" / "episode_plan.json"
DEFAULT_VOICE_PATH = ROOT_DIR / "tmp" / "voice.mp3"
DEFAULT_OUT_PATH = ROOT_DIR / "output" / "short.mp4"
DEFAULT_SNAPSHOT_DIR = ROOT_DIR / "state" / "snapshots"
DEFAULT_TIMELAPSE_DIR = ROOT_DIR / "state" / "timelapse"
DEFAULT_RECAP_PATH = ROOT_DIR / "output" / "season_recap.mp4"
SFX_DIR = ROOT_DIR / "assets" / "sfx"
MASCOT_DIR = ROOT_DIR / "assets" / "mascot"
BACKDROPS_DIR = ROOT_DIR / "assets" / "backdrops"
MASCOT_ERA_DIRS: tuple[str, ...] = (
    "era_0_cave",
    "era_1_bronze",
    "era_2_classical",
    "era_3_medieval",
    "era_4_renaissance",
    "era_5_industrial",
    "era_6_modern",
    "era_7_cyber",
    "era_8_solarpunk",
    "era_9_space",
)
MASCOT_MOOD_COLORS: dict[str, tuple[int, int, int]] = {
    "idle": (255, 213, 79),      # warm gold
    "talking": (255, 218, 92),   # bright lively gold
    "smug": (255, 96, 62),       # cheeky denial red-orange
    "shocked": (86, 216, 255),   # dramatic crisis ice-cyan
}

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
    "Renaissance": "Medieval & Renaissance",
    "Medieval & Renaissance": "Medieval & Renaissance",
    "Industrial Age": "Industrial & Modern",
    "Modern Age": "Industrial & Modern",
    "Industrial & Modern": "Industrial & Modern",
    "Cyber Age": "Space Age",
    "Solarpunk Age": "Space Age",
    "Space Age": "Space Age",
}

BIOME_OVERRIDES: dict[str, dict[str, Any]] = {
    "Earth": {},
    "Moon Base": {
        "grass_lo": (88, 92, 102),
        "grass_hi": (148, 154, 166),
        "hill_tint": (182, 188, 198),
        "road": (118, 126, 140),
        "road_edge": (176, 214, 246),
        "plaza_a": (152, 160, 174),
        "plaza_b": (108, 116, 128),
        "water_deep": (56, 86, 118),
        "water_shallow": (132, 178, 214),
        "sand": (166, 172, 184),
        "tree_a": (72, 126, 142),
        "tree_b": (106, 168, 186),
        "tree_hi": (186, 232, 248),
        "accent": (122, 224, 255),
        "sun_tint": (214, 228, 250),
        "grid_alpha": 26,
    },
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
    """Maps 10-era names (`Cave Era`, `Renaissance`, `Cyber Age`, `Solarpunk Age`, etc.) to chibi/music families."""
    return _ERA_CANONICAL_MAP.get(str(era or "").strip(), "Stone Age")


def _lerp_rgb(a: tuple[int, int, int], b: tuple[int, int, int], t: float) -> tuple[int, int, int]:
    u = max(0.0, min(1.0, float(t)))
    return (
        int(round(a[0] + (b[0] - a[0]) * u)),
        int(round(a[1] + (b[1] - a[1]) * u)),
        int(round(a[2] + (b[2] - a[2]) * u)),
    )


def _resolve_world_palette(era: str, season_name: str = "Earth", era_index: int = 0) -> dict[str, Any]:
    """Builds a distinct palette for every one of the 10 eras combined with the active seasonal biome."""
    raw_era = str(era or "Cave Era").strip()
    c_era = _canonical_era(raw_era)
    pal = dict(ERA_PALETTES.get(c_era) or ERA_PALETTES["Stone Age"])

    # Unmistakable ground, road, water, building & accent evolution across all 10 Earth eras!
    if raw_era == "Bronze Age":
        pal.update({
            "grass_lo": (118, 128, 60),
            "grass_hi": (176, 174, 88),
            "hill_tint": (196, 166, 98),
            "sand": (228, 198, 134),
            "water_deep": (28, 108, 138),
            "water_shallow": (72, 174, 186),
            "road": (208, 184, 136),
            "road_edge": (152, 122, 76),
            "wall_l": (232, 200, 148),
            "wall_r": (182, 146, 98),
            "roof_l": (196, 118, 58),
            "roof_r": (148, 84, 38),
            "roof_hi": (244, 196, 78),
            "accent": (246, 198, 66),
        })
    elif raw_era == "Classical Age":
        pal.update({
            "grass_lo": (84, 122, 62),
            "grass_hi": (142, 174, 92),
            "hill_tint": (186, 188, 142),
            "sand": (224, 212, 172),
            "water_deep": (20, 96, 152),
            "water_shallow": (64, 172, 214),
            "road": (224, 218, 202),
            "road_edge": (162, 154, 136),
            "plaza_a": (236, 230, 216),
            "plaza_b": (206, 198, 182),
            "wall_l": (246, 242, 232),
            "wall_r": (202, 196, 182),
            "roof_l": (198, 86, 54),
            "roof_r": (146, 58, 36),
            "roof_hi": (248, 208, 92),
            "accent": (244, 204, 96),
        })
    elif raw_era == "Medieval Age":
        pal.update({
            "grass_lo": (56, 104, 48),
            "grass_hi": (98, 148, 66),
            "hill_tint": (122, 138, 86),
            "road": (156, 146, 128),
            "road_edge": (98, 92, 80),
            "plaza_a": (176, 168, 152),
            "plaza_b": (142, 134, 120),
            "wall_l": (218, 208, 186),
            "wall_r": (164, 154, 136),
            "roof_l": (162, 58, 48),
            "roof_r": (112, 38, 32),
            "roof_hi": (216, 166, 62),
            "accent": (236, 184, 62),
        })
    elif raw_era == "Renaissance":
        pal.update({
            "grass_lo": (86, 126, 74),
            "grass_hi": (146, 178, 106),
            "hill_tint": (206, 192, 142),
            "sand": (232, 216, 176),
            "water_deep": (18, 114, 136),
            "water_shallow": (66, 192, 198),
            "road": (222, 204, 168),
            "road_edge": (172, 142, 92),
            "plaza_a": (236, 222, 192),
            "plaza_b": (204, 184, 144),
            "wall_l": (246, 228, 196),
            "wall_r": (206, 180, 142),
            "roof_l": (212, 104, 52),
            "roof_r": (162, 72, 34),
            "roof_hi": (248, 204, 72),
            "tree_a": (38, 96, 56),
            "tree_b": (68, 136, 72),
            "tree_hi": (126, 178, 96),
            "accent": (255, 208, 76),
            "sun_tint": (255, 236, 184),
            "window": (255, 228, 146),
        })
    elif raw_era == "Industrial Age":
        pal.update({
            "grass_lo": (76, 86, 60),
            "grass_hi": (114, 122, 86),
            "hill_tint": (122, 116, 102),
            "sand": (152, 142, 122),
            "water_deep": (34, 64, 78),
            "water_shallow": (68, 108, 120),
            "road": (96, 94, 92),
            "road_edge": (56, 54, 54),
            "plaza_a": (126, 120, 112),
            "plaza_b": (96, 92, 86),
            "wall_l": (172, 96, 72),
            "wall_r": (124, 66, 48),
            "roof_l": (68, 72, 78),
            "roof_r": (44, 48, 54),
            "roof_hi": (228, 152, 62),
            "accent": (244, 176, 68),
            "sun_tint": (246, 208, 158),
            "window": (255, 208, 98),
        })
    elif raw_era == "Modern Age":
        pal.update({
            "grass_lo": (62, 124, 68),
            "grass_hi": (106, 168, 96),
            "hill_tint": (132, 162, 134),
            "sand": (196, 200, 204),
            "water_deep": (22, 94, 148),
            "water_shallow": (68, 164, 218),
            "road": (72, 78, 88),
            "road_edge": (156, 164, 174),
            "plaza_a": (182, 188, 196),
            "plaza_b": (146, 154, 164),
            "wall_l": (188, 214, 234),
            "wall_r": (118, 148, 178),
            "roof_l": (76, 96, 120),
            "roof_r": (48, 64, 84),
            "roof_hi": (116, 212, 248),
            "accent": (88, 208, 255),
            "sun_tint": (242, 248, 255),
            "window": (176, 236, 255),
        })
    elif raw_era == "Cyber Age":
        pal.update({
            "grass_lo": (26, 22, 54),
            "grass_hi": (48, 38, 92),
            "hill_tint": (78, 46, 122),
            "sand": (64, 52, 108),
            "water_deep": (16, 18, 56),
            "water_shallow": (74, 48, 156),
            "road": (32, 30, 56),
            "road_edge": (236, 72, 214),
            "plaza_a": (52, 44, 86),
            "plaza_b": (34, 28, 62),
            "wall_l": (64, 58, 104),
            "wall_r": (38, 34, 68),
            "roof_l": (198, 56, 214),
            "roof_r": (118, 34, 156),
            "roof_hi": (76, 244, 255),
            "tree_a": (38, 44, 102),
            "tree_b": (84, 58, 152),
            "tree_hi": (236, 98, 232),
            "accent": (244, 92, 232),
            "sun_tint": (164, 118, 255),
            "grid_alpha": 64,
            "window": (72, 246, 255),
        })
    elif raw_era == "Solarpunk Age":
        pal.update({
            "grass_lo": (46, 146, 94),
            "grass_hi": (112, 204, 128),
            "hill_tint": (164, 226, 168),
            "sand": (238, 234, 204),
            "water_deep": (16, 134, 148),
            "water_shallow": (76, 224, 214),
            "road": (234, 238, 226),
            "road_edge": (82, 192, 142),
            "plaza_a": (242, 246, 234),
            "plaza_b": (204, 228, 206),
            "wall_l": (244, 248, 240),
            "wall_r": (194, 212, 198),
            "roof_l": (48, 168, 104),
            "roof_r": (32, 126, 78),
            "roof_hi": (250, 206, 68),
            "tree_a": (28, 126, 74),
            "tree_b": (58, 178, 102),
            "tree_hi": (146, 236, 132),
            "accent": (250, 212, 74),
            "sun_tint": (255, 252, 214),
            "grid_alpha": 22,
            "window": (122, 242, 228),
        })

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


def river_center_y(x: float, meander: float = 88.0) -> float:
    return 1965.0 - 0.095 * (x - PLAZA_X) + float(meander) * math.sin(x / 340.0)


def _clamp(v: float, lo: float, hi: float) -> float:
    return lo if v < lo else (hi if v > hi else v)


def _ease_in_out_cubic(t: float) -> float:
    u = _clamp(t, 0.0, 1.0)
    return 4.0 * u * u * u if u < 0.5 else 1.0 - ((-2.0 * u + 2.0) ** 3) / 2.0


def _smootherstep(t: float) -> float:
    """C2-continuous quintic easing (zero velocity & acceleration discontinuity at start/end)."""
    u = _clamp(t, 0.0, 1.0)
    return u * u * u * (u * (u * 6.0 - 15.0) + 10.0)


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


async def _synthesize_edge_tts(
    script: str,
    voice: str,
    out_mp3: Path,
    *,
    rate: str | None = None,
    pitch: str | None = None,
) -> list[dict[str, Any]]:
    import edge_tts

    use_rate = rate if rate is not None else TTS_RATE
    use_pitch = pitch if pitch is not None else TTS_PITCH
    try:
        comm = edge_tts.Communicate(script, voice=voice, rate=use_rate, pitch=use_pitch, boundary="WordBoundary")
    except TypeError:
        try:
            comm = edge_tts.Communicate(script, voice=voice, rate=use_rate, pitch=use_pitch)
        except TypeError:
            comm = edge_tts.Communicate(script, voice=voice, rate=use_rate)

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


_TTS_PHONETIC_RULES: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\bSolarpunk\b", re.IGNORECASE), "Solar Punk"),
    (re.compile(r"\barcologies\b", re.IGNORECASE), "eco towers"),
    (re.compile(r"\barcology\b", re.IGNORECASE), "eco tower"),
    (re.compile(r"\b10\s+epic\s+eras\b", re.IGNORECASE), "ten epic eras"),
    (re.compile(r"\b(?:O\s+G|OG)\s+badge\b[.,!…]*", re.IGNORECASE), "O G, badge, ..."),
)


def sanitize_tts_phonetics(script: str) -> str:
    """Applies phonetic substitutions strictly before `edge-tts` so tricky terms pronounce naturally."""
    out = str(script or "")
    for pat, repl in _TTS_PHONETIC_RULES:
        out = pat.sub(repl, out)
    return out


def format_hud_header(*, season: int, day: int, season_len: int, year_label: str, era: str) -> str:
    """Formats the top HUD banner line; omits `S1` on Season 1 and prepends `S{season} • ` starting in Season 2+."""
    core = f"DAY {int(day)} / {int(season_len)} • {str(year_label).strip()} • {str(era).strip().upper()}"
    return core if int(season) <= 1 else f"S{int(season)} • {core}"


def _restore_caption_phonetics(events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Merges spoken `Solar` + `Punk` back into `Solarpunk` for crisp burned-in captions."""
    out: list[dict[str, Any]] = []
    i = 0
    n = len(events)
    while i < n:
        cur = events[i]
        t0 = _norm_tok(cur.get("text", ""))
        if i + 1 < n and t0 == "solar" and _norm_tok(events[i + 1].get("text", "")) == "punk":
            nxt = events[i + 1]
            merged = dict(cur)
            merged["text"] = "Solarpunk"
            merged["start"] = float(cur.get("start", 0.0))
            merged["end"] = float(nxt.get("end", cur.get("end", 0.0)))
            out.append(merged)
            i += 2
            continue
        out.append(dict(cur))
        i += 1
    return out


def _synthesize_turn_with_fallback(
    text: str,
    out_path: Path,
    voices: tuple[str, ...],
    *,
    rate: str,
    pitch: str,
) -> tuple[float, list[dict[str, Any]], str]:
    spoken = sanitize_tts_phonetics(text)
    last_err: Exception | None = None
    for voice in voices:
        for attempt in (1, 2):
            try:
                events = asyncio.run(_synthesize_edge_tts(spoken, voice, out_path, rate=rate, pitch=pitch))
                if out_path.is_file() and out_path.stat().st_size > 1200:
                    dur = probe_audio_duration(out_path)
                    if len(events) < max(2, len(spoken.split()) // 3):
                        events = _fallback_word_timings(spoken, dur)
                    return dur, _restore_caption_phonetics(events), voice
            except Exception as exc:
                last_err = exc
                print(f"[WARN] edge-tts ({voice}, try {attempt}) failed: {str(exc)[:140]}")
                time.sleep(1.0)
    raise RuntimeError(f"Failed to synthesize TTS turn: {last_err}")


def generate_voiceover(
    script: str,
    out_mp3: Path,
    *,
    dialogue_turns: list[dict[str, Any]] | None = None,
) -> tuple[float, list[dict[str, Any]]]:
    """Generates `tmp/voice.mp3` in ONE single `edge-tts` pass using Milo's solo voice (`en-US-AndrewNeural`, +15%, +2Hz)."""
    _ = dialogue_turns
    safe_mp3 = _safe_path(out_mp3)
    dur, events, voice = _synthesize_turn_with_fallback(
        script,
        safe_mp3,
        VOICES,
        rate=TTS_RATE,
        pitch=TTS_PITCH,
    )
    solo_events = [dict(ev, speaker="mascot") for ev in events]
    print(f"[TTS] Solo Milo {safe_mp3.name} ({dur:.2f}s, {len(solo_events)} word timings, voice={voice}, rate={TTS_RATE}, pitch={TTS_PITCH}).")
    return dur, solo_events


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


def generate_era_music_bed(
    era: str,
    out_wav: Path,
    duration_s: float = 35.0,
    sample_rate: int = 44100,
    *,
    day: int = 1,
    season: int = 1,
) -> Path:
    """Synthesizes a seamless 35-second warm, rhythmic era-tailored background loop with daily motif variety."""
    era = _canonical_era(era)
    safe_wav = _safe_path(out_wav)
    safe_wav.parent.mkdir(parents=True, exist_ok=True)
    n_samples = int(round(duration_s * sample_rate))
    t = np.arange(n_samples, dtype=np.float32) / float(sample_rate)
    mix = np.zeros(n_samples, dtype=np.float32)
    day_seed = 104729 + int(season) * 997 + int(day) * 131
    rng = np.random.default_rng(day_seed)
    # Daily subtle motif shift (tempo, melodic phase, tasteful key transposition) to beat repetitive audio hashes!
    bpm_shift = (-3.0, -1.5, 0.0, 2.0, 3.5)[(int(day) + int(season) * 2) % 5]
    pitch_semitones = (0, 2, -2, 0, 3, -1)[(int(day) * 3 + int(season)) % 6]
    pitch_mult = float(2.0 ** (pitch_semitones / 12.0))
    pat_rot = (int(day) * 3 + int(season)) % 16

    def add_tone(start_s: float, dur_s: float, freq: float, amp: float, decay: float, overtone: float = 0.22, attack: float = 0.012) -> None:
        si = int(round(start_s * sample_rate))
        ln = int(round(dur_s * sample_rate))
        if ln <= 0 or si >= n_samples:
            return
        ei = min(n_samples, si + ln)
        lt = np.arange(ei - si, dtype=np.float32) / float(sample_rate)
        env = np.minimum(1.0, lt / max(0.002, attack)) * np.exp(-lt * decay)
        f_eff = float(freq) * pitch_mult
        sig = (1.0 - overtone) * np.sin(2.0 * np.pi * f_eff * lt) + overtone * np.sin(4.0 * np.pi * f_eff * lt)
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
        bpm = 96.0 + bpm_shift
        beat = 60.0 / bpm
        mix += 0.14 * np.sin(2.0 * np.pi * 73.42 * pitch_mult * t) * (0.82 + 0.18 * np.sin(2.0 * np.pi * t / (beat * 8.0)))
        mix += 0.06 * np.sin(2.0 * np.pi * 110.0 * pitch_mult * t)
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
            note_f = penta[pattern[(b + pat_rot) % len(pattern)]]
            add_tone(bt, 0.48, note_f, 0.22, decay=6.8, overtone=0.14, attack=0.008)
            if b % 2 == 0:
                add_tone(bt + beat * 0.5, 0.36, penta[pattern[(b + pat_rot + 3) % len(pattern)]] * 2.0, 0.09, decay=9.5, overtone=0.08)
        # Soft brushed gourd shaker
        shaker = _smooth_lowpass_np(rng.uniform(-1.0, 1.0, n_samples).astype(np.float32), 25)
        sh_env = np.maximum(0.0, np.sin(np.pi * t / (beat * 0.5))) ** 8
        mix += shaker * sh_env * 0.07
        mix = _smooth_lowpass_np(mix, 13)
    elif era == "Bronze & Iron Age":
        # Warm desert lyre/harp pluck + steady frame drum + A-E fifth drone.
        beat = 60.0 / (100.0 + bpm_shift)
        mix += 0.13 * np.sin(2.0 * np.pi * 110.0 * pitch_mult * t) + 0.08 * np.sin(2.0 * np.pi * 164.81 * pitch_mult * t)
        scale = [220.0, 246.94, 261.63, 293.66, 329.63, 369.99, 440.0]
        pat = [0, 4, 2, 4, 5, 4, 3, 1, 0, 2, 4, 6, 4, 3, 2, 0]
        for b in range(int(duration_s / beat)):
            bt = b * beat
            if b % 4 == 0:
                add_drum(bt, 106.0, 56.0, 0.26, 0.36)
            elif b % 4 in (2, 3):
                add_drum(bt, 148.0, 76.0, 0.18, 0.20)
            add_tone(bt, 0.65, scale[pat[(b + pat_rot) % len(pat)]], 0.22, decay=4.6, overtone=0.26)
        mix = _smooth_lowpass_np(mix, 11)
    elif era == "Medieval & Renaissance":
        # Warm mellow string pad chords (G - Em - C - D) + gentle lute arpeggio.
        chords = [
            (196.00, 246.94, 293.66, 392.00),
            (164.81, 196.00, 246.94, 329.63),
            (130.81, 196.00, 261.63, 329.63),
            (146.83, 220.00, 293.66, 369.99),
        ]
        bar_s = 2.5 * (96.0 / (96.0 + bpm_shift))
        for bar in range(int(math.ceil(duration_s / bar_s))):
            ch = chords[(bar + pat_rot) % len(chords)]
            bs = bar * bar_s
            for f in ch[:3]:
                add_tone(bs, bar_s + 0.25, f, 0.14, decay=0.65, overtone=0.18, attack=0.22)
            for k in range(4):
                add_tone(bs + k * (bar_s / 4.0), 0.72, ch[(k + pat_rot) % 4] * 1.0, 0.15, decay=4.2, overtone=0.24, attack=0.01)
        mix = _smooth_lowpass_np(mix, 15)
    elif era == "Industrial & Modern":
        # Warm rhythmic cello ostinato + hopeful major-7th Rhodes swells.
        beat = 60.0 / (108.0 + bpm_shift)
        chords = [(130.81, 196.00, 246.94, 329.63), (110.00, 164.81, 220.00, 261.63), (174.61, 220.00, 261.63, 329.63), (196.00, 246.94, 293.66, 392.00)]
        for b in range(int(duration_s / beat)):
            bt = b * beat
            ch = chords[((b // 4) + pat_rot) % len(chords)]
            if b % 4 == 0:
                add_drum(bt, 88.0, 44.0, 0.22, 0.34)
                for f in ch:
                    add_tone(bt, beat * 4.1, f, 0.11, decay=0.95, overtone=0.12, attack=0.08)
            add_tone(bt, 0.36, ch[0], 0.18, decay=5.8, overtone=0.20)
        mix = _smooth_lowpass_np(mix, 11)
    else:
        # Space Age: lush atmospheric warm synth pad + shimmering arpeggiated bell pulse.
        beat = 60.0 / (104.0 + bpm_shift)
        chords = [(110.0, 164.81, 246.94, 329.63), (87.31, 130.81, 196.00, 261.63), (130.81, 196.00, 293.66, 392.00), (98.00, 146.83, 220.00, 293.66)]
        for b in range(int(duration_s / beat)):
            bt = b * beat
            ch = chords[((b // 4) + pat_rot) % len(chords)]
            if b % 4 == 0:
                for f in ch[:3]:
                    add_tone(bt, beat * 4.2, f, 0.13, decay=0.55, overtone=0.16, attack=0.28)
            add_tone(bt, 0.42, ch[(b + pat_rot) % 4] * 2.0, 0.11, decay=5.2, overtone=0.10, attack=0.015)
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


def _river_profile(
    day: int = 3,
    raw_era: str = "Cave Era",
    season_name: str = "Earth",
    disaster_name: str = "",
    is_ice_active: bool = False,
) -> dict[str, Any]:
    """Returns dynamic, plot-safe river width, meander, water state, and embankment style per era/event."""
    d_low = str(disaster_name or "").lower()
    re_name = str(raw_era or "Cave Era").strip()
    is_flood = (season_name == "Earth") and ((day in (13, 14)) or ("flood" in d_low))
    is_drought = (season_name == "Earth") and ((day == 63) or ("drought" in d_low) or ("heatwave" in d_low))
    is_frozen = (season_name == "Frostpunk Ice Age") or is_ice_active or (season_name == "Earth" and day == 1)

    if season_name == "Earth" and day <= 2:
        width, meander, bank = 68.0, 94.0, "snow"
    elif is_frozen:
        width, meander, bank = 88.0, 88.0, "ice"
    elif is_flood:
        width, meander, bank = 166.0 if day == 14 else 138.0, 96.0, "flood"
    elif is_drought:
        width, meander, bank = 54.0, 86.0, "drought"
    elif re_name == "Cave Era":
        width, meander, bank = 90.0, 90.0, "sand"
    elif re_name == "Bronze Age":
        width, meander, bank = 98.0, 88.0, "sand"
    elif re_name == "Classical Age":
        width, meander, bank = 106.0, 82.0, "marble"
    elif re_name == "Medieval Age":
        width, meander, bank = 108.0, 80.0, "stone"
    elif re_name == "Renaissance":
        width, meander, bank = 114.0, 74.0, "venetian"
    elif re_name == "Industrial Age":
        width, meander, bank = 120.0, 56.0, "brick"
    elif re_name == "Modern Age":
        width, meander, bank = 122.0, 44.0, "concrete"
    elif re_name == "Cyber Age":
        width, meander, bank = 118.0, 42.0, "neon"
    elif re_name == "Solarpunk Age":
        width, meander, bank = 116.0, 58.0, "eco"
    elif re_name == "Space Age":
        width, meander, bank = 120.0, 40.0, "orbital"
    else:
        width, meander, bank = 96.0, 88.0, "sand"

    return {
        "width": width,
        "meander": meander,
        "bank": bank,
        "is_frozen": is_frozen,
        "is_flood": is_flood,
        "is_drought": is_drought,
    }


_ARCHIPELAGO_INNER_SIZE = 1960
_ARCHIPELAGO_PAD = (WORLD_SIZE - _ARCHIPELAGO_INNER_SIZE) // 2  # 220px seamless ocean rim around 1960x1960 art
_ARCHIPELAGO_ARR_CACHE: dict[str, np.ndarray] = {}
_ARCHIPELAGO_LAND_MASK: np.ndarray | None = None


def _has_ocean_archipelago_backdrops() -> bool:
    """Returns True when the hand-inked Ocean Archipelago base backdrop image is present in assets/backdrops/."""
    return (BACKDROPS_DIR / "ocean_archipelago_base.jpg").is_file()


def _load_ocean_archipelago_array(variant: str) -> np.ndarray:
    """Loads, centers (1960x1960 -> 2400x2400 with seamless edge-padded ocean), and caches an archipelago backdrop."""
    cached = _ARCHIPELAGO_ARR_CACHE.get(variant)
    if cached is not None:
        return cached
    fname = {
        "base": "ocean_archipelago_base.jpg",
        "snow": "ocean_archipelago_snow.jpg",
        "space": "ocean_archipelago_space.jpg",
    }.get(variant, "ocean_archipelago_base.jpg")
    path = _safe_path(BACKDROPS_DIR / fname)
    if not path.is_file():
        path = _safe_path(BACKDROPS_DIR / "ocean_archipelago_base.jpg")
    with Image.open(path) as im:
        inner = im.convert("RGB").resize(
            (_ARCHIPELAGO_INNER_SIZE, _ARCHIPELAGO_INNER_SIZE),
            Image.Resampling.LANCZOS,
        )
    arr_in = np.asarray(inner, dtype=np.uint8)
    pad = _ARCHIPELAGO_PAD
    arr_full = np.pad(arr_in, ((pad, pad), (pad, pad), (0, 0)), mode="edge")
    _ARCHIPELAGO_ARR_CACHE[variant] = arr_full
    return arr_full


_ARCHIPELAGO_LAND_MASKS: dict[int, np.ndarray] = {}
_ARCHIPELAGO_WATER_MASKS: dict[int, np.ndarray] = {}
_ARCHIPELAGO_BASE_RAW_LAND: np.ndarray | None = None

# Progressive era-expanded satellite islands: (unlock_day, cx, cy, rx, ry, bridge_main_x, bridge_main_y, bridge_isl_x, bridge_isl_y)
_ARCHIPELAGO_EXPANSIONS: tuple[tuple[int, float, float, float, float, float, float, float, float], ...] = (
    (8,  435.0, 1185.0, 200.0, 185.0,  775.0, 1185.0,  585.0, 1185.0),  # West Meadow Isle (Bronze+)
    (8, 1965.0, 1185.0, 200.0, 185.0, 1625.0, 1185.0, 1815.0, 1185.0),  # East Market Isle (Bronze+)
    (22, 475.0, 1665.0, 180.0, 140.0,  765.0, 1525.0,  585.0, 1625.0),  # SW Harbor Isle (Medieval+)
    (22, 1925.0, 1665.0, 180.0, 140.0, 1635.0, 1525.0, 1815.0, 1625.0), # SE Atoll Isle (Medieval+)
    (36, 1200.0, 395.0, 275.0, 130.0, 1200.0,  765.0, 1200.0,  485.0),  # North Citadel Isle (Industrial+)
    (50, 1200.0, 2245.0, 275.0, 110.0, 1815.0, 1745.0, 1405.0, 2225.0), # South Reef Isle (Cyber/Solarpunk/Space+, clear of lighthouse!)
)


def _archipelago_expansion_tier(day: int) -> int:
    if day >= 50:
        return 50
    if day >= 36:
        return 36
    if day >= 22:
        return 22
    if day >= 8:
        return 8
    return 0


def _archipelago_expansion_islands(day: int) -> list[tuple[int, float, float, float, float, float, float, float, float]]:
    return [isl for isl in _ARCHIPELAGO_EXPANSIONS if day >= isl[0]]


def _get_base_raw_land_240() -> tuple[np.ndarray, np.ndarray]:
    """Returns cached 240x240 `(raw_grass, non_ocean)` masks extracted from `ocean_archipelago_base.jpg`."""
    global _ARCHIPELAGO_BASE_RAW_LAND
    if _ARCHIPELAGO_BASE_RAW_LAND is None:
        full = _load_ocean_archipelago_array("base")
        small = full[::10, ::10].astype(np.int16)
        r_c, g_c, b_c = small[..., 0], small[..., 1], small[..., 2]
        raw_grass = (g_c - b_c > 42) & (g_c > r_c - 10)
        # Anything NOT deep/mid turquoise ocean (includes grass, golden sand beaches, cliffs & painted bridges).
        is_turquoise = (b_c > r_c + 26) & (g_c > r_c + 18) & (r_c < 145)
        non_ocean = ~is_turquoise
        _ARCHIPELAGO_BASE_RAW_LAND = np.stack([raw_grass, non_ocean], axis=0)
    return _ARCHIPELAGO_BASE_RAW_LAND[0], _ARCHIPELAGO_BASE_RAW_LAND[1]


_ARCHIPELAGO_BASE_SOLID_480: np.ndarray | None = None
_ARCHIPELAGO_BASE_DIST_480: np.ndarray | None = None


def _compute_shore_distance_px(solid_mask: np.ndarray, *, cell_px: float = 5.0) -> np.ndarray:
    """Fast pure-NumPy 2-pass Chamfer (1 / sqrt(2)) Euclidean distance transform in world pixels (zero scipy)."""
    h, w = solid_mask.shape
    d = np.where(solid_mask, 0.0, 1e4).astype(np.float32)
    diag = 1.41421356
    # Forward vertical + diagonal pass
    for y in range(1, h):
        prev = d[y - 1]
        cur = d[y]
        np.minimum(cur, prev + 1.0, out=cur)
        np.minimum(cur[1:], prev[:-1] + diag, out=cur[1:])
        np.minimum(cur[:-1], prev[1:] + diag, out=cur[:-1])
    # Forward horizontal pass
    for x in range(1, w):
        np.minimum(d[:, x], d[:, x - 1] + 1.0, out=d[:, x])
    # Backward vertical + diagonal pass
    for y in range(h - 2, -1, -1):
        nxt = d[y + 1]
        cur = d[y]
        np.minimum(cur, nxt + 1.0, out=cur)
        np.minimum(cur[1:], nxt[:-1] + diag, out=cur[1:])
        np.minimum(cur[:-1], nxt[1:] + diag, out=cur[:-1])
    # Backward horizontal pass
    for x in range(w - 2, -1, -1):
        np.minimum(d[:, x], d[:, x + 1] + 1.0, out=d[:, x])
    # Repeat one quick diagonal sweep after horizontal propagation for tight isotropic contours.
    for y in range(1, h):
        prev = d[y - 1]
        cur = d[y]
        np.minimum(cur[1:], prev[:-1] + diag, out=cur[1:])
        np.minimum(cur[:-1], prev[1:] + diag, out=cur[:-1])
    for y in range(h - 2, -1, -1):
        nxt = d[y + 1]
        cur = d[y]
        np.minimum(cur[1:], nxt[:-1] + diag, out=cur[1:])
        np.minimum(cur[:-1], nxt[1:] + diag, out=cur[:-1])
    # Smooth two light 3x3 passes strictly outside solid land so wave curves are silky with zero diamond kinks.
    water = ~solid_mask
    for _ in range(2):
        sm = d.copy()
        sm[1:-1, 1:-1] = (
            d[:-2, :-2] + d[:-2, 1:-1] + d[:-2, 2:]
            + d[1:-1, :-2] + d[1:-1, 1:-1] * 2.0 + d[1:-1, 2:]
            + d[2:, :-2] + d[2:, 1:-1] + d[2:, 2:]
        ) * 0.1
        d = np.where(water, sm, 0.0)
    return (d * float(cell_px)).astype(np.float32)


def _scanline_fill_grid(grid: bytearray, w: int, h: int, seeds: tuple[tuple[int, int], ...], target: int, repl: int) -> None:
    """Fast iterative 4-connected scanline floodfill on a flat `w * h` bytearray (zero Pillow/recursion quirks)."""
    if target == repl:
        return
    for sx, sy in seeds:
        if not (0 <= sx < w and 0 <= sy < h) or grid[sy * w + sx] != target:
            continue
        stack = [(sx, sy)]
        while stack:
            x, y = stack.pop()
            row = y * w
            if grid[row + x] != target:
                continue
            while x > 0 and grid[row + x - 1] == target:
                x -= 1
            up = dn = False
            while x < w and grid[row + x] == target:
                grid[row + x] = repl
                if y > 0:
                    v = (grid[row - w + x] == target)
                    if v and not up:
                        stack.append((x, y - 1))
                    up = v
                if y + 1 < h:
                    v = (grid[row + w + x] == target)
                    if v and not dn:
                        stack.append((x, y + 1))
                    dn = v
                x += 1


def _get_base_solid_island_480() -> np.ndarray:
    """Extracts a crisp 480x480 solid island mask (grass + beaches + cliffs + twin bridges, EXCLUDING static foam)."""
    global _ARCHIPELAGO_BASE_SOLID_480
    if _ARCHIPELAGO_BASE_SOLID_480 is not None:
        return _ARCHIPELAGO_BASE_SOLID_480
    full = _load_ocean_archipelago_array("base")
    small = full[::5, ::5].astype(np.int16)
    h, w = small.shape[:2]
    r_c, g_c, b_c = small[..., 0], small[..., 1], small[..., 2]
    is_grass = (g_c - b_c > 34) & (g_c > r_c - 14)
    is_sand = (r_c - b_c > 24) & (g_c - b_c > 12) & (r_c > 118)
    is_cliff_or_ink = (r_c < 145) & (g_c < 125) & (b_c < 112) & (r_c >= b_c - 24)
    raw = is_grass | is_sand | is_cliff_or_ink

    # 1-cell (5px) morphological close seals tiny dark edge seams without pushing outward into static white foam.
    dil = raw.copy()
    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1):
            if dx or dy:
                dil |= np.roll(np.roll(raw, dy, axis=0), dx, axis=1)
    closed = dil.copy()
    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1):
            if dx or dy:
                closed &= np.roll(np.roll(dil, dy, axis=0), dx, axis=1)
    closed[0, :] = closed[-1, :] = closed[:, 0] = closed[:, -1] = False

    # 1. Floodfill exterior ocean (0 -> 2) from all 4 outer corners to seal any tiny interior island holes.
    ext = bytearray(np.where(closed, 1, 0).astype(np.uint8).tobytes())
    _scanline_fill_grid(ext, w, h, ((0, 0), (w - 1, 0), (0, h - 1), (w - 1, h - 1)), 0, 2)
    filled = bytearray(0 if v == 2 else 1 for v in ext)

    # 2. Keep only connected landmass containing main island center + NW/NE islets (drops any stray ocean specks).
    seeds = (
        (max(0, min(w - 1, 1200 // 5)), max(0, min(h - 1, 1200 // 5))),
        (max(0, min(w - 1, 553 // 5)), max(0, min(h - 1, 495 // 5))),
        (max(0, min(w - 1, 1847 // 5)), max(0, min(h - 1, 495 // 5))),
    )
    _scanline_fill_grid(filled, w, h, seeds, 1, 3)
    solid = (np.frombuffer(filled, dtype=np.uint8).reshape((h, w)) == 3).copy()
    if int(solid.sum()) < 1000:
        print(f"[WARN] solid_480 unexpected count={int(solid.sum())}, raw={int(raw.sum())}, closed={int(closed.sum())}, center_rgb={tuple(int(v) for v in small[h//2, w//2])}")
        solid = closed.copy()
    _ARCHIPELAGO_BASE_SOLID_480 = solid
    return solid


def _get_base_shore_distance_480() -> np.ndarray:
    """Returns cached 480x480 float32 distance (in world px) from the base Ocean Archipelago shoreline."""
    global _ARCHIPELAGO_BASE_DIST_480
    if _ARCHIPELAGO_BASE_DIST_480 is None:
        _ARCHIPELAGO_BASE_DIST_480 = _compute_shore_distance_px(_get_base_solid_island_480(), cell_px=5.0)
    return _ARCHIPELAGO_BASE_DIST_480


def _erase_static_backdrop_foam(
    arr_rgb: np.ndarray,
    *,
    raw_era: str = "Cave Era",
    is_snowy: bool = False,
) -> np.ndarray:
    """Replaces frozen static painted white surf rings (and static snow ice floes) outside the island coastline
    with a silky-smooth, era-matched foam-free coastal ocean gradient so live animated waves own every shoreline."""
    re_name = str(raw_era or "Cave Era").strip()
    is_fut = (not is_snowy) and re_name in ("Cyber Age", "Space Age")
    is_ind = (not is_snowy) and re_name == "Industrial Age"
    if is_fut:
        c_shallow = np.array((24.0, 174.0, 210.0), dtype=np.float32)
        c_mid = np.array((11.0, 66.0, 118.0), dtype=np.float32)
        c_deep = np.array((7.0, 26.0, 58.0), dtype=np.float32)
    elif is_snowy:
        c_shallow = np.array((76.0, 198.0, 212.0), dtype=np.float32)
        c_mid = np.array((26.0, 134.0, 158.0), dtype=np.float32)
        c_deep = np.array((16.0, 74.0, 108.0), dtype=np.float32)
    elif is_ind:
        c_shallow = np.array((62.0, 184.0, 192.0), dtype=np.float32)
        c_mid = np.array((22.0, 124.0, 146.0), dtype=np.float32)
        c_deep = np.array((12.0, 74.0, 98.0), dtype=np.float32)
    else:
        c_shallow = np.array((48.0, 208.0, 212.0), dtype=np.float32)
        c_mid = np.array((14.0, 152.0, 174.0), dtype=np.float32)
        c_deep = np.array((10.0, 92.0, 120.0), dtype=np.float32)

    dist_480 = _get_base_shore_distance_480()
    # Upsample smooth float32 distance map to 2400x2400 using exact normalized 16-bit/float32 Pillow resize.
    d_im = Image.fromarray(dist_480).resize((WORLD_SIZE, WORLD_SIZE), Image.Resampling.BILINEAR)
    d_full = np.asarray(d_im, dtype=np.float32)

    # Smooth 3-stop bathymetry gradient: luminous shallow turquoise lagoon -> vibrant mid teal -> deep ocean horizon.
    t_mid = np.clip(d_full / 145.0, 0.0, 1.0) ** 0.85
    t_deep = np.clip((d_full - 115.0) / 310.0, 0.0, 1.0) ** 0.90
    ocean = c_shallow * (1.0 - t_mid[..., None]) + c_mid * t_mid[..., None]
    ocean = ocean * (1.0 - t_deep[..., None]) + c_deep * t_deep[..., None]

    # Subtle cinematic aerial depth darkening near the top horizon (matches original painted backdrops' mood!).
    y_grad = np.linspace(0.84, 1.02, WORLD_SIZE, dtype=np.float32)[:, None, None]
    ocean = np.clip(ocean * y_grad, 0.0, 255.0)

    # Crisp 5px feather right outside the exact dry beach/cliff ink line: 100% preserves beaches, cliffs, icicles & bridges
    # while completely erasing 100% of the static painted white surf foam stripes!
    alpha = np.clip((d_full - 0.5) / 5.0, 0.0, 1.0)[..., None]
    out = arr_rgb.astype(np.float32) * (1.0 - alpha) + ocean * alpha
    return np.clip(out, 0.0, 255.0).astype(np.uint8)


def _build_unified_shore_distance_480(
    *,
    day: int,
    off_island_pts: list[tuple[float, float, float, float]] | None = None,
    cluster_bridges: list[tuple[float, float, float, float]] | None = None,
    link_dist: float = 175.0,
) -> tuple[np.ndarray, np.ndarray]:
    """Builds unified 480x480 `(shore_dist_px, bridge_mask)` combining the main island, NW/NE islets, all unlocked
    expansion islands, and all clustered mini-islands, plus a bridge/pier deck mask that keeps wooden/stone planks dry."""
    solid = _get_base_solid_island_480().copy()
    yy, xx = np.mgrid[0:480, 0:480].astype(np.float32)
    wx = xx * 5.0 + 2.5
    wy = yy * 5.0 + 2.5
    bridge_mask = np.zeros((480, 480), dtype=bool)

    # 1. Expansion island sandy beach footprints + connecting bridges.
    for _, icx, icy, irx, iry, bx0, by0, bx1, by1 in _archipelago_expansion_islands(day):
        solid |= (((wx - icx) / (irx + 12.0)) ** 2 + ((wy - (icy + 13.0)) / (iry + 17.0)) ** 2 <= 1.0)
        vx, vy = bx1 - bx0, by1 - by0
        s2 = max(1.0, vx * vx + vy * vy)
        pr = np.clip(((wx - bx0) * vx + (wy - by0) * vy) / s2, 0.0, 1.0)
        bridge_mask |= (np.hypot(wx - (bx0 + pr * vx), wy - (by0 + pr * vy)) <= 22.0)

    # 2. Dynamic clustered mini-island beach footprints (single islets + unified organic multi-home clusters).
    if off_island_pts:
        for comp in _cluster_off_island_points(off_island_pts, link_dist=link_dist):
            if len(comp) == 1:
                x, y, rx, ry = comp[0]
                solid |= (((wx - x) / (rx + 6.0)) ** 2 + ((wy - (y + 14.0)) / (ry + 8.0)) ** 2 <= 1.0)
            else:
                for x, y, rx, ry in comp:
                    solid |= (((wx - x) / (rx + 10.0)) ** 2 + ((wy - (y + 16.5)) / (ry + 13.5)) ** 2 <= 1.0)
                for i in range(len(comp)):
                    for j in range(i + 1, len(comp)):
                        p1, p2 = comp[i], comp[j]
                        if math.hypot(p1[0] - p2[0], p1[1] - p2[1]) <= link_dist:
                            vx, vy = p2[0] - p1[0], p2[1] - p1[1]
                            s2 = max(1.0, vx * vx + vy * vy)
                            pr = np.clip(((wx - p1[0]) * vx + (wy - (p1[1] + 8.0)) * vy) / s2, 0.0, 1.0)
                            solid |= (np.hypot(wx - (p1[0] + pr * vx), wy - (p1[1] + 8.0 + pr * vy)) <= 37.0)

    # 3. Cluster footbridges + south harbor dock pier so waves wash naturally under piers/decks.
    for sx0, sy0, sx1, sy1 in (cluster_bridges or ()):
        vx, vy = sx1 - sx0, sy1 - sy0
        s2 = max(1.0, vx * vx + vy * vy)
        pr = np.clip(((wx - sx0) * vx + (wy - sy0) * vy) / s2, 0.0, 1.0)
        bridge_mask |= (np.hypot(wx - (sx0 + pr * vx), wy - (sy0 + pr * vy)) <= 16.0)
    if day >= 2:
        bridge_mask |= (wx >= 1005.0) & (wx <= 1110.0) & (wy >= 1715.0) & (wy <= 1835.0)

    return _compute_shore_distance_px(solid, cell_px=5.0), bridge_mask


def _get_archipelago_land_mask(day: int = 1) -> np.ndarray | None:
    """Returns a fast 240x240 (10px/cell) boolean mask of interior dry grass on the main island + unlocked expansion islands."""
    global _ARCHIPELAGO_LAND_MASK
    if not _has_ocean_archipelago_backdrops():
        return None
    tier = _archipelago_expansion_tier(int(day))
    cached = _ARCHIPELAGO_LAND_MASKS.get(tier)
    if cached is not None:
        return cached
    raw_grass, _ = _get_base_raw_land_240()
    # 2-cell (20px) interior erosion keeps tree trunks, house walls & walking feet comfortably inside cliff rims.
    eroded = raw_grass.copy()
    for dy_e in (-2, -1, 0, 1, 2):
        for dx_e in (-2, -1, 0, 1, 2):
            if dx_e == 0 and dy_e == 0:
                continue
            eroded &= np.roll(np.roll(raw_grass, dy_e, axis=0), dx_e, axis=1)
    # Union with interior solid grass of every era-unlocked expansion island (22px inset from cliff rim).
    if tier > 0:
        yy, xx = np.mgrid[0:240, 0:240].astype(np.float32)
        wx_g = xx * 10.0 + 5.0
        wy_g = yy * 10.0 + 5.0
        for _, icx, icy, irx, iry, bx0, by0, bx1, by1 in _archipelago_expansion_islands(tier):
            in_isl = ((wx_g - icx) / max(30.0, irx - 24.0)) ** 2 + ((wy_g - icy) / max(30.0, iry - 22.0)) ** 2 <= 1.0
            eroded |= in_isl
            # Add narrow dry connecting bridge corridor so walkers can safely stay on the bridge deck.
            vx, vy = bx1 - bx0, by1 - by0
            seg_len2 = max(1.0, vx * vx + vy * vy)
            proj = np.clip(((wx_g - bx0) * vx + (wy_g - by0) * vy) / seg_len2, 0.0, 1.0)
            dist_b = np.hypot(wx_g - (bx0 + proj * vx), wy_g - (by0 + proj * vy))
            eroded |= (dist_b <= 14.0)
    eroded[:2, :] = False
    eroded[-2:, :] = False
    eroded[:, :2] = False
    eroded[:, -2:] = False
    _ARCHIPELAGO_LAND_MASKS[tier] = eroded
    if tier == 0:
        _ARCHIPELAGO_LAND_MASK = eroded
    return eroded


def _get_archipelago_water_mask(day: int = 1) -> np.ndarray | None:
    """Returns a fast 240x240 (10px/cell) boolean mask of guaranteed open ocean water (excludes islands, beaches & cliffs)."""
    if not _has_ocean_archipelago_backdrops():
        return None
    tier = _archipelago_expansion_tier(int(day))
    cached = _ARCHIPELAGO_WATER_MASKS.get(tier)
    if cached is not None:
        return cached
    _, non_ocean = _get_base_raw_land_240()
    blocked = non_ocean.copy()
    yy, xx = np.mgrid[0:240, 0:240].astype(np.float32)
    wx_g = xx * 10.0 + 5.0
    wy_g = yy * 10.0 + 5.0
    for _, icx, icy, irx, iry, bx0, by0, bx1, by1 in _archipelago_expansion_islands(tier):
        in_buf = ((wx_g - icx) / (irx + 42.0)) ** 2 + ((wy_g - icy) / (iry + 48.0)) ** 2 <= 1.0
        blocked |= in_buf
        vx, vy = bx1 - bx0, by1 - by0
        seg_len2 = max(1.0, vx * vx + vy * vy)
        proj = np.clip(((wx_g - bx0) * vx + (wy_g - by0) * vy) / seg_len2, 0.0, 1.0)
        dist_b = np.hypot(wx_g - (bx0 + proj * vx), wy_g - (by0 + proj * vy))
        blocked |= (dist_b <= 34.0)
    # Dilate blocked land/sand by 2 cells (20px) so waves & fishing boats never clip a beach or cliff!
    dil = blocked.copy()
    for dy_e in (-2, -1, 0, 1, 2):
        for dx_e in (-2, -1, 0, 1, 2):
            if dx_e == 0 and dy_e == 0:
                continue
            dil |= np.roll(np.roll(blocked, dy_e, axis=0), dx_e, axis=1)
    # Keep harbor dock pier footprint & sandy lighthouse point blocked from stray wave crests/boats.
    dil |= (wx_g >= 985) & (wx_g <= 1125) & (wy_g >= 1720) & (wy_g <= 1855)
    dil |= (wx_g >= 1235) & (wx_g <= 1430) & (wy_g >= 1715) & (wy_g <= 1965)
    water = ~dil
    _ARCHIPELAGO_WATER_MASKS[tier] = water
    return water


def _is_on_archipelago_land(mask: np.ndarray | None, x: float, y: float) -> bool:
    """Fast O(1) test checking whether world coordinate `(x, y)` sits inside the provided 240x240 boolean mask."""
    if mask is None:
        return True
    ix = int(x) // 10
    iy = int(y) // 10
    h_m, w_m = mask.shape
    if ix < 0 or iy < 0 or ix >= w_m or iy >= h_m:
        return False
    return bool(mask[iy, ix])


def _clamp_to_archipelago_land(
    mask: np.ndarray | None,
    x: float,
    y: float,
    *,
    day: int = 1,
    fallback_x: float = float(PLAZA_X),
    fallback_y: float = float(PLAZA_Y),
) -> tuple[float, float]:
    """Pulls `(x, y)` inward to the nearest dry interior pixel on the main island or unlocked satellite islet."""
    if mask is None or _is_on_archipelago_land(mask, x, y):
        return (float(x), float(y))
    anchors: list[tuple[float, float]] = [(float(PLAZA_X), float(PLAZA_Y)), (553.0, 534.0), (1847.0, 534.0)]
    for _, icx, icy, *_ in _archipelago_expansion_islands(day):
        anchors.append((icx, icy))
    # Prefer pulling toward the nearest valid island center so islet residents stay on their own islet.
    anchors.sort(key=lambda pt: (pt[0] - x) ** 2 + (pt[1] - y) ** 2)
    for ax, ay in anchors[:2]:
        for step in range(1, 28):
            frac = step / 27.0
            cx = x + (ax - x) * frac
            cy = y + (ay - y) * frac
            if _is_on_archipelago_land(mask, cx, cy):
                # Step 1 tick further inward for clean toe/shadow clearance off the cliff lip.
                frac2 = min(1.0, (step + 1) / 27.0)
                nx, ny = x + (ax - x) * frac2, y + (ay - y) * frac2
                return (nx, ny) if _is_on_archipelago_land(mask, nx, ny) else (cx, cy)
    if _is_on_archipelago_land(mask, fallback_x, fallback_y):
        return (float(fallback_x), float(fallback_y))
    return (float(PLAZA_X), float(PLAZA_Y + 95.0))


def _path_stays_on_land(mask: np.ndarray | None, path: list[tuple[float, float]]) -> bool:
    """Returns True only if EVERY sampled step along polyline `path` remains strictly on dry `mask` pixels."""
    if mask is None or not path:
        return True
    for i in range(len(path)):
        px, py = path[i]
        if not _is_on_archipelago_land(mask, px, py):
            return False
        if i + 1 < len(path):
            nx, ny = path[i + 1]
            dist = math.hypot(nx - px, ny - py)
            subs = max(1, int(dist / 16.0))
            for k in range(1, subs):
                f = k / float(subs)
                if not _is_on_archipelago_land(mask, px + (nx - px) * f, py + (ny - py) * f):
                    return False
    return True


def _archipelago_terrain_colors(raw_era: str, is_snowy: bool) -> dict[str, tuple[int, int, int]]:
    re_name = str(raw_era or "Cave Era").strip()
    if is_snowy:
        return {
            "shallow": (84, 198, 218),
            "sand": (212, 232, 244),
            "cliff_a": (106, 122, 138),
            "cliff_b": (78, 92, 108),
            "grass_a": (232, 244, 254),
            "grass_b": (204, 226, 244),
            "tuft": (166, 196, 220),
            "rim": (34, 44, 56),
            "foam": (244, 252, 255),
            "neon": (140, 234, 255),
        }
    if re_name in ("Cyber Age", "Space Age"):
        return {
            "shallow": (26, 134, 174),
            "sand": (164, 186, 202),
            "cliff_a": (62, 82, 102),
            "cliff_b": (38, 52, 68),
            "grass_a": (104, 146, 152),
            "grass_b": (82, 120, 132),
            "tuft": (66, 102, 114),
            "rim": (20, 30, 42),
            "foam": (108, 246, 255),
            "neon": (78, 242, 255),
        }
    return {
        "shallow": (48, 210, 214),
        "sand": (244, 206, 128),
        "cliff_a": (152, 108, 66),
        "cliff_b": (116, 78, 44),
        "grass_a": (156, 202, 68),
        "grass_b": (132, 178, 56),
        "tuft": (86, 128, 36),
        "rim": (36, 28, 22),
        "foam": (244, 253, 255),
        "neon": (255, 220, 120),
    }


def _draw_mini_island_pad(
    draw: ImageDraw.ImageDraw,
    x: float,
    y: float,
    *,
    raw_era: str = "Cave Era",
    is_snowy: bool = False,
    rx: float = 56.0,
    ry: float = 38.0,
) -> None:
    """Draws a charming hand-inked green mini-island patch beneath any structure placed beyond the main coastline."""
    c = _archipelago_terrain_colors(raw_era, is_snowy)
    is_fut = (not is_snowy) and str(raw_era).strip() in ("Cyber Age", "Space Age")
    cy = y + 8.0
    # Shallow turquoise glow (live animated white surf waves wrap this islet per frame)
    draw.ellipse((x - rx - 22, cy - ry - 14, x + rx + 22, cy + ry + 28), fill=(*c["shallow"], 125))
    # Golden sandy rim (or snow/slate coastal apron)
    draw.ellipse((x - rx - 6, cy - ry - 2, x + rx + 6, cy + ry + 14), fill=c["sand"], outline=c["rim"], width=2)
    # Chunky 2.5D earthen cliff wall drop skirt
    draw.ellipse((x - rx, cy - ry + 8, x + rx, cy + ry + 10), fill=c["cliff_b"], outline=c["rim"], width=2)
    draw.rectangle((x - rx, cy, x + rx, cy + 8), fill=c["cliff_a"])
    # Lush sunlit grass top matching the painted Ocean Archipelago palette!
    draw.ellipse((x - rx, cy - ry, x + rx, cy + ry), fill=c["grass_b"], outline=c["rim"], width=2)
    draw.ellipse((x - rx * 0.84, cy - ry * 0.84, x + rx * 0.78, cy + ry * 0.72), fill=c["grass_a"])
    if is_fut:
        draw.arc((x - rx + 2, cy - ry + 2, x + rx - 2, cy + ry + 4), 12, 168, fill=(*c["neon"], 210), width=2)


def _draw_mini_island_pad_screen(
    draw: ImageDraw.ImageDraw,
    sx: float,
    sy: float,
    zoom: float,
    *,
    raw_era: str = "Cave Era",
    is_snowy: bool = False,
    rx: float = 56.0,
    ry: float = 38.0,
) -> None:
    """Screen-space version of `_draw_mini_island_pad` for dynamic popping/upgrading homes."""
    c = _archipelago_terrain_colors(raw_era, is_snowy)
    is_fut = (not is_snowy) and str(raw_era).strip() in ("Cyber Age", "Space Age")
    rx_s, ry_s = rx * zoom, ry * zoom
    cy = sy + 8.0 * zoom
    ow = max(1, int(round(2.0 * zoom)))
    draw.ellipse((sx - rx_s - 18 * zoom, cy - ry_s - 10 * zoom, sx + rx_s + 18 * zoom, cy + ry_s + 22 * zoom), fill=(*c["shallow"], 110))
    draw.ellipse((sx - rx_s - 10 * zoom, cy - ry_s - 5 * zoom, sx + rx_s + 10 * zoom, cy + ry_s + 16 * zoom), outline=(*c["foam"], 215), width=max(2, int(2.6 * zoom)))
    draw.ellipse((sx - rx_s - 5 * zoom, cy - ry_s - 2 * zoom, sx + rx_s + 5 * zoom, cy + ry_s + 12 * zoom), fill=c["sand"], outline=c["rim"], width=ow)
    draw.ellipse((sx - rx_s, cy - ry_s + 7 * zoom, sx + rx_s, cy + ry_s + 9 * zoom), fill=c["cliff_b"], outline=c["rim"], width=ow)
    draw.ellipse((sx - rx_s, cy - ry_s, sx + rx_s, cy + ry_s), fill=c["grass_b"], outline=c["rim"], width=ow)
    draw.ellipse((sx - rx_s * 0.84, cy - ry_s * 0.84, sx + rx_s * 0.78, cy + ry_s * 0.72), fill=c["grass_a"])
    if is_fut:
        draw.arc((sx - rx_s + 2, cy - ry_s + 2, sx + rx_s - 2, cy + ry_s + 3), 12, 168, fill=(*c["neon"], 210), width=max(1, int(2.0 * zoom)))


def _draw_archipelago_bridge_span(
    draw: ImageDraw.ImageDraw,
    bx0: float,
    by0: float,
    bx1: float,
    by1: float,
    *,
    raw_era: str,
    is_snowy: bool,
    width_half: float = 24.0,
    draw_lanterns: bool = True,
) -> None:
    """Draws an era-styled arched causeway bridge with side parapets, planks/cobbles, shore abutments & warm lanterns."""
    re_name = str(raw_era or "Cave Era").strip()
    c = _archipelago_terrain_colors(re_name, is_snowy)
    is_fut = (not is_snowy) and re_name in ("Cyber Age", "Space Age")
    if is_fut:
        br_deck, br_rail, br_trim, post_c = (88, 114, 134), (42, 58, 76), c["neon"], (68, 236, 255)
    elif re_name in ("Modern Age", "Solarpunk Age"):
        br_deck, br_rail, br_trim = (212, 218, 222), (118, 128, 136), (112, 218, 148) if re_name == "Solarpunk Age" else (246, 206, 78)
        post_c = (94, 108, 118)
    elif re_name == "Industrial Age":
        br_deck, br_rail, br_trim, post_c = (128, 118, 108), (68, 62, 58), (186, 146, 86), (52, 52, 58)
    elif re_name in ("Medieval Age", "Renaissance"):
        br_deck, br_rail, br_trim, post_c = (212, 198, 174), (124, 112, 96), (188, 168, 138), (146, 134, 114)
    else:
        br_deck, br_rail, br_trim, post_c = (196, 146, 88), (112, 74, 38), (222, 182, 124), (102, 66, 32)

    dx, dy = bx1 - bx0, by1 - by0
    ln = max(1.0, math.hypot(dx, dy))
    nx, ny = -dy / ln, dx / ln
    w_h = float(width_half)
    # Soft underwater drop shadow
    draw.polygon(
        [
            (bx0 + nx * (w_h + 6), by0 + ny * (w_h + 6) + 13),
            (bx1 + nx * (w_h + 6), by1 + ny * (w_h + 6) + 13),
            (bx1 - nx * (w_h + 6), by1 - ny * (w_h + 6) + 13),
            (bx0 - nx * (w_h + 6), by0 - ny * (w_h + 6) + 13),
        ],
        fill=(10, 44, 58, 86),
    )
    # Side parapet wall thickness + deck surface
    draw.polygon(
        [
            (bx0 + nx * (w_h + 4), by0 + ny * (w_h + 4)),
            (bx1 + nx * (w_h + 4), by1 + ny * (w_h + 4)),
            (bx1 - nx * (w_h + 4), by1 - ny * (w_h + 4)),
            (bx0 - nx * (w_h + 4), by0 - ny * (w_h + 4)),
        ],
        fill=br_rail, outline=c["rim"], width=3,
    )
    draw.polygon(
        [
            (bx0 + nx * (w_h - 4), by0 + ny * (w_h - 4)),
            (bx1 + nx * (w_h - 4), by1 + ny * (w_h - 4)),
            (bx1 - nx * (w_h - 4), by1 - ny * (w_h - 4)),
            (bx0 - nx * (w_h - 4), by0 - ny * (w_h - 4)),
        ],
        fill=br_deck,
    )
    draw.line((bx0, by0, bx1, by1), fill=(*br_trim, 190), width=3)
    steps_b = max(3, int(ln / 22.0))
    for kb in range(1, steps_b):
        fb = kb / float(steps_b)
        px_b, py_b = bx0 + dx * fb, by0 + dy * fb
        draw.line((px_b - nx * (w_h - 5), py_b - ny * (w_h - 5), px_b + nx * (w_h - 5), py_b + ny * (w_h - 5)), fill=(*c["rim"], 72), width=2)
    # Intermediate railing posts along long bridges
    for post_f in (0.25, 0.50, 0.75) if ln >= 140.0 else (0.50,):
        px_p, py_p = bx0 + dx * post_f, by0 + dy * post_f
        for sgn in (-1.0, 1.0):
            ex, ey = px_p + sgn * nx * (w_h + 1), py_p + sgn * ny * (w_h + 1)
            draw.ellipse((ex - 4.5, ey - 4.5, ex + 4.5, ey + 4.5), fill=post_c, outline=c["rim"], width=2)
    if draw_lanterns:
        # Solid corner stone/timber shore abutment pillars + warm glowing lantern orbs at both bridge entrances!
        lamp_c = (118, 250, 255, 250) if is_fut else (255, 228, 120, 245)
        for ex_b, ey_b in ((bx0 + dx * 0.08, by0 + dy * 0.08), (bx1 - dx * 0.08, by1 - dy * 0.08)):
            for sgn in (-1.0, 1.0):
                px_l, py_l = ex_b + sgn * nx * (w_h + 3), ey_b + sgn * ny * (w_h + 3)
                draw.ellipse((px_l - 7, py_l - 7, px_l + 7, py_l + 7), fill=post_c, outline=c["rim"], width=2)
                draw.ellipse((px_l - 3.2, py_l - 3.2, px_l + 3.2, py_l + 3.2), fill=lamp_c)


def _cluster_off_island_points(
    pts: list[tuple[float, float, float, float]],
    *,
    link_dist: float = 175.0,
) -> list[list[tuple[float, float, float, float]]]:
    """Single-linkage BFS spatial clustering grouping nearby off-island structures into cohesive mini-island clusters."""
    n = len(pts)
    visited = [False] * n
    clusters: list[list[tuple[float, float, float, float]]] = []
    d2_max = link_dist * link_dist
    for i in range(n):
        if visited[i]:
            continue
        comp: list[tuple[float, float, float, float]] = []
        queue = [i]
        visited[i] = True
        while queue:
            cur = queue.pop()
            comp.append(pts[cur])
            cx, cy = pts[cur][0], pts[cur][1]
            for j in range(n):
                if visited[j]:
                    continue
                dx = pts[j][0] - cx
                dy = pts[j][1] - cy
                if dx * dx + dy * dy <= d2_max:
                    visited[j] = True
                    queue.append(j)
        clusters.append(comp)
    return clusters


def _build_and_draw_clustered_mini_islands(
    draw: ImageDraw.ImageDraw,
    off_island_pts: list[tuple[float, float, float, float]],
    *,
    base_land_mask: np.ndarray,
    base_water_mask: np.ndarray | None,
    day: int,
    raw_era: str,
    is_snowy: bool,
    link_dist: float = 175.0,
    out_bridges: list[tuple[float, float, float, float]] | None = None,
) -> tuple[np.ndarray, np.ndarray | None]:
    """Renders nearby off-island homes (`cluster >= 2`) as unified lush organic grassy mini-islands with merged
    shorelines, cozy internal footpaths, wildflowers & grounded arched bridges; isolated single homes (`== 1`)
    get a clean slim grassy rock islet (never polka-dot brown soil discs!). Returns updated `(land_mask, water_mask)`."""
    upd_land = base_land_mask.copy()
    upd_water = base_water_mask.copy() if base_water_mask is not None else None
    if not off_island_pts:
        return upd_land, upd_water

    re_name = str(raw_era or "Cave Era").strip()
    c = _archipelago_terrain_colors(re_name, is_snowy)
    is_fut = (not is_snowy) and re_name in ("Cyber Age", "Space Age")
    clusters = _cluster_off_island_points(off_island_pts, link_dist=link_dist)

    yy, xx = np.mgrid[0:240, 0:240].astype(np.float32)
    wx_g = xx * 10.0 + 5.0
    wy_g = yy * 10.0 + 5.0

    # Collect pre-existing dry shore anchors for automatic short footbridges from each cluster island.
    base_ys, base_xs = np.where(base_land_mask)
    shore_pts_x = base_xs.astype(np.float32) * 10.0 + 5.0
    shore_pts_y = base_ys.astype(np.float32) * 10.0 + 5.0

    bridge_spans_to_draw: list[tuple[float, float, float, float]] = []

    for c_idx, comp in enumerate(clusters):
        if len(comp) == 1:
            # Truly ISOLATED single home (zero nearby neighbors within 175px): clean slim grassy rock islet!
            x, y, rx, ry = comp[0]
            srx = max(46.0, rx * 0.84)
            sry = max(32.0, ry * 0.82)
            cy = y + 6.0
            draw.ellipse((x - srx - 18, cy - sry - 12, x + srx + 18, cy + sry + 22), fill=(*c["shallow"], 115))
            draw.ellipse((x - srx - 10, cy - sry - 6, x + srx + 10, cy + sry + 15), outline=(*c["foam"], 215), width=3)
            # Soft thin sandy rim + subtle cliff bevel (no ugly thick brown ring!)
            draw.ellipse((x - srx - 4, cy - sry - 1, x + srx + 4, cy + sry + 11), fill=c["sand"], outline=c["rim"], width=2)
            draw.ellipse((x - srx, cy - sry + 5, x + srx, cy + sry + 7), fill=c["cliff_a"], outline=c["rim"], width=2)
            draw.ellipse((x - srx, cy - sry, x + srx, cy + sry), fill=c["grass_b"], outline=c["rim"], width=2)
            draw.ellipse((x - srx * 0.86, cy - sry * 0.84, x + srx * 0.82, cy + sry * 0.74), fill=c["grass_a"])
            if upd_water is not None:
                upd_water &= (((wx_g - x) / (srx + 26.0)) ** 2 + ((wy_g - cy) / (sry + 28.0)) ** 2 > 1.0)
            continue

        # CLUSTER OF >= 2 NEARBY HOMES -> ONE UNIFIED, SEAMLESS, LUSH ORGANIC MINI-ISLAND!
        # Find neighbor links inside cluster so adjacent homes merge with smooth organic curved land necks.
        edges: list[tuple[tuple[float, float, float, float], tuple[float, float, float, float]]] = []
        for i in range(len(comp)):
            for j in range(i + 1, len(comp)):
                d_ij = math.hypot(comp[i][0] - comp[j][0], comp[i][1] - comp[j][1])
                if d_ij <= link_dist:
                    edges.append((comp[i], comp[j]))

        # Layer 1: Unified shallow turquoise lagoon halo
        for x, y, rx, ry in comp:
            cy = y + 8.0
            draw.ellipse((x - rx - 38, cy - ry - 28, x + rx + 38, cy + ry + 48), fill=(*c["shallow"], 118))
        for p1, p2 in edges:
            draw.line((p1[0], p1[1] + 8, p2[0], p2[1] + 8), fill=(*c["shallow"], 118), width=118)

        # Layer 2: Soft inner shallow turquoise lagoon halo (live inward-rolling white surf waves render per frame!)
        for x, y, rx, ry in comp:
            cy = y + 8.0
            draw.ellipse((x - rx - 22, cy - ry - 15, x + rx + 22, cy + ry + 33), fill=(*c["shallow"], 145))
        for p1, p2 in edges:
            draw.line((p1[0], p1[1] + 8, p2[0], p2[1] + 8), fill=(*c["shallow"], 145), width=90)

        # Layer 3: Unified warm golden sandy beach rim (no interior seams!)
        for x, y, rx, ry in comp:
            cy = y + 8.0
            draw.ellipse((x - rx - 10, cy - ry - 5, x + rx + 10, cy + ry + 22), fill=c["sand"])
        for p1, p2 in edges:
            draw.line((p1[0], p1[1] + 8, p2[0], p2[1] + 8), fill=c["sand"], width=74)

        # Layer 4: Unified chunky 2.5D earthen/titanium cliff wall drop skirt
        for x, y, rx, ry in comp:
            cy = y + 8.0
            draw.ellipse((x - rx - 2, cy - ry + 11, x + rx + 2, cy + ry + 16), fill=c["cliff_b"])
            draw.ellipse((x - rx, cy - ry + 6, x + rx, cy + ry + 12), fill=c["cliff_a"])
        for p1, p2 in edges:
            draw.line((p1[0], p1[1] + 18, p2[0], p2[1] + 18), fill=c["cliff_b"], width=66)
            draw.line((p1[0], p1[1] + 13, p2[0], p2[1] + 13), fill=c["cliff_a"], width=64)

        # Layer 5: Dark ink outer meadow contour + ONE seamless continuous sunlit emerald meadow!
        for x, y, rx, ry in comp:
            cy = y + 6.0
            draw.ellipse((x - rx - 2, cy - ry - 2, x + rx + 2, cy + ry + 2), fill=c["rim"])
        for p1, p2 in edges:
            draw.line((p1[0], p1[1] + 6, p2[0], p2[1] + 6), fill=c["rim"], width=64)
        for x, y, rx, ry in comp:
            cy = y + 6.0
            draw.ellipse((x - rx, cy - ry, x + rx, cy + ry), fill=c["grass_b"])
        for p1, p2 in edges:
            draw.line((p1[0], p1[1] + 6, p2[0], p2[1] + 6), fill=c["grass_b"], width=60)
        for x, y, rx, ry in comp:
            cy = y + 4.0
            draw.ellipse((x - rx * 0.88, cy - ry * 0.86, x + rx * 0.84, cy + ry * 0.78), fill=c["grass_a"])
        for p1, p2 in edges:
            draw.line((p1[0], p1[1] + 4, p2[0], p2[1] + 4), fill=c["grass_a"], width=48)
        if is_fut:
            for x, y, rx, ry in comp:
                draw.arc((x - rx + 2, y + 6 - ry + 2, x + rx - 2, y + 6 + ry + 2), 12, 168, fill=(*c["neon"], 165), width=2)

        # Layer 6: Cozy internal curved stone/sand footpaths linking clustered homes + wildflowers/grass tufts!
        path_col = (106, 178, 198, 145) if is_fut else ((206, 224, 238, 145) if is_snowy else (228, 212, 172, 155))
        for p1, p2 in edges:
            if math.hypot(p1[0] - p2[0], p1[1] - p2[1]) <= 145.0:
                draw.line((p1[0], p1[1] + 10, p2[0], p2[1] + 10), fill=path_col, width=10)
        flower_cols = ((255, 248, 220), (255, 214, 76), (255, 148, 162))
        for k_p, (x, y, rx, ry) in enumerate(comp[::max(1, len(comp) // 6)]):
            tx_f = x + (-1 if k_p % 2 == 0 else 1) * rx * 0.56
            ty_f = y + 4.0 + (-1 if (k_p + c_idx) % 2 == 0 else 1) * ry * 0.42
            draw.line((tx_f, ty_f, tx_f - 3, ty_f - 6), fill=c["tuft"], width=2)
            draw.line((tx_f, ty_f, tx_f + 3, ty_f - 5), fill=c["tuft"], width=2)
            if not is_snowy and not is_fut:
                fc = flower_cols[(k_p + c_idx) % len(flower_cols)]
                draw.ellipse((tx_f + 4, ty_f - 4, tx_f + 9, ty_f + 1), fill=fc)

        # Update land & water masks so ocean waves stay off the cluster island AND cluster neighbors can stroll together!
        for x, y, rx, ry in comp:
            cy = y + 6.0
            upd_land |= (((wx_g - x) / max(24.0, rx - 14.0)) ** 2 + ((wy_g - cy) / max(18.0, ry - 12.0)) ** 2 <= 1.0)
            if upd_water is not None:
                upd_water &= (((wx_g - x) / (rx + 30.0)) ** 2 + ((wy_g - cy) / (ry + 36.0)) ** 2 > 1.0)
        for p1, p2 in edges:
            vx, vy = p2[0] - p1[0], p2[1] - p1[1]
            s2 = max(1.0, vx * vx + vy * vy)
            pr = np.clip(((wx_g - p1[0]) * vx + (wy_g - (p1[1] + 6)) * vy) / s2, 0.0, 1.0)
            dist_e = np.hypot(wx_g - (p1[0] + pr * vx), wy_g - (p1[1] + 6 + pr * vy))
            upd_land |= (dist_e <= 20.0)
            if upd_water is not None:
                upd_water &= (dist_e > 48.0)

        # Queue 1 clean short arched footbridge connecting this cluster mini-island to the nearest dry shore!
        if len(shore_pts_x) > 0:
            best_d = 1e9
            best_pair: tuple[float, float, float, float] | None = None
            for px_c, py_c, *_ in comp:
                d2_arr = (shore_pts_x - px_c) ** 2 + (shore_pts_y - py_c) ** 2
                mi = int(np.argmin(d2_arr))
                d_val = float(math.sqrt(float(d2_arr[mi])))
                if d_val < best_d:
                    best_d = d_val
                    best_pair = (float(shore_pts_x[mi]), float(shore_pts_y[mi]), px_c, py_c)
            if best_pair is not None and 52.0 <= best_d <= 255.0:
                sx0, sy0, sx1, sy1 = best_pair
                mid_x, mid_y = 0.5 * (sx0 + sx1), 0.5 * (sy0 + sy1)
                # Keep the south harbor & lighthouse bay pristine!
                if not (940.0 <= mid_x <= 1465.0 and 1690.0 <= mid_y <= 2030.0):
                    bridge_spans_to_draw.append(best_pair)

    # Draw queued cluster footbridges solidly anchored on top of both grass shores (capped at 6 so water stays open).
    drawn_bridges = bridge_spans_to_draw[:6]
    if out_bridges is not None:
        out_bridges.extend(drawn_bridges)
    for sx0, sy0, sx1, sy1 in drawn_bridges:
        _draw_archipelago_bridge_span(draw, sx0, sy0, sx1, sy1, raw_era=re_name, is_snowy=is_snowy, width_half=14.0, draw_lanterns=False)
        if upd_water is not None:
            vx, vy = sx1 - sx0, sy1 - sy0
            s2 = max(1.0, vx * vx + vy * vy)
            pr = np.clip(((wx_g - sx0) * vx + (wy_g - sy0) * vy) / s2, 0.0, 1.0)
            upd_water &= (np.hypot(wx_g - (sx0 + pr * vx), wy_g - (sy0 + pr * vy)) > 26.0)

    return upd_land, upd_water


def _draw_expansion_islands_and_bridges(
    draw: ImageDraw.ImageDraw,
    *,
    day: int,
    raw_era: str,
    is_snowy: bool,
) -> None:
    """Draws era-unlocked bridged satellite islands surrounding the central island in matching storybook hand-inked style."""
    islands = _archipelago_expansion_islands(day)
    if not islands:
        return
    re_name = str(raw_era or "Cave Era").strip()
    c = _archipelago_terrain_colors(re_name, is_snowy)
    is_fut = (not is_snowy) and re_name in ("Cyber Age", "Space Age")

    # 1. Soft shallow turquoise lagoon halos (live inward-rolling white surf waves render per frame!).
    for _, icx, icy, irx, iry, *_ in islands:
        draw.ellipse((icx - irx - 62, icy - iry - 46, icx + irx + 62, icy + iry + 72), fill=(*c["shallow"], 82))
        draw.ellipse((icx - irx - 36, icy - iry - 24, icx + irx + 36, icy + iry + 48), fill=(*c["shallow"], 132))

    # 2. Sculpted sandy beach, chunky 2.5D earthen cliff wall, and sunlit grass top for every unlocked island!
    for idx_i, (_, icx, icy, irx, iry, *_) in enumerate(islands):
        draw.ellipse((icx - irx - 12, icy - iry - 4, icx + irx + 12, icy + iry + 30), fill=c["sand"], outline=c["rim"], width=3)
        draw.ellipse((icx - irx, icy - iry + 20, icx + irx, icy + iry + 24), fill=c["cliff_b"], outline=c["rim"], width=3)
        draw.rectangle((icx - irx, icy, icx + irx, icy + 20), fill=c["cliff_a"])
        for k_cl in range(-4, 5):
            cl_x = icx + k_cl * (irx * 0.19)
            frac_x = (cl_x - icx) / max(1.0, irx)
            if abs(frac_x) >= 0.94:
                continue
            cl_y = icy + iry * math.sqrt(max(0.0, 1.0 - frac_x * frac_x))
            draw.line((cl_x, cl_y - 2, cl_x, cl_y + 19), fill=(*c["rim"], 125), width=2)
            if is_snowy and k_cl % 2 == 0:
                draw.polygon([(cl_x - 5, cl_y), (cl_x + 5, cl_y), (cl_x, cl_y + 13)], fill=(238, 248, 255), outline=c["rim"], width=1)
        draw.ellipse((icx - irx, icy - iry, icx + irx, icy + iry), fill=c["grass_b"], outline=c["rim"], width=3)
        draw.ellipse((icx - irx * 0.86, icy - iry * 0.86, icx + irx * 0.78, icy + iry * 0.76), fill=c["grass_a"])
        if is_fut:
            draw.arc((icx - irx + 3, icy - iry + 4, icx + irx - 3, icy + iry + 8), 8, 172, fill=(*c["neon"], 225), width=4)
        for k_t in range(7):
            ang_t = (idx_i * 1.3 + k_t * 0.92) % (2.0 * math.pi)
            rr_t = 0.35 + (k_t % 3) * 0.19
            tx_i = icx + math.cos(ang_t) * irx * rr_t
            ty_i = icy + math.sin(ang_t) * iry * rr_t
            draw.line((tx_i, ty_i, tx_i - 4, ty_i - 7), fill=c["tuft"], width=2)
            draw.line((tx_i, ty_i, tx_i, ty_i - 8), fill=c["tuft"], width=2)
            draw.line((tx_i, ty_i, tx_i + 4, ty_i - 6), fill=c["tuft"], width=2)

    # 3. Grounded era-styled connecting bridges anchored solidly ON TOP of both grass rims with stone abutments & warm lanterns!
    for _, _, _, _, _, bx0, by0, bx1, by1 in islands:
        _draw_archipelago_bridge_span(draw, bx0, by0, bx1, by1, raw_era=re_name, is_snowy=is_snowy, width_half=24.0, draw_lanterns=True)


def _draw_archipelago_harbor_dock(
    draw: ImageDraw.ImageDraw,
    raw_era: str,
    pal: dict[str, Any],
    *,
    is_snowy: bool = False,
    is_flooded: bool = False,
) -> None:
    """Draws a grounded, chibi-proportioned hand-inked harbor port anchored flush onto the painted southern sandy beach
    with a promenade walkway to the south road, era-evolving boathouse shed, mooring bollards & vessel."""
    re_name = str(raw_era or "Cave Era").strip()
    a = 185 if is_flooded else 255
    ink = (30, 27, 24, a)
    px, py = 1038.0, 1720.0  # Anchored squarely on dry golden sandy beach (extends out to y=1818)
    jx, jy = 1268.0, 1720.0  # Right sandy jetty anchored flush on dry sand (clear of lighthouse at 1376, 1918)

    if re_name == "Cave Era":
        rock_c = (196, 214, 228, a) if is_snowy else (136, 130, 118, a)
        rock_d = (146, 168, 186, a) if is_snowy else (104, 98, 88, a)
        for ox, oy, rx, ry in ((-18, 30, 16, 9), (4, 38, 20, 11), (24, 34, 14, 8), (-4, 50, 13, 7)):
            draw.ellipse((px + ox - rx, py + oy - ry, px + ox + rx, py + oy + ry), fill=rock_c, outline=ink, width=2)
            draw.ellipse((px + ox - rx * 0.7, py + oy - ry * 0.4, px + ox + rx * 0.6, py + oy + ry * 0.7), fill=rock_d)
        draw.line((px + 14, py + 42, px + 14, py + 22), fill=(116, 76, 40, a), width=4)
        for ox, oy, rx, ry in ((-10, 30, 13, 7), (10, 34, 14, 8)):
            draw.ellipse((jx + ox - rx, jy + oy - ry, jx + ox + rx, jy + oy + ry), fill=rock_c, outline=ink, width=2)
        return

    if re_name in ("Bronze Age", "Classical Age"):
        deck_c, side_c, post_c, path_c = (186, 136, 80, a), (124, 84, 44, a), (102, 68, 34, a), (214, 188, 136, 215)
        shed_wall, shed_roof = (218, 194, 148, a), (186, 114, 62, a)
    elif re_name in ("Medieval Age", "Renaissance"):
        deck_c, side_c, post_c, path_c = (198, 186, 164, a), (132, 120, 104, a), (108, 76, 42, a), (196, 188, 170, 225)
        shed_wall, shed_roof = (224, 212, 186, a), (168, 62, 52, a)
    elif re_name == "Industrial Age":
        deck_c, side_c, post_c, path_c = (146, 108, 86, a), (88, 62, 52, a), (58, 60, 66, a), (156, 146, 134, 225)
        shed_wall, shed_roof = (162, 86, 72, a), (66, 70, 78, a)
    elif re_name == "Modern Age":
        deck_c, side_c, post_c, path_c = (214, 220, 226, a), (136, 144, 152, a), (218, 68, 56, a), (188, 194, 200, 225)
        shed_wall, shed_roof = (242, 246, 250, a), (38, 128, 210, a)
    else:
        deck_c, side_c, post_c, path_c = (206, 238, 246, a), (48, 92, 118, a), (76, 242, 255, a), (124, 198, 216, 215)
        shed_wall, shed_roof = (224, 244, 250, a), (48, 178, 206, a)

    # Connecting sandy/cobble harbor boardwalk promenade linking both piers cleanly back up to the main island avenue!
    draw.line([(px, py + 4), (1095, 1662), (1200, 1626)], fill=(36, 28, 22, 130), width=28)
    draw.line([(px, py + 4), (1095, 1662), (1200, 1626)], fill=path_c, width=22)
    draw.line([(jx, jy + 4), (1248, 1664), (1200, 1626)], fill=(36, 28, 22, 120), width=20)
    draw.line([(jx, jy + 4), (1248, 1664), (1200, 1626)], fill=path_c, width=14)
    # Stone/timber quay retaining seawall apron right along the beach connecting the foot of the main pier
    draw.rounded_rectangle((px - 58, py - 6, px + 44, py + 16), radius=6, fill=side_c, outline=ink, width=2)
    draw.rounded_rectangle((px - 56, py - 10, px + 42, py + 10), radius=5, fill=deck_c, outline=ink, width=2)

    # Subtle white water-foam ripples lapping around pier pilings
    draw.ellipse((px - 34, py + 70, px + 34, py + 112), outline=(240, 252, 255, 190), width=2)
    draw.ellipse((jx - 22, jy + 44, jx + 22, jy + 72), outline=(240, 252, 255, 175), width=2)

    # Main compact pier (56px wide, anchored at dry sand y=1720 -> water edge y=1818!)
    draw.rounded_rectangle((px - 26, py + 16, px + 30, py + 106), radius=6, fill=(10, 48, 62, 82))
    for plx in (px - 22, px, px + 22):
        draw.rectangle((plx - 3, py + 88, plx + 3, py + 105), fill=side_c, outline=ink, width=1)
    draw.rounded_rectangle((px - 28, py + 4, px + 28, py + 100), radius=5, fill=side_c, outline=ink, width=2)
    draw.rounded_rectangle((px - 28, py, px + 28, py + 92), radius=5, fill=deck_c, outline=ink, width=2)
    for row_y in range(int(py) + 10, int(py) + 88, 11):
        draw.line((px - 25, row_y, px + 25, row_y), fill=(30, 27, 24, 72), width=1)
    # Corner mooring bollards + tiny golden lantern posts at pier entrance
    for bx_p, by_p in ((px - 23, py + 8), (px + 23, py + 8), (px - 23, py + 48), (px + 23, py + 48), (px - 23, py + 84), (px + 23, py + 84)):
        draw.ellipse((bx_p - 4.2, by_p - 4.2, bx_p + 4.2, by_p + 4.2), fill=post_c, outline=ink, width=2)
    for lx_p in (px - 23, px + 23):
        draw.ellipse((lx_p - 2.6, py + 5.4, lx_p + 2.6, py + 10.6), fill=(255, 226, 112, 245))
    # Cute miniature era-evolving Harbor Master's Boathouse shed resting solidly on the sandy quay at `(986, 1708)`!
    sx_h, sy_h = px - 52.0, py - 6.0
    draw.ellipse((sx_h - 24, sy_h + 2, sx_h + 24, sy_h + 15), fill=(20, 26, 18, 72))
    draw.rounded_rectangle((sx_h - 19, sy_h - 18, sx_h + 19, sy_h + 8), radius=3, fill=shed_wall, outline=ink, width=2)
    draw.polygon([(sx_h - 23, sy_h - 16), (sx_h, sy_h - 32), (sx_h + 23, sy_h - 16)], fill=shed_roof, outline=ink, width=2)
    draw.rounded_rectangle((sx_h - 5, sy_h - 4, sx_h + 5, sy_h + 8), radius=2, fill=(92, 62, 34, a), outline=ink, width=1)
    draw.rectangle((sx_h + 8, sy_h - 10, sx_h + 15, sy_h - 3), fill=(255, 224, 116, a), outline=ink, width=1)

    # Tiny stacked cargo props (amphorae / barrels / crates / mini crane / neon trim)
    if re_name in ("Bronze Age", "Classical Age"):
        draw.ellipse((px - 16, py + 24, px - 6, py + 36), fill=(198, 112, 68, a), outline=ink, width=1)
        draw.ellipse((px - 8, py + 27, px + 1, py + 37), fill=(176, 94, 54, a), outline=ink, width=1)
    elif re_name in ("Medieval Age", "Renaissance", "Industrial Age"):
        draw.rounded_rectangle((px - 19, py + 24, px - 7, py + 36), radius=2, fill=(166, 116, 62, a), outline=ink, width=2)
        draw.ellipse((px - 6, py + 26, px + 3, py + 36), fill=(138, 88, 44, a), outline=ink, width=1)
        # Miniature dockside loading boom crane
        cr_c = (72, 74, 82, a) if re_name == "Industrial Age" else (112, 74, 38, a)
        draw.line((px + 14, py + 44, px + 14, py + 20), fill=cr_c, width=4)
        draw.line((px + 14, py + 22, px + 28, py + 30), fill=cr_c, width=3)
        draw.line((px + 27, py + 30, px + 27, py + 42), fill=ink, width=1)
    elif re_name in ("Cyber Age", "Solarpunk Age", "Space Age"):
        draw.line((px - 24, py + 4, px - 24, py + 88), fill=(82, 246, 255, 220), width=2)
        draw.line((px + 24, py + 4, px + 24, py + 88), fill=(82, 246, 255, 220), width=2)

    # Compact secondary right jetty anchored flush on dry sand (34px wide x 64px long — well clear of lighthouse!)
    draw.rounded_rectangle((jx - 22, jy - 4, jx + 22, jy + 10), radius=4, fill=deck_c, outline=ink, width=2)
    draw.rounded_rectangle((jx - 17, jy + 2, jx + 17, jy + 68), radius=4, fill=side_c, outline=ink, width=2)
    draw.rounded_rectangle((jx - 17, jy, jx + 17, jy + 62), radius=4, fill=deck_c, outline=ink, width=2)
    for row_y in range(int(jy) + 10, int(jy) + 60, 10):
        draw.line((jx - 14, row_y, jx + 14, row_y), fill=(30, 27, 24, 68), width=1)
    for bx_j in (jx - 13, jx + 13):
        draw.ellipse((bx_j - 3.5, jy + 56 - 3.5, bx_j + 3.5, jy + 56 + 3.5), fill=post_c, outline=ink, width=1)

    # Crisply proportioned moored era vessel tucked right alongside the east side of the main pier `(1092, 1806)`!
    mx, my = px + 54.0, py + 84.0
    # Taut rope mooring line tying bow of boat to the pier bollard!
    draw.line((px + 23, py + 84, mx - 21, my + 2), fill=(196, 172, 128, 225), width=2)
    draw.ellipse((mx - 28, my - 4, mx + 28, my + 16), outline=(240, 252, 255, 200), width=2)
    if re_name in ("Bronze Age", "Classical Age"):
        draw.polygon([(mx - 24, my), (mx + 24, my), (mx + 16, my + 12), (mx - 16, my + 12)], fill=(154, 102, 52, a), outline=ink, width=2)
        draw.line((mx, my, mx, my - 20), fill=(98, 62, 30, a), width=2)
        draw.polygon([(mx - 11, my - 18), (mx + 11, my - 18), (mx + 9, my - 5), (mx - 9, my - 5)], fill=(246, 236, 210, a), outline=ink, width=1)
    elif re_name in ("Medieval Age", "Renaissance"):
        draw.polygon([(mx - 26, my - 1), (mx + 26, my - 1), (mx + 18, my + 13), (mx - 18, my + 13)], fill=(138, 86, 44, a), outline=ink, width=2)
        draw.line((mx, my - 1, mx, my - 26), fill=(84, 52, 26, a), width=2)
        draw.polygon([(mx, my - 24), (mx + 16, my - 12), (mx, my - 4)], fill=(248, 240, 224, a), outline=ink, width=2)
        draw.polygon([(mx, my - 22), (mx - 13, my - 10), (mx, my - 5)], fill=(214, 72, 58, a), outline=ink, width=1)
    elif re_name == "Industrial Age":
        draw.polygon([(mx - 27, my - 1), (mx + 27, my - 1), (mx + 20, my + 13), (mx - 20, my + 13)], fill=(78, 82, 88, a), outline=ink, width=2)
        draw.rounded_rectangle((mx - 13, my - 10, mx + 11, my), radius=2, fill=(216, 210, 198, a), outline=ink, width=2)
        draw.rectangle((mx - 2, my - 24, mx + 6, my - 9), fill=(168, 52, 44, a), outline=ink, width=2)
    elif re_name == "Modern Age":
        draw.polygon([(mx - 25, my), (mx + 25, my - 2), (mx + 17, my + 11), (mx - 19, my + 11)], fill=(244, 248, 252, a), outline=ink, width=2)
        draw.line((mx - 20, my + 5, mx + 18, my + 4), fill=(36, 128, 212, a), width=3)
        draw.polygon([(mx - 10, my - 1), (mx + 8, my - 1), (mx + 3, my - 9), (mx - 8, my - 9)], fill=(116, 212, 246, a), outline=ink, width=1)
    else:
        draw.polygon([(mx - 26, my + 1), (mx + 26, my + 1), (mx + 17, my + 11), (mx - 17, my + 11)], fill=(224, 246, 252, a), outline=ink, width=2)
        draw.line((mx - 20, my + 6, mx + 20, my + 6), fill=(76, 246, 255, 245), width=2)
        draw.polygon([(mx - 2, my), (mx + 14, my - 22), (mx + 6, my)], fill=(96, 246, 255, 195), outline=ink, width=1)


# Fixed deterministic open-ocean wave crest anchors `(wx, wy, width, speed_x, phase)` around the entire archipelago.
_OCEAN_WAVE_ANCHORS: tuple[tuple[float, float, float, float, float], ...] = (
    # North open ocean bay
    (740, 290, 62, 16, 0.2), (960, 255, 70, 14, 1.1), (1210, 285, 66, 18, 2.0), (1470, 260, 68, 15, 2.9),
    (1690, 295, 60, 17, 0.7), (840, 420, 58, 13, 1.6), (1055, 455, 64, 16, 2.4), (1345, 445, 64, 15, 3.3),
    (1560, 425, 58, 14, 4.1), (960, 585, 54, 12, 0.9), (1200, 610, 60, 14, 1.8), (1445, 580, 54, 13, 2.7),
    (685, 705, 46, 11, 3.6), (1715, 705, 46, 11, 4.5),
    # West turquoise ocean bay
    (285, 760, 58, 13, 0.4), (565, 815, 50, 12, 1.5), (360, 935, 56, 14, 2.6), (595, 960, 46, 11, 3.7),
    (265, 1140, 60, 15, 0.8), (645, 1285, 44, 10, 2.2), (320, 1410, 56, 13, 3.1), (595, 1435, 46, 11, 4.4),
    (280, 1785, 58, 14, 1.3), (575, 1915, 54, 12, 2.8),
    # East turquoise ocean bay
    (2115, 760, 58, 13, 0.6), (1835, 815, 50, 12, 1.7), (2040, 935, 56, 14, 2.8), (1805, 960, 46, 11, 3.9),
    (2135, 1140, 60, 15, 1.0), (1755, 1285, 44, 10, 2.4), (2080, 1410, 56, 13, 3.3), (1805, 1435, 46, 11, 4.6),
    (2120, 1785, 58, 14, 1.5), (1825, 1915, 54, 12, 3.0),
    # South turquoise harbor cove & deep southern sea
    (775, 2005, 54, 14, 0.5), (965, 1965, 48, 12, 1.4), (1155, 2035, 58, 15, 2.3), (1285, 2115, 56, 13, 3.4),
    (1525, 2045, 54, 14, 4.2), (1685, 1995, 52, 13, 0.9), (925, 2165, 62, 16, 1.9), (1495, 2185, 62, 15, 3.1),
)


def _draw_animated_ocean_waves(
    draw: ImageDraw.ImageDraw,
    to_screen: Any,
    zoom: float,
    t_s: float,
    x0: float,
    y0: float,
    x1: float,
    y1: float,
    *,
    day: int,
    raw_era: str,
    is_snowy: bool,
    water_mask: np.ndarray | None,
) -> None:
    """Renders drifting open-ocean wave swells, sunlit glints & live gently bobbing arctic ice floes on snowy days."""
    re_name = str(raw_era or "Cave Era").strip()
    is_fut = (not is_snowy) and re_name in ("Cyber Age", "Space Age")
    trough_rgb = (8, 34, 68) if is_fut else ((12, 74, 108) if is_snowy else (8, 108, 128))
    crest_rgb = (132, 248, 255) if is_fut else (244, 253, 255)
    spark_rgb = (186, 253, 255) if is_fut else (255, 253, 232)

    # 1. On snowy days (Day 1 / Ice Age), draw 6 charming chunky hand-inked ice floes gently bobbing & drifting on the waves!
    if is_snowy:
        ink_ice = (36, 52, 68, 235)
        floes = (
            (1465.0, 440.0, 52.0, 28.0, 0.2),   # NE open bay
            (395.0, 915.0, 68.0, 34.0, 1.3),    # West mid bay
            (355.0, 1015.0, 30.0, 16.0, 2.1),   # West small companion floe
            (425.0, 1945.0, 92.0, 48.0, 0.8),   # SW bay large floe
            (605.0, 2065.0, 36.0, 20.0, 2.9),   # SW small floe
            (1975.0, 1985.0, 96.0, 44.0, 1.9),  # SE bay large floe
            (2045.0, 1815.0, 32.0, 16.0, 3.4),  # SE small companion floe
        )
        for fx0, fy0, rx, ry, ph in floes:
            gx = fx0 + math.sin(t_s * 0.52 + ph) * 14.0
            gy = fy0 + math.cos(t_s * 0.78 + ph * 1.4) * 7.5
            if not (x0 - rx - 45 <= gx <= x1 + rx + 45 and y0 - ry - 45 <= gy <= y1 + ry + 45):
                continue
            if water_mask is not None and not _is_on_archipelago_land(water_mask, gx, gy):
                continue
            sx, sy = to_screen(gx, gy)
            rxs, rys = rx * zoom, ry * zoom
            # Pulsing icy-white lapping wave ring expanding outward around each bobbing ice slab!
            for r_off in (0.0, 0.5):
                ru = (t_s * 0.45 + ph * 0.2 + r_off) % 1.0
                ra = int(math.sin(ru * math.pi) * 155)
                if ra > 10:
                    grow = (4.0 + ru * 20.0) * zoom
                    draw.ellipse(
                        (sx - rxs - grow, sy - rys * 0.85 - grow * 0.65 + 6 * zoom, sx + rxs + grow, sy + rys + grow * 0.72 + 6 * zoom),
                        outline=(226, 248, 255, ra),
                        width=max(1, int(2.4 * zoom)),
                    )
            # Soft turquoise-navy submerged shadow + faceted chunky 3D ice wall + crisp snow cap
            pts_top = [
                (sx - rxs * 0.92, sy - rys * 0.22),
                (sx - rxs * 0.35, sy - rys * 0.92),
                (sx + rxs * 0.48, sy - rys * 0.78),
                (sx + rxs * 0.96, sy - rys * 0.08),
                (sx + rxs * 0.64, sy + rys * 0.74),
                (sx - rxs * 0.24, sy + rys * 0.88),
                (sx - rxs * 0.86, sy + rys * 0.48),
            ]
            wall_h = max(4.0, ry * 0.34 * zoom)
            pts_bot = [(px, py + wall_h) for px, py in pts_top]
            pts_sh = [(px, py + wall_h + 4.0 * zoom) for px, py in pts_top]
            draw.polygon(pts_sh, fill=(10, 56, 86, 85))
            draw.polygon(pts_bot, fill=(166, 206, 228, 252), outline=ink_ice, width=max(1, int(2.0 * zoom)))
            draw.polygon(pts_top, fill=(242, 250, 255, 255), outline=ink_ice, width=max(1, int(2.2 * zoom)))
            # Subtle inner highlight bevel
            draw.line((pts_top[1][0], pts_top[1][1] + 2 * zoom, pts_top[2][0], pts_top[2][1] + 2 * zoom), fill=(255, 255, 255, 220), width=max(1, int(2.0 * zoom)))

    # 2. Sweeping curved 2-layer open-ocean wave swells gliding steadily across open `water_mask`!
    for wx0, wy0, wlen, wspd, wph in _OCEAN_WAVE_ANCHORS:
        drift_x = math.sin(t_s * 0.75 + wph) * wspd * 2.6
        drift_y = math.cos(t_s * 0.56 + wph * 1.3) * 14.0
        gx, gy = wx0 + drift_x, wy0 + drift_y
        if not (x0 - 95 <= gx <= x1 + 95 and y0 - 45 <= gy <= y1 + 45):
            continue
        if water_mask is not None and not _is_on_archipelago_land(water_mask, gx, gy):
            continue
        if water_mask is not None and not (
            _is_on_archipelago_land(water_mask, gx - wlen * 0.42, gy)
            and _is_on_archipelago_land(water_mask, gx + wlen * 0.42, gy)
        ):
            continue
        phase_a = 0.32 + 0.68 * (0.5 + 0.5 * math.sin(t_s * 2.45 + wph))
        sx, sy = to_screen(gx, gy)
        hl = wlen * 0.52 * zoom
        arch_h = 6.2 * zoom
        pts_sh = [
            (sx - hl, sy + 4.5 * zoom),
            (sx - hl * 0.42, sy + 4.5 * zoom - arch_h),
            (sx, sy + 4.5 * zoom),
            (sx + hl * 0.42, sy + 4.5 * zoom - arch_h),
            (sx + hl, sy + 4.5 * zoom),
        ]
        draw.line(pts_sh, fill=(*trough_rgb, int(98 * phase_a)), width=max(2, int(3.4 * zoom)))
        pts_w = [
            (sx - hl, sy),
            (sx - hl * 0.42, sy - arch_h),
            (sx, sy),
            (sx + hl * 0.42, sy - arch_h),
            (sx + hl, sy),
        ]
        draw.line(pts_w, fill=(*crest_rgb, int(188 * phase_a)), width=max(2, int(2.8 * zoom)))
        if phase_a > 0.70:
            sp_a = int(235 * ((phase_a - 0.70) / 0.30))
            sr = 4.6 * zoom
            gx_s, gy_s = sx + hl * 0.28, sy - arch_h * 0.85
            draw.line((gx_s - sr, gy_s, gx_s + sr, gy_s), fill=(*spark_rgb, sp_a), width=max(1, int(1.8 * zoom)))
            draw.line((gx_s, gy_s - sr, gx_s, gy_s + sr), fill=(*spark_rgb, sp_a), width=max(1, int(1.8 * zoom)))


def _apply_live_ocean_shader(
    frame: Image.Image,
    t_s: float,
    x0: float,
    y0: float,
    x1: float,
    y1: float,
    *,
    shore_dist_480: np.ndarray,
    bridge_mask_480: np.ndarray | None = None,
    raw_era: str = "Cave Era",
    is_snowy: bool = False,
) -> None:
    """Renders real-time inward-rolling breaking waves, crashing beach swash & caustic ocean shimmer onto `frame`.

    Runs in vectorized float32 NumPy at 360x640 (1/3 scale) and smoothly bilinear-composites over water pixels only,
    so waves physically travel inward and break organically along EVERY edge of the main island, NW/NE islets,
    all unlocked expansion islands, and all dynamic clustered mini-islands across all 10 eras!
    """
    sw, sh = 270, 480
    h_g, w_g = shore_dist_480.shape
    cell_px = float(WORLD_SIZE) / float(w_g)

    wx_1d = np.linspace(x0, x1, sw, dtype=np.float32)
    wy_1d = np.linspace(y0, y1, sh, dtype=np.float32)
    gx_f = np.clip(wx_1d / cell_px, 0.0, float(w_g - 1) - 1e-4)
    gy_f = np.clip(wy_1d / cell_px, 0.0, float(h_g - 1) - 1e-4)
    ix0 = gx_f.astype(np.int32)
    iy0 = gy_f.astype(np.int32)
    ix1 = ix0 + 1
    iy1 = iy0 + 1
    fx = (gx_f - ix0)[None, :]
    fy = (gy_f - iy0)[:, None]

    # Exact sub-pixel bilinear sample of the unified shoreline distance field (in world px).
    d00 = shore_dist_480[iy0[:, None], ix0[None, :]]
    d01 = shore_dist_480[iy0[:, None], ix1[None, :]]
    d10 = shore_dist_480[iy1[:, None], ix0[None, :]]
    d11 = shore_dist_480[iy1[:, None], ix1[None, :]]
    dist = (d00 * (1.0 - fx) + d01 * fx) * (1.0 - fy) + (d10 * (1.0 - fx) + d11 * fx) * fy

    # Quick skip if camera is zoomed completely inside dry land with zero visible shoreline/water.
    if not np.any(dist > 0.2):
        return

    wx = wx_1d[None, :]
    wy = wy_1d[:, None]
    re_name = str(raw_era or "Cave Era").strip()
    is_fut = (not is_snowy) and re_name in ("Cyber Age", "Space Age")
    is_ind = (not is_snowy) and re_name == "Industrial Age"

    if is_fut:
        crest_c = np.array((218.0, 254.0, 255.0), dtype=np.float32)
        foam_c = np.array((92.0, 242.0, 255.0), dtype=np.float32)
        swash_c = np.array((44.0, 212.0, 248.0), dtype=np.float32)
        trough_c = np.array((4.0, 18.0, 48.0), dtype=np.float32)
        swell_hi = np.array((56.0, 204.0, 238.0), dtype=np.float32)
    elif is_snowy:
        crest_c = np.array((248.0, 254.0, 255.0), dtype=np.float32)
        foam_c = np.array((224.0, 246.0, 255.0), dtype=np.float32)
        swash_c = np.array((148.0, 228.0, 244.0), dtype=np.float32)
        trough_c = np.array((10.0, 62, 92.0), dtype=np.float32)
        swell_hi = np.array((118.0, 216.0, 232.0), dtype=np.float32)
    elif is_ind:
        crest_c = np.array((238.0, 248.0, 250.0), dtype=np.float32)
        foam_c = np.array((206.0, 234.0, 238.0), dtype=np.float32)
        swash_c = np.array((102.0, 202.0, 210.0), dtype=np.float32)
        trough_c = np.array((10.0, 64.0, 86.0), dtype=np.float32)
        swell_hi = np.array((88.0, 198.0, 206.0), dtype=np.float32)
    else:
        crest_c = np.array((250.0, 254.0, 255.0), dtype=np.float32)
        foam_c = np.array((228.0, 250.0, 252.0), dtype=np.float32)
        swash_c = np.array((108.0, 236.0, 236.0), dtype=np.float32)
        trough_c = np.array((6.0, 78.0, 106.0), dtype=np.float32)
        swell_hi = np.array((92.0, 232.0, 228.0), dtype=np.float32)

    # Strict ocean mask: smoothly feathers over the exact 0..3px wet shoreline edge (zero bleed onto inland grass/cliffs!).
    in_water = np.clip(dist / 3.0, 0.0, 1.0)
    if bridge_mask_480 is not None:
        on_bridge = bridge_mask_480[iy0[:, None], ix0[None, :]]
        in_water = np.where(on_bridge, 0.0, in_water)

    # 1. Flowing open-ocean wind swell bands & shallow turquoise lagoon caustics (moves continuously across entire sea!).
    sw1 = np.sin(wx * 0.015 + wy * 0.024 + t_s * 1.42)
    sw2 = np.cos(wx * 0.025 - wy * 0.018 - t_s * 1.08)
    swell = sw1 * 0.58 + sw2 * 0.42
    swell_light = np.clip((swell - 0.12) * 0.85, 0.0, 1.0) * 0.22
    swell_dark = np.clip((-swell - 0.14) * 0.85, 0.0, 1.0) * 0.26
    shallow_zone = np.clip(1.0 - dist / 165.0, 0.0, 1.0)
    caustic_raw = np.abs(np.sin(wx * 0.042 + wy * 0.031 + t_s * 1.65) + np.cos(wx * 0.033 - wy * 0.046 - t_s * 1.25))
    caustic = np.clip(1.0 - caustic_raw * 3.8, 0.0, 1.0) * shallow_zone * 0.24

    # 2. Organic inward-rolling breaking wave trains (physically scrolling from d=160px -> d=0px shore edge!).
    warp = (
        13.5 * np.sin(wx * 0.019 + wy * 0.014 + t_s * 1.18)
        + 7.5 * np.cos(wx * 0.037 - wy * 0.028 - t_s * 0.92)
    )
    d_eff = dist + warp
    # Increasing `t_s` moves constant-phase crests steadily INWARD toward `dist == 0`!
    phase = (d_eff / 50.0 + t_s * 0.58) % 1.0
    shore_env = np.clip(1.0 - dist / 160.0, 0.0, 1.0) ** 1.05
    # Organic along-shore wave breakup so outer swells curl as natural broken white ribbons and fuse near impact!
    breakup = 0.50 + 0.50 * np.sin(wx * 0.026 - wy * 0.023 + t_s * 0.76 + d_eff * 0.035)
    ribbon_vis = np.clip((breakup - (0.34 - 0.26 * shore_env)) * 2.4, 0.0, 1.0)

    # Crisp 2.5D wave trough shadow directly behind each inward-moving white crest (adds physical wave height!).
    trough_band = np.exp(-((phase - 0.65) / 0.13) ** 2) * shore_env * ribbon_vis * 0.36
    # Sharp bright curling white/cyan foam crest widening & brightening right before crashing on the shore!
    crest_w = 0.058 + 0.046 * shore_env
    train_crest = np.exp(-((phase - 0.50) / crest_w) ** 2) * (0.28 + 0.72 * shore_env) * ribbon_vis
    train_core = np.clip((train_crest - 0.42) * 2.4, 0.0, 1.0)

    # 3. Dual out-of-phase active shoreline swash / surge slapping directly ON the beach & cliff edges (0..32px)!
    shore_lag = wx * 0.014 - wy * 0.016 + 0.85 * np.sin(wx * 0.008 + wy * 0.010)
    u_a = 0.5 + 0.5 * np.sin(t_s * 2.35 + shore_lag)
    u_b = 0.5 + 0.5 * np.sin(t_s * 2.35 + shore_lag + math.pi)
    reach_a = 3.5 + u_a * 24.5 + 3.5 * np.sin(wx * 0.065 + wy * 0.055)
    reach_b = 3.5 + u_b * 24.5 + 3.5 * np.cos(wx * 0.058 - wy * 0.062)

    # Leading foaming lip of Surge A & Surge B (brightest as each surge rushes inward toward the beach!).
    lip_a = np.exp(-((dist - reach_a) / 4.2) ** 2) * (0.55 + 0.45 * (1.0 - u_a))
    lip_b = np.exp(-((dist - reach_b) / 3.9) ** 2) * (0.48 + 0.42 * (1.0 - u_b))
    # Frothy translucent aqua backwash sheet sliding out between the edge (`d=0`) and the surge lip!
    wash_a = np.clip((reach_a - dist) / 9.0, 0.0, 1.0) * np.clip(1.0 - dist / 30.0, 0.0, 1.0) * (0.34 + 0.14 * (1.0 - u_a))
    wash_b = np.clip((reach_b - dist) / 9.0, 0.0, 1.0) * np.clip(1.0 - dist / 28.0, 0.0, 1.0) * (0.28 + 0.12 * (1.0 - u_b))
    # Tiny energetic splash-burst shimmer right on impact against the beach/cliff rim (`d = 0..8px`)!
    impact = np.exp(-((dist - 2.5) / 3.8) ** 2) * (0.45 + 0.55 * np.maximum(1.0 - u_a, 1.0 - u_b) ** 2)

    # Composite all layers cleanly into one lightweight RGBA overlay buffer at 360x640 -> bilinear paste onto 1080x1920!
    dark_a = np.clip((swell_dark + trough_band) * in_water, 0.0, 0.52)
    wash_amt = np.clip(np.maximum(wash_a, wash_b) + caustic + swell_light, 0.0, 0.62)
    foam_amt = np.clip(np.maximum.reduce([train_crest * 0.86, lip_a * 0.94, lip_b * 0.82, impact * 0.88]), 0.0, 0.96)
    core_amt = np.clip(np.maximum(train_core, np.maximum(lip_a, impact) * 0.85), 0.0, 1.0)

    # Start from dark trough shadow, then alpha-over luminous aqua swash/caustic, then curling white/cyan breaking foam.
    out_r = trough_c[0] * dark_a
    out_g = trough_c[1] * dark_a
    out_b = trough_c[2] * dark_a
    out_a = dark_a

    # Soft blend of sunlit swell/caustic/backwash apron
    wa = wash_amt * in_water
    mix_s = np.clip(np.maximum(wash_a, wash_b) * 2.2, 0.0, 1.0)
    sr_c = swell_hi[0] * (1.0 - mix_s) + swash_c[0] * mix_s
    sg_c = swell_hi[1] * (1.0 - mix_s) + swash_c[1] * mix_s
    sb_c = swell_hi[2] * (1.0 - mix_s) + swash_c[2] * mix_s
    out_r = sr_c * wa + out_r * (1.0 - wa)
    out_g = sg_c * wa + out_g * (1.0 - wa)
    out_b = sb_c * wa + out_b * (1.0 - wa)
    out_a = wa + out_a * (1.0 - wa)

    # Crisp breaking wave foam & blazing impact rim core on top!
    fa = foam_amt * in_water
    fr_c = foam_c[0] * (1.0 - core_amt) + crest_c[0] * core_amt
    fg_c = foam_c[1] * (1.0 - core_amt) + crest_c[1] * core_amt
    fb_c = foam_c[2] * (1.0 - core_amt) + crest_c[2] * core_amt
    out_r = fr_c * fa + out_r * (1.0 - fa)
    out_g = fg_c * fa + out_g * (1.0 - fa)
    out_b = fb_c * fa + out_b * (1.0 - fa)
    out_a = fa + out_a * (1.0 - fa)

    safe_a = np.maximum(out_a, 1e-4)
    rgba = np.empty((sh, sw, 4), dtype=np.uint8)
    rgba[..., 0] = np.clip(out_r / safe_a, 0.0, 255.0).astype(np.uint8)
    rgba[..., 1] = np.clip(out_g / safe_a, 0.0, 255.0).astype(np.uint8)
    rgba[..., 2] = np.clip(out_b / safe_a, 0.0, 255.0).astype(np.uint8)
    rgba[..., 3] = np.clip(out_a * 255.0, 0.0, 255.0).astype(np.uint8)

    ov_im = Image.fromarray(rgba).resize((OUT_W, OUT_H), Image.Resampling.BILINEAR)
    frame.paste(ov_im, (0, 0), ov_im)


def _draw_ocean_fishing_boats(
    draw: ImageDraw.ImageDraw,
    to_screen: Any,
    zoom: float,
    t_s: float,
    x0: float,
    y0: float,
    x1: float,
    y1: float,
    *,
    day: int,
    raw_era: str,
    water_mask: np.ndarray | None,
) -> None:
    """Renders 3 charming era-evolving fishing boats manned by tiny chibi fishers casting lines out on the open ocean."""
    re_name = str(raw_era or "Cave Era").strip()
    is_fut = re_name in ("Cyber Age", "Solarpunk Age", "Space Age")
    ink = (30, 27, 24, 245)
    # 3 scenic open-ocean fishing spots (automatically adjust away from unlocked expansion islands!)
    spots = (
        (1145.0, 1938.0, 36.0, 12.0, 1, 0.0),                                   # South turquoise harbor bay
        (605.0 if day < 8 else 645.0, 1390.0 if day < 8 else 825.0, 20.0, 16.0, 1, 1.9),   # West / NW turquoise cove
        (1495.0, 560.0 if day < 36 else 610.0, 42.0, 10.0, -1, 3.6),            # North-East turquoise bay
    )
    tunic_map = {
        "Cave Era": (152, 108, 68), "Bronze Age": (196, 146, 78), "Classical Age": (240, 234, 218),
        "Medieval Age": (74, 118, 168), "Renaissance": (146, 54, 72), "Industrial Age": (78, 86, 98),
        "Modern Age": (46, 138, 214), "Cyber Age": (52, 42, 96), "Solarpunk Age": (236, 248, 234),
        "Space Age": (222, 234, 246),
    }
    tunic = tunic_map.get(re_name, (152, 108, 68))
    hull_c = (
        (224, 246, 252) if is_fut
        else ((244, 248, 252) if re_name == "Modern Age"
        else ((84, 88, 96) if re_name == "Industrial Age"
        else ((146, 96, 48) if re_name in ("Medieval Age", "Renaissance") else (128, 84, 42))))
    )
    for idx, (cx_b, cy_b, ax_b, ay_b, fdir, ph) in enumerate(spots):
        bx = cx_b + math.sin(t_s * 0.24 + ph) * ax_b
        by = cy_b + math.cos(t_s * 0.20 + ph) * ay_b
        if not (x0 - 85 <= bx <= x1 + 85 and y0 - 75 <= by <= y1 + 75):
            continue
        if water_mask is not None and not _is_on_archipelago_land(water_mask, bx, by):
            continue
        bob = math.sin(t_s * 2.9 + ph) * 2.2 * zoom
        sx, sy = to_screen(bx, by)
        sy_b = sy + bob
        s = zoom * 0.88
        ow = max(1, int(round(1.6 * s)))
        # Soft pulsing concentric hull ripple on the turquoise water
        r_h = (t_s * 0.55 + idx * 0.33) % 1.0
        hrx = (22.0 + r_h * 14.0) * s
        hry = (7.5 + r_h * 5.0) * s
        rip_col = (118, 250, 255, int(165 * (1.0 - r_h))) if is_fut else (240, 252, 255, int(175 * (1.0 - r_h)))
        draw.ellipse((sx - hrx, sy + 5 * s - hry, sx + hrx, sy + 5 * s + hry), outline=rip_col, width=max(1, int(1.6 * s)))
        # Tiny chibi fisher seated inside the fishing boat!
        fx_c, fy_c = sx - fdir * 3.0 * s, sy_b - 2.0 * s
        draw.rounded_rectangle((fx_c - 4.5 * s, fy_c - 9.0 * s, fx_c + 4.5 * s, fy_c), radius=max(1, int(2.5 * s)), fill=tunic, outline=ink, width=ow)
        draw.ellipse((fx_c - 4.8 * s, fy_c - 17.5 * s, fx_c + 4.8 * s, fy_c - 7.8 * s), fill=(242, 202, 166), outline=ink, width=ow)
        # Era fisher sunhat / cap / neon visor
        if is_fut:
            draw.rounded_rectangle((fx_c - 3.8 * s, fy_c - 13.8 * s, fx_c + 3.8 * s, fy_c - 10.8 * s), radius=1, fill=(76, 246, 255), outline=ink, width=1)
        elif re_name != "Cave Era":
            hat_c = (218, 62, 52) if re_name == "Modern Age" else (218, 184, 108)
            draw.ellipse((fx_c - 6.8 * s, fy_c - 17.2 * s, fx_c + 6.8 * s, fy_c - 13.4 * s), fill=hat_c, outline=ink, width=1)
        # Boat hull (overlapping fisher's lower torso so they sit cleanly inside!)
        draw.polygon(
            [(sx - 21 * s, sy_b - 1 * s), (sx + 21 * s, sy_b - 1 * s), (sx + 14 * s, sy_b + 9 * s), (sx - 14 * s, sy_b + 9 * s)],
            fill=hull_c, outline=ink, width=ow,
        )
        if re_name == "Modern Age":
            draw.line((sx - 16 * s, sy_b + 4 * s, sx + 16 * s, sy_b + 4 * s), fill=(214, 58, 52), width=max(1, int(2.2 * s)))
        elif is_fut:
            draw.line((sx - 16 * s, sy_b + 4 * s, sx + 16 * s, sy_b + 4 * s), fill=(76, 246, 255), width=max(1, int(2.2 * s)))
        # Cast fishing rod / spear + taut line + bobbing float + concentric splash ripples!
        rod_x = sx + fdir * 26.0 * s
        rod_y = sy_b - 18.0 * s
        bob_x = rod_x + fdir * 3.0 * s
        bob_y = sy + 9.0 * s + math.sin(t_s * 5.2 + ph) * 1.4 * s
        if re_name == "Cave Era":
            draw.line((fx_c + fdir * 3 * s, fy_c - 6 * s, bob_x, bob_y), fill=(116, 76, 38), width=max(1, int(2.0 * s)))
        else:
            rod_c = (196, 246, 255) if is_fut else (112, 74, 38)
            line_c = (82, 248, 255, 205) if is_fut else (238, 248, 252, 185)
            draw.line((fx_c + fdir * 3 * s, fy_c - 5 * s, rod_x, rod_y), fill=rod_c, width=max(1, int(1.9 * s)))
            draw.line((rod_x, rod_y, bob_x, bob_y), fill=line_c, width=1)
            draw.ellipse((bob_x - 2.4 * s, bob_y - 2.4 * s, bob_x + 2.4 * s, bob_y + 2.4 * s), fill=(88, 252, 255) if is_fut else (238, 56, 48), outline=ink, width=1)
        # Expanding bobber ripples + occasional tiny leaping silver fish splash arc!
        ru_b = (t_s * 0.78 + ph * 0.3) % 1.0
        br_r = (2.5 + ru_b * 10.5) * s
        draw.ellipse((bob_x - br_r, bob_y - br_r * 0.45, bob_x + br_r, bob_y + br_r * 0.45), outline=(240, 252, 255, int(205 * (1.0 - ru_b))), width=max(1, int(1.4 * s)))
        fish_u = (t_s * 0.32 + idx * 0.41) % 1.0
        if 0.0 < fish_u < 0.22:
            fu = fish_u / 0.22
            fx_l = bob_x + (fu - 0.5) * 16.0 * s * fdir
            fy_l = bob_y - math.sin(fu * math.pi) * 12.0 * s
            draw.ellipse((fx_l - 3.6 * s, fy_l - 1.8 * s, fx_l + 3.6 * s, fy_l + 1.8 * s), fill=(216, 242, 252), outline=ink, width=1)


def _build_ocean_archipelago_canvas(
    *,
    raw_era: str,
    snow_mode: str,
    is_ice_active: bool,
) -> Image.Image:
    """Constructs the 2400x2400 Ocean Archipelago world with snow/melt & futuristic era swaps and foam-free live ocean."""
    re_name = str(raw_era or "Cave Era").strip()
    if is_ice_active or snow_mode == "ice_age" or snow_mode == "day1_snow":
        arr = _load_ocean_archipelago_array("snow").copy()
        return Image.fromarray(_erase_static_backdrop_foam(arr, raw_era=re_name, is_snowy=True))
    if snow_mode in ("day2_melt", "day3_thaw"):
        base_f = _load_ocean_archipelago_array("base").astype(np.float32)
        snow_f = _load_ocean_archipelago_array("snow").astype(np.float32)
        yy, xx = np.mgrid[0:WORLD_SIZE, 0:WORLD_SIZE].astype(np.float32)
        dist = np.hypot(xx - PLAZA_X, yy - PLAZA_Y)
        melt_r = 300.0 if snow_mode == "day2_melt" else 560.0
        melt_w = 180.0
        # Smooth radial melt centered on the central campfire (1200, 1200): lush green inside, frosty snow rim outside!
        snow_alpha = np.clip((dist - (melt_r - melt_w * 0.5)) / melt_w, 0.0, 1.0)[..., None]
        blended = np.clip(base_f * (1.0 - snow_alpha) + snow_f * snow_alpha, 0, 255).astype(np.uint8)
        return Image.fromarray(_erase_static_backdrop_foam(blended, raw_era=re_name, is_snowy=(snow_mode == "day2_melt")))
    if re_name in ("Cyber Age", "Space Age"):
        arr = _load_ocean_archipelago_array("space").copy()
        return Image.fromarray(_erase_static_backdrop_foam(arr, raw_era=re_name, is_snowy=False))
    arr = _load_ocean_archipelago_array("base").copy()
    return Image.fromarray(_erase_static_backdrop_foam(arr, raw_era=re_name, is_snowy=False))


def _build_terrain_base(
    pal: dict[str, Any],
    seed: int,
    *,
    day: int = 3,
    raw_era: str = "Cave Era",
    season_name: str = "Earth",
    snow_mode: str = "none",
    disaster_name: str = "",
    is_ice_active: bool = False,
) -> Image.Image:
    """Builds the 2400x2400 evolving terrain canvas (painted Ocean Archipelago on Earth, procedural on other worlds)."""
    if season_name == "Earth" and _has_ocean_archipelago_backdrops():
        return _build_ocean_archipelago_canvas(
            raw_era=raw_era,
            snow_mode=snow_mode,
            is_ice_active=is_ice_active,
        )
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
    grain = ((n4 - 0.5) * 14.0)[..., None]
    rgb = rgb * shade[..., None] + grain

    yy, xx = np.indices((WORLD_SIZE, WORLD_SIZE), dtype=np.int32)
    xx_f = xx.astype(np.float32)
    yy_f = yy.astype(np.float32)

    # Era-specific subtle ground surface variation so Earth visibly evolves across all 10 eras!
    re_name = str(raw_era or "Cave Era").strip()
    if season_name == "Earth":
        if re_name == "Bronze Age":
            # Sun-baked golden steppe striations
            steppe = np.clip((n2 - 0.45) * 1.4, 0.0, 0.35)[..., None]
            rgb = rgb * (1.0 - steppe) + np.array([196.0, 174.0, 102.0], dtype=np.float32) * steppe
        elif re_name == "Medieval Age":
            # Subtle alternating patchwork meadow/farmland strips
            patch = (((xx // 220) + (yy // 180)) % 2 == 0).astype(np.float32)[..., None] * 0.10
            rgb = rgb * (1.0 - patch) + np.array([138.0, 168.0, 74.0], dtype=np.float32) * patch
        elif re_name == "Renaissance":
            # Warm sunlit Tuscan paving/terrace grid tint near the central city
            dist_c = np.hypot(xx_f - PLAZA_X, yy_f - PLAZA_Y)
            pave_w = np.clip(1.0 - (dist_c - 220.0) / 520.0, 0.0, 1.0) * 0.24
            rgb = rgb * (1.0 - pave_w[..., None]) + np.array([216.0, 198.0, 158.0], dtype=np.float32) * pave_w[..., None]
        elif re_name == "Industrial Age":
            # Subtle brick/soot yard shading around central industrial core
            dist_c = np.hypot(xx_f - PLAZA_X, yy_f - PLAZA_Y)
            yard_w = np.clip(1.0 - (dist_c - 180.0) / 680.0, 0.0, 1.0) * 0.28
            rgb = rgb * (1.0 - yard_w[..., None]) + np.array([98.0, 92.0, 84.0], dtype=np.float32) * yard_w[..., None]
        elif re_name == "Modern Age":
            # Crisp manicured city-block paving + green park bands
            blk = ((xx % 260) < 16) | ((yy % 260) < 16)
            rgb[blk] = rgb[blk] * 0.78 + np.array([134.0, 142.0, 150.0], dtype=np.float32) * 0.22
        elif re_name == "Cyber Age":
            # Glowing electric magenta & cyan fiber-optic circuit traces etched into the dark valley
            c_cyan = ((xx % 180) < 3) & ((yy % 360) < 220)
            c_mag = ((yy % 180) < 3) & ((xx % 360) > 140)
            rgb[c_cyan] = rgb[c_cyan] * 0.45 + np.array([62.0, 238.0, 255.0], dtype=np.float32) * 0.55
            rgb[c_mag] = rgb[c_mag] * 0.45 + np.array([236.0, 68.0, 218.0], dtype=np.float32) * 0.55
        elif re_name == "Solarpunk Age":
            # Sunlit pearlescent eco-terrace rings + lush emerald sheen
            dist_c = np.hypot(xx_f - PLAZA_X, yy_f - PLAZA_Y)
            ring_eco = (np.abs((dist_c % 220.0) - 110.0) < 4.0) & (dist_c < 980.0)
            rgb[ring_eco] = rgb[ring_eco] * 0.48 + np.array([238.0, 246.0, 232.0], dtype=np.float32) * 0.52
        elif re_name == "Space Age":
            # Sleek hexagonal/orthogonal orbital launch deck rings around the city
            dist_c = np.hypot(xx_f - PLAZA_X, yy_f - PLAZA_Y)
            deck = (np.abs((dist_c % 260.0) - 130.0) < 3.0) & (dist_c < 1020.0)
            rgb[deck] = rgb[deck] * 0.52 + np.array([92.0, 236.0, 255.0], dtype=np.float32) * 0.48

    # Snow-to-green Cave Era thaw & full white Ice Age winter blanket!
    snow_rgb = np.array([228.0, 239.0, 249.0], dtype=np.float32) * np.clip(shade[..., None] * 0.98 + 0.04, 0.80, 1.07)
    snow_blue_sh = np.array([186.0, 208.0, 230.0], dtype=np.float32)
    snow_base = snow_rgb * (1.0 - np.clip((0.52 - elev) * 1.1, 0.0, 0.34)[..., None]) + snow_blue_sh * np.clip((0.52 - elev) * 1.1, 0.0, 0.34)[..., None]

    if snow_mode == "day1_snow":
        # Crisp bright white snow covering the entire Day 1 freezing cave valley!
        sw = np.clip(0.86 + (n2 - 0.5) * 0.16, 0.72, 0.96)[..., None]
        rgb = rgb * (1.0 - sw) + snow_base * sw
    elif snow_mode == "day2_melt":
        # First fire melts a lush green ring right around the campfire while outer valley remains snowy white!
        d_fire = np.hypot(xx_f - PLAZA_X, (yy_f - (PLAZA_Y - 12.0)) * 1.12) + (n2 - 0.5) * 115.0 + (n3 - 0.5) * 42.0
        melt_inner = np.clip((d_fire - 210.0) / 135.0, 0.0, 1.0)
        # Boost thawed grass brightness so the green patch around the fire pops unmistakably against crisp white snow!
        lush_green = np.clip(rgb * np.array([0.96, 1.16, 0.86], dtype=np.float32) + np.array([6.0, 16.0, 0.0], dtype=np.float32), 0.0, 255.0)
        # Warm damp earthy/slush transition rim right where snow is actively melting
        rim_w = np.exp(-((d_fire - 255.0) / 34.0) ** 2) * 0.42
        damp_earth = np.array([124.0, 108.0, 78.0], dtype=np.float32)
        sw = (melt_inner * 0.90)[..., None]
        rgb = lush_green * (1.0 - sw) + snow_base * sw
        rgb = rgb * (1.0 - rim_w[..., None]) + damp_earth * rim_w[..., None]
    elif snow_mode == "day3_thaw":
        # Vibrant spring green fields across the valley, with tiny residual snow patches on high northern shadows!
        high_snow = np.clip((elev - 0.67) * 2.8, 0.0, 0.58) * np.clip(1.0 - (yy_f - 280.0) / 480.0, 0.12, 1.0)
        rgb = rgb * (1.0 - high_snow[..., None]) + snow_base * high_snow[..., None]
    elif snow_mode == "ice_age":
        # Full white winter Ice Age valley blanket with crisp blue alpine snow shadows!
        sw = np.clip(0.84 + (elev - 0.45) * 0.25, 0.72, 0.95)[..., None]
        rgb = rgb * (1.0 - sw) + snow_base * sw

    # Disaster ground modifications (ashfall & drought scorch)
    d_low = str(disaster_name or "").lower()
    if season_name == "Earth":
        if "volcan" in d_low or "ash" in d_low:
            ash_w = np.clip(0.46 + (1.0 - yy_f / WORLD_SIZE) * 0.26 + (n3 - 0.5) * 0.15, 0.25, 0.74)[..., None]
            ash_col = np.array([112.0, 104.0, 98.0], dtype=np.float32) * shade[..., None]
            rgb = rgb * (1.0 - ash_w) + ash_col * ash_w
        elif "drought" in d_low or "heatwave" in d_low:
            scorch_w = np.clip(0.32 + (n2 - 0.45) * 0.28, 0.16, 0.50)[..., None]
            rgb = rgb * (1.0 - scorch_w) + np.array([204.0, 168.0, 96.0], dtype=np.float32) * scorch_w

    # Whisper-soft isometric tactical grid
    iso_a = (xx + 2 * yy) % 128
    iso_b = (xx - 2 * yy) % 128
    grid_mask = (iso_a < 2) | (iso_b < 2)
    ga = (float(pal["grid_alpha"]) / 255.0) * (0.20 if snow_mode in ("day1_snow", "ice_age") else 0.36)
    rgb[grid_mask] = rgb[grid_mask] * (1.0 - ga) + np.array([255.0, 248.0, 224.0], dtype=np.float32) * ga

    # Dynamic evolving river width, meander, water state & embankments!
    rprof = _river_profile(day=day, raw_era=re_name, season_name=season_name, disaster_name=disaster_name, is_ice_active=is_ice_active)
    xs = np.arange(WORLD_SIZE, dtype=np.float32)
    rcy = 1965.0 - 0.095 * (xs - PLAZA_X) + float(rprof["meander"]) * np.sin(xs / 340.0)
    dist_r = np.abs(yy_f - rcy[None, :])
    width_var = float(rprof["width"]) + 16.0 * np.sin(xs / 210.0 + 1.1)
    dist_norm = dist_r / width_var[None, :]

    # Bank / shoreline / engineered canal embankment
    sand_outer = 2.05 if rprof["is_drought"] else (1.42 if rprof["is_flood"] else 1.32)
    sand_mask = (dist_norm >= 0.90) & (dist_norm < sand_outer)
    bank_kind = rprof["bank"]
    if bank_kind in ("marble", "venetian"):
        bank_col = np.array([232.0, 224.0, 204.0], dtype=np.float32)
    elif bank_kind == "stone":
        bank_col = np.array([156.0, 152.0, 144.0], dtype=np.float32)
    elif bank_kind == "brick":
        bank_col = np.array([128.0, 96.0, 82.0], dtype=np.float32)
    elif bank_kind == "concrete":
        bank_col = np.array([172.0, 178.0, 186.0], dtype=np.float32)
    elif bank_kind == "neon":
        bank_col = np.array([86.0, 62.0, 142.0], dtype=np.float32)
    elif bank_kind == "eco":
        bank_col = np.array([228.0, 238.0, 222.0], dtype=np.float32)
    elif bank_kind == "orbital":
        bank_col = np.array([104.0, 142.0, 172.0], dtype=np.float32)
    elif bank_kind in ("snow", "ice"):
        bank_col = np.array([204.0, 224.0, 240.0], dtype=np.float32)
    elif bank_kind == "drought":
        bank_col = np.array([218.0, 188.0, 126.0], dtype=np.float32)
    else:
        bank_col = np.array(pal["sand"], dtype=np.float32)
    sand_blend = np.clip((sand_outer - dist_norm) / max(0.25, sand_outer - 0.90), 0.0, 1.0)[..., None]
    wet_factor = np.where((dist_norm < 1.06)[..., None], 0.78, 1.0)
    rgb = np.where(sand_mask[..., None], rgb * (1.0 - sand_blend * 0.90) + (bank_col * wet_factor) * (sand_blend * 0.90), rgb)
    if bank_kind in ("neon", "orbital"):
        glow_rim = (dist_norm >= 0.95) & (dist_norm < 1.04)
        rim_c = np.array([76.0, 244.0, 255.0], dtype=np.float32) if bank_kind == "orbital" else np.array([244.0, 86.0, 232.0], dtype=np.float32)
        rgb[glow_rim] = rim_c

    water_mask = dist_norm < 0.98
    w_depth = np.clip(1.0 - dist_norm, 0.0, 1.0)[..., None]
    if rprof["is_frozen"]:
        # Gleaming frozen pale-blue cracked ice sheet across the river!
        w_deep = np.array([124.0, 174.0, 212.0], dtype=np.float32)
        w_shal = np.array([214.0, 236.0, 250.0], dtype=np.float32)
        w_col = w_shal * (1.0 - w_depth * 0.58) + w_deep * (w_depth * 0.58)
        cracks = (np.abs(np.sin(xx_f * 0.035 + yy_f * 0.062 + n2 * 9.0)) < 0.045).astype(np.float32)[..., None]
        w_col = w_col * (1.0 - cracks * 0.55) + np.array([248.0, 253.0, 255.0], dtype=np.float32) * (cracks * 0.55)
    elif rprof["is_flood"]:
        # Churning muddy-teal swollen Great Flood water!
        w_deep = np.array([24.0, 74.0, 96.0], dtype=np.float32)
        w_shal = np.array([78.0, 128.0, 138.0], dtype=np.float32)
        w_col = w_shal * (1.0 - w_depth * 0.72) + w_deep * (w_depth * 0.72)
        churn = (np.sin(xx_f * 0.08 + yy_f * 0.14 + n3 * 8.0) * 0.5 + 0.5) ** 2
        foam = ((dist_norm > 0.76) & (dist_norm < 0.97)).astype(np.float32) * (0.45 + 0.30 * n3)
        w_col += churn[..., None] * 24.0 + foam[..., None] * np.array([224.0, 240.0, 242.0], dtype=np.float32)
    else:
        w_deep = np.array(pal["water_deep"], dtype=np.float32)
        w_shal = np.array(pal["water_shallow"], dtype=np.float32)
        w_col = w_shal * (1.0 - w_depth * 0.80) + w_deep * (w_depth * 0.80)
        ripple = (np.sin(xx_f * 0.045 + yy_f * 0.16 + n2 * 5.0) * 0.5 + 0.5)
        caustic = (np.sin(xx_f * 0.09 - yy_f * 0.12 + n3 * 6.0) * 0.5 + 0.5) ** 3
        foam = ((dist_norm > 0.86) & (dist_norm < 0.97)).astype(np.float32) * (0.36 + 0.24 * n3)
        w_col += (ripple[..., None] * 14.0) + (caustic[..., None] * 16.0) + foam[..., None] * np.array([224.0, 246.0, 250.0], dtype=np.float32)
    rgb = np.where(water_mask[..., None], w_col, rgb)

    sun_g = np.clip(1.0 - (xx_f + yy_f) / (WORLD_SIZE * 1.90), 0.0, 1.0)[..., None] * 0.14
    sun_rgb = np.array(pal["sun_tint"], dtype=np.float32)
    rgb = rgb * (1.0 - sun_g) + sun_rgb * sun_g
    return Image.fromarray(np.clip(rgb, 0, 255).astype(np.uint8), mode="RGB")


def _draw_scenic_north_horizon(
    draw: ImageDraw.ImageDraw,
    day: int,
    raw_era: str,
    season_name: str,
    pal: dict[str, Any],
    *,
    is_snowy: bool = False,
    is_volcano: bool = False,
) -> None:
    """Draws a layered scenic snow-capped mountain range, alpine waterfall, or erupting volcano along y=0..330."""
    if season_name == "Moon Base":
        # Rim-lit silver lunar craters across the entire surface for instant Moon Base identity!
        mrng = random.Random(2103)
        for _ in range(42):
            cx_m = mrng.uniform(90, WORLD_SIZE - 90)
            cy_m = mrng.uniform(90, WORLD_SIZE - 90)
            if math.hypot(cx_m - PLAZA_X, cy_m - PLAZA_Y) < 280:
                continue
            r_m = mrng.uniform(22.0, 74.0)
            draw.ellipse((cx_m - r_m, cy_m - r_m * 0.72, cx_m + r_m, cy_m + r_m * 0.72), fill=(84, 88, 98, 130), outline=(196, 202, 214, 150), width=3)
            draw.ellipse((cx_m - r_m * 0.76, cy_m - r_m * 0.50, cx_m + r_m * 0.70, cy_m + r_m * 0.54), fill=(68, 72, 82, 115))
        return

    if season_name not in ("Earth", "Frostpunk Ice Age"):
        return

    re_name = str(raw_era or "Cave Era").strip()
    is_cyber = (re_name == "Cyber Age")
    is_space = (re_name == "Space Age")
    if is_cyber:
        rock_l, rock_r, cap_col = (56, 46, 98), (34, 28, 66), (176, 132, 236)
    elif is_space:
        rock_l, rock_r, cap_col = (68, 92, 118), (44, 64, 88), (186, 234, 250)
    elif is_snowy:
        rock_l, rock_r, cap_col = (138, 156, 178), (94, 114, 138), (244, 250, 255)
    elif is_volcano:
        rock_l, rock_r, cap_col = (88, 76, 72), (56, 48, 46), (124, 108, 100)
    else:
        rock_l, rock_r, cap_col = (118, 126, 118), (78, 86, 82), (236, 244, 250)

    # Soft feathered distant atmospheric horizon gradient (zero hard edge!)
    for hi_s in range(6):
        y_b = int(56 * (hi_s + 1))
        a_b = max(10, int(28 - hi_s * 4))
        draw.rectangle((0, hi_s * 46, WORLD_SIZE, y_b + 30), fill=(*rock_r, a_b))

    # Distant background silhouette ridge for rich atmospheric depth
    bg_col = _lerp_rgb(rock_l, (176, 198, 224) if not is_cyber else (92, 68, 152), 0.35)
    for bpx, bhw, btop in ((280, 260, 14), (820, 290, 24), (1340, 280, 18), (1860, 270, 22), (2180, 240, 32)):
        draw.polygon([(bpx - bhw, 315), (bpx, btop), (bpx + bhw, 315)], fill=(*bg_col, 145))

    peaks = [
        (160, 345, 235, 86), (420, 355, 255, 68), (690, 350, 240, 74),
        (955, 342, 225, 62), (1200, 338, 250, 52), (1465, 344, 228, 66),
        (1735, 352, 250, 68), (2020, 350, 245, 78), (2260, 346, 220, 88),
    ]
    for idx_p, (px, base_y, half_w, top_y) in enumerate(peaks):
        is_main_volc = is_volcano and idx_p in (3, 4)
        draw.ellipse((px - half_w * 0.94, base_y - 26, px + half_w * 0.98, base_y + 34), fill=(16, 24, 22, 62))
        if is_main_volc:
            # Dramatic erupting 536 AD twin volcanic cone with molten caldera & glowing magma rivers visible below HUD!
            draw.polygon([(px - half_w, base_y), (px - 42, top_y + 36), (px + 42, top_y + 36), (px + half_w, base_y)], fill=(62, 48, 44), outline=(30, 22, 20), width=3)
            draw.polygon([(px, top_y + 36), (px + 42, top_y + 36), (px + half_w, base_y), (px + 18, base_y)], fill=(38, 30, 28))
            _draw_radial_glow(draw, px, top_y + 42, 165.0, (255, 92, 24), 178)
            draw.ellipse((px - 44, top_y + 24, px + 44, top_y + 52), fill=(255, 86, 20), outline=(255, 222, 86), width=3)
            for lv in (-18, 0, 16):
                draw.line(
                    [(px + lv, top_y + 46), (px + lv * 2.4, top_y + 135), (px + lv * 3.8 + 8, base_y - 46), (px + lv * 4.5, base_y - 4)],
                    fill=(255, 108, 22, 242), width=9,
                )
                draw.line(
                    [(px + lv, top_y + 46), (px + lv * 2.4, top_y + 135), (px + lv * 3.8 + 8, base_y - 46)],
                    fill=(255, 232, 104, 235), width=4,
                )
        else:
            # Left sunlit slope + crisp specular ridge + shadowed right slope + sculpted multi-point snowcap
            draw.polygon([(px - half_w, base_y), (px, top_y), (px + half_w, base_y)], fill=rock_l, outline=(36, 42, 46, 170), width=3)
            draw.polygon([(px, top_y), (px + half_w, base_y), (px + 18, base_y)], fill=rock_r)
            cap_h = (base_y - top_y) * (0.64 if is_snowy else 0.44)
            cw_l = half_w * (cap_h / max(1.0, base_y - top_y))
            cy_c = top_y + cap_h
            draw.polygon(
                [(px, top_y), (px - cw_l, cy_c), (px - cw_l * 0.42, cy_c - 18), (px, cy_c + 14), (px + cw_l * 0.48, cy_c - 14), (px + cw_l, cy_c)],
                fill=cap_col,
            )
            # Cool blue-violet shadow on right side of snowcap for crisp 3D relief
            cap_sh = _lerp_rgb(cap_col, rock_r, 0.28)
            draw.polygon([(px, top_y), (px, cy_c + 14), (px + cw_l * 0.48, cy_c - 14), (px + cw_l, cy_c)], fill=cap_sh)
            draw.line((px - half_w * 0.96, base_y, px, top_y), fill=(255, 250, 234, 62), width=2)

    # Shimmering alpine waterfall cascading down the north-west mountain cliff into a sparkling turquoise plunge pool!
    if not is_volcano:
        wf_x, wf_y0, wf_y1 = 835.0, 178.0, 362.0
        wf_col = (182, 224, 246, 230) if is_snowy else ((96, 232, 255, 220) if is_cyber else (72, 206, 238, 232))
        _draw_radial_glow(draw, wf_x, wf_y1, 96.0, (186, 244, 255), 78)
        draw.rounded_rectangle((wf_x - 22, wf_y0, wf_x + 22, wf_y1), radius=8, fill=wf_col, outline=(232, 250, 255, 205), width=2)
        for sx_w in (-11, -1, 10):
            draw.line((wf_x + sx_w, wf_y0 + 10, wf_x + sx_w, wf_y1 - 8), fill=(246, 254, 255, 205), width=3)
        draw.ellipse((wf_x - 86, wf_y1 - 26, wf_x + 86, wf_y1 + 38), fill=(*pal["water_shallow"], 220), outline=(228, 248, 255, 210), width=3)
        draw.ellipse((wf_x - 48, wf_y1 - 14, wf_x + 48, wf_y1 + 16), fill=(244, 254, 255, 175))
        for bx_r, by_r, br_r in ((-74, 4, 15), (-52, 26, 12), (56, 24, 14), (78, 2, 13)):
            b_fill = (218, 232, 244) if is_snowy else (112, 118, 114)
            draw.ellipse((wf_x + bx_r - br_r, wf_y1 + by_r - br_r * 0.7, wf_x + bx_r + br_r, wf_y1 + by_r + br_r * 0.7), fill=b_fill, outline=(46, 52, 54), width=2)
            draw.ellipse((wf_x + bx_r - br_r * 0.6, wf_y1 + by_r - br_r * 0.55, wf_x + bx_r + br_r * 0.1, wf_y1 + by_r - br_r * 0.1), fill=(240, 246, 248, 115))


def _draw_lit_window(
    draw: Any,
    x0: float,
    y0: float,
    x1: float,
    y1: float,
    col: tuple[int, int, int],
    frame_col: tuple[int, int, int] = (46, 36, 28),
    glow: bool = True,
) -> None:
    """Draws a crisp framed glowing window with subtle warm/neon ambient spill and glass specular."""
    if glow:
        cx, cy = (x0 + x1) * 0.5, (y0 + y1) * 0.5
        rx, ry = (x1 - x0) * 1.15, (y1 - y0) * 1.05
        draw.ellipse((cx - rx, cy - ry, cx + rx, cy + ry), fill=(*col, 42))
    draw.rectangle((x0 - 0.8, y0 - 0.8, x1 + 0.8, y1 + 0.8), fill=frame_col)
    draw.rectangle((x0, y0, x1, y1), fill=col)
    # Bright inner upper-left highlight pane
    hi = tuple(min(255, c + 55) for c in col)
    draw.rectangle((x0 + 0.6, y0 + 0.6, x0 + (x1 - x0) * 0.55, y0 + (y1 - y0) * 0.45), fill=hi)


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
    outline: tuple[int, int, int, int] = (26, 20, 16, 190),
    shadow: bool = True,
) -> None:
    if shadow:
        # Soft two-tier cast shadow + tight ambient-occlusion contact base shadow
        sh_dx = height * 0.54 + 9.0
        sh_dy = height * 0.25 + 4.5
        draw.polygon(
            [
                (cx - hw * 0.92, cy + 2),
                (cx, cy + hd + 3),
                (cx + hw + 2, cy + 2),
                (cx + hw + sh_dx, cy + sh_dy),
                (cx + sh_dx, cy + hd + sh_dy),
                (cx - hw * 0.52 + sh_dx * 0.46, cy + hd * 0.72 + sh_dy * 0.46),
            ],
            fill=(14, 18, 16, 54),
        )
        draw.polygon(
            [(cx - hw * 1.05, cy + 1), (cx, cy + hd + 4), (cx + hw * 1.06, cy + 1), (cx, cy - hd * 0.4)],
            fill=(12, 16, 14, 52),
        )
    # Main sunlit left wall & shadowed right wall
    draw.polygon([(cx - hw, cy), (cx, cy + hd), (cx, cy + hd - height), (cx - hw, cy - height)], fill=col_left, outline=outline)
    draw.polygon([(cx, cy + hd), (cx + hw, cy), (cx + hw, cy - height), (cx, cy + hd - height)], fill=col_right, outline=outline)
    # Ground-contact darkening strip (ambient occlusion band on lower 28% of both walls)
    ao_h = max(3.0, height * 0.28)
    draw.polygon([(cx - hw + 0.6, cy), (cx, cy + hd), (cx, cy + hd - ao_h), (cx - hw + 0.6, cy - ao_h)], fill=(18, 16, 22, 34))
    draw.polygon([(cx, cy + hd), (cx + hw - 0.6, cy), (cx + hw - 0.6, cy - ao_h), (cx, cy + hd - ao_h)], fill=(12, 12, 18, 44))
    # Subtle sunlit upper cornice sheen on left wall
    hi_h = max(2.0, height * 0.16)
    draw.polygon([(cx - hw + 0.6, cy - height + hi_h), (cx, cy + hd - height + hi_h), (cx, cy + hd - height), (cx - hw + 0.6, cy - height)], fill=(255, 250, 234, 34))
    # Top roof plane with subtle beveled inner highlight
    draw.polygon([(cx, cy - hd - height), (cx + hw, cy - height), (cx, cy + hd - height), (cx - hw, cy - height)], fill=col_top, outline=outline)
    top_hi = tuple(min(255, c + 26) for c in col_top)
    draw.line([(cx - hw * 0.94, cy - height), (cx, cy - hd * 0.94 - height), (cx + hw * 0.94, cy - height)], fill=(*top_hi, 175), width=1)
    # Crisp bright vertical corner bevel highlighting the 2.5D edge facing the camera
    edge_hi = tuple(min(255, c + 30) for c in col_left)
    draw.line((cx, cy + hd - height + 1, cx, cy + hd - 1), fill=(*edge_hi, 120), width=1)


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
    outline: tuple[int, int, int, int] = (32, 20, 14, 195),
) -> None:
    oh = hw * 1.16
    od = hd * 1.16
    y0 = cy - base_h
    peak = (cx, y0 - peak_h)
    # Soft eave overhang drop shadow onto walls underneath
    draw.line([(cx - hw * 1.03, y0 + 2.5), (cx, y0 + hd + 3.0), (cx + hw * 1.03, y0 + 2.5)], fill=(16, 12, 10, 92), width=3)
    draw.polygon([(cx - oh, y0), (cx, y0 + od), peak], fill=col_l, outline=outline)
    draw.polygon([(cx + oh, y0), (cx, y0 + od), peak], fill=col_r, outline=outline)
    draw.polygon([(cx - oh, y0), (cx, y0 - od), peak], fill=tuple(min(255, c + 20) for c in col_l), outline=outline)
    draw.polygon([(cx + oh, y0), (cx, y0 - od), peak], fill=col_l, outline=outline)
    # Subtle roof tile/shingle horizontal rib lines for illustrated texture
    rib_l = tuple(max(0, c - 24) for c in col_l)
    rib_r = tuple(max(0, c - 24) for c in col_r)
    for frac in (0.34, 0.66):
        lx0 = cx - oh * (1.0 - frac)
        ly0 = y0 - peak_h * frac
        mx = cx
        my = y0 + od * (1.0 - frac) - peak_h * frac
        rx0 = cx + oh * (1.0 - frac)
        draw.line((lx0, ly0, mx, my), fill=(*rib_l, 118), width=1)
        draw.line((mx, my, rx0, ly0), fill=(*rib_r, 118), width=1)
    # Sunlit ridge highlight leading up to peak
    ridge_hi = tuple(min(255, c + 38) for c in col_l)
    draw.line((cx - oh * 0.96, y0, peak[0], peak[1]), fill=(*ridge_hi, 165), width=1)
    draw.line((cx, y0 + od * 0.96, peak[0], peak[1]), fill=(*ridge_hi, 130), width=1)


def _draw_tree(
    draw: ImageDraw.ImageDraw,
    x: float,
    y: float,
    scale: float,
    pal: dict[str, Any],
    variant: int,
    is_frosted: bool = False,
    raw_era: str = "",
) -> None:
    r = 16 * scale
    ow = max(1, int(round(1.6 * min(1.5, scale))))
    tree_out = (20, 30, 18, 198)
    re_name = str(raw_era or "").strip()

    # Lush ornamental accent foliage (blossoms in Renaissance/Solarpunk, golden cypress in Classical, neon pines in Cyber!)
    is_blossom = (not is_frosted) and (variant % 7 == 5) and re_name in ("Renaissance", "Solarpunk Age", "Classical Age", "Modern Age", "")
    is_autumn = (not is_frosted) and (variant % 9 == 4) and re_name in ("Medieval Age", "Renaissance", "Industrial Age", "Bronze Age")
    is_cyber_tree = (not is_frosted) and (re_name == "Cyber Age")
    is_space_tree = (not is_frosted) and (re_name == "Space Age")

    if is_cyber_tree:
        col_a, col_b, col_hi = (54, 34, 96), (112, 48, 168), (242, 92, 232) if variant % 2 == 0 else (76, 236, 252)
        tree_out = (24, 14, 46, 220)
    elif is_space_tree:
        col_a, col_b, col_hi = (32, 96, 108), (54, 144, 154), (108, 238, 246)
    elif is_blossom:
        col_a, col_b, col_hi = (206, 118, 148), (238, 158, 182), (255, 212, 224)
    elif is_autumn:
        col_a, col_b, col_hi = (174, 102, 34), (218, 146, 44), (248, 198, 72)
    else:
        col_a, col_b, col_hi = pal["tree_a"], pal["tree_b"], pal["tree_hi"]

    # Soft grounded ambient shadow ellipse + long golden-hour directional shadow
    draw.ellipse((x - r * 0.72, y - r * 0.28, x + r * 0.80, y + r * 0.40), fill=(12, 20, 14, 84))
    draw.ellipse((x - r * 0.12, y - r * 0.24, x + r * 2.30, y + r * 0.92), fill=(16, 26, 16, 48))
    # Flared trunk with sunlit left bark, shaded right bark & tiny root flare
    draw.polygon(
        [(x - 4.8 * scale, y + 3.2 * scale), (x + 4.8 * scale, y + 3.2 * scale), (x + 3.0 * scale, y - 12.0 * scale), (x - 3.0 * scale, y - 12.0 * scale)],
        fill=(102, 66, 40) if not is_cyber_tree else (52, 42, 76),
        outline=(38, 24, 16, 210), width=max(1, ow - 1),
    )
    draw.polygon(
        [(x, y + 3.2 * scale), (x + 4.8 * scale, y + 3.2 * scale), (x + 3.0 * scale, y - 12.0 * scale), (x, y - 12.0 * scale)],
        fill=(66, 42, 24) if not is_cyber_tree else (32, 24, 52),
    )
    if variant % 2 == 0:
        # 4-tier lush conifer pine with sunlit left bevel, deep right shadow & pillowy snowdrifts
        for ty, tw, th, col in (
            (-6, 1.24, 1.32, col_a),
            (-15, 1.02, 1.26, col_a),
            (-24, 0.80, 1.20, col_b),
            (-32, 0.56, 1.06, col_hi),
        ):
            by = y + ty * scale
            draw.polygon([(x - r * tw, by), (x, by + r * 0.22), (x + r * tw, by), (x, by - r * th)], fill=col, outline=tree_out, width=ow)
            draw.polygon([(x, by + r * 0.22), (x + r * tw * 0.95, by), (x, by - r * th * 0.95)], fill=(12, 20, 16, 48))
            draw.line((x - r * tw * 0.88, by - r * 0.04, x, by - r * th * 0.94), fill=(255, 252, 224, 56 if not is_cyber_tree else 110), width=1)
            if is_frosted:
                draw.polygon(
                    [(x - r * tw * 0.62, by - r * th * 0.36), (x, by - r * th * 0.24), (x + r * tw * 0.62, by - r * th * 0.36), (x, by - r * th)],
                    fill=(242, 250, 255, 228),
                )
    else:
        # Multi-lobed painterly deciduous/blossom canopy with rim glow & dappled leaf clusters
        draw.ellipse((x - r * 1.14, y - r * 2.02, x + r * 1.14, y - r * 0.14), fill=col_a, outline=tree_out, width=ow)
        draw.ellipse((x - r * 1.24, y - r * 1.56, x - r * 0.10, y - r * 0.34), fill=col_a, outline=tree_out, width=max(1, ow - 1))
        draw.ellipse((x + r * 0.08, y - r * 1.60, x + r * 1.22, y - r * 0.34), fill=col_a, outline=tree_out, width=max(1, ow - 1))
        # Shaded lower-right underside crescent for deep 3D puffiness
        draw.chord((x - r * 1.08, y - r * 1.94, x + r * 1.10, y - r * 0.18), 10, 165, fill=(14, 22, 18, 46))
        draw.ellipse((x - r * 1.02, y - r * 2.16, x + r * 0.92, y - r * 0.36), fill=col_a)
        draw.ellipse((x - r * 0.98, y - r * 2.34, x + r * 0.74, y - r * 0.62), fill=col_b)
        draw.ellipse((x - r * 0.80, y - r * 2.24, x + r * 0.28, y - r * 1.16), fill=col_hi)
        # Dappled sunlight leaf sparkle puffs on crown
        for dx_l, dy_l, dr_l in ((-0.46, -1.96, 0.26), (-0.12, -2.08, 0.22), (0.24, -1.78, 0.18), (-0.64, -1.52, 0.20)):
            draw.ellipse((x + (dx_l - dr_l) * r, y + (dy_l - dr_l) * r, x + (dx_l + dr_l) * r, y + (dy_l + dr_l) * r), fill=(255, 252, 220, 68 if not is_blossom else 108))
        if is_frosted:
            draw.ellipse((x - r * 0.92, y - r * 2.30, x + r * 0.78, y - r * 1.24), fill=(240, 249, 255, 226))
            draw.ellipse((x - r * 0.60, y - r * 2.34, x + r * 0.28, y - r * 1.62), fill=(252, 254, 255, 238))


def _make_tree_sprite(
    pal: dict[str, Any],
    variant: int,
    is_frosted: bool = False,
    raw_era: str = "",
) -> Image.Image:
    """Renders a 2x supersampled anti-aliased RGBA tree sprite (110x120, anchor at (55, 96))."""
    tw, th = 110, 120
    hi = Image.new("RGBA", (tw * 2, th * 2), (0, 0, 0, 0))
    sd = _ScaledDraw(ImageDraw.Draw(hi, "RGBA"), 2.0)
    _draw_tree(sd, 55.0, 96.0, 1.0, pal, variant, is_frosted=is_frosted, raw_era=raw_era)
    return hi.resize((tw, th), Image.Resampling.LANCZOS)


def _draw_custom_resource(
    draw: Any,
    cx: float,
    cy: float,
    kind: str,
    pal: dict[str, Any],
    is_frosted: bool = False,
) -> None:
    """Draws a crisp procedural 2.5D viewer-requested map resource centered at base `(cx, cy)`."""
    k = str(kind or "berry_grove").strip().lower()
    ink = (34, 28, 24)
    # Soft grounded ambient shadow + landscaped oval turf pad.
    draw.ellipse((cx - 56, cy - 22, cx + 60, cy + 24), fill=(12, 18, 12, 62))
    pad_col = (214, 232, 244, 210) if is_frosted else (112, 156, 78, 185)
    pad_rim = (156, 188, 208, 195) if is_frosted else (74, 112, 52, 185)
    if k in ("holo_kiosk", "drone_pad", "comm_dish", "bio_dome"):
        pad_col = (54, 68, 86, 225)
        pad_rim = (72, 214, 246, 210)
    elif k in ("helipad", "stadium", "train_depot"):
        pad_col = (102, 108, 116, 225)
        pad_rim = (64, 68, 74, 220)
    elif k in ("stone_quarry", "ore_mine"):
        pad_col = (146, 134, 112, 220)
        pad_rim = (96, 86, 70, 210)
    draw.ellipse((cx - 52, cy - 22, cx + 52, cy + 18), fill=pad_col, outline=pad_rim, width=2)

    if k == "berry_grove":
        for bx, by, br, bc in (
            (-26, -4, 16, (48, 118, 48)),
            (22, -5, 16, (44, 110, 44)),
            (-10, -14, 18, (60, 138, 56)),
            (12, -12, 17, (54, 128, 52)),
            (0, -4, 16, (68, 148, 60)),
        ):
            draw.ellipse((cx + bx - br, cy + by - br, cx + bx + br, cy + by + br * 0.72), fill=bc, outline=(28, 66, 28), width=2)
        for rx, ry, col in (
            (-28, -8, (224, 42, 68)), (-18, -2, (112, 66, 212)), (-12, -18, (238, 58, 82)),
            (-4, -10, (226, 40, 64)), (8, -16, (98, 58, 206)), (18, -10, (238, 56, 78)),
            (26, -3, (220, 44, 66)), (4, -3, (116, 70, 218)), (-20, -11, (248, 86, 104)),
        ):
            draw.ellipse((cx + rx - 3.2, cy + ry - 3.2, cx + rx + 3.2, cy + ry + 3.2), fill=col)
        draw.rounded_rectangle((cx + 28, cy - 1, cx + 44, cy + 11), radius=3, fill=(176, 122, 64), outline=ink, width=1)

    elif k == "campfire_ring":
        for i in range(4):
            ang = math.radians(35 + i * 90)
            lx, ly = cx + 30 * math.cos(ang), cy - 2 + 12 * math.sin(ang)
            draw.rounded_rectangle((lx - 10, ly - 4, lx + 10, ly + 4), radius=3, fill=(138, 88, 46), outline=ink, width=1)
        for i in range(10):
            ang = math.radians(i * 36)
            sx, sy = cx + 16 * math.cos(ang), cy - 2 + 8 * math.sin(ang)
            draw.ellipse((sx - 4.8, sy - 3.6, sx + 4.8, sy + 3.6), fill=(146, 144, 138), outline=(72, 70, 66), width=1)
        draw.ellipse((cx - 12, cy - 8, cx + 12, cy + 4), fill=(255, 168, 44, 110))
        draw.line((cx - 10, cy + 1, cx + 10, cy - 7), fill=(96, 56, 28), width=4)
        draw.line((cx - 10, cy - 7, cx + 10, cy + 1), fill=(116, 68, 34), width=4)
        draw.polygon([(cx, cy - 34), (cx - 12, cy - 6), (cx, cy + 1), (cx + 12, cy - 6)], fill=(246, 98, 28))
        draw.polygon([(cx, cy - 26), (cx - 7, cy - 6), (cx, cy - 1), (cx + 7, cy - 6)], fill=(255, 198, 48))
        draw.polygon([(cx, cy - 17), (cx - 3.5, cy - 6), (cx + 3.5, cy - 6)], fill=(255, 248, 196))

    elif k == "stone_circle":
        for i in range(6):
            ang = math.radians(180 + i * 36)
            sx, sy = cx + 32 * math.cos(ang), cy - 3 + 12 * math.sin(ang)
            h = 28 + (i % 2) * 8
            draw.rounded_rectangle((sx - 7, sy - h, sx + 7, sy + 2), radius=3, fill=(154, 158, 152), outline=(66, 70, 66), width=2)
            draw.rectangle((sx - 5, sy - h + 3, sx - 1, sy - 4), fill=(192, 196, 188, 140))
        # Iconic center trilithon arch.
        draw.rounded_rectangle((cx - 16, cy - 42, cx - 6, cy + 2), radius=2, fill=(140, 146, 140), outline=(58, 62, 58), width=2)
        draw.rounded_rectangle((cx + 6, cy - 42, cx + 16, cy + 2), radius=2, fill=(140, 146, 140), outline=(58, 62, 58), width=2)
        draw.rounded_rectangle((cx - 21, cy - 52, cx + 21, cy - 39), radius=3, fill=(166, 170, 162), outline=(58, 62, 58), width=2)

    elif k == "hunting_camp":
        for tx, ty, sc, col in ((-18, 2, 1.0, (226, 194, 142)), (18, 0, 0.86, (206, 166, 114))):
            draw.line((cx + tx - 5 * sc, ty + cy - 48 * sc, cx + tx + 20 * sc, ty + cy + 2), fill=(104, 64, 34), width=2)
            draw.line((cx + tx + 5 * sc, ty + cy - 48 * sc, cx + tx - 20 * sc, ty + cy + 2), fill=(104, 64, 34), width=2)
            draw.polygon([(cx + tx, cy + ty - 42 * sc), (cx + tx - 22 * sc, cy + ty + 2), (cx + tx + 22 * sc, cy + ty + 2)], fill=col, outline=ink, width=2)
            draw.polygon([(cx + tx, cy + ty - 18 * sc), (cx + tx - 7 * sc, cy + ty + 2), (cx + tx + 7 * sc, cy + ty + 2)], fill=(54, 34, 22))
            draw.line((cx + tx - 14 * sc, cy + ty - 14 * sc, cx + tx + 14 * sc, cy + ty - 14 * sc), fill=(176, 68, 42), width=2)
        draw.ellipse((cx - 4, cy + 4, cx + 4, cy + 10), fill=(255, 168, 44))

    elif k == "fishing_pier":
        draw.ellipse((cx - 50, cy - 12, cx + 50, cy + 18), fill=(52, 142, 188, 225), outline=(34, 102, 142), width=2)
        draw.arc((cx - 34, cy - 2, cx - 6, cy + 12), 190, 350, fill=(196, 238, 255, 190), width=2)
        for px in range(-28, 30, 8):
            draw.rectangle((cx + px, cy - 22, cx + px + 6, cy + 6), fill=(166, 116, 66), outline=(88, 56, 28), width=1)
        for bx in (-26, 24):
            draw.rectangle((cx + bx - 3, cy - 30, cx + bx + 3, cy + 8), fill=(118, 76, 40), outline=ink, width=1)
        draw.line((cx + 24, cy - 26, cx + 46, cy - 44), fill=(104, 68, 34), width=2)
        draw.line((cx + 46, cy - 44, cx + 44, cy + 4), fill=(230, 244, 252, 200), width=1)
        draw.rectangle((cx - 18, cy - 26, cx - 6, cy - 14), fill=(188, 136, 72), outline=ink, width=1)

    elif k == "pond":
        w_fill = (168, 218, 238, 235) if is_frosted else (48, 152, 196, 238)
        w_hi = (228, 248, 255, 185) if is_frosted else (106, 206, 236, 195)
        draw.ellipse((cx - 46, cy - 18, cx + 46, cy + 15), fill=w_fill, outline=(36, 104, 138), width=2)
        draw.ellipse((cx - 30, cy - 12, cx + 14, cy + 4), fill=w_hi)
        for sx, sy, sr in ((-42, -4, 6), (-36, 8, 5), (38, -8, 6), (42, 4, 5), (14, -17, 5), (-18, -16, 5)):
            draw.ellipse((cx + sx - sr, cy + sy - sr * 0.65, cx + sx + sr, cy + sy + sr * 0.65), fill=(142, 144, 136), outline=(74, 76, 70), width=1)
        for lx, ly in ((-20, 2), (16, 4), (4, -8)):
            draw.pieslice((cx + lx - 7, cy + ly - 4.5, cx + lx + 7, cy + ly + 4.5), 25, 335, fill=(58, 154, 76), outline=(28, 86, 42))
        draw.ellipse((cx - 22, cy, cx - 17, cy + 3.5), fill=(255, 192, 216))
        # Cute tiny white duck!
        draw.ellipse((cx + 2, cy - 3, cx + 11, cy + 3), fill=(252, 252, 248), outline=ink, width=1)
        draw.ellipse((cx + 8, cy - 7, cx + 13, cy - 2), fill=(252, 252, 248), outline=ink, width=1)
        draw.polygon([(cx + 12.5, cy - 5), (cx + 16, cy - 4), (cx + 12.5, cy - 3)], fill=(246, 168, 36))

    elif k == "timber_camp":
        for row, count in ((0, 5), (1, 4), (2, 3), (3, 2)):
            for i in range(count):
                lx = cx - 24 + (i + row * 0.5) * 9.5
                ly = cy + 2 - row * 7.5
                draw.rounded_rectangle((lx - 10, ly - 4.5, lx + 8, ly + 4.5), radius=3, fill=(138, 86, 44), outline=ink, width=1)
                draw.ellipse((lx + 3, ly - 4, lx + 9.5, ly + 4), fill=(224, 188, 134), outline=(92, 58, 28), width=1)
        # Chopping stump & axe.
        draw.rounded_rectangle((cx + 22, cy - 8, cx + 38, cy + 6), radius=3, fill=(128, 80, 40), outline=ink, width=1)
        draw.ellipse((cx + 22, cy - 11, cx + 38, cy - 4), fill=(226, 192, 140), outline=ink, width=1)
        draw.line((cx + 30, cy - 8, cx + 40, cy - 24), fill=(154, 102, 52), width=3)
        draw.polygon([(cx + 25, cy - 13), (cx + 33, cy - 8), (cx + 31, cy - 17)], fill=(184, 194, 206), outline=ink, width=1)

    elif k in ("herb_garden", "flower_park"):
        beds = ((-28, -14, -4, -1), (4, -14, 28, -1), (-28, 2, -4, 13), (4, 2, 28, 13))
        colors = (
            ((112, 188, 104), (168, 128, 224), (242, 228, 136), (92, 174, 136))
            if k == "herb_garden"
            else ((244, 78, 98), (255, 206, 54), (196, 108, 246), (255, 136, 178))
        )
        draw.rectangle((cx - 4, cy - 16, cx + 4, cy + 15), fill=(214, 204, 182))
        draw.rectangle((cx - 32, cy - 2, cx + 32, cy + 3), fill=(214, 204, 182))
        for (x0, y0, x1, y1), fcol in zip(beds, colors):
            draw.rounded_rectangle((cx + x0, cy + y0, cx + x1, cy + y1), radius=3, fill=(92, 66, 44), outline=ink, width=1)
            draw.rounded_rectangle((cx + x0 + 2, cy + y0 + 2, cx + x1 - 2, cy + y1 - 2), radius=2, fill=(58, 128, 56))
            for fx in range(x0 + 6, x1 - 3, 6):
                for fy in (y0 + 5, y1 - 4):
                    draw.ellipse((cx + fx - 2.6, cy + fy - 2.6, cx + fx + 2.6, cy + fy + 2.6), fill=fcol)
        if k == "flower_park":
            draw.ellipse((cx - 7, cy - 5, cx + 7, cy + 5), fill=(98, 198, 232), outline=(218, 214, 206), width=2)

    elif k == "sheep_pasture":
        # Split-rail wooden paddock fence.
        draw.rounded_rectangle((cx - 44, cy - 18, cx + 44, cy + 12), radius=6, fill=(116, 174, 72), outline=(138, 92, 48), width=3)
        for px in (-44, -22, 0, 22, 44):
            draw.rectangle((cx + px - 2, cy - 24, cx + px + 2, cy - 14), fill=(118, 76, 38))
            draw.rectangle((cx + px - 2, cy + 6, cx + px + 2, cy + 16), fill=(118, 76, 38))
        for sx, sy in ((-22, -6), (4, -10), (22, -2), (-6, 3)):
            draw.ellipse((cx + sx - 8, cy + sy - 5, cx + sx + 8, cy + sy + 4), fill=(250, 248, 240), outline=(126, 122, 112), width=1)
            draw.ellipse((cx + sx + 5, cy + sy - 4, cx + sx + 11, cy + sy + 1), fill=(52, 48, 44))

    elif k == "stone_well":
        draw.ellipse((cx - 18, cy - 10, cx + 18, cy + 8), fill=(154, 152, 146), outline=ink, width=2)
        draw.rectangle((cx - 18, cy - 16, cx + 18, cy - 1), fill=(164, 162, 156), outline=ink, width=2)
        draw.ellipse((cx - 15, cy - 22, cx + 15, cy - 10), fill=(56, 154, 206), outline=(124, 122, 118), width=3)
        draw.line((cx - 14, cy - 16, cx - 14, cy - 42), fill=(116, 74, 38), width=4)
        draw.line((cx + 14, cy - 16, cx + 14, cy - 42), fill=(116, 74, 38), width=4)
        draw.line((cx - 14, cy - 34, cx + 14, cy - 34), fill=(92, 58, 28), width=2)
        draw.line((cx, cy - 34, cx, cy - 20), fill=(182, 156, 108), width=1)
        draw.polygon([(cx, cy - 58), (cx - 26, cy - 38), (cx + 26, cy - 38)], fill=(178, 76, 48), outline=ink, width=2)

    elif k in ("wheat_field", "vineyard"):
        base_f = (224, 182, 64) if k == "wheat_field" else (88, 142, 62)
        stripe = (196, 144, 38) if k == "wheat_field" else (62, 106, 44)
        draw.polygon([(cx - 46, cy - 2), (cx, cy - 22), (cx + 46, cy - 2), (cx, cy + 16)], fill=base_f, outline=(126, 92, 36), width=2)
        for i in range(-3, 4):
            off = i * 9
            draw.line((cx - 22 + off, cy - 11 + off * 0.42, cx + 22 + off, cy + 7 + off * 0.42), fill=stripe, width=3)
            if k == "vineyard":
                draw.ellipse((cx + off - 3, cy - 3 + off * 0.42, cx + off + 3, cy + 3 + off * 0.42), fill=(112, 46, 156))
        if k == "wheat_field":
            # Cute scarecrow!
            draw.line((cx, cy - 6, cx, cy - 28), fill=(116, 74, 36), width=3)
            draw.line((cx - 10, cy - 20, cx + 10, cy - 20), fill=(116, 74, 36), width=3)
            draw.ellipse((cx - 4.5, cy - 33, cx + 4.5, cy - 24), fill=(242, 206, 128), outline=ink, width=1)
            draw.polygon([(cx, cy - 41), (cx - 8, cy - 32), (cx + 8, cy - 32)], fill=(182, 114, 42))

    elif k in ("stone_quarry", "ore_mine"):
        draw.polygon([(cx - 44, cy + 2), (cx - 26, cy - 42), (cx + 4, cy - 52), (cx + 34, cy - 34), (cx + 46, cy + 4)], fill=(138, 132, 124), outline=(66, 62, 58), width=2)
        draw.polygon([(cx - 18, cy - 38), (cx + 4, cy - 50), (cx + 22, cy - 32), (cx + 2, cy - 24)], fill=(176, 170, 162))
        if k == "ore_mine":
            draw.rounded_rectangle((cx - 16, cy - 26, cx + 16, cy + 4), radius=8, fill=(28, 24, 22), outline=(128, 82, 42), width=4)
            draw.line((cx - 7, cy + 4, cx - 10, cy + 16), fill=(88, 92, 98), width=2)
            draw.line((cx + 7, cy + 4, cx + 10, cy + 16), fill=(88, 92, 98), width=2)
            # Overflowing golden ore minecart!
            draw.rounded_rectangle((cx - 11, cy - 2, cx + 11, cy + 10), radius=2, fill=(104, 72, 42), outline=ink, width=1)
            for gx, gy in ((-5, -3), (0, -5), (5, -3), (2, -2)):
                draw.ellipse((cx + gx - 3, cy + gy - 2.5, cx + gx + 3, cy + gy + 2.5), fill=(252, 210, 56))
        else:
            for bx, by in ((-22, -6), (-6, -4), (10, -2), (-14, -14), (2, -12)):
                _draw_iso_box(draw, cx + bx, cy + by + 8, 9, 5, 9, (226, 222, 212), (194, 188, 176), (244, 242, 236))
            draw.line((cx + 28, cy + 2, cx + 28, cy - 38), fill=(136, 88, 44), width=3)
            draw.line((cx + 28, cy - 36, cx + 6, cy - 42), fill=(136, 88, 44), width=3)

    elif k in ("orchard", "cherry_grove"):
        leaf_hi = (255, 178, 206) if k == "cherry_grove" else (84, 166, 62)
        leaf_mid = (244, 134, 174) if k == "cherry_grove" else (58, 138, 48)
        leaf_out = (168, 72, 108) if k == "cherry_grove" else (32, 82, 28)
        for tx, ty, sc in ((-24, -4, 0.92), (24, -5, 0.90), (0, -14, 1.08), (-10, 4, 0.85)):
            draw.rectangle((cx + tx - 3 * sc, cy + ty - 18 * sc, cx + tx + 3 * sc, cy + ty + 2), fill=(116, 74, 42))
            draw.ellipse((cx + tx - 17 * sc, cy + ty - 38 * sc, cx + tx + 17 * sc, cy + ty - 10 * sc), fill=leaf_mid, outline=leaf_out, width=2)
            draw.ellipse((cx + tx - 12 * sc, cy + ty - 36 * sc, cx + tx + 8 * sc, cy + ty - 19 * sc), fill=leaf_hi)
            if k == "orchard":
                for ax, ay in ((-7, -24), (5, -28), (1, -18)):
                    draw.ellipse((cx + tx + ax * sc - 2.6, cy + ty + ay * sc - 2.6, cx + tx + ax * sc + 2.6, cy + ty + ay * sc + 2.6), fill=(234, 48, 44))
        if k == "cherry_grove":
            for px, py in ((-32, 6), (-14, 11), (8, 8), (28, 7), (16, 13), (-2, 13)):
                draw.ellipse((cx + px - 2.5, cy + py - 1.5, cx + px + 2.5, cy + py + 1.5), fill=(255, 198, 220))

    elif k in ("market_stall", "bakery"):
        if k == "market_stall":
            for sx, stripe_c in ((-19, (206, 48, 52)), (19, (38, 136, 148))):
                draw.rectangle((cx + sx - 15, cy - 12, cx + sx + 15, cy + 4), fill=(158, 104, 54), outline=ink, width=2)
                draw.line((cx + sx - 14, cy - 12, cx + sx - 14, cy - 30), fill=(108, 68, 34), width=3)
                draw.line((cx + sx + 14, cy - 12, cx + sx + 14, cy - 30), fill=(108, 68, 34), width=3)
                for i in range(4):
                    col_s = stripe_c if i % 2 == 0 else (252, 244, 224)
                    x0 = cx + sx - 18 + i * 9
                    draw.polygon([(x0, cy - 32), (x0 + 9, cy - 32), (x0 + 10, cy - 22), (x0 - 1, cy - 22)], fill=col_s, outline=ink, width=1)
                for gx, gc in ((-8, (246, 188, 42)), (0, (226, 62, 54)), (8, (108, 186, 64))):
                    draw.ellipse((cx + sx + gx - 3, cy - 15, cx + sx + gx + 3, cy - 10), fill=gc)
        else:
            _draw_iso_box(draw, cx, cy + 6, 30, 16, 30, (242, 224, 188), (214, 190, 152), (186, 86, 52))
            draw.polygon([(cx, cy - 54), (cx - 35, cy - 24), (cx + 35, cy - 24)], fill=(194, 82, 48), outline=ink, width=2)
            draw.rectangle((cx + 12, cy - 52, cx + 21, cy - 32), fill=(154, 96, 78), outline=ink, width=1)
            draw.ellipse((cx + 12, cy - 64, cx + 26, cy - 53), fill=(246, 244, 240, 180))
            _draw_lit_window(draw, cx - 18, cy - 16, cx - 4, cy - 2, (255, 206, 98))
            draw.rounded_rectangle((cx + 4, cy - 18, cx + 18, cy - 10), radius=2, fill=(214, 56, 52))

    elif k == "watchtower":
        draw.rectangle((cx - 12, cy - 58, cx + 12, cy + 4), fill=(156, 106, 58), outline=ink, width=2)
        draw.line((cx - 12, cy - 42, cx + 12, cy - 20), fill=(98, 62, 30), width=2)
        draw.line((cx + 12, cy - 42, cx - 12, cy - 20), fill=(98, 62, 30), width=2)
        draw.rounded_rectangle((cx - 20, cy - 68, cx + 20, cy - 54), radius=2, fill=(134, 88, 46), outline=ink, width=2)
        draw.polygon([(cx, cy - 88), (cx - 24, cy - 68), (cx + 24, cy - 68)], fill=(166, 62, 44), outline=ink, width=2)
        draw.line((cx, cy - 88, cx, cy - 102), fill=ink, width=2)
        draw.polygon([(cx, cy - 102), (cx + 16, cy - 97), (cx, cy - 92)], fill=(238, 192, 48))

    elif k == "wooden_bridge":
        draw.ellipse((cx - 48, cy - 12, cx + 48, cy + 16), fill=(52, 148, 194, 225), outline=(34, 102, 142), width=2)
        draw.polygon([(cx - 38, cy + 4), (cx - 16, cy - 18), (cx + 16, cy - 18), (cx + 38, cy + 4), (cx + 32, cy + 10), (cx + 14, cy - 6), (cx - 14, cy - 6), (cx - 32, cy + 10)], fill=(168, 114, 62), outline=ink, width=2)
        draw.arc((cx - 36, cy - 28, cx + 36, cy + 12), 195, 345, fill=(118, 76, 38), width=4)

    elif k == "lighthouse":
        draw.ellipse((cx - 26, cy - 10, cx + 26, cy + 10), fill=(136, 134, 128), outline=ink, width=2)
        # Warm glowing lighthouse beam cones.
        draw.polygon([(cx + 8, cy - 72), (cx + 62, cy - 86), (cx + 62, cy - 56)], fill=(255, 240, 148, 95))
        draw.polygon([(cx - 8, cy - 72), (cx - 62, cy - 86), (cx - 62, cy - 56)], fill=(255, 240, 148, 72))
        bands = (
            (0, 16, (214, 48, 48)),
            (16, 32, (248, 246, 238)),
            (32, 48, (214, 48, 48)),
            (48, 62, (248, 246, 238)),
        )
        for y0, y1, col in bands:
            w0 = 17 - y0 * 0.11
            w1 = 17 - y1 * 0.11
            draw.polygon([(cx - w0, cy - y0), (cx + w0, cy - y0), (cx + w1, cy - y1), (cx - w1, cy - y1)], fill=col, outline=ink, width=1)
        draw.rectangle((cx - 13, cy - 66, cx + 13, cy - 61), fill=(52, 56, 62), outline=ink, width=1)
        draw.rectangle((cx - 9, cy - 78, cx + 9, cy - 66), fill=(255, 244, 152), outline=ink, width=2)
        draw.pieslice((cx - 12, cy - 90, cx + 12, cy - 72), 180, 360, fill=(198, 42, 42), outline=ink, width=2)

    elif k == "fountain":
        draw.ellipse((cx - 34, cy - 14, cx + 34, cy + 12), fill=(228, 224, 214), outline=(104, 100, 92), width=2)
        draw.ellipse((cx - 27, cy - 10, cx + 27, cy + 7), fill=(62, 182, 224))
        draw.rectangle((cx - 6, cy - 30, cx + 6, cy - 2), fill=(214, 210, 200), outline=(104, 100, 92), width=1)
        draw.ellipse((cx - 16, cy - 34, cx + 16, cy - 22), fill=(238, 234, 224), outline=(104, 100, 92), width=2)
        draw.ellipse((cx - 11, cy - 32, cx + 11, cy - 25), fill=(96, 206, 238))
        draw.arc((cx - 20, cy - 48, cx, cy - 6), 190, 340, fill=(216, 246, 255, 220), width=2)
        draw.arc((cx, cy - 48, cx + 20, cy - 6), 200, 350, fill=(216, 246, 255, 220), width=2)
        draw.line((cx, cy - 30, cx, cy - 48), fill=(232, 250, 255), width=3)

    elif k == "golden_statue":
        _draw_iso_box(draw, cx, cy + 8, 22, 11, 18, (232, 226, 212), (196, 190, 176), (246, 242, 232))
        draw.rounded_rectangle((cx - 9, cy - 46, cx + 9, cy - 18), radius=4, fill=(246, 198, 48), outline=(126, 86, 18), width=2)
        draw.ellipse((cx - 8, cy - 60, cx + 8, cy - 44), fill=(255, 218, 78), outline=(126, 86, 18), width=2)
        draw.polygon([(cx - 6, cy - 60), (cx - 4, cy - 67), (cx, cy - 62), (cx + 4, cy - 67), (cx + 6, cy - 60)], fill=(255, 236, 128), outline=(126, 86, 18), width=1)

    elif k == "library":
        _draw_iso_box(draw, cx, cy + 8, 34, 17, 28, (238, 230, 212), (208, 198, 178), (196, 186, 166))
        for px in (-22, -11, 0, 11, 22):
            draw.rectangle((cx + px - 2.5, cy - 28, cx + px + 2.5, cy + 2), fill=(248, 244, 234), outline=(112, 104, 92), width=1)
        draw.polygon([(cx, cy - 52), (cx - 38, cy - 28), (cx + 38, cy - 28)], fill=(216, 176, 88), outline=ink, width=2)
        draw.ellipse((cx - 5, cy - 41, cx + 5, cy - 33), fill=(255, 244, 186))

    elif k == "windmill":
        draw.polygon([(cx - 18, cy + 4), (cx - 11, cy - 50), (cx + 11, cy - 50), (cx + 18, cy + 4)], fill=(236, 224, 198), outline=ink, width=2)
        draw.pieslice((cx - 13, cy - 62, cx + 13, cy - 42), 180, 360, fill=(142, 82, 46), outline=ink, width=2)
        hx, hy = cx, cy - 46
        for ang_d in (35, 125, 215, 305):
            ang = math.radians(ang_d)
            ex, ey = hx + 34 * math.cos(ang), hy + 34 * math.sin(ang)
            px, py = -math.sin(ang) * 7, math.cos(ang) * 7
            draw.polygon([(hx, hy), (ex, ey), (ex + px, ey + py), (hx + px * 0.35, hy + py * 0.35)], fill=(246, 236, 206), outline=(118, 78, 38), width=2)
        draw.ellipse((hx - 4, hy - 4, hx + 4, hy + 4), fill=(96, 58, 28))

    elif k == "blacksmith":
        _draw_iso_box(draw, cx, cy + 6, 30, 15, 28, (118, 114, 110), (92, 88, 86), (74, 70, 68))
        draw.polygon([(cx, cy - 50), (cx - 34, cy - 24), (cx + 34, cy - 24)], fill=(86, 62, 54), outline=ink, width=2)
        draw.ellipse((cx - 16, cy - 12, cx - 2, cy + 2), fill=(255, 124, 28))
        draw.ellipse((cx - 13, cy - 9, cx - 5, cy - 1), fill=(255, 226, 92))
        draw.rectangle((cx + 12, cy - 6, cx + 26, cy + 4), fill=(62, 66, 74), outline=ink, width=1)
        draw.polygon([(cx + 8, cy - 6), (cx + 30, cy - 6), (cx + 24, cy - 12), (cx + 12, cy - 12)], fill=(78, 84, 94), outline=ink, width=1)

    elif k == "lantern_garden":
        draw.arc((cx - 46, cy - 8, cx + 46, cy + 16), 185, 355, fill=(192, 184, 166), width=8)
        for lx, ly in ((-34, 0), (-17, -6), (0, -8), (17, -6), (34, 0)):
            draw.line((cx + lx, cy + ly, cx + lx, cy + ly - 26), fill=(66, 54, 46), width=3)
            draw.ellipse((cx + lx - 10, cy + ly - 35, cx + lx + 10, cy + ly - 15), fill=(255, 204, 74, 88))
            draw.ellipse((cx + lx - 5, cy + ly - 30, cx + lx + 5, cy + ly - 20), fill=(255, 224, 108), outline=(188, 92, 26), width=1)

    elif k == "observatory":
        draw.rectangle((cx - 24, cy - 30, cx + 24, cy + 4), fill=(232, 224, 204), outline=ink, width=2)
        draw.pieslice((cx - 26, cy - 62, cx + 26, cy - 12), 180, 360, fill=(228, 178, 62), outline=(92, 62, 22), width=2)
        draw.line((cx + 8, cy - 48, cx + 34, cy - 68), fill=(186, 134, 42), width=7)
        draw.ellipse((cx + 30, cy - 72, cx + 38, cy - 64), fill=(142, 218, 248), outline=ink, width=1)

    elif k == "clocktower":
        draw.rectangle((cx - 14, cy - 68, cx + 14, cy + 4), fill=(214, 200, 174), outline=ink, width=2)
        draw.polygon([(cx, cy - 98), (cx - 18, cy - 68), (cx + 18, cy - 68)], fill=(78, 92, 114), outline=ink, width=2)
        draw.ellipse((cx - 10, cy - 58, cx + 10, cy - 38), fill=(255, 250, 232), outline=(146, 108, 32), width=2)
        draw.line((cx, cy - 48, cx, cy - 55), fill=ink, width=2)
        draw.line((cx, cy - 48, cx + 6, cy - 46), fill=ink, width=2)

    elif k == "train_depot":
        draw.line((cx - 48, cy + 8, cx + 48, cy + 8), fill=(72, 76, 82), width=3)
        draw.line((cx - 48, cy + 13, cx + 48, cy + 13), fill=(72, 76, 82), width=3)
        _draw_iso_box(draw, cx, cy - 4, 34, 12, 24, (176, 78, 62), (144, 62, 48), (94, 102, 112))
        # Cute miniature steam locomotive!
        draw.rounded_rectangle((cx - 28, cy - 2, cx + 22, cy + 11), radius=3, fill=(44, 116, 78), outline=ink, width=2)
        draw.rectangle((cx + 4, cy - 11, cx + 22, cy + 2), fill=(186, 54, 48), outline=ink, width=1)
        draw.rectangle((cx - 22, cy - 12, cx - 16, cy - 1), fill=(48, 52, 58))
        draw.ellipse((cx - 26, cy - 22, cx - 12, cy - 12), fill=(242, 246, 250, 195))

    elif k == "greenhouse":
        draw.rounded_rectangle((cx - 34, cy - 24, cx + 34, cy + 4), radius=6, fill=(142, 224, 234, 185), outline=(66, 112, 118), width=2)
        draw.pieslice((cx - 34, cy - 48, cx + 34, cy - 4), 180, 360, fill=(176, 238, 246, 185), outline=(66, 112, 118), width=2)
        for gx in (-18, 0, 18):
            draw.ellipse((cx + gx - 9, cy - 22, cx + gx + 9, cy - 2), fill=(58, 154, 66, 215))
            draw.line((cx + gx, cy - 44, cx + gx, cy + 4), fill=(226, 248, 252, 180), width=1)

    elif k == "helipad":
        draw.ellipse((cx - 36, cy - 16, cx + 36, cy + 12), fill=(66, 72, 82), outline=(248, 206, 56), width=3)
        draw.line((cx - 10, cy - 9, cx - 10, cy + 5), fill=(248, 248, 246), width=4)
        draw.line((cx + 10, cy - 9, cx + 10, cy + 5), fill=(248, 248, 246), width=4)
        draw.line((cx - 10, cy - 2, cx + 10, cy - 2), fill=(248, 248, 246), width=4)
        for bx, by in ((-38, -2), (38, -2), (0, -18), (0, 14)):
            draw.ellipse((cx + bx - 3, cy + by - 3, cx + bx + 3, cy + by + 3), fill=(255, 196, 48))

    elif k == "stadium":
        draw.ellipse((cx - 48, cy - 28, cx + 48, cy + 12), fill=(218, 222, 228), outline=(72, 78, 88), width=2)
        draw.ellipse((cx - 34, cy - 18, cx + 34, cy + 4), fill=(58, 168, 72), outline=(246, 248, 246), width=2)
        draw.line((cx, cy - 18, cx, cy + 4), fill=(246, 248, 246), width=1)
        draw.ellipse((cx - 6, cy - 11, cx + 6, cy - 3), outline=(246, 248, 246), width=1)
        for fx, fy in ((-36, -20), (36, -20), (-36, 4), (36, 4)):
            draw.line((cx + fx, cy + fy, cx + fx, cy + fy - 24), fill=(112, 118, 128), width=2)
            draw.ellipse((cx + fx - 4, cy + fy - 27, cx + fx + 4, cy + fy - 21), fill=(255, 250, 210))

    elif k == "holo_kiosk":
        _draw_iso_box(draw, cx, cy + 4, 24, 12, 16, (38, 48, 66), (26, 34, 48), (62, 224, 252))
        draw.polygon([(cx, cy - 64), (cx - 20, cy - 28), (cx, cy - 16), (cx + 20, cy - 28)], fill=(68, 232, 255, 138), outline=(232, 116, 255), width=2)
        draw.polygon([(cx, cy - 52), (cx - 10, cy - 30), (cx + 10, cy - 30)], fill=(255, 255, 255, 145))

    elif k == "drone_pad":
        draw.ellipse((cx - 32, cy - 14, cx + 32, cy + 10), fill=(44, 56, 72), outline=(66, 226, 248), width=3)
        # Hovering quadcopter drone!
        dy = cy - 34
        draw.line((cx - 18, dy - 7, cx + 18, dy + 7), fill=(214, 224, 236), width=3)
        draw.line((cx - 18, dy + 7, cx + 18, dy - 7), fill=(214, 224, 236), width=3)
        draw.rounded_rectangle((cx - 8, dy - 5, cx + 8, dy + 5), radius=3, fill=(242, 246, 252), outline=ink, width=1)
        for rx, ry in ((-18, -7), (18, 7), (-18, 7), (18, -7)):
            draw.ellipse((cx + rx - 7, dy + ry - 3, cx + rx + 7, dy + ry + 3), fill=(96, 236, 255, 175))

    elif k == "solar_array":
        for sx in (-26, 0, 26):
            draw.line((cx + sx, cy + 2, cx + sx, cy - 18), fill=(224, 232, 238), width=4)
            draw.polygon([(cx + sx - 13, cy - 14), (cx + sx - 7, cy - 34), (cx + sx + 14, cy - 30), (cx + sx + 8, cy - 10)], fill=(38, 92, 186), outline=(218, 236, 252), width=2)
            draw.line((cx + sx - 10, cy - 24, cx + sx + 11, cy - 20), fill=(122, 188, 252), width=1)
            draw.line((cx + sx, cy - 32, cx + sx - 2, cy - 12), fill=(122, 188, 252), width=1)

    elif k == "wind_turbine":
        draw.polygon([(cx - 5, cy + 4), (cx - 2.5, cy - 66), (cx + 2.5, cy - 66), (cx + 5, cy + 4)], fill=(244, 248, 252), outline=(108, 124, 138), width=1)
        hx, hy = cx, cy - 66
        for ang_d in (-30, 90, 210):
            ang = math.radians(ang_d)
            ex, ey = hx + 32 * math.cos(ang), hy + 32 * math.sin(ang)
            px, py = -math.sin(ang) * 4, math.cos(ang) * 4
            draw.polygon([(hx, hy), (hx + (ex - hx) * 0.35 + px, hy + (ey - hy) * 0.35 + py), (ex, ey)], fill=(252, 254, 255), outline=(102, 128, 146), width=1)
        draw.ellipse((hx - 4, hy - 4, hx + 4, hy + 4), fill=(72, 212, 152), outline=ink, width=1)

    elif k == "comm_dish":
        _draw_iso_box(draw, cx, cy + 6, 18, 9, 20, (186, 198, 212), (146, 158, 174), (218, 228, 238))
        draw.ellipse((cx - 26, cy - 62, cx + 26, cy - 20), fill=(238, 244, 250), outline=(72, 92, 114), width=2)
        draw.ellipse((cx - 18, cy - 55, cx + 18, cy - 27), outline=(92, 204, 236), width=2)
        draw.line((cx, cy - 41, cx + 22, cy - 66), fill=(78, 92, 108), width=3)
        draw.ellipse((cx + 19, cy - 70, cx + 27, cy - 62), fill=(72, 238, 255))

    else:  # bio_dome & safe default
        draw.ellipse((cx - 38, cy - 14, cx + 38, cy + 12), fill=(178, 194, 212), outline=(66, 82, 98), width=2)
        draw.pieslice((cx - 36, cy - 52, cx + 36, cy + 10), 180, 360, fill=(134, 228, 238, 182), outline=(88, 198, 224), width=2)
        for tx, tr in ((-14, 11), (0, 14), (14, 10)):
            draw.ellipse((cx + tx - tr, cy - 24 - tr * 0.6, cx + tx + tr, cy - 4), fill=(58, 174, 92, 220))
        draw.arc((cx - 24, cy - 48, cx + 24, cy + 4), 195, 345, fill=(236, 252, 255, 190), width=2)

    if is_frosted and k not in ("campfire_ring", "holo_kiosk", "pond"):
        draw.ellipse((cx - 24, cy - 26, cx + 18, cy - 14), fill=(242, 250, 255, 128))


def _make_custom_resource_sprite(
    kind: str,
    pal: dict[str, Any],
    is_frosted: bool = False,
) -> Image.Image:
    """Renders a 2x supersampled anti-aliased RGBA sprite (140x140, anchor at (70, 108)) for a viewer request."""
    sw, sh = 140, 140
    hi = Image.new("RGBA", (sw * 2, sh * 2), (0, 0, 0, 0))
    sd = _ScaledDraw(ImageDraw.Draw(hi, "RGBA"), 2.0)
    _draw_custom_resource(sd, 70.0, 108.0, kind, pal, is_frosted=is_frosted)
    return hi.resize((sw, sh), Image.Resampling.LANCZOS)


def _draw_roads_and_plaza(
    draw: ImageDraw.ImageDraw,
    pal: dict[str, Any],
    era: str,
    raw_era: str = "",
    clip_to_island: bool = False,
) -> None:
    re_name = str(raw_era or era).strip()
    c_era = _canonical_era(era)
    road = pal["road"]
    edge = pal["road_edge"]
    accent = pal["accent"]
    rx0, rx1 = (760, 1640) if clip_to_island else (120, WORLD_SIZE - 120)
    ry0, ry1 = (785, 1570) if clip_to_island else (120, WORLD_SIZE - 120)
    # Soft outer shoulder curb drop shadow for elevated 2.5D boulevard feel
    draw.rounded_rectangle((PLAZA_X - 54, ry0, PLAZA_X + 54, ry1), radius=24, fill=(18, 22, 16, 44))
    draw.rounded_rectangle((rx0, PLAZA_Y - 54, rx1, PLAZA_Y + 54), radius=24, fill=(18, 22, 16, 44))
    draw.rounded_rectangle((PLAZA_X - 48, ry0, PLAZA_X + 48, ry1), radius=22, fill=edge)
    draw.rounded_rectangle((PLAZA_X - 40, ry0 + 6, PLAZA_X + 40, ry1 - 6), radius=18, fill=road)
    draw.rounded_rectangle((rx0, PLAZA_Y - 48, rx1, PLAZA_Y + 48), radius=22, fill=edge)
    draw.rounded_rectangle((rx0 + 6, PLAZA_Y - 40, rx1 - 6, PLAZA_Y + 40), radius=18, fill=road)

    # Inner sunlit boulevard sidewalk/trim strips + subtle flagstone cross-seams
    trim_col = tuple(min(255, c + 24) for c in road)
    draw.line((PLAZA_X - 36, ry0 + 20, PLAZA_X - 36, ry1 - 20), fill=(*trim_col, 130), width=2)
    draw.line((PLAZA_X + 36, ry0 + 20, PLAZA_X + 36, ry1 - 20), fill=(*trim_col, 95), width=2)
    draw.line((rx0 + 20, PLAZA_Y - 36, rx1 - 20, PLAZA_Y - 36), fill=(*trim_col, 130), width=2)
    draw.line((rx0 + 20, PLAZA_Y + 36, rx1 - 20, PLAZA_Y + 36), fill=(*trim_col, 95), width=2)
    if c_era in ("Bronze & Iron Age", "Medieval & Renaissance"):
        seam_c = (*edge, 74)
        for p in range(ry0 + 30, ry1 - 20, 46):
            if abs(p - PLAZA_Y) > 248:
                draw.line((PLAZA_X - 38, p, PLAZA_X + 38, p), fill=seam_c, width=2)
        for p in range(rx0 + 30, rx1 - 20, 46):
            if abs(p - PLAZA_X) > 248:
                draw.line((p, PLAZA_Y - 38, p, PLAZA_Y + 38), fill=seam_c, width=2)

    # Grand tiered circular plaza with outer shadow, stone step ring, mosaic apron & inner medallion
    draw.ellipse((PLAZA_X - 256, PLAZA_Y - 252, PLAZA_X + 260, PLAZA_Y + 262), fill=(16, 20, 14, 58))
    draw.ellipse((PLAZA_X - 248, PLAZA_Y - 248, PLAZA_X + 248, PLAZA_Y + 248), fill=edge)
    draw.ellipse((PLAZA_X - 234, PLAZA_Y - 234, PLAZA_X + 234, PLAZA_Y + 234), fill=pal["plaza_b"])
    draw.ellipse((PLAZA_X - 196, PLAZA_Y - 196, PLAZA_X + 196, PLAZA_Y + 196), outline=(*edge, 135), width=3)
    draw.ellipse((PLAZA_X - 148, PLAZA_Y - 148, PLAZA_X + 148, PLAZA_Y + 148), fill=pal["plaza_a"], outline=(*accent, 145), width=3)

    if c_era == "Stone Age":
        # Natural earthen tribal circle lined with river stones + split logs around the central bonfire!
        for k in range(16):
            ang = k * (2.0 * math.pi / 16.0)
            sx = PLAZA_X + 128 * math.cos(ang)
            sy = PLAZA_Y + 128 * math.sin(ang)
            draw.ellipse((sx - 12, sy - 9, sx + 12, sy + 9), fill=(124, 116, 104), outline=(66, 60, 52), width=2)
            draw.ellipse((sx - 7, sy - 6, sx + 1, sy - 1), fill=(176, 168, 154, 130))
        for k in range(10):
            ang = k * (2.0 * math.pi / 10.0)
            sx = PLAZA_X + 34 * math.cos(ang)
            sy = PLAZA_Y + 34 * math.sin(ang)
            draw.ellipse((sx - 9, sy - 7, sx + 9, sy + 7), fill=(112, 104, 94), outline=(56, 50, 44), width=2)
        draw.line((PLAZA_X - 18, PLAZA_Y - 10, PLAZA_X + 18, PLAZA_Y + 10), fill=(92, 54, 28), width=8)
        draw.line((PLAZA_X + 18, PLAZA_Y - 10, PLAZA_X - 18, PLAZA_Y + 10), fill=(76, 44, 22), width=8)
        for ang_d in (35, 145, 215, 325):
            r = math.radians(ang_d)
            lx, ly = PLAZA_X + 76 * math.cos(r), PLAZA_Y + 76 * math.sin(r)
            px, py = -math.sin(r) * 18, math.cos(r) * 18
            draw.line((lx - px, ly - py, lx + px, ly + py), fill=(116, 76, 42), width=11)
    else:
        # Radial paving lines on outer plaza terrace
        for angle_deg in range(0, 360, 22):
            rad = math.radians(angle_deg)
            draw.line(
                (PLAZA_X + 148 * math.cos(rad), PLAZA_Y + 148 * math.sin(rad), PLAZA_X + 232 * math.cos(rad), PLAZA_Y + 232 * math.sin(rad)),
                fill=(*edge, 78), width=2,
            )
        # Ornate 8-point sunburst/compass medallion with golden specular core
        for angle_deg in range(0, 360, 45):
            rad = math.radians(angle_deg)
            rad_l = math.radians(angle_deg - 11)
            rad_r = math.radians(angle_deg + 11)
            col = accent if angle_deg % 90 == 0 else edge
            draw.polygon(
                [
                    (PLAZA_X, PLAZA_Y),
                    (PLAZA_X + 30 * math.cos(rad_l), PLAZA_Y + 30 * math.sin(rad_l)),
                    (PLAZA_X + 94 * math.cos(rad), PLAZA_Y + 94 * math.sin(rad)),
                    (PLAZA_X + 30 * math.cos(rad_r), PLAZA_Y + 30 * math.sin(rad_r)),
                ],
                fill=col, outline=(*tuple(max(0, c - 40) for c in col), 160),
            )
        draw.ellipse((PLAZA_X - 30, PLAZA_Y - 30, PLAZA_X + 30, PLAZA_Y + 30), fill=(62, 48, 38), outline=accent, width=4)
        draw.ellipse((PLAZA_X - 18, PLAZA_Y - 18, PLAZA_X + 18, PLAZA_Y + 18), fill=tuple(min(255, c + 28) for c in accent))

        # 8 manicured circular garden planters & glowing lantern bollards ringing the outer plaza!
        lamp_rgb = (244, 86, 232) if re_name == "Cyber Age" else ((98, 244, 182) if re_name == "Solarpunk Age" else ((92, 238, 255) if c_era == "Space Age" else (255, 198, 86)))
        for ang_d in (28, 62, 118, 152, 208, 242, 298, 332):
            rad = math.radians(ang_d)
            px_l = PLAZA_X + 216 * math.cos(rad)
            py_l = PLAZA_Y + 216 * math.sin(rad)
            if py_l < CAVE_Y + 46 and abs(px_l - CAVE_X) < 130:
                continue
            # Trimmed emerald hedge planter or neon pylon
            draw.ellipse((px_l - 13, py_l - 11, px_l + 13, py_l + 11), fill=(48, 112, 56) if re_name != "Cyber Age" else (48, 34, 86), outline=edge, width=2)
            draw.ellipse((px_l - 7, py_l - 6, px_l + 7, py_l + 5), fill=(92, 174, 86) if re_name != "Cyber Age" else (92, 240, 255))
            _draw_radial_glow(draw, px_l, py_l, 28.0, lamp_rgb, 68)
            draw.ellipse((px_l - 3.2, py_l - 3.2, px_l + 3.2, py_l + 3.2), fill=(255, 250, 224))

    # Glowing boulevard streetlamps / lanterns / neon pylons along N-S and E-W avenues!
    if c_era != "Stone Age":
        lamp_col = (76, 244, 255) if re_name == "Cyber Age" else ((118, 246, 178) if re_name == "Solarpunk Age" else ((96, 238, 255) if c_era == "Space Age" else (255, 194, 82)))
        for p in range(320, 1760, 210):
            if abs(p - PLAZA_Y) > 268:
                for side in (-50, 50):
                    _draw_radial_glow(draw, PLAZA_X + side, p, 34.0, lamp_col, 72)
                    draw.ellipse((PLAZA_X + side - 4, p - 4, PLAZA_X + side + 4, p + 4), fill=(255, 248, 220), outline=(42, 34, 28), width=1)
        for p in range(320, WORLD_SIZE - 320, 240):
            if abs(p - PLAZA_X) > 268:
                for side in (-50, 50):
                    _draw_radial_glow(draw, p, PLAZA_Y + side, 32.0, lamp_col, 66)
                    draw.ellipse((p - 4, PLAZA_Y + side - 4, p + 4, PLAZA_Y + side + 4), fill=(255, 248, 220), outline=(42, 34, 28), width=1)

    if c_era in ("Industrial & Modern", "Space Age"):
        dash_col = (244, 88, 232) if re_name == "Cyber Age" else ((98, 224, 146) if re_name == "Solarpunk Age" else ((246, 214, 110) if c_era == "Industrial & Modern" else (112, 242, 255)))
        for p in range(180, WORLD_SIZE - 180, 62):
            if abs(p - PLAZA_Y) > 250:
                draw.rectangle((PLAZA_X - 3, p, PLAZA_X + 3, p + 28), fill=dash_col)
            if abs(p - PLAZA_X) > 250:
                draw.rectangle((p, PLAZA_Y - 3, p + 28, PLAZA_Y + 3), fill=dash_col)

    # Era-appropriate river crossing (also overlaid dynamically OVER animated riverboats in render_episode!).
    _draw_river_bridge(draw, float(PLAZA_X), river_center_y(PLAZA_X), pal, re_name)


def _draw_river_bridge(
    draw: ImageDraw.ImageDraw,
    bx: float,
    by: float,
    pal: dict[str, Any],
    era: str,
) -> None:
    """Draws the solid era-accurate river bridge deck, railings, bollards & cast water shadow across all 10 eras."""
    raw = str(era or "Cave Era").strip()
    c_era = _canonical_era(raw)
    if c_era == "Stone Age":
        draw.rectangle((bx - 64, by - 96, bx + 72, by + 98), fill=(10, 28, 38, 76))
        draw.rectangle((bx - 56, by - 118, bx + 56, by + 118), fill=(86, 54, 30, 255), outline=(36, 22, 12, 255), width=4)
        for py in range(int(by - 110), int(by + 112), 14):
            draw.rounded_rectangle((bx - 48, py, bx + 48, py + 11), radius=4, fill=(142, 96, 56, 255), outline=(72, 46, 24, 255), width=2)
            draw.line((bx - 42, py + 3, bx + 18, py + 3), fill=(176, 128, 82, 155), width=2)
        for sx in (bx - 53, bx + 53):
            draw.rectangle((sx - 4, by - 116, sx + 4, by + 116), fill=(106, 68, 36, 255), outline=(36, 22, 12, 255), width=2)
            for post_y in (-112, -56, 0, 56, 112):
                draw.ellipse((sx - 7, by + post_y - 7, sx + 7, by + post_y + 7), fill=(128, 84, 46, 255), outline=(36, 22, 12, 255), width=2)
        return

    draw.rectangle((bx - 74, by - 102, bx + 82, by + 104), fill=(10, 24, 36, 86))
    half_h = 128 if raw in ("Industrial Age", "Modern Age", "Cyber Age", "Solarpunk Age", "Space Age") else 120
    if raw == "Industrial Age":
        # Dark steel truss railway-era bridge with diagonal iron cross-bracing
        draw.rectangle((bx - 64, by - half_h, bx + 64, by + half_h), fill=(68, 70, 74, 255), outline=(28, 30, 34, 255), width=4)
        draw.rectangle((bx - 50, by - half_h + 4, bx + 50, by + half_h - 4), fill=(104, 102, 98, 255))
        for py in range(int(by - half_h + 12), int(by + half_h - 12), 28):
            draw.line((bx - 58, py, bx - 50, py + 28), fill=(42, 44, 48, 255), width=4)
            draw.line((bx + 58, py, bx + 50, py + 28), fill=(42, 44, 48, 255), width=4)
            draw.line((bx - 48, py, bx + 48, py), fill=(76, 74, 72, 160), width=2)
    elif raw == "Modern Age":
        # Sleek 4-lane asphalt highway bridge with white/yellow lane stripes & concrete barriers
        draw.rectangle((bx - 66, by - half_h, bx + 66, by + half_h), fill=(176, 182, 190, 255), outline=(44, 48, 56, 255), width=4)
        draw.rectangle((bx - 54, by - half_h + 2, bx + 54, by + half_h - 2), fill=(64, 70, 80, 255))
        for py in range(int(by - half_h + 12), int(by + half_h - 16), 34):
            draw.rectangle((bx - 3, py, bx + 3, py + 20), fill=(246, 212, 86, 255))
            draw.rectangle((bx - 28, py + 4, bx - 25, py + 16), fill=(238, 242, 248, 190))
            draw.rectangle((bx + 25, py + 4, bx + 28, py + 16), fill=(238, 242, 248, 190))
    elif raw == "Cyber Age":
        # Illuminated dark magenta/cyan maglev bridge
        draw.rectangle((bx - 66, by - half_h, bx + 66, by + half_h), fill=(26, 22, 52, 255), outline=(244, 82, 228, 255), width=4)
        draw.rectangle((bx - 50, by - half_h + 4, bx + 50, by + half_h - 4), fill=(38, 32, 72, 255))
        draw.line((bx - 22, by - half_h + 6, bx - 22, by + half_h - 6), fill=(72, 246, 255, 255), width=4)
        draw.line((bx + 22, by - half_h + 6, bx + 22, by + half_h - 6), fill=(72, 246, 255, 255), width=4)
        for py in range(int(by - half_h + 24), int(by + half_h - 12), 40):
            draw.line((bx - 52, py, bx + 52, py), fill=(244, 82, 228, 185), width=3)
    elif raw == "Solarpunk Age":
        # White pearlescent eco-garden arch bridge lined with lush green planter boxes & golden lamps
        draw.rectangle((bx - 64, by - half_h, bx + 64, by + half_h), fill=(232, 238, 226, 255), outline=(58, 142, 96, 255), width=4)
        draw.rectangle((bx - 46, by - half_h + 4, bx + 46, by + half_h - 4), fill=(244, 248, 238, 255))
        for sx in (bx - 55, bx + 55):
            draw.rectangle((sx - 6, by - half_h + 8, sx + 6, by + half_h - 8), fill=(54, 168, 96, 255))
            for post_y in (-96, -32, 32, 96):
                draw.ellipse((sx - 7, by + post_y - 7, sx + 7, by + post_y + 7), fill=(252, 214, 78, 255), outline=(72, 118, 66, 255), width=2)
    else:
        # Bronze / Classical marble / Medieval stone / Renaissance gilded / Space orbital bridge
        deck_col = (242, 236, 224, 255) if raw == "Classical Age" else ((*pal["plaza_a"], 255))
        rail_col = (246, 198, 66, 255) if raw == "Renaissance" else ((*pal["road_edge"], 255))
        draw.rectangle((bx - 60, by - half_h, bx + 60, by + half_h), fill=(98, 72, 48, 255) if raw != "Space Age" else (34, 52, 78, 255), outline=(42, 30, 18, 255) if raw != "Space Age" else (86, 238, 255, 255), width=4)
        draw.rectangle((bx - 48, by - half_h + 4, bx + 48, by + half_h - 4), fill=deck_col)
        for py in range(int(by - half_h + 14), int(by + half_h - 12), 18):
            draw.line((bx - 46, py, bx + 46, py), fill=(116, 92, 66, 120) if raw != "Space Age" else (96, 238, 255, 165), width=2)
        for sx in (bx - 54, bx + 54):
            draw.rectangle((sx - 6, by - half_h, sx + 6, by + half_h), fill=rail_col, outline=(42, 30, 18, 255), width=2)
            for post_y in (-112, -56, 0, 56, 112):
                draw.rounded_rectangle((sx - 8, by + post_y - 8, sx + 8, by + post_y + 8), radius=3, fill=(*pal["accent"], 255), outline=(42, 30, 18, 255), width=2)


def _make_river_bridge_sprite(pal: dict[str, Any], era: str) -> Image.Image:
    """Renders a 2x supersampled, anti-aliased RGBA river bridge overlay sprite (`184x284`) composited OVER riverboats."""
    w, h = 184, 284
    hi = Image.new("RGBA", (w * 2, h * 2), (0, 0, 0, 0))
    d = _ScaledDraw(ImageDraw.Draw(hi, "RGBA"), 2.0)
    _draw_river_bridge(d, w * 0.5, h * 0.5, pal, era)
    return hi.resize((w, h), Image.Resampling.LANCZOS)


def _draw_era_boat(
    draw: ImageDraw.ImageDraw,
    bsx: float,
    bsy: float,
    z: float,
    dir_b: int,
    raw_era: str,
    shade_b: float = 1.0,
    is_raider: bool = False,
) -> None:
    """Draws an era-authentic watercraft (sailboat -> galley -> galleon -> steamboat -> yacht -> skimmer -> hovercraft)."""
    def _sc(rgb: tuple[int, int, int]) -> tuple[int, int, int]:
        return (int(rgb[0] * shade_b), int(rgb[1] * shade_b), int(rgb[2] * shade_b))

    re_name = str(raw_era or "Bronze Age").strip()
    # Soft water shadow + wake
    draw.ellipse((bsx - 28 * z, bsy + 3 * z, bsx + 28 * z, bsy + 12 * z), fill=(12, 34, 48, 86))
    draw.line((bsx - dir_b * 28 * z, bsy + 5 * z, bsx - dir_b * 66 * z, bsy + 9 * z), fill=(228, 248, 255, int(135 * shade_b)), width=max(1, int(2.2 * z)))

    if is_raider:
        # Dark crimson-and-black Sea Raider pirate warship with horned prow & burning fire brazier!
        hw, hh = 34.0 * z, 10.5 * z
        draw.polygon([(bsx - hw, bsy - 2 * z), (bsx + hw, bsy - 2 * z), (bsx + hw * 0.72, bsy + hh), (bsx - hw * 0.72, bsy + hh)], fill=_sc((48, 30, 28)), outline=(18, 12, 10), width=2)
        draw.line((bsx, bsy, bsx, bsy - 42 * z), fill=(36, 22, 18), width=max(2, int(3.2 * z)))
        draw.polygon([(bsx - 22 * z, bsy - 36 * z), (bsx + 22 * z, bsy - 36 * z), (bsx + 18 * z, bsy - 10 * z), (bsx - 18 * z, bsy - 10 * z)], fill=_sc((168, 28, 32)), outline=(26, 12, 12), width=2)
        draw.line((bsx - 10 * z, bsy - 29 * z, bsx + 10 * z, bsy - 17 * z), fill=(246, 234, 214), width=max(1, int(2.0 * z)))
        draw.line((bsx + 10 * z, bsy - 29 * z, bsx - 10 * z, bsy - 17 * z), fill=(246, 234, 214), width=max(1, int(2.0 * z)))
        # Burning prow brazier flame
        draw.ellipse((bsx + dir_b * 24 * z - 5 * z, bsy - 14 * z, bsx + dir_b * 24 * z + 5 * z, bsy - 4 * z), fill=(255, 132, 32))
        return

    if re_name == "Space Age":
        hw, hh = 30.0 * z, 9.0 * z
        draw.ellipse((bsx - hw * 1.15, bsy + 1 * z, bsx + hw * 1.15, bsy + 14 * z), fill=(72, 238, 255, int(92 * shade_b)))
        draw.polygon([(bsx - hw, bsy + 2 * z), (bsx + dir_b * hw * 1.15, bsy - 2 * z), (bsx + hw * 0.65, bsy - 12 * z), (bsx - hw * 0.85, bsy - 10 * z)], fill=_sc((228, 238, 248)), outline=(34, 54, 78), width=2)
        draw.ellipse((bsx - 10 * z, bsy - 15 * z, bsx + 12 * z, bsy - 5 * z), fill=_sc((86, 238, 255)))
    elif re_name == "Solarpunk Age":
        # Sleek white catamaran with golden angled solar-sail wing
        hw, hh = 30.0 * z, 8.0 * z
        draw.polygon([(bsx - hw, bsy), (bsx + hw, bsy), (bsx + hw * 0.78, bsy + hh), (bsx - hw * 0.78, bsy + hh)], fill=_sc((242, 248, 238)), outline=(46, 122, 82), width=2)
        draw.polygon([(bsx - 18 * z, bsy - 4 * z), (bsx + 16 * z, bsy - 4 * z), (bsx + dir_b * 8 * z, bsy - 26 * z), (bsx - 12 * z, bsy - 22 * z)], fill=_sc((248, 206, 68)), outline=(126, 98, 24), width=2)
    elif re_name == "Cyber Age":
        # Dark angular neon hydro-skimmer with glowing magenta/cyan trim
        hw, hh = 30.0 * z, 8.0 * z
        draw.ellipse((bsx - hw, bsy + 2 * z, bsx + hw, bsy + 12 * z), fill=(244, 72, 224, int(95 * shade_b)))
        draw.polygon([(bsx - hw, bsy + 2 * z), (bsx + hw, bsy + 2 * z), (bsx + dir_b * hw * 0.65, bsy - 11 * z), (bsx - dir_b * hw * 0.8, bsy - 9 * z)], fill=_sc((36, 30, 68)), outline=(76, 246, 255), width=2)
        draw.line((bsx - 20 * z, bsy - 2 * z, bsx + 20 * z, bsy - 2 * z), fill=(246, 86, 232), width=max(1, int(2.4 * z)))
    elif re_name == "Modern Age":
        # Sleek white yacht / speedboat with blue cabin glass
        hw, hh = 29.0 * z, 8.5 * z
        draw.polygon([(bsx - hw, bsy), (bsx + hw, bsy), (bsx + hw * 0.76, bsy + hh), (bsx - hw * 0.80, bsy + hh)], fill=_sc((244, 248, 252)), outline=(48, 66, 92), width=2)
        draw.polygon([(bsx - 14 * z, bsy), (bsx + 12 * z, bsy), (bsx + 6 * z, bsy - 11 * z), (bsx - 12 * z, bsy - 11 * z)], fill=_sc((86, 178, 234)), outline=(42, 64, 92), width=1)
    elif re_name == "Industrial Age":
        # Paddlewheel steamboat with red/white deck & twin smokestacks + steam puff!
        hw, hh = 32.0 * z, 9.5 * z
        draw.polygon([(bsx - hw, bsy), (bsx + hw, bsy), (bsx + hw * 0.80, bsy + hh), (bsx - hw * 0.80, bsy + hh)], fill=_sc((78, 62, 54)), outline=(26, 20, 18), width=2)
        draw.rectangle((bsx - 20 * z, bsy - 12 * z, bsx + 18 * z, bsy), fill=_sc((234, 224, 204)), outline=(58, 48, 42), width=1)
        for sx_p in (-8, 6):
            draw.rectangle((bsx + sx_p * z - 3 * z, bsy - 28 * z, bsx + sx_p * z + 3 * z, bsy - 12 * z), fill=_sc((44, 42, 44)))
            draw.ellipse((bsx + (sx_p - dir_b * 7) * z - 6 * z, bsy - 36 * z, bsx + (sx_p - dir_b * 7) * z + 6 * z, bsy - 26 * z), fill=(216, 214, 212, int(150 * shade_b)))
    elif re_name == "Renaissance":
        # Grand 3-masted Golden Galleon!
        hw, hh = 34.0 * z, 11.0 * z
        draw.polygon([(bsx - hw, bsy - 3 * z), (bsx + hw, bsy - 3 * z), (bsx + hw * 0.72, bsy + hh), (bsx - hw * 0.72, bsy + hh)], fill=_sc((126, 76, 36)), outline=(46, 28, 14), width=2)
        draw.line((bsx - hw * 0.8, bsy + 2 * z, bsx + hw * 0.8, bsy + 2 * z), fill=_sc((248, 204, 68)), width=max(1, int(2.0 * z)))
        for mx, mh, sw in ((-16, 28, 10), (0, 40, 14), (16, 26, 9)):
            draw.line((bsx + mx * z, bsy - 2 * z, bsx + mx * z, bsy - mh * z), fill=(74, 46, 24), width=max(1, int(2.2 * z)))
            draw.rounded_rectangle((bsx + (mx - sw) * z, bsy - (mh - 4) * z, bsx + (mx + sw) * z, bsy - 11 * z), radius=2, fill=_sc((252, 242, 218)), outline=(116, 88, 52), width=1)
        draw.polygon([(bsx, bsy - 40 * z), (bsx + dir_b * 12 * z, bsy - 36 * z), (bsx, bsy - 32 * z)], fill=_sc((218, 54, 48)))
    elif re_name == "Classical Age":
        # Trireme galley with crimson-striped sail & oars
        hw, hh = 30.0 * z, 8.5 * z
        draw.polygon([(bsx - hw, bsy), (bsx + hw, bsy), (bsx + hw * 0.76, bsy + hh), (bsx - hw * 0.76, bsy + hh)], fill=_sc((146, 94, 48)), outline=_CHIBI_OUTLINE, width=2)
        for ox in range(-18, 20, 7):
            draw.line((bsx + ox * z, bsy + 4 * z, bsx + (ox - dir_b * 4) * z, bsy + 13 * z), fill=(96, 62, 32), width=max(1, int(1.6 * z)))
        draw.line((bsx, bsy, bsx, bsy - 34 * z), fill=(84, 52, 26), width=max(2, int(2.6 * z)))
        draw.rectangle((bsx - 16 * z, bsy - 30 * z, bsx + 16 * z, bsy - 10 * z), fill=_sc((248, 240, 224)), outline=(96, 68, 42), width=1)
        draw.rectangle((bsx - 16 * z, bsy - 23 * z, bsx + 16 * z, bsy - 17 * z), fill=_sc((198, 52, 44)))
    else:
        # Bronze / Medieval wooden sailboat
        hw, hh = 26.0 * z, 8.5 * z
        draw.polygon([(bsx - hw, bsy), (bsx + hw, bsy), (bsx + hw * 0.72, bsy + hh), (bsx - hw * 0.72, bsy + hh)], fill=_sc((128, 80, 40)), outline=_CHIBI_OUTLINE, width=2)
        draw.line((bsx, bsy, bsx, bsy - 36 * z), fill=(84, 52, 26), width=max(2, int(3.0 * z)))
        sail_c = (242, 226, 188) if re_name == "Medieval Age" else (248, 238, 210)
        draw.polygon([(bsx, bsy - 34 * z), (bsx + dir_b * 24 * z, bsy - 10 * z), (bsx, bsy - 7 * z)], fill=_sc(sail_c), outline=(86, 68, 44), width=2)


def _draw_era_docks(
    draw: ImageDraw.ImageDraw,
    raw_era: str,
    pal: dict[str, Any],
    is_flooded: bool = False,
    meander: float = 88.0,
) -> None:
    """Draws era-evolving waterfront docks & moored vessels flanking the central river bridge (all 10 eras)."""
    re_name = str(raw_era or "Cave Era").strip()
    alpha = 170 if is_flooded else 255
    outline_dark = (30, 27, 24, alpha)

    # Cave Era: natural flat mossy river rocks along the bank (no built pier yet).
    if re_name == "Cave Era":
        for side in (-1, 1):
            dx = PLAZA_X + side * 195.0
            dy_shore = river_center_y(dx, meander=meander) - 74.0
            for ox, oy, rx, ry, col in (
                (-48, 8, 28, 15, (124, 118, 108)),
                (-6, 14, 34, 17, (138, 132, 122)),
                (40, 10, 26, 14, (112, 106, 98)),
                (12, 26, 20, 10, (104, 100, 92)),
            ):
                draw.ellipse((dx + ox - rx, dy_shore + oy - ry, dx + ox + rx, dy_shore + oy + ry), fill=(*col, alpha), outline=outline_dark, width=2)
                draw.ellipse((dx + ox - rx * 0.6, dy_shore + oy - ry * 0.65, dx + ox + rx * 0.25, dy_shore + oy - ry * 0.1), fill=(178, 174, 162, int(alpha * 0.65)))
            # Tiny green moss & reeds beside rocks
            for rx_r in (-68, 62):
                draw.line((dx + rx_r, dy_shore + 6, dx + rx_r - 4, dy_shore - 12), fill=(62, 118, 52, alpha), width=3)
                draw.line((dx + rx_r + 5, dy_shore + 8, dx + rx_r + 8, dy_shore - 10), fill=(84, 142, 64, alpha), width=3)
        return

    if re_name in ("Bronze Age", "Classical Age"):
        deck_c = (154, 106, 58) if re_name == "Bronze Age" else (228, 220, 200)
        pier_c = (132, 88, 46) if re_name == "Bronze Age" else (206, 198, 178)
        trim_c = (58, 36, 18) if re_name == "Bronze Age" else (112, 104, 88)
    elif re_name in ("Medieval Age", "Renaissance"):
        deck_c = (162, 154, 140) if re_name == "Medieval Age" else (218, 206, 184)
        pier_c = (138, 128, 114) if re_name == "Medieval Age" else (196, 184, 162)
        trim_c = (64, 58, 50) if re_name == "Medieval Age" else (196, 148, 48)
    elif re_name == "Industrial Age":
        deck_c, pier_c, trim_c = (136, 76, 60), (74, 72, 78), (44, 38, 36)
    elif re_name == "Modern Age":
        deck_c, pier_c, trim_c = (196, 202, 210), (168, 176, 186), (52, 148, 218)
    elif re_name == "Cyber Age":
        deck_c, pier_c, trim_c = (44, 36, 82), (32, 26, 66), (244, 82, 228)
    else:  # Solarpunk Age & Space Age
        deck_c, pier_c, trim_c = (232, 246, 244), (164, 216, 222), (62, 232, 244)

    for side in (-1, 1):
        dx = PLAZA_X + side * 202.0
        dy_shore = river_center_y(dx, meander=meander) - 86.0

        if re_name in ("Solarpunk Age", "Space Age", "Cyber Age"):
            # Curved glowing hydro-marina quay deck!
            draw.pieslice((dx - 82, dy_shore - 24, dx + 82, dy_shore + 64), 0, 180, fill=(*deck_c, alpha), outline=(*trim_c, alpha), width=3)
            draw.rounded_rectangle((dx - 78, dy_shore - 14, dx + 78, dy_shore + 18), radius=10, fill=(*deck_c, alpha), outline=(*trim_c, alpha), width=3)
            for px in (dx - 46, dx, dx + 46):
                draw.rounded_rectangle((px - 9, dy_shore + 14, px + 9, dy_shore + 74), radius=6, fill=(*pier_c, alpha), outline=(*trim_c, alpha), width=2)
                draw.ellipse((px - 5, dy_shore + 67, px + 5, dy_shore + 77), fill=(86, 246, 255, alpha))
            # Moored solar-sail skiff
            sx_b, sy_b = dx + side * 52, dy_shore + 66
            draw.polygon([(sx_b - 22, sy_b), (sx_b + 22, sy_b), (sx_b + 14, sy_b + 10), (sx_b - 14, sy_b + 10)], fill=(236, 248, 252, alpha), outline=outline_dark, width=2)
            draw.polygon([(sx_b - 4, sy_b - 1), (sx_b + 4, sy_b - 26), (sx_b + 18, sy_b - 6)], fill=(96, 244, 234, int(alpha * 0.85)), outline=(*trim_c, alpha), width=2)
        else:
            # Main quay / timber pier platform
            draw.rounded_rectangle((dx - 76, dy_shore - 14, dx + 76, dy_shore + 20), radius=6, fill=(*deck_c, alpha), outline=outline_dark, width=3)
            for px in (dx - 48, dx, dx + 48):
                draw.rectangle((px - 10, dy_shore + 16, px + 10, dy_shore + 76), fill=(*pier_c, alpha), outline=outline_dark, width=2)
                # Rope mooring post / bollard
                draw.ellipse((px - 5, dy_shore + 68, px + 5, dy_shore + 77), fill=(*trim_c, alpha), outline=outline_dark, width=1)

            if re_name in ("Bronze Age", "Classical Age"):
                # Plank lines + terracotta clay amphorae + moored wooden canoe
                for bx_l in range(int(dx - 64), int(dx + 66), 14):
                    draw.line((bx_l, dy_shore - 12, bx_l, dy_shore + 18), fill=(*trim_c, int(alpha * 0.55)), width=1)
                for ax_o in (-58, -46, 52):
                    draw.ellipse((dx + ax_o - 5, dy_shore - 6, dx + ax_o + 5, dy_shore + 8), fill=(198, 108, 62, alpha), outline=outline_dark, width=1)
                    draw.ellipse((dx + ax_o - 3, dy_shore - 10, dx + ax_o + 3, dy_shore - 4), fill=(214, 126, 78, alpha))
                cx_b, cy_b = dx + side * 28, dy_shore + 64
                draw.polygon([(cx_b - 20, cy_b), (cx_b + 20, cy_b), (cx_b + 12, cy_b + 10), (cx_b - 12, cy_b + 10)], fill=(122, 74, 36, alpha), outline=outline_dark, width=2)
            elif re_name in ("Medieval Age", "Renaissance"):
                # Stone quay crates + wooden cargo crane + moored sailboat
                draw.rectangle((dx - 62, dy_shore - 8, dx - 44, dy_shore + 8), fill=(158, 112, 62, alpha), outline=outline_dark, width=2)
                draw.rectangle((dx - 48, dy_shore - 16, dx - 34, dy_shore - 2), fill=(178, 132, 76, alpha), outline=outline_dark, width=2)
                # Timber harbor crane boom
                crx = dx + side * 46
                draw.line((crx, dy_shore + 4, crx, dy_shore - 36), fill=(96, 62, 30, alpha), width=5)
                draw.line((crx, dy_shore - 34, crx - side * 28, dy_shore - 20), fill=(116, 76, 38, alpha), width=4)
                draw.line((crx - side * 26, dy_shore - 20, crx - side * 26, dy_shore + 4), fill=(218, 198, 152, alpha), width=2)
                # Moored sailboat beside pier
                sx_b, sy_b = dx + side * 26, dy_shore + 68
                draw.polygon([(sx_b - 22, sy_b), (sx_b + 22, sy_b), (sx_b + 14, sy_b + 11), (sx_b - 14, sy_b + 11)], fill=(118, 72, 36, alpha), outline=outline_dark, width=2)
                draw.polygon([(sx_b, sy_b - 2), (sx_b, sy_b - 28), (sx_b + side * 18, sy_b - 6)], fill=(248, 240, 218, alpha), outline=outline_dark, width=1)
            elif re_name == "Industrial Age":
                # Iron crane bollards + moored smokestack steamboat on west pier
                for ix in (dx - 60, dx + 60):
                    draw.rectangle((ix - 7, dy_shore - 10, ix + 7, dy_shore + 8), fill=(68, 72, 80, alpha), outline=outline_dark, width=2)
                if side == -1:
                    sx_b, sy_b = dx + 26, dy_shore + 68
                    draw.polygon([(sx_b - 30, sy_b), (sx_b + 30, sy_b), (sx_b + 22, sy_b + 13), (sx_b - 22, sy_b + 13)], fill=(64, 68, 76, alpha), outline=outline_dark, width=2)
                    draw.rectangle((sx_b - 14, sy_b - 14, sx_b + 14, sy_b), fill=(218, 214, 206, alpha), outline=outline_dark, width=2)
                    draw.rectangle((sx_b - 5, sy_b - 30, sx_b + 5, sy_b - 14), fill=(176, 52, 42, alpha), outline=outline_dark, width=2)
            elif re_name == "Modern Age":
                # Concrete marina slip lines, red/white striped buoys, and sleek small motorboat
                for bx_m in (dx - 64, dx + 64):
                    draw.ellipse((bx_m - 6, dy_shore + 76, bx_m + 6, dy_shore + 88), fill=(228, 56, 52, alpha), outline=outline_dark, width=1)
                    draw.rectangle((bx_m - 5, dy_shore + 80, bx_m + 5, dy_shore + 84), fill=(250, 250, 252, alpha))
                mx_b, my_b = dx + side * 26, dy_shore + 64
                draw.polygon([(mx_b - 22, my_b + 2), (mx_b + 24, my_b + 2), (mx_b + 14, my_b + 12), (mx_b - 16, my_b + 12)], fill=(246, 250, 255, alpha), outline=outline_dark, width=2)
                draw.polygon([(mx_b - 8, my_b + 2), (mx_b + 8, my_b + 2), (mx_b + 4, my_b - 7), (mx_b - 6, my_b - 7)], fill=(48, 152, 224, alpha), outline=outline_dark, width=1)

        if is_flooded:
            draw.ellipse((dx - 84, dy_shore - 22, dx + 84, dy_shore + 66), fill=(58, 122, 140, 128), outline=(214, 240, 245, 130), width=2)


def _draw_ocean_archipelago_frame(
    draw: ImageDraw.ImageDraw,
    *,
    day: int,
    raw_era: str,
    pal: dict[str, Any],
    is_snowy: bool = False,
    is_flood: bool = False,
    has_huts: bool = False,
    meander: float = 88.0,
) -> None:
    """Frames the Season 1 Earth world as a vibrant hand-inked storybook Ocean Archipelago:
    turquoise coastal waters (or frozen sea-ice), layered white surf foam, golden sandy beaches,
    cliff bevels, two bridged satellite islets, and a southeast coastal lighthouse headland."""
    re_name = str(raw_era or "Cave Era").strip()
    if is_snowy:
        sea_deep, sea_mid, sea_shallow = (58, 116, 148), (94, 154, 184), (168, 212, 232)
        sand_col, cliff_col = (218, 228, 236), (118, 134, 148)
    elif re_name == "Cyber Age":
        sea_deep, sea_mid, sea_shallow = (16, 22, 56), (26, 46, 98), (48, 136, 178)
        sand_col, cliff_col = (72, 68, 104), (36, 30, 62)
    elif re_name == "Space Age":
        sea_deep, sea_mid, sea_shallow = (12, 24, 58), (20, 56, 106), (52, 154, 198)
        sand_col, cliff_col = (124, 138, 156), (52, 66, 88)
    elif re_name == "Industrial Age":
        sea_deep, sea_mid, sea_shallow = (22, 86, 108), (38, 122, 142), (76, 166, 178)
        sand_col, cliff_col = (196, 172, 126), (102, 84, 62)
    elif re_name == "Solarpunk Age":
        sea_deep, sea_mid, sea_shallow = (10, 118, 138), (22, 166, 178), (82, 218, 212)
        sand_col, cliff_col = (242, 222, 166), (112, 94, 64)
    else:
        sea_deep, sea_mid, sea_shallow = (12, 106, 132), (24, 152, 172), (78, 206, 214)
        sand_col, cliff_col = (238, 212, 148), (118, 92, 60)

    outline_ink = (30, 27, 24, 230)
    foam_c = (234, 250, 255, 215)
    # Paint ocean bays wrapping outer West, East, and lower South corners while keeping inner [340..2060] land wide open!
    coast_in = 34 if is_flood else 0
    west_poly = [
        (0, 0), (310 + coast_in, 0), (260 + coast_in, 340), (210 + coast_in, 660),
        (195 + coast_in, 1020), (225 + coast_in, 1380), (285 + coast_in, 1720),
        (360 + coast_in, WORLD_SIZE), (0, WORLD_SIZE),
    ]
    east_poly = [
        (WORLD_SIZE, 0), (WORLD_SIZE - 310 - coast_in, 0), (WORLD_SIZE - 260 - coast_in, 340),
        (WORLD_SIZE - 210 - coast_in, 660), (WORLD_SIZE - 195 - coast_in, 1020),
        (WORLD_SIZE - 225 - coast_in, 1380), (WORLD_SIZE - 285 - coast_in, 1720),
        (WORLD_SIZE - 360 - coast_in, WORLD_SIZE), (WORLD_SIZE, WORLD_SIZE),
    ]
    south_sea = [
        (0, 2110 - coast_in), (480, 2165 - coast_in), (920, 2140 - coast_in),
        (1200, 2185 - coast_in), (1520, 2135 - coast_in), (1920, 2160 - coast_in),
        (WORLD_SIZE, 2095 - coast_in), (WORLD_SIZE, WORLD_SIZE), (0, WORLD_SIZE),
    ]

    for poly, shift_x, shift_y in ((west_poly, 1, 0), (east_poly, -1, 0), (south_sea, 0, -1)):
        # Warm golden beach + dark storybook cliff rim behind the surf line.
        beach_pts = [(px + shift_x * 46, py + shift_y * 42) if (0 < px < WORLD_SIZE or (shift_y != 0 and py < WORLD_SIZE)) else (px, py) for px, py in poly]
        shall_pts = [(px + shift_x * 16, py + shift_y * 14) if (0 < px < WORLD_SIZE or (shift_y != 0 and py < WORLD_SIZE)) else (px, py) for px, py in poly]
        deep_pts = [(px - shift_x * 65, py - shift_y * 55) if (0 < px < WORLD_SIZE or (shift_y != 0 and py < WORLD_SIZE)) else (px, py) for px, py in poly]
        draw.polygon(beach_pts, fill=sand_col, outline=cliff_col, width=6)
        draw.polygon(shall_pts, fill=sea_shallow)
        draw.polygon(poly, fill=sea_mid)
        draw.polygon(deep_pts, fill=sea_deep)

    # Drifting ice floes during Day 1 snow / Ice Age freeze!
    if is_snowy:
        for fx, fy, rx, ry in ((110, 520, 48, 22), (95, 1180, 58, 26), (2290, 560, 52, 24), (2280, 1280, 56, 26), (620, 2280, 68, 26), (1760, 2270, 74, 28)):
            draw.ellipse((fx - rx, fy - ry, fx + rx, fy + ry), fill=(238, 248, 255, 225), outline=(146, 184, 206, 210), width=3)

    # Twin charming bridged satellite islets (West & East coves) — classic Ocean Archipelago silhouette!
    grass_top = (228, 238, 244) if is_snowy else tuple(pal.get("grass_light", (118, 178, 72)))
    for side, (ix, iy) in ((-1, (148, 860)), (1, (WORLD_SIZE - 148, 860))):
        # Soft shallow turquoise halo around islet (animated surf renders live per frame)
        draw.ellipse((ix - 122, iy - 88, ix + 122, iy + 96), fill=sea_shallow)
        draw.ellipse((ix - 104, iy - 70, ix + 104, iy + 80), fill=sand_col, outline=outline_ink, width=3)
        draw.ellipse((ix - 92, iy - 56, ix + 92, iy + 68), fill=cliff_col, outline=outline_ink, width=3)
        draw.ellipse((ix - 90, iy - 66, ix + 90, iy + 52), fill=grass_top, outline=outline_ink, width=3)
        # Cute miniature pine cluster on each islet
        for ox, oy in ((-34, -22), (0, -34), (36, -18)):
            draw.polygon([(ix + ox, iy + oy - 32), (ix + ox - 18, iy + oy + 8), (ix + ox + 18, iy + oy + 8)], fill=(48, 108, 48) if not is_snowy else (72, 118, 92), outline=outline_ink, width=2)
            if is_snowy:
                draw.polygon([(ix + ox, iy + oy - 32), (ix + ox - 9, iy + oy - 12), (ix + ox + 9, iy + oy - 12)], fill=(242, 250, 255))
        # Arched connecting bridge once huts unlock on Day 4+!
        if has_huts:
            bx0 = ix + 78 if side == -1 else ix - 152
            bx1 = bx0 + 74
            br_fill = (146, 98, 52) if re_name in ("Cave Era", "Bronze Age") else ((192, 186, 174) if re_name in ("Classical Age", "Medieval Age", "Renaissance") else (152, 186, 206))
            br_trim = (86, 242, 255) if re_name in ("Cyber Age", "Solarpunk Age", "Space Age") else (48, 36, 26)
            draw.rounded_rectangle((bx0, iy - 16, bx1, iy + 16), radius=5, fill=br_fill, outline=br_trim, width=3)
            for plx in range(int(bx0 + 10), int(bx1 - 6), 12):
                draw.line((plx, iy - 14, plx, iy + 14), fill=br_trim, width=2)

    # Coastal stone lighthouse perched on the southeast headland (unlocked Medieval+).
    if day >= 15 and re_name not in ("Cave Era", "Bronze Age"):
        lx, ly = 1885, 1805
        draw.ellipse((lx - 38, ly - 16, lx + 38, ly + 20), fill=sand_col, outline=outline_ink, width=2)
        tower_c = (242, 242, 238) if re_name not in ("Cyber Age", "Space Age") else (216, 238, 248)
        stripe_c = (212, 56, 48) if re_name not in ("Cyber Age", "Space Age", "Solarpunk Age") else ((58, 198, 128) if re_name == "Solarpunk Age" else (78, 238, 255))
        draw.polygon([(lx - 18, ly + 8), (lx + 18, ly + 8), (lx + 11, ly - 64), (lx - 11, ly - 64)], fill=tower_c, outline=outline_ink, width=3)
        draw.polygon([(lx - 15, ly - 16), (lx + 15, ly - 16), (lx + 13, ly - 32), (lx - 13, ly - 32)], fill=stripe_c)
        draw.rectangle((lx - 12, ly - 76, lx + 12, ly - 62), fill=(255, 228, 112), outline=outline_ink, width=2)
        draw.polygon([(lx - 15, ly - 76), (lx, ly - 94), (lx + 15, ly - 76)], fill=stripe_c, outline=outline_ink, width=2)


def _draw_waterfront_fishers(
    draw: ImageDraw.ImageDraw,
    to_screen: Any,
    zoom: float,
    t_s: float,
    raw_era: str,
    meander: float,
    *,
    is_frozen: bool = False,
    is_empty_launch: bool = False,
    use_archipelago_art: bool = False,
) -> None:
    """Renders 2-3 stationary chibi fishers along the waterfront pier with subtle idle bob & concentric water ripples."""
    if is_frozen or is_empty_launch:
        return
    re_name = str(raw_era or "Cave Era").strip()
    if use_archipelago_art:
        # Anchored flush on the main left harbor pier (1038, 1748..1822) & right sandy jetty (1268, 1742..1782)!
        spots_xy = (
            (1022.0, 1774.0 if re_name == "Cave Era" else 1796.0, -1),
            (1056.0, 1782.0 if re_name == "Cave Era" else 1812.0, 1),
            (1268.0, 1766.0 if re_name == "Cave Era" else 1778.0, -1),
        )
    else:
        spots_xy = (
            (PLAZA_X - 242.0, river_center_y(PLAZA_X - 242.0, meander=meander) - (62.0 if re_name == "Cave Era" else 22.0), 1),
            (PLAZA_X + 156.0, river_center_y(PLAZA_X + 156.0, meander=meander) - (62.0 if re_name == "Cave Era" else 22.0), -1),
            (PLAZA_X + 246.0, river_center_y(PLAZA_X + 246.0, meander=meander) - (62.0 if re_name == "Cave Era" else 22.0), 1),
        )
    count = 2 if re_name in ("Cave Era", "Bronze Age") else 3
    outline = (30, 27, 24, 245)
    tunic_by_era = {
        "Cave Era": (152, 108, 68),
        "Bronze Age": (196, 146, 78),
        "Classical Age": (240, 234, 218),
        "Medieval Age": (74, 118, 168),
        "Renaissance": (146, 54, 72),
        "Industrial Age": (78, 86, 98),
        "Modern Age": (46, 138, 214),
        "Cyber Age": (52, 42, 96),
        "Solarpunk Age": (236, 248, 234),
        "Space Age": (222, 234, 246),
    }
    tunic = tunic_by_era.get(re_name, (148, 108, 72))
    for idx, (fx_w, fy_w, fdir) in enumerate(spots_xy[:count]):
        sx, sy = to_screen(fx_w, fy_w)
        if not (-60 <= sx <= OUT_W + 60 and -60 <= sy <= OUT_H + 60):
            continue
        bob = math.sin(t_s * 2.4 + idx * 1.9) * 1.2 * zoom
        s = zoom * (0.78 if use_archipelago_art else 0.92)
        ow = max(1, int(round(1.7 * s)))
        # Tiny chibi body + head perched facing the open bay water
        draw.ellipse((sx - 5.5 * s, sy - 2 * s, sx + 5.5 * s, sy + 2.8 * s), fill=(12, 18, 20, 88))
        draw.rounded_rectangle((sx - 5.2 * s, sy - 10.5 * s + bob, sx + 5.2 * s, sy + bob), radius=max(2, int(3 * s)), fill=tunic, outline=outline, width=ow)
        draw.ellipse((sx - 5.8 * s, sy - 20 * s + bob, sx + 5.8 * s, sy - 9 * s + bob), fill=(242, 200, 164), outline=outline, width=ow)
        # Hat / headband accent
        if re_name in ("Industrial Age", "Modern Age"):
            draw.pieslice((sx - 6.2 * s, sy - 21.5 * s + bob, sx + 6.2 * s, sy - 11.5 * s + bob), 180, 360, fill=(214, 68, 54) if re_name == "Modern Age" else (58, 60, 68), outline=outline, width=ow)
        elif re_name in ("Solarpunk Age", "Space Age", "Cyber Age"):
            draw.rounded_rectangle((sx - 4.5 * s, sy - 15.8 * s + bob, sx + 4.5 * s, sy - 12.5 * s + bob), radius=2, fill=(72, 242, 255, 210), outline=outline, width=1)
        # Era fishing tool (spear -> bamboo rod -> net/rod -> glowing aqua scanner rod) dipping straight into turquoise bay
        tip_x = sx + fdir * 22.0 * s
        tip_y = sy + 26.0 * s
        if re_name == "Cave Era":
            draw.line((sx + fdir * 4 * s, sy - 8 * s + bob, tip_x, tip_y), fill=(116, 76, 38, 255), width=max(2, int(2.2 * s)))
        elif re_name in ("Solarpunk Age", "Space Age", "Cyber Age"):
            rod_tip_y = sy - 18 * s + bob
            draw.line((sx + fdir * 4 * s, sy - 6 * s + bob, tip_x, rod_tip_y), fill=(216, 244, 252, 255), width=max(2, int(2.0 * s)))
            draw.line((tip_x, rod_tip_y, tip_x, tip_y), fill=(78, 246, 255, 200), width=max(1, int(1.5 * s)))
            draw.ellipse((tip_x - 2.8 * s, tip_y - 2.8 * s, tip_x + 2.8 * s, tip_y + 2.8 * s), fill=(96, 252, 255, 225))
        else:
            rod_tip_y = sy - 20 * s + bob
            rod_c = (158, 118, 58, 255) if re_name in ("Bronze Age", "Classical Age") else (92, 62, 34, 255)
            draw.line((sx + fdir * 4 * s, sy - 6 * s + bob, tip_x, rod_tip_y), fill=rod_c, width=max(2, int(2.0 * s)))
            draw.line((tip_x, rod_tip_y, tip_x, tip_y), fill=(232, 242, 246, 175), width=1)
            draw.ellipse((tip_x - 2.2 * s, tip_y - 2.2 * s, tip_x + 2.2 * s, tip_y + 2.2 * s), fill=(232, 54, 48, 240))
            if re_name in ("Medieval Age", "Renaissance") and idx == 1:
                draw.arc((tip_x - 6 * s, tip_y - 3 * s, tip_x + 6 * s, tip_y + 7 * s), 0, 180, fill=(214, 198, 158, 205), width=max(1, int(1.5 * s)))
        # Looping concentric water ripples around line/spear tip!
        for r_i in range(2):
            ru = (t_s * 0.65 + r_i * 0.5 + idx * 0.27) % 1.0
            rr = (3.0 + ru * 12.0) * s
            ra = int(195 * (1.0 - ru))
            rip_c = (118, 250, 255, ra) if re_name in ("Solarpunk Age", "Space Age", "Cyber Age") else (238, 252, 255, ra)
            draw.ellipse((tip_x - rr, tip_y - rr * 0.45, tip_x + rr, tip_y + rr * 0.45), outline=rip_c, width=max(1, int(1.5 * s)))


def _draw_era_road_traffic(
    draw: ImageDraw.ImageDraw,
    to_screen: Any,
    zoom: float,
    t_s: float,
    raw_era: str,
    *,
    has_wheel: bool = False,
    has_huts: bool = False,
    is_empty_launch: bool = False,
    has_battle: bool = False,
) -> None:
    """Animates 4-6 lightweight era-accurate moving vehicles along the main cardinal avenues (drawn under nameplates)."""
    if is_empty_launch or not has_wheel:
        return
    re_name = str(raw_era or "Cave Era").strip()
    outline = (30, 27, 24, 245)
    # 4 vehicles on Cave/Bronze, 6 on Classical+ (4 E/W avenue + 2 N/S avenue).
    lanes = (
        ("ew", 1, PLAZA_Y - 26.0, 58.0, 0.08, (218, 56, 48)),
        ("ew", -1, PLAZA_Y + 26.0, 52.0, 0.44, (242, 198, 52)),
        ("ns", 1, PLAZA_X - 28.0, 48.0, 0.21, (54, 134, 224)),
        ("ns", -1, PLAZA_X + 28.0, 50.0, 0.67, (240, 244, 248)),
        ("ew", 1, PLAZA_Y - 26.0, 62.0, 0.58, (58, 186, 136)),
        ("ew", -1, PLAZA_Y + 26.0, 56.0, 0.86, (238, 124, 48)),
    )
    count = 4 if re_name in ("Cave Era", "Bronze Age") or not has_huts else 6
    speed_mult = 1.65 if re_name in ("Cyber Age", "Solarpunk Age", "Space Age") else (1.35 if re_name == "Modern Age" else (1.10 if re_name == "Industrial Age" else 0.78))
    span_lo, span_hi = 775.0, 1625.0
    span_len = span_hi - span_lo

    for idx, (axis, vdir, fixed_c, spd, off_u, body_rgb) in enumerate(lanes[:count]):
        u = (off_u + vdir * (t_s * spd * speed_mult / span_len)) % 1.0
        pos = span_lo + u * span_len
        if axis == "ew":
            vx, vy = pos, fixed_c
            # Keep clear of central cave & plaza monument center
            if abs(vx - PLAZA_X) < 115.0:
                continue
        else:
            vx, vy = fixed_c, 800.0 + u * 750.0
            if abs(vy - CAVE_Y) < 135.0 or (has_battle and abs(vy - (PLAZA_Y + 260.0)) < 175.0):
                continue
        sx, sy = to_screen(vx, vy)
        if not (-70 <= sx <= OUT_W + 70 and -70 <= sy <= OUT_H + 70):
            continue
        s = zoom
        hw, hh = (16.0 * s, 9.0 * s) if axis == "ew" else (10.0 * s, 15.0 * s)
        # Ground drop shadow
        draw.ellipse((sx - hw * 1.05, sy - hh * 0.4 + 4 * s, sx + hw * 1.05, sy + hh * 0.95 + 4 * s), fill=(12, 16, 20, 88))

        if re_name in ("Cyber Age", "Solarpunk Age", "Space Age"):
            # Sleek glowing cyan/amber hover-pod with translucent light trail!
            glow_c = (82, 242, 255) if idx % 2 == 0 else ((255, 198, 72) if re_name == "Space Age" else (104, 246, 178))
            if axis == "ew":
                draw.line((sx - vdir * hw * 2.4, sy, sx, sy), fill=(*glow_c, 125), width=max(2, int(5 * s)))
            else:
                draw.line((sx, sy - vdir * hh * 2.4, sx, sy), fill=(*glow_c, 125), width=max(2, int(5 * s)))
            draw.rounded_rectangle((sx - hw, sy - hh, sx + hw, sy + hh), radius=max(3, int(6 * s)), fill=(236, 244, 252), outline=outline, width=max(1, int(1.8 * s)))
            draw.ellipse((sx - hw * 0.55, sy - hh * 0.55, sx + hw * 0.55, sy + hh * 0.55), fill=(*glow_c, 225))
        elif re_name == "Modern Age":
            # Bright tiny car with windshield & warm headlights!
            draw.rounded_rectangle((sx - hw, sy - hh, sx + hw, sy + hh), radius=max(2, int(4 * s)), fill=body_rgb, outline=outline, width=max(1, int(1.8 * s)))
            draw.rounded_rectangle((sx - hw * 0.52, sy - hh * 0.62, sx + hw * 0.52, sy + hh * 0.35), radius=2, fill=(168, 224, 248), outline=outline, width=1)
            if axis == "ew":
                hx_f = sx + vdir * hw
                draw.polygon([(hx_f, sy - 4 * s), (hx_f + vdir * 16 * s, sy - 8 * s), (hx_f + vdir * 16 * s, sy + 8 * s), (hx_f, sy + 4 * s)], fill=(255, 246, 186, 72))
        elif re_name == "Industrial Age":
            # Dark iron steam tram puffing tiny white steam dots!
            draw.rounded_rectangle((sx - hw * 1.15, sy - hh * 1.05, sx + hw * 1.15, sy + hh * 0.95), radius=max(2, int(3 * s)), fill=(58, 62, 72), outline=outline, width=max(1, int(2.0 * s)))
            draw.rectangle((sx - hw * 0.85, sy - hh * 0.55, sx + hw * 0.85, sy - hh * 0.05), fill=(255, 214, 108))
            for pi in range(2):
                pu = (t_s * 1.3 + pi * 0.5 + idx * 0.2) % 1.0
                px_s = sx - (vdir * pu * 18.0 * s if axis == "ew" else 0.0)
                py_s = sy - hh - pu * 16.0 * s
                pr_s = (2.5 + pu * 3.8) * s
                draw.ellipse((px_s - pr_s, py_s - pr_s, px_s + pr_s, py_s + pr_s), fill=(232, 236, 242, int(165 * (1.0 - pu))))
        elif re_name in ("Classical Age", "Medieval Age", "Renaissance"):
            # Covered wooden horse carriage / supply wagon
            draw.rounded_rectangle((sx - hw, sy - hh * 0.85, sx + hw, sy + hh * 0.75), radius=max(2, int(4 * s)), fill=(134, 88, 46), outline=outline, width=max(1, int(1.8 * s)))
            draw.ellipse((sx - hw * 0.82, sy - hh * 1.15, sx + hw * 0.82, sy + hh * 0.28), fill=(238, 224, 192), outline=outline, width=1)
        else:
            # Cave (Day 5+) & Bronze: wooden hand-cart / ox-cart with spoked wheels
            draw.rounded_rectangle((sx - hw * 0.85, sy - hh * 0.75, sx + hw * 0.85, sy + hh * 0.65), radius=2, fill=(148, 102, 54), outline=outline, width=max(1, int(1.8 * s)))
            draw.ellipse((sx - hw * 0.5, sy - hh * 0.8, sx + hw * 0.5, sy + hh * 0.1), fill=(214, 186, 128), outline=outline, width=1)
            for wx_o in (-hw * 0.55, hw * 0.55):
                draw.ellipse((sx + wx_o - 3 * s, sy + hh * 0.4 - 3 * s, sx + wx_o + 3 * s, sy + hh * 0.4 + 3 * s), fill=(72, 48, 24), outline=outline, width=1)


def _draw_plot_pad(draw: ImageDraw.ImageDraw, x: float, y: float, level: int, era: str, *, on_archipelago: bool = False, house_type: str = "") -> None:
    if str(house_type or "").strip().lower() == "stone_burrow":
        return
    raw = str(era or "Cave Era").strip()
    c_era = _canonical_era(raw)
    if on_archipelago:
        # Subtle soft sunlit garden/contact shadow skirt so homes blend seamlessly into the emerald island meadow!
        rw = 36 + level * 4
        rd = 20 + level * 3
        if raw == "Cyber Age":
            draw.ellipse((x - rw, y - rd + 2, x + rw, y + rd + 2), fill=(36, 26, 68, 92), outline=(236, 78, 224, 95), width=2)
        elif raw == "Space Age":
            draw.ellipse((x - rw, y - rd + 2, x + rw, y + rd + 2), fill=(46, 76, 104, 88), outline=(88, 232, 255, 95), width=2)
        elif raw == "Solarpunk Age":
            draw.ellipse((x - rw, y - rd + 2, x + rw, y + rd + 2), fill=(214, 240, 206, 68), outline=(72, 182, 112, 76), width=1)
        else:
            draw.ellipse((x - rw, y - rd + 4, x + rw, y + rd + 4), fill=(52, 82, 28, 48))
            draw.ellipse((x - rw * 0.72, y - rd * 0.65 + 3, x + rw * 0.72, y + rd * 0.65 + 3), fill=(192, 182, 148, 52))
        return
    pad_w = 48 + level * 5
    pad_d = 28 + level * 4
    if c_era == "Stone Age":
        draw.ellipse((x - pad_w, y - pad_d, x + pad_w, y + pad_d), fill=(142, 124, 82, 118), outline=(198, 178, 130, 88), width=2)
    elif raw == "Cyber Age":
        draw.polygon([(x, y - pad_d), (x + pad_w, y), (x, y + pad_d), (x - pad_w, y)], fill=(42, 32, 74, 175), outline=(236, 78, 224, 145))
    elif raw == "Solarpunk Age":
        draw.ellipse((x - pad_w, y - pad_d, x + pad_w, y + pad_d), fill=(214, 236, 208, 155), outline=(66, 178, 112, 135), width=2)
    elif raw == "Space Age":
        draw.polygon([(x, y - pad_d), (x + pad_w, y), (x, y + pad_d), (x - pad_w, y)], fill=(52, 82, 108, 175), outline=(88, 232, 255, 145))
    elif raw in ("Classical Age", "Renaissance"):
        draw.polygon([(x, y - pad_d), (x + pad_w, y), (x, y + pad_d), (x - pad_w, y)], fill=(212, 202, 176, 140), outline=(242, 224, 182, 125))
    elif raw == "Industrial Age":
        draw.polygon([(x, y - pad_d), (x + pad_w, y), (x, y + pad_d), (x - pad_w, y)], fill=(104, 98, 92, 145), outline=(64, 58, 54, 125))
    elif raw == "Modern Age":
        draw.polygon([(x, y - pad_d), (x + pad_w, y), (x, y + pad_d), (x - pad_w, y)], fill=(154, 162, 170, 145), outline=(218, 224, 230, 125))
    else:
        draw.polygon([(x, y - pad_d), (x + pad_w, y), (x, y + pad_d), (x - pad_w, y)], fill=(152, 134, 92, 130), outline=(232, 214, 168, 110))


def _draw_stone_burrow(
    draw: ImageDraw.ImageDraw,
    x: float,
    y: float,
    status: str,
    pal: dict[str, Any],
    era: str,
) -> None:
    """Draws a compact, 100% stone-and-earth sunken burrow house matching Cave Era 2D outlined vector style (zero wood)."""
    _ = (pal, era)
    is_dim = status in ("ruined", "fallen")
    dim = (lambda c, amt=0.28: _lerp_rgb(c, (96, 94, 86), amt)) if is_dim else (lambda c, amt=0.0: c)

    outline_col = (40, 36, 32)
    grass_mid = dim((158, 194, 58))
    grass_hi = dim((176, 209, 66))
    grass_sh = dim((128, 166, 48))
    tuft_col = dim((68, 108, 40))

    # 1. Subtle dark oval ground shadow underneath (standard villager hut shadow tone & footprint)
    draw.ellipse((x - 36, y - 2, x + 40, y + 20), fill=(18, 22, 16, 72))

    # 2. Low half-dome earth mound matching map grass green + dark outline stroke weight
    draw.pieslice((x - 33, y - 27, x + 33, y + 27), 180, 360, fill=grass_mid)
    draw.ellipse((x - 33, y - 10, x + 33, y + 14), fill=grass_mid)
    draw.pieslice((x - 29, y - 24, x + 16, y + 14), 192, 320, fill=grass_hi)
    draw.pieslice((x - 8, y - 25, x + 32, y + 25), 295, 360, fill=grass_sh)
    draw.chord((x - 32, y - 8, x + 32, y + 13), 15, 165, fill=grass_sh)
    draw.arc((x - 33, y - 27, x + 33, y + 27), 180, 360, fill=outline_col, width=2)
    draw.arc((x - 33, y - 10, x + 33, y + 14), 0, 180, fill=outline_col, width=2)
    draw.line((x - 33, y, x - 33, y + 2), fill=outline_col, width=2)
    draw.line((x + 33, y, x + 33, y + 2), fill=outline_col, width=2)

    # 3. Tiny grass-tuft strokes on top so the sunken mound blends directly into the meadow
    for gx_o, gy_o, blades in (
        (-16.0, -19.0, ((-3.0, -5.0), (2.0, -6.0))),
        (-3.0, -24.0, ((-3.2, -5.0), (0.0, -7.0), (3.0, -5.0))),
        (17.0, -18.0, ((-2.2, -5.0), (2.8, -4.5))),
    ):
        for dx_b, dy_b in blades:
            draw.line((x + gx_o, y + gy_o, x + gx_o + dx_b, y + gy_o + dy_b), fill=tuft_col, width=2)

    # 4. Tiny stone ring vent peeking out near the top of the grass dome
    draw.ellipse((x + 4, y - 26, x + 16, y - 19), fill=dim((116, 110, 100)), outline=outline_col, width=2)
    draw.ellipse((x + 4.5, y - 27.5, x + 15.5, y - 21.5), fill=dim((148, 142, 132)), outline=outline_col, width=2)
    draw.ellipse((x + 7.2, y - 26.0, x + 12.8, y - 23.0), fill=(24, 18, 16))
    if not is_dim:
        draw.ellipse((x + 8.8, y - 25.2, x + 11.2, y - 23.8), fill=(214, 124, 46, 155))

    # 5. 100% Stone arched doorway (exact grey granite palette from THE CAVE & STONE MONOLITH, zero wood)
    draw.pieslice((x - 17, y - 14, x + 17, y + 20), 180, 360, fill=dim((104, 98, 90)), outline=outline_col, width=2)
    draw.rectangle((x - 17, y + 2, x + 17, y + 12), fill=dim((104, 98, 90)))
    arch_stones = (
        ([(x - 18, y + 11), (x - 11, y + 11), (x - 11, y + 1), (x - 17, y + 1)], dim((144, 138, 126))),
        ([(x - 17, y + 1), (x - 11, y + 1), (x - 7, y - 7), (x - 13, y - 10)], dim((154, 148, 136))),
        ([(x - 7, y - 14), (x + 7, y - 14), (x + 5, y - 7), (x - 5, y - 7)], dim((148, 142, 130))),
        ([(x + 7, y - 7), (x + 11, y + 1), (x + 17, y + 1), (x + 13, y - 10)], dim((116, 110, 100))),
        ([(x + 11, y + 11), (x + 18, y + 11), (x + 17, y + 1), (x + 11, y + 1)], dim((100, 94, 86))),
    )
    for pts, col in arch_stones:
        draw.polygon(pts, fill=col, outline=outline_col, width=2)

    # 6. Recessed dark brown/black archway + soft warm amber thermal inner glow (Cave firelight tone)
    draw.pieslice((x - 11, y - 8, x + 11, y + 14), 180, 360, fill=(20, 14, 14), outline=(34, 28, 24), width=2)
    draw.rectangle((x - 11, y + 2, x + 11, y + 12), fill=(20, 14, 14))
    if not is_dim:
        draw.pieslice((x - 10, y - 5, x + 10, y + 14), 180, 360, fill=(138, 66, 22, 118))
        draw.pieslice((x - 7.5, y - 1, x + 7.5, y + 13), 180, 360, fill=(212, 112, 34, 112))
        draw.ellipse((x - 6, y + 4, x + 6, y + 12), fill=(255, 168, 56, 128))
    else:
        draw.pieslice((x - 8, y - 1, x + 8, y + 13), 180, 360, fill=(116, 62, 26, 68))

    # 7. Two flat stepped grey stone slabs leading slightly down into the opening
    draw.polygon(
        [(x - 11, y + 10), (x + 11, y + 10), (x + 13, y + 14), (x - 13, y + 14)],
        fill=dim((116, 110, 100)), outline=outline_col, width=2,
    )
    draw.line((x - 10, y + 11, x + 10, y + 11), fill=dim((144, 138, 126)), width=1)
    draw.polygon(
        [(x - 14, y + 14), (x + 14, y + 14), (x + 16, y + 19), (x - 16, y + 19)],
        fill=dim((146, 140, 128)), outline=outline_col, width=2,
    )
    draw.line((x - 15, y + 19, x + 15, y + 19), fill=dim((88, 82, 74)), width=2)

    # 8. Flanking small rounded grey boulders at the base (exact THE CAVE boulder style)
    for bx_o, by_o, rx_o, ry_o, bcol in (
        (-23.0, 9.0, 7.5, 5.0, dim((132, 126, 116))),
        (23.0, 9.0, 8.0, 5.2, dim((108, 102, 94))),
        (30.0, 12.5, 4.2, 3.0, dim((122, 116, 106))),
    ):
        draw.ellipse((x + bx_o - rx_o, y + by_o - ry_o, x + bx_o + rx_o, y + by_o + ry_o), fill=bcol, outline=outline_col, width=2)
        draw.ellipse(
            (x + bx_o - rx_o * 0.62, y + by_o - ry_o * 0.68, x + bx_o + rx_o * 0.22, y + by_o - ry_o * 0.12),
            fill=(176, 170, 158, 92),
        )

    if status == "fallen":
        mx, my = x + 24, y + 12
        draw.rounded_rectangle((mx - 7, my - 16, mx + 7, my + 2), radius=4, fill=(224, 220, 210), outline=(48, 42, 38), width=2)
        draw.line((mx, my - 26, mx, my - 10), fill=(252, 214, 86), width=2)
        draw.polygon([(mx, my - 26), (mx + 12, my - 21), (mx, my - 16)], fill=(218, 48, 52), outline=(88, 18, 22))


def _draw_building_body(draw: ImageDraw.ImageDraw, x: float, y: float, level: int, status: str, pal: dict[str, Any], era: str, house_type: str = "") -> None:
    """Draws distinct 4-tier architecture for ALL 10 eras, plus lush era-matched dormant homes & fallen warrior cairns."""
    if str(house_type or "").strip().lower() == "stone_burrow":
        _draw_stone_burrow(draw, x, y, status, pal, era)
        return
    raw = str(era or "Cave Era").strip()
    c_era = _canonical_era(raw)
    level = max(1, min(4, int(level)))
    wl, wr = pal["wall_l"], pal["wall_r"]
    rl, rr, rhi = pal["roof_l"], pal["roof_r"], pal["roof_hi"]
    win = pal["window"]

    if status in ("ruined", "fallen"):
        # Cohesive, atmospheric quiet/dormant era-matched home (so late metropolises look radiant & sculpted, NEVER grey blobs!)
        blend_target = (98, 94, 88) if raw not in ("Cyber Age", "Space Age", "Solarpunk Age") else ((46, 38, 86) if raw == "Cyber Age" else ((78, 128, 152) if raw == "Space Age" else (188, 224, 198)))
        dim = lambda c, amt=0.34: _lerp_rgb(c, blend_target, amt)
        dwl, dwr, drl, drr = dim(wl, 0.30), dim(wr, 0.30), dim(rl, 0.32), dim(rr, 0.32)
        h_d = 19 if level == 1 else (25 if level == 2 else 31)
        if c_era == "Stone Age":
            draw.polygon([(x - 22, y + 6), (x + 34, y + 13), (x + 22, y - 4)], fill=(14, 18, 14, 58))
            draw.polygon([(x - 24, y + 6), (x, y + 14), (x, y - 28)], fill=dim((208, 178, 132), 0.28), outline=(58, 42, 26, 190))
            draw.polygon([(x, y + 14), (x + 24, y + 6), (x, y - 28)], fill=dim((164, 132, 90), 0.28), outline=(58, 42, 26, 190))
            draw.polygon([(x - 5, y + 12), (x + 3, y + 14), (x - 1, y - 2)], fill=(54, 34, 20))
        elif raw == "Solarpunk Age":
            # Soft cream-white eco-dome cottage crowned with living emerald turf & glowing mint glass skylight!
            draw.ellipse((x - 26, y - 4, x + 36, y + 18), fill=(16, 48, 30, 56))
            draw.pieslice((x - 26, y - 28, x + 26, y + 16), 180, 360, fill=(232, 244, 232), outline=(48, 128, 82), width=2)
            draw.pieslice((x - 26, y - 28, x + 26, y + 2), 198, 342, fill=(76, 186, 108))
            draw.ellipse((x - 26, y - 8, x + 26, y + 14), fill=(214, 234, 218), outline=(56, 138, 88), width=1)
            draw.ellipse((x - 9, y - 10, x + 9, y + 5), fill=(128, 238, 224), outline=(44, 118, 98), width=1)
            draw.ellipse((x - 5, y - 8, x + 2, y - 2), fill=(236, 255, 252))
        elif raw == "Space Age":
            # Sleek titanium-silver orbital habitat dome with luminous aqua rim ring & reflective glass viewport!
            draw.ellipse((x - 26, y - 6, x + 36, y + 18), fill=(10, 22, 36, 74))
            draw.pieslice((x - 26, y - 29, x + 26, y + 16), 180, 360, fill=(148, 186, 212), outline=(88, 226, 248), width=2)
            draw.pieslice((x - 18, y - 26, x + 8, y + 2), 195, 315, fill=(198, 232, 248, 165))
            draw.ellipse((x - 26, y - 9, x + 26, y + 14), fill=(72, 116, 148), outline=(92, 232, 255), width=2)
            draw.arc((x - 20, y - 5, x + 20, y + 10), 10, 170, fill=(134, 246, 255, 210), width=2)
        elif raw == "Cyber Age":
            _draw_iso_box(draw, x, y + 2, 25, 14, h_d + 8, (54, 42, 98), (34, 26, 68), (82, 46, 128), outline=(198, 78, 218, 215))
            draw.line((x - 18, y - h_d + 5, x - 4, y - h_d + 12), fill=(86, 238, 255), width=2)
            draw.line((x + 4, y - h_d + 12, x + 17, y - h_d + 5), fill=(238, 86, 228), width=2)
        elif raw in ("Classical Age", "Renaissance", "Medieval Age"):
            _draw_iso_box(draw, x, y + 2, 25, 14, h_d, dwl, dwr, drl)
            _draw_pitched_roof(draw, x, y + 2, 26, 15, h_d, 13, drl, drr)
            _draw_lit_window(draw, x - 13, y - 10, x - 6, y - 3, _lerp_rgb(win, (196, 168, 118), 0.45), glow=False)
            draw.rectangle((x + 7, y - 9, x + 14, y + 2), fill=(62, 42, 28))
        elif raw == "Modern Age":
            _draw_iso_box(draw, x, y + 2, 25, 14, h_d + 6, (194, 212, 228), (138, 162, 184), (106, 132, 158))
            draw.line((x - 20, y - h_d + 6, x - 3, y - h_d + 14), fill=(154, 222, 250), width=3)
            draw.line((x + 3, y - h_d + 14, x + 20, y - h_d + 6), fill=(116, 186, 224), width=2)
        else:
            _draw_iso_box(draw, x, y + 2, 25, 14, h_d, dwl, dwr, drl)
            _draw_lit_window(draw, x - 12, y - 9, x - 5, y - 2, _lerp_rgb(win, (186, 158, 110), 0.45), glow=False)
            draw.rectangle((x + 6, y - 8, x + 13, y + 2), fill=(58, 42, 30))
        if status == "fallen":
            # Crisp miniature warrior memorial stone + golden pole & crimson pennant beside the home!
            mx, my = x + 24, y + 12
            draw.rounded_rectangle((mx - 7, my - 16, mx + 7, my + 2), radius=4, fill=(224, 220, 210), outline=(48, 42, 38), width=2)
            draw.line((mx, my - 26, mx, my - 10), fill=(252, 214, 86), width=2)
            draw.polygon([(mx, my - 26), (mx + 12, my - 21), (mx, my - 16)], fill=(218, 48, 52), outline=(88, 18, 22))
        return

    # 1. CAVE ERA (hide teepee -> straw dome hut -> timber longhouse -> megalith brazier watchtower)
    if c_era == "Stone Age":
        if level == 1:
            draw.polygon([(x - 24, y + 5), (x + 42, y + 14), (x + 26, y - 6)], fill=(18, 22, 16, 72))
            draw.polygon([(x - 28, y + 6), (x, y + 16), (x, y - 38)], fill=(216, 184, 136), outline=(66, 44, 24, 195))
            draw.polygon([(x, y + 16), (x + 28, y + 6), (x, y - 38)], fill=(172, 136, 92), outline=(66, 44, 24, 195))
            draw.line((x - 16, y - 10, x, y - 4), fill=(174, 82, 42), width=3)
            draw.line((x, y - 4, x + 16, y - 10), fill=(134, 62, 32), width=3)
            draw.line((x - 7, y - 47, x + 4, y - 30), fill=(96, 64, 34), width=3)
            draw.line((x + 7, y - 47, x - 4, y - 30), fill=(96, 64, 34), width=3)
            draw.polygon([(x - 7, y + 13), (x + 3, y + 15), (x - 2, y - 3)], fill=(58, 34, 20))
        elif level == 2:
            draw.ellipse((x - 26, y - 4, x + 48, y + 22), fill=(18, 22, 16, 74))
            draw.pieslice((x - 32, y - 28, x + 32, y + 22), 0, 180, fill=(168, 130, 88), outline=(68, 46, 26), width=2)
            draw.rectangle((x - 32, y - 14, x + 32, y + 6), fill=(186, 148, 104), outline=(68, 46, 26), width=2)
            draw.rectangle((x, y - 14, x + 32, y + 6), fill=(156, 120, 80))
            draw.polygon([(x - 39, y - 12), (x, y - 48), (x + 39, y - 12)], fill=(208, 158, 66), outline=(88, 60, 22), width=2)
            draw.polygon([(x, y - 48), (x + 39, y - 12), (x, y - 6)], fill=(168, 122, 44))
            draw.ellipse((x - 8, y - 6, x + 6, y + 14), fill=(62, 36, 18))
            draw.ellipse((x - 5, y + 2, x + 3, y + 10), fill=(255, 164, 52, 180))
        elif level == 3:
            draw.polygon([(x - 34, y + 8), (x + 56, y + 20), (x + 38, y - 12)], fill=(18, 22, 16, 74))
            _draw_iso_box(draw, x, y + 6, 40, 22, 24, (162, 118, 72), (124, 86, 50), (146, 102, 60), shadow=False)
            _draw_pitched_roof(draw, x, y + 6, 42, 23, 24, 28, (206, 152, 58), (156, 110, 38))
            draw.line((x - 20, y - 34, x + 20, y - 34), fill=(104, 68, 34), width=5)
            draw.rectangle((x - 22, y - 8, x - 12, y + 2), fill=(255, 186, 72))
            draw.rectangle((x + 10, y - 10, x + 20, y + 2), fill=(58, 36, 20))
        else:
            draw.polygon([(x - 28, y + 8), (x + 68, y + 22), (x + 48, y - 10)], fill=(18, 22, 16, 82))
            _draw_iso_box(draw, x, y + 8, 38, 22, 24, (148, 138, 122), (108, 100, 88), (168, 158, 140), shadow=False)
            _draw_iso_box(draw, x, y - 12, 28, 16, 36, (162, 152, 136), (118, 110, 96), (178, 168, 150), shadow=False)
            draw.line((x - 26, y - 24, x, y - 10), fill=(214, 152, 46), width=4)
            draw.line((x, y - 10, x + 26, y - 24), fill=(168, 112, 28), width=4)
            _draw_iso_box(draw, x, y - 46, 24, 14, 24, (138, 98, 58), (102, 70, 40), (166, 124, 76), shadow=False)
            draw.ellipse((x - 16, y - 82, x + 16, y - 66), fill=(72, 64, 56), outline=(44, 38, 32), width=2)
            draw.polygon([(x - 8, y - 74), (x, y - 96), (x + 8, y - 74)], fill=(255, 222, 86))
        return

    # 2. BRONZE AGE (flat ochre mud-brick -> stepped adobe -> Mesopotamian ziggurat -> bronze obelisk tower)
    if raw in ("Bronze Age", "Bronze & Iron Age"):
        if level == 1:
            _draw_iso_box(draw, x, y + 2, 26, 15, 22, wl, wr, (218, 188, 132))
            draw.rectangle((x - 15, y - 12, x - 7, y - 3), fill=win)
            draw.rectangle((x + 8, y - 10, x + 16, y + 1), fill=(86, 54, 30))
        elif level == 2:
            _draw_iso_box(draw, x, y + 4, 34, 20, 26, wl, wr, (224, 194, 140))
            _draw_iso_box(draw, x - 6, y - 19, 19, 11, 14, wl, wr, rl, shadow=False)
            draw.rectangle((x - 22, y - 14, x - 12, y - 4), fill=win)
        elif level == 3:
            # 3-tier stepped mud-brick Ziggurat manor!
            _draw_iso_box(draw, x, y + 6, 42, 24, 18, wl, wr, (216, 182, 124))
            _draw_iso_box(draw, x, y - 12, 31, 18, 18, wl, wr, rl, shadow=False)
            _draw_iso_box(draw, x, y - 30, 19, 11, 14, wl, wr, rhi, shadow=False)
        else:
            _draw_iso_box(draw, x, y + 6, 38, 22, 26, wl, wr, (224, 192, 136))
            _draw_iso_box(draw, x, y - 18, 25, 14, 54, wl, wr, rhi, shadow=False)
            draw.polygon([(x - 22, y - 72), (x, y - 114), (x + 22, y - 72)], fill=(242, 192, 54), outline=(124, 86, 18), width=2)
        return

    # 3. CLASSICAL AGE (white marble peristyle homes, red terracotta Roman roofs, columns & pediment temples!)
    if raw == "Classical Age":
        if level == 1:
            _draw_iso_box(draw, x, y + 2, 27, 15, 22, (246, 242, 232), (202, 196, 182), rl)
            _draw_pitched_roof(draw, x, y + 2, 29, 16, 22, 13, (198, 86, 54), (148, 58, 36))
            for cx_p in (-18, -8, 8, 18):
                draw.line((x + cx_p, y - 16, x + cx_p, y + 6), fill=(252, 250, 244), width=3)
        elif level == 2:
            _draw_iso_box(draw, x, y + 4, 36, 20, 26, (246, 242, 232), (202, 196, 182), rl)
            _draw_pitched_roof(draw, x, y + 4, 38, 21, 26, 16, (198, 86, 54), (148, 58, 36))
            for cx_p in (-26, -15, -4, 10, 22):
                draw.line((x + cx_p, y - 18, x + cx_p, y + 8), fill=(254, 252, 246), width=3)
        elif level == 3:
            # Marble colonnade temple villa
            _draw_iso_box(draw, x, y + 8, 42, 24, 8, (214, 208, 194), (176, 170, 158), (236, 232, 222))
            _draw_iso_box(draw, x, y, 36, 20, 32, (248, 244, 236), (208, 202, 188), rl, shadow=False)
            _draw_pitched_roof(draw, x, y, 40, 22, 32, 20, (206, 92, 58), (152, 62, 38))
            for cx_p in (-28, -18, -8, 8, 18, 28):
                draw.line((x + cx_p, y - 28, x + cx_p, y + 2), fill=(255, 253, 248), width=4)
        else:
            # Fluted white marble Corinthian rotunda tower with terracotta dome & gold finial!
            _draw_iso_box(draw, x, y + 6, 36, 20, 24, (244, 240, 230), (198, 192, 178), (232, 226, 212))
            draw.rectangle((x - 24, y - 74, x + 24, y - 14), fill=(248, 244, 236), outline=(126, 120, 108), width=2)
            for cx_p in (-16, -6, 4, 14):
                draw.line((x + cx_p, y - 72, x + cx_p, y - 16), fill=(214, 208, 196), width=2)
            draw.pieslice((x - 28, y - 104, x + 28, y - 52), 180, 360, fill=(198, 86, 54), outline=(104, 42, 26), width=2)
            draw.ellipse((x - 5, y - 114, x + 5, y - 102), fill=(248, 208, 76), outline=(122, 88, 20), width=1)
        return

    # 4. RENAISSANCE (warm Venetian stucco palazzos, arched windows, gilded terracotta domes & clocktowers!)
    if raw == "Renaissance":
        if level == 1:
            _draw_iso_box(draw, x, y + 2, 27, 15, 24, wl, wr, rl)
            _draw_pitched_roof(draw, x, y + 2, 29, 16, 24, 15, (214, 106, 52), (162, 74, 34))
            draw.pieslice((x - 16, y - 14, x - 6, y - 2), 180, 360, fill=win, outline=(96, 62, 34))
            draw.rectangle((x - 16, y - 8, x - 6, y - 2), fill=win)
        elif level == 2:
            _draw_iso_box(draw, x, y + 4, 34, 20, 32, wl, wr, rl)
            draw.pieslice((x - 24, y - 52, x + 24, y - 14), 180, 360, fill=(214, 106, 52), outline=(112, 54, 24), width=2)
            draw.ellipse((x - 4, y - 58, x + 4, y - 48), fill=(252, 212, 76))
            for wx in (-22, -10, 8, 19):
                draw.rectangle((x + wx, y - 16, x + wx + 6, y - 5), fill=win)
        elif level == 3:
            # Grand Venetian dome basilica villa with golden rib dome!
            _draw_iso_box(draw, x, y + 6, 40, 23, 36, wl, wr, (226, 198, 148))
            draw.pieslice((x - 30, y - 72, x + 30, y - 18), 180, 360, fill=(218, 96, 48), outline=(108, 48, 20), width=2)
            draw.arc((x - 16, y - 70, x + 16, y - 20), 180, 360, fill=(252, 212, 82), width=3)
            draw.rectangle((x - 4, y - 84, x + 4, y - 70), fill=(252, 212, 76))
            for wx in (-26, -14, 8, 20):
                draw.rectangle((x + wx, y - 20, x + wx + 7, y - 6), fill=win)
        else:
            # Tall gilded Renaissance Campanile Clocktower!
            _draw_iso_box(draw, x, y + 6, 36, 20, 26, wl, wr, rl)
            _draw_iso_box(draw, x, y - 16, 22, 13, 66, wl, wr, rhi, shadow=False)
            draw.ellipse((x - 11, y - 76, x + 11, y - 54), fill=(252, 248, 232), outline=(196, 148, 38), width=3)
            draw.line((x, y - 65, x, y - 72), fill=(36, 28, 22), width=2)
            draw.line((x, y - 65, x + 6, y - 63), fill=(36, 28, 22), width=2)
            draw.pieslice((x - 24, y - 112, x + 24, y - 72), 180, 360, fill=(248, 204, 68), outline=(136, 94, 18), width=2)
            draw.line((x, y - 126, x, y - 110), fill=(255, 224, 96), width=3)
        return

    # 5. INDUSTRIAL AGE (red brick rowhouses, sawtooth factories, tall iron smokestacks & glowing furnace windows!)
    if raw == "Industrial Age":
        if level == 1:
            _draw_iso_box(draw, x, y + 2, 26, 15, 26, wl, wr, rl)
            draw.rectangle((x + 10, y - 42, x + 18, y - 24), fill=(72, 64, 60), outline=(28, 24, 22))
            draw.rectangle((x - 16, y - 14, x - 7, y - 4), fill=win)
        elif level == 2:
            _draw_iso_box(draw, x, y + 4, 34, 20, 34, wl, wr, rl)
            draw.rectangle((x + 12, y - 56, x + 22, y - 30), fill=(86, 56, 46), outline=(28, 22, 20), width=2)
            draw.ellipse((x + 14, y - 66, x + 28, y - 56), fill=(196, 192, 188, 145))
            for wx in (-22, -10, 6):
                draw.rectangle((x + wx, y - 18, x + wx + 7, y - 7), fill=win)
        elif level == 3:
            # Red-brick millhouse with twin tall iron smokestacks
            _draw_iso_box(draw, x, y + 6, 40, 23, 38, wl, wr, rl)
            for sx_c in (-16, 14):
                draw.rectangle((x + sx_c - 5, y - 74, x + sx_c + 5, y - 34), fill=(96, 54, 44), outline=(32, 22, 18), width=2)
                draw.rectangle((x + sx_c - 7, y - 76, x + sx_c + 7, y - 70), fill=(48, 48, 52))
                draw.ellipse((x + sx_c - 2, y - 88, x + sx_c + 18, y - 74), fill=(182, 178, 174, 138))
            for wx in (-28, -15, -2, 12, 24):
                draw.rectangle((x + wx, y - 18, x + wx + 7, y - 6), fill=win)
        else:
            # Towering brick foundry & steel smokestack complex
            _draw_iso_box(draw, x, y + 6, 38, 22, 54, wl, wr, rl)
            draw.rectangle((x - 12, y - 114, x + 10, y - 48), fill=(118, 56, 42), outline=(32, 22, 18), width=2)
            draw.rectangle((x - 16, y - 116, x + 14, y - 108), fill=(52, 52, 56))
            draw.ellipse((x - 4, y - 128, x + 24, y - 112), fill=(172, 168, 166, 142))
            for wy in (-36, -18):
                for wx in (-26, -12, 8, 20):
                    draw.rectangle((x + wx, y + wy, x + wx + 7, y + wy + 10), fill=(255, 196, 72))
        return

    # 6. MODERN AGE (bright steel-and-glass condos, balcony apartments & gleaming sapphire skyscrapers!)
    if raw == "Modern Age":
        if level == 1:
            _draw_iso_box(draw, x, y + 2, 26, 15, 24, (226, 232, 238), (174, 186, 198), (112, 132, 152))
            draw.rectangle((x - 18, y - 14, x - 4, y - 3), fill=(122, 212, 248))
        elif level == 2:
            _draw_iso_box(draw, x, y + 4, 32, 19, 44, (206, 222, 236), (138, 166, 192), (96, 118, 142))
            for wy in (-32, -18, -4):
                draw.line((x - 28, y + wy, x - 2, y + wy + 13), fill=(242, 248, 255), width=3)
                draw.line((x + 2, y + wy + 13, x + 28, y + wy), fill=(154, 224, 252), width=3)
        elif level == 3:
            _draw_iso_box(draw, x - 8, y + 4, 30, 17, 68, wl, wr, rhi)
            _draw_iso_box(draw, x + 16, y + 8, 20, 12, 46, (214, 228, 240), (142, 168, 192), (98, 122, 146), shadow=False)
            for wy in (-54, -40, -26, -12):
                for wx in (-28, -16, 4):
                    draw.rectangle((x + wx, y + wy, x + wx + 7, y + wy + 8), fill=win)
        else:
            # Gleaming glass skyscraper with rooftop helipad & beacon spire
            _draw_iso_box(draw, x, y + 6, 34, 20, 100, (166, 212, 242), (88, 134, 178), (112, 168, 214))
            for wy in (-84, -68, -52, -36, -20, -4):
                draw.line((x - 30, y + wy, x - 2, y + wy + 14), fill=(214, 246, 255), width=4)
                draw.line((x + 2, y + wy + 14, x + 30, y + wy), fill=(138, 214, 248), width=3)
            draw.ellipse((x - 14, y - 102, x + 14, y - 86), fill=(72, 86, 104), outline=(246, 226, 98), width=2)
            draw.line((x, y - 126, x, y - 96), fill=(224, 236, 248), width=3)
            draw.ellipse((x - 4, y - 130, x + 4, y - 122), fill=(255, 68, 72))
        return

    # 7. CYBER AGE (dark neon-lit pods, magenta/cyan holo-apartments, data monoliths & electric spires!)
    if raw == "Cyber Age":
        if level == 1:
            _draw_iso_box(draw, x, y + 2, 26, 15, 28, wl, wr, rl, outline=(244, 82, 228, 235))
            draw.line((x - 20, y - 14, x - 4, y - 6), fill=(72, 246, 255), width=4)
        elif level == 2:
            _draw_iso_box(draw, x, y + 4, 32, 19, 48, wl, wr, (92, 42, 138), outline=(76, 244, 255, 235))
            for wy in (-34, -20, -6):
                draw.line((x - 26, y + wy, x - 4, y + wy + 11), fill=(246, 86, 232) if wy == -20 else (72, 246, 255), width=3)
        elif level == 3:
            _draw_iso_box(draw, x, y + 6, 36, 21, 70, (48, 42, 88), (28, 24, 58), (186, 52, 218), outline=(72, 246, 255, 245))
            for vx in (-22, -10, 10, 22):
                draw.line((x + vx, y - 58, x + vx, y - 4), fill=(72, 246, 255) if vx < 0 else (246, 86, 232), width=3)
            draw.rectangle((x - 20, y - 82, x + 20, y - 68), fill=(244, 72, 224, 175), outline=(255, 224, 255), width=2)
        else:
            _draw_iso_box(draw, x, y + 6, 34, 20, 96, (44, 36, 84), (24, 20, 52), (214, 62, 232), outline=(244, 92, 232, 255))
            draw.ellipse((x - 42, y - 84, x + 42, y - 60), outline=(72, 246, 255), width=4)
            draw.ellipse((x - 32, y - 56, x + 32, y - 38), outline=(246, 86, 232), width=3)
            draw.polygon([(x, y - 130), (x - 11, y - 92), (x + 11, y - 92)], fill=(72, 246, 255), outline=(244, 86, 232), width=2)
        return

    # 8. SOLARPUNK AGE (white curved eco-cottages w/ green turf roofs, vertical forest towers & golden solar petals!)
    if raw == "Solarpunk Age":
        if level == 1:
            draw.ellipse((x - 28, y - 6, x + 36, y + 18), fill=(18, 48, 32, 68))
            draw.pieslice((x - 28, y - 30, x + 28, y + 16), 180, 360, fill=(244, 248, 240), outline=(46, 134, 86), width=2)
            draw.pieslice((x - 28, y - 30, x + 28, y + 4), 195, 345, fill=(58, 178, 96))
            draw.ellipse((x - 10, y - 10, x + 10, y + 8), fill=(122, 242, 228))
        elif level == 2:
            _draw_iso_box(draw, x, y + 4, 34, 19, 32, (244, 248, 240), (194, 214, 198), (58, 178, 96), outline=(42, 118, 76, 210))
            draw.ellipse((x - 24, y - 40, x + 24, y - 18), fill=(68, 194, 106), outline=(34, 112, 62), width=2)
            draw.rectangle((x - 12, y - 36, x + 12, y - 24), fill=(250, 206, 68), outline=(146, 112, 24), width=1)
        elif level == 3:
            # White-and-emerald vertical forest tower!
            _draw_iso_box(draw, x, y + 6, 36, 21, 58, (244, 248, 240), (196, 216, 200), (62, 184, 102), outline=(38, 112, 68, 210))
            for wy in (-44, -26, -8):
                draw.line((x - 32, y + wy, x, y + wy + 16, x + 32, y + wy), fill=(52, 176, 94), width=7)
            draw.ellipse((x - 20, y - 74, x + 20, y - 48), fill=(72, 198, 108), outline=(32, 106, 58), width=2)
        else:
            # Gleaming golden solar-petal eco arcology spire!
            _draw_iso_box(draw, x, y + 6, 34, 20, 80, (246, 250, 242), (198, 218, 202), (62, 184, 102), outline=(38, 112, 68, 220))
            for wy in (-62, -40, -18):
                draw.line((x - 30, y + wy, x, y + wy + 15, x + 30, y + wy), fill=(56, 182, 98), width=6)
            # Crown of golden solar petals blooming at top
            for ang in range(0, 360, 60):
                rad = math.radians(ang)
                px_s, py_s = x + math.cos(rad) * 28, y - 82 + math.sin(rad) * 14
                draw.ellipse((px_s - 12, py_s - 7, px_s + 12, py_s + 7), fill=(252, 212, 72), outline=(146, 108, 22), width=2)
            draw.ellipse((x - 10, y - 92, x + 10, y - 72), fill=(118, 242, 226), outline=(255, 250, 228), width=2)
        return

    # 9. SPACE AGE (pressurized lunar-prep hab pods, biodomes & luminous chrome orbital spires!)
    if raw == "Space Age":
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

    # 10. MEDIEVAL AGE (half-timber wattle cottages, steep terracotta townhouses, fortified keeps & castle towers!)
    if level == 1:
        _draw_iso_box(draw, x, y + 2, 26, 15, 22, wl, wr, rl)
        _draw_pitched_roof(draw, x, y + 2, 26, 15, 22, 20, rl, rr)
        draw.line((x - 24, y - 10, x, y + 2), fill=(92, 62, 36), width=3)
        draw.rectangle((x - 15, y - 12, x - 7, y - 4), fill=win)
    elif level == 2:
        _draw_iso_box(draw, x, y + 4, 34, 20, 30, wl, wr, rl)
        _draw_pitched_roof(draw, x, y + 4, 34, 20, 30, 25, rl, rr)
        draw.rectangle((x + 12, y - 48, x + 20, y - 28), fill=(116, 86, 68), outline=(42, 30, 22))
        draw.rectangle((x - 22, y - 16, x - 12, y - 6), fill=win)
        draw.rectangle((x - 9, y - 9, x - 1, y + 1), fill=win)
    elif level == 3:
        _draw_iso_box(draw, x - 10, y + 4, 34, 20, 42, wl, wr, rhi)
        _draw_pitched_roof(draw, x - 10, y + 4, 34, 20, 42, 24, rl, rr)
        _draw_iso_box(draw, x + 18, y + 8, 22, 14, 32, wl, wr, rl)
        _draw_pitched_roof(draw, x + 18, y + 8, 22, 14, 32, 18, rl, rr)
        for wx, wy in ((-28, -26), (-16, -20), (-28, -10), (-16, -4), (10, -14)):
            draw.rectangle((x + wx, y + wy, x + wx + 7, y + wy + 8), fill=win)
    else:
        _draw_iso_box(draw, x, y + 6, 38, 22, 34, (192, 186, 174), (144, 138, 128), (168, 162, 152))
        _draw_iso_box(draw, x, y - 2, 24, 14, 74, (202, 196, 184), (152, 146, 136), (178, 172, 160))
        _draw_pitched_roof(draw, x, y - 2, 26, 15, 74, 30, (168, 52, 46), (118, 34, 30))
        for wy in (-62, -46, -30, -14):
            draw.rectangle((x - 14, y + wy, x - 6, y + wy + 9), fill=win)
            draw.rectangle((x + 6, y + wy, x + 14, y + wy + 9), fill=win)
        draw.line((x, y - 122, x, y - 100), fill=(255, 228, 128), width=3)
        draw.polygon([(x, y - 122), (x + 22, y - 115), (x, y - 108)], fill=(238, 68, 62))


def _tint_pal_variant(pal: dict[str, Any], variant: int) -> dict[str, Any]:
    """Applies a subtle organic architectural hue/warmth shift across citizen plots so neighborhoods feel handcrafted."""
    v = int(variant) % 3
    if v == 0:
        return pal
    out = dict(pal)
    shift = (12, 6, -8) if v == 1 else (-10, 4, 12)
    for k in ("wall_l", "wall_r", "roof_l", "roof_r"):
        if k in out and isinstance(out[k], tuple) and len(out[k]) == 3:
            c = out[k]
            out[k] = (
                int(_clamp(c[0] + shift[0], 0, 255)),
                int(_clamp(c[1] + shift[1], 0, 255)),
                int(_clamp(c[2] + shift[2], 0, 255)),
            )
    return out


def _make_building_sprite(
    level: int,
    status: str,
    pal: dict[str, Any],
    era: str,
    is_frosted: bool = False,
    variant: int = 0,
    house_type: str = "",
) -> Image.Image:
    """Renders a 2x supersampled, anti-aliased RGBA building sprite (`440x480` -> `220x240` LANCZOS)."""
    v_pal = _tint_pal_variant(pal, variant)
    hi = Image.new("RGBA", (SPRITE_W * 2, SPRITE_H * 2), (0, 0, 0, 0))
    sd = _ScaledDraw(ImageDraw.Draw(hi, "RGBA"), 2.0)
    _draw_building_body(sd, SPRITE_AX, SPRITE_AY, level, status, v_pal, era, house_type=house_type)
    if is_frosted:
        _draw_roof_frost(sd, SPRITE_AX, SPRITE_AY, level, status, era, house_type=house_type)
    return hi.resize((SPRITE_W, SPRITE_H), Image.Resampling.LANCZOS)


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
        # Landscaped walled town square with soft cast shadow, inset flagstone apron, corner hedge planters & central fountain!
        draw.rounded_rectangle((x - 90, y - 56, x + 94, y + 66), radius=16, fill=(14, 18, 14, 62))
        draw.rounded_rectangle((x - 88, y - 60, x + 88, y + 60), radius=14, fill=pal["road_edge"], outline=pal["accent"], width=3)
        draw.rounded_rectangle((x - 78, y - 50, x + 78, y + 50), radius=10, fill=pal["plaza_b"])
        draw.rounded_rectangle((x - 66, y - 38, x + 66, y + 38), radius=8, fill=pal["plaza_a"], outline=(*pal["accent"], 120), width=2)
        # 4 corner manicured emerald hedge planters with tiny golden blossoms
        for hx, hy in ((-68, -42), (68, -42), (-68, 42), (68, 42)):
            draw.ellipse((x + hx - 11, y + hy - 9, x + hx + 11, y + hy + 9), fill=(44, 114, 56), outline=(24, 56, 30), width=2)
            draw.ellipse((x + hx - 6, y + hy - 5, x + hx + 5, y + hy + 4), fill=(96, 188, 92))
            draw.ellipse((x + hx - 2, y + hy - 2, x + hx + 2, y + hy + 2), fill=pal["accent"])
        # Twin architectural pavilions with pitched roofs / glowing windows + miniature central fountain
        _draw_iso_box(draw, x - 38, y + 12, 24, 14, 34, pal["wall_l"], pal["wall_r"], pal["roof_hi"])
        _draw_pitched_roof(draw, x - 38, y + 12, 25, 15, 34, 16, pal["roof_l"], pal["roof_r"])
        _draw_lit_window(draw, x - 52, y - 10, x - 44, y - 1, pal["window"])
        _draw_iso_box(draw, x + 38, y + 12, 24, 14, 42, pal["wall_l"], pal["wall_r"], pal["roof_l"])
        _draw_pitched_roof(draw, x + 38, y + 12, 25, 15, 42, 18, pal["roof_l"], pal["roof_r"])
        _draw_lit_window(draw, x + 22, y - 16, x + 30, y - 7, pal["window"])
        _draw_lit_window(draw, x + 22, y - 3, x + 30, y + 5, pal["window"])
        # Sparkling central courtyard fountain basin & striped market stall awning
        draw.ellipse((x - 16, y + 14, x + 16, y + 36), fill=(214, 210, 198), outline=(72, 68, 58), width=2)
        draw.ellipse((x - 11, y + 18, x + 11, y + 32), fill=(68, 206, 238))
        draw.ellipse((x - 4, y + 21, x + 4, y + 27), fill=(236, 254, 255))
        draw.rounded_rectangle((x - 18, y - 34, x + 18, y - 18), radius=4, fill=(198, 54, 48), outline=(72, 24, 20), width=2)
        for sx_a in (-12, 0, 12):
            draw.rectangle((x + sx_a - 3, y - 33, x + sx_a + 3, y - 19), fill=(252, 244, 224))


def _draw_rocky_cave(
    draw: ImageDraw.ImageDraw,
    x: float,
    y: float,
    season_name: str = "Earth",
    is_preserved: bool = False,
    has_fire: bool = False,
    is_frosted: bool = False,
    raw_era: str = "Cave Era",
) -> None:
    """Draws the iconic Day 1 starter landmark (Earth rocky cave evolving into a living museum across eras)."""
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

    re_name = str(raw_era or "Cave Era").strip()
    is_ancient = re_name in ("Bronze Age", "Classical Age")
    is_heritage = re_name in ("Medieval Age", "Renaissance")
    is_museum = re_name in ("Industrial Age", "Modern Age")
    is_holo = re_name in ("Cyber Age", "Solarpunk Age", "Space Age")

    # Earth: Era-evolving ground terrace / paving apron beneath THE ORIGINAL CAVE!
    draw.ellipse((x - 144, y - 22, x + 164, y + 78), fill=(18, 22, 16, 86))
    if is_ancient:
        # Neat carved sandstone (Bronze) / marble (Classical) paved courtyard terrace & front steps
        pave_col = (232, 226, 212) if re_name == "Classical Age" else (196, 174, 134)
        pave_rim = (118, 106, 86) if re_name == "Classical Age" else (112, 86, 52)
        draw.ellipse((x - 144, y - 22, x + 144, y + 82), fill=pave_col, outline=pave_rim, width=4)
        draw.ellipse((x - 126, y - 12, x + 126, y + 70), outline=(*GOLD_HIGHLIGHT, 185), width=2)
        for st_y in (64, 72):
            draw.rectangle((x - 46, y + st_y, x + 46, y + st_y + 7), fill=pave_col, outline=pave_rim, width=2)
    elif is_heritage:
        # Cobblestone viewing plaza apron
        draw.ellipse((x - 148, y - 22, x + 148, y + 84), fill=(154, 148, 138), outline=(64, 58, 52), width=4)
        for cob_x in range(-108, 112, 24):
            draw.line((x + cob_x, y + 36, x + cob_x + 8, y + 72), fill=(108, 102, 94, 150), width=2)
        draw.line((x - 122, y + 54, x + 122, y + 54), fill=(108, 102, 94, 150), width=2)
    elif is_museum:
        # Sleek paved granite tourist plaza framing the glass Origin Museum
        draw.rounded_rectangle((x - 154, y - 16, x + 154, y + 88), radius=24, fill=(188, 194, 202), outline=(56, 64, 76), width=4)
        draw.rounded_rectangle((x - 140, y - 6, x + 140, y + 78), radius=18, fill=(214, 218, 224), outline=(126, 136, 148), width=2)
        for gx_p in range(-110, 115, 44):
            draw.line((x + gx_p, y + 30, x + gx_p, y + 76), fill=(158, 166, 176), width=2)
    elif is_holo:
        # High-tech glowing circular neon preservation pedestal deck
        ped_fill = (32, 54, 52) if re_name == "Solarpunk Age" else (24, 34, 58)
        neon_c = (98, 250, 212) if re_name == "Solarpunk Age" else (78, 242, 255)
        draw.ellipse((x - 150, y - 26, x + 150, y + 84), fill=ped_fill, outline=(14, 20, 32), width=5)
        draw.ellipse((x - 144, y - 22, x + 144, y + 78), outline=(*neon_c, 235), width=5)
        draw.ellipse((x - 130, y - 14, x + 130, y + 68), outline=(218, 254, 255, 190), width=2)
    else:
        # Cave Era bare packed dirt entrance apron
        draw.ellipse((x - 116, y - 8, x + 116, y + 68), fill=(134, 114, 82, 210), outline=(94, 78, 54, 140), width=3)

    # Rear architectural glass museum wall frame behind the cave rock (Industrial & Modern)
    if is_museum:
        draw.rounded_rectangle((x - 142, y - 134, x + 142, y + 52), radius=14, fill=(142, 202, 236, 62), outline=(44, 54, 68), width=5)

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

    # Foreground era-evolving monument & museum architecture around THE ORIGINAL CAVE!
    if is_ancient:
        # Bronze & Classical Ages: twin carved stone/marble pillars + warm torch braziers!
        pil_col = (244, 240, 232) if re_name == "Classical Age" else (206, 182, 142)
        pil_sh = (198, 192, 180) if re_name == "Classical Age" else (156, 132, 96)
        cap_col = GOLD_HIGHLIGHT if re_name == "Classical Age" else (188, 134, 62)
        for side_p in (-1.0, 1.0):
            px_p = x + side_p * 114.0
            # Pedestal plinth + fluted column shaft + ornate capital
            draw.rectangle((px_p - 15, y + 32, px_p + 15, y + 48), fill=pil_sh, outline=(46, 38, 30), width=2)
            draw.rectangle((px_p - 10, y - 54, px_p + 10, y + 32), fill=pil_col, outline=(46, 38, 30), width=2)
            draw.rectangle((px_p, y - 54, px_p + 9, y + 32), fill=pil_sh)
            draw.line((px_p - 4, y - 50, px_p - 4, y + 28), fill=(142, 132, 118), width=1)
            draw.rounded_rectangle((px_p - 16, y - 64, px_p + 16, y - 52), radius=4, fill=cap_col, outline=(46, 38, 30), width=2)
            # Warm bronze torch brazier flanking the cave steps
            bx_t = x + side_p * 82.0
            by_t = y + 36.0
            draw.polygon([(bx_t - 6, by_t), (bx_t + 6, by_t), (bx_t + 3, by_t - 18), (bx_t - 3, by_t - 18)], fill=(84, 58, 32), outline=(34, 24, 16), width=2)
            draw.chord((bx_t - 12, by_t - 28, bx_t + 12, by_t - 12), 0, 180, fill=(156, 108, 46), outline=(34, 24, 16), width=2)
            draw.polygon([(bx_t - 6, by_t - 22), (bx_t, by_t - 36), (bx_t + 6, by_t - 22)], fill=(255, 164, 38))
            draw.polygon([(bx_t - 3, by_t - 22), (bx_t, by_t - 31), (bx_t + 3, by_t - 22)], fill=(255, 236, 128))
        draw.rounded_rectangle((x - 40, y + 54, x + 40, y + 72), radius=5, fill=(44, 34, 22), outline=GOLD_HIGHLIGHT, width=3)
        draw.line((x - 26, y + 61, x + 26, y + 61), fill=GOLD_HIGHLIGHT, width=2)
        draw.line((x - 18, y + 66, x + 18, y + 66), fill=(248, 232, 168), width=2)
    elif is_heritage:
        # Medieval & Renaissance: wrought-iron heritage railings + royal crimson & gold banners on poles!
        for side_f in (-1.0, 1.0):
            for ox_f, oy_f, h_f in ((124.0, 26.0, 112.0), (84.0, 44.0, 96.0)):
                fx_p = x + side_f * ox_f
                fy_p = y + oy_f
                draw.line((fx_p, fy_p, fx_p, fy_p - h_f), fill=(52, 42, 34), width=4)
                draw.ellipse((fx_p - 4, fy_p - h_f - 6, fx_p + 4, fy_p - h_f + 2), fill=GOLD_HIGHLIGHT, outline=(42, 30, 16), width=1)
                banner_c = (176, 28, 42) if re_name == "Medieval Age" else (148, 24, 58)
                draw.polygon(
                    [(fx_p - 12, fy_p - h_f + 6), (fx_p + 12, fy_p - h_f + 6), (fx_p + 12, fy_p - h_f + 44), (fx_p, fy_p - h_f + 56), (fx_p - 12, fy_p - h_f + 44)],
                    fill=banner_c, outline=GOLD_HIGHLIGHT, width=2,
                )
                draw.ellipse((fx_p - 4, fy_p - h_f + 22, fx_p + 4, fy_p - h_f + 30), fill=GOLD_HIGHLIGHT)
        # Semicircular wrought-iron heritage fence railings with vertical pickets
        draw.arc((x - 134, y - 16, x + 134, y + 76), 12, 168, fill=(32, 36, 42), width=4)
        draw.arc((x - 134, y - 2, x + 134, y + 90), 12, 168, fill=(32, 36, 42), width=3)
        for ang_d in range(16, 168, 14):
            rad = math.radians(ang_d)
            px = x + 134 * math.cos(rad)
            py = y + 30 + 46 * math.sin(rad)
            draw.line((px, py, px, py + 14), fill=(38, 42, 48), width=2)
            draw.ellipse((px - 2.5, py - 3, px + 2.5, py + 2), fill=GOLD_HIGHLIGHT)
        draw.rounded_rectangle((x - 42, y + 54, x + 42, y + 74), radius=6, fill=(44, 24, 24), outline=GOLD_HIGHLIGHT, width=3)
        draw.line((x - 28, y + 62, x + 28, y + 62), fill=GOLD_HIGHLIGHT, width=2)
        draw.line((x - 18, y + 67, x + 18, y + 67), fill=(248, 232, 168), width=2)
    elif is_museum:
        # Industrial & Modern Ages: sleek glass museum enclosure + warm spotlights + ORIGIN MUSEUM plaque!
        # Soft conical warm museum spotlight beams aimed down at the rocky cave archway
        for sx_l in (-72, 0, 72):
            draw.polygon(
                [(x + sx_l - 6, y - 126), (x + sx_l + 6, y - 126), (x + sx_l * 0.55 + 34, y + 36), (x + sx_l * 0.55 - 34, y + 36)],
                fill=(255, 234, 164, 34),
            )
            draw.rounded_rectangle((x + sx_l - 8, y - 132, x + sx_l + 8, y - 124), radius=2, fill=(34, 40, 48))
            draw.ellipse((x + sx_l - 5, y - 126, x + sx_l + 5, y - 120), fill=(255, 244, 188, 235))
        # Translucent front glass showcase wall with crisp diagonal specular gleam bands
        draw.rounded_rectangle((x - 142, y - 134, x + 142, y + 52), radius=14, fill=(176, 224, 250, 38), outline=(44, 54, 68), width=5)
        draw.polygon([(x - 120, y - 130), (x - 92, y - 130), (x - 136, y + 20), (x - 136, y - 18)], fill=(255, 255, 255, 58))
        draw.polygon([(x + 64, y - 130), (x + 86, y - 130), (x + 22, y + 48), (x + 2, y + 48)], fill=(255, 255, 255, 42))
        # Dark steel architectural mullions & roof beam
        mull_c = (48, 56, 68) if re_name == "Modern Age" else (62, 54, 48)
        for mx_f in (-142, -72, 72, 142):
            draw.line((x + mx_f, y - 132, x + mx_f, y + 52), fill=mull_c, width=4)
        draw.rectangle((x - 148, y - 140, x + 148, y - 128), fill=mull_c, outline=(24, 28, 34), width=2)
        draw.rectangle((x - 144, y + 46, x + 144, y + 56), fill=(72, 80, 92), outline=(28, 32, 38), width=2)
        # Crisp architectural `ORIGIN MUSEUM` plaque at front center pedestal
        draw.rounded_rectangle((x - 62, y + 54, x + 62, y + 78), radius=6, fill=(22, 28, 38), outline=GOLD_HIGHLIGHT, width=3)
        plaque_font = _load_font(12)
        draw.text((x, y + 66), "ORIGIN MUSEUM", fill=(255, 240, 182), font=plaque_font, anchor="mm")
    elif is_holo:
        # Cyber / Solarpunk / Space Ages: glowing translucent cyan holographic preservation dome + emitter nodes!
        neon_c = (98, 250, 212) if re_name == "Solarpunk Age" else (78, 242, 255)
        dome_box = (x - 142, y - 152, x + 142, y + 86)
        draw.pieslice(dome_box, 180, 360, fill=(*neon_c, 42), outline=(*neon_c, 225), width=4)
        # Translucent holographic latitude & meridian scan rings
        draw.ellipse((x - 140, y - 48, x + 140, y + 4), outline=(*neon_c, 128), width=2)
        draw.ellipse((x - 118, y - 92, x + 118, y - 50), outline=(*neon_c, 118), width=2)
        draw.arc((x - 76, y - 150, x + 76, y + 84), 185, 355, fill=(218, 254, 255, 118), width=2)
        # Glossy curved specular highlight on upper-left dome surface
        draw.arc((x - 128, y - 138, x + 128, y + 72), 205, 255, fill=(238, 255, 255, 195), width=5)
        # 6 glowing hologram emitter pylons around the neon pedestal rim
        for ang_e in (18, 54, 90, 126, 162):
            rad = math.radians(ang_e)
            ex = x + 140 * math.cos(rad)
            ey = y + 28 + 48 * math.sin(rad)
            draw.rounded_rectangle((ex - 5, ey - 8, ex + 5, ey + 4), radius=2, fill=(32, 44, 64), outline=neon_c, width=2)
            draw.ellipse((ex - 3, ey - 10, ex + 3, ey - 4), fill=(228, 255, 255))
        draw.rounded_rectangle((x - 54, y + 58, x + 54, y + 78), radius=6, fill=(16, 28, 44), outline=neon_c, width=3)
        plaque_font = _load_font(11)
        draw.text((x, y + 68), "HOLO ARCHIVE", fill=(218, 254, 255), font=plaque_font, anchor="mm")
    elif is_preserved:
        # Fallback preserved gold stanchions & bronze plaque (Day 7 Cave Era transition)
        draw.arc((x - 128, y - 18, x + 128, y + 76), 0, 180, fill=(*GOLD_HIGHLIGHT, 230), width=4)
        for ang_d in (18, 52, 90, 128, 162):
            rad = math.radians(ang_d)
            px = x + 128 * math.cos(rad)
            py = y + 29 + 47 * math.sin(rad)
            draw.rectangle((px - 3, py - 14, px + 3, py + 2), fill=(116, 86, 42), outline=(42, 30, 18), width=1)
            draw.ellipse((px - 4, py - 18, px + 4, py - 10), fill=GOLD_HIGHLIGHT, outline=(62, 44, 16), width=1)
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
    house_type: str = "",
) -> None:
    """Adds crisp pale frosted snow highlights on building roofs during Ice Age / Frostpunk episodes."""
    if str(house_type or "").strip().lower() == "stone_burrow":
        draw.pieslice((x - 28, y - 27, x + 28, y + 6), 196, 344, fill=(244, 251, 255, 218))
        return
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
    disaster_name_override: str | None = None,
    out_masks: dict[str, np.ndarray] | None = None,
    lighting_mood: str = "",
) -> Image.Image:
    """Pre-bakes the 2400x2400 progressive 10-era & multi-planet biome world canvas."""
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

    if disaster_name_override is not None:
        dis_today = str(disaster_name_override)
    else:
        last_dis = (state.get("disasters") or [{}])[-1] if state.get("disasters") else {}
        dis_today = str(last_dis.get("name") or "") if int(last_dis.get("day", -1)) == day else ""

    if is_ice_age_active is None:
        ice_active = _is_ice_age_active(day, season_name, is_ice_warning=(day == 6 and season_name == "Earth"), disaster_name=dis_today)
    else:
        ice_active = bool(is_ice_age_active)

    # Determine Cave Era snow -> fire-melt green patch -> spring thaw -> Ice Age full white snow mode!
    snow_mode = "none"
    if season_name == "Frostpunk Ice Age":
        snow_mode = "ice_age"
    elif season_name == "Earth":
        if ice_active:
            snow_mode = "ice_age"
        elif day == 1:
            snow_mode = "day1_snow"
        elif day == 2:
            snow_mode = "day2_melt"
        elif day == 3:
            snow_mode = "day3_thaw"

    is_volcano_day = (season_name == "Earth") and (day in (20, 21) or "volcan" in dis_today.lower() or "ash" in dis_today.lower())
    rprof = _river_profile(day=day, raw_era=era, season_name=season_name, disaster_name=dis_today, is_ice_active=ice_active)

    pal = _resolve_world_palette(era, season_name, era_index)
    world = _build_terrain_base(
        pal,
        seed=42 + season * 31,
        day=day,
        raw_era=era,
        season_name=season_name,
        snow_mode=snow_mode,
        disaster_name=dis_today,
        is_ice_active=ice_active,
    )
    draw = ImageDraw.Draw(world, "RGBA")

    land_mask = _get_archipelago_land_mask(day=day) if (season_name == "Earth" and _has_ocean_archipelago_backdrops()) else None
    is_snow_arch = bool(ice_active or snow_mode in ("day1_snow", "day2_melt", "ice_age"))
    if land_mask is not None:
        _draw_expansion_islands_and_bridges(
            draw,
            day=day,
            raw_era=era,
            is_snowy=is_snow_arch,
        )
    _draw_biome_environment(draw, season_name, era_index, pal, has_huts)
    if land_mask is None:
        if season_name == "Earth":
            _draw_ocean_archipelago_frame(
                draw,
                day=day,
                raw_era=era,
                pal=pal,
                is_snowy=is_snow_arch,
                is_flood=bool(rprof["is_flood"]),
                has_huts=has_huts,
                meander=float(rprof["meander"]),
            )
        _draw_scenic_north_horizon(
            draw,
            day=day,
            raw_era=era,
            season_name=season_name,
            pal=pal,
            is_snowy=is_snow_arch,
            is_volcano=is_volcano_day,
        )

    # Soft ground snowdrift highlights during Day 1 snow or full white Ice Age (strictly inside island land!).
    if snow_mode in ("day1_snow", "ice_age"):
        frng = random.Random(607 + season * 29 + day)
        for _ in range(95):
            fx = frng.uniform(305 if season_name == "Earth" else 70, WORLD_SIZE - (305 if season_name == "Earth" else 70))
            fy = frng.uniform(310, 2045 if season_name == "Earth" else (WORLD_SIZE - 70))
            if land_mask is not None and not _is_on_archipelago_land(land_mask, fx, fy):
                continue
            if abs(fy - river_center_y(fx)) < 98:
                continue
            rx_s = frng.uniform(32.0, 98.0)
            ry_s = rx_s * frng.uniform(0.36, 0.58)
            draw.ellipse((fx - rx_s, fy - ry_s, fx + rx_s, fy + ry_s), fill=(246, 251, 255, frng.randint(52, 98)))

    # Standing Great Flood tide pools spilling gently along the lower island shore on Days 13-14!
    if rprof["is_flood"] and season_name == "Earth":
        flood_pools = (
            [(940, 1595, 115, 38), (1185, 1615, 130, 42), (1440, 1590, 115, 38), (1055, 1525, 92, 32), (1345, 1520, 96, 32)]
            if land_mask is not None
            else [
                (720, 1740, 175, 68), (1010, 1765, 165, 64), (1395, 1735, 185, 70),
                (1680, 1705, 170, 66), (860, 1615, 135, 48), (1535, 1595, 145, 52),
                (1190, 1645, 160, 56), (620, 1580, 120, 46), (1790, 1550, 125, 48),
            ]
        )
        pool_a = 152 if day == 14 else 104
        for px_f, py_f, rx_f, ry_f in flood_pools:
            draw.ellipse((px_f - rx_f, py_f - ry_f, px_f + rx_f, py_f + ry_f), fill=(36, 138, 158, pool_a), outline=(222, 248, 252, min(220, pool_a + 42)), width=3)
            draw.ellipse((px_f - rx_f * 0.55, py_f - ry_f * 0.45, px_f + rx_f * 0.55, py_f + ry_f * 0.45), fill=(86, 182, 198, int(pool_a * 0.65)))
        sb_y = 1565 if land_mask is not None else 1690
        for sx_sb in range(960, 1440, 28):
            if abs(sx_sb - PLAZA_X) < 58:
                continue
            draw.rounded_rectangle((sx_sb - 11, sb_y, sx_sb + 11, sb_y + 16), radius=5, fill=(198, 172, 122), outline=(92, 74, 46), width=2)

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
        _draw_roads_and_plaza(draw, pal, c_era, raw_era=era, clip_to_island=(land_mask is not None))
        # Legacy straight vertical river bridge only when not using painted Ocean Archipelago backdrop
        if land_mask is None and season_name in ("Earth", "Frostpunk Ice Age"):
            _draw_river_bridge(draw, float(PLAZA_X), river_center_y(PLAZA_X, meander=rprof["meander"]), pal, era)
        land_citizens = (
            [c for c in baked_citizens if _is_on_archipelago_land(land_mask, float(c["x"]), float(c["y"]))]
            if land_mask is not None
            else baked_citizens
        )
        _draw_local_road_connectors(draw, land_citizens, pal, season_name)
        if season_name == "Earth":
            if land_mask is not None:
                _draw_archipelago_harbor_dock(draw, era, pal, is_snowy=is_snow_arch, is_flooded=bool(rprof["is_flood"]))
            else:
                _draw_era_docks(draw, era, pal, is_flooded=rprof["is_flood"], meander=rprof["meander"])
        if has_walls and season_name == "Earth":
            wr = 405.0 if land_mask is not None else 490.0
            wall_outer = (52, 42, 92) if era == "Cyber Age" else ((52, 134, 88) if era == "Solarpunk Age" else ((48, 76, 108) if era == "Space Age" else (96, 84, 68)))
            wall_inner = (236, 78, 224) if era == "Cyber Age" else ((238, 246, 232) if era == "Solarpunk Age" else ((146, 184, 214) if era == "Space Age" else (198, 178, 142)))
            for start_a, end_a in ((14, 76), (104, 166), (194, 256), (284, 346)):
                pts = [
                    (PLAZA_X + wr * math.cos(math.radians(a)), PLAZA_Y + wr * math.sin(math.radians(a)))
                    for a in range(start_a, end_a + 1, 6)
                ]
                draw.line(pts, fill=wall_outer, width=20 if land_mask is not None else 22)
                draw.line(pts, fill=wall_inner, width=12 if land_mask is not None else 14)
                draw.line(pts, fill=pal["accent"], width=4)
                for gx, gy in (pts[0], pts[-1]):
                    draw.ellipse((gx - 16, gy - 16, gx + 16, gy + 16), fill=wall_inner, outline=wall_outer, width=3)
                    draw.ellipse((gx - 7, gy - 7, gx + 7, gy + 7), fill=pal["accent"])
        if has_aqueduct and season_name == "Earth":
            aq_y = 795 if land_mask is not None else 485
            aq_x0, aq_x1 = (840, 1560) if land_mask is not None else (140, WORLD_SIZE - 140)
            draw.rectangle((aq_x0, aq_y + 18, aq_x1, aq_y + 36), fill=(22, 26, 20, 62))
            aq_stone = (72, 62, 118) if era == "Cyber Age" else ((238, 246, 234) if era == "Solarpunk Age" else (232, 226, 212))
            draw.rectangle((aq_x0, aq_y - 38, aq_x1, aq_y + 16), fill=aq_stone, outline=(104, 98, 86), width=3)
            for ax in range(aq_x0 + 32, aq_x1 - 24, 68):
                draw.pieslice((ax - 22, aq_y - 22, ax + 22, aq_y + 22), 180, 360, fill=(64, 72, 68))
                draw.rectangle((ax - 22, aq_y - 1, ax + 22, aq_y + 16), fill=(64, 72, 68))
            draw.rectangle((aq_x0, aq_y - 44, aq_x1, aq_y - 32), fill=(244, 240, 228), outline=(112, 106, 94), width=2)
            draw.rectangle((aq_x0 + 4, aq_y - 41, aq_x1 - 4, aq_y - 35), fill=(72, 246, 255) if era in ("Cyber Age", "Space Age") else (58, 188, 216))
            if land_mask is not None:
                # Grounded stone abutment towers capping both ends of the island aqueduct
                for abx in (aq_x0, aq_x1):
                    draw.rounded_rectangle((abx - 14, aq_y - 48, abx + 14, aq_y + 22), radius=4, fill=aq_stone, outline=(46, 42, 36), width=3)

        # Progressive Weeks 4-10 signature horizontal infrastructure & era landmarks (clipped cleanly onto island!).
        if season_name == "Earth":
            if day >= 37:
                ry_t = 1545 if land_mask is not None else 1668
                rx_0, rx_1 = (710, 1690) if land_mask is not None else (80, WORLD_SIZE - 80)
                rail_bed = (48, 36, 86) if era == "Cyber Age" else ((214, 234, 212) if era == "Solarpunk Age" else (96, 88, 78))
                rail_c = (72, 246, 255) if era in ("Cyber Age", "Space Age") else ((62, 178, 106) if era == "Solarpunk Age" else (188, 194, 202))
                draw.rounded_rectangle((rx_0, ry_t - 12, rx_1, ry_t + 12), radius=6, fill=rail_bed, outline=(42, 38, 36), width=2)
                for tx_r in range(rx_0 + 16, rx_1 - 12, 22):
                    draw.rectangle((tx_r - 2, ry_t - 10, tx_r + 2, ry_t + 10), fill=(68, 52, 38))
                draw.line((rx_0 + 4, ry_t - 6, rx_1 - 4, ry_t - 6), fill=rail_c, width=3)
                draw.line((rx_0 + 4, ry_t + 6, rx_1 - 4, ry_t + 6), fill=rail_c, width=3)
                if land_mask is not None:
                    # Neat miniature railhead station buffers capping both island track ends
                    for rbx in (rx_0, rx_1):
                        draw.rounded_rectangle((rbx - 10, ry_t - 16, rbx + 10, ry_t + 16), radius=4, fill=(76, 70, 64), outline=(30, 27, 24), width=2)
                tr_x = (rx_0 + 110) + ((day * 173) % max(120, (rx_1 - rx_0) - 220))
                tr_col = (244, 82, 228) if era == "Cyber Age" else ((246, 250, 242) if era in ("Solarpunk Age", "Space Age", "Modern Age") else (168, 48, 42))
                draw.rounded_rectangle((tr_x - 62, ry_t - 18, tr_x + 62, ry_t + 6), radius=6, fill=tr_col, outline=(24, 24, 28), width=2)
                draw.rectangle((tr_x - 48, ry_t - 14, tr_x + 48, ry_t - 5), fill=(138, 236, 255) if era in ("Modern Age", "Cyber Age", "Solarpunk Age", "Space Age") else (255, 216, 98))
            if day >= 52 and era in ("Cyber Age", "Space Age"):
                arch_c = (244, 82, 228) if era == "Cyber Age" else (86, 238, 255)
                draw.arc((PLAZA_X - 115, PLAZA_Y + 145, PLAZA_X + 115, PLAZA_Y + 295), 180, 360, fill=arch_c, width=10)
                draw.arc((PLAZA_X - 108, PLAZA_Y + 152, PLAZA_X + 108, PLAZA_Y + 288), 180, 360, fill=(255, 244, 255), width=3)
            if day >= 58 and era in ("Solarpunk Age", "Space Age"):
                wt_spots = ((790, 1585), (900, 1570), (1500, 1570), (1610, 1585)) if land_mask is not None else ((695, 1790), (835, 1780), (1565, 1755), (1705, 1745))
                for wx_t, wy_t in wt_spots:
                    draw.line((wx_t, wy_t, wx_t, wy_t - 76), fill=(242, 248, 244), width=6)
                    for k_b in range(3):
                        ang_b = math.radians(k_b * 120 + day * 25)
                        draw.line((wx_t, wy_t - 76, wx_t + math.cos(ang_b) * 34, wy_t - 76 + math.sin(ang_b) * 34), fill=(252, 254, 252), width=4)
                    draw.ellipse((wx_t - 5, wy_t - 81, wx_t + 5, wy_t - 71), fill=(250, 212, 72))
    else:
        # Days 1-3: pristine wild starter island (snow-blanketed Day 1 -> campfire melt Day 2 -> thaw Day 3!).
        if season_name == "Earth":
            if land_mask is not None:
                _draw_archipelago_harbor_dock(draw, era, pal, is_snowy=is_snow_arch, is_flooded=bool(rprof["is_flood"]))
            else:
                clr_fill = (206, 222, 238, 128) if snow_mode == "day1_snow" else (138, 122, 84, 112)
                draw.ellipse((CAVE_X - 185, CAVE_Y - 10, CAVE_X + 185, PLAZA_Y + 115), fill=clr_fill)
                _draw_era_docks(draw, era, pal, is_flooded=rprof["is_flood"], meander=rprof["meander"])
        if has_fire:
            _draw_bare_campfire_ring(draw, PLAZA_X, PLAZA_Y)

    avoid: list[tuple[float, float, float]] = [
        (PLAZA_X, PLAZA_Y, 275.0 if has_huts else 195.0),
        (CAVE_X, CAVE_Y, 205.0),
        (PLAZA_X, PLAZA_Y - 400.0, 115.0),
    ]
    if has_colosseum and season_name == "Earth":
        avoid.append((1585.0, 1345.0, 165.0))
    season_len_b = int(state.get("season_length") or (70 if season == 1 else (35 if season == 2 else 49)))
    if day >= season_len_b - 6:
        avoid.append((PLAZA_X + 265.0, PLAZA_Y - 95.0, 118.0))
    if has_huts:
        for c in baked_citizens[:420]:
            avoid.append((float(c["x"]), float(c["y"]), 88.0))
    for m in monuments:
        rmx, rmy = _resolve_monument_pos(m)
        avoid.append((rmx, rmy, 108.0))
    for d in districts:
        avoid.append((float(d["x"]), float(d["y"]), 155.0))
    has_dog_baked = ("dog_tamed" in unlocked) or (day >= 3) or (era_index >= 1)
    for w_act in _build_wildlife_actors(day, season_name, has_dog_tamed=has_dog_baked, districts=districts):
        w_sp = str(w_act.get("species") or "")
        w_rad = 86.0 if w_sp == "mammoth" else (68.0 if w_sp in ("deer", "ox") else 62.0)
        whx, why = float(w_act["hx"]), float(w_act["hy"])
        wtx, wty = float(w_act["tx"]), float(w_act["ty"])
        for k_s in range(5):
            f_s = k_s / 4.0
            avoid.append((whx + (wtx - whx) * f_s, why + (wty - why) * f_s, w_rad))

    custom_resources = [cr for cr in (state.get("custom_resources") or []) if isinstance(cr, dict) and "x" in cr and "y" in cr]
    for cr in custom_resources:
        avoid.append((float(cr["x"]), float(cr["y"]), 96.0))

    def _in_harbor_keepout(px_k: float, py_k: float) -> bool:
        return land_mask is not None and (940.0 <= px_k <= 1465.0 and 1690.0 <= py_k <= 2015.0)

    is_snow_pad = bool(ice_active or snow_mode in ("day1_snow", "ice_age"))
    if land_mask is not None:
        off_island_pts: list[tuple[float, float, float, float]] = []
        for d in districts:
            dx_d, dy_d = float(d["x"]), float(d["y"])
            if not _is_on_archipelago_land(land_mask, dx_d, dy_d):
                off_island_pts.append((dx_d, dy_d, 108.0, 74.0))
        for m in monuments:
            rmx, rmy = _resolve_monument_pos(m)
            if not _is_on_archipelago_land(land_mask, rmx, rmy):
                off_island_pts.append((rmx, rmy, 82.0, 58.0))
        for cr in custom_resources:
            crx, cry = float(cr["x"]), float(cr["y"])
            if not _is_on_archipelago_land(land_mask, crx, cry):
                off_island_pts.append((crx, cry, 68.0, 48.0))
        if has_huts:
            for c in (state.get("citizens") or {}).values():
                cx_p, cy_p = float(c["x"]), float(c["y"])
                if math.hypot(cx_p - CAVE_X, cy_p - CAVE_Y) < 180.0 or _in_harbor_keepout(cx_p, cy_p):
                    continue
                if not _is_on_archipelago_land(land_mask, cx_p, cy_p):
                    off_island_pts.append((cx_p, cy_p, 64.0, 46.0))
        cluster_bridges: list[tuple[float, float, float, float]] = []
        upd_land, upd_water = _build_and_draw_clustered_mini_islands(
            draw,
            off_island_pts,
            base_land_mask=land_mask,
            base_water_mask=_get_archipelago_water_mask(day=day),
            day=day,
            raw_era=era,
            is_snowy=is_snow_pad,
            out_bridges=cluster_bridges,
        )
        land_mask = upd_land
        if out_masks is not None:
            out_masks["land"] = upd_land
            if upd_water is not None:
                out_masks["water"] = upd_water
            s_dist, b_mask = _build_unified_shore_distance_480(
                day=day,
                off_island_pts=off_island_pts,
                cluster_bridges=cluster_bridges,
            )
            out_masks["shore_dist"] = s_dist
            out_masks["bridge_mask"] = b_mask

    for d in districts:
        _draw_district(draw, d, pal, c_era)

    if has_huts:
        for c in baked_citizens:
            cx_p, cy_p = float(c["x"]), float(c["y"])
            if math.hypot(cx_p - CAVE_X, cy_p - CAVE_Y) < 180.0 or _in_harbor_keepout(cx_p, cy_p):
                continue
            _draw_plot_pad(draw, cx_p, cy_p, int(c.get("building_level", 1)), era, on_archipelago=(land_mask is not None), house_type=str(c.get("house_type") or ""))

    rng = random.Random(2026 + season * 17)
    render_queue: list[tuple[float, str, Any]] = []
    tree_count = 440 if season_name not in ("Ocean World", "Sky Islands", "Moon Base") else 140
    min_tree_y = 330.0 if season_name in ("Earth", "Frostpunk Ice Age") else 70.0
    max_tree_y = 2290.0 if land_mask is not None else (2045.0 if season_name == "Earth" else (WORLD_SIZE - 70.0))
    min_tree_x = 240.0 if season_name == "Earth" else 70.0
    placed_tree_count = 0
    for i in range(tree_count):
        tx = rng.uniform(min_tree_x, WORLD_SIZE - min_tree_x)
        ty = rng.uniform(min_tree_y, max_tree_y)
        if land_mask is not None and not _is_on_archipelago_land(land_mask, tx, ty):
            continue
        if has_huts and (abs(tx - PLAZA_X) < 76 or abs(ty - PLAZA_Y) < 76):
            continue
        if has_aqueduct and abs(ty - (795.0 if land_mask is not None else 485.0)) < 75:
            continue
        if land_mask is None and season_name in ("Earth", "Frostpunk Ice Age") and abs(ty - river_center_y(tx)) < 126:
            continue
        if _in_harbor_keepout(tx, ty):
            continue
        if season_name == "Ocean World" and math.hypot(tx - PLAZA_X, (ty - PLAZA_Y) / 0.84) > (460 if has_huts else 220):
            continue
        if season_name == "Sky Islands" and math.hypot(tx - PLAZA_X, (ty - PLAZA_Y) / 0.78) > (540 if has_huts else 290):
            continue
        if any((tx - ax) ** 2 + (ty - ay) ** 2 < ar * ar for ax, ay, ar in avoid):
            continue
        if math.hypot(tx - PLAZA_X, ty - PLAZA_Y) < 520 and rng.random() < (0.42 if not has_huts else 0.52):
            continue
        if season_name == "Moon Base" or (season_name == "Mars Colony" and era_index < 3):
            render_queue.append((ty, "mars_rock", (tx, ty, rng.uniform(0.8, 1.5), i)))
        else:
            t_entry = (tx, ty, rng.uniform(0.78, 1.42), i)
            render_queue.append((ty, "tree", t_entry))
            placed_tree_count += 1
            if out_trees is not None:
                out_trees.append(t_entry)

    # Lush scenic rim grove pass so dense high-pop archipelago episodes (Days 8-70) stay cozy & green!
    if land_mask is not None and placed_tree_count < 28:
        rim_candidates = [
            (465, 495), (545, 470), (618, 520), (495, 560),
            (1778, 520), (1855, 470), (1925, 505), (1885, 565),
            (920, 745), (1485, 745), (785, 920), (1615, 920),
            (725, 1345), (1675, 1345), (760, 1595), (1640, 1595),
            (360, 1135), (415, 1265), (1985, 1135), (2030, 1255),
            (420, 1620), (545, 1715), (1860, 1715), (1985, 1620),
            (1035, 370), (1365, 370), (1055, 2225), (1345, 2225),
        ]
        for r_idx, (rtx, rty) in enumerate(rim_candidates):
            if not _is_on_archipelago_land(land_mask, rtx, rty):
                continue
            if has_huts and any(math.hypot(rtx - float(c["x"]), rty - float(c["y"])) < 50.0 for c in baked_citizens[:420]):
                continue
            if math.hypot(rtx - CAVE_X, rty - CAVE_Y) < 175.0 or (day >= season_len_b - 6 and math.hypot(rtx - (PLAZA_X + 265.0), rty - (PLAZA_Y - 95.0)) < 110.0):
                continue
            t_entry = (float(rtx), float(rty), rng.uniform(0.82, 1.18), 500 + r_idx)
            render_queue.append((float(rty), "tree", t_entry))
            if out_trees is not None:
                out_trees.append(t_entry)

    has_orig_cave_mon = any(str(m.get("kind")) == "original_cave" for m in monuments)
    if not has_orig_cave_mon:
        render_queue.append((float(CAVE_Y), "cave", (CAVE_X, CAVE_Y)))

    if has_huts:
        for idx_bc, c in enumerate(baked_citizens):
            cx_b, cy_b = float(c["x"]), float(c["y"])
            if math.hypot(cx_b - CAVE_X, cy_b - CAVE_Y) < 180.0 or _in_harbor_keepout(cx_b, cy_b):
                continue
            if has_colosseum and season_name == "Earth" and math.hypot(cx_b - 1585.0, cy_b - 1345.0) < 140.0:
                continue
            if day >= season_len_b - 6 and math.hypot(cx_b - (PLAZA_X + 265.0), cy_b - (PLAZA_Y - 95.0)) < 102.0:
                continue
            if int(c["id"]) not in dynamic_citizen_ids:
                render_queue.append((cy_b, "building", c))
            is_burrow_c = str(c.get("house_type") or "").strip().lower() == "stone_burrow"
            if has_wheel and era_index <= 3 and idx_bc < 90 and c.get("status") == "active" and (int(c["id"]) % 3 == 1 or is_burrow_c):
                cx_w, cy_w = (cx_b - 44.0, cy_b + 16.0) if is_burrow_c else (cx_b + 52.0, cy_b + 18.0)
                if math.hypot(cx_w - CAVE_X, cy_w - CAVE_Y) >= 165.0 and (land_mask is None or _is_on_archipelago_land(land_mask, cx_w, cy_w)):
                    render_queue.append((cy_w, "cart", (cx_w, cy_w, 1 if (is_burrow_c or int(c["id"]) % 2 == 1) else -1)))
        if has_wheel and era_index <= 3:
            render_queue.append((float(PLAZA_Y + 72.0), "cart", (PLAZA_X - 148.0, PLAZA_Y + 72.0, 1)))
            render_queue.append((float(PLAZA_Y + 76.0), "cart", (PLAZA_X + 152.0, PLAZA_Y + 76.0, -1)))
        if has_colosseum and season_name == "Earth":
            col_x, col_y = 1585.0, 1345.0
            draw.ellipse((col_x - 138, col_y - 68, col_x + 158, col_y + 98), fill=(16, 20, 14, 78))
            draw.ellipse((col_x - 128, col_y - 62, col_x + 128, col_y + 84), fill=(186, 174, 152), outline=(66, 56, 44), width=4)
            draw.ellipse((col_x - 128, col_y - 102, col_x + 128, col_y + 44), fill=(242, 232, 212), outline=(66, 56, 44), width=4)
            draw.ellipse((col_x - 114, col_y - 90, col_x + 114, col_y + 34), outline=(196, 184, 162), width=3)
            draw.ellipse((col_x - 96, col_y - 78, col_x + 96, col_y + 26), fill=(208, 196, 174), outline=(104, 94, 78), width=3)
            # Radial seating bowl ribs + warm golden arena floor
            for k_r in range(0, 360, 30):
                rr = math.radians(k_r)
                draw.line((col_x + 66 * math.cos(rr), col_y - 22 + 34 * math.sin(rr), col_x + 95 * math.cos(rr), col_y - 26 + 50 * math.sin(rr)), fill=(156, 144, 124, 140), width=2)
            draw.ellipse((col_x - 66, col_y - 54, col_x + 66, col_y + 12), fill=(228, 196, 134), outline=(128, 96, 56), width=3)
            draw.ellipse((col_x - 46, col_y - 40, col_x + 46, col_y - 2), outline=(202, 166, 102), width=2)
            # Double tier of Roman travertine facade arches
            for tier_y in (24, 4):
                for k_a in range(13):
                    ang = math.radians(12 + k_a * 13)
                    ax = col_x + 116 * math.cos(ang)
                    ay = col_y + tier_y + 56 * math.sin(ang)
                    draw.rounded_rectangle((ax - 5, ay - 10, ax + 5, ay + 5), radius=4, fill=(78, 66, 54))
            # Crimson & gold velarium banners around the upper rim
            for k_f in range(6):
                ang = math.radians(200 + k_f * 28)
                fx_c = col_x + 120 * math.cos(ang)
                fy_c = col_y - 28 + 64 * math.sin(ang)
                draw.line((fx_c, fy_c, fx_c, fy_c - 18), fill=(246, 206, 76), width=2)
                draw.polygon([(fx_c, fy_c - 18), (fx_c + 12, fy_c - 14), (fx_c, fy_c - 10)], fill=(198, 42, 42))
        if day >= 24 and season_name == "Earth" and era in ("Medieval Age", "Renaissance"):
            # Iconic Medieval Abbey / Renaissance Gilded Observatory flanking the western plaza!
            ox_r, oy_r = 815.0, 1020.0
            draw.ellipse((ox_r - 82, oy_r - 44, ox_r + 86, oy_r + 48), fill=(16, 20, 14, 62))
            draw.ellipse((ox_r - 78, oy_r - 44, ox_r + 78, oy_r + 44), fill=(218, 206, 178), outline=pal["accent"], width=4)
            _draw_iso_box(draw, ox_r, oy_r + 8, 46, 26, 48, pal["wall_l"], pal["wall_r"], pal["roof_l"])
            _draw_lit_window(draw, ox_r - 28, oy_r - 22, ox_r - 18, oy_r - 8, pal["window"])
            _draw_lit_window(draw, ox_r - 12, oy_r - 14, ox_r - 2, oy_r, pal["window"])
            dome_c = (248, 204, 68) if era == "Renaissance" else (168, 56, 48)
            draw.pieslice((ox_r - 36, oy_r - 86, ox_r + 36, oy_r - 22), 180, 360, fill=dome_c, outline=(72, 46, 22), width=3)
            draw.arc((ox_r - 18, oy_r - 84, ox_r + 18, oy_r - 24), 180, 360, fill=(255, 240, 168), width=3)
            draw.line((ox_r, oy_r - 108, ox_r, oy_r - 84), fill=(255, 224, 92), width=4)

    for m in monuments:
        rmx, rmy = _resolve_monument_pos(m)
        m_draw = m if (rmx == float(m.get("x", rmx)) and rmy == float(m.get("y", rmy))) else {**m, "x": rmx, "y": rmy}
        render_queue.append((rmy, "monument", m_draw))

    for cr in custom_resources:
        render_queue.append((float(cr["y"]), "custom_resource", cr))

    # Pre-build 2x supersampled anti-aliased sprite caches for buildings (3 color variants), trees, & viewer requests!
    b_cache: dict[tuple[int, str, int, str], Image.Image] = {}
    t_cache: dict[tuple[int, bool], Image.Image] = {}
    cr_cache: dict[tuple[str, bool], Image.Image] = {}
    cr_badge_font = _load_font(12) if custom_resources else None
    if has_huts:
        for lvl_c in (1, 2, 3, 4):
            for var_c in (0, 1, 2):
                b_cache[(lvl_c, "active", var_c, "")] = _make_building_sprite(lvl_c, "active", pal, era, is_frosted=ice_active, variant=var_c)
        for st_c in ("ruined", "fallen"):
            for var_c in (0, 1, 2):
                b_cache[(1, st_c, var_c, "")] = _make_building_sprite(1, st_c, pal, era, is_frosted=ice_active, variant=var_c)

    # Map every tree variant id to a small representative bucket preserving pine/deciduous/blossom/autumn accents.
    def _tree_bucket(tv: int) -> int:
        if tv % 7 == 5:
            return 5 if (tv % 2 == 1) else 12
        if tv % 9 == 4:
            return 13 if (tv % 2 == 1) else 4
        return tv % 2

    render_queue.sort(key=lambda item: item[0])
    for _, kind, obj in render_queue:
        if kind == "tree":
            tx_t, ty_t, tsc_t, tvar_t = obj
            t_fr = ice_active or (snow_mode == "day1_snow") or (snow_mode == "day2_melt" and math.hypot(tx_t - PLAZA_X, ty_t - PLAZA_Y) > 255.0)
            tb = _tree_bucket(int(tvar_t))
            t_sp = t_cache.get((tb, t_fr))
            if t_sp is None:
                t_sp = _make_tree_sprite(pal, tb, is_frosted=t_fr, raw_era=era)
                t_cache[(tb, t_fr)] = t_sp
            tw_s = max(12, int(round(110 * tsc_t)))
            th_s = max(12, int(round(120 * tsc_t)))
            scaled_t = t_sp if abs(tsc_t - 1.0) < 0.04 else t_sp.resize((tw_s, th_s), Image.Resampling.BILINEAR)
            world.paste(scaled_t, (int(round(tx_t - 55.0 * tsc_t)), int(round(ty_t - 96.0 * tsc_t))), scaled_t)
        elif kind == "mars_rock":
            rx, ry, rsc, rvar = obj
            rw, rh = 14.0 * rsc, 9.5 * rsc
            if season_name == "Moon Base":
                col_r = (146, 152, 166) if rvar % 2 == 0 else (112, 118, 132)
                out_r = (56, 60, 70)
            else:
                col_r = (148, 72, 46) if rvar % 2 == 0 else (120, 58, 38)
                out_r = (68, 30, 20)
            draw.ellipse((rx - rw + 4, ry - rh + 4, rx + rw + 6, ry + rh + 4), fill=(12, 14, 18, 68))
            draw.ellipse((rx - rw, ry - rh, rx + rw, ry + rh), fill=col_r, outline=out_r, width=2)
            draw.ellipse((rx - rw * 0.55, ry - rh * 0.55, rx + rw * 0.12, ry - rh * 0.05), fill=(235, 238, 245, 72))
        elif kind == "cave":
            cave_fr = ice_active or (snow_mode == "day1_snow")
            _draw_rocky_cave(draw, obj[0], obj[1], season_name=season_name, is_preserved=(day >= 7), has_fire=has_fire, is_frosted=cave_fr, raw_era=era)
        elif kind == "cart":
            _draw_wooden_cart(draw, obj[0], obj[1], facing=obj[2])
        elif kind == "building":
            bx_o, by_o = float(obj["x"]), float(obj["y"])
            blvl_o = max(1, min(4, int(obj.get("building_level", 1))))
            bst_o = str(obj.get("status") or "active")
            bht_o = str(obj.get("house_type") or "").strip().lower()
            bvar_o = 0 if bht_o == "stone_burrow" else (int(obj.get("id", 0)) % 3)
            sp_key = (blvl_o, "active", bvar_o, bht_o) if bst_o == "active" else (1, "fallen" if bst_o == "fallen" else "ruined", bvar_o, bht_o)
            b_sp = b_cache.get(sp_key)
            if b_sp is None and bht_o:
                b_sp = _make_building_sprite(sp_key[0], sp_key[1], pal, era, is_frosted=ice_active, variant=bvar_o, house_type=bht_o)
                b_cache[sp_key] = b_sp
            if b_sp is not None:
                world.paste(b_sp, (int(round(bx_o - SPRITE_AX)), int(round(by_o - SPRITE_AY))), b_sp)
            else:
                _draw_building_body(draw, bx_o, by_o, blvl_o, bst_o, pal, era, house_type=bht_o)
                if ice_active:
                    _draw_roof_frost(draw, bx_o, by_o, blvl_o, bst_o, era, house_type=bht_o)
        elif kind == "custom_resource":
            crx, cry = float(obj["x"]), float(obj["y"])
            cr_kind = str(obj.get("type") or "berry_grove").strip().lower()
            cr_fr = ice_active or (snow_mode == "day1_snow")
            cr_sp = cr_cache.get((cr_kind, cr_fr))
            if cr_sp is None:
                cr_sp = _make_custom_resource_sprite(cr_kind, pal, is_frosted=cr_fr)
                cr_cache[(cr_kind, cr_fr)] = cr_sp
            world.paste(cr_sp, (int(round(crx - 70.0)), int(round(cry - 108.0))), cr_sp)
            show_pill = bool(obj.get("show_label", not bool(obj.get("is_relic", False))))
            if cr_badge_font is not None and show_pill:
                owner_cr = str(obj.get("requested_by") or "").strip()[:11]
                title_cr = str(obj.get("display_name") or cr_kind.replace("_", " ").title()).strip()
                short_title = title_cr.split()[-1] if len(title_cr) > 14 else title_cr
                tag_txt = f"{owner_cr}'s {short_title}" if owner_cr else short_title
                tag_txt = tag_txt[:22]
                bb = draw.textbbox((0, 0), tag_txt, font=cr_badge_font)
                tw_b, th_b = bb[2] - bb[0], bb[3] - bb[1]
                px0 = int(round(crx - tw_b / 2 - 7))
                py0 = int(round(cry + 17))
                draw.rounded_rectangle(
                    (px0, py0, px0 + tw_b + 14, py0 + th_b + 6),
                    radius=6,
                    fill=(18, 22, 30, 188),
                    outline=pal["accent"],
                    width=1,
                )
                draw.text((px0 + 7, py0 + 2), tag_txt, font=cr_badge_font, fill=(252, 246, 228))
        elif kind == "monument":
            if str(obj.get("kind")) == "original_cave":
                _draw_rocky_cave(draw, float(obj["x"]), float(obj["y"]), season_name=season_name, is_preserved=True, has_fire=True, is_frosted=ice_active, raw_era=era)
            else:
                _draw_monument(draw, obj, pal, c_era, season_name=season_name)

    if season_name == "Earth":
        # Soft lily pads & golden lotus/reeds hugging natural unfrozen riverbanks (legacy flat map only).
        if (land_mask is None) and (not rprof["is_frozen"]) and (not rprof["is_flood"]) and era not in ("Cyber Age", "Space Age"):
            rw_h = float(rprof["width"])
            rm_b = float(rprof["meander"])
            for li in range(38):
                lx = rng.uniform(310, WORLD_SIZE - 310)
                if abs(lx - PLAZA_X) < 120:
                    continue
                side_r = -1.0 if li % 2 == 0 else 1.0
                ly = river_center_y(lx, meander=rm_b) + side_r * (rw_h * rng.uniform(0.72, 0.90))
                pr = rng.uniform(5.5, 9.5)
                draw.pieslice((lx - pr, ly - pr * 0.62, lx + pr, ly + pr * 0.62), 25, 335, fill=(58, 146, 74, 195), outline=(28, 82, 42, 180))
                if li % 4 == 0:
                    draw.ellipse((lx - 2.6, ly - 2.2, lx + 2.6, ly + 1.8), fill=(255, 204, 220, 235))

        # Iconic coastal lighthouse standing on the painted sandy southern headland `(1376, 1938)` on Day 10+!
        if land_mask is not None and day >= 10:
            lhx, lhy = 1376.0, 1938.0
            is_fut = era in ("Cyber Age", "Solarpunk Age", "Space Age")
            draw.ellipse((lhx - 28, lhy - 8, lhx + 34, lhy + 14), fill=(18, 22, 18, 92))
            draw.polygon([(lhx - 16, lhy + 4), (lhx + 16, lhy + 4), (lhx + 10, lhy - 62), (lhx - 10, lhy - 62)], fill=(238, 240, 244) if is_fut else (232, 224, 208), outline=(30, 27, 24), width=3)
            if era in ("Industrial Age", "Modern Age"):
                draw.polygon([(lhx - 14, lhy - 18), (lhx + 14, lhy - 18), (lhx + 12, lhy - 36), (lhx - 12, lhy - 36)], fill=(214, 52, 46))
            elif is_fut:
                draw.rectangle((lhx - 11, lhy - 40, lhx + 11, lhy - 30), fill=(78, 242, 255))
            draw.rectangle((lhx - 13, lhy - 68, lhx + 13, lhy - 60), fill=(62, 68, 78), outline=(30, 27, 24), width=2)
            draw.rectangle((lhx - 8, lhy - 82, lhx + 8, lhy - 68), fill=(92, 246, 255) if is_fut else (255, 228, 108), outline=(30, 27, 24), width=2)
            draw.polygon([(lhx - 13, lhy - 82), (lhx, lhy - 98), (lhx + 13, lhy - 82)], fill=(68, 198, 224) if is_fut else (196, 54, 46), outline=(30, 27, 24), width=2)

        # Rich organic meadow details: painted grass blade tufts, mossy pebbles & wildflowers (strictly inside island grass!).
        for k_g in range(360):
            gx = rng.uniform(305, WORLD_SIZE - 305)
            gy = rng.uniform(355, 2040)
            if land_mask is not None and not _is_on_archipelago_land(land_mask, gx, gy):
                continue
            if abs(gy - river_center_y(gx, meander=float(rprof["meander"]))) < float(rprof["width"]) + 28 or math.hypot(gx - PLAZA_X, gy - PLAZA_Y) < 252:
                continue
            if math.hypot(gx - CAVE_X, gy - CAVE_Y) < 155:
                continue
            if has_huts and (abs(gx - PLAZA_X) < 62 or abs(gy - PLAZA_Y) < 62):
                continue
            if k_g % 4 == 0:
                if ice_active or snow_mode == "day1_snow":
                    fcol = rng.choice(((242, 250, 255, 210), (206, 234, 252, 195)))
                    draw.ellipse((gx - 3.5, gy - 2.5, gx + 3.5, gy + 2.5), fill=fcol)
                else:
                    petal = rng.choice(((255, 224, 88, 220), (255, 248, 230, 215), (218, 178, 255, 205), (255, 148, 168, 210)))
                    for pox, poy in ((-2.4, 0.0), (2.4, 0.0), (0.0, -2.2), (0.0, 2.2)):
                        draw.ellipse((gx + pox - 1.5, gy + poy - 1.5, gx + pox + 1.5, gy + poy + 1.5), fill=petal)
                    draw.ellipse((gx - 1.1, gy - 1.1, gx + 1.1, gy + 1.1), fill=(255, 196, 48, 235))
            elif k_g % 4 == 1:
                pr = rng.uniform(3.2, 6.2)
                pcol = (182, 202, 218, 175) if (ice_active or snow_mode == "day1_snow") else rng.choice(((136, 132, 118, 170), (118, 116, 104, 165)))
                draw.ellipse((gx - pr + 1.5, gy - pr * 0.45 + 1.5, gx + pr + 1.5, gy + pr * 0.55 + 1.5), fill=(18, 26, 16, 52))
                draw.ellipse((gx - pr, gy - pr * 0.55, gx + pr, gy + pr * 0.45), fill=pcol)
                draw.ellipse((gx - pr * 0.55, gy - pr * 0.45, gx + pr * 0.15, gy - pr * 0.05), fill=(228, 234, 226, 110))
            else:
                b_col = (152, 186, 194, 130) if (ice_active or snow_mode == "day1_snow") else rng.choice(((58, 96, 42, 150), (146, 182, 78, 150), (72, 112, 48, 142)))
                bh = rng.uniform(5.5, 9.5)
                draw.line((gx, gy, gx - 4.2, gy - bh * 0.85), fill=b_col, width=2)
                draw.line((gx, gy, gx, gy - bh), fill=b_col, width=2)
                draw.line((gx, gy, gx + 4.2, gy - bh * 0.82), fill=b_col, width=2)

    return _apply_cinematic_grade(
        world,
        era=era,
        season_name=season_name,
        snow_mode=snow_mode,
        ice_active=ice_active,
        day=day,
        lighting_mood=lighting_mood,
    )


def _apply_cinematic_grade(
    world: Image.Image,
    era: str,
    season_name: str,
    snow_mode: str = "none",
    ice_active: bool = False,
    day: int = 1,
    lighting_mood: str = "",
) -> Image.Image:
    """Fast (~0.1s) NumPy + GaussianBlur post-pass adding subtle emissive bloom on lanterns/windows/neon,
    era-distinct atmospheric lighting moods, velvety contrast, and rich color vibrance."""
    arr = np.asarray(world, dtype=np.float32)
    h_w, w_w, _ = arr.shape
    re_name = str(era or "Cave Era").strip()
    is_snowy = ice_active or (snow_mode in ("day1_snow", "ice_age")) or (season_name == "Frostpunk Ice Age")
    is_cyber = (re_name == "Cyber Age")
    is_space = (re_name == "Space Age")
    is_solar = (re_name == "Solarpunk Age")
    is_ind = (re_name == "Industrial Age")
    is_mod = (re_name == "Modern Age")
    is_cave_day1 = (re_name == "Cave Era" and int(day) <= 1 and season_name == "Earth")
    is_cave_fire = (re_name == "Cave Era" and int(day) >= 2 and not ice_active and season_name == "Earth")

    # 1. Soft 1/4-res emissive bloom on bright lanterns, windows, firelight, golden domes & neon strips!
    small = world.resize((w_w // 4, h_w // 4), Image.Resampling.BILINEAR)
    s_arr = np.asarray(small, dtype=np.float32)
    if is_cyber or is_space:
        # Neon cyan/magenta/gold bloom stays luminous even after Space twilight indigo grade!
        sat = np.max(s_arr, axis=2) - np.min(s_arr, axis=2)
        hi_mask = np.clip((sat - 85.0) / 110.0, 0.0, 1.0)[..., None] * np.clip((np.max(s_arr, axis=2) - 115.0) / 100.0, 0.0, 1.0)[..., None]
        bloom_w = 0.44 if is_cyber else 0.40
    elif is_snowy:
        luma_s = s_arr[..., 0] * 0.299 + s_arr[..., 1] * 0.587 + s_arr[..., 2] * 0.114
        hi_mask = np.clip((luma_s - 228.0) / 27.0, 0.0, 1.0)[..., None]
        bloom_w = 0.14
    elif is_ind:
        # Lift warm amber brick-building furnace windows before subtle sepia smog dusk!
        warm_win = np.clip((s_arr[..., 0] - s_arr[..., 2] - 55.0) / 90.0, 0.0, 1.0) * np.clip((s_arr[..., 0] - 165.0) / 70.0, 0.0, 1.0)
        hi_mask = warm_win[..., None]
        bloom_w = 0.30
    else:
        luma_s = s_arr[..., 0] * 0.299 + s_arr[..., 1] * 0.587 + s_arr[..., 2] * 0.114
        hi_mask = np.clip((luma_s - 188.0) / 67.0, 0.0, 1.0)[..., None]
        bloom_w = 0.28 if is_solar else (0.16 if is_mod else 0.20)

    emissive = Image.fromarray(np.clip(s_arr * hi_mask, 0, 255).astype(np.uint8))
    emissive = emissive.filter(ImageFilter.GaussianBlur(radius=8.5))
    bloom_up = np.asarray(emissive.resize((w_w, h_w), Image.Resampling.BILINEAR), dtype=np.float32)

    # 2. Era-specific subtle atmospheric wash (applied BEFORE emissive bloom so lights & neon visibly glow!)
    if is_space and season_name == "Earth":
        # Deep twilight indigo grade (alpha ~24%) so neon towers, hover-pods, rocket flames & holo dome pop!
        indigo = np.array([14.0, 18.0, 56.0], dtype=np.float32)
        arr = arr * 0.78 + indigo * 0.22
    elif is_ind and season_name == "Earth":
        # Subtle warm amber/sepia smog dusk (alpha ~10%)
        sepia = np.array([154.0, 114.0, 66.0], dtype=np.float32)
        arr = arr * 0.90 + sepia * 0.10
    elif is_cave_day1:
        # Cool twilight blue wash before fire is discovered
        twi = np.array([32.0, 54.0, 108.0], dtype=np.float32)
        arr = arr * 0.90 + twi * 0.10

    arr += bloom_up * bloom_w

    # 3. Daily varied directional lighting & time-of-day atmospheric mood (subtle & era-respecting!)
    # Gives every consecutive episode & thumbnail a fresh sky/sun feel while preserving era readability!
    gx = np.linspace(1.0, 0.0, w_w, dtype=np.float32)[None, :]
    gy = np.linspace(1.0, 0.0, h_w, dtype=np.float32)[:, None]
    eff_mood = str(lighting_mood or "").strip().lower()
    use_daily_mood = bool(eff_mood) and (not is_snowy) and (not is_cave_day1) and (not is_cyber) and (not is_space)
    if use_daily_mood and eff_mood == "golden_sunrise":
        sun = np.clip((1.0 - gx) * 0.62 + gy * 0.38, 0.0, 1.0)
    elif use_daily_mood and eff_mood == "amber_sunset":
        sun = np.clip(gx * 0.56 + (1.0 - gy) * 0.44, 0.0, 1.0)
    elif use_daily_mood and eff_mood == "twilight_lanterns":
        sun = np.clip((1.0 - gx) * 0.45 + (1.0 - gy) * 0.55, 0.0, 1.0)
    elif use_daily_mood and eff_mood == "emerald_breeze":
        sun = np.clip(gx * 0.32 + gy * 0.68, 0.0, 1.0)
    else:
        sun = np.clip(gx * 0.56 + gy * 0.44, 0.0, 1.0)
    cool_sh = 1.0 - sun
    if is_cave_day1:
        sun_rgb = np.array([-4.0, 6.0, 18.0], dtype=np.float32)
        sh_rgb = np.array([-14.0, -4.0, 16.0], dtype=np.float32)
        vib = 1.06
    elif is_cave_fire:
        sun_rgb = np.array([18.0, 10.0, -6.0], dtype=np.float32)
        sh_rgb = np.array([-6.0, -4.0, 6.0], dtype=np.float32)
        vib = 1.13
    elif is_snowy:
        sun_rgb = np.array([4.0, 8.0, 14.0], dtype=np.float32)
        sh_rgb = np.array([-10.0, -4.0, 10.0], dtype=np.float32)
        vib = 1.05
    elif is_cyber:
        sun_rgb = np.array([12.0, -4.0, 18.0], dtype=np.float32)
        sh_rgb = np.array([-6.0, -8.0, 8.0], dtype=np.float32)
        vib = 1.18
    elif is_space:
        sun_rgb = np.array([-2.0, 12.0, 22.0], dtype=np.float32)
        sh_rgb = np.array([-12.0, -6.0, 12.0], dtype=np.float32)
        vib = 1.20
    elif is_solar:
        # Lush sunlit emerald / warm-gold bloom
        sun_rgb = np.array([18.0, 16.0, -2.0], dtype=np.float32)
        sh_rgb = np.array([-8.0, 8.0, 4.0], dtype=np.float32)
        vib = 1.18
    elif is_mod:
        # Crisp bright daylight with cool glass sky sheen
        sun_rgb = np.array([10.0, 11.0, 12.0], dtype=np.float32)
        sh_rgb = np.array([-4.0, -1.0, 6.0], dtype=np.float32)
        vib = 1.12
    elif is_ind:
        sun_rgb = np.array([18.0, 10.0, -6.0], dtype=np.float32)
        sh_rgb = np.array([-8.0, -8.0, -4.0], dtype=np.float32)
        vib = 1.10
    else:
        # Bronze / Classical / Medieval / Renaissance: crisp golden-hour sunlight!
        sun_rgb = np.array([17.0, 10.0, -5.0], dtype=np.float32)
        sh_rgb = np.array([-8.0, -5.0, 7.0], dtype=np.float32)
        vib = 1.15

    if use_daily_mood:
        if eff_mood == "golden_sunrise":
            sun_rgb = sun_rgb + np.array([12.0, 5.0, -4.0], dtype=np.float32)
            sh_rgb = sh_rgb + np.array([4.0, -2.0, 6.0], dtype=np.float32)
            vib += 0.03
        elif eff_mood == "crisp_morning":
            sun_rgb = sun_rgb + np.array([-2.0, 5.0, 9.0], dtype=np.float32)
            sh_rgb = sh_rgb + np.array([-5.0, 2.0, 8.0], dtype=np.float32)
        elif eff_mood == "amber_sunset":
            sun_rgb = sun_rgb + np.array([16.0, 3.0, -10.0], dtype=np.float32)
            sh_rgb = sh_rgb + np.array([4.0, -6.0, 10.0], dtype=np.float32)
            vib += 0.05
        elif eff_mood == "twilight_lanterns" and int(day) != 8:
            twi_wash = np.array([26.0, 36.0, 84.0], dtype=np.float32)
            arr = arr * 0.89 + twi_wash * 0.11 + bloom_up * 0.14
            sun_rgb = np.array([8.0, 4.0, 14.0], dtype=np.float32)
            sh_rgb = np.array([-10.0, -6.0, 14.0], dtype=np.float32)
            vib += 0.04
        elif eff_mood == "emerald_breeze":
            sun_rgb = sun_rgb + np.array([4.0, 10.0, 2.0], dtype=np.float32)
            sh_rgb = sh_rgb + np.array([-6.0, 6.0, 4.0], dtype=np.float32)
            vib += 0.04

    arr += sun[..., None] * sun_rgb + cool_sh[..., None] * sh_rgb

    # 4. Vibrance lift + velvety soft-S micro-contrast (richer shadows & sparkling highlights!)
    luma = (arr[..., 0] * 0.299 + arr[..., 1] * 0.587 + arr[..., 2] * 0.114)[..., None]
    arr = luma + (arr - luma) * vib
    arr = (arr - 128.0) * (1.03 if is_snowy else 1.07) + 128.0
    return Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8))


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


def _find_phrase_time(
    phrase: str,
    word_events: list[dict[str, Any]],
    win_lo: float,
    win_hi: float,
) -> float | None:
    """Returns exact millisecond start time when `phrase` (1+ words) is spoken inside `[win_lo, win_hi]`."""
    tokens = [t for t in re.findall(r"[a-z0-9]+", str(phrase or "").lower()) if len(t) >= 2]
    if not tokens or not word_events:
        return None
    norm_words = [
        (re.sub(r"[^a-z0-9]", "", str(ev.get("text") or "").lower()), float(ev.get("start", 0.0)))
        for ev in word_events
    ]
    n_tok = len(tokens)
    best_t: float | None = None
    best_dist = 1e9
    mid = (win_lo + win_hi) * 0.5
    for i in range(len(norm_words) - n_tok + 1):
        ws = norm_words[i][1]
        if ws < win_lo or ws > win_hi:
            continue
        if all(
            norm_words[i + k][0] == tokens[k]
            or (len(tokens[k]) >= 4 and norm_words[i + k][0].startswith(tokens[k]))
            for k in range(n_tok)
        ):
            d = abs(ws - mid)
            if d < best_dist:
                best_dist = d
                best_t = ws
    if best_t is not None:
        return best_t
    # Single primary token fallback (skip generic stopwords)
    stop = {"the", "and", "our", "day", "age", "era", "new", "city", "great", "grand", "royal"}
    for tok in tokens:
        if len(tok) < 3 or tok in stop:
            continue
        for w_txt, ws in norm_words:
            if win_lo <= ws <= win_hi and (w_txt == tok or (len(tok) >= 4 and w_txt.startswith(tok))):
                d = abs(ws - mid)
                if d < best_dist:
                    best_dist = d
                    best_t = ws
        if best_t is not None:
            return best_t
    return None


def align_waypoints_to_speech(
    waypoints: list[dict[str, Any]],
    entity_targets: list[dict[str, Any]],
    word_events: list[dict[str, Any]],
    total_dur: float,
    pan_s: float = 0.40,
) -> list[dict[str, Any]]:
    """Snaps each waypoint's camera arrival (`t_arrive`) to the exact millisecond its entity name is spoken.

    Executes a snappy `pan_s` (0.40s) cubic ease-in-out pan ending at `t_arrive`, then holds dead-center
    with an ultra-subtle 1% slow zoom until the next named entity.
    """
    if not waypoints:
        return []
    aligned = [dict(w) for w in waypoints]
    aligned[0]["t_start"] = 0.0
    aligned[0]["t_arrive"] = 0.0
    if len(aligned) == 1 or not word_events:
        aligned[-1]["t_end"] = float(total_dur)
        return aligned

    ent_by_fid: dict[int, dict[str, Any]] = {}
    for et in entity_targets or ():
        if isinstance(et, dict):
            fid_e = int(et.get("focus_id", -1))
            if fid_e >= 0 and fid_e not in ent_by_fid:
                ent_by_fid[fid_e] = et

    min_beat_s = 1.15
    for idx in range(1, len(aligned)):
        wp = aligned[idx]
        orig_s = float(wp.get("t_start", 0.0))
        orig_e = float(wp.get("t_end", total_dur))
        win_lo = max(float(aligned[idx - 1]["t_start"]) + min_beat_s, orig_s - 3.6)
        win_hi = min(float(total_dur) - min_beat_s * (len(aligned) - idx), orig_e + 2.4)
        if win_hi <= win_lo:
            continue

        # Gather prioritized candidate phrases for this camera beat
        candidates: list[tuple[str, dict[str, Any] | None]] = []
        fid = int(wp.get("focus_id", -1))
        hint = str(wp.get("entity_hint") or "").strip()
        if hint:
            matched_et = next(
                (et for et in (entity_targets or ()) if isinstance(et, dict) and str(et.get("token") or "").strip().lower() == hint.lower()),
                ent_by_fid.get(fid) if fid >= 0 else None,
            )
            candidates.append((hint, matched_et))
        sp = wp.get("spotlight")
        if isinstance(sp, dict):
            sp_name = str(sp.get("display_name") or sp.get("name") or "").strip()
            if sp_name:
                candidates.append((sp_name, ent_by_fid.get(fid) if fid >= 0 else None))
        if fid >= 0 and fid in ent_by_fid:
            et_tok = str(ent_by_fid[fid].get("token") or "").strip()
            if et_tok:
                candidates.append((et_tok, ent_by_fid[fid]))
        beat_name = str(wp.get("beat") or "")
        if beat_name in ("monument", "great_work"):
            for et in entity_targets or ():
                if isinstance(et, dict) and str(et.get("kind") or "") in ("monument", "building", "battle"):
                    tok_e = str(et.get("token") or "").strip()
                    if tok_e and tok_e.lower() != "cave":
                        candidates.append((tok_e, et))

        snapped_t: float | None = None
        snapped_et: dict[str, Any] | None = None
        for phrase, et_obj in candidates:
            found_t = _find_phrase_time(phrase, word_events, win_lo, win_hi)
            if found_t is not None:
                snapped_t = found_t
                snapped_et = et_obj
                break

        if snapped_t is not None:
            new_start = max(float(aligned[idx - 1]["t_start"]) + min_beat_s, snapped_t - pan_s)
            max_start = float(total_dur) - min_beat_s * (len(aligned) - idx)
            new_start = _clamp(new_start, float(aligned[idx - 1]["t_start"]) + min_beat_s, max(float(aligned[idx - 1]["t_start"]) + min_beat_s, max_start))
            wp["t_start"] = round(new_start, 3)
            wp["t_arrive"] = round(max(new_start + 0.12, snapped_t), 3)
            if snapped_et is not None and beat_name != "cta":
                # Keep dead-center target coordinates synced with tagged entity (without overriding battle/rocket framing).
                if "x" in snapped_et and "y" in snapped_et:
                    wp["target_x"] = float(snapped_et["x"])
                    wp["target_y"] = float(snapped_et["y"])
        else:
            clamped_s = max(float(aligned[idx - 1]["t_start"]) + min_beat_s, orig_s)
            max_start = float(total_dur) - min_beat_s * (len(aligned) - idx)
            wp["t_start"] = round(min(clamped_s, max(float(aligned[idx - 1]["t_start"]) + min_beat_s, max_start)), 3)
            wp["t_arrive"] = round(wp["t_start"] + pan_s, 3)

    for idx in range(len(aligned) - 1):
        aligned[idx]["t_end"] = float(aligned[idx + 1]["t_start"])
    aligned[-1]["t_end"] = float(total_dur)
    return aligned


def _build_callout_zoom_windows(
    word_events: list[dict[str, Any]],
    walkers: list[dict[str, Any]],
    entity_targets: list[dict[str, Any]] | None = None,
    *,
    punch_zoom: float = 2.48,
    lead_s: float = 0.14,
    hold_s: float = 0.72,
) -> list[dict[str, Any]]:
    """Builds exact TTS-word-synced camera punch-zoom windows targeting each citizen by spoken name."""
    if not word_events or not walkers:
        return []
    import fetch_comments as _fc_cam

    valid_ids = {int(w["id"]) for w in walkers if isinstance(w, dict) and w.get("id") is not None}
    stop_words = {
        "the", "and", "for", "our", "you", "your", "day", "era", "age", "fire", "cave",
        "city", "town", "gold", "hero", "king", "vote", "farm", "fort", "milo", "new",
        "top", "one", "two", "now", "all", "are", "was", "not", "but", "who", "how",
        "citizen", "citizens", "founder", "founders", "comment", "comments", "commenter",
        "rocket", "rockets", "denied", "space", "stone", "bronze", "river", "valley",
    }
    alias_to_cid: dict[str, int] = {}

    def _reg(raw_tok: Any, cid: int) -> None:
        if cid not in valid_ids:
            return
        clean = re.sub(r"[^a-z0-9]+", "", str(raw_tok or "").lower())
        if len(clean) >= 3 and clean not in stop_words:
            alias_to_cid.setdefault(clean, cid)
        no_dig = re.sub(r"\d+", "", clean)
        if len(no_dig) >= 3 and no_dig not in stop_words:
            alias_to_cid.setdefault(no_dig, cid)

    for w in walkers:
        cid = int(w["id"])
        nm = str(w.get("name") or "")
        _reg(_fc_cam.spoken_citizen_name(nm), cid)
        _reg(nm, cid)
    for et in entity_targets or ():
        if isinstance(et, dict) and et.get("kind") == "citizen":
            _reg(et.get("token"), int(et.get("focus_id", -1)))

    if not alias_to_cid:
        return []

    raw_hits: list[dict[str, Any]] = []
    n_ev = len(word_events)
    i = 0
    while i < n_ev:
        matched_cid = -1
        span = 1
        for k in (3, 2, 1):
            if i + k > n_ev:
                continue
            joined = "".join(
                re.sub(r"[^a-z0-9]+", "", str(word_events[j].get("text") or "").lower())
                for j in range(i, i + k)
            )
            if joined in alias_to_cid:
                matched_cid = alias_to_cid[joined]
                span = k
                break
            # Handle possessive suffix emitted as a single token (e.g., "ijju's" -> "ijjus").
            if k == 1 and joined.endswith("s") and len(joined) >= 4 and joined[:-1] in alias_to_cid:
                matched_cid = alias_to_cid[joined[:-1]]
                span = 1
                break
        if matched_cid >= 0:
            ws = float(word_events[i].get("start", 0.0))
            we = max(ws + 0.25, float(word_events[i + span - 1].get("end", ws + 0.35)))
            raw_hits.append({
                "t0": max(0.0, ws - lead_s),
                "t1": we + hold_s,
                "ws": ws,
                "we": we,
                "cid": matched_cid,
                "zoom": float(punch_zoom),
                "chained_from": -1,
            })
            i += span
            continue
        i += 1

    if not raw_hits:
        return []

    # Merge same-citizen overlaps, keep AT MOST ONE callout showcase per citizen per episode, and chain smoothly.
    windows: list[dict[str, Any]] = [raw_hits[0]]
    seen_cids: set[int] = {int(raw_hits[0]["cid"])}
    for h in raw_hits[1:]:
        prev = windows[-1]
        h_cid = int(h["cid"])
        if h_cid == int(prev["cid"]) and h["t0"] <= prev["t1"] + 0.45:
            prev["t1"] = max(prev["t1"], h["t1"])
            prev["we"] = max(prev["we"], h["we"])
            continue
        if h_cid in seen_cids:
            continue
        seen_cids.add(h_cid)
        if h["t0"] <= prev["t1"] + 0.35:
            # Cut cleanly midway between prev word end and next word start for direct close-up pan!
            split_t = max(prev["ws"] + 0.28, min(h["ws"] - 0.05, 0.5 * (prev["we"] + h["ws"])))
            prev["t1"] = split_t
            h["t0"] = split_t
            h["chained_from"] = prev["cid"]
        windows.append(h)
    return windows


def _build_newcomer_tour_windows(
    existing_windows: list[dict[str, Any]],
    walkers: list[dict[str, Any]],
    *,
    tour_ids: list[int],
    new_ids: set[int],
    up_ids: set[int],
    total_dur: float,
    day: int,
    season: int = 1,
    camera_style: str = "",
    has_battle: bool = False,
    target_total_zooms: int = 5,
) -> list[dict[str, Any]]:
    """Augments speech-synced callouts with smooth live-tracked close-up zooms on yesterday's commenters.

    Ensures 4-6 distinct people (prioritizing newly arrived & upgraded commenters from the last day)
    get crisp, smooth close-up camera visits every episode so videos & thumbnails never look static or repetitive.
    """
    if not walkers or total_dur < 6.0:
        return list(existing_windows)

    valid_ids = {int(w["id"]) for w in walkers if isinstance(w, dict) and w.get("id") is not None}
    windows: list[dict[str, Any]] = [dict(w) for w in (existing_windows or []) if int(w.get("cid", -1)) in valid_ids]
    used_cids: set[int] = {int(w["cid"]) for w in windows}

    # Build prioritized candidate queue: explicit tour_ids -> new_ids -> up_ids -> day-rotated active walkers.
    candidates: list[int] = []
    for cid in list(tour_ids or []) + sorted(new_ids) + sorted(up_ids):
        cid_i = int(cid)
        if cid_i in valid_ids and cid_i not in used_cids and cid_i not in candidates:
            candidates.append(cid_i)
    if len(candidates) < target_total_zooms:
        active_ids = [int(w["id"]) for w in walkers if int(w["id"]) not in used_cids and int(w["id"]) not in candidates]
        if active_ids:
            rot = (int(day) * 5 + int(season) * 3) % len(active_ids)
            for cid_i in active_ids[rot:] + active_ids[:rot]:
                candidates.append(cid_i)
                if len(candidates) >= target_total_zooms + 2:
                    break

    if not candidates:
        return windows

    # Optional hero close-up cold open on Frame 0 for `newcomer_closeup_pullout` / `rival_duo_glide` styles!
    windows.sort(key=lambda item: float(item["t0"]))
    first_t0 = float(windows[0]["t0"]) if windows else total_dur
    if (not has_battle) and camera_style in ("newcomer_closeup_pullout", "rival_duo_glide") and first_t0 >= 2.45 and candidates:
        hero_cid = candidates.pop(0)
        hero_zoom = 2.34 if camera_style == "newcomer_closeup_pullout" else 2.22
        windows.insert(0, {
            "t0": 0.0,
            "t1": min(1.85, first_t0 - 0.60),
            "ws": 0.0,
            "we": 1.35,
            "cid": hero_cid,
            "zoom": hero_zoom,
            "chained_from": -1,
            "tour": True,
            "is_cold_open": True,
        })
        used_cids.add(hero_cid)

    # Fill open windows between [2.2s, total_dur - 3.6s] until we reach `target_total_zooms` distinct citizens!
    min_t = 2.20
    max_t = max(min_t + 1.5, float(total_dur) - 3.60)
    margin = 0.72
    slot_dur = 1.55

    while len(windows) < target_total_zooms and candidates:
        windows.sort(key=lambda item: float(item["t0"]))
        gaps: list[tuple[float, float]] = []
        cursor = min_t
        for item in windows:
            g_end = float(item["t0"]) - margin
            if g_end - cursor >= slot_dur:
                gaps.append((cursor, g_end))
            cursor = max(cursor, float(item["t1"]) + margin)
        if max_t - cursor >= slot_dur:
            gaps.append((cursor, max_t))
        if not gaps:
            break
        # Place into the widest open gap so camera visits feel rhythmically spaced across the episode.
        best_g = max(gaps, key=lambda g: g[1] - g[0])
        mid_g = 0.5 * (best_g[0] + best_g[1])
        half_s = min(0.85, (best_g[1] - best_g[0]) * 0.44)
        t0_n = max(best_g[0], mid_g - half_s)
        t1_n = min(best_g[1], t0_n + max(1.30, half_s * 2.0))
        cid_n = candidates.pop(0)
        zoom_n = 2.42 if cid_n in new_ids else (2.34 if cid_n in up_ids else 2.26)
        windows.append({
            "t0": round(t0_n, 3),
            "t1": round(t1_n, 3),
            "ws": round(t0_n + 0.12, 3),
            "we": round(t1_n - 0.25, 3),
            "cid": cid_n,
            "zoom": zoom_n,
            "chained_from": -1,
            "tour": True,
        })
        used_cids.add(cid_n)

    windows.sort(key=lambda item: float(item["t0"]))
    # Smoothly chain adjacent close-up zooms that sit close together for gliding face-to-face tours!
    for i in range(1, len(windows)):
        prev_w = windows[i - 1]
        cur_w = windows[i]
        if float(cur_w["t0"]) - float(prev_w["t1"]) <= 0.42:
            cur_w["chained_from"] = int(prev_w["cid"])
    return windows


def _eval_callout_camera_override(
    t_s: float,
    windows: list[dict[str, Any]],
    walker_live_xy: dict[int, tuple[float, float]],
    base_cx: float,
    base_cy: float,
    base_zoom: float,
    *,
    ease_in_s: float = 0.46,
    ease_out_s: float = 0.50,
    chain_pan_s: float = 0.40,
    head_y_bias: float = -16.0,
) -> tuple[float, float, float, int]:
    """Smoothly overrides camera with C2 smootherstep + curved Bezier glide to live-track called-out citizens."""
    if not windows or not walker_live_xy:
        return base_cx, base_cy, base_zoom, -1

    def _curved_lerp(
        x0: float, y0: float, x1: float, y1: float, k: float, arc_sign: float,
    ) -> tuple[float, float]:
        dx, dy = x1 - x0, y1 - y0
        dist = math.hypot(dx, dy)
        if dist < 24.0:
            return x0 + dx * k, y0 + dy * k
        arc = min(135.0, dist * 0.16) * arc_sign
        inv_d = 1.0 / dist
        cpx = 0.5 * (x0 + x1) - dy * inv_d * arc
        cpy = 0.5 * (y0 + y1) + dx * inv_d * arc
        om = 1.0 - k
        bx = om * om * x0 + 2.0 * om * k * cpx + k * k * x1
        by = om * om * y0 + 2.0 * om * k * cpy + k * k * y1
        return bx, by

    for idx, w in enumerate(windows):
        cid = int(w["cid"])
        if cid not in walker_live_xy:
            continue
        tx, ty = walker_live_xy[cid]
        ty_c = ty + head_y_bias
        t0 = float(w["t0"])
        t1 = float(w["t1"])
        tz = max(float(base_zoom), float(w.get("zoom", 2.48)))
        arc_s = 1.0 if (cid + idx) % 2 == 0 else -1.0

        # Active live-tracked hold with gentle organic push-in (or curved face-to-face glide from chained citizen!)
        if t0 <= t_s <= t1:
            prev_cid = int(w.get("chained_from", -1))
            if prev_cid >= 0 and prev_cid in walker_live_xy and (t_s - t0) < chain_pan_s:
                px, py = walker_live_xy[prev_cid]
                k = _smootherstep((t_s - t0) / max(0.01, chain_pan_s))
                gx, gy = _curved_lerp(px, py + head_y_bias, tx, ty_c, k, arc_s)
                # Subtle mid-pan crane breath so face-to-face gliding feels buttery smooth!
                pan_dist = math.hypot(tx - px, ty - py)
                dip = min(0.26, pan_dist / 1600.0) * math.sin(math.pi * k)
                return gx, gy, max(1.15, tz - dip), cid
            hold_u = _clamp((t_s - t0) / max(0.05, t1 - t0), 0.0, 1.0)
            if bool(w.get("is_cold_open")):
                # Cold open starts tight on the waving citizen, then begins a gentle cinematic pull-back.
                z_live = tz * (1.02 - 0.06 * _smootherstep(hold_u))
            else:
                z_live = tz * (0.985 + 0.035 * _smootherstep(hold_u))
            return tx, ty_c, z_live, cid

        # Smooth C2 curved zoom-in ramp right before an unchained callout window
        prev_chained = int(w.get("chained_from", -1)) >= 0
        if (not prev_chained) and t0 > 0.0 and (t0 - ease_in_s) <= t_s < t0:
            k = _smootherstep((t_s - (t0 - ease_in_s)) / max(0.01, ease_in_s))
            cx, cy = _curved_lerp(base_cx, base_cy, tx, ty_c, k, arc_s)
            z = base_zoom + (tz - base_zoom) * k
            return cx, cy, z, (cid if k >= 0.55 else -1)

        # Smooth C2 curved zoom-out ramp right after a non-chained callout window
        next_chains_me = (idx + 1 < len(windows)) and int(windows[idx + 1].get("chained_from", -1)) == cid
        if (not next_chains_me) and t1 < t_s <= (t1 + ease_out_s):
            k_out = _smootherstep((t_s - t1) / max(0.01, ease_out_s))
            k = 1.0 - k_out
            cx, cy = _curved_lerp(base_cx, base_cy, tx, ty_c, k, -arc_s)
            z = base_zoom + (tz - base_zoom) * k
            return cx, cy, z, (cid if k >= 0.45 else -1)

    return base_cx, base_cy, base_zoom, -1


def _sample_camera(t_s: float, waypoints: list[dict[str, Any]]) -> tuple[float, float, float, dict[str, Any]]:
    """Cinematic camera sampler: curved Bezier C2 smootherstep pans + crane zoom breath + gentle Ken Burns drift.

    Preserves exact legacy cubic pan & rock-steady 1% hold behavior for minimal waypoints lacking curve/drift metadata.
    """
    if not waypoints:
        return PLAZA_X, PLAZA_Y, 1.15, {}
    n = len(waypoints)
    for idx, wp in enumerate(waypoints):
        ts = float(wp["t_start"])
        te = float(wp["t_end"])
        if t_s <= te or idx == n - 1:
            span = max(0.001, te - ts)
            elapsed = _clamp(t_s - ts, 0.0, span)
            has_cinema = ("curve_arc" in wp) or ("drift_x" in wp) or ("zoom_delta" in wp)
            tgt_x = float(wp["target_x"])
            tgt_y = float(wp["target_y"])
            tgt_z = float(wp["zoom"])

            if not has_cinema:
                # Legacy deterministic mode (exact midpoint & rock-steady hold for existing unit tests).
                if idx > 0:
                    raw_trans = float(wp.get("t_arrive", ts + 0.40)) - ts
                    trans_s = min(_clamp(raw_trans, 0.22, 0.44), span * 0.45)
                else:
                    trans_s = 0.0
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
                return cx, cy, _clamp(zm, 0.86, 2.55), wp

            # Smooth C2 curved Bezier cinematography with crane zoom breath & subtle Ken Burns drift!
            drift_x = float(wp.get("drift_x", 0.0))
            drift_y = float(wp.get("drift_y", 0.0))
            zoom_delta = float(wp.get("zoom_delta", 0.04))
            curve_arc = float(wp.get("curve_arc", 0.0))
            start_x = tgt_x - drift_x * 0.5
            start_y = tgt_y - drift_y * 0.5

            if idx > 0:
                raw_trans = float(wp.get("t_arrive", ts + 0.65)) - ts
                trans_s = min(_clamp(max(raw_trans, 0.56), 0.48, 0.86), span * 0.42)
            else:
                trans_s = 0.0

            if idx > 0 and elapsed < trans_s:
                prev = waypoints[idx - 1]
                prev_dx = float(prev.get("drift_x", 0.0))
                prev_dy = float(prev.get("drift_y", 0.0))
                prev_zd = float(prev.get("zoom_delta", 0.01))
                px_end = float(prev["target_x"]) + prev_dx * 0.5
                py_end = float(prev["target_y"]) + prev_dy * 0.5
                pz_end = float(prev["zoom"]) * (1.0 + prev_zd)

                e = _smootherstep(elapsed / max(0.001, trans_s))
                dx = start_x - px_end
                dy = start_y - py_end
                dist = math.hypot(dx, dy)
                if dist > 20.0 and abs(curve_arc) > 1e-4:
                    arc_px = _clamp(dist * curve_arc, -175.0, 175.0)
                    inv_d = 1.0 / dist
                    cpx = 0.5 * (px_end + start_x) - dy * inv_d * arc_px
                    cpy = 0.5 * (py_end + start_y) + dx * inv_d * arc_px
                    om = 1.0 - e
                    cx = om * om * px_end + 2.0 * om * e * cpx + e * e * start_x
                    cy = om * om * py_end + 2.0 * om * e * cpy + e * e * start_y
                else:
                    cx = px_end + dx * e
                    cy = py_end + dy * e
                # Gentle mid-pan crane pull-back on long sweeps so movement across the island feels fluid!
                crane_dip = (min(0.15, dist / 2400.0) * math.sin(math.pi * e)) if dist > 180.0 else 0.0
                zm = pz_end + (tgt_z - pz_end) * e - crane_dip
            else:
                hold_u = _clamp((elapsed - trans_s) / max(0.001, span - trans_s), 0.0, 1.0)
                he = _smootherstep(hold_u)
                cx = start_x + drift_x * he
                cy = start_y + drift_y * he
                zm = tgt_z * (1.0 + zoom_delta * he)
            return cx, cy, _clamp(zm, 0.86, 2.55), wp
    last = waypoints[-1]
    return float(last["target_x"]), float(last["target_y"]), _clamp(float(last["zoom"]) * 1.01, 0.86, 2.55), last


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
    season_len = int(plan.get("season_length") or (70 if season == 1 else (35 if season == 2 else 49)))
    day = int(plan.get("day", 1))
    year_lbl = str(plan.get("year_label") or "9,050 BC")
    era = str(plan.get("era") or "Cave Era").upper()
    pop = int(plan.get("total_population", 0))
    ms = plan.get("next_milestone") or {"current": pop, "target": 10, "label": "Stone Circle"}
    ms_cur = int(ms.get("current", pop))
    ms_tgt = max(1, int(ms.get("target", 10)))
    ms_lbl = str(ms.get("label") or "Landmark").upper()

    # Main top glass HUD panel (drop `S1` on Season 1; prepend `S{season} • ` only in Season 2+)
    draw.rounded_rectangle((42, 86, OUT_W - 42, 244), radius=28, fill=(14, 18, 24, 214), outline=(*accent, 218), width=3)
    header = format_hud_header(season=season, day=day, season_len=season_len, year_label=year_lbl, era=era)
    title_font = fonts["hud_title"]
    hw, _ = _measure_text(draw, header, title_font)
    if hw > (OUT_W - 132) and "hud_title_sm" in fonts:
        title_font = fonts["hud_title_sm"]
    draw.text((OUT_W // 2, 124), header, fill=(255, 250, 236), font=title_font, anchor="mm")

    vote = plan.get("active_vote") or {}
    if day == 1 and season == 1:
        vote_str = "UNLOCK: DAY 2 FIRE"
    else:
        vote_str = f"VOTE: {vote.get('option_a', '#FARM')} vs {vote.get('option_b', '#FORT')}"
    pop_str = f"POP: {pop}" if season <= 1 else f"POP: {pop}  •  {season_name.split()[0].upper()}"
    draw.text((76, 166), pop_str, fill=accent, font=fonts["hud_sub"], anchor="lm")
    draw.text((OUT_W - 76, 166), vote_str, fill=(255, 224, 128) if (day == 1 and season == 1) else (224, 238, 255), font=fonts["hud_sub"], anchor="rm")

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


def _build_framed_mascot_medallion(
    portrait_rgba: Image.Image,
    mood_rgb: tuple[int, int, int],
    *,
    diameter: int = 132,
    pad: int = 24,
    speaking: bool = False,
) -> Image.Image:
    """Pre-bakes a crisp 2x-supersampled circular narrator medallion with soft outer glow & drop shadow."""
    ss = 2
    canvas_d = (diameter + pad * 2) * ss
    c = canvas_d // 2
    r = (diameter * ss) // 2
    card = Image.new("RGBA", (canvas_d, canvas_d), (0, 0, 0, 0))

    # 1. Soft dark drop shadow underneath the medallion.
    shadow = Image.new("RGBA", (canvas_d, canvas_d), (0, 0, 0, 0))
    sd = ImageDraw.Draw(shadow, "RGBA")
    s_off_y = 6 * ss
    s_pad = 4 * ss
    sd.ellipse((c - r - s_pad, c - r - s_pad + s_off_y, c + r + s_pad, c + r + s_pad + s_off_y), fill=(6, 8, 14, 175))
    shadow = shadow.filter(ImageFilter.GaussianBlur(radius=6 * ss))
    card.alpha_composite(shadow)

    # 2. Animated mood-tinted outer halo glow (stronger while actively speaking).
    glow = Image.new("RGBA", (canvas_d, canvas_d), (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow, "RGBA")
    g_expand = (11 if speaking else 6) * ss
    g_alpha = 185 if speaking else 95
    gd.ellipse((c - r - g_expand, c - r - g_expand, c + r + g_expand, c + r + g_expand), fill=(*mood_rgb, g_alpha))
    glow = glow.filter(ImageFilter.GaussianBlur(radius=(9 if speaking else 6) * ss))
    card.alpha_composite(glow)

    # 3. Solid dark backing disc & outer crisp chocolate outline ring.
    draw = ImageDraw.Draw(card, "RGBA")
    outer_w = 5 * ss
    draw.ellipse((c - r - outer_w, c - r - outer_w, c + r + outer_w, c + r + outer_w), fill=(22, 16, 12, 248))

    # 4. Circular anti-aliased portrait clipped inside the inner border.
    inner_d = (diameter - 6) * ss
    inner_r = inner_d // 2
    face = portrait_rgba.convert("RGBA").resize((inner_d, inner_d), Image.Resampling.LANCZOS)
    mask = Image.new("L", (inner_d, inner_d), 0)
    ImageDraw.Draw(mask).ellipse((0, 0, inner_d - 1, inner_d - 1), fill=255)
    # Intersect existing alpha with circular clip so edges are pristine.
    src_a = face.getchannel("A")
    combined_a = Image.fromarray(np.minimum(np.asarray(src_a), np.asarray(mask)).astype(np.uint8))
    face.putalpha(combined_a)
    card.paste(face, (c - inner_r, c - inner_r), face)

    # 5. Crisp vibrant mood ring + delicate inner warm highlight.
    ring_col = tuple(min(255, int(ch * (1.06 if speaking else 0.92))) for ch in mood_rgb)
    draw.ellipse((c - r, c - r, c + r, c + r), outline=(*ring_col, 255), width=4 * ss)
    draw.ellipse(
        (c - inner_r, c - inner_r, c + inner_r, c + inner_r),
        outline=(255, 248, 224, 105 if speaking else 55),
        width=max(1, ss),
    )

    out_size = diameter + pad * 2
    return card.resize((out_size, out_size), Image.Resampling.LANCZOS)


_CHIBI_INK = (30, 27, 24, 255)  # #1E1B18 chunky outline matching map citizens & Milo
_MICRO_SNOW_WORDS = frozenset({
    "freezing", "frozen", "ice", "icy", "snow", "snowy", "cold", "winter", "frost", "blizzard", "chill", "glacier",
})
_MICRO_CROWN_WORDS = frozenset({
    "king", "queen", "emperor", "leader", "crown", "crowns", "richest", "gold", "wealth", "throne",
    "empire", "champion", "victory", "won", "legend", "legends", "ahead", "rivalry", "og", "badge", "top", "first",
})
_MICRO_DENY_WORDS = frozenset({
    "denied", "rejected", "blocked", "wait", "rule", "strict", "zero", "empty", "never", "nobody",
    "war", "clash", "battle", "raiders", "attack", "meteor", "volcano", "plague", "flood", "crisis", "destroyed",
})
_MICRO_SPARK_WORDS = frozenset({
    "milo", "timekeeper", "fire", "spark", "jump", "jumping", "history", "era", "eras", "space", "rocket",
    "moon", "build", "built", "spawn", "spawns", "comment", "follow", "welcome", "magic", "upgrade", "done", "future",
})


def _compute_audio_amplitude_envelope(mp3_path: Path, total_frames: int, fps: int = FPS) -> np.ndarray | None:
    """Decodes voiceover MP3 to 8kHz mono PCM via FFmpeg and computes a normalized `[0..1]` per-frame RMS envelope."""
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg or total_frames <= 0 or not mp3_path.is_file():
        return None
    sr = 8000
    try:
        res = subprocess.run(
            [ffmpeg, "-hide_banner", "-loglevel", "error", "-i", str(_safe_path(mp3_path)), "-f", "s16le", "-ac", "1", "-ar", str(sr), "pipe:1"],
            capture_output=True,
            check=True,
            timeout=30,
        )
        raw = np.frombuffer(res.stdout, dtype=np.int16).astype(np.float32) / 32768.0
        if raw.size < 64:
            return None
        spf = max(1, sr // max(1, int(fps)))
        env = np.zeros(total_frames, dtype=np.float32)
        for fi in range(total_frames):
            s0 = fi * spf
            if s0 >= raw.size:
                break
            seg = raw[s0:min(raw.size, s0 + spf)]
            env[fi] = float(math.sqrt(float(np.mean(seg * seg))))
        peak = float(np.percentile(env[env > 0.004], 92)) if np.any(env > 0.004) else 0.0
        if peak <= 1e-4:
            return None
        norm = np.clip(env / peak, 0.0, 1.0)
        if norm.size >= 3:
            sm = norm.copy()
            sm[1:-1] = 0.25 * norm[:-2] + 0.55 * norm[1:-1] + 0.20 * norm[2:]
            norm = sm
        return norm
    except Exception:
        return None


_MILO_SHOCK_WORDS = frozenset({
    "freezing", "empty", "zero", "whoa", "wait", "blast", "boom", "meteor", "volcano", "plague",
    "war", "clash", "raiders", "crisis", "emergency", "chaos", "attack", "destroyed", "flood",
    "wild", "insane", "explode", "liftoff", "launch", "alert", "struck", "disaster", "earthquake",
    "blaze", "famine", "freeze", "collapsed", "shattered", "panic", "shocking",
})
_MILO_SMUG_WORDS = frozenset({
    "strict", "rule", "rules", "nothing", "before", "denied", "rejected", "blocked", "nope",
    "sorry", "nice", "try", "until", "claim", "permanent", "badge", "crown", "richest", "king",
    "emperor", "queen", "legend", "rival", "beat", "steal", "dare", "watch", "throne", "boss",
    "power", "impossible", "nope", "dominates", "overtook", "leads", "stealing",
})
_MILO_HAPPY_WORDS = frozenset({
    "milo", "timekeeper", "jumping", "history", "fire", "done", "welcome", "built", "comment",
    "follow", "tomorrow", "spark", "spawn", "spawns", "peace", "golden", "space", "moon",
    "era", "eras", "powered", "unlocked", "celebrate", "festival", "thriving", "booming",
})

_MILO_ALL_EXPRESSIONS: tuple[str, ...] = (
    "idle", "idle_blink", "talking_half", "talking", "talking_o",
    "smug", "smug_talk", "smug_o",
    "shocked", "shocked_closed", "shocked_wide",
)


def _graft_mouth_patch(base_face: Image.Image, mouth_src: Image.Image) -> Image.Image:
    """Seamlessly grafts Milo's painted mouth oval from `mouth_src` onto `base_face` using a cosine-feathered mask."""
    w, h = base_face.size
    src_im = mouth_src if mouth_src.size == (w, h) else mouth_src.resize((w, h), Image.Resampling.LANCZOS)
    b_arr = np.asarray(base_face, dtype=np.float32)
    s_arr = np.asarray(src_im, dtype=np.float32)
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    cx, cy = w * 0.500, h * 0.692
    rx, ry = w * 0.165, h * 0.088
    r = np.hypot((xx - cx) / rx, (yy - cy) / ry)
    t = np.clip((1.0 - r) / 0.34, 0.0, 1.0)
    mask = (0.5 - 0.5 * np.cos(t * math.pi))[..., None]
    out = b_arr.copy()
    out[..., :3] = b_arr[..., :3] * (1.0 - mask) + s_arr[..., :3] * mask
    return Image.fromarray(np.clip(out, 0, 255).astype(np.uint8))


def _make_half_open_mouth(idle_face: Image.Image, talk_face: Image.Image) -> Image.Image:
    """Builds a painted half-open jaw intermediate by vertically squashing `talk_face`'s lip region anchored at upper lip."""
    w, h = idle_face.size
    t_im = talk_face if talk_face.size == (w, h) else talk_face.resize((w, h), Image.Resampling.LANCZOS)
    t_arr = np.asarray(t_im, dtype=np.float32)
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    y_lip = h * 0.638
    # Compress lower jaw upward 0.62x toward upper lip so teeth/dark cavity/tongue peek halfway open with clean chin below.
    src_y = np.where(yy >= y_lip, y_lip + (yy - y_lip) * 1.56, yy)
    src_y = np.clip(src_y, 0.0, float(h - 1) - 1e-4)
    iy0 = src_y.astype(np.int32)
    iy1 = iy0 + 1
    fy = (src_y - iy0)[..., None]
    ix = xx.astype(np.int32)
    squashed = t_arr[iy0, ix] * (1.0 - fy) + t_arr[iy1, ix] * fy
    sq_im = Image.fromarray(np.clip(squashed, 0, 255).astype(np.uint8))
    return _graft_mouth_patch(idle_face, sq_im)


def _make_blink_face(base_face: Image.Image) -> Image.Image:
    """Synthesizes a natural soft closed-eye blink matching the exact era's warm skin lighting."""
    w, h = base_face.size
    arr = np.asarray(base_face, dtype=np.float32)
    # Sample clean bridge-of-nose skin tone right between Milo's eyes so lighting matches Cave/Medieval/Cyber/Space!
    sy0, sy1 = max(0, int(h * 0.45)), min(h, int(h * 0.51))
    sx0, sx1 = max(0, int(w * 0.46)), min(w, int(w * 0.54))
    skin = np.median(arr[sy0:sy1, sx0:sx1, :3].reshape(-1, 3), axis=0)
    skin_lid = np.clip(skin * 0.96, 0, 255)

    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    eye_mask = np.zeros((h, w), dtype=np.float32)
    for ecx_r in (0.318, 0.682):
        ecx, ecy = w * ecx_r, h * 0.526
        erx, ery = w * 0.108, h * 0.096
        r = np.hypot((xx - ecx) / erx, (yy - ecy) / ery)
        t = np.clip((1.0 - r) / 0.28, 0.0, 1.0)
        eye_mask = np.maximum(eye_mask, 0.5 - 0.5 * np.cos(t * math.pi))

    out = arr.copy()
    m3 = eye_mask[..., None]
    out[..., :3] = arr[..., :3] * (1.0 - m3) + skin_lid[None, None, :] * m3
    im_out = Image.fromarray(np.clip(out, 0, 255).astype(np.uint8))
    d = ImageDraw.Draw(im_out, "RGBA")
    lw = max(3, int(round(w * 0.028)))
    for ecx_r in (0.318, 0.682):
        ecx, ecy = w * ecx_r, h * 0.532
        arx, ary = w * 0.074, h * 0.036
        # Soft dark espresso curved closed-eye blink arc + subtle happy upward curve
        d.arc((ecx - arx, ecy - ary, ecx + arx, ecy + ary), 12, 168, fill=(52, 30, 22, 248), width=lw)
    return im_out


def _count_syllables_rough(tok: str) -> int:
    """Fast heuristic syllable count (`'completely'->3`, `'Milo'->2`, `'fire'->1`) for lively lip-flap cadence."""
    clean = re.sub(r"[^a-z]", "", tok.lower())
    if not clean:
        return 1
    groups = re.findall(r"[aeiouy]+", clean)
    n = len(groups)
    if clean.endswith("e") and not clean.endswith(("le", "ye", "ee", "oe")) and n > 1:
        n -= 1
    return max(1, min(5, n))


def load_mascot_pack(era_index: int, *, diameter: int = 132, pad: int = 24) -> dict[str, Any] | None:
    """Loads Milo's 4-pose RGBA era pack (`assets/mascot/era_X_*`) and pre-bakes 11 painted lip-sync & emotion medallions."""
    if not MASCOT_DIR.is_dir():
        return None
    clamped = max(0, min(len(MASCOT_ERA_DIRS) - 1, int(era_index)))
    chosen_dir: Path | None = None
    chosen_key = MASCOT_ERA_DIRS[clamped]
    for idx in range(clamped, -1, -1):
        cand_key = MASCOT_ERA_DIRS[idx]
        cand_dir = _safe_path(MASCOT_DIR / cand_key)
        if (cand_dir / "idle.png").is_file() and (cand_dir / "talking.png").is_file():
            chosen_dir = cand_dir
            chosen_key = cand_key
            break
    if chosen_dir is None:
        return None

    base_faces: dict[str, Image.Image] = {}
    for mood in ("idle", "talking", "smug", "shocked"):
        p = _safe_path(chosen_dir / f"{mood}.png")
        if p.is_file():
            with Image.open(p) as im:
                base_faces[mood] = im.convert("RGBA")
    if "idle" not in base_faces or "talking" not in base_faces:
        return None
    f_idle = base_faces["idle"]
    f_talk = base_faces["talking"]
    f_smug = base_faces.get("smug", f_idle)
    f_shock = base_faces.get("shocked", f_talk)

    # Pre-compose 11 zero-seam hand-painted expressions (3 eye emotions x closed/half/wide/O mouths + natural blink)!
    raw_faces: dict[str, Image.Image] = {
        "idle": f_idle,
        "idle_blink": _make_blink_face(f_idle),
        "talking_half": _make_half_open_mouth(f_idle, f_talk),
        "talking": f_talk,
        "talking_o": _graft_mouth_patch(f_idle, f_shock),
        "smug": f_smug,
        "smug_talk": _graft_mouth_patch(f_smug, f_talk),
        "smug_o": _graft_mouth_patch(f_smug, f_shock),
        "shocked": f_shock,
        "shocked_closed": _graft_mouth_patch(f_shock, f_idle),
        "shocked_wide": _graft_mouth_patch(f_shock, f_talk),
    }

    active_medals: dict[str, Image.Image] = {}
    rest_medals: dict[str, Image.Image] = {}
    for mood, face_img in raw_faces.items():
        if mood.startswith("talking"):
            col = GOLD_HIGHLIGHT  # #FFD54F cohesive gold accent matching high-contrast gold captions
        elif mood.startswith("smug"):
            col = MASCOT_MOOD_COLORS.get("smug", (255, 198, 72))
        elif mood.startswith("shocked"):
            col = MASCOT_MOOD_COLORS.get("shocked", (255, 92, 92))
        else:
            col = MASCOT_MOOD_COLORS.get("idle", (212, 192, 138))
        active_medals[mood] = _build_framed_mascot_medallion(face_img, col, diameter=diameter, pad=pad, speaking=True)
        rest_medals[mood] = _build_framed_mascot_medallion(face_img, col, diameter=diameter, pad=pad, speaking=False)

    return {
        "era_key": chosen_key,
        "character": "milo",
        "diameter": diameter,
        "pad": pad,
        "active": active_medals,
        "rest": rest_medals,
    }


def _resolve_mascot_state(
    t_s: float,
    speech_dur: float,
    word_events: list[dict[str, Any]],
    mood_cues: list[dict[str, Any]],
    *,
    voice_amp: float | None = None,
) -> tuple[str, str, bool]:
    """Returns `(sprite_mood, ring_mood, is_speaking)` for solo Milo with true syllable lip-sync, natural blinking & dynamic emotions."""
    t_norm = _clamp(t_s / max(0.5, speech_dur), 0.0, 1.0)
    beat_mood = "talking"
    for cue in mood_cues or ():
        if float(cue.get("t_norm", 0.0)) <= t_norm <= float(cue.get("t_end_norm", 1.0)) + 1e-6:
            cand = str(cue.get("mood") or "talking").lower()
            if cand in MASCOT_MOOD_COLORS:
                beat_mood = cand
            break

    active_word: dict[str, Any] | None = None
    recent_eye_mood: str | None = None
    for w in word_events or ():
        ws = float(w.get("start", 0.0))
        we = float(w.get("end", ws))
        if ws - 0.025 <= t_s <= we + 0.025 and active_word is None:
            active_word = w
        # Keep brief emotional eye reaction across `[-0.06s .. +0.42s]` around expressive words so eyes never feel static!
        if ws - 0.06 <= t_s <= we + 0.42:
            wt = re.sub(r"[^a-z]", "", str(w.get("text") or "").lower())
            if wt in _MILO_SMUG_WORDS:
                recent_eye_mood = "smug"
            elif wt in _MILO_SHOCK_WORDS:
                recent_eye_mood = "shocked"
            elif wt in _MILO_HAPPY_WORDS:
                recent_eye_mood = "happy"
        if ws > t_s + 0.08:
            break

    # Resolve upper-face eye/brow emotion (`happy`, `smug`, or `shocked`).
    if recent_eye_mood is not None:
        eye_mood = recent_eye_mood
    elif beat_mood == "shocked":
        eye_mood = "shocked"
    elif beat_mood == "smug":
        eye_mood = "smug"
    else:
        eye_mood = "happy"

    ring_mood = "shocked" if eye_mood == "shocked" else ("smug" if eye_mood == "smug" else "talking")

    if voice_amp is not None:
        amp = float(voice_amp)
        is_speaking = amp >= 0.085 or (active_word is not None and amp >= 0.045)
    else:
        amp = 0.65 if active_word is not None else 0.0
        is_speaking = active_word is not None

    # Natural periodic blink every ~3.45s for 0.11s (on happy bright eyes so shocked/smug expressions stay punchy).
    in_blink = (eye_mood == "happy") and (t_s > 0.55) and ((t_s % 3.45) < 0.11)

    if not is_speaking:
        if eye_mood == "shocked":
            return ("shocked_closed", "shocked", False)
        if eye_mood == "smug":
            return ("smug", "smug", False)
        return ("idle_blink" if in_blink else "idle", "idle", False)

    # Determine mouth viseme (`closed`, `half`, `wide`, or `round_o`) synced to word syllables AND real voiceover RMS!
    raw_txt = str((active_word or {}).get("text") or "")
    tok_clean = re.sub(r"[^a-z]", "", raw_txt.lower())
    viseme = "wide"
    if active_word is not None:
        ws = float(active_word.get("start", 0.0))
        we = float(active_word.get("end", ws))
        wdur = max(0.08, we - ws)
        u_word = _clamp((t_s - ws) / wdur, 0.0, 0.999)
        n_syl = _count_syllables_rough(tok_clean)
        # Keep syllables readable at 30fps (~0.13s+ per lip flap cycle).
        max_syl = max(1, int(round(wdur / 0.13)))
        n_cycles = max(1, min(n_syl, max_syl))
        cyc_pos = u_word * n_cycles
        syl_idx = int(cyc_pos)
        sub = cyc_pos - syl_idx

        vowel_groups = re.findall(r"[aeiouy]+", tok_clean)
        cur_vg = vowel_groups[syl_idx % len(vowel_groups)] if vowel_groups else ""
        is_round = any(ch in cur_vg for ch in ("o", "u")) or ("w" in tok_clean and len(tok_clean) <= 5)

        if (voice_amp is not None and amp < 0.095) or sub < 0.14 or sub > 0.86:
            viseme = "closed"
        elif sub < 0.27 or sub > 0.73 or (voice_amp is not None and amp < 0.22):
            viseme = "half"
        elif is_round and not (voice_amp is not None and amp > 0.88):
            viseme = "round_o"
        else:
            viseme = "wide"
    else:
        # Speaking amplitude outside exact word bounds (e.g. breath / exclamation tail): oscillate smoothly at ~6.5 Hz.
        osc = 0.5 + 0.5 * math.sin(t_s * 41.0)
        if amp < 0.11 or osc < 0.24:
            viseme = "closed"
        elif amp < 0.28 or osc < 0.52:
            viseme = "half"
        else:
            viseme = "wide"

    if eye_mood == "shocked":
        if viseme == "closed":
            return ("shocked_closed", "shocked", True)
        if viseme in ("round_o", "half"):
            return ("shocked", "shocked", True)
        return ("shocked_wide", "shocked", True)
    if eye_mood == "smug":
        if viseme == "closed":
            return ("smug", "smug", True)
        if viseme == "round_o":
            return ("smug_o", "smug", True)
        return ("smug_talk", "smug", True)
    # Happy / default eyes
    if viseme == "closed":
        return ("idle_blink" if in_blink else "idle", "talking", True)
    if viseme == "half":
        return ("talking_half", "talking", True)
    if viseme == "round_o":
        return ("talking_o", "talking", True)
    return ("talking", "talking", True)


def _resolve_micro_icon(
    t_s: float,
    word_events: list[dict[str, Any]],
    ring_mood: str,
    *,
    is_snowy: bool = False,
    denied_active: bool = False,
) -> str | None:
    """Picks a reactive floating micro-icon (`snow`, `crown`, `deny`, `spark`) near Milo's portrait frame."""
    recent_tok = ""
    for w in word_events or ():
        ws = float(w.get("start", 0.0))
        we = float(w.get("end", ws))
        if ws - 0.12 <= t_s <= we + 0.85:
            tok = re.sub(r"[^a-z]", "", str(w.get("text") or "").lower())
            if tok in _MICRO_DENY_WORDS or tok in _MICRO_CROWN_WORDS or tok in _MICRO_SNOW_WORDS or tok in _MICRO_SPARK_WORDS:
                recent_tok = tok
    if recent_tok in _MICRO_DENY_WORDS:
        return None if denied_active else "deny"
    if recent_tok in _MICRO_CROWN_WORDS or ring_mood == "smug":
        return "crown"
    if recent_tok in _MICRO_SNOW_WORDS:
        return "snow"
    if recent_tok in _MICRO_SPARK_WORDS:
        return "spark"
    if is_snowy and t_s < 4.5:
        return "snow"
    if ring_mood == "shocked" and not denied_active:
        return "deny"
    return "spark"


def _draw_mascot_micro_icon(draw_ui: ImageDraw.ImageDraw, icon: str, ix: float, iy: float, t_s: float) -> None:
    """Draws a crisp hand-inked procedural vector micro-icon badge (snow/spark/deny/crown) beside Milo's circular frame."""
    bob = -3.2 * math.sin(t_s * 5.2)
    cy = iy + bob
    r = 18.0
    rim_map = {
        "snow": (146, 234, 255),
        "crown": GOLD_HIGHLIGHT,
        "deny": (255, 84, 88),
        "spark": (255, 224, 104),
    }
    rim = rim_map.get(icon, GOLD_HIGHLIGHT)
    draw_ui.ellipse((ix - r, cy - r + 3, ix + r, cy + r + 3), fill=(0, 0, 0, 120))
    draw_ui.ellipse((ix - r, cy - r, ix + r, cy + r), fill=(18, 22, 32, 238), outline=(*rim, 250), width=3)
    draw_ui.ellipse((ix - r - 1.5, cy - r - 1.5, ix + r + 1.5, cy + r + 1.5), outline=(30, 27, 24, 235), width=2)

    if icon == "snow":
        col = (178, 242, 255, 255)
        for deg in (0, 60, 120):
            a = math.radians(deg)
            dx, dy = math.cos(a) * 10.5, math.sin(a) * 10.5
            draw_ui.line((ix - dx, cy - dy, ix + dx, cy + dy), fill=col, width=2)
            for sgn in (-1.0, 1.0):
                bx, by = ix + sgn * dx * 0.64, cy + sgn * dy * 0.64
                for d_off in (-42, 42):
                    ab = math.radians(deg + d_off)
                    draw_ui.line((bx, by, bx - sgn * math.cos(ab) * 3.6, by - sgn * math.sin(ab) * 3.6), fill=col, width=2)
        draw_ui.ellipse((ix - 2.4, cy - 2.4, ix + 2.4, cy + 2.4), fill=(242, 252, 255, 255))
    elif icon == "crown":
        pts = [
            (ix - 10, cy + 7), (ix - 11, cy - 4), (ix - 5, cy + 1),
            (ix, cy - 8), (ix + 5, cy + 1), (ix + 11, cy - 4), (ix + 10, cy + 7),
        ]
        draw_ui.polygon(pts, fill=(255, 213, 79, 255), outline=(30, 27, 24, 250), width=2)
        draw_ui.ellipse((ix - 2.3, cy + 1.2, ix + 2.3, cy + 5.8), fill=(232, 48, 62, 255))
    elif icon == "deny":
        draw_ui.line((ix - 8.5, cy - 8.5, ix + 8.5, cy + 8.5), fill=(30, 27, 24, 245), width=7)
        draw_ui.line((ix + 8.5, cy - 8.5, ix - 8.5, cy + 8.5), fill=(30, 27, 24, 245), width=7)
        draw_ui.line((ix - 8.0, cy - 8.0, ix + 8.0, cy + 8.0), fill=(255, 76, 82, 255), width=4)
        draw_ui.line((ix + 8.0, cy - 8.0, ix - 8.0, cy + 8.0), fill=(255, 76, 82, 255), width=4)
    else:
        pulse = 0.88 + 0.16 * abs(math.sin(t_s * 6.5))
        s1 = 9.5 * pulse
        star1 = [
            (ix - 2, cy - s1), (ix + 0.8, cy - 2.6), (ix - 2 + s1, cy), (ix + 0.8, cy + 2.6),
            (ix - 2, cy + s1), (ix - 4.8, cy + 2.6), (ix - 2 - s1, cy), (ix - 4.8, cy - 2.6),
        ]
        draw_ui.polygon(star1, fill=(255, 224, 92, 255), outline=(30, 27, 24, 210), width=1)
        sx2, sy2, s2 = ix + 7.5, cy - 6.8, 4.4
        star2 = [(sx2, sy2 - s2), (sx2 + 1.4, sy2 - 1.4), (sx2 + s2, sy2), (sx2 + 1.4, sy2 + 1.4), (sx2, sy2 + s2), (sx2 - 1.4, sy2 + 1.4), (sx2 - s2, sy2), (sx2 - 1.4, sy2 - 1.4)]
        draw_ui.polygon(star2, fill=(255, 252, 232, 255))


def _draw_narrator_badge(
    frame: Image.Image,
    draw_ui: ImageDraw.ImageDraw,
    t_s: float,
    speech_dur: float,
    word_events: list[dict[str, Any]],
    mood_cues: list[dict[str, Any]],
    mascot_pack: dict[str, Any],
    fonts: dict[str, Any],
    narrator_name: str = "MILO",
    *,
    voice_amp: float | None = None,
    is_snowy: bool = False,
    denied_active: bool = False,
) -> None:
    """Composites Milo's lip-synced, emotion-animated era portrait medallion + micro-icon in the upper-right safe zone."""
    sprite_mood, ring_mood, is_speaking = _resolve_mascot_state(
        t_s, speech_dur, word_events, mood_cues, voice_amp=voice_amp,
    )
    bank = mascot_pack["active"] if is_speaking else mascot_pack["rest"]
    medallion = bank.get(sprite_mood) or bank.get("idle")
    if medallion is None:
        return

    diameter = int(mascot_pack["diameter"])
    pad = int(mascot_pack["pad"])
    # Docked cleanly in upper-right safe zone `(OUT_W - 102, 434)` below `@CommentCiv` / event banner —
    # completely clear of bottom-left YT Shorts/IG Reels UI danger zone, captions, Day 1 PiP & RPG Shoutout Card.
    cx = float(OUT_W - 102)
    amp_scale = float(voice_amp) if voice_amp is not None else (0.72 if is_speaking else 0.0)
    bob_y = -(1.8 + 4.2 * amp_scale) * abs(math.sin(t_s * 14.5)) if is_speaking else -0.8 * math.sin(t_s * 2.4)
    if t_s < 0.24:
        ent = _ease_in_out_cubic(_clamp(t_s / 0.24, 0.0, 1.0))
        bob_y -= (1.0 - ent) * 24.0
    cy = 434.0 + bob_y

    # Expressive subtle head-tilt sway while talking (snappier tilt on shocked/smug reactions) within 24px transparent pad.
    if is_speaking:
        if ring_mood == "shocked":
            tilt_deg = math.sin(t_s * 13.5) * (2.6 + 1.4 * amp_scale)
        elif ring_mood == "smug":
            tilt_deg = -2.2 + math.sin(t_s * 5.2) * 1.4
        else:
            tilt_deg = math.sin(t_s * 6.4) * (1.8 + 1.4 * amp_scale)
        draw_medal = medallion.rotate(tilt_deg, resample=Image.Resampling.BILINEAR, expand=False)
    else:
        draw_medal = medallion

    half_card = (diameter + pad * 2) * 0.5
    px = int(round(cx - half_card))
    py = int(round(cy - half_card))
    frame.paste(draw_medal, (px, py), draw_medal)

    micro = _resolve_micro_icon(t_s, word_events, ring_mood, is_snowy=is_snowy, denied_active=denied_active)
    if micro is not None:
        _draw_mascot_micro_icon(draw_ui, micro, cx - diameter * 0.43, cy - diameter * 0.36, t_s)

    accent = GOLD_HIGHLIGHT if (is_speaking and ring_mood == "talking") else MASCOT_MOOD_COLORS.get(ring_mood, GOLD_HIGHLIGHT)
    pill_w = 104.0
    pill_h = 26.0
    px0 = cx - pill_w * 0.5
    py0 = cy + diameter * 0.5 - 11.0
    draw_ui.rounded_rectangle(
        (px0, py0, px0 + pill_w, py0 + pill_h),
        radius=13,
        fill=(14, 18, 26, 244),
        outline=(*accent, 255 if is_speaking else 175),
        width=2,
    )
    label_txt = _ascii_safe_ui(str(narrator_name or "MILO").upper())[:8]
    draw_ui.text(
        (px0 + 15.0, py0 + pill_h * 0.5 + 0.5),
        label_txt,
        fill=(255, 250, 228, 255) if is_speaking else (224, 218, 198, 228),
        font=fonts["mascot_name"],
        anchor="lm",
    )
    bar_x0 = px0 + pill_w - 27.0
    bar_mid_y = py0 + pill_h * 0.5
    for bi, phase in enumerate((0.0, 1.7, 3.3)):
        if is_speaking:
            bh = 2.6 + (3.2 + 5.2 * amp_scale) * abs(math.sin(t_s * 18.0 + phase))
        else:
            bh = 1.8
        bx = bar_x0 + bi * 6.0
        draw_ui.rounded_rectangle(
            (bx, bar_mid_y - bh, bx + 3.4, bar_mid_y + bh),
            radius=2,
            fill=(*accent, 255 if is_speaking else 125),
        )


def _find_denied_gag_events(word_events: list[dict[str, Any]], raw_script: str = "") -> list[dict[str, Any]]:
    """Finds exact millisecond timestamps where Milo triggers the Era-Accuracy `DENIED` visual gag."""
    events: list[dict[str, Any]] = []
    if not word_events:
        return events
    last_t = -9.0
    for i, ev in enumerate(word_events):
        tok = re.sub(r"[^a-z0-9]", "", str(ev.get("text") or "").lower())
        if tok in ("denied", "rejected", "blocked"):
            ws = float(ev.get("start", 0.0))
            if ws - last_t < 1.2:
                continue
            ctx_words = " ".join(
                re.sub(r"[^a-z0-9]", "", str(word_events[j].get("text") or "").lower())
                for j in range(max(0, i - 7), min(len(word_events), i + 4))
            )
            if any(k in ctx_words for k in ("car", "truck", "lambo", "ferrari")):
                item = "car"
            elif any(k in ctx_words for k in ("laser", "blaster", "nuke", "gun")):
                item = "laser"
            elif any(k in ctx_words for k in ("robot", "drone", "wifi", "phone", "computer")):
                item = "robot"
            else:
                item = "rocket"
            events.append({"t_start": ws, "duration": 0.94, "item": item})
            last_t = ws
    return events


def _draw_denied_gag_overlay(
    frame: Image.Image,
    draw_ui: ImageDraw.ImageDraw,
    t_s: float,
    gag_events: list[dict[str, Any]],
    fonts: dict[str, Any],
) -> None:
    """Pops a mini denied-item icon near Milo for ~0.94s with a bouncing diagonal red `X DENIED` stamp (1.35x -> 1.0x)."""
    active = None
    for ev in gag_events:
        ts = float(ev["t_start"])
        dur = float(ev.get("duration", 0.94))
        if ts - 0.14 <= t_s <= ts + dur:
            active = ev
            break
    if active is None:
        return

    ts = float(active["t_start"])
    dur = float(active.get("duration", 0.94))
    item = str(active.get("item") or "rocket")
    dt_card = t_s - (ts - 0.14)
    tot_card = dur + 0.14
    fade = _clamp(min(dt_card / 0.10, (tot_card - dt_card) / 0.14), 0.0, 1.0)
    card_pop = pop_in_scale(dt_card, 0.16) if dt_card < 0.16 else 1.0

    # Positioned cleanly just to the left of Milo's upper-right medallion (zero overlap w/ Shoutout Card or captions!).
    gx = float(OUT_W - 266)
    gy = 438.0
    bw = 132.0 * card_pop
    bh = 114.0 * card_pop
    x0, y0, x1, y1 = gx - bw * 0.5, gy - bh * 0.5, gx + bw * 0.5, gy + bh * 0.5
    draw_ui.rounded_rectangle((x0 + 4, y0 + 6, x1 + 4, y1 + 6), radius=18, fill=(8, 10, 16, int(155 * fade)))
    draw_ui.rounded_rectangle((x0, y0, x1, y1), radius=18, fill=(22, 26, 38, int(238 * fade)), outline=(238, 68, 62, int(242 * fade)), width=3)

    # Vector mini denied-item silhouette inside card
    s = card_pop
    a_i = int(255 * fade)
    out_c = (24, 20, 18, a_i)
    if item == "car":
        draw_ui.rounded_rectangle((gx - 32 * s, gy - 4 * s, gx + 32 * s, gy + 16 * s), radius=7, fill=(232, 68, 58, a_i), outline=out_c, width=2)
        draw_ui.polygon([(gx - 18 * s, gy - 4 * s), (gx - 10 * s, gy - 20 * s), (gx + 12 * s, gy - 20 * s), (gx + 22 * s, gy - 4 * s)], fill=(128, 224, 255, a_i), outline=out_c, width=2)
        for wx_c in (-18, 18):
            draw_ui.ellipse((gx + (wx_c - 8) * s, gy + 10 * s, gx + (wx_c + 8) * s, gy + 26 * s), fill=(42, 46, 54, a_i), outline=out_c, width=2)
    elif item == "robot":
        draw_ui.rounded_rectangle((gx - 22 * s, gy - 18 * s, gx + 22 * s, gy + 20 * s), radius=8, fill=(176, 194, 214, a_i), outline=out_c, width=2)
        draw_ui.line((gx, gy - 18 * s, gx, gy - 32 * s), fill=out_c, width=3)
        draw_ui.ellipse((gx - 5 * s, gy - 37 * s, gx + 5 * s, gy - 27 * s), fill=(82, 238, 255, a_i), outline=out_c, width=2)
        for ex_r in (-9, 9):
            draw_ui.ellipse((gx + (ex_r - 5) * s, gy - 8 * s, gx + (ex_r + 5) * s, gy + 2 * s), fill=(82, 238, 255, a_i), outline=out_c, width=1)
    elif item == "laser":
        draw_ui.rounded_rectangle((gx - 28 * s, gy - 10 * s, gx + 12 * s, gy + 8 * s), radius=6, fill=(142, 158, 178, a_i), outline=out_c, width=2)
        draw_ui.line((gx + 12 * s, gy - 1 * s, gx + 38 * s, gy - 1 * s), fill=(255, 78, 198, a_i), width=max(2, int(6 * s)))
    else:
        # Crisp tilted cartoon Space Rocket icon!
        draw_ui.polygon([(gx - 12 * s, gy + 10 * s), (gx - 26 * s, gy + 24 * s), (gx - 12 * s, gy - 4 * s)], fill=(228, 62, 52, a_i), outline=out_c, width=2)
        draw_ui.polygon([(gx + 12 * s, gy + 10 * s), (gx + 26 * s, gy + 24 * s), (gx + 12 * s, gy - 4 * s)], fill=(186, 46, 38, a_i), outline=out_c, width=2)
        draw_ui.polygon([(gx - 7 * s, gy + 18 * s), (gx, gy + 38 * s), (gx + 7 * s, gy + 18 * s)], fill=(255, 162, 38, a_i))
        draw_ui.rounded_rectangle((gx - 12 * s, gy - 20 * s, gx + 12 * s, gy + 18 * s), radius=6, fill=(242, 248, 255, a_i), outline=out_c, width=2)
        draw_ui.polygon([(gx - 12 * s, gy - 18 * s), (gx, gy - 40 * s), (gx + 12 * s, gy - 18 * s)], fill=(230, 62, 52, a_i), outline=out_c, width=2)
        draw_ui.ellipse((gx - 5 * s, gy - 10 * s, gx + 5 * s, gy), fill=(76, 234, 255, a_i), outline=out_c, width=2)

    # Diagonal red `X DENIED` stamp slamming over the icon synced right to `t_start` (`1.35x -> 1.0x` bounce!)
    dt_st = t_s - ts
    if dt_st >= -0.02:
        u_st = _clamp((dt_st + 0.02) / 0.18, 0.0, 1.0)
        # Fast slam from 1.35x down to 1.0x with subtle settle overshoot
        if u_st < 0.72:
            st_scale = 1.35 - 0.39 * (u_st / 0.72) ** 2
        else:
            st_scale = 0.96 + 0.04 * ((u_st - 0.72) / 0.28)
        st_w, st_h = 158, 50
        stamp = Image.new("RGBA", (st_w, st_h), (0, 0, 0, 0))
        sd = ImageDraw.Draw(stamp, "RGBA")
        sd.rounded_rectangle((2, 2, st_w - 3, st_h - 3), radius=10, fill=(192, 22, 28, 226), outline=(255, 232, 228, 255), width=4)
        # Bold vector X icon (zero emoji tofu!)
        sd.line((16, 14, 34, 36), fill=(255, 255, 255, 255), width=5)
        sd.line((34, 14, 16, 36), fill=(255, 255, 255, 255), width=5)
        sd.text((94, 25), "DENIED", fill=(255, 252, 245, 255), font=fonts["pop"], anchor="mm")
        rot = stamp.rotate(14, resample=Image.Resampling.BICUBIC, expand=True)
        rw = max(16, int(round(rot.width * st_scale)))
        rh = max(16, int(round(rot.height * st_scale)))
        rot = rot.resize((rw, rh), Image.Resampling.BILINEAR)
        if fade < 0.999:
            r_c, g_c, b_c, a_c = rot.split()
            a_c = a_c.point(lambda v: int(v * fade))
            rot = Image.merge("RGBA", (r_c, g_c, b_c, a_c))
        frame.paste(rot, (int(round(gx - rw * 0.5)), int(round(gy - rh * 0.5))), rot)


def _draw_captions(
    draw: ImageDraw.ImageDraw,
    t_s: float,
    chunks: list[dict[str, Any]],
    fonts: dict[str, Any],
    *,
    mascot_active: bool = False,
) -> None:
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

    # Milo now sits in the upper-right safe zone, so captions span cleanly centered above Shorts/Reels UI!
    _ = mascot_active
    min_x = 48.0
    max_x = 936.0
    max_w = max_x - min_x

    def _layout_words(fn_norm: Any, fn_hi: Any, sp_base: float) -> tuple[list[tuple[str, Any, float, bool]], float, float]:
        sp_w = sp_base * (0.92 + 0.04 * scale_idx)
        items: list[tuple[str, Any, float, bool, str]] = []
        tot = 0.0
        for idx, w in enumerate(words):
            txt = _ascii_safe_ui(str(w["text"]).upper())
            is_active = w["start"] - 0.02 <= t_s <= w["end"] + 0.04
            spk = str(w.get("speaker") or "narrator")
            fnt = fn_hi if is_active else fn_norm
            ww, _ = _measure_text(draw, txt, fnt)
            items.append((txt, fnt, ww, is_active, spk))
            tot += ww + (sp_w if idx > 0 else 0.0)
        return items, tot, sp_w

    rendered, total_w, space_w = _layout_words(font_norm, font_hi, 22.0)
    stroke_w = 9
    if total_w > max_w and "cap_norm_sm_steps" in fonts and "cap_hi_sm_steps" in fonts:
        rendered, total_w, space_w = _layout_words(
            fonts["cap_norm_sm_steps"][scale_idx],
            fonts["cap_hi_sm_steps"][scale_idx],
            16.0,
        )
        stroke_w = 8

    # Stay safely clear of YT/IG right-hand action icons (~936px max x).
    center_x = OUT_W * 0.48
    cursor_x = max(min_x, min(center_x - total_w * 0.5, max_x - total_w))
    for txt, fnt, ww, is_active, _spk in rendered:
        wy = cy - (5 if is_active else 0)
        draw.text((cursor_x + 4, wy + 8), txt, fill=(0, 0, 0, 215), font=fnt, anchor="lm", stroke_width=max(2, stroke_w - 5), stroke_fill=(0, 0, 0, 175))
        fill_col = GOLD_HIGHLIGHT if is_active else (255, 255, 255)
        draw.text((cursor_x, wy), txt, fill=fill_col, font=fnt, anchor="lm", stroke_width=stroke_w, stroke_fill=(10, 12, 16))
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
    if s >= 1.45:
        draw.ellipse((fx_l - 1.2 * s, fy_l - 1.1 * s, fx_l + 0.3 * s, fy_l - 0.1 * s), fill=(255, 250, 240, 110))
        draw.ellipse((fx_r - 1.2 * s, fy_r - 1.1 * s, fx_r + 0.3 * s, fy_r - 0.1 * s), fill=(255, 250, 240, 110))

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

    # 6. Chunky rounded torso: bold 10-era outfits unmistakably readable on a phone screen!
    re_name = str(era or "Cave Era").strip()
    oidx = w["outfit_idx"]
    sleeve_col = w["skin"]
    _w_gen = str(w.get("gender") or "neutral").strip().lower()
    if not has_clothes and c_era == "Stone Age":
        draw.rounded_rectangle(
            (cx - torso_hw, body_top, cx + torso_hw, body_bot),
            radius=max(3, int(round(4.6 * s))),
            fill=w["skin"], outline=_CHIBI_OUTLINE, width=ow,
        )
        cloth_col = ((142, 86, 56), (118, 76, 48), (156, 98, 62), (104, 68, 44))[oidx % 4]
        cloth_hi = tuple(min(255, int(ch + 24)) for ch in cloth_col)
        if _w_gen == "female":
            # Modest wrapped one-shoulder primitive hide tunic dress with flared A-line hem & woven belt!
            dress_pts = [
                (cx - torso_hw * 0.88, body_top + torso_h * 0.08),
                (cx - torso_hw * 0.25, body_top + torso_h * 0.04),
                (cx + torso_hw * 0.88, body_top + torso_h * 0.34),
                (cx + torso_hw * 1.18, body_bot + 1.0 * s),
                (cx + torso_hw * 0.42, body_bot - 0.5 * s),
                (cx, body_bot + 1.2 * s),
                (cx - torso_hw * 0.42, body_bot - 0.5 * s),
                (cx - torso_hw * 1.18, body_bot + 1.0 * s),
            ]
            draw.polygon(dress_pts, fill=cloth_col, outline=_CHIBI_OUTLINE, width=max(1, ow - 1))
            waist_y = body_bot - torso_h * 0.46
            draw.line((cx - torso_hw * 0.96, waist_y, cx + torso_hw * 0.96, waist_y), fill=(214, 166, 92), width=max(2, int(round(1.9 * s))))
            draw.line((cx - torso_hw * 0.55, body_top + torso_h * 0.24, cx - torso_hw * 0.72, body_bot - 2.0 * s), fill=(*cloth_hi, 125), width=max(1, int(round(1.4 * s))))
        else:
            # Wrapped rough-leather waist loincloth + diagonal braided cord across chest
            waist_y = body_bot - torso_h * 0.48
            draw.line((cx - f * torso_hw * 0.78, body_top + 1.2 * s, cx + f * torso_hw * 0.78, waist_y), fill=(86, 56, 32), width=max(1, int(round(1.8 * s))))
            draw.rounded_rectangle(
                (cx - torso_hw, waist_y, cx + torso_hw, body_bot),
                radius=max(2, int(round(3.0 * s))),
                fill=cloth_col, outline=_CHIBI_OUTLINE, width=max(1, ow - 1),
            )
            draw.line((cx - torso_hw + 1, waist_y, cx + torso_hw - 1, waist_y), fill=(62, 40, 22), width=max(2, int(round(1.9 * s))))
    else:
        if re_name == "Cave Era" or c_era == "Stone Age":
            tunic = _STONE_AGE_TUNICS[oidx]
        elif re_name == "Bronze Age":
            tunic = ((204, 152, 74), (186, 128, 58), (218, 174, 96), (168, 114, 54))[oidx % 4]
        elif re_name == "Classical Age":
            tunic = ((246, 244, 238), (238, 236, 228), (250, 248, 242), (242, 238, 226))[oidx % 4]
        elif re_name == "Medieval Age":
            tunic = _MEDIEVAL_TUNICS[oidx]
        elif re_name == "Renaissance":
            tunic = ((146, 34, 58), (34, 56, 118), (28, 108, 74), (108, 42, 116))[oidx % 4]
        elif re_name == "Industrial Age":
            tunic = ((54, 58, 66), (72, 58, 48), (44, 52, 68), (64, 64, 62))[oidx % 4]
        elif re_name == "Modern Age":
            tunic = ((226, 62, 58), (44, 128, 226), (246, 192, 46), (48, 62, 82))[oidx % 4]
        elif re_name == "Cyber Age":
            tunic = ((34, 28, 66), (26, 44, 72), (52, 26, 76), (30, 38, 62))[oidx % 4]
        elif re_name == "Solarpunk Age":
            tunic = ((240, 248, 240), (74, 176, 98), (228, 246, 232), (92, 194, 112))[oidx % 4]
        else:  # Space Age
            tunic = ((236, 244, 252), (206, 220, 236), (224, 240, 250), (192, 212, 232))[oidx % 4]
        sleeve_col = tunic

        if _w_gen == "female" and re_name not in ("Cyber Age", "Space Age"):
            skirt_pts = [
                (cx - torso_hw * 0.90, body_top + torso_h * 0.40),
                (cx + torso_hw * 0.90, body_top + torso_h * 0.40),
                (cx + torso_hw * 1.24, body_bot + 0.9 * s),
                (cx - torso_hw * 1.24, body_bot + 0.9 * s),
            ]
            draw.polygon(skirt_pts, fill=tunic, outline=_CHIBI_OUTLINE, width=ow)
        draw.rounded_rectangle(
            (cx - torso_hw, body_top, cx + torso_hw, body_bot),
            radius=max(3, int(round(4.6 * s))),
            fill=tunic, outline=_CHIBI_OUTLINE, width=ow,
        )
        t_hi = tuple(min(255, int(ch + 24)) for ch in tunic)
        draw.line(
            (cx - torso_hw * 0.62, body_top + 1.8 * s, cx - torso_hw * 0.62, body_bot - 2.4 * s),
            fill=(*t_hi, 110), width=max(1, int(round(1.6 * s))),
        )

        # Era-specific outfit detailing on chest
        if re_name == "Cave Era" or c_era == "Stone Age":
            # Shaggy fur pelt tunic with diagonal leather strap & jagged/fluffy trim hem
            draw.line(
                (cx - f * (torso_hw * 0.72), body_top + 1.4 * s, cx + f * (torso_hw * 0.72), body_bot - 1.6 * s),
                fill=(74, 46, 26), width=max(2, int(round(2.6 * s))),
            )
            draw.line((cx - torso_hw * 0.78, body_bot - 1.8 * s, cx + torso_hw * 0.78, body_bot - 1.8 * s), fill=(236, 218, 184), width=max(2, int(round(2.0 * s))))
        elif re_name == "Bronze Age":
            # Draped ochre belt + bright bronze buckle
            by_b = body_bot - torso_h * 0.34
            draw.line((cx - torso_hw + 1, by_b, cx + torso_hw - 1, by_b), fill=(92, 56, 28), width=max(2, int(round(2.4 * s))))
            draw.rectangle((cx + f * 0.8 * s - 2.5 * s, by_b - 2.0 * s, cx + f * 0.8 * s + 2.5 * s, by_b + 2.0 * s), fill=(236, 184, 62), outline=_CHIBI_OUTLINE, width=1)
        elif re_name == "Classical Age":
            # Crisp white toga with bold gold diagonal shoulder sash & hem trim
            sash_col = (212, 54, 48) if (rank in (1, 2) or cid % 3 == 0) else (238, 192, 58)
            draw.line((cx - f * (torso_hw * 0.74), body_top + 1.2 * s, cx + f * (torso_hw * 0.70), body_bot - 2.0 * s), fill=sash_col, width=max(2, int(round(3.0 * s))))
            draw.line((cx - torso_hw * 0.80, body_bot - 1.8 * s, cx + torso_hw * 0.80, body_bot - 1.8 * s), fill=GOLD_HIGHLIGHT, width=max(2, int(round(1.9 * s))))
        elif re_name == "Medieval Age":
            # Bright heraldic tabard strip + leather belt + tiny shield emblem dot
            tw_t = torso_hw * 0.54
            draw.rectangle((cx - tw_t, body_top + 1.0 * s, cx + tw_t, body_bot - 1.0 * s), fill=w["color"], outline=_CHIBI_OUTLINE, width=max(1, ow - 1))
            draw.line((cx - torso_hw + 1, body_bot - torso_h * 0.32, cx + torso_hw - 1, body_bot - torso_h * 0.32), fill=(62, 42, 26), width=max(2, int(round(1.8 * s))))
            draw.ellipse((cx - 1.8 * s, body_top + 3.2 * s, cx + 1.8 * s, body_top + 6.8 * s), fill=GOLD_HIGHLIGHT)
        elif re_name == "Renaissance":
            # Rich velvet doublet with crisp white/gold ruffled collar & vertical gold piping
            draw.line((cx, body_top + 2.2 * s, cx, body_bot - 1.2 * s), fill=GOLD_HIGHLIGHT, width=max(2, int(round(2.0 * s))))
            draw.ellipse((cx - torso_hw * 0.78, body_top - 1.4 * s, cx + torso_hw * 0.78, body_top + 3.4 * s), fill=(252, 248, 238), outline=_CHIBI_OUTLINE, width=max(1, ow - 1))
        elif re_name == "Industrial Age":
            # Dark wool coat/overall straps + shiny brass buttons
            draw.line((cx - 3.0 * s, body_top + 1.0 * s, cx - 3.0 * s, body_bot - 1.8 * s), fill=(118, 92, 62), width=max(2, int(round(2.0 * s))))
            draw.line((cx + 3.0 * s, body_top + 1.0 * s, cx + 3.0 * s, body_bot - 1.8 * s), fill=(118, 92, 62), width=max(2, int(round(2.0 * s))))
            draw.ellipse((cx - 3.8 * s, body_top + 4.4 * s, cx - 2.0 * s, body_top + 6.2 * s), fill=GOLD_HIGHLIGHT)
            draw.ellipse((cx + 2.0 * s, body_top + 4.4 * s, cx + 3.8 * s, body_top + 6.2 * s), fill=GOLD_HIGHLIGHT)
        elif re_name == "Modern Age":
            if oidx % 4 == 3 or job in ("Scholar", "Merchant"):
                # Crisp suit: white shirt V + bright tie
                draw.polygon([(cx - 3.2 * s, body_top + 0.8 * s), (cx + 3.2 * s, body_top + 0.8 * s), (cx, body_top + 7.2 * s)], fill=(250, 250, 252))
                draw.line((cx, body_top + 1.8 * s, cx, body_bot - 2.4 * s), fill=(224, 52, 58), width=max(2, int(round(1.9 * s))))
            else:
                # Bright hoodie: drawstrings + front kangaroo pocket
                draw.line((cx - 2.0 * s, body_top + 1.4 * s, cx - 2.0 * s, body_top + 5.8 * s), fill=(250, 252, 255), width=max(1, int(round(1.4 * s))))
                draw.line((cx + 2.0 * s, body_top + 1.4 * s, cx + 2.0 * s, body_top + 5.8 * s), fill=(250, 252, 255), width=max(1, int(round(1.4 * s))))
                draw.rounded_rectangle((cx - torso_hw * 0.58, body_bot - 5.2 * s, cx + torso_hw * 0.58, body_bot - 1.4 * s), radius=max(1, int(1.8 * s)), fill=tuple(max(0, ch - 28) for ch in tunic), outline=_CHIBI_OUTLINE, width=1)
        elif re_name == "Cyber Age":
            neon_c = (244, 78, 228) if cid % 2 == 0 else (76, 242, 255)
            draw.line((cx - torso_hw + 2, body_top + 2.4 * s, cx + torso_hw - 2, body_top + 2.4 * s), fill=neon_c, width=max(2, int(round(2.4 * s))))
            draw.line((cx, body_top + 2.4 * s, cx, body_bot - 1.6 * s), fill=neon_c, width=max(2, int(round(1.9 * s))))
        elif re_name == "Solarpunk Age":
            # Crisp white & leaf-green botanical eco-tunic with leaf sash
            eco_trim = (46, 158, 86) if oidx % 2 == 0 else (244, 250, 242)
            draw.line((cx - f * (torso_hw * 0.65), body_top + 1.4 * s, cx + f * (torso_hw * 0.65), body_bot - 1.8 * s), fill=eco_trim, width=max(2, int(round(2.6 * s))))
            draw.ellipse((cx - 2.2 * s, body_top + 4.4 * s, cx + 2.2 * s, body_top + 7.6 * s), fill=(252, 214, 76))
        else:
            # Space Age sleek glowing cyan/silver spacesuit chest band & collar ring
            suit_neon = (78, 240, 255) if cid % 2 == 0 else (242, 92, 232)
            draw.line((cx - torso_hw + 1, body_top + 1.6 * s, cx + torso_hw - 1, body_top + 1.6 * s), fill=(116, 134, 158), width=max(2, int(round(2.4 * s))))
            draw.line((cx - torso_hw + 2, body_top + torso_h * 0.48, cx + torso_hw - 2, body_top + torso_h * 0.48), fill=suit_neon, width=max(2, int(round(2.4 * s))))
            draw.ellipse((cx - 2.2 * s, body_top + torso_h * 0.48 - 2.0 * s, cx + 2.2 * s, body_top + torso_h * 0.48 + 2.0 * s), fill=(242, 254, 255))

    # 7. Expressive oversized round chibi head (~52% of total height!) with crisp studio shading & gender styling
    gender = str(w.get("gender") or "neutral").strip().lower()
    if gender not in ("male", "female", "neutral"):
        gender = "neutral"
    head_rx = 8.9 * s * wx_stretch
    head_ry = 8.4 * s * wy_stretch
    head_cy = body_top - head_ry * 0.78
    head_top = head_cy - head_ry

    h_style = int(w["hair_style"]) % 4
    h_col = w["hair_color"]
    h_hi = tuple(min(255, int(ch + 44)) for ch in h_col)
    h_sh = tuple(max(0, int(ch - 26)) for ch in h_col)
    ribbon_col = (
        (242, 94, 128), (255, 198, 68), (112, 206, 246), (194, 124, 244),
    )[cid % 4]
    hair_sway = math.sin(p * 0.85) * (1.8 if (is_moving and not is_waving) else 0.6) * s

    # 7a. Back hair silhouette behind head/shoulders (richer flowing hair for female characters!)
    if gender == "female":
        if h_style == 0:
            # Long flowing wavy back hair down past the shoulders
            back_pts = [
                (cx - head_rx * 1.12, head_cy - 1.0 * s),
                (cx - head_rx * 1.24 + hair_sway * 0.5, body_top + torso_h * 0.62),
                (cx - head_rx * 0.52 + hair_sway * 0.7, body_top + torso_h * 0.82),
                (cx + hair_sway * 0.6, body_top + torso_h * 0.76),
                (cx + head_rx * 0.55 + hair_sway * 0.7, body_top + torso_h * 0.82),
                (cx + head_rx * 1.24 + hair_sway * 0.5, body_top + torso_h * 0.62),
                (cx + head_rx * 1.12, head_cy - 1.0 * s),
            ]
            draw.polygon(back_pts, fill=h_sh, outline=_CHIBI_OUTLINE, width=ow)
        elif h_style == 1:
            # Cute high swaying side ponytail with colorful hair ribbon tie
            px_b = cx - f * (head_rx + 2.6 * s) + hair_sway * 0.6
            py_b = head_cy - 2.6 * s
            tail_pts = [
                (cx - f * (head_rx * 0.88), head_cy - 4.2 * s),
                (px_b - f * 2.2 * s, py_b - 1.6 * s),
                (px_b - f * 4.2 * s + hair_sway, body_top + torso_h * 0.48),
                (px_b + f * 0.8 * s + hair_sway * 0.6, body_top + torso_h * 0.32),
            ]
            draw.polygon(tail_pts, fill=h_col, outline=_CHIBI_OUTLINE, width=ow)
            draw.ellipse((cx - f * head_rx - 2.0 * s, head_cy - 5.2 * s, cx - f * head_rx + 2.0 * s, head_cy - 1.8 * s), fill=ribbon_col, outline=_CHIBI_OUTLINE, width=max(1, ow - 1))
        elif h_style == 2:
            # Adorable twin buns / twin-tails on both sides with ribbon bows
            for side in (-1.0, 1.0):
                bx_t = cx + side * (head_rx + 1.8 * s)
                by_t = head_cy - 3.6 * s
                br_t = 3.9 * s
                draw.ellipse((bx_t - br_t, by_t - br_t, bx_t + br_t, by_t + br_t), fill=h_col, outline=_CHIBI_OUTLINE, width=ow)
                draw.ellipse((bx_t - br_t * 0.5, by_t - br_t * 0.6, bx_t + br_t * 0.15, by_t - br_t * 0.05), fill=(*h_hi, 125))
                rx_b = cx + side * (head_rx * 0.88)
                draw.ellipse((rx_b - 1.8 * s, by_t + 1.4 * s, rx_b + 1.8 * s, by_t + 4.0 * s), fill=ribbon_col, outline=_CHIBI_OUTLINE, width=max(1, ow - 1))
        else:
            # Soft angled chin-length bob flaring subtly around cheeks
            draw.ellipse((cx - head_rx * 1.18, head_cy - head_ry * 0.55, cx + head_rx * 1.18, body_top + 3.2 * s), fill=h_sh, outline=_CHIBI_OUTLINE, width=ow)
    elif gender == "neutral" and h_style == 2:
        draw.ellipse((cx - head_rx * 1.10, head_cy - head_ry * 0.42, cx + head_rx * 1.10, body_top + 1.6 * s), fill=h_sh, outline=_CHIBI_OUTLINE, width=ow)

    # Subtle neck/chin contact shadow cast onto collar for 2.5D tabletop depth
    draw.ellipse((cx - 4.8 * s, body_top - 1.4 * s, cx + 4.8 * s, body_top + 2.6 * s), fill=(24, 18, 14, 78))

    # Cute side ear nubs with warm inner-ear tint behind the cheeks
    skin_sh = tuple(max(0, int(ch - 22)) for ch in w["skin"])
    skin_hi = tuple(min(255, int(ch + 18)) for ch in w["skin"])
    ear_r = 2.25 * s
    for side in (-1.0, 1.0):
        eax = cx + side * (head_rx * 0.94)
        eay = head_cy + 1.3 * s
        draw.ellipse((eax - ear_r, eay - ear_r, eax + ear_r, eay + ear_r), fill=w["skin"], outline=_CHIBI_OUTLINE, width=max(1, ow - 1))
        if s >= 1.35:
            draw.ellipse((eax - ear_r * 0.45, eay - ear_r * 0.45, eax + ear_r * 0.45, eay + ear_r * 0.45), fill=(*skin_sh, 130))

    draw.ellipse(
        (cx - head_rx, head_cy - head_ry, cx + head_rx, head_cy + head_ry),
        fill=w["skin"], outline=_CHIBI_OUTLINE, width=ow,
    )
    # Soft sunlit upper-left forehead glow + subtle lower-chin warmth for studio chibi depth
    draw.ellipse(
        (cx - head_rx * 0.72, head_cy - head_ry * 0.74, cx + head_rx * 0.45, head_cy + head_ry * 0.34),
        fill=(*skin_hi, 120),
    )
    draw.arc(
        (cx - head_rx * 0.82, head_cy - head_ry * 0.12, cx + head_rx * 0.82, head_cy + head_ry * 0.90),
        24, 156, fill=(*skin_sh, 95), width=max(1, int(round(1.6 * s))),
    )

    # Expressive Milo-grade anime-chibi eyes (two-tone iris, double catchlights, blinking, eyebrows & female lashes!)
    eye_shift = f * 1.9 * s
    eye_y = head_cy + 1.15 * s
    iris_palette = ((96, 68, 48), (64, 96, 118), (68, 112, 74), (118, 78, 42), (82, 72, 118))
    iris_col = iris_palette[cid % len(iris_palette)]
    in_blink = (not is_waving) and ((t_s + cid * 0.93) % 3.75 < 0.11)
    brow_col = tuple(max(0, int(ch - 18)) for ch in h_col)

    # Soft expressive arched eyebrows above eyes
    if s >= 1.05:
        by_eb = eye_y - 3.35 * s
        eb_w = max(1, int(round((1.35 if gender == "female" else 1.75) * s)))
        for side in (-1.0, 1.0):
            ex = cx + eye_shift + side * 3.15 * s
            draw.arc((ex - 1.9 * s, by_eb - 0.9 * s, ex + 1.9 * s, by_eb + 1.1 * s), 195, 345, fill=brow_col, width=eb_w)

    if is_waving:
        arc_rx = max(1.7, 2.2 * s)
        arc_ry = max(1.4, 1.95 * s)
        eye_w = max(2, int(round(2.1 * s)))
        for side in (-1.0, 1.0):
            ex = cx + eye_shift + side * 3.15 * s
            draw.arc((ex - arc_rx, eye_y - arc_ry * 0.9, ex + arc_rx, eye_y + arc_ry * 1.1), 192, 348, fill=_CHIBI_EYE, width=eye_w)
            if gender == "female" and s >= 1.25:
                draw.line((ex + side * arc_rx * 0.9, eye_y - 0.1 * s, ex + side * (arc_rx + 1.2 * s), eye_y - 1.1 * s), fill=_CHIBI_EYE, width=max(1, int(round(1.25 * s))))
        # Cheerful open happy smile with tiny pink tongue peek!
        mx = cx + eye_shift
        my = eye_y + 2.45 * s
        mrx = max(2.0, 2.65 * s)
        mry = max(1.4, 2.1 * s)
        if s >= 1.35:
            draw.pieslice((mx - mrx, my - mry * 0.65, mx + mrx, my + mry * 1.05), 0, 180, fill=(132, 38, 46), outline=_CHIBI_EYE, width=max(1, int(round(1.2 * s))))
            draw.ellipse((mx - mrx * 0.55, my + mry * 0.20, mx + mrx * 0.55, my + mry * 0.92), fill=(242, 118, 126))
            draw.line((mx - mrx * 0.72, my + 0.3 * s, mx + mrx * 0.72, my + 0.3 * s), fill=(255, 255, 255), width=max(1, int(round(0.95 * s))))
        else:
            draw.arc((mx - mrx, my - mry * 0.7, mx + mrx, my + mry * 0.95), 15, 165, fill=_CHIBI_EYE, width=max(2, int(round(1.5 * s))))
    elif in_blink:
        arc_rx = max(1.5, 1.95 * s)
        for side in (-1.0, 1.0):
            ex = cx + eye_shift + side * 3.15 * s
            draw.arc((ex - arc_rx, eye_y - 0.8 * s, ex + arc_rx, eye_y + 1.2 * s), 12, 168, fill=_CHIBI_EYE, width=max(2, int(round(1.7 * s))))
        if s >= 0.85:
            mx, my = cx + eye_shift, eye_y + 2.65 * s
            draw.arc((mx - 1.65 * s, my - 1.0 * s, mx + 1.65 * s, my + 1.05 * s), 18, 162, fill=(92, 46, 38, 232), width=max(1, int(round(1.3 * s))))
    else:
        eye_rx = max(1.45, (1.82 if gender == "female" else 1.68) * s)
        eye_ry = max(1.8, (2.42 if gender == "female" else 2.26) * s)
        for side in (-1.0, 1.0):
            ex = cx + eye_shift + side * 3.15 * s
            # Soft white sclera halo + bold dark upper lid
            if s >= 1.35:
                draw.ellipse((ex - eye_rx * 1.08, eye_y - eye_ry * 1.04, ex + eye_rx * 1.08, eye_y + eye_ry * 1.02), fill=(250, 248, 244), outline=_CHIBI_EYE, width=max(1, int(round(1.0 * s))))
                draw.ellipse((ex - eye_rx * 0.88, eye_y - eye_ry * 0.86, ex + eye_rx * 0.88, eye_y + eye_ry * 0.88), fill=_CHIBI_EYE)
                # Warm colored lower iris crescent (studio chibi gleam!)
                draw.pieslice((ex - eye_rx * 0.72, eye_y - eye_ry * 0.35, ex + eye_rx * 0.72, eye_y + eye_ry * 0.78), 15, 165, fill=iris_col)
                draw.arc((ex - eye_rx * 1.08, eye_y - eye_ry * 1.06, ex + eye_rx * 1.08, eye_y + eye_ry * 0.55), 188, 352, fill=_CHIBI_EYE, width=max(2, int(round(1.55 * s))))
            else:
                draw.ellipse((ex - eye_rx, eye_y - eye_ry, ex + eye_rx, eye_y + eye_ry), fill=_CHIBI_EYE)
            # Subtle winged outer eyelashes for female characters!
            if gender == "female" and s >= 1.15:
                lx0 = ex + side * (eye_rx * 0.92)
                ly0 = eye_y - eye_ry * 0.42
                draw.line((lx0, ly0, lx0 + side * 1.35 * s, ly0 - 1.05 * s), fill=_CHIBI_EYE, width=max(1, int(round(1.3 * s))))
                if s >= 1.75:
                    draw.line((lx0, ly0 + 0.95 * s, lx0 + side * 1.05 * s, ly0 + 0.25 * s), fill=_CHIBI_EYE, width=max(1, int(round(1.05 * s))))
            # Main shiny upper catchlight + tiny lower sparkle dot
            hl_r = max(0.85, 0.82 * s)
            hx_e = ex - 0.42 * s + f * 0.22 * s
            hy_e = eye_y - 0.84 * s
            draw.ellipse((hx_e - hl_r, hy_e - hl_r, hx_e + hl_r, hy_e + hl_r), fill=(255, 255, 255, 254))
            if s >= 1.05:
                hl2 = max(0.55, 0.42 * s)
                draw.ellipse((ex + 0.48 * s - hl2, eye_y + 0.78 * s - hl2, ex + 0.48 * s + hl2, eye_y + 0.78 * s + hl2), fill=(248, 240, 224, 225))
        # Cute subtle closed smile arc
        if s >= 0.85:
            mx = cx + eye_shift
            my = eye_y + 2.65 * s
            mrx = max(1.4, 1.75 * s)
            mry = max(0.9, 1.1 * s)
            draw.arc((mx - mrx, my - mry, mx + mrx, my + mry), 18, 162, fill=(92, 46, 38, 235), width=max(1, int(round(1.32 * s))))

    # Tiny cute button nose dot (visible cleanly on medium & close-up zoom!)
    if s >= 1.35:
        nx, ny = cx + eye_shift, eye_y + 1.55 * s
        nr = max(0.7, 0.58 * s)
        draw.ellipse((nx - nr, ny - nr, nx + nr, ny + nr), fill=(*skin_sh, 195))

    # Warm rosy cheek blush + delicate diagonal anime blush lines (///) matching Milo!
    crx, cry = (2.2 * s, 1.35 * s) if is_waving else ((1.95 * s, 1.2 * s) if is_spotlighted else (1.6 * s, 1.0 * s))
    cy_ck = eye_y + 2.45 * s
    cheek_a = 188 if is_waving else (158 if is_spotlighted else 118)
    for side in (-1.0, 1.0):
        ckx = cx + eye_shift + side * 4.7 * s
        draw.ellipse((ckx - crx, cy_ck - cry, ckx + crx, cy_ck + cry), fill=(244, 114, 124, cheek_a))
        if s >= 1.55:
            for bi in (-0.85, 0.0, 0.85):
                bx = ckx + bi * s
                draw.line((bx - 0.32 * s, cy_ck + 0.45 * s, bx + 0.32 * s, cy_ck - 0.45 * s), fill=(214, 72, 86, 175), width=max(1, int(round(0.75 * s))))

    # Glowing cyan/magenta visors for Cyber Age & Space Age (plus translucent Space Age helmet rim)
    if re_name in ("Cyber Age", "Space Age"):
        vx0 = cx + eye_shift - 6.2 * s
        vx1 = cx + eye_shift + 6.2 * s
        v_col = (244, 78, 228, 195) if (gender == "female" or cid % 3 == 0) else (72, 236, 255, 200)
        draw.rounded_rectangle((vx0, eye_y - 2.8 * s, vx1, eye_y + 2.3 * s), radius=max(1, int(2 * s)), fill=v_col, outline=_CHIBI_OUTLINE, width=max(1, ow - 1))
        draw.line((vx0 + 1.5 * s, eye_y - 1.1 * s, vx0 + 4.8 * s, eye_y - 1.1 * s), fill=(255, 255, 255, 230), width=max(1, int(1.3 * s)))
        if re_name == "Space Age":
            draw.ellipse((cx - head_rx * 1.12, head_cy - head_ry * 1.12, cx + head_rx * 1.12, head_cy + head_ry * 1.06), outline=(186, 244, 255, 195), width=max(1, int(1.7 * s)))

    top_y = head_top

    # Rich layered hair cap + face-framing bangs + glossy anime highlight arc (drawn beneath era headgear)
    def _draw_base_hair() -> float:
        ret_top = head_cy - head_ry * 1.08
        if gender == "female":
            draw.pieslice((cx - head_rx * 1.04, head_cy - head_ry * 1.10, cx + head_rx * 1.04, head_cy + head_ry * 0.56), 185, 355, fill=h_col, outline=_CHIBI_OUTLINE, width=ow)
            # Soft face-framing side locks curving down past both cheeks
            for side in (-1.0, 1.0):
                lx = cx + side * (head_rx * 0.90)
                lock_pts = [
                    (lx - side * 1.4 * s, head_cy - 3.0 * s),
                    (lx + side * 1.4 * s, head_cy - 1.6 * s),
                    (lx + side * 0.9 * s, head_cy + head_ry * 0.96),
                    (lx - side * 1.1 * s, head_cy + head_ry * 0.62),
                ]
                draw.polygon(lock_pts, fill=h_col, outline=_CHIBI_OUTLINE, width=max(1, ow - 1))
            # Delicate wispy front bangs swept across the forehead
            bang_pts = [
                (cx - head_rx * 0.82, head_cy - 2.6 * s),
                (cx - 4.2 * s, head_cy - 0.5 * s),
                (cx - 1.8 * s, head_cy - 3.0 * s),
                (cx + 0.6 * s, head_cy - 0.2 * s),
                (cx + 3.2 * s, head_cy - 2.8 * s),
                (cx + 5.6 * s, head_cy - 0.7 * s),
                (cx + head_rx * 0.82, head_cy - 2.8 * s),
                (cx + head_rx * 0.65, head_cy - 5.2 * s),
                (cx - head_rx * 0.65, head_cy - 5.2 * s),
            ]
            draw.polygon(bang_pts, fill=h_col)
            draw.line(bang_pts[:7], fill=_CHIBI_OUTLINE, width=max(1, ow - 1))
            # Glossy anime crown shine highlight
            draw.arc((cx - head_rx * 0.62, head_top + 1.4 * s, cx + head_rx * 0.42, head_top + 5.6 * s), 198, 326, fill=(*h_hi, 175), width=max(2, int(round(1.7 * s))))
            # Cute star/flower hairclip on style 3 or 0
            if h_style in (0, 3) and s >= 1.0:
                clip_x, clip_y = cx + 5.0 * s, head_cy - 3.8 * s
                draw.ellipse((clip_x - 1.9 * s, clip_y - 1.5 * s, clip_x + 1.9 * s, clip_y + 1.5 * s), fill=ribbon_col, outline=_CHIBI_OUTLINE, width=1)
                draw.ellipse((clip_x - 0.65 * s, clip_y - 0.65 * s, clip_x + 0.65 * s, clip_y + 0.65 * s), fill=(255, 246, 178))
            return head_cy - head_ry * 1.10

        if h_style == 0:
            draw.pieslice((cx - head_rx * 1.03, head_cy - head_ry * 1.09, cx + head_rx * 1.03, head_cy + head_ry * 0.54), 186, 354, fill=h_col, outline=_CHIBI_OUTLINE, width=ow)
            # Soft layered classic bangs tuft
            b_pts = [
                (cx - 5.6 * s, head_cy - 2.4 * s), (cx - 2.8 * s, head_cy - 0.6 * s),
                (cx - 0.2 * s, head_cy - 2.9 * s), (cx + 2.8 * s, head_cy - 0.5 * s),
                (cx + 5.8 * s, head_cy - 2.5 * s), (cx + 4.4 * s, head_cy - 4.8 * s),
                (cx - 4.4 * s, head_cy - 4.8 * s),
            ]
            draw.polygon(b_pts, fill=h_col)
            draw.line(b_pts[:5], fill=_CHIBI_OUTLINE, width=max(1, ow - 1))
            ret_top = head_cy - head_ry * 1.09
        elif h_style == 1:
            draw.pieslice((cx - head_rx * 1.02, head_cy - head_ry * 1.04, cx + head_rx * 1.02, head_cy + head_ry * 0.46), 190, 350, fill=h_col, outline=_CHIBI_OUTLINE, width=ow)
            draw.polygon(
                [
                    (cx - 5.4 * s, head_top + 2.2 * s),
                    (cx - 4.2 * s, head_top - 4.2 * s),
                    (cx - 1.0 * s, head_top + 0.5 * s),
                    (cx + 0.8 * s, head_top - 5.4 * s),
                    (cx + 3.2 * s, head_top + 0.6 * s),
                    (cx + 5.8 * s, head_top - 3.4 * s),
                    (cx + 5.6 * s, head_top + 2.6 * s),
                ],
                fill=h_col, outline=_CHIBI_OUTLINE, width=ow,
            )
            ret_top = head_top - 5.4 * s
        elif h_style == 2:
            draw.pieslice((cx - head_rx * 1.04, head_cy - head_ry * 1.08, cx + head_rx * 1.04, head_cy + head_ry * 0.50), 188, 352, fill=h_col, outline=_CHIBI_OUTLINE, width=ow)
            # Fluffy wavy crown puffs
            for wx_o, wr_o in ((-4.2, 3.1), (0.0, 3.6), (4.2, 3.1)):
                draw.ellipse((cx + wx_o * s - wr_o * s, head_top - wr_o * 0.72 * s, cx + wx_o * s + wr_o * s, head_top + wr_o * 0.85 * s), fill=h_col, outline=_CHIBI_OUTLINE, width=max(1, ow - 1))
            ret_top = head_top - 2.8 * s
        else:
            # Textured hair cap + colorful tied adventurer headband with flowing tail
            draw.pieslice((cx - head_rx * 1.02, head_cy - head_ry * 1.06, cx + head_rx * 1.02, head_cy + head_ry * 0.46), 190, 350, fill=h_col, outline=_CHIBI_OUTLINE, width=ow)
            by_h = head_cy - 3.3 * s
            draw.line((cx - head_rx * 0.96, by_h, cx + head_rx * 0.96, by_h), fill=_CHIBI_OUTLINE, width=max(3, int(round(3.4 * s))))
            draw.line((cx - head_rx * 0.92, by_h, cx + head_rx * 0.92, by_h), fill=w["band_color"], width=max(2, int(round(2.0 * s))))
            draw.line((cx - f * head_rx * 0.94, by_h, cx - f * (head_rx + 4.0 * s), by_h + 3.0 * s), fill=w["band_color"], width=max(2, int(round(1.9 * s))))
            ret_top = head_cy - head_ry * 1.06
        draw.arc((cx - head_rx * 0.56, head_top + 1.4 * s, cx + head_rx * 0.34, head_top + 5.2 * s), 200, 322, fill=(*h_hi, 155), width=max(2, int(round(1.55 * s))))
        return ret_top

    # Bold era-specific headgear silhouettes (keeping 2px #1E1B18 outline!)
    if re_name == "Bronze Age":
        top_y = _draw_base_hair()
        by_b = head_cy - 3.2 * s
        draw.line((cx - head_rx * 0.98, by_b, cx + head_rx * 0.98, by_b), fill=_CHIBI_OUTLINE, width=max(3, int(round(3.4 * s))))
        draw.line((cx - head_rx * 0.94, by_b, cx + head_rx * 0.94, by_b), fill=(214, 146, 52), width=max(2, int(round(2.0 * s))))
        draw.line((cx - f * head_rx * 0.94, by_b, cx - f * (head_rx + 3.8 * s), by_b + 3.2 * s), fill=(214, 146, 52), width=max(2, int(round(1.8 * s))))
    elif re_name == "Classical Age":
        top_y = _draw_base_hair()
        wy_c = head_top + 2.2 * s
        if cid % 2 == 0:
            # Green laurel wreath
            for lx_o in (-6.4, -3.8, -1.2, 1.4, 4.0, 6.4):
                draw.ellipse((cx + lx_o * s - 2.0 * s, wy_c - 1.8 * s, cx + lx_o * s + 2.0 * s, wy_c + 1.5 * s), fill=(62, 168, 72), outline=_CHIBI_OUTLINE, width=1)
        else:
            # Gold circlet band
            draw.line((cx - head_rx * 0.94, wy_c, cx + head_rx * 0.94, wy_c), fill=_CHIBI_OUTLINE, width=max(3, int(round(3.4 * s))))
            draw.line((cx - head_rx * 0.90, wy_c, cx + head_rx * 0.90, wy_c), fill=GOLD_HIGHLIGHT, width=max(2, int(round(2.1 * s))))
    elif re_name == "Medieval Age" and rank != 1:
        if job == "Guard":
            # Grey steel knight helmet with nose-guard & crest rivet
            draw.pieslice((cx - head_rx * 1.08, head_cy - head_ry * 1.18, cx + head_rx * 1.08, head_cy + head_ry * 0.62), 182, 358, fill=(166, 178, 192), outline=_CHIBI_OUTLINE, width=ow)
            draw.arc((cx - head_rx * 0.72, head_cy - head_ry * 0.96, cx + head_rx * 0.35, head_cy), 195, 295, fill=(236, 244, 252), width=max(1, int(1.6 * s)))
            draw.rectangle((cx + eye_shift - 1.3 * s, head_cy - 2.6 * s, cx + eye_shift + 1.3 * s, head_cy + 2.2 * s), fill=(142, 154, 168), outline=_CHIBI_OUTLINE, width=1)
            top_y = head_cy - head_ry * 1.18
        else:
            # Pointed medieval cloth hood (Builders/Farmers/Merchants)
            hood_col = ((78, 128, 66), (168, 92, 48), (64, 102, 154), (146, 56, 58))[oidx % 4]
            draw.pieslice((cx - head_rx * 1.08, head_cy - head_ry * 1.08, cx + head_rx * 1.08, head_cy + head_ry * 0.42), 184, 356, fill=hood_col, outline=_CHIBI_OUTLINE, width=ow)
            draw.polygon([(cx - head_rx * 0.85, head_top + 2.4 * s), (cx - f * 4.5 * s, head_top - 7.0 * s), (cx + head_rx * 0.78, head_top + 2.2 * s)], fill=hood_col, outline=_CHIBI_OUTLINE, width=ow)
            top_y = head_top - 7.0 * s
    elif re_name == "Renaissance" and rank != 1:
        # Puffy velvet feathered beret / cap
        beret_col = ((156, 36, 62), (38, 62, 132), (32, 118, 82), (124, 48, 128))[oidx % 4]
        draw.ellipse((cx - head_rx * 1.18, head_top - 4.2 * s, cx + head_rx * 1.18, head_top + 4.4 * s), fill=beret_col, outline=_CHIBI_OUTLINE, width=ow)
        # Curving bright feather plume tucked into beret band
        draw.polygon([(cx - f * 3.5 * s, head_top - 1.2 * s), (cx - f * 10.5 * s, head_top - 7.2 * s), (cx - f * 6.5 * s, head_top - 6.8 * s), (cx - f * 1.2 * s, head_top - 2.0 * s)], fill=(252, 236, 154), outline=_CHIBI_OUTLINE, width=max(1, ow - 1))
        top_y = head_top - 7.2 * s
    elif re_name == "Industrial Age" and rank != 1:
        if job in ("Scholar", "Merchant") or (cid % 3 == 0):
            # Distinct tall black Victorian top hat with crimson/gold ribbon band
            draw.rectangle((cx - head_rx * 0.72, head_top - 9.4 * s, cx + head_rx * 0.72, head_top + 1.8 * s), fill=(28, 30, 36), outline=_CHIBI_OUTLINE, width=ow)
            draw.rectangle((cx - head_rx * 0.68, head_top - 1.8 * s, cx + head_rx * 0.68, head_top + 0.8 * s), fill=(192, 52, 46))
            draw.rounded_rectangle((cx - head_rx * 1.18, head_top + 0.2 * s, cx + head_rx * 1.18, head_top + 3.2 * s), radius=max(1, int(1.5 * s)), fill=(34, 36, 44), outline=_CHIBI_OUTLINE, width=ow)
            top_y = head_top - 9.4 * s
        else:
            # Classic tweed worker flat cap
            cap_col = (88, 78, 66) if cid % 2 == 0 else (68, 74, 84)
            draw.ellipse((cx - head_rx * 1.06, head_top - 3.0 * s, cx + head_rx * 1.02, head_top + 3.6 * s), fill=cap_col, outline=_CHIBI_OUTLINE, width=ow)
            draw.line((cx, head_top + 2.4 * s, cx + f * (head_rx * 1.28), head_top + 3.2 * s), fill=_CHIBI_OUTLINE, width=max(2, int(round(3.0 * s))))
            top_y = head_top - 3.4 * s
    elif re_name == "Modern Age" and rank != 1:
        # Colorful baseball cap with forward visor brim
        bcap = ((228, 56, 52), (42, 126, 228), (246, 194, 46), (52, 186, 98))[cid % 4]
        draw.pieslice((cx - head_rx * 1.04, head_cy - head_ry * 1.12, cx + head_rx * 1.04, head_cy + head_ry * 0.44), 184, 356, fill=bcap, outline=_CHIBI_OUTLINE, width=ow)
        draw.polygon([(cx + f * 2.0 * s, head_top + 2.2 * s), (cx + f * (head_rx * 1.38), head_top + 3.6 * s), (cx + f * (head_rx * 1.18), head_top + 5.2 * s), (cx + f * 1.0 * s, head_top + 4.0 * s)], fill=bcap, outline=_CHIBI_OUTLINE, width=max(1, ow - 1))
        top_y = head_cy - head_ry * 1.12
    elif re_name == "Solarpunk Age":
        top_y = _draw_base_hair()
        # Small vibrant green leaf / botanical headpiece sprouting on top
        lx_s = cx + f * 1.5 * s
        ly_s = head_top + 0.5 * s
        draw.polygon([(lx_s, ly_s), (lx_s - 5.4 * s, ly_s - 5.8 * s), (lx_s - 0.8 * s, ly_s - 4.4 * s)], fill=(64, 198, 92), outline=_CHIBI_OUTLINE, width=max(1, ow - 1))
        draw.polygon([(lx_s, ly_s), (lx_s + 5.8 * s, ly_s - 5.2 * s), (lx_s + 1.2 * s, ly_s - 3.8 * s)], fill=(112, 228, 118), outline=_CHIBI_OUTLINE, width=max(1, ow - 1))
        top_y = min(top_y, ly_s - 6.0 * s)
    elif re_name == "Space Age" and rank != 1:
        # Sleek white/cyan space helmet cap & tiny glowing antenna nib
        draw.pieslice((cx - head_rx * 1.08, head_cy - head_ry * 1.14, cx + head_rx * 1.08, head_cy + head_ry * 0.35), 185, 355, fill=(238, 246, 255), outline=_CHIBI_OUTLINE, width=ow)
        draw.line((cx - f * head_rx * 0.92, head_cy - 1.5 * s, cx - f * head_rx * 0.92, head_top - 4.5 * s), fill=(118, 138, 162), width=max(1, int(1.8 * s)))
        draw.ellipse((cx - f * head_rx * 0.92 - 1.6 * s, head_top - 6.2 * s, cx - f * head_rx * 0.92 + 1.6 * s, head_top - 3.0 * s), fill=(78, 242, 255))
        top_y = head_top - 5.8 * s
    else:
        top_y = _draw_base_hair()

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
    re_name = str(era or "Cave Era").strip()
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
    if re_name == "Industrial Age":
        top = min(top, head_top - 9.4 * s)
    elif re_name in ("Medieval Age", "Renaissance"):
        top = min(top, head_top - 7.2 * s)
    elif re_name in ("Solarpunk Age", "Space Age"):
        top = min(top, head_top - 6.0 * s)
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


CHOREOGRAPHY_STYLES: tuple[str, ...] = (
    "plaza_festival",
    "neighbor_visits",
    "harbor_promenade",
    "work_commute",
    "buddy_caravans",
    "island_explorers",
)


def _choose_daily_choreography(season: int, day: int, override: str = "") -> str:
    if override in CHOREOGRAPHY_STYLES:
        return override
    return CHOREOGRAPHY_STYLES[(int(season) * 11 + int(day) * 5 + 2) % len(CHOREOGRAPHY_STYLES)]


def _build_daily_walker_route(
    *,
    idx_c: int,
    citizen: dict[str, Any],
    walker_source: list[dict[str, Any]],
    season: int,
    day: int,
    choreography_style: str,
    has_huts: bool,
    has_fire: bool,
    season_name: str,
    solid_obstacles: list[tuple[float, float, float, float]],
    districts: list[dict[str, Any]],
    monuments: list[dict[str, Any]],
    custom_resources: list[dict[str, Any]],
    active_land_mask: np.ndarray | None,
    spawn_focus_id: int,
    rank: int,
    new_ids: set[int],
    up_ids: set[int],
    all_focus_ids: set[int],
) -> tuple[list[tuple[float, float]], float, float, float, bool]:
    """Builds a creative, day-unique, collision-free walking route & motion phase for one citizen.

    Returns `(path, phase_rad, cycle_offset_s, speed_jitter, is_mini_island_local)`.
    Every consecutive episode shifts choreography style, destinations, buddy pairs, and starting phase
    so citizens NEVER start in the same spot or walk the same path twice!
    """
    cid = int(citizen["id"])
    day_rng = random.Random(int(season) * 100003 + int(day) * 7919 + cid * 104729)
    speed_jitter = day_rng.uniform(0.86, 1.18)
    is_mini_local = False

    if not has_huts:
        # Days 1-3: citizens gather around the cave apron & campfire with day-rotated arcs & lively directions!
        day_rot = ((int(day) * 1.13 + int(season) * 0.71) % 1.0)
        dir_flip = 1.0 if ((idx_c + int(day)) % 2 == 0) else -1.0
        if cid == spawn_focus_id:
            sx_s = -98.0 if (day % 2 == 0) else 94.0
            hx, hy = float(CAVE_X + sx_s), float(PLAZA_Y - 8.0 + day_rng.uniform(-8.0, 14.0))
            tx, ty = float(CAVE_X + sx_s * 0.78), float(PLAZA_Y + 48.0 + day_rng.uniform(-10.0, 14.0))
        elif rank == 1:
            lx_s = 78.0 if (day % 2 == 0) else -78.0
            hx, hy = float(PLAZA_X + lx_s), float(PLAZA_Y - 10.0 + day_rng.uniform(-6.0, 12.0))
            tx, ty = float(PLAZA_X + lx_s * 1.18), float(PLAZA_Y + 38.0 + day_rng.uniform(-8.0, 14.0))
        else:
            arc_u = ((idx_c * 0.6180339887 + day_rot) % 1.0)
            ring_ang = math.radians(-16.0 + arc_u * 212.0)
            ring_r = 70.0 + ((idx_c + int(day)) % 4) * 26.0 + day_rng.uniform(-6.0, 8.0)
            hx = float(PLAZA_X) + math.cos(ring_ang) * ring_r * 1.18
            hy = max(float(CAVE_Y + 56.0), float(PLAZA_Y) + math.sin(ring_ang) * ring_r * 0.78)
            arc_span = day_rng.uniform(0.28, 0.54) * dir_flip
            t_ang = _clamp(ring_ang + arc_span, math.radians(-20.0), math.radians(200.0))
            t_r = ring_r + day_rng.uniform(-16.0, 18.0)
            tx = float(PLAZA_X) + math.cos(t_ang) * t_r * 1.18
            ty = max(float(CAVE_Y + 56.0), float(PLAZA_Y) + math.sin(t_ang) * t_r * 0.78)
        w_path = _build_safe_walker_path(
            hx, hy, tx, ty, solid_obstacles, season_name, has_huts=has_huts, has_fire=has_fire,
        )
        phase = day_rng.uniform(0.0, 0.85 * math.pi) if (cid in all_focus_ids) else day_rng.uniform(0.0, 2.0 * math.pi)
        cyc_off = day_rng.uniform(0.25, WALKER_CYCLE_S - 0.25)
        return w_path, phase, cyc_off, speed_jitter, False

    cx_raw, cy_raw = float(citizen["x"]), float(citizen["y"])
    if active_land_mask is not None and not _is_on_archipelago_land(active_land_mask, cx_raw, cy_raw):
        # Citizen lives on a green mini-island foundation pad: stroll on their own dry front yard with daily variation!
        is_mini_local = True
        flip = 1.0 if ((cid + int(day)) % 2 == 0) else -1.0
        hx, hy = cx_raw - 16.0 * flip, cy_raw + 18.0
        tx, ty = cx_raw + 18.0 * flip, cy_raw + 21.0
        w_path = [(hx, hy), (cx_raw, cy_raw + 23.0), (tx, ty)]
        return w_path, day_rng.uniform(0.0, 2.0 * math.pi), day_rng.uniform(0.0, WALKER_CYCLE_S), speed_jitter, True

    c_ht = str(citizen.get("house_type") or "").strip().lower()
    if c_ht == "stone_burrow":
        hx, hy = cx_raw + 28.0, cy_raw + 22.0
        if active_land_mask is not None:
            hx, hy = _clamp_to_archipelago_land(active_land_mask, hx, hy, day=day, fallback_x=cx_raw, fallback_y=cy_raw)
        w_path = [(hx, hy), (hx + (6.0 if day % 2 == 0 else -6.0), hy + 3.0)]
        return w_path, day_rng.uniform(0.0, math.pi), day_rng.uniform(0.3, WALKER_CYCLE_S - 0.3), speed_jitter, False

    hx, hy = cx_raw + day_rng.uniform(-10.0, 10.0), cy_raw + 30.0
    if active_land_mask is not None:
        hx, hy = _clamp_to_archipelago_land(active_land_mask, hx, hy, day=day, fallback_x=cx_raw, fallback_y=cy_raw)

    style = _choose_daily_choreography(season, day, choreography_style)
    job = str(citizen.get("job") or "Forager")
    via_pts: list[tuple[float, float]] = []

    if style == "neighbor_visits" and len(walker_source) >= 2:
        nbr_idx = (idx_c + int(day) * 5 + 3 + (cid % 3)) % len(walker_source)
        if nbr_idx == idx_c:
            nbr_idx = (idx_c + 1) % len(walker_source)
        nbr = walker_source[nbr_idx]
        side_n = 26.0 if (cid + int(day)) % 2 == 0 else -26.0
        tx = float(nbr["x"]) + side_n
        ty = float(nbr["y"]) + 34.0
    elif style == "harbor_promenade" and (idx_c + int(day)) % 5 != 0:
        # Lively stream strolling down to the scenic southern harbor / sandy coastline promenade!
        tx = float(PLAZA_X) + day_rng.uniform(-215.0, 215.0)
        ty = day_rng.uniform(1505.0, 1665.0)
    elif style == "work_commute":
        work_targets = [c_w for c_w in walker_source if int(c_w["id"]) in (new_ids | up_ids)]
        if job == "Builder" and (work_targets or custom_resources):
            if custom_resources and (cid + int(day)) % 2 == 0:
                cr = custom_resources[(cid + int(day)) % len(custom_resources)]
                tx, ty = float(cr["x"]) + day_rng.uniform(-38.0, 38.0), float(cr["y"]) + 42.0
            else:
                wt = work_targets[(cid + int(day)) % len(work_targets)]
                tx, ty = float(wt["x"]) + day_rng.uniform(-34.0, 34.0), float(wt["y"]) + 38.0
        elif job in ("Farmer", "Forager") and districts:
            dist = districts[(cid + int(day)) % len(districts)]
            tx = float(dist["x"]) + day_rng.uniform(-48.0, 48.0)
            ty = float(dist["y"]) + 64.0 + day_rng.uniform(-18.0, 22.0)
        elif job == "Guard":
            p_ang = day_rng.uniform(0.0, 2.0 * math.pi)
            p_rad = day_rng.uniform(255.0, 375.0)
            tx = float(PLAZA_X) + math.cos(p_ang) * p_rad
            ty = float(PLAZA_Y) + math.sin(p_ang) * p_rad * 0.85
        elif monuments:
            mon = monuments[(cid + int(day)) % len(monuments)]
            mx_m, my_m = _resolve_monument_pos(mon)
            tx = mx_m + day_rng.uniform(-54.0, 54.0)
            ty = my_m + 58.0 + day_rng.uniform(-12.0, 20.0)
        else:
            ang = day_rng.uniform(0.0, 2.0 * math.pi)
            tx = float(PLAZA_X) + math.cos(ang) * day_rng.uniform(95.0, 230.0)
            ty = float(PLAZA_Y) + math.sin(ang) * day_rng.uniform(95.0, 210.0)
    elif style == "buddy_caravans":
        # Pairs walk together along a shared curved destination offset slightly side-by-side!
        pair_id = idx_c // 2
        side_b = -16.0 if (idx_c % 2 == 0) else 16.0
        pair_rng = random.Random(int(season) * 50021 + int(day) * 4099 + pair_id * 997)
        if districts and pair_rng.random() < 0.45:
            dist = districts[pair_rng.randrange(len(districts))]
            base_tx, base_ty = float(dist["x"]), float(dist["y"]) + 68.0
        else:
            p_ang = pair_rng.uniform(0.0, 2.0 * math.pi)
            p_r = pair_rng.uniform(110.0, 285.0)
            base_tx = float(PLAZA_X) + math.cos(p_ang) * p_r
            base_ty = float(PLAZA_Y) + math.sin(p_ang) * p_r * 0.82
        tx = base_tx + side_b
        ty = base_ty + (6.0 if side_b > 0 else -6.0)
        # Share a matching buddy cycle offset so pairs actually walk side-by-side!
        buddy_phase = pair_rng.uniform(0.0, 2.0 * math.pi)
        buddy_cyc = pair_rng.uniform(0.0, WALKER_CYCLE_S)
    elif style == "island_explorers":
        # Multi-stop scenic wander: home -> scenic landmark/custom build -> opposite neighborhood!
        ang1 = day_rng.uniform(0.0, 2.0 * math.pi)
        ang2 = ang1 + day_rng.uniform(1.1, 2.4) * (1.0 if (cid + int(day)) % 2 == 0 else -1.0)
        r1 = day_rng.uniform(115.0, 260.0)
        r2 = day_rng.uniform(135.0, 295.0)
        vx, vy = float(PLAZA_X) + math.cos(ang1) * r1, float(PLAZA_Y) + math.sin(ang1) * r1 * 0.84
        if active_land_mask is not None:
            vx, vy = _clamp_to_archipelago_land(active_land_mask, vx, vy, day=day, fallback_x=hx, fallback_y=hy)
        via_pts.append((vx, vy))
        tx = float(PLAZA_X) + math.cos(ang2) * r2
        ty = float(PLAZA_Y) + math.sin(ang2) * r2 * 0.84
    else:
        # `plaza_festival`: lively curved gathering arcs around the plaza, monuments & districts!
        ang = day_rng.uniform(0.0, 2.0 * math.pi)
        rad = day_rng.uniform(86.0, 196.0)
        tx = float(PLAZA_X) + math.cos(ang) * rad
        ty = float(PLAZA_Y) + math.sin(ang) * rad * 0.86
        mid_ang = ang + (0.55 if (cid + int(day)) % 2 == 0 else -0.55)
        vx = float(PLAZA_X) + math.cos(mid_ang) * (rad * 0.92)
        vy = float(PLAZA_Y) + math.sin(mid_ang) * (rad * 0.78)
        if active_land_mask is not None:
            vx, vy = _clamp_to_archipelago_land(active_land_mask, vx, vy, day=day, fallback_x=hx, fallback_y=hy)
        via_pts.append((vx, vy))

    if active_land_mask is not None:
        tx, ty = _clamp_to_archipelago_land(active_land_mask, tx, ty, day=day, fallback_x=hx, fallback_y=hy)

    if via_pts:
        w_path = _build_safe_entity_path(
            hx, hy, tx, ty, solid_obstacles, erx=9.0, ery=6.5,
            season_name=season_name, has_bridge=has_huts, steps=24, via=via_pts,
        )
    else:
        w_path = _build_safe_walker_path(
            hx, hy, tx, ty, solid_obstacles, season_name, has_huts=has_huts, has_fire=has_fire,
        )

    if active_land_mask is not None and not _path_stays_on_land(active_land_mask, w_path):
        # Keep stroll strictly on this citizen's own dry island (day-rotated local stroll, zero water crossing!)
        loc_ang = day_rng.uniform(0.0, 2.0 * math.pi)
        tx_l = hx + math.cos(loc_ang) * day_rng.uniform(54.0, 92.0)
        ty_l = hy + math.sin(loc_ang) * day_rng.uniform(38.0, 64.0)
        tx_l, ty_l = _clamp_to_archipelago_land(active_land_mask, tx_l, ty_l, day=day, fallback_x=hx, fallback_y=hy)
        cand_path = [(hx, hy), (tx_l, ty_l)]
        w_path = cand_path if _path_stays_on_land(active_land_mask, cand_path) else [(hx, hy), (hx + 10.0, hy)]

    if style == "buddy_caravans":
        phase = buddy_phase
        cyc_off = buddy_cyc
    elif cid in all_focus_ids:
        phase = day_rng.uniform(0.0, 1.35 * math.pi)
        cyc_off = day_rng.uniform(0.35, WALKER_CYCLE_S - 0.35)
    else:
        phase = day_rng.uniform(0.0, 2.0 * math.pi)
        cyc_off = day_rng.uniform(0.0, WALKER_CYCLE_S)

    return w_path, phase, cyc_off, speed_jitter, is_mini_local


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
    elif icon == "heart":
        # Warm friendly heart when citizens greet neighbors or celebrate!
        draw.ellipse((icx - r * 0.82, icy - r * 0.72, icx + r * 0.04, icy + r * 0.14), fill=(242, 68, 102))
        draw.ellipse((icx - r * 0.04, icy - r * 0.72, icx + r * 0.82, icy + r * 0.14), fill=(242, 68, 102))
        draw.polygon([(icx - r * 0.78, icy - r * 0.12), (icx + r * 0.78, icy - r * 0.12), (icx, icy + r * 0.84)], fill=(242, 68, 102))
        draw.ellipse((icx - r * 0.56, icy - r * 0.50, icx - r * 0.24, icy - r * 0.22), fill=(255, 198, 212))
    elif icon == "spark":
        # Bright welcome sparkle for newly arrived commenters!
        draw.polygon(
            [
                (icx, icy - r * 0.96), (icx + r * 0.26, icy - r * 0.26),
                (icx + r * 0.96, icy), (icx + r * 0.26, icy + r * 0.26),
                (icx, icy + r * 0.96), (icx - r * 0.26, icy + r * 0.26),
                (icx - r * 0.96, icy), (icx - r * 0.26, icy - r * 0.26),
            ],
            fill=(74, 226, 255), outline=_CHIBI_OUTLINE, width=1,
        )
        draw.ellipse((icx - r * 0.24, icy - r * 0.24, icx + r * 0.24, icy + r * 0.24), fill=GOLD_HIGHLIGHT)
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
    if season_name == "Moon Base":
        return "LUNAR LANDER"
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


def _build_left_showcase_schedule(
    *,
    waypoints: list[dict[str, Any]],
    walkers: list[dict[str, Any]],
    walkers_by_id: dict[int, dict[str, Any]],
    total_dur: float,
    has_day1_pip: bool,
    is_empty_launch: bool,
    day: int,
    new_ids: set[int],
    up_ids: set[int],
    top3_ids: dict[int, int],
    spot_ids: set[int],
    slot_dur: float = 2.05,
    gap_dur: float = 0.10,
) -> list[dict[str, Any]]:
    """Builds a smooth, non-overlapping left-side citizen showcase timeline (max 1 card per citizen per episode).

    Preserves anchored waypoint spotlights (leader/new/upgraded/great_work/stone_burrow) at their natural beats,
    then fills remaining open windows while Milo narrates on the right so as many distinct citizens as possible
    get a crisp, readable waving portrait showcase (~2.05s each, zero overlap with Day 1 PiP).
    """
    if is_empty_launch or not walkers:
        return []

    t_min = 1.66 if has_day1_pip else 0.25
    t_max = max(t_min, float(total_dur) - 0.35)
    if t_max - t_min < 1.20:
        return []

    scheduled: list[dict[str, Any]] = []
    used_cids: set[int] = set()

    # 1. Anchor each distinct waypoint spotlight citizen once at its natural beat.
    for wi, wp_s in enumerate(waypoints):
        sp_s = wp_s.get("spotlight") if isinstance(wp_s.get("spotlight"), dict) else None
        if sp_s is None or sp_s.get("citizen_id") is None:
            continue
        cid = int(sp_s["citizen_id"])
        if cid in used_cids or cid not in walkers_by_id:
            continue
        t_start_w = max(t_min, float(wp_s.get("t_start", 0.0)) + 0.08)
        if scheduled and t_start_w < scheduled[-1]["t1"] + gap_dur:
            t_start_w = scheduled[-1]["t1"] + gap_dur
        t_end_w = min(t_max, t_start_w + slot_dur)
        if t_end_w - t_start_w < 1.15:
            continue
        scheduled.append({
            "t0": t_start_w,
            "t1": t_end_w,
            "cid": cid,
            "spotlight": dict(sp_s),
        })
        used_cids.add(cid)

    # 2. Build prioritized queue of remaining distinct active citizens (new -> upgraded -> VIP -> daily-rotated roster).
    def _default_spot(w_obj: dict[str, Any]) -> dict[str, Any]:
        cid_w = int(w_obj["id"])
        gen_w = int(w_obj.get("gen", 1))
        job_w = str(w_obj.get("job") or "Forager")
        gold_w = int(w_obj.get("gold", 0))
        if cid_w in new_ids:
            tag_w = "NEW CITIZEN"
        elif cid_w in up_ids:
            tag_w = "UPGRADED"
        elif cid_w in top3_ids:
            tag_w = f"TOP #{top3_ids[cid_w]}"
        elif str(w_obj.get("house_type") or "") == "stone_burrow":
            tag_w = "STONE BURROW"
        elif bool(w_obj.get("is_og")):
            tag_w = "OG CITIZEN"
        else:
            tag_w = job_w.upper()[:16]
        sub_w = f"{gold_w}g • Gen {gen_w}" if gold_w > 0 else f"{job_w} • Gen {gen_w}"
        return {"citizen_id": cid_w, "tag": tag_w, "subtitle": sub_w}

    remaining_prio: list[dict[str, Any]] = []
    remaining_rest: list[dict[str, Any]] = []
    for w_obj in walkers:
        cid_w = int(w_obj["id"])
        if cid_w in used_cids:
            continue
        if cid_w in new_ids or cid_w in up_ids or cid_w in top3_ids or cid_w in spot_ids:
            remaining_prio.append(w_obj)
        else:
            remaining_rest.append(w_obj)
    if remaining_rest:
        rot = (int(day) * 7) % len(remaining_rest)
        remaining_rest = remaining_rest[rot:] + remaining_rest[:rot]
    fill_queue = remaining_prio + remaining_rest

    if not fill_queue:
        return scheduled

    # 3. Pack remaining distinct citizens smoothly into every open gap along [t_min, t_max].
    scheduled.sort(key=lambda item: item["t0"])
    gaps: list[tuple[float, float]] = []
    cursor = t_min
    for item in scheduled:
        if item["t0"] - gap_dur - cursor >= 1.55:
            gaps.append((cursor, item["t0"] - gap_dur))
        cursor = max(cursor, item["t1"] + gap_dur)
    if t_max - cursor >= 1.55:
        gaps.append((cursor, t_max))

    q_idx = 0
    extra: list[dict[str, Any]] = []
    for g_start, g_end in gaps:
        t_cur = g_start
        while q_idx < len(fill_queue) and (g_end - t_cur) >= 1.55:
            w_obj = fill_queue[q_idx]
            q_idx += 1
            cid_w = int(w_obj["id"])
            if cid_w in used_cids:
                continue
            t_slot_end = min(g_end, t_cur + slot_dur)
            extra.append({
                "t0": t_cur,
                "t1": t_slot_end,
                "cid": cid_w,
                "spotlight": _default_spot(w_obj),
            })
            used_cids.add(cid_w)
            t_cur = t_slot_end + gap_dur

    out = sorted(scheduled + extra, key=lambda item: item["t0"])
    return out


def _eval_left_showcase_card(
    t_s: float,
    schedule: list[dict[str, Any]],
) -> tuple[dict[str, Any] | None, float, float]:
    """Returns `(entry, alpha, slide_u)` for the currently active left-side showcase card."""
    in_dur = 0.18
    out_dur = 0.18
    for entry in schedule:
        t0 = float(entry["t0"])
        t1 = float(entry["t1"])
        if t0 <= t_s <= t1:
            dur = max(0.01, t1 - t0)
            eff_in = min(in_dur, dur * 0.28)
            eff_out = min(out_dur, dur * 0.28)
            dt = t_s - t0
            if dt < eff_in:
                u = _clamp(dt / max(0.001, eff_in), 0.0, 1.0)
                e = 1.0 - (1.0 - u) ** 3
                return (entry, e, e)
            if dt > dur - eff_out:
                u = _clamp((dt - (dur - eff_out)) / max(0.001, eff_out), 0.0, 1.0)
                e = 1.0 - (u ** 3)
                return (entry, e, e)
            return (entry, 1.0, 1.0)
    return (None, 0.0, 0.0)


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
    """Draws the prominent Day 70 multi-stage Space Age rocket liftoff beside the Original Cave."""
    t_eff = max(0.0, float(t_s))
    ignite_t = 0.85
    liftoff_t = 1.85
    launch_t = max(0.0, t_eff - liftoff_t)
    lift = (launch_t ** 2.18) * 19.5 * zoom
    if t_eff >= ignite_t and launch_t < 4.8:
        rumble = 4.2 if launch_t < 1.6 else 1.8
        shake = math.sin(t_eff * 62.0) * rumble * zoom
    else:
        shake = 0.0
    rx = sx + shake
    ry = sy - lift

    # Concrete & neon-lit orbital launchpad deck with flame deflector pit
    pad_rx, pad_ry = 76.0 * zoom, 36.0 * zoom
    draw.ellipse((sx - pad_rx - 4 * zoom, sy - pad_ry + 4 * zoom, sx + pad_rx + 4 * zoom, sy + pad_ry + 8 * zoom), fill=(8, 12, 22, 165))
    draw.ellipse((sx - pad_rx, sy - pad_ry, sx + pad_rx, sy + pad_ry), fill=(46, 56, 74, 240), outline=(88, 240, 255, 240), width=max(2, int(3.2 * zoom)))
    draw.ellipse((sx - pad_rx * 0.68, sy - pad_ry * 0.66, sx + pad_rx * 0.68, sy + pad_ry * 0.66), fill=(28, 34, 46, 245), outline=(255, 196, 72, 210), width=max(1, int(2.0 * zoom)))

    # Tall truss gantry tower on left of pad with retracting umbilical arm
    gx0 = sx - 52.0 * zoom
    gx1 = sx - 38.0 * zoom
    gtop = sy - 134.0 * zoom
    draw.rectangle((gx0, gtop, gx1, sy - 4 * zoom), fill=(86, 98, 118, 235), outline=_CHIBI_OUTLINE, width=max(1, int(1.6 * zoom)))
    for step_y in range(1, 6):
        y_a = sy - 4 * zoom - (step_y - 1) * 26.0 * zoom
        y_b = sy - 4 * zoom - step_y * 26.0 * zoom
        draw.line((gx0, y_a, gx1, y_b), fill=(196, 212, 230, 220), width=max(1, int(1.4 * zoom)))
        draw.line((gx1, y_a, gx0, y_b), fill=(196, 212, 230, 220), width=max(1, int(1.4 * zoom)))
    retract = _clamp((t_eff - ignite_t) / 0.9, 0.0, 1.0)
    arm_len = (34.0 * (1.0 - 0.65 * retract)) * zoom
    draw.line((gx1, sy - 86.0 * zoom, gx1 + arm_len, sy - 86.0 * zoom - retract * 18.0 * zoom), fill=(228, 86, 62, 240), width=max(2, int(3.0 * zoom)))
    # Top red beacon light on gantry tower
    b_pulse = 0.55 + 0.45 * math.sin(t_eff * 9.0)
    draw.ellipse((gx0 + 3 * zoom, gtop - 8 * zoom, gx1 - 3 * zoom, gtop), fill=(255, 68, 68, int(165 + 90 * b_pulse)))

    # Venting cryogenic white steam before ignition
    if t_eff < liftoff_t + 0.8:
        v_fade = _clamp(1.0 - max(0.0, t_eff - liftoff_t) / 0.8, 0.0, 1.0)
        for vi in range(4):
            vu = (t_eff * 0.75 + vi * 0.25) % 1.0
            vx = sx + (18.0 + vu * 34.0) * zoom
            vy = sy - (62.0 + vu * 18.0) * zoom
            vr = (4.5 + vu * 9.5) * zoom
            draw.ellipse((vx - vr, vy - vr * 0.7, vx + vr, vy + vr * 0.7), fill=(236, 246, 255, int(118 * (1.0 - vu) * v_fade)))

    # Intense ignition flash glow + expanding white/orange exhaust smoke clouds across launchpad!
    if t_eff >= ignite_t and launch_t < 11.5:
        ramp = _clamp((t_eff - ignite_t) / 0.85, 0.0, 1.0)
        smoke_fade = ramp * _clamp(1.0 - max(0.0, launch_t - 5.5) / 6.0, 0.0, 1.0)
        ign_alpha = int(205 * ramp * _clamp(1.0 - launch_t / 4.2, 0.25, 1.0))
        _draw_radial_glow(draw, sx, sy + 2 * zoom, (78.0 + ramp * 58.0) * zoom, (255, 142, 36), ign_alpha)
        for k in range(12):
            ang = k * (math.pi / 6.0) + t_eff * 0.75
            spread = (18.0 + ramp * 22.0 + min(launch_t, 4.2) * 28.0) * zoom * (0.62 + 0.38 * math.sin(ang * 2.3 + k))
            cx_s = sx + math.cos(ang) * spread
            cy_s = sy + math.sin(ang) * spread * 0.44 - min(launch_t, 2.0) * 4.0 * zoom
            sr = (14.0 + (k % 3) * 8.0 + min(launch_t, 3.0) * 10.0) * zoom
            # Inner clouds tinted warm fiery orange by nozzle light; outer billows dense luminous white!
            is_orange_lit = (k % 3 == 0) and (launch_t < 4.0)
            col_s = (255, 184, 108, int(175 * smoke_fade)) if is_orange_lit else (240, 244, 252, int(185 * smoke_fade))
            draw.ellipse((cx_s - sr, cy_s - sr * 0.70, cx_s + sr, cy_s + sr * 0.70), fill=col_s)

    if ry < -340:
        return

    # Layered accelerating exhaust flame plume (core engine + twin side SRB plumes)
    if t_eff >= ignite_t:
        ramp_p = _clamp((t_eff - ignite_t) / 0.70, 0.25, 1.0)
        flk = 1.0 + 0.22 * math.sin(t_eff * 42.0)
        plen = (52.0 + min(launch_t, 4.5) * 36.0) * zoom * flk * ramp_p
        _draw_radial_glow(draw, rx, ry + 26 * zoom, (68.0 + min(launch_t, 3.0) * 18.0) * zoom * flk, (255, 138, 32), int(195 * ramp_p))
        for side_srb in (-1.0, 1.0):
            bx_n = rx + side_srb * 23.0 * zoom
            spl = plen * 0.68
            draw.polygon([(bx_n - 8 * zoom, ry + 2 * zoom), (bx_n, ry + spl), (bx_n + 8 * zoom, ry + 2 * zoom)], fill=(255, 108, 22, 238))
            draw.polygon([(bx_n - 4.5 * zoom, ry + 2 * zoom), (bx_n, ry + spl * 0.62), (bx_n + 4.5 * zoom, ry + 2 * zoom)], fill=(255, 242, 168, 248))
        draw.polygon([(rx - 18 * zoom, ry), (rx, ry + plen * 1.18), (rx + 18 * zoom, ry)], fill=(255, 92, 18, 242))
        draw.polygon([(rx - 13 * zoom, ry), (rx, ry + plen * 0.92), (rx + 13 * zoom, ry)], fill=(255, 168, 38, 248))
        draw.polygon([(rx - 7.5 * zoom, ry), (rx, ry + plen * 0.62), (rx + 7.5 * zoom, ry)], fill=(255, 252, 224, 255))

    # Multi-stage metallic Space Age rocket fuselage, twin side SRB boosters, stage rings, porthole & fairing
    bw = 18.0 * zoom
    bh = 104.0 * zoom
    ow = max(2, int(round(2.0 * min(1.5, zoom))))
    # Twin side solid rocket boosters (SRBs)
    for side_srb in (-1.0, 1.0):
        bx_c = rx + side_srb * (bw + 7.5 * zoom)
        srb_w = 7.5 * zoom
        srb_h = 62.0 * zoom
        fill_srb = (232, 238, 248) if side_srb < 0 else (196, 208, 224)
        draw.rounded_rectangle((bx_c - srb_w, ry - srb_h, bx_c + srb_w, ry + 2 * zoom), radius=max(2, int(3 * zoom)), fill=fill_srb, outline=_CHIBI_OUTLINE, width=ow)
        draw.polygon([(bx_c - srb_w, ry - srb_h + 2 * zoom), (bx_c, ry - srb_h - 17 * zoom), (bx_c + srb_w, ry - srb_h + 2 * zoom)], fill=(228, 72, 54), outline=_CHIBI_OUTLINE, width=ow)
        draw.rectangle((bx_c - srb_w + 1, ry - 18 * zoom, bx_c + srb_w - 1, ry - 11 * zoom), fill=(48, 56, 72))
    # Swept crimson/gold aero tail fins
    draw.polygon([(rx - bw, ry - 4 * zoom), (rx - bw * 2.25, ry + 14 * zoom), (rx - bw, ry - 30 * zoom)], fill=(224, 58, 48), outline=_CHIBI_OUTLINE, width=ow)
    draw.polygon([(rx + bw, ry - 4 * zoom), (rx + bw * 2.25, ry + 14 * zoom), (rx + bw, ry - 30 * zoom)], fill=(176, 42, 36), outline=_CHIBI_OUTLINE, width=ow)
    # Main core stage body + shaded right half + glossy left highlight
    draw.rounded_rectangle((rx - bw, ry - bh, rx + bw, ry), radius=max(3, int(6 * zoom)), fill=(242, 248, 255), outline=_CHIBI_OUTLINE, width=ow)
    draw.rectangle((rx, ry - bh + 2 * zoom, rx + bw - 1, ry - 1), fill=(196, 210, 228))
    draw.rectangle((rx - bw + 3 * zoom, ry - bh + 6 * zoom, rx - bw + 7 * zoom, ry - 6 * zoom), fill=(255, 255, 255, 195))
    # Stage interstage dark bands & glowing cyan telemetry stripe
    for band_y, band_col in ((0.28, (36, 44, 60)), (0.56, (36, 44, 60)), (0.60, (78, 240, 255))):
        by_s = ry - bh * band_y
        draw.rectangle((rx - bw + 1, by_s - 3.5 * zoom, rx + bw - 1, by_s + 3.5 * zoom), fill=band_col)
    # Pointed nose fairing + glowing gold/cyan tip spire
    draw.polygon([(rx - bw, ry - bh + 4 * zoom), (rx, ry - bh - 40 * zoom), (rx + bw, ry - bh + 4 * zoom)], fill=(230, 64, 52), outline=_CHIBI_OUTLINE, width=ow)
    draw.line((rx, ry - bh - 40 * zoom, rx, ry - bh - 54 * zoom), fill=(255, 224, 96), width=max(2, int(2.4 * zoom)))
    # Glowing cyan crew capsule porthole window
    draw.ellipse((rx - 8.5 * zoom, ry - bh * 0.76 - 8.5 * zoom, rx + 8.5 * zoom, ry - bh * 0.76 + 8.5 * zoom), fill=(76, 236, 255), outline=_CHIBI_OUTLINE, width=ow)
    draw.ellipse((rx - 4.8 * zoom, ry - bh * 0.76 - 5.2 * zoom, rx - 1.2 * zoom, ry - bh * 0.76 - 1.6 * zoom), fill=(242, 254, 255))


def _draw_lunar_rocket_stage(
    draw: ImageDraw.ImageDraw,
    sx: float,
    sy: float,
    zoom: float,
    day: int,
    season_length: int = 70,
    t_s: float = 1.4,
) -> None:
    """Draws the progressive final-week Lunar launchpad, gantry tower & rocket assembly (Day s_len-6 -> Blast Off!)."""
    days_left = max(0, int(season_length) - int(day))
    if days_left <= 0:
        _draw_finale_rocket(draw, sx, sy, zoom, t_s)
        return

    # Stage 1 (T-6 / Day 64+): octagonal concrete blast pad + hazard rim + glowing cyan guidance ring
    pad_r = 52.0 * zoom
    draw.ellipse((sx - pad_r, sy - pad_r * 0.50, sx + pad_r, sy + pad_r * 0.50), fill=(48, 58, 74, 232), outline=(244, 194, 52, 225), width=max(2, int(3 * zoom)))
    inner_r = 36.0 * zoom
    draw.ellipse((sx - inner_r, sy - inner_r * 0.48, sx + inner_r, sy + inner_r * 0.48), fill=(32, 40, 52, 240), outline=(86, 236, 255, 225), width=max(2, int(2.4 * zoom)))

    # Stage 2 (T-5 / Day 65+): tall red-and-white steel lattice gantry tower + top crane arm
    if days_left <= 5:
        gx = sx - 38.0 * zoom
        gw = 10.0 * zoom
        gh = 108.0 * zoom
        draw.rectangle((gx - gw, sy - gh, gx + gw, sy - 4 * zoom), fill=(112, 124, 142, 220), outline=(28, 34, 44), width=max(1, int(2 * zoom)))
        for st_i in range(6):
            y0_g = sy - 8 * zoom - st_i * (gh / 6.2)
            y1_g = y0_g - (gh / 6.2)
            col_s = (224, 68, 56, 235) if st_i % 2 == 0 else (238, 242, 248, 235)
            draw.line((gx - gw, y0_g, gx + gw, y1_g), fill=col_s, width=max(1, int(2.2 * zoom)))
            draw.line((gx + gw, y0_g, gx - gw, y1_g), fill=col_s, width=max(1, int(2.2 * zoom)))
        # Horizontal service crane arm
        draw.line((gx, sy - gh + 8 * zoom, sx + 18 * zoom, sy - gh + 8 * zoom), fill=(244, 194, 52, 240), width=max(2, int(3.2 * zoom)))

    # Stage 3 (T-4 / Day 66+): first-stage white/slate booster hull vertical on the pad
    if days_left <= 4:
        bw = 16.0 * zoom
        bh_1 = 50.0 * zoom
        draw.polygon([(sx - bw, sy - 4 * zoom), (sx - bw * 1.85, sy + 11 * zoom), (sx - bw, sy - 24 * zoom)], fill=(218, 60, 52), outline=_CHIBI_OUTLINE, width=max(1, int(2 * zoom)))
        draw.polygon([(sx + bw, sy - 4 * zoom), (sx + bw * 1.85, sy + 11 * zoom), (sx + bw, sy - 24 * zoom)], fill=(174, 42, 36), outline=_CHIBI_OUTLINE, width=max(1, int(2 * zoom)))
        draw.rounded_rectangle((sx - bw, sy - bh_1, sx + bw, sy), radius=max(2, int(5 * zoom)), fill=(232, 238, 248), outline=_CHIBI_OUTLINE, width=max(1, int(2 * zoom)))
        draw.rectangle((sx, sy - bh_1, sx + bw, sy), fill=(190, 202, 220))
        # Umbilical walkway from gantry to booster
        draw.line((sx - 28 * zoom, sy - 34 * zoom, sx - bw, sy - 34 * zoom), fill=(210, 220, 234), width=max(2, int(3 * zoom)))

    # Stage 4 (T-3 / Day 67+): upper lunar stage, porthole, crimson nose cone & escape spire
    if days_left <= 3:
        bw = 15.0 * zoom
        bh_full = 84.0 * zoom
        draw.rounded_rectangle((sx - bw, sy - bh_full, sx + bw, sy - 46 * zoom), radius=max(2, int(5 * zoom)), fill=(242, 246, 254), outline=_CHIBI_OUTLINE, width=max(1, int(2 * zoom)))
        draw.rectangle((sx, sy - bh_full, sx + bw, sy - 46 * zoom), fill=(198, 210, 226))
        draw.polygon([(sx - bw, sy - bh_full + 4 * zoom), (sx, sy - bh_full - 34 * zoom), (sx + bw, sy - bh_full + 4 * zoom)], fill=(228, 66, 56), outline=_CHIBI_OUTLINE, width=max(1, int(2 * zoom)))
        draw.line((sx, sy - bh_full - 34 * zoom, sx, sy - bh_full - 48 * zoom), fill=(246, 250, 255), width=max(1, int(2.2 * zoom)))
        draw.ellipse((sx - 6.5 * zoom, sy - 64 * zoom - 6.5 * zoom, sx + 6.5 * zoom, sy - 64 * zoom + 6.5 * zoom), fill=(86, 232, 255), outline=_CHIBI_OUTLINE, width=max(1, int(2 * zoom)))
        draw.line((sx - 28 * zoom, sy - 68 * zoom, sx - bw, sy - 68 * zoom), fill=(210, 220, 234), width=max(2, int(2.8 * zoom)))

    # Stage 5 (T-2 / Day 68+): cryogenic fueling cyan glow + venting LOX steam plumes
    if days_left <= 2:
        pulse = 0.78 + 0.22 * math.sin(t_s * 5.2)
        _draw_radial_glow(draw, sx, sy - 10 * zoom, 62.0 * zoom * pulse, (86, 232, 255), 115)
        for v_i in range(4):
            vx = sx + (18 + v_i * 11) * zoom + math.sin(t_s * 3.0 + v_i) * 4 * zoom
            vy = sy - (46 + v_i * 7) * zoom
            vr = (6.5 + v_i * 3.2) * zoom
            draw.ellipse((vx - vr, vy - vr * 0.7, vx + vr, vy + vr * 0.7), fill=(228, 246, 255, max(35, 130 - v_i * 25)))

    # Stage 6 (T-1 / Day 69): pre-ignition amber/cyan floodlights + heavy steam + blinking tower beacon
    if days_left == 1:
        flk = 0.82 + 0.18 * math.sin(t_s * 14.0)
        _draw_radial_glow(draw, sx, sy + 2 * zoom, 56.0 * zoom * flk, (255, 168, 52), 145)
        for k in range(5):
            cx_s = sx + (k - 2) * 18.0 * zoom
            cy_s = sy + (4 + (k % 2) * 5) * zoom
            sr = (12.0 + (k % 3) * 4.5) * zoom
            draw.ellipse((cx_s - sr, cy_s - sr * 0.65, cx_s + sr, cy_s + sr * 0.65), fill=(238, 242, 248, 155))
        _draw_radial_glow(draw, sx - 38.0 * zoom, sy - 112.0 * zoom, 16.0 * zoom * flk, (255, 72, 62), 210)


def _draw_disaster_scene(
    draw: ImageDraw.ImageDraw,
    w: int,
    h: int,
    to_screen: Any,
    zoom: float,
    day: int,
    raw_era: str,
    season_name: str,
    disaster_name: str,
    t_s: float = 1.0,
    is_ice_warning: bool = False,
    is_flood_warning: bool = False,
    is_solar_flare: bool = False,
    fade: float = 1.0,
    meander: float = 88.0,
    draw_raider_ships: bool = False,
    epidemic_name: str = "",
) -> bool:
    """Renders dramatic, unmistakable in-village visual effects for all 10 disasters + historic epidemics + aurora + Day 1 snow.
    Returns True if a crisis/weather/winter effect was drawn so callers can skip conflicting clear-sky overlays."""
    dl = str(disaster_name or "").lower()
    f = _clamp(float(fade), 0.0, 1.0)
    sc_w = w / float(OUT_W)

    def _feathered_top_band(rgb: tuple[int, int, int], max_alpha: int, height_frac: float, steps: int = 8) -> None:
        band_h = int(h * height_frac)
        step_h = max(1, band_h // steps)
        for st_i in range(steps):
            frac = 1.0 - (st_i / float(steps))
            a_st = int(max_alpha * (frac ** 1.45) * max(0.7, f))
            if a_st > 0:
                draw.rectangle((0, st_i * step_h, w, (st_i + 1) * step_h), fill=(*rgb, a_st))

    is_ice = is_ice_warning or ("ice" in dl) or ("blizzard" in dl) or (season_name == "Frostpunk Ice Age")
    is_flood = is_flood_warning or ("flood" in dl) or ("deluge" in dl)
    is_volcano = ("volcan" in dl) or ("ash" in dl) or (season_name == "Earth" and day in (20, 21) and not dl)
    is_plague = ("plague" in dl) or ("pestilence" in dl) or ("black death" in dl)
    is_raider = ("raider" in dl) or ("armada" in dl) or ("pirate" in dl)
    is_smog = ("smog" in dl)
    is_superstorm = ("superstorm" in dl) or ("hurricane" in dl) or ("storm" in dl and not is_smog)
    is_emp = ("emp" in dl) or ("blackout" in dl) or ("cyber" in dl)
    is_drought = ("drought" in dl) or ("heatwave" in dl)
    is_aurora = is_solar_flare or ("flare" in dl) or ("aurora" in dl) or (season_name == "Earth" and day == 69)

    if is_ice:
        base_a = 54 if season_name != "Frostpunk Ice Age" else 34
        tint_a = min(74, int((base_a + (18 if "ice" in dl else 0)) * max(0.75, f)))
        draw.rectangle((0, 0, w, h), fill=(116, 184, 236, tint_a))
        # Slanted wind-driven blizzard streaks
        if "ice" in dl or is_ice_warning:
            st_col = (232, 248, 255, int(162 * max(0.55, f)))
            for s_i in range(32):
                sx_l = ((s_i * 197 * sc_w + t_s * 720 * sc_w) % (w + 180 * sc_w)) - 90 * sc_w
                sy_l = ((s_i * 263 * sc_w + t_s * 1020 * sc_w) % (h + 180 * sc_w)) - 90 * sc_w
                draw.line((sx_l, sy_l, sx_l - 34 * sc_w, sy_l + 58 * sc_w), fill=st_col, width=max(1, int(2.2 * sc_w)))
        for s_i in range(ICE_SNOW_PARTICLE_COUNT):
            drift_vx = (92.0 + (s_i % 5) * 24.0) * sc_w
            fall_vy = (148.0 + (s_i % 6) * 28.0) * sc_w
            sway_x = math.sin(t_s * (1.8 + (s_i % 4) * 0.45) + s_i * 1.13) * (14.0 + (s_i % 3) * 6.0) * sc_w
            sx_f = ((s_i * 193 * sc_w + t_s * drift_vx + sway_x) % (w + 40)) - 20.0
            sy_f = ((s_i * 229 * sc_w + t_s * fall_vy) % (h + 40)) - 20.0
            fr = (2.4 + (s_i % 4) * 1.2) * sc_w
            hr = fr * 1.85
            draw.ellipse((sx_f - hr, sy_f - hr, sx_f + hr, sy_f + hr), fill=(208, 238, 255, 92))
            draw.ellipse((sx_f - fr, sy_f - fr, sx_f + fr, sy_f + fr), fill=(252, 254, 255, 228 if s_i % 2 == 0 else 196))
        return True

    if is_flood:
        heavy = ("flood" in dl) or ("deluge" in dl)
        draw.rectangle((0, 0, w, h), fill=(36, 98, 158, int((52 if heavy else 32) * max(0.7, f))))
        # Swirling floodwater whitecaps & drifting wooden crates/debris along swollen river & lower village!
        for c_i in range(14 if heavy else 8):
            wx_c = 560.0 + ((c_i * 112.0 + t_s * (44.0 + (c_i % 3) * 16.0)) % 1320.0)
            wy_c = river_center_y(wx_c, meander=meander) + (-105.0 if (heavy and c_i % 3 == 0) else ((c_i * 37) % 130 - 65))
            csx, csy = to_screen(wx_c, wy_c)
            if -60 <= csx <= w + 60 and -40 <= csy <= h + 40:
                wl = (24.0 + (c_i % 3) * 10.0) * zoom
                draw.arc((csx - wl, csy - 6 * zoom, csx + wl, csy + 8 * zoom), 190, 350, fill=(224, 246, 255, int(195 * max(0.6, f))), width=max(1, int(2.6 * zoom)))
                if heavy and c_i % 3 == 1:
                    # Floating timber log
                    draw.rounded_rectangle((csx - 14 * zoom, csy - 3 * zoom, csx + 14 * zoom, csy + 3 * zoom), radius=2, fill=(104, 68, 36, 220), outline=(46, 28, 14, 200), width=1)
        # Expanding splash ripples across standing street puddles on Day 14 Great Flood
        if heavy:
            for p_i, (px_w, py_w) in enumerate(((880, 1740), (1080, 1690), (1320, 1715), (1495, 1745), (960, 1620), (1410, 1605))):
                psx, psy = to_screen(px_w, py_w)
                cyc = (t_s * 1.1 + p_i * 0.21) % 1.0
                rr = (10.0 + cyc * 34.0) * zoom
                draw.ellipse((psx - rr, psy - rr * 0.44, psx + rr, psy + rr * 0.44), outline=(218, 246, 255, int(185 * (1.0 - cyc))), width=max(1, int(2.2 * zoom)))
        # Dense slanted rain sheets
        rain_n = 64 if heavy else 38
        r_col = (214, 242, 255, int((185 if heavy else 140) * max(0.65, f)))
        for s_i in range(rain_n):
            srx = ((s_i * 157 * sc_w + t_s * 540 * sc_w) % (w + 140 * sc_w)) - 70 * sc_w
            sry = ((s_i * 211 * sc_w + t_s * 1380 * sc_w) % (h + 140 * sc_w)) - 70 * sc_w
            draw.line((srx, sry, srx - 24 * sc_w, sry + 52 * sc_w), fill=r_col, width=max(1, int((2.4 if heavy else 1.8) * sc_w)))
        return True

    if is_volcano:
        is_peak = ("volcan" in dl) or ("ash" in dl) or (day == 21)
        # Smooth feathered fiery pyroclastic sky haze + warm magma under-glow (zero hard seam!)
        draw.rectangle((0, 0, w, h), fill=(58, 34, 26, int((56 if is_peak else 30) * max(0.7, f))))
        _feathered_top_band((28, 20, 20), 132 if is_peak else 74, 0.42, steps=10)
        # Billowing dark charcoal eruption plumes + glowing lava glow rising right out of the 2 visible 536 AD volcano craters!
        for vx_w, vy_w in ((955.0, 98.0), (1200.0, 88.0)):
            vsx, vsy = to_screen(vx_w, vy_w)
            _draw_radial_glow(draw, vsx, vsy + 18 * zoom, (195.0 if is_peak else 135.0) * zoom, (255, 88, 22), int((188 if is_peak else 128) * max(0.7, f)))
            for p_i in range(7 if is_peak else 4):
                drift = math.sin(t_s * 1.4 + p_i * 0.9) * 18.0 * zoom + (p_i - 2.5) * 32.0 * zoom
                px_c = vsx + drift
                py_c = vsy + (p_i * 14.0 - 18.0) * zoom
                pr_c = (46.0 + p_i * 16.0) * zoom
                draw.ellipse((px_c - pr_c, py_c - pr_c * 0.56, px_c + pr_c, py_c + pr_c * 0.56), fill=(38, 32, 32, max(40, int((156 - p_i * 14) * max(0.65, f)))))
            # Glowing volcanic lava bombs arcing out
            if is_peak:
                for b_i in range(5):
                    bu = (t_s * 0.9 + b_i * 0.21) % 1.0
                    bx_b = vsx + (b_i - 2) * (62.0 * bu) * zoom
                    by_b = vsy + (165.0 * bu * bu - 28.0 * bu) * zoom
                    draw.ellipse((bx_b - 5 * zoom, by_b - 5 * zoom, bx_b + 5 * zoom, by_b + 5 * zoom), fill=(255, 206, 68, 235))
        # Dark falling ash flakes + glowing orange magma embers across the whole city!
        for a_i in range(48 if is_peak else 26):
            ax_f = ((a_i * 173 * sc_w + t_s * 74 * sc_w + math.sin(t_s * 1.9 + a_i) * 16 * sc_w) % (w + 30)) - 15
            ay_f = ((a_i * 227 * sc_w + t_s * (115 + (a_i % 4) * 28) * sc_w) % (h + 30)) - 15
            if a_i % 3 == 0:
                er = (2.8 + (a_i % 3) * 1.3) * sc_w
                draw.ellipse((ax_f - er * 1.9, ay_f - er * 1.9, ax_f + er * 1.9, ay_f + er * 1.9), fill=(255, 96, 22, 95))
                draw.ellipse((ax_f - er, ay_f - er, ax_f + er, ay_f + er), fill=(255, 202, 76, 238))
            else:
                ar = (2.6 + (a_i % 4) * 1.0) * sc_w
                draw.ellipse((ax_f - ar, ay_f - ar * 0.72, ax_f + ar, ay_f + ar * 0.72), fill=(52, 46, 44, 198))
        return True

    if is_plague:
        # Eerie desaturated sickly emerald-olive veil
        draw.rectangle((0, 0, w, h), fill=(56, 94, 42, int(68 * max(0.75, f))))
        # Rolling toxic green miasma fog pools drifting across city districts & streets!
        fog_spots = (
            (860, 920, 210), (1490, 960, 225), (960, 1340, 240), (1440, 1410, 230),
            (1190, 1180, 215), (780, 1560, 200), (1560, 1620, 210), (1180, 1680, 235),
        )
        for fi, (fx_w, fy_w, fr_w) in enumerate(fog_spots):
            swx = fx_w + math.sin(t_s * 0.7 + fi * 1.3) * 34.0
            swy = fy_w + math.cos(t_s * 0.55 + fi * 1.1) * 16.0
            fsx, fsy = to_screen(swx, swy)
            rr = fr_w * zoom
            draw.ellipse((fsx - rr, fsy - rr * 0.52, fsx + rr, fsy + rr * 0.52), fill=(92, 168, 66, int(66 * max(0.7, f))))
            draw.ellipse((fsx - rr * 0.62, fsy - rr * 0.34, fsx + rr * 0.62, fsy + rr * 0.34), fill=(148, 224, 96, int(52 * max(0.7, f))))
        # 5 glowing quarantine braziers placed around the plaza & avenues
        for bi, (bx_w, by_w) in enumerate(((1020, 1080), (1380, 1080), (980, 1360), (1420, 1360), (1200, 1520))):
            bsx, bsy = to_screen(bx_w, by_w)
            flk = 0.85 + 0.15 * math.sin(t_s * 12.0 + bi * 2.1)
            _draw_radial_glow(draw, bsx, bsy - 8 * zoom, 56.0 * zoom * flk, (255, 148, 36), 140)
            draw.rectangle((bsx - 10 * zoom, bsy - 6 * zoom, bsx + 10 * zoom, bsy + 8 * zoom), fill=(52, 46, 42), outline=(22, 18, 16), width=1)
            draw.polygon([(bsx - 11 * zoom, bsy - 5 * zoom), (bsx, bsy - 32 * zoom * flk), (bsx + 11 * zoom, bsy - 5 * zoom)], fill=(255, 114, 24, 245))
            draw.polygon([(bsx - 6 * zoom, bsy - 5 * zoom), (bsx, bsy - 21 * zoom * flk), (bsx + 6 * zoom, bsy - 5 * zoom)], fill=(255, 232, 98, 250))
        # Dark circling crows soaring overhead across the stricken village
        for ci in range(11):
            ang = t_s * (0.65 + (ci % 3) * 0.18) + ci * 0.58
            cx_w = PLAZA_X + math.cos(ang) * (180.0 + (ci % 4) * 125.0)
            cy_w = (PLAZA_Y + 40.0) + math.sin(ang) * (110.0 + (ci % 3) * 115.0)
            csx, csy = to_screen(cx_w, cy_w)
            flap = math.sin(t_s * 8.5 + ci * 1.7) * 5.0 * sc_w
            sp_c = (13.0 - (ci % 3) * 1.5) * sc_w
            draw.line([(csx - sp_c, csy + flap), (csx, csy - 2 * sc_w), (csx + sp_c, csy + flap)], fill=(18, 22, 18, 228), width=max(2, int(3.0 * sc_w)))
        return True

    if is_raider:
        # Smoky crimson-amber coastal siege atmosphere
        draw.rectangle((0, 0, w, h), fill=(118, 44, 26, int(52 * max(0.75, f))))
        if draw_raider_ships:
            for b_idx, bx_w in enumerate((640.0, 860.0, 1045.0, 1380.0, 1650.0)):
                by_w = river_center_y(bx_w, meander=meander) + (-16.0 if b_idx % 2 == 0 else 14.0)
                bsx, bsy = to_screen(bx_w, by_w)
                _draw_era_boat(draw, bsx, bsy, zoom, 1 if b_idx % 2 == 0 else -1, raw_era=raw_era, is_raider=True)
        # 5 roaring shore fire plumes + billowing black smoke along the riverfront & docks!
        for fi, fx_w in enumerate((760.0, 965.0, 1110.0, 1340.0, 1585.0)):
            fy_w = river_center_y(fx_w, meander=meander) - 108.0 - (fi % 2) * 34.0
            fsx, fsy = to_screen(fx_w, fy_w)
            flk = 0.86 + 0.18 * math.sin(t_s * 13.0 + fi * 1.8)
            for sm_k in range(4):
                sx_s = fsx + (sm_k * 12 + math.sin(t_s * 2.2 + fi + sm_k) * 8) * zoom
                sy_s = fsy - (38 + sm_k * 28) * zoom
                sr_s = (20 + sm_k * 10) * zoom
                draw.ellipse((sx_s - sr_s, sy_s - sr_s * 0.72, sx_s + sr_s, sy_s + sr_s * 0.72), fill=(32, 26, 24, max(35, 148 - sm_k * 28)))
            _draw_radial_glow(draw, fsx, fsy - 16 * zoom, 78.0 * zoom * flk, (255, 106, 24), 175)
            draw.polygon([(fsx - 24 * zoom, fsy + 8 * zoom), (fsx, fsy - 64 * zoom * flk), (fsx + 24 * zoom, fsy + 8 * zoom)], fill=(255, 86, 18, 246))
            draw.polygon([(fsx - 13 * zoom, fsy + 6 * zoom), (fsx, fsy - 42 * zoom * flk), (fsx + 13 * zoom, fsy + 6 * zoom)], fill=(255, 224, 86, 252))
        # Flaming arrow volleys arcing northward from the pirate fleet into the village!
        for ai in range(6):
            sx_w = 700.0 + ai * 185.0
            sy_w = river_center_y(sx_w, meander=meander) - 12.0
            ex_w = sx_w + (60.0 if ai % 2 == 0 else -55.0)
            ey_w = sy_w - 390.0 - (ai % 3) * 75.0
            pts = []
            for st in range(9):
                u = st / 8.0
                px_a = sx_w + (ex_w - sx_w) * u
                py_a = sy_w + (ey_w - sy_w) * u - 145.0 * math.sin(u * math.pi)
                pts.append(to_screen(px_a, py_a))
            draw.line(pts, fill=(255, 148, 42, 165), width=max(1, int(2.6 * zoom)))
            tip_u = (0.35 + (t_s * 0.85 + ai * 0.19) % 0.60)
            tx_a = sx_w + (ex_w - sx_w) * tip_u
            ty_a = sy_w + (ey_w - sy_w) * tip_u - 145.0 * math.sin(tip_u * math.pi)
            tsx, tsy = to_screen(tx_a, ty_a)
            _draw_radial_glow(draw, tsx, tsy, 22.0 * zoom, (255, 136, 32), 205)
            draw.ellipse((tsx - 5 * zoom, tsy - 5 * zoom, tsx + 5 * zoom, tsy + 5 * zoom), fill=(255, 244, 152, 252))
        return True

    if is_smog:
        # Heavy amber-ochre Industrial smog haze + dark factory smoke banks + glowing streetlamps + acid rain!
        draw.rectangle((0, 0, w, h), fill=(116, 86, 36, int(92 * max(0.75, f))))
        for ci in range(10):
            cx_s = ((ci * 185 * sc_w + t_s * (32 + (ci % 3) * 12) * sc_w) % (w + 260 * sc_w)) - 130 * sc_w
            cy_s = (160 + (ci % 5) * 215) * sc_w + math.sin(t_s * 0.8 + ci) * 18 * sc_w
            cr_x = (175 + (ci % 3) * 55) * sc_w
            cr_y = (78 + (ci % 2) * 28) * sc_w
            draw.ellipse((cx_s - cr_x, cy_s - cr_y, cx_s + cr_x, cy_s + cr_y), fill=(48, 42, 34, int(96 * max(0.7, f))))
        # Warm glowing gas streetlamps piercing through the thick smog
        for lx_w, ly_w in ((920, 1020), (1480, 1020), (880, 1340), (1520, 1340), (1200, 1200), (1050, 1620), (1350, 1620)):
            lsx, lsy = to_screen(lx_w, ly_w)
            _draw_radial_glow(draw, lsx, lsy, 84.0 * zoom, (255, 194, 76), 132)
            draw.ellipse((lsx - 5 * zoom, lsy - 5 * zoom, lsx + 5 * zoom, lsy + 5 * zoom), fill=(255, 244, 186, 240))
        # Yellow-grey acid rain drizzle
        for ri in range(44):
            rx_a = ((ri * 163 * sc_w + t_s * 340 * sc_w) % (w + 100 * sc_w)) - 50 * sc_w
            ry_a = ((ri * 223 * sc_w + t_s * 1040 * sc_w) % (h + 100 * sc_w)) - 50 * sc_w
            draw.line((rx_a, ry_a, rx_a - 16 * sc_w, ry_a + 38 * sc_w), fill=(214, 206, 124, 135), width=max(1, int(1.9 * sc_w)))
        return True

    if is_superstorm:
        # Dark bruised indigo superstorm sky (feathered seamlessly!) + branching white-cyan lightning + torrential rain!
        draw.rectangle((0, 0, w, h), fill=(18, 30, 56, int(102 * max(0.75, f))))
        _feathered_top_band((10, 16, 32), 132, 0.38, steps=10)
        # 2 dramatic jagged branching lightning bolts with wide electric flash glow!
        bolt_specs = [
            (w * 0.29, h * 0.08, h * 0.56, 1.0),
            (w * 0.72, h * 0.10, h * 0.50, -1.0),
        ]
        for bi, (bx0, by0, by1, side_b) in enumerate(bolt_specs):
            # Subtle flash pulse in video while always crisp & striking on still frames
            flash_k = 0.72 + 0.28 * abs(math.sin(t_s * 5.2 + bi * 1.9))
            pts = [(bx0, by0)]
            segs = 8
            cur_x = bx0
            for si in range(1, segs + 1):
                u = si / float(segs)
                cur_x += side_b * (28.0 if si % 2 == 1 else -22.0) * sc_w + math.sin(si * 2.3 + bi) * 14.0 * sc_w
                pts.append((cur_x, by0 + (by1 - by0) * u))
            _draw_radial_glow(draw, pts[0][0], pts[0][1] + 20 * sc_w, 165.0 * sc_w, (148, 224, 255), int(118 * flash_k))
            _draw_radial_glow(draw, pts[-1][0], pts[-1][1], 115.0 * sc_w, (176, 236, 255), int(142 * flash_k))
            draw.line(pts, fill=(96, 198, 255, int(138 * flash_k)), width=max(4, int(14 * sc_w)))
            draw.line(pts, fill=(214, 246, 255, int(230 * flash_k)), width=max(2, int(6 * sc_w)))
            draw.line(pts, fill=(255, 255, 255, 255), width=max(1, int(2.6 * sc_w)))
            # Side fork branch
            mid_p = pts[4]
            fork = [mid_p, (mid_p[0] - side_b * 46 * sc_w, mid_p[1] + 54 * sc_w), (mid_p[0] - side_b * 76 * sc_w, mid_p[1] + 118 * sc_w)]
            draw.line(fork, fill=(138, 222, 255, int(185 * flash_k)), width=max(2, int(4.5 * sc_w)))
            draw.line(fork, fill=(255, 255, 255, 240), width=max(1, int(1.8 * sc_w)))
        # Torrential diagonal rain sheets
        for s_i in range(72):
            srx = ((s_i * 149 * sc_w + t_s * 960 * sc_w) % (w + 180 * sc_w)) - 90 * sc_w
            sry = ((s_i * 199 * sc_w + t_s * 1640 * sc_w) % (h + 180 * sc_w)) - 90 * sc_w
            draw.line((srx, sry, srx - 38 * sc_w, sry + 68 * sc_w), fill=(208, 238, 255, 178), width=max(1, int(2.4 * sc_w)))
        return True

    if is_emp:
        # Deep midnight power-loss wash contrasting with crackling blue-violet EMP arcs & red emergency beacons!
        draw.rectangle((0, 0, w, h), fill=(8, 10, 26, int(134 * max(0.8, f))))
        # Subtle digital static glitch bars
        for gi in range(6):
            gy = int(((gi * 217 + t_s * 180) % (h - 240)) + 160)
            gh = max(2, int((4 + (gi % 3) * 3) * sc_w))
            draw.rectangle((0, gy, w, gy + gh), fill=(72, 224, 255, 42) if gi % 2 == 0 else (238, 66, 224, 36))
        # Crackling blue-violet electric EMP arcs leaping between cyber towers & plaza!
        arc_pairs = [
            ((780, 960), (1200, 1180)),
            ((1200, 1180), (1610, 990)),
            ((860, 1460), (1200, 1180)),
            ((1200, 1180), (1540, 1490)),
            ((940, 1680), (1460, 1660)),
        ]
        for ai, (p0_w, p1_w) in enumerate(arc_pairs):
            x0_s, y0_s = to_screen(p0_w[0], p0_w[1])
            x1_s, y1_s = to_screen(p1_w[0], p1_w[1])
            pts = []
            for st in range(8):
                u = st / 7.0
                jit = 0.0 if st in (0, 7) else math.sin(st * 3.1 + ai * 1.7 + t_s * 16.0) * 26.0 * sc_w
                pts.append((x0_s + (x1_s - x0_s) * u + jit * 0.55, y0_s + (y1_s - y0_s) * u + jit))
            draw.line(pts, fill=(134, 78, 255, 168), width=max(3, int(9 * sc_w)))
            draw.line(pts, fill=(92, 240, 255, 240), width=max(2, int(3.8 * sc_w)))
            draw.line(pts, fill=(246, 252, 255, 252), width=max(1, int(1.6 * sc_w)))
        # Pulsing red emergency beacons across darkened districts
        pulse_r = 0.68 + 0.32 * math.sin(t_s * 7.5)
        for rx_w, ry_w in ((880, 1020), (1520, 1040), (1200, 1180), (940, 1440), (1460, 1450), (1200, 1690)):
            rsx, rsy = to_screen(rx_w, ry_w)
            _draw_radial_glow(draw, rsx, rsy, 54.0 * zoom * pulse_r, (255, 42, 54), 178)
            draw.ellipse((rsx - 6 * zoom, rsy - 6 * zoom, rsx + 6 * zoom, rsy + 6 * zoom), fill=(255, 132, 132, 250))
        return True

    if is_drought:
        # Blazing scorched golden heatwave wash + bright sun flare at top + shimmering waves + cyan solar-shield domes!
        draw.rectangle((0, 0, w, h), fill=(224, 132, 28, int(68 * max(0.75, f))))
        _draw_radial_glow(draw, w * 0.5, h * 0.14, w * 0.58, (255, 224, 108), 112)
        # 3 translucent glowing cyan solar-shield energy domes protecting central Solarpunk districts!
        for dx_w, dy_w, dr_w in ((1200.0, 1200.0, 225.0), (885.0, 1310.0, 145.0), (1515.0, 1310.0, 145.0)):
            dsx, dsy = to_screen(dx_w, dy_w)
            rr = dr_w * zoom
            draw.ellipse((dsx - rr, dsy - rr * 0.68, dsx + rr, dsy + rr * 0.54), fill=(72, 232, 246, 48), outline=(146, 250, 255, 218), width=max(2, int(3.2 * zoom)))
            draw.arc((dsx - rr * 0.82, dsy - rr * 0.56, dsx + rr * 0.82, dsy + rr * 0.42), 205, 335, fill=(232, 255, 255, 195), width=max(1, int(2.4 * zoom)))
        # Horizontal wavy heat shimmer bands across dry sandbars & valley
        for hi in range(10):
            hy_s = (340 + hi * 135) * sc_w
            pts = [
                (x_i * (w / 10.0), hy_s + math.sin(x_i * 1.1 + t_s * 3.8 + hi) * 5.0 * sc_w)
                for x_i in range(11)
            ]
            draw.line(pts, fill=(255, 242, 186, 72), width=max(1, int(2.4 * sc_w)))
        return True

    if is_aurora:
        # Vivid pulsing magenta / emerald / cyan Coronal Solar Flare aurora ribbons sweeping across sky & upper city!
        draw.rectangle((0, 0, w, h), fill=(18, 16, 46, int(62 * max(0.75, f))))
        ribbons = [
            (0.14, (62, 255, 178), 124, 58.0),
            (0.22, (238, 72, 236), 116, 66.0),
            (0.30, (78, 228, 255), 108, 52.0),
            (0.39, (92, 255, 198), 82, 44.0),
        ]
        for r_idx, (yf, rgb, alpha_r, amp_r) in enumerate(ribbons):
            top_pts = []
            bot_pts = []
            for st in range(17):
                u = st / 16.0
                xp = u * w
                wave = math.sin(u * 4.4 + t_s * 1.15 + r_idx * 1.3) * amp_r * sc_w
                wave2 = math.cos(u * 7.2 - t_s * 0.8 + r_idx) * (amp_r * 0.35) * sc_w
                yc = h * yf + wave + wave2
                thick = (54.0 + 24.0 * math.sin(u * math.pi)) * sc_w
                top_pts.append((xp, yc - thick * 0.5))
                bot_pts.append((xp, yc + thick * 0.5))
            draw.polygon(top_pts + list(reversed(bot_pts)), fill=(*rgb, alpha_r))
            draw.line(top_pts, fill=(min(255, rgb[0] + 60), min(255, rgb[1] + 60), min(255, rgb[2] + 60), min(255, alpha_r + 75)), width=max(2, int(3.2 * sc_w)))
        # Sparkling ionized solar-flare motes
        for m_i in range(34):
            mx = ((m_i * 181 * sc_w + t_s * 34 * sc_w) % w)
            my = ((m_i * 127 * sc_w + math.sin(t_s * 2.0 + m_i) * 18 * sc_w) % (h * 0.62))
            mr = (2.2 + (m_i % 3) * 1.1) * sc_w
            mcol = (128, 255, 214, 215) if m_i % 3 == 0 else ((255, 138, 246, 205) if m_i % 3 == 1 else (156, 242, 255, 215))
            draw.ellipse((mx - mr, my - mr, mx + mr, my + mr), fill=mcol)
        return True

    if season_name == "Earth" and day == 1:
        # Crisp cold snowy winter valley atmosphere with gentle drifting snowflakes (before Day 2 fire melts a patch!)
        draw.rectangle((0, 0, w, h), fill=(18, 34, 68, 34))
        for s_i in range(34):
            sx_f = ((s_i * 179 * sc_w + t_s * 42 * sc_w + math.sin(t_s * 1.4 + s_i) * 10 * sc_w) % (w + 24)) - 12
            sy_f = ((s_i * 233 * sc_w + t_s * (68 + (s_i % 4) * 18) * sc_w) % (h + 24)) - 12
            fr = (1.8 + (s_i % 3) * 0.9) * sc_w
            draw.ellipse((sx_f - fr, sy_f - fr, sx_f + fr, sy_f + fr), fill=(246, 252, 255, 198))
        return True

    if epidemic_name:
        # Subtle historic epidemic cue (165 AD Antonine, 541 AD Justinian, 1854 AD Cholera, 2020 AD Global Pandemic):
        # Soft quarantine mist + pulsing medical beacon rings radiating around the Hospital monument!
        is_modern_ep = ("2020" in epidemic_name)
        tint_ep = (24, 72, 84, int(38 * max(0.75, f))) if is_modern_ep else (54, 92, 48, int(42 * max(0.75, f)))
        ring_rgb = (92, 236, 248) if is_modern_ep else (134, 224, 108)
        draw.rectangle((0, 0, w, h), fill=tint_ep)
        hsx, hsy = to_screen(PLAZA_X + 235.0, PLAZA_Y + 10.0)
        _draw_radial_glow(draw, hsx, hsy, 145.0 * zoom, ring_rgb, 118)
        for ri in range(3):
            cyc = (t_s * 0.55 + ri * 0.33) % 1.0
            rr = (32.0 + cyc * 175.0) * zoom
            draw.ellipse((hsx - rr, hsy - rr * 0.56, hsx + rr, hsy + rr * 0.56), outline=(*ring_rgb, int(205 * (1.0 - cyc))), width=max(2, int(3.0 * zoom)))
        for fi, (fx_w, fy_w, fr_w) in enumerate(((960, 1080, 170), (1440, 1340, 185), (1180, 1560, 175))):
            fsx, fsy = to_screen(fx_w, fy_w)
            rr_f = fr_w * zoom
            draw.ellipse((fsx - rr_f, fsy - rr_f * 0.48, fsx + rr_f, fsy + rr_f * 0.48), fill=(*ring_rgb, 32))
        return True

    if dl:
        # Generic fallback for any custom future crisis label
        draw.rectangle((0, 0, w, h), fill=(235, 86, 42, int(48 * max(0.7, f))))
        for s_i in range(36):
            sx_l = ((s_i * 197 * sc_w + t_s * 920 * sc_w) % (w + 180 * sc_w)) - 90 * sc_w
            sy_l = ((s_i * 263 * sc_w + t_s * 1380 * sc_w) % (h + 180 * sc_w)) - 90 * sc_w
            draw.line((sx_l, sy_l, sx_l - 34 * sc_w, sy_l + 60 * sc_w), fill=(255, 196, 86, int(175 * max(0.65, f))), width=max(1, int(2.6 * sc_w)))
        return True

    return False


def _draw_faction_battle_scene(
    draw: ImageDraw.ImageDraw,
    to_screen: Any,
    zoom: float,
    battle: dict[str, Any],
    t_s: float = 1.0,
    font_pill: Any = None,
) -> None:
    """Draws a dramatic old-era Kings Clash / group battle right in the south-central valley avenue:
    Crown Guard (Crimson/Gold) vs Iron Vanguard (Royal Blue/Silver) with shields, spears, banners, arrows & clash sparks."""
    cx_w, cy_w = float(PLAZA_X), float(PLAZA_Y + 260.0)
    csx, csy = to_screen(cx_w, cy_w)

    # Kicked-up dusty battlefield footprint so the two clashing armies pop cleanly over city streets
    rx_b, ry_b = 205.0 * zoom, 78.0 * zoom
    draw.ellipse((csx - rx_b, csy - ry_b, csx + rx_b, csy + ry_b), fill=(92, 74, 52, 148), outline=(44, 30, 18, 165), width=max(1, int(2.5 * zoom)))
    for d_i in range(6):
        dx_p = csx + (d_i - 2.5) * 44.0 * zoom + math.sin(t_s * 2.8 + d_i) * 8.0 * zoom
        dy_p = csy + (24.0 if d_i % 2 == 0 else -16.0) * zoom
        dr_p = (22.0 + (d_i % 3) * 8.0) * zoom
        draw.ellipse((dx_p - dr_p, dy_p - dr_p * 0.56, dx_p + dr_p, dy_p + dr_p * 0.56), fill=(212, 192, 158, 92))

    # Tall waving faction war banners behind each army
    wave_l = math.sin(t_s * 6.5) * 6.0 * zoom
    wave_r = math.sin(t_s * 6.5 + 1.6) * 6.0 * zoom
    # Left banner: Crown Guard (Crimson & Gold)
    blx, bly = csx - 148.0 * zoom, csy - 14.0 * zoom
    draw.line((blx, bly + 14 * zoom, blx, bly - 72 * zoom), fill=(62, 40, 22), width=max(2, int(3.2 * zoom)))
    draw.polygon(
        [(blx, bly - 70 * zoom), (blx - 46 * zoom, bly - 58 * zoom + wave_l), (blx - 36 * zoom, bly - 48 * zoom + wave_l * 0.5), (blx - 48 * zoom, bly - 38 * zoom + wave_l), (blx, bly - 36 * zoom)],
        fill=(198, 28, 38), outline=(255, 206, 56), width=max(1, int(2.0 * zoom)),
    )
    # Right banner: Iron Vanguard (Royal Blue & Silver)
    brx, bry = csx + 148.0 * zoom, csy - 14.0 * zoom
    draw.line((brx, bry + 14 * zoom, brx, bry - 72 * zoom), fill=(52, 58, 68), width=max(2, int(3.2 * zoom)))
    draw.polygon(
        [(brx, bry - 70 * zoom), (brx + 46 * zoom, bry - 58 * zoom + wave_r), (brx + 36 * zoom, bry - 48 * zoom + wave_r * 0.5), (brx + 48 * zoom, bry - 38 * zoom + wave_r), (brx, bry - 36 * zoom)],
        fill=(34, 96, 212), outline=(226, 236, 248), width=max(1, int(2.0 * zoom)),
    )

    def _draw_mini_warrior(wx: float, wy: float, side: int, is_king: bool = False, phase: float = 0.0) -> None:
        sc = zoom * (1.38 if is_king else 0.96)
        lunge = math.sin(t_s * 8.5 + phase) * (3.5 * sc) * side
        wx += lunge
        tunic = (204, 34, 42) if side > 0 else (38, 102, 214)
        trim = (255, 208, 62) if side > 0 else (218, 230, 244)
        if is_king:
            _draw_radial_glow(draw, wx, wy - 12 * sc, 28.0 * sc, trim, 155)
        # Shadow
        draw.ellipse((wx - 9 * sc, wy - 2 * sc, wx + 9 * sc, wy + 5 * sc), fill=(18, 14, 10, 118))
        # Armored torso / cloak
        draw.rounded_rectangle((wx - 7 * sc, wy - 19 * sc, wx + 7 * sc, wy), radius=max(2, int(3 * sc)), fill=tunic, outline=_CHIBI_OUTLINE, width=max(1, int(1.6 * sc)))
        # Helmeted head
        draw.ellipse((wx - 6.2 * sc, wy - 30 * sc, wx + 6.2 * sc, wy - 18 * sc), fill=(242, 208, 174), outline=_CHIBI_OUTLINE, width=max(1, int(1.4 * sc)))
        draw.chord((wx - 6.8 * sc, wy - 32 * sc, wx + 6.8 * sc, wy - 20 * sc), 180, 360, fill=(138, 146, 158) if not is_king else trim, outline=_CHIBI_OUTLINE, width=1)
        if is_king:
            # Tiny 3-point battle crown
            draw.polygon([(wx - 6 * sc, wy - 31 * sc), (wx - 5 * sc, wy - 38 * sc), (wx - 1.5 * sc, wy - 33 * sc), (wx, wy - 40 * sc), (wx + 1.5 * sc, wy - 33 * sc), (wx + 5 * sc, wy - 38 * sc), (wx + 6 * sc, wy - 31 * sc)], fill=(255, 214, 62), outline=(38, 24, 8), width=1)
        # Raised spear / sword thrusting inward
        sw_ang = math.sin(t_s * 11.0 + phase) * 5.0 * sc
        draw.line((wx + side * 4 * sc, wy - 14 * sc, wx + side * (24 if is_king else 20) * sc, wy - 26 * sc + sw_ang), fill=(238, 244, 252), width=max(2, int(2.6 * sc)))
        # Round / kite battle shield
        sh_x = wx + side * 7 * sc
        sh_y = wy - 10 * sc
        draw.ellipse((sh_x - 5.5 * sc, sh_y - 7 * sc, sh_x + 5.5 * sc, sh_y + 7 * sc), fill=tunic, outline=trim, width=max(1, int(2.0 * sc)))

    # 8 supporting Crown Guard warriors (left) & 8 Iron Vanguard warriors (right)
    left_offsets = [
        (-112, -26), (-86, -34), (-56, -24), (-118, 6), (-84, 10), (-54, 18), (-102, 34), (-64, 38),
    ]
    right_offsets = [
        (112, -26), (86, -34), (56, -24), (118, 6), (84, 10), (54, 18), (102, 34), (64, 38),
    ]
    for i, (ox, oy) in enumerate(left_offsets):
        _draw_mini_warrior(csx + ox * zoom, csy + oy * zoom, side=1, is_king=False, phase=i * 0.9)
    for i, (ox, oy) in enumerate(right_offsets):
        _draw_mini_warrior(csx + ox * zoom, csy + oy * zoom, side=-1, is_king=False, phase=i * 0.9 + 1.4)

    # Center headline duel: King #1 vs Challenger #2!
    _draw_mini_warrior(csx - 24.0 * zoom, csy + 4.0 * zoom, side=1, is_king=True, phase=0.2)
    _draw_mini_warrior(csx + 24.0 * zoom, csy + 4.0 * zoom, side=-1, is_king=True, phase=1.8)

    # Fallen warrior shields resting near losing faction side
    lose_side = 1 if str(battle.get("loser_faction") or "") == "Iron Vanguard" else -1
    lose_col = (38, 102, 214) if lose_side > 0 else (204, 34, 42)
    for fi, (fox, foy) in enumerate(((72, 48), (106, 44), (132, 26))):
        fx_s = csx + lose_side * fox * zoom
        fy_s = csy + foy * zoom
        draw.ellipse((fx_s - 8 * zoom, fy_s - 4 * zoom, fx_s + 8 * zoom, fy_s + 4 * zoom), fill=lose_col, outline=(228, 224, 210), width=1)

    # Bright golden crossed-blade spark burst directly between the two kings!
    sp_x, sp_y = csx, csy - 26.0 * zoom
    sp_p = 0.80 + 0.25 * math.sin(t_s * 18.0)
    _draw_radial_glow(draw, sp_x, sp_y, 38.0 * zoom * sp_p, (255, 224, 88), 220)
    for k in range(8):
        ang = k * (math.pi / 4.0) + t_s * 2.2
        r_len = (16.0 if k % 2 == 0 else 10.0) * zoom * sp_p
        draw.line((sp_x, sp_y, sp_x + math.cos(ang) * r_len, sp_y + math.sin(ang) * r_len), fill=(255, 250, 206, 252), width=max(1, int(2.4 * zoom)))

    # 3 arcing volley arrows soaring between the armies
    for ai, (x_a, x_b, peak_h) in enumerate(((-135, 118, 92), (128, -108, 108), (-96, 136, 76))):
        pts = []
        for st in range(9):
            u = st / 8.0
            px_a = csx + (x_a + (x_b - x_a) * u) * zoom
            py_a = csy - 18 * zoom - peak_h * math.sin(u * math.pi) * zoom
            pts.append((px_a, py_a))
        draw.line(pts, fill=(255, 240, 200, 155), width=max(1, int(1.8 * zoom)))

    # Compact duel caption pill directly below battlefield
    if font_pill is not None:
        ka = str(battle.get("king_a") or "King")[:10]
        kb = str(battle.get("king_b") or "Rival")[:10]
        fc = int(battle.get("fallen_count", 0))
        lbl = f"{ka} vs {kb} • {fc} FELL"
        tw_p, th_p = _measure_text(draw, lbl, font_pill)
        pw_p = tw_p + 20.0
        py_c = csy + ry_b + 14.0 * zoom
        draw.rounded_rectangle((csx - pw_p * 0.5, py_c - 12, csx + pw_p * 0.5, py_c + 12), radius=9, fill=(78, 16, 20, 232), outline=(255, 208, 68, 245), width=2)
        draw.text((csx, py_c), lbl, fill=(255, 246, 214), font=font_pill, anchor="mm")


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
    season_len = int(plan.get("season_length") or state.get("season_length") or (70 if season == 1 else (35 if season == 2 else 49)))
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
        for c in sorted((state.get("citizens") or {}).values(), key=lambda item: float(item["y"])):
            if dynamic_citizen_ids is not None and int(c["id"]) not in dynamic_citizen_ids:
                continue
            bx, by = float(c["x"]), float(c["y"])
            if x0 - 120 <= bx <= x0 + vw + 120 and y0 - 120 <= by <= y0 + vh + 120:
                sp = _make_building_sprite(
                    int(c.get("building_level", 1)),
                    str(c.get("status") or "active"),
                    pal,
                    era,
                    house_type=str(c.get("house_type") or ""),
                )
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
    tl_hdr = f"DAY {day} / {season_len}" if season <= 1 else f"S{season} • {season_name.upper()} • DAY {day} / {season_len}"
    draw.text((kw // 2, 64), tl_hdr, fill=(255, 250, 236), font=f_hi, anchor="mm")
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
    season_len = int(plan.get("season_length") or state.get("season_length") or (70 if season == 1 else (35 if season == 2 else 49)))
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
    is_solar_flare = bool(plan.get("is_solar_flare"))
    is_finale = bool(plan.get("is_season_finale")) or (day >= season_len)
    battle = plan.get("battle") if isinstance(plan.get("battle"), dict) else None
    has_river_boats = (day >= 10) or ("river_boats" in unlocked)

    pal = _resolve_world_palette(era, season_name, era_index)

    voice_dur, word_events = generate_voiceover(script, voice_mp3)
    # Tight high-retention Shorts pacing targeting 24–26s total runtime.
    total_dur = max(voice_dur + 0.55, 24.0)
    total_frames = int(round(total_dur * FPS))
    voice_amp_env = _compute_audio_amplitude_envelope(voice_mp3, total_frames, fps=FPS)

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
    waypoints = align_waypoints_to_speech(
        waypoints,
        list(plan.get("entity_targets") or []),
        word_events,
        total_dur,
    )
    denied_gags = _find_denied_gag_events(word_events, script)
    chunks = build_caption_chunks(word_events, raw_script=script, max_words=3, max_chars=19)

    # Generate seamless 35-second procedural era music bed (with daily motif variety) & mix with voice + warm SFX.
    t_mus = time.time()
    music_wav = _safe_path(voice_mp3.parent / "music_bed.wav")
    generate_era_music_bed(era, music_wav, duration_s=35.0, day=day, season=season)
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
    t_cta_beat = beat_starts.get("cta", max(0.0, total_dur - 5.2))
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
    sprite_cache: dict[tuple[int, str, str], Image.Image] = {}
    if has_huts:
        for lvl in (1, 2, 3, 4):
            sprite_cache[(lvl, "active", "")] = _make_building_sprite(lvl, "active", pal, era, is_frosted=is_ice_age_active)
        sprite_cache[(1, "ruined", "")] = _make_building_sprite(1, "ruined", pal, era, is_frosted=is_ice_age_active)
        sprite_cache[(1, "fallen", "")] = _make_building_sprite(1, "fallen", pal, era, is_frosted=is_ice_age_active)
        for st_sb in ("active", "ruined", "fallen"):
            sprite_cache[(1, st_sb, "stone_burrow")] = _make_building_sprite(1, st_sb, pal, era, is_frosted=is_ice_age_active, house_type="stone_burrow")

    use_archipelago_art = (season_name == "Earth") and _has_ocean_archipelago_backdrops()
    active_land_mask = _get_archipelago_land_mask(day=day) if use_archipelago_art else None
    active_water_mask = _get_archipelago_water_mask(day=day) if use_archipelago_art else None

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
            if use_archipelago_art and (940.0 <= cx_b <= 1465.0 and 1690.0 <= cy_b <= 2015.0):
                continue
            if len(building_label_plots) < 600 or cid in all_focus_ids or cid in top3_ids or cid in spot_ids or cid in up_ids:
                is_vip_b = (cid in top3_ids) or (cid in spot_ids) or (cid in up_ids) or (cid == gw_id) or (str(c.get("house_type") or "").strip().lower() == "stone_burrow")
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
                "house_type": str(c.get("house_type") or "").strip().lower(),
                "from_lvl": from_lvl,
                "to_lvl": cur_lvl,
                "is_new": is_new,
                "is_up": is_up,
                "spawn_t": spawn_t,
                "up_t": up_t,
                "needs_island_pad": bool(active_land_mask is not None and not _is_on_archipelago_land(active_land_mask, cx_b, cy_b)),
            })

    rprof = _river_profile(
        day=day,
        raw_era=era,
        season_name=season_name,
        disaster_name=disaster_name,
        is_ice_active=is_ice_age_active,
    )
    meander = float(rprof["meander"])
    is_raider_day = "raider" in disaster_name.lower()

    lighting_mood = str(plan.get("lighting_mood") or "").strip()
    print(f"[RENDER] Baking 2400x2400 world (S{season} {season_name}, Day {day}/{season_len}, {era}, mood={lighting_mood or 'era'}, huts={has_huts}, fire={has_fire}, wheel={has_wheel}, ice={is_ice_age_active}, dog={has_dog_tamed})...")
    t_bake = time.time()
    placed_trees: list[tuple[float, float, float, int]] = []
    baked_masks: dict[str, np.ndarray] = {}
    world = bake_world_canvas(
        state,
        dynamic_citizen_ids=dynamic_ids,
        is_ice_age_active=is_ice_age_active,
        out_trees=placed_trees,
        disaster_name_override=disaster_name,
        out_masks=baked_masks,
        lighting_mood=lighting_mood,
    )
    if "land" in baked_masks:
        active_land_mask = baked_masks["land"]
    if "water" in baked_masks:
        active_water_mask = baked_masks["water"]
    active_shore_dist: np.ndarray | None = baked_masks.get("shore_dist")
    active_bridge_mask: np.ndarray | None = baked_masks.get("bridge_mask")
    if use_archipelago_art and active_shore_dist is None:
        active_shore_dist = _get_base_shore_distance_480()
    bridge_sprite: Image.Image | None = (
        _make_river_bridge_sprite(pal, era)
        if (has_huts and (not use_archipelago_art) and season_name in ("Earth", "Frostpunk Ice Age"))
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
    baked_buildings_index: list[tuple[float, float, int, str, str]] = []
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
            if use_archipelago_art and (940.0 <= bx_bi <= 1465.0 and 1690.0 <= by_bi <= 2015.0):
                continue
            baked_buildings_index.append((
                bx_bi,
                by_bi,
                max(1, min(4, int(c.get("building_level", 1)))),
                str(c.get("status") or "active"),
                str(c.get("house_type") or "").strip().lower(),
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
        # Compact fallback caption steps so wide phrases never collide with Milo's left medallion.
        "cap_norm_sm_steps": (_load_font(45), _load_font(47), _load_font(49)),
        "cap_hi_sm_steps": (_load_font(50), _load_font(52), _load_font(54)),
        "mascot_name": _load_font(15),
    }

    narrator_meta = plan.get("narrator") if isinstance(plan.get("narrator"), dict) else {}
    narrator_name = str(narrator_meta.get("name") or "Milo").strip() or "Milo"
    narrator_mood_cues = list(narrator_meta.get("mood_cues") or [])
    speech_end_s = max((float(w.get("end", 0.0)) for w in word_events), default=voice_dur) or voice_dur
    mascot_pack = load_mascot_pack(era_index, diameter=132, pad=24)
    if mascot_pack is not None:
        print(f"[RENDER] Loaded narrator medallion: {narrator_name} ({mascot_pack['era_key']})")

    # Always include spotlight/focus, recent/new commenters, Top 3, and Great Work citizens in walkers even when pop > 120.
    camera_style = str(plan.get("camera_style") or "").strip()
    choreography_style = _choose_daily_choreography(season, day, str(plan.get("choreography_style") or "").strip())
    newcomer_tour_ids = [int(x) for x in (plan.get("newcomer_tour_ids") or plan.get("recent_commenter_ids") or []) if int(x) > 0]
    custom_resources_list = list(state.get("custom_resources") or [])
    walker_source: list[dict[str, Any]] = []
    seen_w_ids: set[int] = set()
    priority_w_ids = (
        set(all_focus_ids)
        | set(top3_ids.keys())
        | set(new_ids)
        | set(up_ids)
        | set(newcomer_tour_ids)
        | ({gw_id} if gw_id >= 0 else set())
    )
    for c in citizens:
        cid = int(c["id"])
        if cid in priority_w_ids and cid not in seen_w_ids and str(c.get("status") or "active") == "active":
            walker_source.append(c)
            seen_w_ids.add(cid)
    for c in citizens:
        if len(walker_source) >= 120:
            break
        cid = int(c["id"])
        if cid not in seen_w_ids and str(c.get("status") or "active") == "active":
            walker_source.append(c)
            seen_w_ids.add(cid)

    # Cut walking speed by ~65% (WALKER_SPEED_FACTOR = 0.35); keep Day 5 Wheel speed bonus gentle (1.15x).
    speed_mult = 1.15 if has_wheel else 1.0
    walkers: list[dict[str, Any]] = []
    for idx_c, c in enumerate(walker_source):
        cid = int(c["id"])
        crng = random.Random(cid * 7919 + 13)
        rank = top3_ids.get(cid, 0)
        w_path, w_phase, w_cyc_off, w_spd_jit, is_mini_local = _build_daily_walker_route(
            idx_c=idx_c,
            citizen=c,
            walker_source=walker_source,
            season=season,
            day=day,
            choreography_style=choreography_style,
            has_huts=has_huts,
            has_fire=has_fire,
            season_name=season_name,
            solid_obstacles=solid_obstacles,
            districts=districts,
            monuments=monuments,
            custom_resources=custom_resources_list,
            active_land_mask=active_land_mask,
            spawn_focus_id=spawn_focus_id,
            rank=rank,
            new_ids=new_ids,
            up_ids=up_ids,
            all_focus_ids=all_focus_ids,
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
        raw_w_name = str(c.get("display_name") or f"C{cid}")
        w_gender = str(c.get("gender") or "").strip().lower()
        if w_gender not in ("male", "female", "neutral"):
            import fetch_comments as _fc_rv
            w_gender = _fc_rv.infer_gender_from_name(raw_w_name)
        walkers.append({
            "id": cid,
            "name": raw_w_name,
            "gender": w_gender,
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
            "is_mini_island_local": is_mini_local,
            "speed": (0.14 + (cid % 5) * 0.024) * WALKER_SPEED_FACTOR * speed_mult * w_spd_jit,
            "phase": w_phase,
            "cycle_offset_s": w_cyc_off,
            "eff_t": 0.0,
            "facing": init_facing,
            "hero": int(c.get("hero_badges", 0)) > 0,
            "rank": rank,
            "streak": streak,
            "building_level": b_lvl,
            "house_type": str(c.get("house_type") or "").strip().lower(),
            "gold": int(c.get("gold", 0)),
            "is_veteran": is_veteran,
            "cape_color": cape_col,
            "is_new": cid in new_ids,
            "is_up": cid in up_ids,
            "is_og": is_og,
            "legacy_badges": legacy_badges,
            "og_badge": _format_og_badge(is_og, legacy_badges, season),
        })
    print(f"[CHOREOGRAPHY] Style='{choreography_style}' | Camera='{camera_style or 'auto'}' | {len(walkers)} active citizens")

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

    # Procedural Chunky Chibi wildlife roster routed cleanly around trees, houses, cave, fire, monuments & ocean!
    wildlife_actors = _build_wildlife_actors(day, season_name, has_dog_tamed=has_dog_tamed, districts=districts)
    for a_idx, animal in enumerate(wildlife_actors):
        # Day-shift wildlife starting offset & direction so animals roam fresh tracks every episode!
        animal["offset_s"] = (float(animal.get("offset_s", 0.0)) + day * 1.73 + a_idx * 0.85) % max(2.0, float(animal.get("cycle_s", 8.0)))
        if (day + a_idx) % 2 == 1:
            animal["hx"], animal["tx"] = animal["tx"], animal["hx"]
            animal["hy"], animal["ty"] = animal["ty"], animal["hy"]
        sp_k = str(animal.get("species") or "")
        arx, ary = (24.0, 14.0) if sp_k == "mammoth" else ((18.0, 10.0) if sp_k == "ox" else (14.0, 9.0))
        ahx, ahy = float(animal["hx"]), float(animal["hy"])
        atx, aty = float(animal["tx"]), float(animal["ty"])
        if active_land_mask is not None:
            ahx, ahy = _clamp_to_archipelago_land(active_land_mask, ahx, ahy, day=day)
            atx, aty = _clamp_to_archipelago_land(active_land_mask, atx, aty, day=day, fallback_x=ahx, fallback_y=ahy)
        a_path = _build_safe_entity_path(
            ahx, ahy, atx, aty,
            solid_obstacles, arx, ary, season_name, has_bridge=False, steps=18,
        )
        if active_land_mask is not None and not _path_stays_on_land(active_land_mask, a_path):
            lx2 = ahx + (58.0 if atx >= ahx else -58.0)
            ly2 = ahy + (24.0 if aty >= ahy else -24.0)
            lx2, ly2 = _clamp_to_archipelago_land(active_land_mask, lx2, ly2, day=day, fallback_x=ahx, fallback_y=ahy)
            a_path = [(ahx, ahy), (lx2, ly2)]
            if not _path_stays_on_land(active_land_mask, a_path):
                a_path = [(ahx, ahy), (ahx + 8.0, ahy)]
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
        (float(80 + i * 74), ((i * 29) % 108 - 54), 34.0 + (i % 4) * 14.0, 18.0 + (i % 3) * 8.0, i * 0.71)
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
        "-c:v", "libx264", "-preset", "fast", "-crf", "21",
        "-profile:v", "high", "-level", "4.1", "-g", str(FPS * 2),
        "-maxrate", "16M", "-bufsize", "28M",
        "-pix_fmt", "yuv420p", "-r", str(FPS),
        "-movflags", "+faststart",
        "-c:a", "aac", "-b:a", "128k", "-ar", "48000", "-ac", "2",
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

    # Pre-seed live walker coordinates & word-synced citizen callout punch-zoom windows (2.48x dead-center!).
    walker_live_xy: dict[int, tuple[float, float]] = {}
    for w_init in walkers:
        u0, _, _ = _eval_walker_cycle(w_init["eff_t"], w_init["speed"], w_init["phase"], w_init["cycle_offset_s"])
        ix0, iy0, _ = _sample_polyline_path(w_init["path"], u0)
        if active_land_mask is not None and not w_init.get("is_mini_island_local"):
            ix0, iy0 = _clamp_to_archipelago_land(active_land_mask, ix0, iy0, day=day, fallback_x=w_init["hx"], fallback_y=w_init["hy"])
        walker_live_xy[int(w_init["id"])] = (ix0, iy0)
    callout_zoom_windows = _build_callout_zoom_windows(
        word_events, walkers, list(plan.get("entity_targets") or []),
    )
    if (not is_empty_launch) and (not is_finale):
        callout_zoom_windows = _build_newcomer_tour_windows(
            callout_zoom_windows,
            walkers,
            tour_ids=newcomer_tour_ids,
            new_ids=new_ids,
            up_ids=up_ids,
            total_dur=total_dur,
            day=day,
            season=season,
            camera_style=camera_style,
            has_battle=(battle is not None),
            target_total_zooms=5 if len(walkers) >= 5 else max(2, len(walkers)),
        )
    if callout_zoom_windows:
        print(f"[CAMERA] Synced {len(callout_zoom_windows)} live citizen zoom visit(s): "
              + ", ".join(f"#{cw['cid']}@{cw['t0']:.2f}-{cw['t1']:.2f}s{'[tour]' if cw.get('tour') else ''}" for cw in callout_zoom_windows[:8]))

    # Enforce at most ONE left-side sneak peek card and ONE waving showcase per citizen per episode.
    left_showcase_schedule = _build_left_showcase_schedule(
        waypoints=waypoints,
        walkers=walkers,
        walkers_by_id=walkers_by_id,
        total_dur=total_dur,
        has_day1_pip=(day1_pip_img is not None),
        is_empty_launch=is_empty_launch,
        day=day,
        new_ids=new_ids,
        up_ids=up_ids,
        top3_ids=top3_ids,
        spot_ids=spot_ids,
    )
    if left_showcase_schedule:
        print(
            f"[SHOWCASE] Scheduled {len(left_showcase_schedule)} distinct left-side citizen card(s): "
            + ", ".join(f"#{e['cid']}@{e['t0']:.1f}-{e['t1']:.1f}s" for e in left_showcase_schedule[:12])
        )
    allowed_wave_source_by_cid: dict[int, tuple[str, int]] = {}
    for cw in callout_zoom_windows:
        cw_cid = int(cw["cid"])
        if cw_cid >= 0 and cw_cid not in allowed_wave_source_by_cid:
            allowed_wave_source_by_cid[cw_cid] = ("callout", cw_cid)
    for wi_s, wp_s in enumerate(waypoints):
        sp_s = wp_s.get("spotlight") if isinstance(wp_s.get("spotlight"), dict) else None
        if sp_s is not None and sp_s.get("citizen_id") is not None:
            scid_s = int(sp_s["citizen_id"])
            if scid_s >= 0 and scid_s not in allowed_wave_source_by_cid:
                allowed_wave_source_by_cid[scid_s] = ("wp", wi_s)
        else:
            fcid_s = int(wp_s.get("focus_id", -1))
            if fcid_s >= 0 and str(wp_s.get("beat") or "") in ("hook", "spawn", "upgrade", "great_work"):
                if fcid_s not in allowed_wave_source_by_cid:
                    allowed_wave_source_by_cid[fcid_s] = ("wp", wi_s)

    # Pick hero frame index for distinct daily cover thumbnail (`output/thumbnail.jpg`).
    req_thumb_ms = int(plan.get("thumb_offset_ms") or 0)
    if req_thumb_ms > 0:
        thumb_frame_idx = int(_clamp(round((req_thumb_ms / 1000.0) * FPS), 0, max(0, total_frames - 1)))
    elif callout_zoom_windows:
        thumb_t = float(callout_zoom_windows[0]["t0"]) + 0.35
        thumb_frame_idx = int(_clamp(round(thumb_t * FPS), 0, max(0, total_frames - 1)))
    else:
        thumb_frame_idx = min(max(0, total_frames - 1), int(FPS * 0.4))
    thumb_saved = False

    try:
        for fidx in range(total_frames):
            t_s = fidx / float(FPS)
            cam_x, cam_y, zoom, wp = _sample_camera(t_s, waypoints)
            active_focus_id = int(wp.get("focus_id", -1))
            active_callout_cid = -1

            if (not is_empty_launch) and (not is_finale) and callout_zoom_windows:
                cam_x, cam_y, zoom, active_callout_cid = _eval_callout_camera_override(
                    t_s, callout_zoom_windows, walker_live_xy, cam_x, cam_y, zoom,
                )
            elif (not is_empty_launch) and (not is_finale) and active_focus_id in walker_live_xy and wp.get("beat") in ("spawn", "upgrade"):
                # Gently center beat focus on the citizen's live position instead of hardcoded static offsets.
                fx_l, fy_l = walker_live_xy[active_focus_id]
                cam_x = cam_x * 0.25 + fx_l * 0.75
                cam_y = cam_y * 0.25 + (fy_l - 18.0) * 0.75
                zoom = max(zoom, 1.95)
            if active_callout_cid >= 0:
                active_focus_id = active_callout_cid

            if has_disaster and t_s < 2.6:
                amp = 4.5 * (1.0 - t_s / 2.6)
                cam_x += amp * math.sin(t_s * 38.0)
                cam_y += amp * math.cos(t_s * 33.0)
            elif is_finale and 1.4 <= t_s <= 6.2:
                amp = 5.5 * (1.0 - (t_s - 1.4) / 4.8)
                cam_x += amp * math.sin(t_s * 49.0)
                cam_y += amp * math.cos(t_s * 41.0)
            elif is_finale and (t_cta_beat + 0.4) <= t_s <= (t_cta_beat + 4.4):
                amp = 4.8 * (1.0 - (t_s - (t_cta_beat + 0.4)) / 4.0)
                cam_x += amp * math.sin(t_s * 51.0)
                cam_y += amp * math.cos(t_s * 43.0)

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

            # 0b. Slow drifting cloud shadows gliding across the valley floor for rich 2.5D depth (day-seeded!).
            if season_name in ("Earth", "Sky Islands", "Ocean World") and not is_empty_launch:
                cloud_day_off = float((day * 347 + season * 191) % 2400)
                for cl_i in range(2):
                    cl_wx = ((cloud_day_off + cl_i * 1280.0 + t_s * (18.0 + cl_i * 7.0)) % (WORLD_SIZE + 800.0)) - 400.0
                    cl_wy = 710.0 + cl_i * 680.0 + ((day * 83 + cl_i * 117) % 160) - 80.0 + math.sin(t_s * 0.12 + cl_i + day) * 45.0
                    csx, csy = to_screen(cl_wx, cl_wy)
                    crx, cry = (285.0 + cl_i * 55.0) * zoom, (112.0 + cl_i * 22.0) * zoom
                    if -crx <= csx <= OUT_W + crx and -cry <= csy <= OUT_H + cry:
                        draw.ellipse((csx - crx, csy - cry, csx + crx, csy + cry), fill=(12, 20, 14, 15))
                        draw.ellipse((csx - crx * 0.65, csy - cry * 0.62, csx + crx * 0.65, csy + cry * 0.62), fill=(12, 20, 14, 11))

            # 1. Living ocean: real inward-rolling breaking waves hitting EVERY island edge + swell glints & sea-ice!
            if season_name not in ("Mars Colony", "Moon Base", "Sky Islands") or era_index >= 4:
                if use_archipelago_art:
                    if active_shore_dist is not None:
                        _apply_live_ocean_shader(
                            frame,
                            t_s,
                            x0, y0, x1, y1,
                            shore_dist_480=active_shore_dist,
                            bridge_mask_480=active_bridge_mask,
                            raw_era=era,
                            is_snowy=(is_ice_age_active or day == 1),
                        )
                    _draw_animated_ocean_waves(
                        draw, to_screen, zoom, t_s, x0, y0, x1, y1,
                        day=day,
                        raw_era=era,
                        is_snowy=(is_ice_age_active or day == 1),
                        water_mask=active_water_mask,
                    )
                elif not rprof["is_frozen"]:
                    max_off_y = max(14.0, float(rprof["width"]) * 0.55)
                    for rx0, ry_off, rlen, rspd, rph in river_streaks:
                        gx = ((rx0 + t_s * rspd) % (WORLD_SIZE - 120)) + 60.0
                        gy = river_center_y(gx, meander=meander) + _clamp(ry_off, -max_off_y, max_off_y)
                        if x0 - 90 <= gx <= x1 + 90 and y0 - 40 <= gy <= y1 + 40:
                            shimmer = 0.45 + 0.55 * math.sin(t_s * 3.4 + rph)
                            sx, sy = to_screen(gx, gy)
                            half_l = rlen * 0.5 * zoom
                            alpha = int(125 * shimmer)
                            draw.line((sx - half_l, sy, sx + half_l, sy), fill=(238, 250, 245, alpha), width=max(2, int(2.6 * zoom)))
                            draw.line((sx - half_l * 0.55, sy + 5 * zoom, sx + half_l * 0.55, sy + 5 * zoom), fill=(255, 244, 210, int(alpha * 0.65)), width=max(1, int(1.6 * zoom)))

            # 1b. Animated era-authentic watercraft (or 5 Sea Raider warships on Day 35) with foam V-wakes in open ocean!
            if season_name == "Earth" and (not rprof["is_frozen"]) and (has_river_boats or is_raider_day):
                boat_count = 5 if is_raider_day else 3
                boat_day_shift = float((day * 97 + season * 53) % 390)
                for b_idx in range(boat_count):
                    dir_b = 1 if (b_idx + day) % 2 == 0 else -1
                    if use_archipelago_art:
                        if b_idx % 2 == 0:
                            # Open south turquoise harbor channel (clear of dock & sandy lighthouse headland!)
                            bx_w = 885.0 + ((boat_day_shift + b_idx * 145.0 + dir_b * t_s * 20.0) % 390.0)
                            by_w = 1975.0 + (b_idx % 3) * 32.0
                        else:
                            # Open north turquoise sea lane (stays cleanly south of Day 36+ North Citadel Isle!)
                            bx_w = 880.0 + ((boat_day_shift * 1.4 + b_idx * 210.0 + dir_b * t_s * 24.0) % 620.0)
                            by_w = (615.0 if day >= 36 else 470.0) + (b_idx % 2) * 36.0
                        if active_water_mask is not None and not _is_on_archipelago_land(active_water_mask, bx_w, by_w):
                            continue
                        in_br_shadow = False
                    else:
                        bx_w = ((340.0 + b_idx * (420.0 if is_raider_day else 740.0) + dir_b * t_s * (46.0 + b_idx * 9.0)) % (WORLD_SIZE - 260)) + 130.0
                        by_w = river_center_y(bx_w, meander=meander) + (-18.0, 16.0, -4.0, 14.0, -14.0)[b_idx % 5]
                        in_br_shadow = has_huts and abs(bx_w - PLAZA_X) < 78.0
                    if x0 - 110 <= bx_w <= x1 + 110 and y0 - 80 <= by_w <= y1 + 80:
                        bsx, bsy = to_screen(bx_w, by_w)
                        bsy += math.sin(t_s * 3.8 + b_idx * 2.1) * 2.2 * zoom
                        if use_archipelago_art:
                            # Translucent trailing white foam V-wake behind moving ocean craft!
                            wk_c = (158, 248, 255, 138) if era in ("Cyber Age", "Space Age") else (240, 252, 255, 148)
                            draw.line((bsx - dir_b * 12 * zoom, bsy + 5 * zoom, bsx - dir_b * 48 * zoom, bsy - 5 * zoom), fill=wk_c, width=max(1, int(2.2 * zoom)))
                            draw.line((bsx - dir_b * 12 * zoom, bsy + 7 * zoom, bsx - dir_b * 48 * zoom, bsy + 16 * zoom), fill=wk_c, width=max(1, int(2.2 * zoom)))
                        _draw_era_boat(
                            draw, bsx, bsy, zoom * (0.86 if use_archipelago_art else 1.0), dir_b, raw_era=era,
                            shade_b=(0.68 if in_br_shadow else 1.0),
                            is_raider=is_raider_day,
                        )

            # 1b-fishing-boats. Manned chibi fishing boats bobbing & casting lines out on open turquoise ocean bays!
            if use_archipelago_art and (not rprof["is_frozen"]) and (not is_empty_launch):
                _draw_ocean_fishing_boats(
                    draw, to_screen, zoom, t_s, x0, y0, x1, y1,
                    day=day,
                    raw_era=era,
                    water_mask=active_water_mask,
                )

            # 1b-lighthouse-beam. Softly sweeping lighthouse beacon beam from the southern sandy peninsula (Day 10+)!
            if use_archipelago_art and day >= 10:
                lh_bx, lh_by = 1376.0, 1844.0
                if x0 - 260 <= lh_bx <= x1 + 260 and y0 - 260 <= lh_by <= y1 + 260:
                    lsx, lsy = to_screen(lh_bx, lh_by)
                    ang_l = t_s * 0.72
                    b_len = 175.0 * zoom
                    sp_a = 0.20
                    is_fut_l = era in ("Cyber Age", "Solarpunk Age", "Space Age")
                    beam_col = (96, 248, 255, 58 if era == "Space Age" else 34) if is_fut_l else (255, 236, 138, 42 if era == "Industrial Age" else 24)
                    draw.polygon(
                        [
                            (lsx, lsy),
                            (lsx + math.cos(ang_l - sp_a) * b_len, lsy + math.sin(ang_l - sp_a) * b_len * 0.58),
                            (lsx + math.cos(ang_l + sp_a) * b_len, lsy + math.sin(ang_l + sp_a) * b_len * 0.58),
                        ],
                        fill=beam_col,
                    )

            # 1b-overlay. Composite solid river bridge deck & railings OVER boats/ripples (and UNDER walking citizens!).
            if bridge_sprite is not None:
                br_wy = river_center_y(PLAZA_X, meander=meander)
                if x0 - 120 <= PLAZA_X <= x1 + 120 and y0 - 160 <= br_wy <= y1 + 160:
                    br_sx, br_sy = to_screen(PLAZA_X, br_wy)
                    bw_s = max(8, int(round(bridge_sprite.width * zoom)))
                    bh_s = max(8, int(round(bridge_sprite.height * zoom)))
                    scaled_br = bridge_sprite.resize((bw_s, bh_s), Image.Resampling.BICUBIC)
                    frame.paste(scaled_br, (int(round(br_sx - bw_s * 0.5)), int(round(br_sy - bh_s * 0.5))), scaled_br)

            # 1b-waterfront. 2-3 stationary chibi fishers perched on the harbor pier with ripples + steamboat smoke.
            if season_name == "Earth":
                _draw_waterfront_fishers(
                    draw, to_screen, zoom, t_s, era, meander,
                    is_frozen=bool(rprof["is_frozen"]),
                    is_empty_launch=is_empty_launch,
                    use_archipelago_art=use_archipelago_art,
                )
                if era == "Industrial Age" and has_huts and not rprof["is_frozen"]:
                    sb_x, sb_y = (1094.0, 1784.0) if use_archipelago_art else (PLAZA_X - 195.0 + 26.0, river_center_y(PLAZA_X - 195.0, meander=meander) - 36.0)
                    if x0 - 90 <= sb_x <= x1 + 90 and y0 - 90 <= sb_y <= y1 + 90:
                        ssx, ssy = to_screen(sb_x, sb_y)
                        for p_i in range(4):
                            pu = (t_s * 0.62 + p_i * 0.25) % 1.0
                            px_s = ssx + pu * 14.0 * zoom + math.sin(t_s * 2.5 + p_i) * 2.5 * zoom
                            py_s = ssy - pu * 28.0 * zoom
                            pr_s = (2.8 + pu * 5.8) * zoom
                            draw.ellipse((px_s - pr_s, py_s - pr_s * 0.8, px_s + pr_s, py_s + pr_s * 0.8), fill=(192, 190, 186, int(148 * (1.0 - pu))))

            # 1b-traffic. 4-6 lightweight era-evolving moving vehicles along cardinal avenues (strictly under nameplates!).
            if season_name == "Earth":
                _draw_era_road_traffic(
                    draw, to_screen, zoom, t_s, era,
                    has_wheel=has_wheel,
                    has_huts=has_huts,
                    is_empty_launch=is_empty_launch,
                    has_battle=(battle is not None),
                )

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

            # 1d. Evolving Original Cave Museum dynamic accents (Bronze/Classical torch braziers & Holo Dome light motes!).
            if season_name == "Earth" and x0 - 180 <= CAVE_X <= x1 + 180 and y0 - 180 <= CAVE_Y <= y1 + 180:
                if era in ("Bronze Age", "Classical Age"):
                    for side_b in (-1.0, 1.0):
                        bsx, bsy = to_screen(CAVE_X + side_b * 82.0, CAVE_Y + 12.0)
                        flk_b = 1.0 + 0.16 * math.sin(t_s * 12.0 + side_b)
                        _draw_radial_glow(draw, bsx, bsy, 22.0 * zoom * flk_b, (255, 164, 48), 115)
                        fr_b = 4.2 * zoom * flk_b
                        draw.polygon([(bsx - fr_b, bsy + 2 * zoom), (bsx, bsy - fr_b * 2.1), (bsx + fr_b, bsy + 2 * zoom)], fill=(255, 224, 96, 240))
                elif era in ("Cyber Age", "Solarpunk Age", "Space Age"):
                    csx_d, csy_d = to_screen(CAVE_X, CAVE_Y - 12.0)
                    hp = 0.55 + 0.45 * math.sin(t_s * 3.4)
                    ring_col = (108, 250, 218) if era == "Solarpunk Age" else (78, 242, 255)
                    _draw_radial_glow(draw, csx_d, csy_d - 16 * zoom, 118.0 * zoom, ring_col, int(42 + 28 * hp))
                    draw.ellipse((csx_d - 134 * zoom, csy_d - 22 * zoom, csx_d + 134 * zoom, csy_d + 78 * zoom), outline=(*ring_col, int(115 + 95 * hp)), width=max(2, int(2.6 * zoom)))
                    # 10 floating translucent holographic preservation dome light particles
                    for h_i in range(10):
                        hu = (t_s * (0.28 + (h_i % 3) * 0.08) + h_i * 0.10) % 1.0
                        ang_h = h_i * 0.628 + t_s * 0.55
                        hx_p = csx_d + math.cos(ang_h) * (96.0 - hu * 32.0) * zoom
                        hy_p = csy_d + 36.0 * zoom - hu * 145.0 * zoom
                        hr_p = max(1.5, (2.6 + (h_i % 2) * 1.2) * zoom)
                        ha_p = int(215 * math.sin(hu * math.pi))
                        draw.ellipse((hx_p - hr_p * 2.2, hy_p - hr_p * 2.2, hx_p + hr_p * 2.2, hy_p + hr_p * 2.2), fill=(*ring_col, int(ha_p * 0.35)))
                        draw.ellipse((hx_p - hr_p, hy_p - hr_p, hx_p + hr_p, hy_p + hr_p), fill=(224, 255, 255, ha_p))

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

            # 4b. Old-era faction clash / Kings Duel (Days 11, 18, 25, 32 or #WAR vote!).
            if battle is not None:
                if x0 - 240 <= PLAZA_X <= x1 + 240 and y0 - 160 <= PLAZA_Y + 260.0 <= y1 + 160:
                    _draw_faction_battle_scene(draw, to_screen, zoom, battle, t_s=t_s, font_pill=fonts["plot_label"])

            # 4c. Final-week staged Lunar launchpad/gantry/rocket assembly -> Day 70 Blast Off! (>=220px clear of Cave!)
            if day >= season_len - 6:
                r_wx, r_wy = PLAZA_X + 265.0, PLAZA_Y - 95.0
                if x0 - 220 <= r_wx <= x1 + 220:
                    rsx, rsy = to_screen(r_wx, r_wy)
                    rocket_t = (t_s - t_cta_beat + 1.0) if (is_finale and t_s >= t_cta_beat - 0.15) else t_s
                    _draw_lunar_rocket_stage(draw, rsx, rsy, zoom, day=day, season_length=season_len, t_s=rocket_t)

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
                is_frozen = (cid in active_frozen_ids) or (cid == active_callout_cid)
                if not is_frozen:
                    w["eff_t"] += dt_frame
                u, du_dt, cycle_moving = _eval_walker_cycle(
                    w["eff_t"], w["speed"], w["phase"], w["cycle_offset_s"],
                )
                is_moving = (not is_frozen) and cycle_moving
                wx, wy, path_dx = _sample_polyline_path(w["path"], u)
                if active_land_mask is not None and not w.get("is_mini_island_local"):
                    wx, wy = _clamp_to_archipelago_land(active_land_mask, wx, wy, day=day, fallback_x=w["hx"], fallback_y=w["hy"])
                walker_live_xy[cid] = (wx, wy)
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
                    if active_land_mask is not None:
                        d_wx, d_wy = _clamp_to_archipelago_land(active_land_mask, d_wx, d_wy, day=day, fallback_x=wx, fallback_y=wy)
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
                if active_land_mask is not None:
                    a_wx, a_wy = _clamp_to_archipelago_land(active_land_mask, a_wx, a_wy, day=day, fallback_x=float(animal["hx"]), fallback_y=float(animal["hy"]))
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
                        bx_i, by_i, blvl_i, bst_i, bht_i = b_info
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

                    bht_d = str(db.get("house_type") or "").strip().lower()
                    sp_key = (1, "ruined", bht_d) if db["status"] == "ruined" else ((1, "fallen", bht_d) if db["status"] == "fallen" else ((1 if bht_d == "stone_burrow" else draw_lvl), "active", bht_d))
                    sp = sprite_cache.get(sp_key)
                    if sp is None:
                        sp = _make_building_sprite(sp_key[0], sp_key[1], pal, era, is_frosted=is_ice_age_active, house_type=bht_d)
                        sprite_cache[sp_key] = sp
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
                    bx_i, by_i, blvl_i, bst_i, bht_i = payload
                    bsx, bsy = to_screen(bx_i, by_i)
                    sp_key = (1, "ruined", bht_i) if bst_i == "ruined" else ((1, "fallen", bht_i) if bst_i == "fallen" else ((1 if bht_i == "stone_burrow" else blvl_i), "active", bht_i))
                    sp = sprite_cache.get(sp_key)
                    if sp is None and bht_i:
                        sp = _make_building_sprite(sp_key[0], sp_key[1], pal, era, is_frosted=is_ice_age_active, house_type=bht_i)
                        sprite_cache[sp_key] = sp
                    if sp is not None:
                        sw = max(8, int(round(SPRITE_W * zoom)))
                        sh = max(8, int(round(SPRITE_H * zoom)))
                        scaled_sp = sp.resize((sw, sh), Image.Resampling.BILINEAR)
                        frame.paste(scaled_sp, (int(round(bsx - SPRITE_AX * zoom)), int(round(bsy - SPRITE_AY * zoom))), scaled_sp)
                    continue

                if ent_kind == "fg_tree":
                    tx_t, ty_t, tsc_t, tvar_t = payload
                    tsx, tsy = to_screen(tx_t, ty_t)
                    _draw_tree(draw, tsx, tsy, tsc_t * zoom, pal, tvar_t, is_frosted=is_ice_age_active, raw_era=era)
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
                if active_callout_cid >= 0:
                    spot_cid = active_callout_cid
                elif active_spotlight is not None and active_spotlight.get("citizen_id") is not None:
                    spot_cid = int(active_spotlight["citizen_id"])
                else:
                    spot_cid = active_focus_id
                is_active_spotlight = (
                    spot_cid >= 0
                    and cid == spot_cid
                    and (
                        (active_callout_cid >= 0 and allowed_wave_source_by_cid.get(cid) == ("callout", cid))
                        or (
                            active_callout_cid < 0
                            and (active_spotlight is not None or active_beat in ("hook", "spawn", "upgrade", "great_work"))
                            and allowed_wave_source_by_cid.get(cid) == ("wp", wp_idx)
                        )
                    )
                )
                is_spot = is_active_spotlight or (cid == active_focus_id) or (w["rank"] == 1) or (cid == gw_id) or (cid in active_frozen_ids)
                if is_active_spotlight:
                    if active_callout_cid >= 0:
                        pop_mult = 1.24 + 0.04 * math.sin(t_s * 9.0)
                        steady_mult = 1.28
                    else:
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

                in_cave_exclusion = (season_name == "Earth") and (math.hypot(wx - CAVE_X, wy - CAVE_Y) < 115.0) and (not is_active_spotlight)
                if (not in_cave_exclusion) and 320 < sy < 1340 and 45 < sx < OUT_W - 45:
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

                    # Deterministic staggered 1-second (30-frame) comic micro speech bubbles (day-varied + warm reactions!).
                    cycle_len = 135  # 4.5s per citizen slot, staggered cleanly
                    slot_frame = (fidx + cid * 37 + day * 23) % cycle_len
                    force_zoom_bubble = is_active_spotlight and w["is_new"] and (fidx % 45) < 28
                    if (slot_frame < 30 or force_zoom_bubble) and 410 < steady_top_y < 1205:
                        if force_zoom_bubble:
                            b_pop = 1.0
                        elif slot_frame < 4:
                            b_pop = pop_in_scale(slot_frame / 4.0 * 0.40, 0.40)
                        elif slot_frame >= 27:
                            b_pop = max(0.35, (30 - slot_frame) / 3.0)
                        else:
                            b_pop = 1.0
                        if w["is_new"] and (is_active_spotlight or (cid + day) % 2 == 0):
                            b_icon = "spark" if (fidx // 45 + cid) % 2 == 0 else "heart"
                        elif active_beat == "great_work" and (cid == gw_id or w["rank"] == 1):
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
                            b_icon = ("heart", "spark", "coin", "hammer", "flame" if has_fire else "heart", "crown")[(cid + day) % 6]
                        b_prio = dist_center - (260.0 if is_vip else 0.0)
                        bubble_candidates.append((b_prio, sx, steady_top_y, b_icon, b_pop, zoom))

            # 5b. Light dynamic atmospheric tint (main ~10% Industrial sepia & ~22% Space indigo washes live in
            # _apply_cinematic_grade BEFORE emissive bloom so dynamic rocket flames, hover-pods & holo dome glow brightly!).
            if season_name == "Earth":
                if (not has_fire) and day == 1:
                    draw.rectangle((0, 0, OUT_W, OUT_H), fill=(18, 34, 74, 18))
                elif (not has_fire) and day > 1:
                    draw.rectangle((0, 0, OUT_W, OUT_H), fill=(14, 24, 52, 56))
                elif era == "Space Age":
                    draw.rectangle((0, 0, OUT_W, OUT_H), fill=(12, 16, 48, 12))

            roadmap_visible_now = is_empty_launch and bool(roadmap_teaser) and (t_roadmap_start <= t_s <= t_roadmap_start + 2.2)

            # Evaluate continuous left-side RPG Citizen Showcase Card (max 1 card per citizen, zero Day 1 PiP overlap).
            card_walker: dict[str, Any] | None = None
            card_spotlight: dict[str, Any] | None = None
            card_alpha, card_slide_u = 0.0, 0.0
            if not roadmap_visible_now:
                sc_entry, card_alpha, card_slide_u = _eval_left_showcase_card(t_s, left_showcase_schedule)
                if sc_entry is not None and card_alpha > 0.01:
                    cand_w = walkers_by_id.get(int(sc_entry["cid"]))
                    if cand_w is not None:
                        card_walker = cand_w
                        card_spotlight = sc_entry["spotlight"]

            # 6. Unified dynamic screen-space labels (textbbox + 14px padding) with STRICT collision avoidance!
            placed_boxes: list[tuple[float, float, float, float]] = []
            # Reserve upper-left zone while the 1.5s 240x240 `DAY 1` flashback PiP is visible on Day 4+.
            if day1_pip_img is not None and 0.0 <= t_s <= 1.50:
                placed_boxes.append((34.0, 352.0, 298.0, 616.0))
            # Reserve upper-right zone occupied by Milo's narrator medallion & pill so labels never clip behind him.
            if mascot_pack is not None:
                placed_boxes.append((float(OUT_W - 190), 348.0, float(OUT_W - 14), 532.0))
            # Reserve upper-left zone while the mini RPG Shoutout Card is visible so labels/bubbles never clip behind it.
            if card_walker is not None:
                placed_boxes.append((
                    float(SHOUTOUT_CARD_X - 8),
                    float(SHOUTOUT_CARD_Y - 8),
                    float(SHOUTOUT_CARD_X + SHOUTOUT_CARD_W + 10),
                    float(SHOUTOUT_CARD_Y + SHOUTOUT_CARD_H + 10),
                ))

            # Prioritize the permanent `THE ORIGINAL CAVE` monument plaque (Day 7+) / bare cave label (Days 1-6)
            # BEFORE all citizen tags so it is ALWAYS visible and never suppressed by collision avoidance.
            cave_sx_scr, cave_sy_scr = to_screen(CAVE_X, CAVE_Y)
            cave_excl_r_scr = 115.0 * min(1.15, max(0.75, zoom))
            if not has_orig_cave_monument and x0 - 40 <= CAVE_X <= x1 + 40 and y0 - 40 <= CAVE_Y <= y1 + 40:
                csx, csy = to_screen(CAVE_X, CAVE_Y - 114.0)
                if 366 < csy < 1180:
                    _draw_pill_label(
                        draw, csx, csy, _cave_starter_label(season_name), fonts["mon_label"],
                        fill_bg=(24, 20, 16, 212), border_col=(*pal["accent"], 220),
                        text_col=(255, 240, 186), placed_boxes=placed_boxes, pad_x=14.0, pad_y=5.0,
                    )
            if is_empty_launch and (not roadmap_visible_now) and x0 - 120 <= CAVE_X <= x1 + 120 and y0 - 120 <= CAVE_Y + 92 <= y1 + 120:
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
                    y_off = -126.0 if (is_cave_mon and era in ("Industrial Age", "Modern Age", "Cyber Age", "Solarpunk Age", "Space Age")) else (-118.0 if is_cave_mon else 46.0)
                    sx, sy = to_screen(mx, my + y_off)
                    if 360 < sy < 1235:
                        m_lbl = str(m.get("name") or "").upper()
                        if is_cave_mon and season_name == "Earth" and era in ("Industrial Age", "Modern Age"):
                            m_lbl = "ORIGIN MUSEUM  •  THE ORIGINAL CAVE"
                        _draw_pill_label(
                            draw, sx, sy + (0.0 if is_cave_mon else 28.0), m_lbl, fonts["mon_label"],
                            fill_bg=(26, 20, 14, 232) if is_cave_mon else (26, 20, 14, 220),
                            border_col=(*GOLD_HIGHLIGHT, 250) if is_cave_mon else (*pal["accent"], 235),
                            text_col=GOLD_HIGHLIGHT if is_cave_mon else (255, 238, 178),
                            placed_boxes=placed_boxes, pad_x=14.0, pad_y=5.0,
                        )

            for prio, sx, sy_top, lbl, og_badge, is_vip, cid in tag_candidates:
                if cid == active_focus_id:
                    if season_name == "Earth" and math.hypot(sx - cave_sx_scr, sy_top - cave_sy_scr) < cave_excl_r_scr * 0.82:
                        continue
                    _draw_pill_label(
                        draw, sx, sy_top, lbl, fonts["tag"],
                        fill_bg=(16, 20, 28, 228), border_col=(*GOLD_HIGHLIGHT, 245),
                        text_col=(255, 248, 220), placed_boxes=placed_boxes, pad_x=14.0, pad_y=6.0,
                        badge_text=og_badge, badge_col=GOLD_HIGHLIGHT,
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
            # Enforce strict 115px radius no-label exclusion zone around the Original Cave entrance `(1200, 1075)`.
            max_floating_tags = 4 if has_huts else 5
            tag_candidates.sort(key=lambda item: item[0])
            drawn_citizens = 1 if active_focus_id >= 0 and any(c[6] == active_focus_id for c in tag_candidates) else 0
            for _, sx, sy_top, lbl, og_badge, is_vip, cid in tag_candidates:
                if cid == active_focus_id or drawn_citizens >= max_floating_tags:
                    continue
                if season_name == "Earth" and math.hypot(sx - cave_sx_scr, sy_top - cave_sy_scr) < cave_excl_r_scr:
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

            # 7. Weather, crisis, Ice Age frost/snow, aurora & empty-cave launch overlays.
            crisis_fade = _clamp(1.0 - max(0.0, t_s - 4.0) / 2.5, 0.55, 1.0) if has_disaster else 1.0
            drew_weather = _draw_disaster_scene(
                draw,
                OUT_W,
                OUT_H,
                to_screen,
                zoom,
                day=day,
                raw_era=era,
                season_name=season_name,
                disaster_name=disaster_name if (has_disaster or is_plague) else "",
                t_s=t_s,
                is_ice_warning=is_ice_warning or is_ice_age_active,
                is_flood_warning=is_flood_warning,
                is_solar_flare=is_solar_flare,
                fade=crisis_fade,
                meander=meander,
                draw_raider_ships=False,
                epidemic_name=str(plan.get("epidemic_name") or ""),
            )
            if is_empty_launch:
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
            elif (not drew_weather) and has_fire and season_name in ("Earth", "Ocean World", "Sky Islands"):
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
            elif card_walker is not None and card_spotlight is not None:
                _draw_spotlight_shoutout_card(
                    frame,
                    card_walker,
                    card_spotlight,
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
            if roadmap_visible_now:
                # 2.2-second high-retention Week 1 unlock roadmap flash banner (shifted +40px down for zero overlap!).
                dt_r = t_s - t_roadmap_start
                fade_r = _clamp(min(dt_r / 0.18, (2.2 - dt_r) / 0.25), 0.0, 1.0)
                by0, by1 = 1085, 1228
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
            if mascot_pack is not None:
                v_amp = float(voice_amp_env[fidx]) if (voice_amp_env is not None and fidx < len(voice_amp_env)) else None
                denied_now = any(
                    float(g.get("t_start", 0.0)) <= t_s <= float(g.get("t_start", 0.0)) + float(g.get("duration", 0.94))
                    for g in (denied_gags or ())
                )
                _draw_narrator_badge(
                    frame,
                    draw_ui,
                    t_s,
                    speech_end_s,
                    word_events,
                    narrator_mood_cues,
                    mascot_pack,
                    fonts,
                    narrator_name=narrator_name,
                    voice_amp=v_amp,
                    is_snowy=bool(is_ice_age_active or day == 1),
                    denied_active=denied_now,
                )
            if denied_gags:
                _draw_denied_gag_overlay(frame, draw_ui, t_s, denied_gags, fonts)
            _draw_captions(draw_ui, t_s, chunks, fonts, mascot_active=(mascot_pack is not None))

            if save_artifacts and (not thumb_saved) and fidx == thumb_frame_idx:
                try:
                    thumb_out = _safe_path(safe_out.parent / "thumbnail.jpg")
                    frame.save(thumb_out, format="JPEG", quality=92, optimize=True)
                    thumb_saved = True
                except Exception as exc:
                    print(f"[WARN] Could not save cover thumbnail: {exc}")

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
