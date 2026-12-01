# Comment Civilization (`@CommentCiv`)

100% automated, zero-cost, daily **9:16 vertical (1080×1920, 30 FPS)** YouTube Shorts & Instagram Reels pipeline where **every viewer comment spawns or evolves a real citizen** inside a persistent 100-day civilization spanning from the **Stone Age (10,000 BC)** to the **Space Age**.

Runs completely headless on **GitHub Actions `ubuntu-latest`** (2-core CPU, no GPU, zero paid APIs, under 6 minutes per run).

---

## How the Civilization Works

| Mechanic | Rule |
| --- | --- |
| **New Commenter** | Spawns the next numbered citizen (`Citizen #N`) with a starter Level 1 **Hut** on an open map plot. |
| **Returning Commenter** | `+1` streak, `+1` total comment, **`+10` gold**, and restores ruined buildings to `active`. |
| **Building Upgrades** | Every **30 gold** upgrades the plot: `1 = Hut` → `2 = House` → `3 = Manor` → `4 = Tower`. |
| **Referral Bonus** | Commenting `invited by @Name` awards **`+50` gold** to **both** the inviter and the new citizen (instant Level 2 upgrade!). |
| **Tech Votes** | Daily binary hashtag poll (e.g. `#FARM` vs `#FORT`) builds a permanent city district and unlocks tomorrow's vote. |
| **Eras & Dynasties** | 100-day season: Stone Age (`+700 yrs/day`), Bronze & Iron (`+175`), Medieval & Renaissance (`+50`), Industrial & Modern (`+9`), Space Age (`+100`). Every `>= 30` years advances `dynasty_gen`. |
| **Top 3 Monuments** | Top 3 citizens (`total_comments + gold`) own permanent plaza landmarks: **Great Statue**, **Grand Hospital**, and **Great Fountain**. |
| **Great Works** | One active high-streak citizen each day achieves an era-specific historical breakthrough. |
| **Weekly Disasters** | Every **7th day** triggers an era disaster (Ice Storm, Raid, Shadow Plague, Superstorm, Solar Flare). Recent commenters earn a **Hero badge**; citizens inactive `>= 10` days decay to `ruined`. |

---

## Repository Structure

```text
.
├── .github/workflows/daily_civ.yml   # Daily 13:30 UTC (7:00 PM IST) runner + manual dry-run dispatch
├── assets/sfx/                       # Royalty-free procedural WAV SFX (pop, whoosh, level_up, disaster_rumble)
├── scripts/
│   ├── fetch_comments.py             # YouTube Data API v3 + Instagram Graph API comment ingestor & --mock mode
│   ├── sim_engine.py                 # 100-day era simulation, votes, disasters, monuments, script & camera planner
│   ├── render_video.py               # Golden-hour 2.5D isometric renderer, edge-tts captions & FFmpeg pipe mixer
│   └── publish.py                    # YouTube Shorts + Instagram Reels resumable uploader & state recorder
├── state/world_state.json            # Persistent world database (committed back to main after live publishes)
├── requirements.txt
└── README.md
```

---

## GitHub Secrets Setup

In your GitHub repository, navigate to **Settings → Secrets and variables → Actions → New repository secret** and add:

### Required for YouTube Shorts (Comments + Uploads)
| Secret | Description |
| --- | --- |
| `YT_CLIENT_ID` | Google Cloud OAuth 2.0 Desktop/Web Client ID with **YouTube Data API v3** enabled |
| `YT_CLIENT_SECRET` | Matching OAuth 2.0 Client Secret |
| `YT_REFRESH_TOKEN` | Long-lived OAuth refresh token authorized with `https://www.googleapis.com/auth/youtube.upload` and `https://www.googleapis.com/auth/youtube.force-ssl` (needed to read `commentThreads.list`) |

> **Generating `YT_REFRESH_TOKEN` locally:** Create an OAuth 2.0 Desktop Client in Google Cloud Console, enable **YouTube Data API v3**, add your Google account as a test user (or publish the consent screen so refresh tokens don't expire after 7 days), and run an InstalledAppFlow with scopes:
> - `https://www.googleapis.com/auth/youtube.upload`
> - `https://www.googleapis.com/auth/youtube.force-ssl`

### Optional for Instagram Reels (Comments + Uploads)
If omitted or expired, the pipeline logs a warning and continues smoothly with YouTube only.

| Secret | Description |
| --- | --- |
| `IG_USER_ID` | Numeric Instagram Business/Creator Account ID (`178414...`) linked to a Facebook Page |
| `IG_ACCESS_TOKEN` | Permanent/long-lived Facebook Page / Instagram Graph API access token with `instagram_basic`, `instagram_content_publish`, and `instagram_manage_comments` permissions |

### Optional for Telegram Video Previews
If configured, every dry-run preview and live episode video (`output/short.mp4`) is sent straight to your Telegram chat.

| Secret | Description |
| --- | --- |
| `TELEGRAM_BOT_TOKEN` | Telegram Bot token from `@BotFather` |
| `TELEGRAM_CHAT_ID` | Destination numeric chat/user/group ID or `@channel` handle |

---

## Running Manually on GitHub Actions

1. Open the **Actions** tab → **Daily Comment Civilization**.
2. Click **Run workflow**:
   - `dry_run`: `true` (default) skips uploading and does **not** commit `state/world_state.json`. Set to `false` to publish live.
   - `use_mock_comments`: `true` injects 15 realistic mock comments (returning citizens, referrals, and votes) for testing.
3. Download the **`comment-civ-short`** artifact (retained 3 days) to preview `output/short.mp4` and `tmp/episode_plan.json`.

---

## Running Locally

Requires **Python 3.11** and **`ffmpeg`** on your `PATH`.

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

# Test the entire pipeline end-to-end with 15 mock comments (no API keys needed)
python scripts/fetch_comments.py --mock
python scripts/sim_engine.py
python scripts/render_video.py
DRY_RUN=true python scripts/publish.py

# Inspect rendered video
ffprobe -v error -show_entries format=duration:stream=codec_type,codec_name,width,height,r_frame_rate -of default=noprint_wrappers=1 output/short.mp4
```

> Reset `state/world_state.json` via `git checkout -- state/world_state.json` after local mock tests before publishing Day 1 live.
