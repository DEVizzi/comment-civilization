#!/usr/bin/env python3
"""Module 5: Publisher for Comment Civilization (@CommentCiv).

- Honors `DRY_RUN=true` (env var or `--dry-run`): prints title, descriptions, tags, and video info
  without uploading or modifying `state/world_state.json`.
- Uploads `output/short.mp4` to YouTube Shorts via YouTube Data API v3 (`videos.insert`).
- If `IG_ACCESS_TOKEN` and `IG_USER_ID` are set, uploads to Instagram Reels via the Graph API
  resumable binary upload (no external public video host required), skipping gracefully on error.
- Appends `{ "day", "youtube_id", "instagram_id", "date" }` to `published_videos` in `world_state.json`.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import sys
import time
from pathlib import Path
from typing import Any

try:
    import requests
except ImportError:
    requests = None  # type: ignore[assignment]

ROOT_DIR = Path(__file__).resolve().parent.parent
DEFAULT_STATE_PATH = ROOT_DIR / "state" / "world_state.json"
DEFAULT_PLAN_PATH = ROOT_DIR / "tmp" / "episode_plan.json"
DEFAULT_VIDEO_PATH = ROOT_DIR / "output" / "short.mp4"

IG_GRAPH_BASE = "https://graph.facebook.com/v27.0"
RESUMABLE_CHUNK_BYTES = 4 * 1024 * 1024
RETRIABLE_STATUS = {500, 502, 503, 504}

_SAFE_IG_ID = re.compile(r"^[0-9]{5,32}$")
_TOKEN_REDACT_RE = re.compile(
    r"(?:AIza[0-9A-Za-z_\-]{12,}|EAA[0-9A-Za-z_\-]{16,}|IGAA[0-9A-Za-z_\-]{16,}|"
    r"ya29\.[0-9A-Za-z_\-\.]{16,}|1//[0-9A-Za-z_\-]{16,}|gh[pousr]_[0-9A-Za-z_]{16,}|"
    r"(?:bot)?[0-9]{6,15}:[A-Za-z0-9_\-]{20,})"
)


def _redact(text: Any) -> str:
    return _TOKEN_REDACT_RE.sub("[REDACTED]", str(text or ""))[:320]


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


def upload_youtube_short(video_path: Path, title: str, description: str, tags: list[str], category_id: str = "20") -> str:
    """Uploads an MP4 Short to YouTube via Data API v3 chunked resumable upload."""
    client_id = (os.environ.get("YT_CLIENT_ID") or "").strip()
    client_secret = (os.environ.get("YT_CLIENT_SECRET") or "").strip()
    refresh_token = (os.environ.get("YT_REFRESH_TOKEN") or "").strip()
    if not (client_id and client_secret and refresh_token):
        raise RuntimeError("Missing YouTube OAuth secrets (YT_CLIENT_ID, YT_CLIENT_SECRET, YT_REFRESH_TOKEN).")

    from google.auth.transport.requests import Request as GoogleAuthRequest
    from google.oauth2.credentials import Credentials
    from googleapiclient.discovery import build
    from googleapiclient.errors import HttpError
    from googleapiclient.http import MediaFileUpload

    creds = Credentials(
        token=None,
        refresh_token=refresh_token,
        token_uri="https://oauth2.googleapis.com/token",
        client_id=client_id,
        client_secret=client_secret,
    )
    creds.refresh(GoogleAuthRequest())
    youtube = build("youtube", "v3", credentials=creds, cache_discovery=False)

    clean_title = re.sub(r"[<>]", "", title.replace("\n", " ").strip())[:100]
    if "#shorts" not in clean_title.lower():
        clean_title = f"{clean_title[:92]} #Shorts"
    clean_desc = re.sub(r"[<>]", "", description.strip())[:4950]
    clean_tags = [re.sub(r"[<>]", "", str(t).strip()) for t in tags if str(t).strip()][:20]

    body = {
        "snippet": {
            "title": clean_title,
            "description": clean_desc,
            "tags": clean_tags,
            "categoryId": category_id,
        },
        "status": {
            "privacyStatus": "public",
            "selfDeclaredMadeForKids": False,
        },
    }

    safe_video = _safe_path(video_path)
    last_err: Exception | None = None
    for attempt in range(1, 4):
        try:
            media = MediaFileUpload(
                str(safe_video),
                mimetype="video/mp4",
                chunksize=RESUMABLE_CHUNK_BYTES,
                resumable=True,
            )
            request = youtube.videos().insert(part="snippet,status", body=body, media_body=media)
            response = None
            chunk_retries = 0
            while response is None:
                try:
                    status, response = request.next_chunk()
                    if status:
                        print(f"[YT] Upload progress: {int(status.progress() * 100)}%")
                    chunk_retries = 0
                except HttpError as he:
                    if he.resp.status in RETRIABLE_STATUS and chunk_retries < 4:
                        chunk_retries += 1
                        time.sleep(2 ** chunk_retries)
                        continue
                    raise
            vid = str(response["id"])
            print(f"[OK] YouTube Short uploaded: https://youtube.com/shorts/{vid}")
            return vid
        except HttpError as he:
            last_err = he
            if he.resp.status in (400, 401, 403):
                raise RuntimeError(f"YouTube API rejected upload (HTTP {he.resp.status}): {_redact(he)}") from he
            print(f"[WARN] YouTube attempt {attempt}/3 failed: {_redact(he)}")
        except Exception as exc:
            last_err = exc
            print(f"[WARN] YouTube attempt {attempt}/3 error: {_redact(exc)}")
        if attempt < 3:
            time.sleep(4 * attempt)
    raise RuntimeError(f"YouTube upload failed after retries: {_redact(last_err)}")


def upload_instagram_reel(video_path: Path, caption: str) -> str:
    """Uploads an MP4 Reel via Instagram Graph API resumable upload; returns media ID or '' on skip/error."""
    token = (os.environ.get("IG_ACCESS_TOKEN") or "").strip()
    ig_user_id = (os.environ.get("IG_USER_ID") or "").strip()
    if not (token and ig_user_id):
        print("[INFO] IG_ACCESS_TOKEN or IG_USER_ID not set; skipping Instagram Reels upload.")
        return ""
    if not _SAFE_IG_ID.match(ig_user_id):
        print("[WARN] IG_USER_ID format invalid; skipping Instagram Reels upload.")
        return ""
    if requests is None:
        print("[WARN] requests package unavailable; skipping Instagram Reels upload.")
        return ""

    safe_video = _safe_path(video_path)
    file_size = safe_video.stat().st_size
    auth_header = {"Authorization": f"Bearer {token}"}

    try:
        # Step 1: Initialize resumable REELS container (no external public video URL required).
        init_resp = requests.post(
            f"{IG_GRAPH_BASE}/{ig_user_id}/media",
            headers=auth_header,
            data={
                "media_type": "REELS",
                "upload_type": "resumable",
                "caption": caption[:2100],
            },
            timeout=30,
        )
        init_data = init_resp.json()
        container_id = str(init_data.get("id") or "").strip()
        upload_url = str(init_data.get("uri") or "").strip()
        if not init_resp.ok or not container_id or not upload_url.startswith("https://"):
            print(f"[WARN] Instagram container init failed: {_redact(init_data)}; skipping IG.")
            return ""

        # Step 2: Stream binary MP4 payload with explicit headers required by rupload.facebook.com.
        with safe_video.open("rb") as fh:
            up_resp = requests.post(
                upload_url,
                headers={
                    "Authorization": f"OAuth {token}",
                    "offset": "0",
                    "file_size": str(file_size),
                    "Content-Type": "application/octet-stream",
                    "Content-Length": str(file_size),
                },
                data=fh,
                timeout=240,
            )
        if not up_resp.ok:
            err_body = _redact(up_resp.text[:500])
            print(f"[WARN] Instagram binary upload failed (HTTP {up_resp.status_code}): {err_body}")
            try:
                st_chk = requests.get(
                    f"{IG_GRAPH_BASE}/{container_id}",
                    headers=auth_header,
                    params={"fields": "status_code,status"},
                    timeout=15,
                ).json()
                print(f"[WARN] Instagram container {container_id} diagnostics: {_redact(st_chk)}")
            except Exception:
                pass
            print("[WARN] Skipping Instagram Reels upload.")
            return ""

        # Step 3: Poll container until FINISHED (up to 150s).
        for _ in range(30):
            poll = requests.get(
                f"{IG_GRAPH_BASE}/{container_id}",
                headers=auth_header,
                params={"fields": "status_code,status"},
                timeout=25,
            ).json()
            code = str(poll.get("status_code") or "")
            print(f"[IG] Container {container_id} status: {code or 'checking'}")
            if code == "FINISHED":
                break
            if code in ("ERROR", "EXPIRED"):
                print(f"[WARN] Instagram container processing failed: {_redact(poll)}; skipping IG.")
                return ""
            time.sleep(5)
        else:
            print("[WARN] Timed out waiting for Instagram container processing; skipping IG.")
            return ""

        # Step 4: Publish container.
        pub_resp = requests.post(
            f"{IG_GRAPH_BASE}/{ig_user_id}/media_publish",
            headers=auth_header,
            data={"creation_id": container_id},
            timeout=30,
        )
        pub_data = pub_resp.json()
        media_id = str(pub_data.get("id") or "").strip()
        if not pub_resp.ok or not media_id:
            print(f"[WARN] Instagram publish failed: {_redact(pub_data)}; skipping IG.")
            return ""
        print(f"[OK] Instagram Reel published (media_id={media_id}).")
        return media_id
    except Exception as exc:
        print(f"[WARN] Instagram Reels upload skipped due to error: {_redact(exc)}")
        return ""


def send_telegram_preview(video_path: Path, caption: str, filename: str = "comment_civ_short.mp4") -> bool:
    """Best-effort Telegram video delivery via Bot API using TELEGRAM_BOT_TOKEN & TELEGRAM_CHAT_ID."""
    token = (os.environ.get("TELEGRAM_BOT_TOKEN") or "").strip()
    chat_id = (os.environ.get("TELEGRAM_CHAT_ID") or "").strip()
    if not (token and chat_id):
        return False
    if not re.match(r"^[0-9]{6,15}:[A-Za-z0-9_-]{20,}$", token):
        print("[WARN] TELEGRAM_BOT_TOKEN format invalid; skipping Telegram video send.")
        return False
    if not re.match(r"^(?:-?[0-9]{5,20}|@[A-Za-z0-9_]{4,32})$", chat_id):
        print("[WARN] TELEGRAM_CHAT_ID format invalid; skipping Telegram video send.")
        return False
    if requests is None:
        print("[WARN] requests package unavailable; skipping Telegram video send.")
        return False

    safe_video = _safe_path(video_path)
    size_bytes = safe_video.stat().st_size
    if size_bytes <= 0 or size_bytes > 50 * 1024 * 1024:
        print(f"[WARN] Video size ({size_bytes / (1024 * 1024):.1f} MB) exceeds Telegram 50 MB Bot API limit; skipping Telegram.")
        return False

    safe_fname = re.sub(r"[^A-Za-z0-9_.-]", "_", os.path.basename(filename)) or "short.mp4"
    url = f"https://api.telegram.org/bot{token}/sendVideo"
    try:
        with safe_video.open("rb") as fh:
            resp = requests.post(
                url,
                data={
                    "chat_id": chat_id,
                    "caption": str(caption or "")[:1024],
                    "supports_streaming": "true",
                    "width": "1080",
                    "height": "1920",
                },
                files={"video": (safe_fname, fh, "video/mp4")},
                timeout=120,
            )
        payload = resp.json() if resp.headers.get("Content-Type", "").startswith("application/json") else {}
        if resp.ok and payload.get("ok"):
            msg_id = (payload.get("result") or {}).get("message_id", "")
            print(f"[OK] Sent video preview to Telegram (message_id={msg_id}).")
            return True
        desc = _redact(payload.get("description") or resp.text)
        print(f"[WARN] Telegram sendVideo failed (HTTP {resp.status_code}): {desc}")
        return False
    except Exception as exc:
        print(f"[WARN] Telegram sendVideo error: {_redact(exc)}")
        return False


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Publish Comment Civilization Short to YouTube & Instagram.")
    parser.add_argument("--state", default=str(DEFAULT_STATE_PATH), help="Path to world_state.json")
    parser.add_argument("--plan", default=str(DEFAULT_PLAN_PATH), help="Path to episode_plan.json")
    parser.add_argument("--video", default=str(DEFAULT_VIDEO_PATH), help="Path to output/short.mp4")
    parser.add_argument("--dry-run", action="store_true", help="Skip upload & state mutation")
    args = parser.parse_args(argv)

    env_dry = (os.environ.get("DRY_RUN") or "").strip().lower() in ("1", "true", "yes")
    dry_run = bool(args.dry_run or env_dry)

    video_path = _safe_path(Path(args.video))
    if not video_path.is_file() or video_path.stat().st_size <= 0:
        print(f"[ERROR] Rendered video not found or empty: {video_path}", file=sys.stderr)
        return 1

    plan = load_json(Path(args.plan))
    size_mb = video_path.stat().st_size / (1024 * 1024)
    day_num = int(plan.get("day", 1))

    if dry_run:
        print("============================================================")
        print("[DRY_RUN] Skipping live YouTube & Instagram uploads.")
        print(f"Video: {video_path} ({size_mb:.2f} MB)")
        print(f"Day:   {day_num} ({plan.get('year_label')} — {plan.get('era')})")
        print(f"Title: {plan.get('title')}")
        print(f"Tags:  {', '.join(plan.get('tags') or [])}")
        print("--- YouTube Description ---")
        print(plan.get("youtube_description", ""))
        print("--- Instagram Caption ---")
        print(plan.get("instagram_caption", ""))
        print("============================================================")
        tg_cap = (
            f"🎬 [PREVIEW • DRY RUN] Comment Civilization\n"
            f"Day {day_num} ({plan.get('year_label')} — {plan.get('era')})\n"
            f"Pop: {plan.get('total_population', 0)} | {size_mb:.1f} MB\n\n"
            f"{plan.get('title', '')}\n\n"
            f"Script ({plan.get('word_count', 0)} words):\n{plan.get('script', '')}"
        )
        send_telegram_preview(video_path, tg_cap, filename=f"comment_civ_day{day_num}_preview.mp4")
        return 0

    youtube_id = ""
    instagram_id = ""
    yt_error = ""
    try:
        youtube_id = upload_youtube_short(
            video_path=video_path,
            title=str(plan.get("title") or f"Day {day_num} Comment Civilization #Shorts"),
            description=str(plan.get("youtube_description") or ""),
            tags=list(plan.get("tags") or []),
            category_id="20",
        )
    except Exception as exc:
        yt_error = _redact(exc)
        print(f"[ERROR] YouTube Short upload failed: {yt_error}", file=sys.stderr)

    instagram_id = upload_instagram_reel(
        video_path=video_path,
        caption=str(plan.get("instagram_caption") or plan.get("title") or ""),
    )

    if not youtube_id and not instagram_id:
        print("[ERROR] Neither YouTube nor Instagram upload succeeded; world_state.json NOT updated.", file=sys.stderr)
        return 1

    state_path = Path(args.state)
    state = load_json(state_path)
    published = state.setdefault("published_videos", [])
    day_num = int(plan.get("day", state.get("day", 1)))
    record = {
        "day": day_num,
        "youtube_id": youtube_id,
        "instagram_id": instagram_id,
        "date": str(plan.get("date_utc") or dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d")),
    }
    # Idempotency: replace existing entry for the same day if re-run.
    published[:] = [p for p in published if not (isinstance(p, dict) and int(p.get("day", -1)) == day_num)]
    published.append(record)
    save_json_atomic(state_path, state)
    print(f"[OK] Recorded Day {day_num} in state/world_state.json (yt={youtube_id or 'none'}, ig={instagram_id or 'none'}).")

    links = []
    if youtube_id:
        links.append(f"YouTube: https://youtube.com/shorts/{youtube_id}")
    if instagram_id:
        links.append(f"Instagram media_id: {instagram_id}")
    tg_live = (
        f"✅ Comment Civilization — Day {day_num} ({plan.get('year_label')} — {plan.get('era')})\n"
        f"{plan.get('title', '')}\n"
        + "\n".join(links)
    )
    send_telegram_preview(video_path, tg_live, filename=f"comment_civ_day{day_num}.mp4")
    return 0


if __name__ == "__main__":
    sys.exit(main())
