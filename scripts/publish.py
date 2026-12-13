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


def _build_youtube_client():
    """Creates an authenticated YouTube Data API v3 client using stored OAuth refresh credentials."""
    client_id = (os.environ.get("YT_CLIENT_ID") or "").strip()
    client_secret = (os.environ.get("YT_CLIENT_SECRET") or "").strip()
    refresh_token = (os.environ.get("YT_REFRESH_TOKEN") or "").strip()
    if not (client_id and client_secret and refresh_token):
        raise RuntimeError("Missing YouTube OAuth secrets (YT_CLIENT_ID, YT_CLIENT_SECRET, YT_REFRESH_TOKEN).")

    from google.auth.transport.requests import Request as GoogleAuthRequest
    from google.oauth2.credentials import Credentials
    from googleapiclient.discovery import build

    creds = Credentials(
        token=None,
        refresh_token=refresh_token,
        token_uri="https://oauth2.googleapis.com/token",
        client_id=client_id,
        client_secret=client_secret,
    )
    creds.refresh(GoogleAuthRequest())
    return build("youtube", "v3", credentials=creds, cache_discovery=False)


def set_youtube_privacy(video_id: str, privacy_status: str = "public") -> None:
    """Updates privacyStatus (`private` | `unlisted` | `public`) of an existing uploaded YouTube video."""
    youtube = _build_youtube_client()
    youtube.videos().update(
        part="status",
        body={
            "id": str(video_id).strip(),
            "status": {
                "privacyStatus": str(privacy_status).strip(),
                "selfDeclaredMadeForKids": False,
            },
        },
    ).execute()
    print(f"[OK] YouTube video {video_id} privacy set to {privacy_status}.")


def delete_youtube_video(video_id: str) -> bool:
    """Best-effort rollback deleting a staged private YouTube video if Instagram publish fails."""
    try:
        youtube = _build_youtube_client()
        youtube.videos().delete(id=str(video_id).strip()).execute()
        print(f"[OK] Rolled back (deleted) staged private YouTube video {video_id}.")
        return True
    except Exception as exc:
        print(f"[WARN] Could not delete staged private YouTube video {video_id}: {_redact(exc)}", file=sys.stderr)
        return False


def upload_youtube_short(
    video_path: Path,
    title: str,
    description: str,
    tags: list[str],
    category_id: str = "20",
    privacy_status: str = "public",
) -> str:
    """Uploads an MP4 Short to YouTube via Data API v3 chunked resumable upload."""
    from googleapiclient.errors import HttpError
    from googleapiclient.http import MediaFileUpload

    youtube = _build_youtube_client()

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
            "privacyStatus": str(privacy_status or "public").strip(),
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
            print(f"[OK] YouTube Short uploaded ({privacy_status}): https://youtube.com/shorts/{vid}")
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


def stage_instagram_reel(video_path: Path, caption: str, *, thumb_offset_ms: int = 0) -> tuple[str, str]:
    """Stages an unpublished Instagram REELS container via resumable upload and polls until FINISHED.

    Returns `(container_id, error_message)`. When `container_id` is empty, nothing was published.
    """
    token = (os.environ.get("IG_ACCESS_TOKEN") or "").strip()
    ig_user_id = (os.environ.get("IG_USER_ID") or "").strip()
    if not (token and ig_user_id):
        msg = "IG_ACCESS_TOKEN or IG_USER_ID not set"
        print(f"[INFO] {msg}; skipping Instagram Reels upload.")
        return "", msg
    if not _SAFE_IG_ID.match(ig_user_id):
        msg = "IG_USER_ID format invalid"
        print(f"[WARN] {msg}; skipping Instagram Reels upload.")
        return "", msg
    if requests is None:
        msg = "requests package unavailable"
        print(f"[WARN] {msg}; skipping Instagram Reels upload.")
        return "", msg

    safe_video = _safe_path(video_path)
    file_size = safe_video.stat().st_size
    auth_header = {"Authorization": f"Bearer {token}"}
    direct_video_url = (os.environ.get("IG_VIDEO_URL") or "").strip()

    try:
        container_id = ""
        thumb_ms = max(0, int(thumb_offset_ms or 0))
        if direct_video_url.startswith("https://github.com/"):
            # Preferred reliable path: Meta pulls MP4 directly over HTTPS (bypasses flaky rupload.facebook.com).
            print("[IG] Initializing REELS container via direct HTTPS video_url...")
            init_payload: dict[str, str] = {
                "media_type": "REELS",
                "video_url": direct_video_url,
                "share_to_feed": "true",
                "caption": caption[:2100],
            }
            if thumb_ms > 0:
                init_payload["thumb_offset"] = str(thumb_ms)
            init_resp = requests.post(
                f"{IG_GRAPH_BASE}/{ig_user_id}/media",
                headers=auth_header,
                data=init_payload,
                timeout=30,
            )
            init_data = init_resp.json()
            container_id = str(init_data.get("id") or "").strip()
            if not init_resp.ok or not container_id:
                msg = f"video_url container init HTTP {init_resp.status_code}: {_redact(init_data)}"
                print(f"[WARN] Instagram {msg}")
                return "", msg
            print(f"[IG] Container {container_id} initialized via video_url; polling processing status...")
        else:
            # Fallback: resumable binary upload via rupload.facebook.com (when no IG_VIDEO_URL is staged).
            resumable_payload: dict[str, str] = {
                "media_type": "REELS",
                "upload_type": "resumable",
                "share_to_feed": "true",
                "caption": caption[:2100],
            }
            if thumb_ms > 0:
                resumable_payload["thumb_offset"] = str(thumb_ms)
            init_resp = requests.post(
                f"{IG_GRAPH_BASE}/{ig_user_id}/media",
                headers=auth_header,
                data=resumable_payload,
                timeout=30,
            )
            init_data = init_resp.json()
            container_id = str(init_data.get("id") or "").strip()
            upload_url = str(init_data.get("uri") or "").strip()
            if not init_resp.ok or not container_id or not upload_url.startswith("https://"):
                msg = f"container init HTTP {init_resp.status_code}: {_redact(init_data)}"
                print(f"[WARN] Instagram {msg}")
                return "", msg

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
                msg = f"binary upload HTTP {up_resp.status_code}: {err_body}"
                print(f"[WARN] Instagram {msg}")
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
                return "", msg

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
                return container_id, ""
            if code in ("ERROR", "EXPIRED"):
                msg = f"container processing failed: {_redact(poll)}"
                print(f"[WARN] Instagram {msg}")
                return "", msg
            time.sleep(5)
        msg = "timed out waiting for container processing"
        print(f"[WARN] Instagram {msg}")
        return "", msg
    except Exception as exc:
        msg = f"error: {_redact(exc)}"
        print(f"[WARN] Instagram Reels staging failed ({msg})")
        return "", msg


def publish_instagram_container(container_id: str, *, settle_seconds: float = 8.0) -> tuple[str, str]:
    """Publishes an already-FINISHED Instagram REELS container with edge-settle delay & retry on Meta 2207085/-1.

    Returns `(media_id, error_message)`.
    """
    token = (os.environ.get("IG_ACCESS_TOKEN") or "").strip()
    ig_user_id = (os.environ.get("IG_USER_ID") or "").strip()
    if not (token and ig_user_id and container_id) or requests is None:
        return "", "missing Instagram credentials or container_id"

    auth_header = {"Authorization": f"Bearer {token}"}
    if settle_seconds > 0:
        print(f"[IG] Waiting {settle_seconds:.0f}s for container {container_id} edge propagation before media_publish...")
        time.sleep(settle_seconds)

    retry_waits = (10, 18, 28, 0)
    last_msg = "media_publish failed"
    for attempt, wait_s in enumerate(retry_waits, start=1):
        try:
            pub_resp = requests.post(
                f"{IG_GRAPH_BASE}/{ig_user_id}/media_publish",
                headers=auth_header,
                data={"creation_id": container_id},
                timeout=30,
            )
            pub_data = pub_resp.json()
            media_id = str(pub_data.get("id") or "").strip()
            if pub_resp.ok and media_id:
                print(f"[OK] Instagram Reel published (media_id={media_id}).")
                return media_id, ""

            err_obj = pub_data.get("error") if isinstance(pub_data, dict) else {}
            err_code = err_obj.get("code") if isinstance(err_obj, dict) else None
            err_sub = err_obj.get("error_subcode") if isinstance(err_obj, dict) else None
            is_trans = bool(err_obj.get("is_transient")) if isinstance(err_obj, dict) else False
            last_msg = f"media_publish HTTP {pub_resp.status_code}: {_redact(pub_data)}"
            print(f"[WARN] Instagram attempt {attempt}/{len(retry_waits)} {last_msg}")

            # Check if the container actually flipped to PUBLISHED behind a flaky internal error (prevents duplicates).
            try:
                st_resp = requests.get(
                    f"{IG_GRAPH_BASE}/{container_id}",
                    headers=auth_header,
                    params={"fields": "status_code,status"},
                    timeout=15,
                ).json()
                st_code = str(st_resp.get("status_code") or "")
                print(f"[IG] Post-error container {container_id} status: {_redact(st_resp)}")
                if st_code == "PUBLISHED":
                    rec = requests.get(
                        f"{IG_GRAPH_BASE}/{ig_user_id}/media",
                        headers=auth_header,
                        params={"fields": "id,media_type,timestamp", "limit": "1"},
                        timeout=15,
                    ).json()
                    top = (rec.get("data") or [{}])[0]
                    if top.get("id"):
                        print(f"[OK] Container already PUBLISHED on Instagram (media_id={top['id']}).")
                        return str(top["id"]), ""
            except Exception:
                pass

            retryable = is_trans or err_sub in (2207085, 2207027, 2207032, 2207050) or err_code in (-1, 1, 2, 9007)
            if retryable and wait_s > 0:
                print(f"[IG] Retrying media_publish for {container_id} in {wait_s}s...")
                time.sleep(wait_s)
                continue
            return "", last_msg
        except Exception as exc:
            last_msg = f"media_publish error: {_redact(exc)}"
            print(f"[WARN] Instagram attempt {attempt}/{len(retry_waits)} {last_msg}")
            if wait_s > 0:
                time.sleep(wait_s)
                continue
            return "", last_msg
    return "", last_msg


def upload_instagram_reel(video_path: Path, caption: str, *, thumb_offset_ms: int = 0) -> str:
    """Stages and publishes an MP4 Reel via Instagram Graph API; returns media ID or '' on skip/error."""
    container_id, _ = stage_instagram_reel(video_path=video_path, caption=caption, thumb_offset_ms=thumb_offset_ms)
    if not container_id:
        return ""
    media_id, _ = publish_instagram_container(container_id)
    return media_id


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


def send_telegram_text(message: str) -> bool:
    """Best-effort short text alert to Telegram (used on atomic publish aborts/rollbacks)."""
    token = (os.environ.get("TELEGRAM_BOT_TOKEN") or "").strip()
    chat_id = (os.environ.get("TELEGRAM_CHAT_ID") or "").strip()
    if not (token and chat_id) or requests is None:
        return False
    try:
        resp = requests.post(
            f"https://api.telegram.org/bot{token}/sendMessage",
            data={"chat_id": chat_id, "text": _redact(message)[:4000]},
            timeout=20,
        )
        return bool(resp.ok)
    except Exception:
        return False


def publish_both_atomic(
    *,
    video_path: Path,
    title: str,
    description: str,
    tags: list[str],
    ig_caption: str,
    category_id: str = "20",
    thumb_offset_ms: int = 0,
) -> tuple[str, str]:
    """Two-phase atomic publish: NEVER makes either platform public unless BOTH YouTube and Instagram succeed.

    Phase 1: Stage & process Instagram Reels container (unpublished) until FINISHED.
    Phase 2: Upload YouTube Short as `private` (invisible to viewers).
    Phase 3: Publish Instagram container live; on failure, delete the staged private YouTube video and abort.
    Phase 4: Flip staged YouTube Short from `private` to `public`.
    """
    missing = [
        k for k in ("YT_CLIENT_ID", "YT_CLIENT_SECRET", "YT_REFRESH_TOKEN", "IG_ACCESS_TOKEN", "IG_USER_ID")
        if not (os.environ.get(k) or "").strip()
    ]
    if missing:
        raise RuntimeError(
            f"Atomic dual-platform publish aborted: missing credentials ({', '.join(missing)}). "
            "Neither YouTube nor Instagram was touched."
        )

    # Phase 1: Stage & verify Instagram Reels container BEFORE touching YouTube!
    print("[ATOMIC 1/4] Staging & processing Instagram Reels container (unpublished)...")
    if int(thumb_offset_ms or 0) > 0:
        container_id, ig_err = stage_instagram_reel(
            video_path=video_path, caption=ig_caption, thumb_offset_ms=int(thumb_offset_ms),
        )
    else:
        container_id, ig_err = stage_instagram_reel(video_path=video_path, caption=ig_caption)
    if not container_id:
        raise RuntimeError(f"Instagram staging failed ({ig_err}); aborted BEFORE uploading to YouTube.")

    # Phase 2: Upload YouTube Short strictly as `private` (not public yet).
    print("[ATOMIC 2/4] Uploading YouTube Short as PRIVATE (staged)...")
    try:
        yt_id = upload_youtube_short(
            video_path=video_path,
            title=title,
            description=description,
            tags=tags,
            category_id=category_id,
            privacy_status="private",
        )
    except Exception as exc:
        raise RuntimeError(
            f"YouTube staging upload failed ({_redact(exc)}); Instagram container {container_id} left UNPUBLISHED."
        ) from exc

    # Phase 3: Commit Instagram container live. If this fails, roll back by deleting the staged private YT Short!
    print(f"[ATOMIC 3/4] Publishing staged Instagram container {container_id}...")
    ig_id, pub_err = publish_instagram_container(container_id)
    if not ig_id:
        print(f"[ROLLBACK] Instagram publish failed ({pub_err}); deleting staged private YouTube Short {yt_id}...", file=sys.stderr)
        deleted = delete_youtube_video(yt_id)
        rb_note = "deleted staged private YT Short" if deleted else f"YT Short {yt_id} remains PRIVATE (delete manually)"
        raise RuntimeError(f"Instagram publish failed ({pub_err}); rolled back ({rb_note}).")

    # Phase 4: Flip staged YouTube Short from `private` to `public`!
    print(f"[ATOMIC 4/4] Flipping YouTube Short {yt_id} from PRIVATE -> PUBLIC...")
    try:
        set_youtube_privacy(yt_id, "public")
    except Exception as exc:
        raise RuntimeError(
            f"CRITICAL: Instagram Reel {ig_id} published, but flipping YouTube Short {yt_id} to PUBLIC failed "
            f"({_redact(exc)}). Flip {yt_id} to public manually in YouTube Studio."
        ) from exc

    print(f"[OK] Atomic dual-platform release COMPLETE! YT=https://youtube.com/shorts/{yt_id} | IG={ig_id}")
    return yt_id, ig_id


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Publish Comment Civilization Short to YouTube & Instagram.")
    parser.add_argument("--state", default=str(DEFAULT_STATE_PATH), help="Path to world_state.json")
    parser.add_argument("--plan", default=str(DEFAULT_PLAN_PATH), help="Path to episode_plan.json")
    parser.add_argument("--video", default=str(DEFAULT_VIDEO_PATH), help="Path to output/short.mp4")
    parser.add_argument("--dry-run", action="store_true", help="Skip upload & state mutation")
    parser.add_argument("--instagram-only", action="store_true", help="One-shot backfill: upload to Instagram only & preserve existing youtube_id in world_state.json")
    parser.add_argument("--container-id", default="", help="Optional existing FINISHED Instagram container ID to publish directly with --instagram-only")
    args = parser.parse_args(argv)

    env_dry = (os.environ.get("DRY_RUN") or "").strip().lower() in ("1", "true", "yes")
    dry_run = bool(args.dry_run or env_dry)
    existing_container = str(args.container_id or "").strip()

    video_path = _safe_path(Path(args.video))
    if not (args.instagram_only and existing_container):
        if not video_path.is_file() or video_path.stat().st_size <= 0:
            print(f"[ERROR] Rendered video not found or empty: {video_path}", file=sys.stderr)
            return 1

    plan = load_json(Path(args.plan)) if Path(args.plan).is_file() else {}
    size_mb = (video_path.stat().st_size / (1024 * 1024)) if video_path.is_file() else 0.0
    state_path = Path(args.state)
    state = load_json(state_path)
    day_num = int(plan.get("day") or state.get("day") or 1)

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

    ig_caption = str(plan.get("instagram_caption") or plan.get("title") or f"Day {day_num} — Comment Civilization! Comment to join tomorrow's episode. #commentcivilization #reels")
    thumb_offset_ms = max(0, int(plan.get("thumb_offset_ms") or 0))
    published = state.setdefault("published_videos", [])

    if args.instagram_only:
        if existing_container:
            if not _SAFE_IG_ID.match(existing_container):
                print("[ERROR] Invalid --container-id format.", file=sys.stderr)
                return 1
            print(f"[BACKFILL] Publishing already-staged Instagram container {existing_container} for Day {day_num}...")
            instagram_id, _ = publish_instagram_container(existing_container, settle_seconds=0.0)
        else:
            print(f"[BACKFILL] Uploading Day {day_num} to Instagram ONLY (preserving existing YouTube ID)...")
            instagram_id = upload_instagram_reel(video_path=video_path, caption=ig_caption, thumb_offset_ms=thumb_offset_ms)
        if not instagram_id:
            msg = f"⚠️ Comment Civilization Day {day_num} Instagram backfill FAILED. Check GitHub Actions logs."
            send_telegram_text(msg)
            return 1
        existing_yt = ""
        for entry in published:
            if isinstance(entry, dict) and int(entry.get("day", -1)) == day_num:
                existing_yt = str(entry.get("youtube_id") or "")
                break
        record = {
            "day": day_num,
            "youtube_id": existing_yt,
            "instagram_id": instagram_id,
            "date": str(plan.get("date_utc") or dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d")),
        }
        published[:] = [p for p in published if not (isinstance(p, dict) and int(p.get("day", -1)) == day_num)]
        published.append(record)
        save_json_atomic(state_path, state)
        print(f"[OK] Linked Instagram Reel {instagram_id} to Day {day_num} in state/world_state.json (yt={existing_yt or 'none'}).")
        send_telegram_text(
            f"✅ Instagram Reel backfill LIVE — Day {day_num}!\n"
            f"Instagram media_id: {instagram_id}\n"
            + (f"YouTube: https://youtube.com/shorts/{existing_yt}" if existing_yt else "")
        )
        return 0

    try:
        youtube_id, instagram_id = publish_both_atomic(
            video_path=video_path,
            title=str(plan.get("title") or f"Day {day_num} Comment Civilization #Shorts"),
            description=str(plan.get("youtube_description") or ""),
            tags=list(plan.get("tags") or []),
            ig_caption=ig_caption,
            category_id="20",
            thumb_offset_ms=thumb_offset_ms,
        )
    except Exception as exc:
        err_msg = _redact(exc)
        print(f"[ERROR] {err_msg}", file=sys.stderr)
        print("[ERROR] Atomic publish guard triggered; state/world_state.json NOT updated.", file=sys.stderr)
        send_telegram_text(
            f"🛑 Comment Civilization Day {day_num} publish ABORTED (all-or-nothing guard):\n{err_msg}"
        )
        return 1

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
    print(f"[OK] Recorded Day {day_num} in state/world_state.json (yt={youtube_id}, ig={instagram_id}).")

    tg_live = (
        f"✅ Comment Civilization — Day {day_num} ({plan.get('year_label')} — {plan.get('era')})\n"
        f"{plan.get('title', '')}\n"
        f"YouTube: https://youtube.com/shorts/{youtube_id}\n"
        f"Instagram media_id: {instagram_id}"
    )
    send_telegram_preview(video_path, tg_live, filename=f"comment_civ_day{day_num}.mp4")
    return 0


if __name__ == "__main__":
    sys.exit(main())
