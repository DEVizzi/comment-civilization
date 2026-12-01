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
SFX_DIR = ROOT_DIR / "assets" / "sfx"

WORLD_SIZE = 2400
PLAZA_X = 1200
PLAZA_Y = 1200
OUT_W = 1080
OUT_H = 1920
FPS = 30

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


def build_caption_chunks(
    word_events: list[dict[str, Any]],
    raw_script: str = "",
    max_words: int = 3,
    max_chars: int = 19,
) -> list[dict[str, Any]]:
    """Splits strictly at punctuation boundaries (., !, ?, ,) first, then groups into 2–3 word chunks."""
    enriched = attach_script_punctuation(word_events, raw_script=raw_script)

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
    elev = 0.58 * n1 + 0.30 * n2 + 0.12 * n3

    dx = np.roll(elev, -3, axis=1) - np.roll(elev, 3, axis=1)
    dy = np.roll(elev, -3, axis=0) - np.roll(elev, 3, axis=0)
    shade = np.clip(1.0 - (dx + dy) * 2.8, 0.80, 1.18)

    g_lo = np.array(pal["grass_lo"], dtype=np.float32)
    g_hi = np.array(pal["grass_hi"], dtype=np.float32)
    h_tint = np.array(pal["hill_tint"], dtype=np.float32)

    t = np.clip((elev - 0.18) / 0.68, 0.0, 1.0)[..., None]
    rgb = g_lo * (1.0 - t) + g_hi * t
    hill_w = np.clip((elev - 0.62) / 0.28, 0.0, 1.0)[..., None] * 0.42
    rgb = rgb * (1.0 - hill_w) + h_tint * hill_w
    rgb *= shade[..., None]

    yy, xx = np.indices((WORLD_SIZE, WORLD_SIZE), dtype=np.int32)
    iso_a = (xx + 2 * yy) % 128
    iso_b = (xx - 2 * yy) % 128
    grid_mask = (iso_a < 2) | (iso_b < 2)
    ga = float(pal["grid_alpha"]) / 255.0
    rgb[grid_mask] = rgb[grid_mask] * (1.0 - ga) + np.array([255.0, 248.0, 224.0], dtype=np.float32) * ga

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
    ripple = (np.sin(xx * 0.045 + yy * 0.16 + n2 * 5.0) * 0.5 + 0.5)
    foam = ((dist_norm > 0.85) & (dist_norm < 0.96)).astype(np.float32) * 0.42
    w_col += (ripple[..., None] * 14.0) + foam[..., None] * np.array([210.0, 235.0, 238.0], dtype=np.float32)
    rgb = np.where(water_mask[..., None], w_col, rgb)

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


def _draw_tree(draw: ImageDraw.ImageDraw, x: float, y: float, scale: float, pal: dict[str, Any], variant: int) -> None:
    r = 16 * scale
    draw.ellipse((x - r * 0.2, y - r * 0.2, x + r * 2.1, y + r * 0.9), fill=(18, 28, 16, 62))
    draw.rectangle((x - 3 * scale, y - 10 * scale, x + 3 * scale, y + 3 * scale), fill=(88, 58, 36))
    if variant % 2 == 0:
        for ty, tw, th, col in ((-8, 1.15, 1.35, pal["tree_a"]), (-18, 0.92, 1.25, pal["tree_b"]), (-27, 0.65, 1.10, pal["tree_hi"])):
            by = y + ty * scale
            draw.polygon([(x - r * tw, by), (x + r * tw, by), (x, by - r * th)], fill=col, outline=(22, 42, 22, 110))
    else:
        draw.ellipse((x - r * 1.05, y - r * 2.0, x + r * 1.05, y - r * 0.15), fill=pal["tree_a"])
        draw.ellipse((x - r * 0.95, y - r * 2.25, x + r * 0.72, y - r * 0.55), fill=pal["tree_b"])
        draw.ellipse((x - r * 0.70, y - r * 2.15, x + r * 0.22, y - r * 1.22), fill=pal["tree_hi"])


def _draw_roads_and_plaza(draw: ImageDraw.ImageDraw, pal: dict[str, Any], era: str) -> None:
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

    # Era-appropriate river crossing (rough timber log bridge in Stone Age, stone/steel later).
    by = river_center_y(PLAZA_X)
    if era == "Stone Age":
        draw.rectangle((PLAZA_X - 54, by - 118, PLAZA_X + 54, by + 118), fill=(86, 54, 30), outline=(44, 28, 16), width=4)
        for py in range(int(by - 110), int(by + 112), 14):
            draw.rounded_rectangle((PLAZA_X - 48, py, PLAZA_X + 48, py + 11), radius=4, fill=(138, 94, 54), outline=(74, 48, 26), width=2)
    else:
        draw.rectangle((PLAZA_X - 60, by - 118, PLAZA_X + 60, by + 118), fill=(98, 72, 48), outline=(48, 34, 22), width=4)
        draw.rectangle((PLAZA_X - 48, by - 112, PLAZA_X + 48, by + 112), fill=pal["plaza_a"])
        for py in range(int(by - 104), int(by + 106), 18):
            draw.line((PLAZA_X - 46, py, PLAZA_X + 46, py), fill=(116, 92, 66, 120), width=2)


def _draw_plot_pad(draw: ImageDraw.ImageDraw, x: float, y: float, level: int, era: str) -> None:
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


def _make_building_sprite(level: int, status: str, pal: dict[str, Any], era: str) -> Image.Image:
    """Renders a building body onto a reusable transparent RGBA sprite for smooth pop-in scaling."""
    img = Image.new("RGBA", (SPRITE_W, SPRITE_H), (0, 0, 0, 0))
    d = ImageDraw.Draw(img, "RGBA")
    _draw_building_body(d, SPRITE_AX, SPRITE_AY, level, status, pal, era)
    return img


def _draw_monument(draw: ImageDraw.ImageDraw, m: dict[str, Any], pal: dict[str, Any], era: str) -> None:
    """Draws strict era-accurate hero monuments (nameplates rendered dynamically in screen space!)."""
    x = float(m["x"])
    y = float(m["y"])
    kind = str(m.get("kind") or "statue")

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


def bake_world_canvas(state: dict[str, Any], dynamic_citizen_ids: set[int]) -> Image.Image:
    """Pre-bakes the 2400x2400 era-accurate world canvas (leaving animated buildings as pads only)."""
    era = str(state.get("era") or "Stone Age")
    pal = ERA_PALETTES.get(era) or ERA_PALETTES["Stone Age"]
    world = _build_terrain_base(pal, seed=42)
    draw = ImageDraw.Draw(world, "RGBA")

    _draw_roads_and_plaza(draw, pal, era)

    citizens = list((state.get("citizens") or {}).values())
    monuments = list(state.get("monuments") or [])
    districts = list(state.get("districts") or [])

    for c in citizens:
        cx, cy = float(c["x"]), float(c["y"])
        if abs(cx - PLAZA_X) < abs(cy - PLAZA_Y):
            draw.line((cx, cy, PLAZA_X, cy), fill=(*pal["road"], 172), width=16)
        else:
            draw.line((cx, cy, cx, PLAZA_Y), fill=(*pal["road"], 172), width=16)

    avoid: list[tuple[float, float, float]] = [(PLAZA_X, PLAZA_Y, 275.0)]
    for c in citizens:
        avoid.append((float(c["x"]), float(c["y"]), 88.0))
    for m in monuments:
        avoid.append((float(m["x"]), float(m["y"]), 105.0))
    for d in districts:
        avoid.append((float(d["x"]), float(d["y"]), 155.0))

    for d in districts:
        _draw_district(draw, d, pal, era)

    # Always bake yard pads underneath citizen plots first.
    for c in citizens:
        _draw_plot_pad(draw, float(c["x"]), float(c["y"]), int(c.get("building_level", 1)), era)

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
        if math.hypot(tx - PLAZA_X, ty - PLAZA_Y) < 520 and rng.random() < 0.52:
            continue
        render_queue.append((ty, "tree", (tx, ty, rng.uniform(0.78, 1.42), i)))

    for c in citizens:
        if int(c["id"]) not in dynamic_citizen_ids:
            render_queue.append((float(c["y"]), "building", c))
    for m in monuments:
        render_queue.append((float(m["y"]), "monument", m))

    render_queue.sort(key=lambda item: item[0])
    for _, kind, obj in render_queue:
        if kind == "tree":
            _draw_tree(draw, obj[0], obj[1], obj[2], pal, obj[3])
        elif kind == "building":
            _draw_building_body(draw, float(obj["x"]), float(obj["y"]), int(obj.get("building_level", 1)), str(obj.get("status") or "active"), pal, era)
        elif kind == "monument":
            _draw_monument(draw, obj, pal, era)

    for _ in range(180):
        wx = rng.uniform(120, WORLD_SIZE - 120)
        wy = rng.uniform(120, WORLD_SIZE - 120)
        if abs(wy - river_center_y(wx)) < 115 or math.hypot(wx - PLAZA_X, wy - PLAZA_Y) < 255:
            continue
        col = rng.choice(((255, 224, 96, 175), (255, 248, 224, 165), (146, 138, 126, 175)))
        draw.ellipse((wx - 3, wy - 2, wx + 3, wy + 2), fill=col)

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
    if not waypoints:
        return PLAZA_X, PLAZA_Y, 1.15, {}
    n = len(waypoints)
    for idx, wp in enumerate(waypoints):
        ts = float(wp["t_start"])
        te = float(wp["t_end"])
        if t_s <= te or idx == n - 1:
            span = max(0.001, te - ts)
            local = _clamp((t_s - ts) / span, 0.0, 1.0)
            trans_frac = 0.34
            if idx > 0 and local < trans_frac:
                prev = waypoints[idx - 1]
                e = _ease_in_out_cubic(local / trans_frac)
                cx = float(prev["target_x"]) + (float(wp["target_x"]) - float(prev["target_x"])) * e
                cy = float(prev["target_y"]) + (float(wp["target_y"]) - float(prev["target_y"])) * e
                zm = float(prev["zoom"]) + (float(wp["zoom"]) - float(prev["zoom"])) * e
            else:
                cx = float(wp["target_x"])
                cy = float(wp["target_y"])
                zm = float(wp["zoom"]) + 0.05 * (local - 0.5)
            cx += 8.0 * math.sin(t_s * 0.65 + idx)
            cy += 6.0 * math.cos(t_s * 0.52 + idx)
            return cx, cy, _clamp(zm, 0.86, 2.35), wp
    last = waypoints[-1]
    return float(last["target_x"]), float(last["target_y"]), _clamp(float(last["zoom"]), 0.86, 2.35), last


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
) -> bool:
    """Measures exact textbbox (+14px horizontal padding), clamps inside screen, skips on overlap."""
    clean = _ascii_safe_ui(label)
    if not clean:
        return False
    tw, th = _measure_text(draw, clean, font)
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
    draw.text(((bx0 + bx1) * 0.5, (by0 + by1) * 0.5), clean, fill=text_col, font=font, anchor="mm")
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
    day = int(plan.get("day", 1))
    year_lbl = str(plan.get("year_label") or "9,300 BC")
    era = str(plan.get("era") or "Stone Age").upper()
    pop = int(plan.get("total_population", 0))
    ms = plan.get("next_milestone") or {"current": pop, "target": 10, "label": "Stone Circle"}
    ms_cur = int(ms.get("current", pop))
    ms_tgt = max(1, int(ms.get("target", 10)))
    ms_lbl = str(ms.get("label") or "Landmark").upper()

    # Main top glass HUD panel
    draw.rounded_rectangle((42, 86, OUT_W - 42, 244), radius=28, fill=(14, 18, 24, 214), outline=(*accent, 218), width=3)
    header = f"DAY {day}  •  {year_lbl}  •  {era}"
    draw.text((OUT_W // 2, 124), header, fill=(255, 250, 236), font=fonts["hud_title"], anchor="mm")

    vote = plan.get("active_vote") or {}
    vote_str = f"VOTE: {vote.get('option_a', '#FARM')} vs {vote.get('option_b', '#FORT')}"
    draw.text((76, 166), f"POP: {pop}", fill=accent, font=fonts["hud_sub"], anchor="lm")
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
    callout = _ascii_safe_ui(str(wp.get("callout") or ""))
    if callout:
        icon = str(wp.get("icon") or "spark")
        is_disaster = icon == "bolt" or "STRIKES" in callout
        bg = (146, 28, 28, 226) if is_disaster else (18, 24, 34, 214)
        border = (255, 112, 92, 238) if is_disaster else (*accent, 228)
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
    f = float(facing)
    sw = max(2, int(round(2.4 * s)))

    if era == "Stone Age":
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

    if era == "Bronze & Iron Age":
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

    if era == "Medieval & Renaissance":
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

    if era == "Industrial & Modern":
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
) -> float:
    """Draws a chunky 2.5D chibi citizen (~30–34px tall @ 1.0x) and returns the top screen Y."""
    cid = w["id"]
    rank = w["rank"]
    job = w["job"]
    f = float(facing)
    base_scale = 1.12 if w["is_veteran"] else 1.0
    s = max(0.75, zoom) * base_scale
    ow = max(2, int(round(2.0 * min(1.35, s))))

    # Squash-and-stretch bouncy walk cycle: p = frame * 0.35 + citizen_id * 1.7
    p = fidx * 0.35 + cid * 1.7
    sin_p = math.sin(p)
    hop_n = abs(sin_p)
    hop_y = hop_n * 4.0 * s
    sq = max(0.0, 1.0 - hop_n * 3.6)
    wx_stretch = 1.0 + 0.06 * sq
    wy_stretch = 1.0 - 0.06 * sq
    sway_x = math.cos(p) * 1.0 * s

    # 1. Subtle pulsing golden ground aura ring under #1 Ranked Leader
    if rank == 1:
        pulse = 0.5 + 0.5 * math.sin(t_s * 5.2)
        arx = (15.5 + 4.0 * pulse) * s
        ary = arx * 0.48
        draw.ellipse((sx - arx, sy - ary, sx + arx, sy + ary), outline=(*GOLD_HIGHLIGHT, int(115 + 100 * pulse)), width=max(2, int(2.4 * s)))
        irx = 12.2 * s
        iry = irx * 0.46
        draw.ellipse((sx - irx, sy - iry, sx + irx, sy + iry), fill=(255, 213, 79, 44))

    # 2. Ground contact shadow directly under the feet: rgba(20, 15, 10, 90)
    sh_scale = 1.0 - 0.16 * hop_n
    sh_rx = 9.8 * s * sh_scale
    sh_ry = 4.3 * s * sh_scale
    draw.ellipse((sx - sh_rx, sy - sh_ry, sx + sh_rx, sy + sh_ry), fill=_CHIBI_SHADOW)

    cx = sx + sway_x
    body_bot = sy - 2.4 * s - hop_y
    torso_h = 12.8 * s * wy_stretch
    torso_hw = 7.6 * s * wx_stretch
    body_top = body_bot - torso_h

    # 3. Flowing colored cape behind torso for Top 3 & high-streak/level>=3 veterans
    if w["is_veteran"]:
        cape_sway = math.sin(p * 0.85) * 3.0 * s
        cape_pts = [
            (cx - f * 2.5 * s, body_top + 1.8 * s),
            (cx + f * 3.2 * s, body_top + 2.2 * s),
            (cx - f * (10.5 * s) + cape_sway, body_bot + 1.8 * s),
            (cx - f * (12.8 * s) + cape_sway, body_bot - 1.2 * s),
        ]
        draw.polygon(cape_pts, fill=w["cape_color"], outline=_CHIBI_OUTLINE, width=ow)

    # 4. Alternating tiny foot dots with charcoal outline
    stride_x = sin_p * 3.2 * s
    foot_l_lift = max(0.0, -sin_p) * 2.2 * s
    foot_r_lift = max(0.0, sin_p) * 2.2 * s
    frx, fry = 2.8 * s, 2.0 * s
    foot_col = (58, 44, 34) if era != "Space Age" else (82, 98, 122)
    fx_l = sx - 3.3 * s - stride_x
    fy_l = sy - 1.2 * s - foot_l_lift
    fx_r = sx + 3.3 * s + stride_x
    fy_r = sy - 1.2 * s - foot_r_lift
    draw.ellipse((fx_l - frx, fy_l - fry, fx_l + frx, fy_l + fry), fill=foot_col, outline=_CHIBI_OUTLINE, width=ow)
    draw.ellipse((fx_r - frx, fy_r - fry, fx_r + frx, fy_r + fry), fill=foot_col, outline=_CHIBI_OUTLINE, width=ow)

    # 5. Back hand (opposite facing direction)
    hand_r = 2.6 * s
    bhx = cx - f * (torso_hw + 0.6 * s)
    bhy = body_top + torso_h * 0.56 - sin_p * 1.4 * s
    draw.ellipse((bhx - hand_r, bhy - hand_r, bhx + hand_r, bhy + hand_r), fill=w["skin"], outline=_CHIBI_OUTLINE, width=ow)

    # 6. Era-specific chunky rounded torso tunic
    oidx = w["outfit_idx"]
    if era == "Stone Age":
        tunic = _STONE_AGE_TUNICS[oidx]
    elif era == "Bronze & Iron Age":
        tunic = _BRONZE_AGE_TUNICS[oidx]
    elif era == "Medieval & Renaissance":
        tunic = _MEDIEVAL_TUNICS[oidx]
    elif era == "Industrial & Modern":
        tunic = _INDUSTRIAL_COATS[oidx]
    else:
        tunic = _SPACE_SUITS[oidx]

    draw.rounded_rectangle(
        (cx - torso_hw, body_top, cx + torso_hw, body_bot),
        radius=max(3, int(round(4.6 * s))),
        fill=tunic, outline=_CHIBI_OUTLINE, width=ow,
    )

    # Era-specific outfit detailing on chest
    if era == "Stone Age":
        # Diagonal fur/leather sash strap across chest
        draw.line(
            (cx - f * (torso_hw * 0.68), body_top + 1.5 * s, cx + f * (torso_hw * 0.68), body_bot - 1.6 * s),
            fill=(74, 46, 26), width=max(2, int(round(2.4 * s))),
        )
        # Subtle warm fur trim accent on bottom hem
        draw.line((cx - torso_hw * 0.72, body_bot - 1.8 * s, cx + torso_hw * 0.72, body_bot - 1.8 * s), fill=(232, 212, 176), width=max(1, int(round(1.6 * s))))
    elif era == "Bronze & Iron Age":
        by_b = body_bot - torso_h * 0.34
        draw.line((cx - torso_hw + 1, by_b, cx + torso_hw - 1, by_b), fill=(92, 58, 32), width=max(2, int(round(2.2 * s))))
        draw.rectangle((cx + f * 0.8 * s - 2.3 * s, by_b - 1.8 * s, cx + f * 0.8 * s + 2.3 * s, by_b + 1.8 * s), fill=(228, 178, 62), outline=_CHIBI_OUTLINE, width=1)
    elif era == "Medieval & Renaissance":
        # Colored tabard strip indicating job color
        tw_t = torso_hw * 0.48
        draw.rectangle((cx - tw_t, body_top + 1.0 * s, cx + tw_t, body_bot - 1.0 * s), fill=w["color"], outline=_CHIBI_OUTLINE, width=max(1, ow - 1))
    elif era == "Industrial & Modern":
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

    # Expressive directional eyes (#1A1A1A) + crisp 1px+ white specular highlights
    eye_shift = f * 2.2 * s
    eye_y = head_cy + 1.0 * s
    eye_rx = max(1.2, 1.35 * s)
    eye_ry = max(1.6, 2.0 * s)
    for side in (-1.0, 1.0):
        ex = cx + eye_shift + side * 2.9 * s
        draw.ellipse((ex - eye_rx, eye_y - eye_ry, ex + eye_rx, eye_y + eye_ry), fill=_CHIBI_EYE)
        # Tiny white specular highlight dot in each eye
        hl_r = max(0.85, 0.72 * s)
        hx_e = ex - 0.35 * s + f * 0.25 * s
        hy_e = eye_y - 0.75 * s
        draw.ellipse((hx_e - hl_r, hy_e - hl_r, hx_e + hl_r, hy_e + hl_r), fill=(255, 255, 255, 245))

    # Subtle rosy cheek dots on spotlighted citizens
    if is_spotlighted:
        crx, cry = 1.65 * s, 1.05 * s
        cy_ck = eye_y + 2.4 * s
        for side in (-1.0, 1.0):
            ckx = cx + eye_shift + side * 4.5 * s
            draw.ellipse((ckx - crx, cy_ck - cry, ckx + crx, cy_ck + cry), fill=(242, 114, 122, 138))

    # Space Age sleek visor stripe across the eyes
    if era == "Space Age":
        vx0 = cx + eye_shift - 6.0 * s
        vx1 = cx + eye_shift + 6.0 * s
        draw.rounded_rectangle((vx0, eye_y - 2.6 * s, vx1, eye_y + 2.2 * s), radius=max(1, int(2 * s)), fill=(78, 224, 248, 175), outline=_CHIBI_OUTLINE, width=max(1, ow - 1))
        draw.line((vx0 + 1.6 * s, eye_y - 1.1 * s, vx0 + 4.4 * s, eye_y - 1.1 * s), fill=(255, 255, 255, 210), width=max(1, int(1.2 * s)))

    top_y = head_top

    # Deterministic hair / head styles (4 silhouettes) or Medieval Guard helmet cap
    if era == "Medieval & Renaissance" and job == "Guard" and rank != 1:
        draw.pieslice((cx - head_rx * 1.04, head_cy - head_ry * 1.12, cx + head_rx * 1.04, head_cy + head_ry * 0.65), 185, 355, fill=(168, 178, 190), outline=_CHIBI_OUTLINE, width=ow)
        draw.rectangle((cx + eye_shift - 1.1 * s, head_cy - 2.5 * s, cx + eye_shift + 1.1 * s, head_cy + 1.8 * s), fill=(152, 162, 174), outline=_CHIBI_OUTLINE, width=1)
        top_y = head_cy - head_ry * 1.12
    elif h_style == 0:
        # Short crop cap
        draw.pieslice((cx - head_rx * 1.02, head_cy - head_ry * 1.08, cx + head_rx * 1.02, head_cy + head_ry * 0.55), 188, 352, fill=h_col, outline=_CHIBI_OUTLINE, width=ow)
        top_y = head_cy - head_ry * 1.08
    elif h_style == 1:
        # Spiky tuft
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
        # Smooth cap + top bun (or side ponytail already drawn behind head)
        draw.pieslice((cx - head_rx * 1.02, head_cy - head_ry * 1.05, cx + head_rx * 1.02, head_cy + head_ry * 0.48), 190, 350, fill=h_col, outline=_CHIBI_OUTLINE, width=ow)
        if cid % 2 == 0:
            br = 3.7 * s
            draw.ellipse((cx - br, head_top - br * 1.45, cx + br, head_top + br * 0.55), fill=h_col, outline=_CHIBI_OUTLINE, width=ow)
            top_y = head_top - br * 1.45
        else:
            top_y = head_cy - head_ry * 1.05
    else:
        # Headband / bald with subtle dome highlight & trailing headband knot
        draw.arc((cx - head_rx * 0.52, head_top + 1.5 * s, cx + head_rx * 0.25, head_top + 5.2 * s), 200, 315, fill=(255, 255, 255, 110), width=max(1, int(1.4 * s)))
        by_h = head_cy - 3.3 * s
        draw.line((cx - head_rx * 0.94, by_h, cx + head_rx * 0.94, by_h), fill=_CHIBI_OUTLINE, width=max(3, int(round(3.4 * s))))
        draw.line((cx - head_rx * 0.90, by_h, cx + head_rx * 0.90, by_h), fill=w["band_color"], width=max(2, int(round(2.0 * s))))
        # Tiny trailing headband tail
        draw.line((cx - f * head_rx * 0.92, by_h, cx - f * (head_rx + 3.6 * s), by_h + 2.8 * s), fill=w["band_color"], width=max(2, int(round(1.8 * s))))

    # 8. #1 Ranked Leader: Golden/feathered Tribal Chief Headdress (Stone Age) or 3-point gold crown!
    if rank == 1:
        if era == "Stone Age":
            band_y = head_top + 2.4 * s
            # 5 fanned vibrant feathers arching proudly behind/above the gold band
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
            draw.rounded_rectangle(
                (cx - head_rx * 0.96, band_y - 2.0 * s, cx + head_rx * 0.96, band_y + 2.2 * s),
                radius=max(1, int(1.5 * s)), fill=GOLD_HIGHLIGHT, outline=_CHIBI_OUTLINE, width=ow,
            )
            top_y = min(top_y, band_y - 11.2 * s)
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

    # 9. Front hand + held era/job prop (drawn over torso edge so prop reads unmistakably!)
    fhx = cx + f * (torso_hw + 0.5 * s)
    fhy = body_top + torso_h * 0.56 + sin_p * 1.4 * s
    _draw_chibi_prop(draw, fhx, fhy, facing, s, ow, era, job, t_s, cid)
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

    return top_y


def _draw_micro_speech_bubble(
    draw: ImageDraw.ImageDraw,
    sx: float,
    head_top_y: float,
    icon: str,
    pop_scale: float,
    zoom: float,
    placed_boxes: list[tuple[float, float, float, float]],
) -> bool:
    """Draws a crisp 1-second comic micro speech bubble with procedural vector icon (no emojis)."""
    sc = max(0.75, min(1.35, zoom * 0.82)) * pop_scale
    bw = 38.0 * sc
    bh = 30.0 * sc
    tail_h = 7.0 * sc
    if bw < 16.0 or bh < 14.0:
        return False

    # Try straight above head first, then slight up-right / up-left offset if colliding with own name tag.
    chosen = None
    for ox, oy in ((0.0, -4.0), (28.0 * sc, -8.0), (-28.0 * sc, -8.0), (0.0, -38.0)):
        bx0 = _clamp(sx + ox - bw * 0.5, 26.0, OUT_W - 26.0 - bw)
        by1 = head_top_y + oy - tail_h
        by0 = by1 - bh
        bx1 = bx0 + bw
        if by0 < 354.0 or by1 + tail_h > 1235.0:
            continue
        if any(not (bx1 + 6.0 < rx0 or bx0 - 6.0 > rx1 or by1 + tail_h + 4.0 < ry0 or by0 - 4.0 > ry1) for rx0, ry0, rx1, ry1 in placed_boxes):
            continue
        chosen = (bx0, by0, bx1, by1, _clamp(sx, bx0 + 8.0, bx1 - 8.0))
        break
    if chosen is None:
        return False

    bx0, by0, bx1, by1, tx = chosen
    placed_boxes.append((bx0, by0, bx1, by1 + tail_h))
    ow = 2
    rad = max(5, int(round(9.0 * sc)))
    # Rounded comic bubble + small pointer tail
    draw.rounded_rectangle((bx0, by0, bx1, by1), radius=rad, fill=(255, 255, 255, 248), outline=_CHIBI_OUTLINE, width=ow)
    draw.polygon(
        [(tx - 4.5 * sc, by1 - 1.5), (tx + 4.5 * sc, by1 - 1.5), (tx, by1 + tail_h)],
        fill=(255, 255, 255, 248), outline=_CHIBI_OUTLINE, width=ow,
    )
    # Cover internal seam line where tail meets bubble bottom
    draw.line((tx - 3.2 * sc, by1 - 1.0, tx + 3.2 * sc, by1 - 1.0), fill=(255, 255, 255, 255), width=3)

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
        # Tiny golden build spark dot
        draw.ellipse((icx - r * 0.82, icy - r * 0.62, icx - r * 0.42, icy - r * 0.22), fill=GOLD_HIGHLIGHT)
    else:  # crown / star
        draw.polygon(
            [(icx - r * 0.82, icy + r * 0.56), (icx - r * 0.86, icy - r * 0.48), (icx - r * 0.30, icy + r * 0.04),
             (icx, icy - r * 0.78), (icx + r * 0.30, icy + r * 0.04), (icx + r * 0.86, icy - r * 0.48), (icx + r * 0.82, icy + r * 0.56)],
            fill=GOLD_HIGHLIGHT, outline=_CHIBI_OUTLINE, width=1,
        )
        draw.ellipse((icx - r * 0.16, icy + r * 0.12, icx + r * 0.16, icy + r * 0.42), fill=(224, 52, 56))
    return True


def render_episode(state: dict[str, Any], plan: dict[str, Any], voice_mp3: Path, out_mp4: Path) -> Path:
    t0 = time.time()
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise RuntimeError("ffmpeg not found on PATH.")

    script = str(plan.get("script") or "").strip()
    if not script:
        raise ValueError("episode_plan.json is missing `script`.")

    era = str(plan.get("era") or "Stone Age")
    pal = ERA_PALETTES.get(era) or ERA_PALETTES["Stone Age"]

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
    districts = list(state.get("districts") or [])
    monuments = list(state.get("monuments") or [])
    new_ids = set(int(x) for x in (plan.get("new_citizen_ids") or []))
    up_ids = set(int(x) for x in (plan.get("upgraded_citizen_ids") or []))
    up_levels = dict(plan.get("upgraded_levels") or {})
    spot_ids = set(int(x) for x in (plan.get("spotlight_citizen_ids") or []))
    top3_ids = {int(t["id"]): int(t["rank"]) for t in (plan.get("top3") or []) if isinstance(t, dict)}
    gw = plan.get("great_work")
    gw_id = int(gw["citizen_id"]) if isinstance(gw, dict) and gw.get("citizen_id") else -1
    has_disaster = bool(plan.get("disaster"))
    disaster_name = str((plan.get("disaster") or {}).get("name") or "")

    # Pre-render reusable sprites for animated newly spawned / upgraded buildings.
    dynamic_ids = new_ids | up_ids
    sprite_cache: dict[tuple[int, str], Image.Image] = {}
    for lvl in (1, 2, 3, 4):
        sprite_cache[(lvl, "active")] = _make_building_sprite(lvl, "active", pal, era)
    sprite_cache[(1, "ruined")] = _make_building_sprite(1, "ruined", pal, era)

    beat_starts = {str(w.get("beat")): float(w["t_start"]) for w in waypoints}
    t_spawn_beat = beat_starts.get("spawn", total_dur * 0.16)
    t_up_beat = beat_starts.get("upgrade", total_dur * 0.33)
    spawn_focus_id = next((int(w.get("focus_id", -1)) for w in waypoints if w.get("beat") == "spawn"), -1)
    up_focus_id = next((int(w.get("focus_id", -1)) for w in waypoints if w.get("beat") == "upgrade"), -1)

    dynamic_buildings: list[dict[str, Any]] = []
    for c in sorted(citizens, key=lambda item: float(item["y"])):
        cid = int(c["id"])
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
            "x": float(c["x"]),
            "y": float(c["y"]),
            "status": str(c.get("status") or "active"),
            "from_lvl": from_lvl,
            "to_lvl": cur_lvl,
            "is_new": is_new,
            "is_up": is_up,
            "spawn_t": spawn_t,
            "up_t": up_t,
        })

    print(f"[RENDER] Baking 2400x2400 era-accurate world ({era})...")
    t_bake = time.time()
    world = bake_world_canvas(state, dynamic_citizen_ids=dynamic_ids)
    vignette = _build_vignette_overlay()
    print(f"[RENDER] World baked in {time.time() - t_bake:.2f}s. Streaming {total_frames} frames ({total_dur:.2f}s @ {FPS}fps)...")

    fonts = {
        "hud_title": _load_font(30),
        "hud_sub": _load_font(22),
        "hud_bar": _load_font(19),
        "watermark": _load_font(20),
        "banner": _load_font(25),
        "mon_label": _load_font(17),
        "tag": _load_font(18),
        "pop": _load_font(22),
        # 3-frame pop-in caption font steps: 0.92 -> 0.96 -> 1.00
        "cap_norm_steps": (_load_font(57), _load_font(60), _load_font(62)),
        "cap_hi_steps": (_load_font(63), _load_font(66), _load_font(68)),
    }

    walkers: list[dict[str, Any]] = []
    for c in citizens[:120]:
        if c.get("status") == "ruined":
            continue
        cid = int(c["id"])
        crng = random.Random(cid * 7919 + 13)
        hx, hy = float(c["x"]), float(c["y"]) + 16.0
        if districts and cid % 3 == 0:
            dist = districts[cid % len(districts)]
            tx, ty = float(dist["x"]) + ((cid * 29) % 70 - 35), float(dist["y"]) + ((cid * 17) % 44 - 22)
        else:
            ang = (cid * 1.17) % (2.0 * math.pi)
            tx, ty = PLAZA_X + 108.0 * math.cos(ang), PLAZA_Y + 108.0 * math.sin(ang)
        job = str(c.get("job") or "Forager")
        rank = top3_ids.get(cid, 0)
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
            "speed": 0.14 + (cid % 5) * 0.024,
            "phase": (cid * 0.73) % (2.0 * math.pi),
            "hero": int(c.get("hero_badges", 0)) > 0,
            "rank": rank,
            "streak": streak,
            "building_level": b_lvl,
            "gold": int(c.get("gold", 0)),
            "is_veteran": is_veteran,
            "cape_color": cape_col,
            "is_new": cid in new_ids,
            "is_up": cid in up_ids,
        })

    # Rotating windmills ONLY in Medieval & Renaissance / later eras (never Stone/Bronze Age!).
    windmills = [
        (float(d["x"]) + 49.0, float(d["y"]) - 50.0)
        for d in districts
        if era not in ("Stone Age", "Bronze & Iron Age")
        and any(k in str(d.get("tag") or "").upper() for k in ("FARM", "MILL", "HUNT"))
    ]
    water_pools = [(float(m["x"]), float(m["y"])) for m in monuments if str(m.get("kind")) == "fountain"]

    # Torches & braziers with pulsing radial glow.
    torch_spots = [
        (PLAZA_X - 112.0, PLAZA_Y - 112.0, 26.0),
        (PLAZA_X + 112.0, PLAZA_Y - 112.0, 26.0),
        (PLAZA_X - 112.0, PLAZA_Y + 112.0, 26.0),
        (PLAZA_X + 112.0, PLAZA_Y + 112.0, 26.0),
    ]
    if era == "Stone Age":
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
            cam_x, cam_y, zoom, wp = _sample_camera(t_s, waypoints)
            active_focus_id = int(wp.get("focus_id", -1))

            if has_disaster and t_s < 4.4:
                amp = 9.0 * (1.0 - t_s / 4.4)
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

            # 1. Subtle horizontal animated shimmer/ripple lines on the river.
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

            # 2. Pulsing radial glow on central campfire / beacon & plaza torches.
            if x0 - 110 <= PLAZA_X <= x1 + 110 and y0 - 110 <= PLAZA_Y <= y1 + 110:
                px, py = to_screen(PLAZA_X, PLAZA_Y)
                flk = 1.0 + 0.16 * math.sin(t_s * 11.5) + 0.06 * math.sin(t_s * 23.0)
                g_rgb = (92, 238, 255) if era == "Space Age" else (255, 152, 42)
                _draw_radial_glow(draw, px, py, 64.0 * zoom * flk, g_rgb, 118)
                if era == "Stone Age":
                    # Flickering campfire flames
                    fh = 22.0 * zoom * flk
                    fw = 12.0 * zoom
                    draw.polygon([(px - fw, py + 4 * zoom), (px, py - fh), (px + fw, py + 4 * zoom)], fill=(255, 124, 28, 235))
                    draw.polygon([(px - fw * 0.55, py + 3 * zoom), (px + 2 * math.sin(t_s * 18.0), py - fh * 0.7), (px + fw * 0.55, py + 3 * zoom)], fill=(255, 234, 118, 245))
                else:
                    r_in = 12.0 * zoom * flk
                    draw.ellipse((px - r_in, py - r_in, px + r_in, py + r_in), fill=(224, 252, 255, 238) if era == "Space Age" else (255, 234, 124, 238))

            for tidx, (tx_w, ty_w, tr_base) in enumerate(torch_spots):
                if x0 - 60 <= tx_w <= x1 + 60 and y0 - 60 <= ty_w <= y1 + 60:
                    sx, sy = to_screen(tx_w, ty_w)
                    flk = 1.0 + 0.15 * math.sin(t_s * 10.2 + tidx * 1.9)
                    _draw_radial_glow(draw, sx, sy, tr_base * zoom * flk, (92, 238, 255) if era == "Space Age" else (255, 168, 52), 95)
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

            # 4. Dynamic newly spawned & upgraded buildings with elastic 0.2 -> 1.15 -> 1.0 (0.4s) pop-in!
            for db in dynamic_buildings:
                bx, by = db["x"], db["y"]
                if not (x0 - 160 <= bx <= x1 + 160 and y0 - 180 <= by <= y1 + 160):
                    continue
                sx, sy = to_screen(bx, by)
                draw_lvl = db["to_lvl"]
                b_scale = 1.0
                burst_u = -1.0  # 0..1 while expanding blueprint ring + 8 sparkles fire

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

                # Subtle continuous blueprint pulse ring on focused spawn/upgrade beat.
                if burst_u >= 0.0:
                    ring_rx = (28.0 + burst_u * 66.0) * zoom
                    ring_ry = ring_rx * 0.58
                    ra = int(245 * (1.0 - burst_u))
                    draw.ellipse((sx - ring_rx, sy - ring_ry, sx + ring_rx, sy + ring_ry), outline=(*GOLD_HIGHLIGHT, ra), width=max(3, int(4.5 * zoom)))
                    inner_rx = ring_rx * 0.68
                    inner_ry = ring_ry * 0.68
                    draw.ellipse((sx - inner_rx, sy - inner_ry, sx + inner_rx, sy + inner_ry), outline=(255, 248, 198, int(ra * 0.7)), width=max(2, int(2.5 * zoom)))

                # Paste pre-rendered building sprite scaled around ground anchor (SPRITE_AX, SPRITE_AY).
                sp_key = (1, "ruined") if db["status"] == "ruined" else (draw_lvl, "active")
                sp = sprite_cache[sp_key]
                eff_scale = zoom * b_scale
                sw = max(8, int(round(SPRITE_W * eff_scale)))
                sh = max(8, int(round(SPRITE_H * eff_scale)))
                scaled_sp = sp.resize((sw, sh), Image.Resampling.BILINEAR)
                paste_x = int(round(sx - SPRITE_AX * eff_scale))
                paste_y = int(round(sy - SPRITE_AY * eff_scale))
                frame.paste(scaled_sp, (paste_x, paste_y), scaled_sp)

                # 8 tiny golden sparkle burst particles radiating outward during pop-in!
                if 0.0 <= burst_u <= 0.95:
                    pa = int(250 * (1.0 - burst_u))
                    for k, ang in enumerate(burst_angles):
                        dist_p = (18.0 + burst_u * (68.0 + (k % 2) * 18.0)) * zoom
                        px_p = sx + math.cos(ang) * dist_p
                        py_p = sy - 26.0 * zoom + math.sin(ang) * dist_p * 0.62 - burst_u * 38.0 * zoom
                        pr = max(2.5, (6.0 * (1.0 - burst_u * 0.7)) * zoom)
                        pcol = GOLD_HIGHLIGHT if k % 2 == 0 else (255, 250, 214)
                        draw.ellipse((px_p - pr, py_p - pr, px_p + pr, py_p + pr), fill=(*pcol, pa))

                # Compact LVL badge pop over upgraded buildings once upgraded.
                if db["is_up"] and t_s >= db["up_t"] + 0.12 and zoom > 1.35:
                    bob = math.sin(t_s * 4.2 + db["id"]) * 4.0
                    by_l = sy - (58 + draw_lvl * 18) * zoom + bob
                    draw.text((sx, by_l), f"LVL {draw_lvl} ▲", fill=GOLD_HIGHLIGHT, font=fonts["pop"], anchor="mm", stroke_width=4, stroke_fill=(18, 14, 10))

            # 5. Chunky Chibi walking citizens (RimWorld-meets-WorldBox), Y-sorted for crisp depth!
            visible_walkers: list[tuple[float, dict[str, Any], float, float, int]] = []
            for w in walkers:
                arg = t_s * w["speed"] * math.pi + w["phase"]
                u = 0.5 - 0.5 * math.cos(arg)
                wx = w["hx"] + (w["tx"] - w["hx"]) * u
                wy = w["hy"] + (w["ty"] - w["hy"]) * u
                if not (x0 - 55 <= wx <= x1 + 55 and y0 - 55 <= wy <= y1 + 55):
                    continue
                du_dt = math.sin(arg)
                dx = (w["tx"] - w["hx"]) * du_dt
                facing = 1 if dx >= 0.0 else -1
                visible_walkers.append((wy, w, wx, wy, facing))
            visible_walkers.sort(key=lambda item: item[0])

            tag_candidates: list[tuple[float, float, float, str, bool, int]] = []
            bubble_candidates: list[tuple[float, float, float, str, float, float]] = []
            in_spawn_glint = (t_spawn_beat - 0.35) <= t_s <= (t_spawn_beat + 4.4)
            active_beat = str(wp.get("beat") or "")

            for _, w, wx, wy, facing in visible_walkers:
                sx, sy = to_screen(wx, wy)
                cid = w["id"]
                is_spot = (cid == active_focus_id) or (w["rank"] == 1) or (cid == gw_id)
                show_glint = w["is_new"] and in_spawn_glint
                top_y = _draw_chibi_citizen(
                    draw, sx, sy, zoom, w, era, fidx, t_s, facing,
                    is_spotlighted=is_spot,
                    show_new_glint=show_glint,
                )

                if 365 < sy < 1235 and 55 < sx < OUT_W - 55:
                    dist_center = math.hypot(sx - OUT_W * 0.5, sy - OUT_H * 0.44)
                    is_vip = (cid == active_focus_id) or (cid in spot_ids) or (w["rank"] > 0) or w["hero"]
                    if is_vip or (zoom >= 1.35 and dist_center < 420):
                        prio = -1000.0 if cid == active_focus_id else (dist_center - (260.0 if is_vip else 0.0))
                        lbl = f"#{cid} {w['name']} • Gen {w['gen']}"
                        tag_candidates.append((prio, sx, top_y - 6.0, lbl, is_vip, cid))

                    # Deterministic staggered 1-second (30-frame) comic micro speech bubbles.
                    cycle_len = 135  # 4.5s per citizen slot, staggered cleanly
                    slot_frame = (fidx + cid * 37) % cycle_len
                    if slot_frame < 30 and 410 < top_y < 1205:
                        if slot_frame < 4:
                            b_pop = pop_in_scale(slot_frame / 4.0 * 0.40, 0.40)
                        elif slot_frame >= 27:
                            b_pop = max(0.35, (30 - slot_frame) / 3.0)
                        else:
                            b_pop = 1.0
                        if active_beat == "great_work" and (cid == gw_id or w["rank"] == 1):
                            b_icon = "flame"
                        elif w["rank"] == 1 or w["hero"]:
                            b_icon = "crown" if (fidx // 90) % 2 == 0 else "flame"
                        elif w["is_up"] or w["gold"] >= 30:
                            b_icon = "coin" if (active_beat == "upgrade" or cid % 2 == 0) else "hammer"
                        elif w["job"] == "Builder":
                            b_icon = "hammer"
                        elif w["job"] == "Scholar" or cid == gw_id:
                            b_icon = "flame"
                        else:
                            b_icon = ("coin", "hammer", "flame", "crown")[cid % 4]
                        b_prio = dist_center - (220.0 if is_vip else 0.0)
                        bubble_candidates.append((b_prio, sx, top_y, b_icon, b_pop, zoom))

            # 6. Unified dynamic screen-space labels (textbbox + 14px padding) with STRICT collision avoidance!
            #    Priority order: (a) currently spotlighted citizen, (b) monuments & districts, (c) other citizen tags.
            placed_boxes: list[tuple[float, float, float, float]] = []

            for prio, sx, sy_top, lbl, is_vip, cid in tag_candidates:
                if cid == active_focus_id:
                    _draw_pill_label(
                        draw, sx, sy_top, lbl, fonts["tag"],
                        fill_bg=(16, 20, 28, 222), border_col=(*GOLD_HIGHLIGHT, 245),
                        text_col=(255, 248, 220), placed_boxes=placed_boxes, pad_x=14.0, pad_y=6.0,
                    )

            for m in monuments:
                mx, my = float(m["x"]), float(m["y"])
                if x0 - 40 <= mx <= x1 + 40 and y0 - 40 <= my <= y1 + 40:
                    sx, sy = to_screen(mx, my + 48.0)
                    if 360 < sy < 1235:
                        _draw_pill_label(
                            draw, sx, sy + 28.0, str(m.get("name") or "").upper(), fonts["mon_label"],
                            fill_bg=(26, 20, 14, 218), border_col=(*pal["accent"], 235),
                            text_col=(255, 238, 178), placed_boxes=placed_boxes, pad_x=14.0, pad_y=5.0,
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

            tag_candidates.sort(key=lambda item: item[0])
            drawn_citizens = 1 if active_focus_id >= 0 and placed_boxes else 0
            for _, sx, sy_top, lbl, is_vip, cid in tag_candidates:
                if cid == active_focus_id or drawn_citizens >= 6:
                    continue
                ok = _draw_pill_label(
                    draw, sx, sy_top, lbl, fonts["tag"],
                    fill_bg=(14, 18, 24, 202),
                    border_col=(*GOLD_HIGHLIGHT, 235) if is_vip else (225, 232, 240, 165),
                    text_col=(255, 248, 224) if is_vip else (240, 244, 248),
                    placed_boxes=placed_boxes, pad_x=14.0, pad_y=5.0,
                )
                if ok:
                    drawn_citizens += 1

            # 6b. Comic micro speech bubbles (max 2 visible at once; never overlap labels or monuments).
            bubble_candidates.sort(key=lambda item: item[0])
            bubbles_drawn = 0
            for _, bsx, btop_y, b_icon, b_pop, bzoom in bubble_candidates:
                if bubbles_drawn >= 2:
                    break
                if _draw_micro_speech_bubble(draw, bsx, btop_y, b_icon, b_pop, bzoom, placed_boxes):
                    bubbles_drawn += 1

            # 7. Disaster weather overlay (opening 6s on every 7th day).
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

            # 8. Warm vignette + HUD + top-right watermark + event toast + phrase-aware captions.
            frame.paste(vignette, (0, 0), vignette)
            draw_ui = ImageDraw.Draw(frame, "RGBA")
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
