#!/usr/bin/env python3
"""Milo, the Timekeeper — Bounded Narration & Memory Agent for Comment Civilization.

Internally coordinates personality-driven narration, persistent historical callbacks, and
per-beat facial expression cues (`idle`, `talking`, `smug`, `shocked`) for the on-screen
Milo portrait medallion — while NEVER exposing internal AI mechanics to viewers.

Safety & determinism guarantees:
- Fail-closed: Python's allowlist & `min_era` gate (`analyze_requests.py`) and `sim_engine.py`
  remain the sole source of truth for world state, population, gold, and built items.
- Untrusted raw comment text is NEVER forwarded into the narration prompt; only sanitized,
  already-validated summary facts and bounded `agent_memory` records are passed.
- Output guardrail rejects any response that leaks internal AI/bot terminology, exceeds the
  Shorts word budget, injects URLs/raw `@` handles, fails safety checks, or drops key facts.
- Zero-crash fallback: missing API key, network errors, timeouts, or HTTP 5xx seamlessly fall
  back to the deterministic 4-beat template script with redacted warning logs.
"""
from __future__ import annotations

import json
import os
import re
from typing import Any

try:
    import requests
except Exception:  # pragma: no cover
    requests = None  # type: ignore[assignment]

NARRATOR_NAME = "Milo"
NARRATOR_TITLE = "The Timekeeper"

MASCOT_ERA_KEYS: tuple[str, ...] = (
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

ERA_KEEPER_TITLES: tuple[str, ...] = (
    "Cave Keeper",
    "Bronze Keeper",
    "Classical Keeper",
    "Royal Keeper",
    "Guild Keeper",
    "Steam Keeper",
    "City Keeper",
    "Grid Keeper",
    "Solar Keeper",
    "Star Keeper",
)

VALID_MOODS: tuple[str, ...] = ("idle", "talking", "smug", "shocked")

DEFAULT_GEMINI_MODEL = "gemini-3.5-flash-lite"
GEMINI_API_BASE = "https://generativelanguage.googleapis.com/v1beta/models"
GEMINI_TIMEOUT_S = 20

MAX_RECENT_DAYS = 10
MAX_REPEAT_DENIALS = 30
MAX_MEMORABLE_MOMENTS = 8
MIN_SCRIPT_WORDS = 42
MAX_SCRIPT_WORDS = 98

_SAFE_MODEL_RE = re.compile(r"^[A-Za-z0-9._-]{2,64}$")
_TOKEN_REDACT_RE = re.compile(
    r"(AIza[0-9A-Za-z_\-]{12,}|ya29\.[0-9A-Za-z_\-]+|EAA[0-9A-Za-z]{16,}|gh[pousr]_[0-9A-Za-z]{12,}|[?&]key=[^&\s]+)"
)
_AI_LEAK_RE = re.compile(
    r"\b("
    r"a\.?\s*i\.?|artificial\s+intelligence|l\.?l\.?m\.?|language\s+model|"
    r"gemini|chatgpt|openai|claude|neural\s+network|machine\s+learning|"
    r"chatbot|robot\s+host|ai\s+agent|system\s+prompt|algorithm"
    r")\b",
    re.IGNORECASE,
)
_URL_OR_HANDLE_RE = re.compile(r"(https?://|www\.|@[A-Za-z0-9_])", re.IGNORECASE)
_BAD_CHARS_RE = re.compile(r"[<>{}\[\]`*_~\\|]")
_WS_RE = re.compile(r"\s+")
_UNSAFE_WORD_RE = re.compile(
    r"\b(fuck|shit|bitch|asshole|cunt|nigger|faggot|retard|rape|suicide|kill\s+yourself|porn|nude|nsfw|nazi|hitler)\b",
    re.IGNORECASE,
)


def _redact(text: Any) -> str:
    return _TOKEN_REDACT_RE.sub("[REDACTED]", str(text or ""))[:260]


def era_key_for_index(era_index: int) -> str:
    idx = max(0, min(len(MASCOT_ERA_KEYS) - 1, int(era_index)))
    return MASCOT_ERA_KEYS[idx]


def keeper_title_for_index(era_index: int) -> str:
    idx = max(0, min(len(ERA_KEEPER_TITLES) - 1, int(era_index)))
    return ERA_KEEPER_TITLES[idx]


def ensure_agent_memory(state: dict[str, Any]) -> dict[str, Any]:
    """Initializes/normalizes bounded `state['agent_memory']` in place and returns it."""
    mem = state.get("agent_memory")
    if not isinstance(mem, dict):
        mem = {}
        state["agent_memory"] = mem
    mem.setdefault("narrator_name", NARRATOR_NAME)
    mem.setdefault("narrator_title", NARRATOR_TITLE)
    if not isinstance(mem.get("recent_days"), list):
        mem["recent_days"] = []
    if not isinstance(mem.get("repeat_denials"), dict):
        mem["repeat_denials"] = {}
    if not isinstance(mem.get("memorable_moments"), list):
        mem["memorable_moments"] = []
    mem.setdefault("last_engine", "deterministic_template")
    return mem


def _clean_short(text: Any, max_len: int = 80) -> str:
    s = _BAD_CHARS_RE.sub("", str(text or ""))
    s = s.replace("@", "")
    s = _WS_RE.sub(" ", s).strip()
    return s[:max_len]


def _sanitize_spoken_beat(text: Any, max_len: int = 240) -> str:
    s = str(text or "").strip()
    s = _BAD_CHARS_RE.sub("", s)
    s = s.replace('"', "").replace("\n", " ").replace("\r", " ")
    # Keep TTS natural: spell OG as "O G" (render_video merges it back to "OG" for captions).
    s = re.sub(r"\bOG\b", "O G", s)
    s = _WS_RE.sub(" ", s).strip()
    return s[:max_len]


def default_beat_moods(
    *,
    is_empty_launch: bool = False,
    has_crisis: bool = False,
    has_rejection: bool = False,
    has_battle: bool = False,
) -> dict[str, str]:
    """Determines Milo's expressive portrait mood per narrative beat."""
    if is_empty_launch:
        return {
            "hook": "shocked",
            "citizens": "talking",
            "landmark": "smug",
            "cta": "talking",
        }
    return {
        "hook": "shocked" if (has_crisis or has_battle) else "talking",
        "citizens": "talking",
        "landmark": "smug" if has_rejection else "talking",
        "cta": "talking",
    }


def build_mood_cues(
    beats: dict[str, str],
    beat_moods: dict[str, str],
    *,
    rejection_tail: str = "",
) -> list[dict[str, Any]]:
    """Builds normalized `[t_norm, t_end_norm, mood]` spans proportional to spoken beat weights."""
    order = ("hook", "citizens", "landmark", "cta")
    segments: list[tuple[str, int]] = []
    rej_clean = str(rejection_tail or "").strip()

    for key in order:
        txt = str(beats.get(key) or "").strip()
        if not txt:
            continue
        mood = str(beat_moods.get(key) or "talking").lower()
        if mood not in VALID_MOODS:
            mood = "talking"
        if key == "landmark" and rej_clean and rej_clean in txt and len(txt) > len(rej_clean) + 8:
            # Keep normal build line excited/talking, then flip to smug right on the denial quip!
            prefix = txt[: txt.rfind(rej_clean)].strip()
            if prefix:
                segments.append(("talking", max(4, len(prefix))))
            segments.append(("smug", max(4, len(rej_clean))))
        else:
            segments.append((mood, max(4, len(txt))))

    if not segments:
        return [{"t_norm": 0.0, "t_end_norm": 1.0, "mood": "talking"}]

    total_w = float(sum(w for _, w in segments))
    cues: list[dict[str, Any]] = []
    acc = 0.0
    for idx, (mood, wt) in enumerate(segments):
        t0 = round(acc / total_w, 4)
        acc += wt
        t1 = 1.0 if idx == len(segments) - 1 else round(acc / total_w, 4)
        if cues and cues[-1]["mood"] == mood:
            cues[-1]["t_end_norm"] = t1
        else:
            cues.append({"t_norm": t0, "t_end_norm": t1, "mood": mood})
    return cues


def _extract_json_object(raw_text: str) -> dict[str, Any]:
    s = str(raw_text or "").strip()
    if s.startswith("```"):
        s = re.sub(r"^```[a-zA-Z]*\s*", "", s)
        s = re.sub(r"\s*```$", "", s).strip()
    start = s.find("{")
    end = s.rfind("}")
    if start < 0 or end <= start:
        raise ValueError("No JSON object found in Timekeeper response")
    obj = json.loads(s[start : end + 1])
    if not isinstance(obj, dict):
        raise ValueError("Timekeeper response JSON is not an object")
    return obj


def _validate_rewritten_beats(
    payload: dict[str, Any],
    fallback_beats: dict[str, str],
    fallback_moods: dict[str, str],
    *,
    required_names: list[str],
    denied_today: dict[str, Any] | None = None,
) -> tuple[dict[str, str], dict[str, str]] | None:
    """Fail-closed validator ensuring Gemini narration stays punchy, safe, and in-character."""
    keys = ("hook", "citizens", "landmark", "cta")
    out_beats: dict[str, str] = {}
    for k in keys:
        raw_val = payload.get(k)
        if not isinstance(raw_val, str) or not raw_val.strip():
            return None
        if _URL_OR_HANDLE_RE.search(raw_val):
            return None
        cleaned = _sanitize_spoken_beat(raw_val)
        if not cleaned or len(cleaned.split()) < 4:
            return None
        if _AI_LEAK_RE.search(cleaned) or _UNSAFE_WORD_RE.search(cleaned):
            return None
        # Block non-ASCII emojis/symbols that can trip TTS or font rendering.
        if any(ord(ch) > 127 and ch not in "—–‘’“”…" for ch in cleaned):
            return None
        out_beats[k] = cleaned

    full_script = " ".join(out_beats[k] for k in keys)
    wc = len(full_script.split())
    if wc < MIN_SCRIPT_WORDS or wc > MAX_SCRIPT_WORDS:
        return None

    lower_full = full_script.lower()
    for req_name in required_names:
        rn = _clean_short(req_name, 32).lower()
        if len(rn) >= 2 and rn not in lower_full:
            return None

    # Guardrail: if today's featured rejection was a rule-breaking/impossible wish, never let
    # Milo falsely announce that the denied viewer was granted a crown, ruler title, or Citizen #1.
    if isinstance(denied_today, dict) and str(denied_today.get("status") or "") == "rejected_impossible":
        raw_by = _clean_short(denied_today.get("by"), 32).lower()
        name_tokens: list[str] = []
        if len(raw_by) >= 2:
            name_tokens.append(raw_by)
        stripped_by = re.sub(r"\d+", "", raw_by).strip()
        if len(stripped_by) >= 2 and stripped_by not in name_tokens:
            name_tokens.append(stripped_by)
        _neg_prefix_re = re.compile(
            r"\b(?:not|never|no|won't|will\s+not|can't|cannot|didn't|did\s+not|refused\s+to|denied)\s*$",
            re.IGNORECASE,
        )
        for ntok in name_tokens:
            esc = re.escape(ntok)
            grant_re = re.compile(
                rf"\b(?:crowned|crowns|anointed|elected|appointed|promoted|declared|named)\s+{esc}\s+"
                rf"(?:as\s+)?(?:the\s+|our\s+|new\s+)?(?:king|queen|emperor|empress|monarch|ruler|leader|president|chief|god|admin|owner)\b|"
                rf"\b(?:made|makes|set|sets|assigned|assigns)\s+{esc}\s+"
                rf"(?:as\s+|the\s+|our\s+|new\s+)?(?:king|queen|emperor|empress|monarch|ruler|leader|president|admin|owner|god|citizen\s*(?:number\s*|no\.?\s*|#)?(?:1|one)|first\s+citizen)\b|"
                rf"\b{esc}\s+(?:is|becomes|became)\s+(?:now\s+|officially\s+)?(?:the\s+|our\s+|new\s+)?(?:king|queen|emperor|empress|monarch|ruler|president|admin|owner|god|citizen\s*(?:number\s*|no\.?\s*|#)?(?:1|one)|first\s+citizen)\b|"
                rf"\b(?:gave|gives|granted|grants|handed|hands)\s+{esc}\s+"
                rf"(?:the\s+|a\s+|an\s+)?(?:crown|throne|citizen\s*(?:number\s*|no\.?\s*|#)?(?:1|one)|infinite\s+gold|free\s+gold|admin\s+powers?)\b",
                re.IGNORECASE,
            )
            for gm in grant_re.finditer(lower_full):
                prefix = lower_full[max(0, gm.start() - 28) : gm.start()]
                if not _neg_prefix_re.search(prefix):
                    return None

    out_moods = dict(fallback_moods)
    raw_moods = payload.get("moods")
    if isinstance(raw_moods, dict):
        for k in keys:
            mv = str(raw_moods.get(k) or "").strip().lower()
            if mv in VALID_MOODS:
                out_moods[k] = mv

    # Double-check fallback beats weren't replaced with raw empty strings.
    if not all(out_beats[k] for k in keys):
        return None
    _ = fallback_beats
    return out_beats, out_moods


def craft_narration_and_moods(
    *,
    state: dict[str, Any],
    day: int,
    season: int,
    season_name: str,
    era: str,
    era_index: int,
    year_label: str,
    pop: int,
    is_empty_launch: bool,
    fallback_beats: dict[str, str],
    new_custom_resources: list[dict[str, Any]],
    featured_rejection: dict[str, Any] | None,
    disaster: dict[str, Any] | None,
    epidemic_name: str = "",
    battle: dict[str, Any] | None = None,
    has_warning: bool = False,
    enable_gemini: bool = False,
    gemini_api_key: str | None = None,
    gemini_model: str | None = None,
    extra_required_names: list[str] | None = None,
    episode_angle: str = "",
    newcomer_count: int = 0,
) -> dict[str, Any]:
    """Returns `{beats, script, beat_moods, mood_cues, engine, narrator_meta}`."""
    mem = ensure_agent_memory(state)
    rej_status = str((featured_rejection or {}).get("status") or "")
    has_rejection = rej_status in ("rejected_era", "rejected_impossible")
    rej_line = str((featured_rejection or {}).get("spoken_line") or "").strip() if has_rejection else ""
    has_crisis = bool(disaster or epidemic_name or has_warning)

    beat_moods = default_beat_moods(
        is_empty_launch=is_empty_launch,
        has_crisis=has_crisis,
        has_rejection=has_rejection,
        has_battle=bool(battle),
    )

    beats = {
        "hook": str(fallback_beats.get("hook") or "").strip(),
        "citizens": str(fallback_beats.get("citizens") or "").strip(),
        "landmark": str(fallback_beats.get("landmark") or "").strip(),
        "cta": str(fallback_beats.get("cta") or "").strip(),
    }

    if is_empty_launch:
        engine = "day1_crafted"
    else:
        engine = "deterministic_template"
        api_key = (gemini_api_key if gemini_api_key is not None else os.environ.get("GEMINI_API_KEY") or "").strip()
        model = (gemini_model or os.environ.get("GEMINI_MODEL") or DEFAULT_GEMINI_MODEL).strip()
        if not _SAFE_MODEL_RE.match(model):
            model = DEFAULT_GEMINI_MODEL

        if enable_gemini and api_key and requests is not None:
            required_names: list[str] = []
            if new_custom_resources:
                lead_by = str(new_custom_resources[0].get("requested_by") or "").strip()
                if lead_by:
                    required_names.append(lead_by)
            if has_rejection and featured_rejection:
                rej_by = str(featured_rejection.get("requested_by") or "").strip()
                if rej_by:
                    required_names.append(rej_by)
            for extra_nm in (extra_required_names or ()):
                ex_s = str(extra_nm or "").strip()
                if ex_s and ex_s not in required_names:
                    required_names.append(ex_s)

            repeat_hint = {}
            if has_rejection and featured_rejection:
                rname = _clean_short(featured_rejection.get("requested_by"), 32)
                prev = (mem.get("repeat_denials") or {}).get(rname.lower())
                if isinstance(prev, dict) and int(prev.get("count", 0)) >= 1:
                    repeat_hint = {
                        "user": rname,
                        "prior_denials": int(prev.get("count", 0)),
                        "last_item": _clean_short(prev.get("item"), 32),
                    }

            facts_packet = {
                "persona": {
                    "name": NARRATOR_NAME,
                    "title": NARRATOR_TITLE,
                    "era_title": keeper_title_for_index(era_index),
                },
                "day": int(day),
                "season": int(season),
                "season_name": _clean_short(season_name, 32),
                "era": _clean_short(era, 32),
                "year_label": _clean_short(year_label, 24),
                "population": int(pop),
                "newcomer_count": int(newcomer_count),
                "episode_angle": _clean_short(episode_angle or "era_transformation", 32),
                "crisis": _clean_short((disaster or {}).get("name") or epidemic_name or "", 40),
                "battle": _clean_short((battle or {}).get("name") or "", 40),
                "built_today": [
                    {
                        "by": _clean_short(cr.get("requested_by"), 28),
                        "item": _clean_short(cr.get("display_name"), 32),
                    }
                    for cr in (new_custom_resources or [])[:3]
                ],
                "denied_today": (
                    {
                        "by": _clean_short(featured_rejection.get("requested_by"), 28),
                        "status": rej_status,
                        "item": _clean_short(featured_rejection.get("item_label") or featured_rejection.get("resource_type"), 32),
                        "reason": _clean_short(featured_rejection.get("reason"), 48),
                    }
                    if (has_rejection and featured_rejection)
                    else None
                ),
                "repeat_denial_memory": repeat_hint or None,
                "recent_history": list(mem.get("recent_days") or [])[-4:],
                "draft_beats": beats,
                "required_names": required_names,
            }

            sys_instruction = (
                f"You are {NARRATOR_NAME}, {NARRATOR_TITLE} — the warm, witty, story-driven narrator "
                f"of a 70-day historical world-building short video series called Comment Civilization. "
                f"Polish the 4 spoken voiceover beats (`hook`, `citizens`, `landmark`, `cta`) using ONLY "
                f"the verified JSON facts below. Strict rules:\n"
                f"1. NEVER mention AI, bots, LLMs, Gemini, algorithms, prompts, or automation.\n"
                f"2. NEVER invent buildings, tech, disasters, or citizen names not present in `facts`.\n"
                f"3. Total spoken length across all 4 beats MUST be 55 to 88 words (fast Shorts pacing).\n"
                f"4. Speak naturally for TTS: plain ASCII text only, NO emojis, NO `@` symbols, NO URLs, "
                f"NO markdown, and write `O G` (with a space) instead of `OG`.\n"
                f"5. If `required_names` is non-empty, include each listed name verbatim.\n"
                f"6. If `denied_today` is present, playfully tease the too-early, impossible, or rule-breaking "
                f"request in character (referencing `repeat_denial_memory` if they tried before!).\n"
                f"7. NEVER promise, grant, or imply that a commenter was crowned king/queen/emperor/ruler, "
                f"assigned Citizen 1 or a custom citizen number, given free gold/levels/badges, or allowed "
                f"to override game rules because they commented. Citizen numbers follow join order and crowns "
                f"are earned strictly by leaderboard rank.\n"
                f"8. Vary your opening hook style & sentence rhythm to match `episode_angle` so consecutive "
                f"episodes feel like fresh chapters of a living world viewers are eager to comment on — "
                f"never reuse the exact same opening formula two days in a row.\n"
                f"9. Return ONLY a JSON object with keys: `hook`, `citizens`, `landmark`, `cta`, and "
                f"`moods` (mapping each of the 4 keys to one of: `idle`, `talking`, `smug`, `shocked`)."
            )
            url = f"{GEMINI_API_BASE}/{model}:generateContent"
            body = {
                "systemInstruction": {"parts": [{"text": sys_instruction}]},
                "contents": [{"role": "user", "parts": [{"text": json.dumps(facts_packet, ensure_ascii=True)}]}],
                "generationConfig": {
                    "temperature": 0.55,
                    "maxOutputTokens": 600,
                    "responseMimeType": "application/json",
                },
            }
            headers = {
                "Content-Type": "application/json",
                "x-goog-api-key": api_key,
            }
            try:
                resp = requests.post(url, headers=headers, json=body, timeout=GEMINI_TIMEOUT_S)
                if resp.status_code != 200:
                    raise RuntimeError(f"Gemini HTTP {resp.status_code}: {_redact(resp.text)}")
                data = resp.json()
                cands = data.get("candidates") or []
                parts = ((cands[0].get("content") or {}).get("parts")) or [] if cands else []
                text_out = "".join(str(p.get("text") or "") for p in parts if isinstance(p, dict)).strip()
                parsed = _extract_json_object(text_out)
                validated = _validate_rewritten_beats(
                    parsed,
                    beats,
                    beat_moods,
                    required_names=required_names,
                    denied_today=facts_packet["denied_today"],
                )
                if validated is not None:
                    beats, beat_moods = validated
                    engine = "gemini_timekeeper"
                else:
                    print("[WARN] Timekeeper rewrite failed guardrails; using deterministic template.")
            except Exception as exc:
                print(f"[WARN] Timekeeper Gemini call failed ({_redact(exc)}); using deterministic template.")

    script = f"{beats['hook']} {beats['citizens']} {beats['landmark']} {beats['cta']}".strip()
    mood_cues = build_mood_cues(beats, beat_moods, rejection_tail=rej_line if engine != "gemini_timekeeper" else "")

    mem["last_engine"] = engine
    narrator_meta = {
        "name": NARRATOR_NAME,
        "title": NARRATOR_TITLE,
        "era_title": keeper_title_for_index(era_index),
        "era_index": int(era_index),
        "era_key": era_key_for_index(era_index),
        "engine": engine,
        "beat_moods": beat_moods,
        "mood_cues": mood_cues,
    }
    return {
        "beats": beats,
        "script": script,
        "beat_moods": beat_moods,
        "mood_cues": mood_cues,
        "engine": engine,
        "narrator": narrator_meta,
    }


def record_day_memory(
    state: dict[str, Any],
    *,
    day: int,
    era: str,
    year_label: str,
    pop: int,
    new_custom_resources: list[dict[str, Any]],
    featured_rejection: dict[str, Any] | None,
    disaster: dict[str, Any] | None,
    epidemic_name: str = "",
    engine: str = "deterministic_template",
) -> None:
    """Appends bounded continuity summary into `state['agent_memory']`."""
    mem = ensure_agent_memory(state)
    mem["last_engine"] = str(engine or "deterministic_template")

    built_labels = [
        f"{_clean_short(cr.get('requested_by'), 24)}'s {_clean_short(cr.get('display_name'), 28)}"
        for cr in (new_custom_resources or [])[:2]
    ]
    denied_note = ""
    if isinstance(featured_rejection, dict) and str(featured_rejection.get("status") or "") in (
        "rejected_era",
        "rejected_impossible",
    ):
        who = _clean_short(featured_rejection.get("requested_by"), 28)
        item = _clean_short(featured_rejection.get("item_label") or featured_rejection.get("resource_type"), 28)
        if who and item:
            denied_note = f"{who}: {item}"
            rd = mem["repeat_denials"]
            key = who.lower()
            prev = rd.get(key) if isinstance(rd.get(key), dict) else {}
            rd[key] = {
                "user": who,
                "item": item,
                "count": int(prev.get("count", 0)) + 1,
                "last_day": int(day),
            }
            if len(rd) > MAX_REPEAT_DENIALS:
                oldest = sorted(rd.items(), key=lambda kv: int((kv[1] or {}).get("last_day", 0)))
                for drop_k, _ in oldest[: len(rd) - MAX_REPEAT_DENIALS]:
                    rd.pop(drop_k, None)

    crisis_label = _clean_short((disaster or {}).get("name") or epidemic_name or "", 36)
    entry = {
        "day": int(day),
        "era": _clean_short(era, 28),
        "year": _clean_short(year_label, 20),
        "pop": int(pop),
    }
    if built_labels:
        entry["built"] = built_labels
    if denied_note:
        entry["denied"] = denied_note
    if crisis_label:
        entry["crisis"] = crisis_label

    recent = [r for r in mem["recent_days"] if isinstance(r, dict) and int(r.get("day", -1)) != int(day)]
    recent.append(entry)
    mem["recent_days"] = recent[-MAX_RECENT_DAYS:]

    if crisis_label:
        moment = f"Day {day} ({year_label}): survived {crisis_label}"
        moments = [m for m in mem["memorable_moments"] if isinstance(m, str) and m != moment]
        moments.append(moment)
        mem["memorable_moments"] = moments[-MAX_MEMORABLE_MOMENTS:]
