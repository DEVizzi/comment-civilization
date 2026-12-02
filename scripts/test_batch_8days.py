#!/usr/bin/env python3
"""Standalone 8-Day Batch Simulation, Renderer & Telegram Delivery Runner.

Runs Days 1-8 against an ISOLATED temporary state (`tmp/sim_8days_state.json`) so the live
`state/world_state.json` remains untouched at clean Season 1, Day 0.

Population curve (matches `docs/14_day_plan.md`):
  Day 1:   0 commenters (Empty Freezing Cave launch trailer + pulsing Citizen #1 marker + roadmap)
  Day 2:   5 commenters (Fire unlocked — first 5 [OG] founders around the campfire)
  Day 3:  18 commenters (Fur Clothes unlocked — Tribal Chief headdress & golden aura)
  Day 4:  42 commenters (Wood & Huts unlocked — 1.5s Day 1 empty-cave Flashback PiP activates!)
  Day 5:  85 commenters (The Wheel unlocked — wooden carts, 1.25x speed, +15g bonus, L3 manors)
  Day 6: 140 commenters (Stone Tools + Ice Age Crisis Warning)
  Day 7: 230 commenters (Great Ice Age finale — THE ORIGINAL CAVE preserved, Bronze Age evolution)
  Day 8: 350 commenters (Bronze Age dawns — clay brick houses, sunlit palette, river docks)

Outputs:
  `output/batch/day_01.mp4` ... `output/batch/day_08.mp4`
"""
from __future__ import annotations

import argparse
import json
import os
import random
import re
import shutil
import subprocess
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

TARGET_POP_BY_DAY: dict[int, int] = {
    1: 0,
    2: 5,
    3: 18,
    4: 42,
    5: 85,
    6: 140,
    7: 230,
    8: 350,
    9: 500,
    10: 700,
    11: 950,
    12: 1250,
    13: 1600,
    14: 2000,
    15: 2350,
    16: 2700,
    17: 3050,
    18: 3400,
    19: 3750,
    20: 4100,
}

BATCH_STATE_PATH = ROOT_DIR / "tmp" / "sim_8days_state.json"
BATCH_SNAPSHOT_PATH = ROOT_DIR / "tmp" / "batch_snapshots" / "s1_day1.png"
BATCH_TIMELAPSE_DIR = ROOT_DIR / "tmp" / "batch_timelapse"
BATCH_WORK_DIR = ROOT_DIR / "tmp" / "batch_work"
BATCH_OUT_DIR = ROOT_DIR / "output" / "batch"

_TOKEN_REDACT_RE = re.compile(r"(?:bot)?[0-9]{6,15}:[A-Za-z0-9_\-]{20,}")

_FIRST_NAMES: tuple[str, ...] = (
    "Rahul", "Maya", "Kaito", "Sofia", "Liam", "Aisha", "Diego", "Priya", "Noah", "Zara",
    "Lucas", "Hana", "Arjun", "Elena", "Mateo", "Yuki", "Chloe", "Omar", "Nina", "Leo",
    "Freya", "Ravi", "Tessa", "Kenji", "Amara", "Sora", "Mila", "Ethan", "Nadia", "Theo",
    "Kira", "Devon", "Ananya", "Hugo", "Sana", "Owen", "Mei", "Samir", "Iris", "Caleb",
    "Rina", "Tariq", "Lina", "Jude", "Anya", "Vikram", "Clara", "Rohan", "Yuna", "Felix",
    "Leila", "Mason", "Dina", "Gabe", "Talia", "Nikhil", "Eva", "Soren", "Farah", "Ezra",
    "Mina", "Aryan", "Ruby", "Rafael", "Hina", "Nolan", "Vera", "Kabir", "Noor", "Atlas",
)

_SUFFIXES: tuple[str, ...] = ("", "K", "M", "R", "S", "V", "Z", "99", "07", "24", "TV", "GG")


def _redact(text: Any) -> str:
    return _TOKEN_REDACT_RE.sub("[REDACTED]", str(text or ""))[:320]


def _load_dotenv_into_env(env_path: Path) -> None:
    """Loads missing KEY=VALUE entries from a local `.env` file without extra dependencies."""
    if not env_path.is_file():
        return
    try:
        for raw_line in env_path.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, val = line.split("=", 1)
            key = key.strip()
            val = val.strip().strip('"').strip("'")
            if key and key not in os.environ:
                os.environ[key] = val
    except OSError:
        pass


def _fresh_season1_day0() -> dict[str, Any]:
    return {
        "season": 1,
        "season_name": "Earth",
        "season_length": 70,
        "day": 0,
        "era_index": 0,
        "year": -10000,
        "era": "Cave Era",
        "total_population": 0,
        "next_citizen_id": 1,
        "dynasty_year_bank": 0,
        "unlocked_techs": [],
        "hall_of_fame": [],
        "day1_snapshot_path": str(BATCH_SNAPSHOT_PATH.relative_to(ROOT_DIR)),
        "active_vote": {
            "prompt": "Comment #FARM or #FORT",
            "option_a": "#FARM",
            "option_b": "#FORT",
            "votes_a": 0,
            "votes_b": 0,
        },
        "citizens": {},
        "monuments": [],
        "districts": [],
        "great_works": [],
        "disasters": [],
        "seen_video_users": {},
        "published_videos": [],
    }


def _name_for_index(idx: int) -> str:
    base = _FIRST_NAMES[idx % len(_FIRST_NAMES)]
    tier = idx // len(_FIRST_NAMES)
    if tier == 0:
        return base
    if tier < len(_SUFFIXES):
        suf = _SUFFIXES[tier] or str(tier + 1)
    else:
        suf = str(tier + 10)
    return f"{base}{suf}"[:14]


def build_escalating_comments(state: dict[str, Any], day: int, target_total: int) -> list[dict[str, Any]]:
    """Generates realistic escalating comments with returning veterans, referrals & hashtag votes."""
    existing_items = list((state.get("citizens") or {}).items())
    cur_count = len(existing_items)
    to_add = max(0, target_total - cur_count)
    if to_add == 0 and cur_count == 0:
        return []

    rng = random.Random(202600 + day * 97)
    vote = state.get("active_vote") or {}
    opt_a = str(vote.get("option_a") or "#FARM")
    opt_b = str(vote.get("option_b") or "#FORT")
    # Alternate winning margin naturally across days so districts diversify.
    bias_a = 0.64 if day % 2 == 0 else 0.38
    vkey_yt = f"yt:batch_s1_d{day:02d}"
    vkey_ig = f"ig:batch_s1_d{day:02d}"

    batch: list[dict[str, Any]] = []

    def _split_key(ckey: str, cdict: dict[str, Any]) -> tuple[str, str]:
        if ":" in ckey:
            p, u = ckey.split(":", 1)
            return p, u
        return str(cdict.get("platform") or "yt"), str(cdict.get("user_id") or ckey)

    # 1. Returning commenters (carry over core leaders + active streak slice so Top 3 & heroes evolve naturally).
    existing_sorted = sorted(existing_items, key=lambda item: int(item[1].get("id", 999999)))
    if existing_sorted:
        core_returning = existing_sorted[: min(12, len(existing_sorted))]
        rest = existing_sorted[len(core_returning):]
        extra_ret = rest[: min(len(rest), 48, max(8, len(rest) // 2))]
        for ckey, c in core_returning + extra_ret:
            plat, uid = _split_key(ckey, c)
            dname = str(c.get("display_name") or f"Citizen{c['id']}")
            pick_tag = opt_a if rng.random() < bias_a else opt_b
            batch.append({
                "platform": plat,
                "user_id": uid,
                "display_name": dname,
                "video_key": vkey_yt if plat == "yt" else vkey_ig,
                "text": f"Back for Day {day}! Let's go {pick_tag}",
            })
        # Give Top 3 leaders a second comment on the cross-platform video so Level 3-4 homes emerge by Day 5!
        for ckey, lead in existing_sorted[: min(3, len(existing_sorted))]:
            lead_plat, lead_uid = _split_key(ckey, lead)
            batch.append({
                "platform": lead_plat,
                "user_id": lead_uid,
                "display_name": str(lead["display_name"]),
                "video_key": f"{lead_plat}:batch_s1_d{day:02d}_bonus",
                "text": f"Building our village higher! {opt_a}",
            })

    # 2. Newly joining commenters up to `target_total`, with organic referrals to early OG founders.
    founder_names = [str(c.get("display_name")) for _, c in existing_sorted[: min(6, len(existing_sorted))]]
    for offset in range(to_add):
        g_idx = cur_count + offset
        plat = "yt" if (g_idx % 3 != 2) else "ig"
        uid = f"B{plat.upper()}_{g_idx + 1:04d}"
        dname = _name_for_index(g_idx)
        pick_tag = opt_a if rng.random() < bias_a else opt_b
        ref_clause = ""
        if founder_names and offset < min(6, max(1, to_add // 12)):
            inviter = founder_names[offset % len(founder_names)]
            ref_clause = f" invited by @{inviter}"
        elif day == 2 and offset in (2, 4):
            ref_clause = " invited by @Rahul"
        batch.append({
            "platform": plat,
            "user_id": uid,
            "display_name": dname,
            "video_key": vkey_yt if plat == "yt" else vkey_ig,
            "text": f"Spawn me in Day {day}! {pick_tag}{ref_clause}",
        })

    return batch


_TELEGRAM_MAX_BYTES = 48 * 1024 * 1024


def _prepare_telegram_upload(video_path: Path) -> tuple[Path, bool]:
    """Returns a Telegram-safe MP4 (<=48 MB) without downgrading the master `-crf 18` render."""
    orig_bytes = video_path.stat().st_size
    if orig_bytes <= _TELEGRAM_MAX_BYTES:
        return video_path, False
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        print(f"[TELEGRAM] Warning: {video_path.name} is {orig_bytes / (1024 * 1024):.2f} MB (>48 MB) and ffmpeg is missing.")
        return video_path, False
    tmp_path = video_path.parent / f".tg_{video_path.stem}.mp4"
    orig_mb = orig_bytes / (1024 * 1024)
    for crf in (23, 27):
        subprocess.run(
            [
                ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
                "-i", str(video_path),
                "-c:v", "libx264", "-preset", "fast", "-crf", str(crf),
                "-pix_fmt", "yuv420p",
                "-c:a", "aac", "-b:a", "128k",
                "-movflags", "+faststart",
                str(tmp_path),
            ],
            check=True,
        )
        tg_bytes = tmp_path.stat().st_size
        print(
            f"[TELEGRAM] Transcoded upload copy for {video_path.name} "
            f"({orig_mb:.2f} MB -> {tg_bytes / (1024 * 1024):.2f} MB, crf={crf}; master kept untouched)."
        )
        if tg_bytes <= 49 * 1024 * 1024:
            return tmp_path, True
    return tmp_path, True


def parse_days_arg(raw: str) -> list[int]:
    """Parses a comma-separated list of Season 1 day numbers (1..70) into sorted unique ints."""
    days: set[int] = set()
    for tok in raw.split(","):
        s = tok.strip()
        if not s:
            continue
        if not s.isdigit():
            raise ValueError(f"Invalid day token in --days: {tok!r}")
        d = int(s)
        if not (1 <= d <= 70):
            raise ValueError(f"Day {d} out of supported range 1..70")
        days.add(d)
    if not days:
        raise ValueError("--days did not contain any valid day numbers")
    return sorted(days)


def target_pop_for_day(day: int, use_fast_70_curve: bool = False) -> int:
    """Returns simulated population target; caps long multi-era runs at 0->950 (matches preview_49_days)."""
    if use_fast_70_curve:
        if day <= 8:
            return TARGET_POP_BY_DAY[day]
        return 350 + int(round((day - 8) * (600 / 62.0)))
    return TARGET_POP_BY_DAY.get(day, 350 + int(round((day - 8) * (600 / 62.0))))


def send_video_to_telegram(video_path: Path, caption: str, bot_token: str, chat_id: str) -> int:
    """Uploads a rendered MP4 to Telegram Bot API `sendVideo` with retry and redacted errors."""
    import requests

    url = f"https://api.telegram.org/bot{bot_token}/sendVideo"
    upload_path, is_temp = _prepare_telegram_upload(video_path)
    last_err = ""
    try:
        for attempt in range(1, 4):
            try:
                with upload_path.open("rb") as fh:
                    resp = requests.post(
                        url,
                        data={
                            "chat_id": chat_id,
                            "caption": caption[:1000],
                            "supports_streaming": "true",
                            "width": "1080",
                            "height": "1920",
                        },
                        files={"video": (video_path.name, fh, "video/mp4")},
                        timeout=180,
                    )
                if resp.status_code == 200:
                    payload = resp.json()
                    if payload.get("ok"):
                        return int((payload.get("result") or {}).get("message_id", 0))
                    last_err = f"API not ok: {_redact(payload)}"
                elif resp.status_code in (429, 500, 502, 503, 504):
                    retry_after = 4 * attempt
                    try:
                        retry_after = int(((resp.json().get("parameters") or {}).get("retry_after")) or retry_after)
                    except Exception:
                        pass
                    last_err = f"HTTP {resp.status_code}: {_redact(resp.text)}"
                    print(f"[TELEGRAM] Transient error on attempt {attempt}/3 ({last_err}); sleeping {retry_after}s...")
                    time.sleep(min(30, retry_after))
                    continue
                else:
                    raise RuntimeError(f"Telegram HTTP {resp.status_code}: {_redact(resp.text)}")
            except requests.RequestException as exc:
                last_err = _redact(exc)
                print(f"[TELEGRAM] Network error on attempt {attempt}/3 ({last_err}); retrying in {3 * attempt}s...")
                time.sleep(3 * attempt)
        raise RuntimeError(f"Telegram sendVideo failed after 3 attempts for {video_path.name}: {last_err}")
    finally:
        if is_temp and upload_path.is_file():
            try:
                upload_path.unlink()
            except OSError:
                pass


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Batch-simulate and render Season 1 episodes of Comment Civilization.")
    parser.add_argument("--start-day", type=int, default=1, help="First day to simulate (default 1)")
    parser.add_argument("--end-day", type=int, default=8, help="Last day to simulate (default 8)")
    parser.add_argument(
        "--days",
        type=str,
        default="",
        help="Optional comma-separated day numbers in 1..70 to render (overrides --start-day/--end-day)",
    )
    parser.add_argument("--skip-telegram", action="store_true", help="Skip uploading videos to Telegram")
    parser.add_argument("--dry-sim-only", action="store_true", help="Run ingestion + simulation only (no video render)")
    args = parser.parse_args(argv)

    _load_dotenv_into_env(ROOT_DIR / ".env")
    bot_token = (os.environ.get("TELEGRAM_BOT_TOKEN") or "").strip()
    chat_id = (os.environ.get("TELEGRAM_CHAT_ID") or "").strip()
    can_telegram = (not args.skip_telegram) and bool(bot_token and chat_id)

    BATCH_STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    BATCH_SNAPSHOT_PATH.parent.mkdir(parents=True, exist_ok=True)
    BATCH_TIMELAPSE_DIR.mkdir(parents=True, exist_ok=True)
    BATCH_WORK_DIR.mkdir(parents=True, exist_ok=True)
    BATCH_OUT_DIR.mkdir(parents=True, exist_ok=True)

    # Clear old isolated Day 1 snapshot so Day 4 always receives the fresh empty-cave Day 1 snapshot.
    if BATCH_SNAPSHOT_PATH.is_file():
        BATCH_SNAPSHOT_PATH.unlink()

    render_video = None
    if not args.dry_sim_only:
        import render_video as _rv
        render_video = _rv

    state = _fresh_season1_day0()
    sim_engine.save_json_atomic(BATCH_STATE_PATH, state)

    rendered_summary: list[dict[str, Any]] = []
    t_all = time.time()

    days_raw = (args.days or "").strip()
    if days_raw:
        selected_days = parse_days_arg(days_raw)
        render_days = set(selected_days)
        end_day = max(selected_days)
        use_fast_70_curve = True
        print(f"[BATCH] Selected {len(selected_days)} days to render: {selected_days} (fast dense 0->950 pop curve)")
    else:
        end_day = max(1, min(70, int(args.end_day)))
        start_day = max(1, min(end_day, int(args.start_day)))
        selected_days = list(range(start_day, end_day + 1))
        render_days = set(selected_days)
        use_fast_70_curve = end_day > 20

    for day in range(1, end_day + 1):
        target_pop = target_pop_for_day(day, use_fast_70_curve=use_fast_70_curve)
        raw_comments = build_escalating_comments(state, day, target_pop)
        events = fetch_comments.process_comments(state, raw_comments) if raw_comments else {
            "new_citizens": [],
            "returning_citizens": [],
            "revived": [],
            "upgrades": [],
            "referrals": [],
            "commenters_today": [],
            "votes_a_added": 0,
            "votes_b_added": 0,
            "skipped_duplicate": 0,
            "skipped_spam": 0,
        }
        plan = sim_engine.simulate_day(state, events)
        sim_engine.save_json_atomic(BATCH_STATE_PATH, state)
        plan_path = BATCH_WORK_DIR / f"plan_day_{day:02d}.json"
        sim_engine.save_json_atomic(plan_path, plan)

        pop = int(plan["total_population"])
        era = str(plan["era"])
        era_num = ((day - 1) // 7) + 1
        season_len = int(plan.get("season_length", 70))
        year_lbl = str(plan.get("year_label") or sim_engine.format_year_label(int(plan.get("year", -10000))))
        unlock_lbl = str(plan.get("unlock_label") or plan.get("newly_unlocked_tech") or era)
        ms = plan.get("next_milestone") or {}

        if day not in render_days:
            # Capture the authentic empty-cave Day 1 snapshot so Day 4+ Flashback PiP still works!
            if day == 1 and (not args.dry_sim_only) and render_video is not None and not BATCH_SNAPSHOT_PATH.is_file():
                w1 = render_video.bake_world_canvas(state, dynamic_citizen_ids=set())
                pal1 = render_video._resolve_world_palette(era, str(plan.get("season_name") or "Earth"), 0)
                render_video.save_day1_snapshot(w1, state, plan, pal1, [], BATCH_SNAPSHOT_PATH)
                print(f"[SNAPSHOT] Pre-captured empty Day 1 360x360 snapshot -> {BATCH_SNAPSHOT_PATH}")
            print(f"[PRESIM] Day {day}/{season_len} ({year_lbl}) | Era {era_num}/10: {era} | Pop: {pop} | Unlock: {unlock_lbl}")
            continue

        print(
            f"\n[BATCH] === Era {era_num}/10 • Day {day}/{season_len} ({year_lbl}) | Era: {era} "
            f"| Pop: {pop} (target {target_pop}) | Unlock: {unlock_lbl} "
            f"| HUD Milestone: {ms.get('current')}/{ms.get('target')} -> {ms.get('label')} "
            f"| Words: {plan['word_count']} ==="
        )
        print(f"[BATCH] Script: {plan['script']}")

        out_mp4 = BATCH_OUT_DIR / f"day_{day:02d}.mp4"
        voice_mp3 = BATCH_WORK_DIR / f"voice_day_{day:02d}.mp3"

        if args.dry_sim_only:
            rendered_summary.append({
                "day": day,
                "era_num": era_num,
                "era": era,
                "year_label": year_lbl,
                "pop": pop,
                "unlock": unlock_lbl,
                "mp4": str(out_mp4),
            })
            continue

        assert render_video is not None
        t_day = time.time()
        render_video.render_episode(
            state=state,
            plan=plan,
            voice_mp3=voice_mp3,
            out_mp4=out_mp4,
            snapshot_path=BATCH_SNAPSHOT_PATH,
            timelapse_dir=BATCH_TIMELAPSE_DIR,
            save_artifacts=True,
            recap_out=BATCH_OUT_DIR / "season_recap.mp4",
        )
        if day == 1 and not BATCH_SNAPSHOT_PATH.is_file():
            raise RuntimeError(f"Expected Day 1 snapshot missing at {BATCH_SNAPSHOT_PATH}")
        size_mb = out_mp4.stat().st_size / (1024 * 1024)
        print(f"[BATCH] Rendered {out_mp4.name} ({size_mb:.2f} MB) in {time.time() - t_day:.1f}s.")
        msg_id: int | None = None
        if can_telegram:
            caption = (
                f"Era {era_num}/10 • Day {day}/{season_len} ({year_lbl}) "
                f"| {era} | Pop {pop:,} | {unlock_lbl}"
            )
            msg_id = send_video_to_telegram(out_mp4, caption, bot_token, chat_id)
            print(f"[TELEGRAM] Sent {out_mp4.name} -> message_id={msg_id} ({caption})")
            if day < end_day:
                time.sleep(3.0)

        rendered_summary.append({
            "day": day,
            "era_num": era_num,
            "era": era,
            "year_label": year_lbl,
            "pop": pop,
            "unlock": unlock_lbl,
            "mp4": str(out_mp4),
            "size_mb": round(size_mb, 2),
            "telegram_message_id": msg_id,
        })
        sim_engine.save_json_atomic(BATCH_WORK_DIR / "batch_summary.json", {
            "total_elapsed_s": round(time.time() - t_all, 1),
            "isolated_state": str(BATCH_STATE_PATH),
            "day1_snapshot_exists": BATCH_SNAPSHOT_PATH.is_file(),
            "episodes": rendered_summary,
        })

    if not args.dry_sim_only and not can_telegram:
        reason = "--skip-telegram passed" if args.skip_telegram else "TELEGRAM_BOT_TOKEN or TELEGRAM_CHAT_ID not set"
        print(f"\n[INFO] Skipping Telegram delivery ({reason}). All {len(rendered_summary)} MP4s saved in {BATCH_OUT_DIR}/.")

    summary_path = BATCH_WORK_DIR / "batch_summary.json"
    sim_engine.save_json_atomic(summary_path, {
        "total_elapsed_s": round(time.time() - t_all, 1),
        "isolated_state": str(BATCH_STATE_PATH),
        "day1_snapshot_exists": BATCH_SNAPSHOT_PATH.is_file(),
        "episodes": rendered_summary,
    })
    print(f"\n[DONE] Batch complete ({len(rendered_summary)} episodes) in {time.time() - t_all:.1f}s. Live state/world_state.json untouched!")
    return 0


if __name__ == "__main__":
    sys.exit(main())
