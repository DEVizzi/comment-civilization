# Comment Civilization (`@CommentCiv`) — Complete World Engine, Economy & Roadmap Specification

> **Document Purpose:** This is the complete, code-accurate technical and game-design reference for **Comment Civilization** as of commit `5859ebf` (`main`). It explains **every single mechanic currently implemented** (exact formulas, thresholds, rules, edge cases, and visuals), **what is currently narrative/cosmetic-only**, **known balance gaps & discrepancies**, and **our future roadmap**.
>
> **How to Use This Doc:** Hand this file to a game designer (or refinement pass) to redesign the **economy, gold sinks, building tiers, statue/monument ownership, war/trade/factions, jobs, disasters, eras (Weeks 3–7), and season rollover**. Section 13 includes a ready-to-fill refinement checklist and spec template to bring back for implementation.

---

## Table of Contents

1. [System Overview & Hard Constraints](#1-system-overview--hard-constraints)
2. [World State Data Model (`world_state.json`)](#2-world-state-data-model-world_statejson)
3. [Comment Ingestion, Identity & Anti-Spam](#3-comment-ingestion-identity--anti-spam)
4. [Gold Economy (Exact Formulas & Why Some People Are Richer)](#4-gold-economy-exact-formulas--why-some-people-are-richer)
5. [Buildings, Home Levels, Upgrades & Plot Placement](#5-buildings-home-levels-upgrades--plot-placement)
6. [Rankings, Statues, Monuments & Great Works](#6-rankings-statues-monuments--great-works)
7. [Streaks, Dynasty Generations, Jobs & Prestige Badges](#7-streaks-dynasty-generations-jobs--prestige-badges)
8. [Binary Hashtag Voting & Districts](#8-binary-hashtag-voting--districts)
9. [Disasters, Crises & Survival Loop](#9-disasters-crises--survival-loop)
10. [49-Day Timeline, 7 Eras, Tech Unlocks & Forever Season Rollover](#10-49-day-timeline-7-eras-tech-unlocks--forever-season-rollover)
11. [Visual World, Wildlife, Camera, Spotlights & Audio](#11-visual-world-wildlife-camera-spotlights--audio)
12. [Implementation Status & Future Roadmap](#12-implementation-status--future-roadmap)
13. [Known Gaps, Balance Weaknesses & Refinement Spec Template](#13-known-gaps-balance-weaknesses--refinement-spec-template)

---

## 1. System Overview & Hard Constraints

Every real-world day, an automated GitHub Actions workflow (`.github/workflows/daily_civ.yml`, scheduled at **13:30 UTC / 7:00 PM IST**) polls comments from recent YouTube Shorts and Instagram Reels, updates a persistent JSON world (`state/world_state.json`), simulates one in-game day, procedurally renders a **22–28 second vertical 9:16 Short/Reel (`1080×1920 @ 30 FPS`, H.264 + AAC)**, publishes it, and commits the updated state back to `main`.

```mermaid
flowchart LR
    YT["YouTube Shorts\n(last 3 videos, ≤300/vid)"] --> FC["scripts/fetch_comments.py"]
    IG["Instagram Reels\n(last 3 reels, ≤100/reel)"] --> FC
    WS[("state/world_state.json")] <--> FC
    FC --> EV["tmp/daily_events.json"]
    EV --> SE["scripts/sim_engine.py"]
    WS <--> SE
    SE --> EP["tmp/episode_plan.json"]
    EP --> RV["scripts/render_video.py"]
    WS --> RV
    RV --> MP4["output/short.mp4\n+ snapshots & timelapse PNGs"]
    MP4 --> PUB["scripts/publish.py\n(YouTube + Instagram + Telegram)"]
```

### Non-Negotiable Technical Constraints (Keep in Mind During Redesign)
- **Zero-cost, CPU-only runtime:** GitHub Actions `ubuntu-latest` runner; **Python 3.11 + Pillow + NumPy + `edge-tts` + FFmpeg**. No GPU, no Unity/Godot, no paid databases, no external image asset packs (all art is 100% procedural Python).
- **Render speed budget:** Each episode should render in **~40–90 seconds** on CPU (workflow timeout: `10 min` daily / `45 min` batch).
- **Video format & length:** `1080×1920`, `30 FPS`, **`22–30 seconds`** (hard Shorts/Reels retention sweet spot; narration ~**60–80 words** spoken at `+15%` rate).
- **File size cap:** Must stay safely **under `50 MB`** (Telegram Bot API upload limit). Current H.264 VBV cap (`-crf 21 -maxrate 10M -bufsize 18M`) keeps 4,100-citizen videos at `25–30 MB` and Day 1–8 videos at `5–16 MB`.
- **Viewer readability limit:** Viewers watch on a phone screen for ~25 seconds. Any new economy/war/faction mechanic must be **visually legible at a glance** and **explainable in 1–2 spoken sentences**.
- **State storage:** Single flat JSON file (`state/world_state.json`) committed in Git — keep per-citizen fields compact so `5,000–20,000` citizens stay fast and small.

---

## 2. World State Data Model (`world_state.json`)

Live repository state currently starts clean at **Season 1, Day 0 (`0` citizens)**.

### 2.1 Top-Level Fields
| Field | Type | Initial Value | Resets on Season Rollover (Day 49 → S+1)? | Notes |
| :--- | :--- | :--- | :--- | :--- |
| `season` | `int` | `1` | Increments (`+1`) | Infinite multi-season counter |
| `season_name` | `str` | `"Earth"` | Rotates biome | Cycles 5 seasonal biomes |
| `day` | `int` | `0` | Resets to `0` (then Day 1) | `1..49` within each season |
| `era_index` | `int` | `0` | Resets to `0` | `0..6` (`(day - 1) // 7`) |
| `year` | `int` | `-10000` | Resets to biome `start_year` | Negative = BC, positive = AD |
| `era` | `str` | `"Cave Era"` | Resets to `"Cave Era"` | One of 7 eras |
| `total_population` | `int` | `0` | Set to surviving founders | `len(citizens)` |
| `next_citizen_id` | `int` | `1` | **KEPT** (monotonic forever) | Unique `#ID` never reused |
| `dynasty_year_bank` | `int` | `0` | Resets to `0` | Accumulates years toward `30` |
| `unlocked_techs` | `list[str]` | `[]` | Resets to `[]` | Daily unlocks (e.g. `fire`, `dog_tamed`, `huts`) |
| `hall_of_fame` | `list[dict]` | `[]` | **KEPT forever** | `{season, season_name, top_3: [names]}` |
| `day1_snapshot_path` | `str` | `"state/snapshots/s1_day1.png"` | Updates to `s{new}_day1.png` | Used for Day 4+ Flashback PiP |
| `active_vote` | `dict` | `#FARM` vs `#FORT` | Resets to `#FARM` vs `#FORT` | `{prompt, option_a, option_b, votes_a, votes_b}` |
| `citizens` | `dict[key, dict]` | `{}` | Pruned to active Week-7 founders | Keyed by `"{platform}:{norm_uid}"` |
| `monuments` | `list[dict]` | `[]` | Reset to `emperor_landing` only | `{slot, kind, name, honoree, x, y, era_built}` |
| `districts` | `list[dict]` | `[]` | Resets to `[]` | Built by winning hashtag votes |
| `great_works` | `list[dict]` | `[]` | Resets to `[]` | Capped to last `120` entries |
| `disasters` | `list[dict]` | `[]` | Resets to `[]` | Historical disaster records |
| `seen_video_users` | `dict[vid, list]` | `{}` | **KEPT** (trimmed to last `12` videos) | Per-video dedupe map |
| `published_videos` | `list[dict]` | `[]` | **KEPT** | `{day, youtube_id, instagram_id, date}` |

### 2.2 Per-Citizen Fields (`citizens["yt:UC..." | "ig:username"]`)
| Field | Type | On Spawn | Resets on Season Rollover? | Used For |
| :--- | :--- | :--- | :--- | :--- |
| `id` | `int` | `next_citizen_id` | **KEPT** | Permanent `#ID`, job assignment, tie-breaker, deterministic look |
| `display_name` | `str` | Sanitized `≤14` chars | **KEPT** | Nameplates, monuments, narration |
| `platform` | `str` | `"yt"` or `"ig"` | **KEPT** | Source platform |
| `dynasty_gen` | `int` | `1` | **KEPT** | Shown as `Gen N` on nameplate (Day 2+) |
| `streak` | `int` | `1` | **KEPT** | Veteran cape (`≥3`), Great Work priority, rank tie-breaker |
| `total_comments` | `int` | `1` | **KEPT** *(note quirk in §13)* | Ranking score (`total_comments + gold`) & tie-breaker |
| `gold` | `int` | `0` *(+50 if referred)* | **Resets to `0`** | Building level (`1 + gold // 30`) & ranking score |
| `job` | `str` | Round-robin by `id` | **KEPT** | Chibi tunic color, held prop, speech bubble icon *(cosmetic)* |
| `x`, `y` | `int` | `_find_open_plot()` | **KEPT** | Fixed map coordinate (`0..2400`) |
| `building_level` | `int` | `1` *(2 if referred)* | **Resets to `1`** | House tier `1..4` |
| `building_name` | `str` | `"{Name}'s Hut"` | Reset to `"{Name}'s Shelter"` | Stored metadata & upgrade events |
| `last_seen_day` | `int` | Current day | Reset to `1` | Disaster survival / ruin threshold & rollover cutoff |
| `referrals_count` | `int` | `0` | **KEPT** | Count of newcomers who cited `invited by @Name` |
| `status` | `str` | `"active"` | Reset to `"active"` | `"active"` or `"ruined"` |
| `hero_badges` | `int` | `0` | **KEPT** | Earned on disasters; grants VIP nameplate & crown bubble |
| `is_og` | `bool` | `True` if `day ≤ 7` | Set to `True` for carried founders | Grants permanent `[OG]` / `[S1 OG]` badge |
| `seasons_survived` | `int` | `1` | Increments (`+1`) | Multi-season veteran counter |
| `legacy_badges` | `list[str]` | `["S1 OG"]` if OG | **KEPT** + adds `"S{new} OG"` / `"S{old} EMPEROR"` | Permanent nameplate badge prestige |

---

## 3. Comment Ingestion, Identity & Anti-Spam

Implemented in `scripts/fetch_comments.py`.

1. **Polling Window:**
   - Reads the **last 3 published videos** from `published_videos`.
   - **YouTube Data API v3:** Up to **300 top-level comments per video** (replies are NOT fetched).
   - **Instagram Graph API:** Up to **100 comments per reel** across up to 3 reels. (If IG credentials are missing or fail, skips gracefully and continues with YouTube only.)
2. **User Identity (`user_key`):**
   - Format: `yt:{authorChannelId}` (falls back to normalized author name) or `ig:{normalized_username}`.
   - **Important:** YouTube and Instagram are **separate keys**. A viewer who comments on both YouTube and Instagram spawns **two separate citizens**.
3. **Spam & Empty Filter (`is_spam_or_empty`):**
   - Rejects comments that are empty/whitespace, contain no alphanumeric `[A-Za-z0-9]` characters (emoji-only comments are rejected!), exceed **1,200 characters**, contain **10+ repeated characters** (`(.)\1{9,}`), or match URL/scam patterns (`http`, `www.`, `.com/.net/.org/.io/.gg/.xyz/.ru/.ly/.me/.tv/.co/.app/.link/.site`, `t.me`, `wa.me`, `telegram`, `whatsapp`, `crypto profit`, `free robux`, `subscribe back`, `check my profile`).
4. **Display Name Sanitization (`sanitize_display_name`):**
   - Unicode NFKD → ASCII-only (strips emojis/non-Latin scripts), strips leading `@`, keeps only `[A-Za-z0-9 ]`, collapses spaces, truncates to **14 characters**. If fewer than 2 non-space characters remain, becomes `Citizen{id}`.
5. **Deduplication (`seen_video_users`):**
   - Enforces **max 1 qualifying comment per `user_key` per `video_key`**.
   - **Important:** Deduplication is **per video, NOT per day**. Because the last 3 videos are scanned every run, commenting on 3 different recent videos counts as **3 separate qualifying comments**!
   - `seen_video_users` keeps only the **12 most recent video keys** to keep JSON compact.

---

## 4. Gold Economy (Exact Formulas & Why Some People Are Richer)

### 4.1 Every Single Way Gold Is Earned (Complete List)
There are currently **only 3 ways** to gain gold in the entire engine:

| Action | Trigger Condition | Gold Awarded | Who Gets It | Code Location |
| :--- | :--- | :---: | :--- | :--- |
| **First-ever comment (Spawn)** | `user_key` not yet in `citizens` | **`+0 gold`** | New citizen | `fetch_comments.py:552` |
| **Returning comment** | Existing `user_key` comments on a new `video_key` (not yet in `seen_video_users[video_key]`) | **`+10 gold`** | Commenter | `fetch_comments.py:583` |
| **Referral (`invited by @Name`)** | **New citizen's first comment only** matches `\binvited\s+by\s+@?([A-Za-z0-9_.-]{2,30})\b` (case-insensitive) and matches an existing citizen (not self) | **`+50 gold` each** | **BOTH** the inviter **AND** the new invitee | `fetch_comments.py:611-655` |
| **Day 5 Wheel Global Bonus** | Once per season when `day == 5` and `"wheel"` unlocks | **`+15 gold`** | Every citizen with `status == "active"` | `sim_engine.py:635-640` |

### 4.2 Every Way Gold Is Spent or Lost
- **Spent on upgrades?** **NO.** Upgrades trigger automatically as cumulative thresholds (`30 / 60 / 90`); your gold balance is **NOT deducted** when your house upgrades!
- **Taxed, traded, stolen, or lost in disasters?** **NO.**
- **When does gold reset?** **ONLY at Season Rollover** (after Day 49 → Season `N+1` Day 1), when surviving founders' `gold` resets to **`0`**.

### 4.3 Referral Matching Edge Cases
- Only works when `is_new == True` (an existing citizen cannot retroactively claim `invited by @Name`).
- Self-referrals are blocked (`exclude_key=user_key`).
- Lookup compares lowercased alphanumeric-only string (`_normalize_handle`) against existing citizens' `display_name` or raw `user_id` — **first match in dict order wins** if two people share a name.
- **No referral cap per inviter:** A single popular citizen or creator friend can earn unlimited `+50g` bonuses (e.g., 10 referrals = **`+500 gold`** in a single day!).
- **Order-dependent within a single batch:** If Alice and Bob both join on the same day and Bob's comment appears *after* Alice's saying `invited by @Alice`, it succeeds; if Bob's comment is processed *before* Alice's, lookup returns `None` and neither gets the `+50g`.

### 4.4 Worked Examples — Why a Few Citizens Have Way More Gold & Bigger Homes

#### Example A: Real Live Viewer Comparison (Over 8 Days)
| Viewer Type | Behavior (Days 1–8) | Total Gold | Building Level | Rank Score (`comments + gold`) |
| :--- | :--- | :---: | :---: | :---: |
| **One-time commenter** | Comments once on Day 4 | `0g` *(or `15g` if active on Day 5)* | **L1 Hut** | `1` *(or `16`)* |
| **Referred newcomer** | Joins Day 4 writing `invited by @Rahul` | **`50g`** immediately (+15g Day 5 = `65g`) | **L2 House on Day 1 → L3 Manor on Day 5!** | `51` → `66` |
| **Loyal daily solo fan** | Comments once/day on Days 1–8 (no referrals) | `0 + 7×10 + 15 =` **`85g`** | **L3 Manor** *(still not L4!)* | `93` |
| **Multi-video commenter** | Comments on 2 videos/day across Days 2–8 | `0 + 13×10 + 15 =` **`145g`** | **L4 Tower** | `159` |
| **Early Founder w/ 4 referrals** | Joins Day 2, comments daily + 4 people write `invited by @Rahul` | `0 + 6×10 + 4×50 + 15 =` **`275g`** | **L4 Tower** *(way ahead on leaderboard!)* | `282` |

#### Example B: Why `Rahul`, `Maya`, `Kaito`, `Sofia`, `Liam`, `Aisha` Dominated Our 8-Day Preview Batch
In `scripts/test_batch_8days.py` (our synthetic preview simulator):
- Returning comments were weighted toward earlier IDs (`#1–#12` always returned every day, earning `+10g/day`).
- `#1–#3` (`Rahul`, `Maya`, `Kaito`) additionally posted a **second cross-video comment every day** (`_bonus` video = another `+10g/day`, so `+20g/day` total).
- On Day 2 and every subsequent day, **`1–6` new commenters** automatically included `invited by @{founder}` targeting citizens **`#1–#6`**, giving them **`+50g` per referral** (and instantly giving those referred newcomers `+50g` → **L2 House** on arrival!).
- Everyone present on **Day 5** got **`+15g`** (pushing any referred `50g` newcomer immediately to `65g` → **L3 Manor**, and `75g+` founders to `90g+` → **L4 Tower**!).

That is why you saw a handful of giant **L4 Stone Watchtowers / Bronze Obelisk Towers** right beside **L1 Hide Teepees / Clay Huts**!

---

## 5. Buildings, Home Levels, Upgrades & Plot Placement

### 5.1 Upgrade Formula (`fetch_comments.py:183-185`)
```python
building_level = max(1, min(4, 1 + max(0, gold) // 30))
```

| Level | Gold Required | Stored Generic Title | Cave Era *(Days 1–7)* | Bronze Age *(Days 8–14)* | Classical Age *(Days 15–21)* | Medieval Age *(Days 22–28)* | Industrial Age *(Days 29–35)* | Modern Age *(Days 36–42)* | Space Age *(Days 43–49)* |
| :---: | :---: | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **1** | `0 – 29g` | Hut | Hide Teepee *(wooden hut)* | Clay Hut | Marble Home | Cottage | Brick House | Studio Home | Biodome |
| **2** | `30 – 59g` | House | Mud-Thatch Hut | Clay Home | Villa | Timber House | Townhouse | Apartment | Solar Villa |
| **3** | `60 – 89g` | Manor | Timber Longhouse | Courtyard Villa | Colonnade Manor | Guild Manor | Factory Manor | Tech Campus | Arcology |
| **4** | **`90g+` (MAX)** | Tower | Stone Watchtower *(w/ fire brazier)* | Obelisk Tower *(gold pyramid cap)* | Marble Tower | Stone Castle *(keep + flag)* | Clock Tower *(skyscraper)* | Skyscraper *(antenna)* | Neon Tower *(halo + spire)* |

- **No Level 5+:** Once a citizen hits **`90 gold`**, there are no further building upgrades (someone with `90g` and someone with `2,000g` own the exact same Level 4 Tower sprite).
- **Visibility gating (Week 1):** On **Days 1–3**, citizens earn gold and `building_level` still increments in JSON, **but NO buildings are drawn on the map** (everyone gathers around the bare cave/campfire). On **Day 4 (`huts` unlocked)**, all personal homes appear at once at their earned levels!
- **Pop-in animation:** Newly spawned and upgraded buildings play a **`0.40s` elastic pop-in** (`0.2 → 1.15 → 1.0`) with an expanding golden blueprint ring, 8 sparkle particles, and a floating `LVL N ▲` label when zoomed in (`zoom > 1.35`). Up to **32 prioritized plots** animate per episode on high-pop days to stay fast on CPU.
- **Ruined state:** If a citizen's `status == "ruined"`, their building renders as grey rubble regardless of `building_level`. Their **gold and `building_level` are NOT lost** — commenting **once** immediately restores `status = "active"` at their full previous tower level (plus `+10g`)!

### 5.2 Plot Placement (`_find_open_plot` in `fetch_comments.py`)
- Map canvas is **`2400 × 2400` px**; central plaza is **`(1200, 1200)`**; Original Cave is **`(1200, 1075)`**.
- Plots are assigned permanently on spawn using a **golden-angle spiral** (`angle = idx × 2.39996 rad + 0.42`, starting radius `278px`) backed by an **O(1) spatial hash grid**.
- Earlier commenters naturally get the **prime inner-ring real estate** closest to the central plaza and monuments!
- **Exclusions enforced:**
  - Plaza circle: radius **`270px`** around `(1200, 1200)`
  - Original Cave circle: radius **`188px`** (`168px` in tight megacity fallback) around `(1200, 1075)`
  - 4 Cardinal Avenues: `|x - 1200| < 82` or `|y - 1200| < 82`
  - Reserved monument anchor points (`top_1..3`, `pop_10`, `emperor_landing`)
  - 6 scenic quadrant district pads (`radius 170px`)
  - Southern meandering river: `y <= river_center_y(x) - 165` where `river_center_y(x) = 1965 - 0.095*(x - 1200) + 88*sin(x / 340)`
- **Adaptive density scaling:** Steps down minimum plot-to-plot spacing automatically as population grows (`134 → 108 → 86 → 64 → 48 → 36 → 28 → 22 → 16 px`). Verified up to **4,100 citizens**.

---

## 6. Rankings, Statues, Monuments & Great Works

### 6.1 Citizen Leaderboard Formula (`sim_engine.py:363-374`)
Every day, all citizens are sorted **descending** by this exact 4-tuple:

```python
score_tuple = (
    total_comments + gold,   # 1. Primary score (~91-98% dominated by gold!)
    total_comments,          # 2. Tie-breaker 1: lifetime comments
    streak,                  # 3. Tie-breaker 2: lifetime streak counter
    -id,                     # 4. Tie-breaker 3: earlier citizen #ID wins!
)
```

> **Key Insight:** Because a returning comment adds `+1` to `total_comments` and **`+10`** to `gold` (`+11` score), while a single referral adds **`+50`** to `gold` (`+50` score), **one referral is worth ~4.5 returning comments** in leaderboard rank.

### 6.2 How Statues & Monuments Are Awarded (Dynamic vs. Permanent!)
Monuments are hidden during bare cave **Days 1–3** and unlock starting **Day 4** (`has_huts = True`).

| Monument Slot | Position `(x, y)` | Dist. from Cave | Unlocked | Ownership Type | Who Gets Named On It? |
| :--- | :---: | :---: | :---: | :--- | :--- |
| **`top_1`** (`statue`) | `(1200, 800)` | `275px` N | Day 4 | **DYNAMIC** *(transfers!)* | Current **`#1` ranked citizen** (`"{Title} of {Name}"`) |
| **`top_2`** (`hospital`) | `(1435, 1210)` | `271px` SE | Day 4 | **DYNAMIC** *(transfers!)* | Current **`#2` ranked citizen** (`"{Title} of {Name}"`) |
| **`top_3`** (`fountain`) | `(965, 1210)` | `271px` SW | Day 4 | **DYNAMIC** *(transfers!)* | Current **`#3` ranked citizen** (`"{Title} of {Name}"`) |
| **`great_wonder`** (`statue`) | `(1200, 1555)` | `480px` S | Day 12 | **DYNAMIC** *(transfers!)* | Current **Top 3 combined** (`"Great Wonder (A/B/C)"`) |
| **`pop_10`** (`library`) | `(1200, 1410)` | `335px` S | Day 4 + Pop ≥ 10 | **City-wide** | `"{pop} Citizens"` (not an individual) |
| **`pop_25`** (`forum`) | `(865, 990)` | `346px` NW | Day 4 + Pop ≥ 25 | **City-wide** | `"{pop} Citizens"` |
| **`pop_50`** (`observatory`) | `(1535, 990)` | `346px` NE | Day 4 + Pop ≥ 50 | **City-wide** | `"{pop} Citizens"` |
| **`pop_100`** (`citadel`) | `(1535, 1410)` | `474px` SE | Day 4 + Pop ≥ 100 | **City-wide** | `"{pop} Citizens"` |
| **`pop_200`** (`monolith`) | `(865, 1410)` | `474px` SW | Day 4 + Pop ≥ 200 | **City-wide** | `"{pop} Citizens"` |
| **`original_cave`** | `(1200, 1075)` | `0px` (Center) | Day 7 | **PERMANENT** *(all season)* | `"THE ORIGINAL CAVE"` (`Season N Day 1`) |
| **`emperor_landing`** | `(1445, 980)` | `263px` ENE | Season 2+ Day 1 | **PERMANENT** *(next season)* | Previous Season's **`#1` Emperor** (`"{Name}'s Landing Pad"`) |

> **Important:** Right now, **`top_1`, `top_2`, `top_3`, and `great_wonder` are "king of the hill" thrones** — if Maya overtakes Rahul for `#1`, the `Sun Obelisk of Rahul` immediately renames to `Sun Obelisk of Maya`, and Rahul drops down to `Healing Temple of Rahul` (`top_2`). You **cannot buy** a personal statue with gold yet, and dethroned leaders don't keep a smaller historical statue.
>
> **Safety guard:** Both `sim_engine.py` and `render_video.py` (`_resolve_monument_pos`) enforce a **minimum `220px` clearance** around `(1200, 1075)` so no monument can ever cover `THE ORIGINAL CAVE`.

### 6.3 Era Monument Titles
| Slot / Kind | Cave Era | Bronze Age | Classical Age | Medieval Age | Industrial Age | Modern Age | Space Age |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `top_1` (`statue`) | Stone Monolith | Sun Obelisk | Marble Pillar | Great Statue | Bronze Statue | Glass Spire | Star Obelisk |
| `top_2` (`hospital`) | Shaman Tent | Healing Temple | Marble Bathhouse | Grand Hospital | Metro Hospital | Med Center | Bio-Med Dome |
| `top_3` (`fountain`) | Watering Hole | Stone Well | Aqueduct Basin | Great Fountain | Civic Fountain | Skyline Fountain | Hydro Fountain |
| `pop_10` (`library`) | Stone Circle | Grand Granary | Grand Library | Royal Archive | Central Library | Tech Museum | Quantum Archive |
| `pop_25` (`forum`) | Tribal Totem | Sun Plaza | Obsidian Forum* | Obsidian Forum* | Obsidian Forum* | Obsidian Forum* | Obsidian Forum* |
| `pop_50` (`observatory`) | Sun Stones | Star Ziggurat | Royal Observatory* | Royal Observatory* | Royal Observatory* | Royal Observatory* | Royal Observatory* |
| `pop_100` (`citadel`) | Elder Cairn | Bronze Citadel | Starlight Citadel* | Starlight Citadel* | Starlight Citadel* | Starlight Citadel* | Starlight Citadel* |
| `pop_200` (`monolith`) | Great Menhir | Great Obelisk | Eternal Monolith* | Eternal Monolith* | Eternal Monolith* | Eternal Monolith* | Eternal Monolith* |

*\*Falls back to default names in `POP_MILESTONES` (`sim_engine.py:250-256`) because era-specific overrides for `forum/observatory/citadel/monolith` are only defined for Cave Era and Bronze Age right now.*

### 6.4 Special Hardcoded Era Megastructures (Visual Landmarks)
Unlocked automatically by **day number** (or tech string), not by individual ownership or gold cost:
- **Day 8 (`bronze_docks`):** Wooden river docks & mooring piers with trade crates/amphorae flanking the central bridge.
- **Day 10 (`river_boats`):** 3 animated wooden sailboats with billowed sails gliding along the river.
- **Day 11 (`bronze_walls`):** Circular bronze-crested stone defensive wall ring (`radius = 490px`) with 4 cardinal gatehouses around the central city.
- **Day 16 (`aqueduct`):** Elevated white marble Aqueduct spanning the northern valley (`y = 485`) with turquoise water channel.
- **Day 17 (`colosseum`):** Grand Marble Colosseum amphitheater at `(1585, 1345)` (hides citizen plots within `140px`).
- **Day 49 (`is_season_finale`):** Animated Space Age multi-stage rocket liftoff at `(1385, 1085)` with exhaust smoke & flame plume.

### 6.5 Daily "Great Work" Selection (`sim_engine.py:730-766`)
One `active` citizen per day is credited with a historical achievement (e.g., *"sparked the First Fire"*, *"minted the First Gold Coin"*, *"built the Printing Press"*). Sorted descending by:
1. **Anti-repeat penalty:** `0` if they won **yesterday's** Great Work (when `pop > 1` and `day > 2`), else `1`.
2. **`streak`** (highest first)
3. **`total_comments + gold`**
4. **`-id`** (earliest citizen wins ties)

*(Note: Great Works grant a narration shoutout & flame speech bubble, and are recorded in `state["great_works"]`, but currently give **+0 gold** and **+0 score**.)*

### 6.6 Leader & Veteran Visual Status Flexes
- **`#1` Ranked Citizen:**
  - Pulsing golden ground aura ring + golden fill beneath their feet.
  - **Days 1–2:** Gold headband + carries glowing firebrand torch on Days 2–3.
  - **Day 3–7 (`Stone Age` + `clothes`):** 5-feather **Tribal Chief Headdress**.
  - **Day 8+ (all later eras):** 3-point **Gold Crown** with ruby gem.
  - **Day 3+ (`dog_tamed`):** Loyal **Chibi Tamed Wolf-Dog** (red leather collar, gleaming gold tag, wagging tail) permanently trots beside/behind `#1` across all eras!
- **Top 3 & Veterans (`rank in (1,2,3)` OR `streak >= 3` OR `building_level >= 3`):**
  - Rendered **12% larger** (`1.12×` scale).
  - Flowing **colored cape** starting Day 3 (`#1` gold, `#2` royal blue, `#3` crimson, other veterans deterministic palette).
- **`[OG]` Badge:** Gold `[OG]` suffix on nameplate during the season they joined (Days 1–7); upgrades to `[S1 OG]` in Season 2+ so original pioneers are distinguished forever.

---

## 7. Streaks, Dynasty Generations, Jobs & Prestige Badges

| Mechanic | Current Rule | Gameplay Effect | Known Quirk / Gap |
| :--- | :--- | :--- | :--- |
| **`streak`** | `1` on spawn; **`+1` on every returning comment** | Veteran cape (`≥3`), Great Work priority, rank tie-breaker #2 | **BUG/GAP:** Never resets when a viewer misses days! Currently `streak` is simply equal to `total_comments`. |
| **`dynasty_gen`** | `dynasty_year_bank += year_delta`. Whenever `≥ 30` years, every `active` existing citizen increments `dynasty_gen += 1` | Displayed as `• Gen N` on nameplates (Day 2+) | Increments **every single day** on Days 2–28 (`year_delta` is `950/360/190/180`), then every ~2 days in Industrial (`28`), every 3 days in Modern (`10`), every ~4 days in Space (`9`). Purely cosmetic — no heir names or generational buffs. |
| **`job`** | Assigned once at spawn: `pool[(id - 1) % len(pool)]` | Chibi tunic color, held tool/weapon prop (Day 4+), comic speech bubble icon | **100% cosmetic.** Never changes across eras, cannot be chosen by viewer comment (e.g., `#GUARD`, `#BUILDER`), and gives zero economic/combat bonus. |
| **`is_og` & `legacy_badges`** | Joining on Days 1–7 grants `is_og = True` + `"S{season} OG"`. `#1` on Day 49 earns `"S{season} EMPEROR"`. | Permanent gold `[OG]` / `[S1 OG]` nameplate badge & Season 2+ carryover | Pure prestige (no gold multiplier or voting power bonus). |
| **`hero_badges`** | `+1` whenever citizen is active on a disaster day (`commenters_today` or `last_seen >= day - 1`) | VIP nameplate priority + crown speech bubble | Gives **+0 gold**, **+0 score**, and is not visually shown as a badge number on nameplates. |

### Job Pools by Era (`fetch_comments.py:40-52`)
- **Cave Era:** `Forager`, `Builder`, `Guard`, `Farmer`
- **Bronze Age:** `Farmer`, `Builder`, `Guard`, `Scholar`
- **Classical Age:** `Scholar`, `Builder`, `Guard`, `Farmer`
- **Medieval Age:** `Farmer`, `Builder`, `Guard`, `Scholar`
- **Industrial Age:** `Engineer`, `Builder`, `Scholar`, `Guard`, `Farmer`
- **Modern / Space Age:** `Engineer`, `Scholar`, `Builder`, `Guard`

---

## 8. Binary Hashtag Voting & Districts

1. **Parsing (`fetch_comments.py:159-180`):**
   - Scans each qualifying comment for the two active tags (case-insensitive word-boundary match). If a user writes **both** tags, whichever appears **first** counts.
   - **Max 1 vote per unique `user_key` per daily cycle** (even if they comment on 3 different videos that day!).
   - Ties go to `option_a` (`votes_a >= votes_b`).
2. **Early Cave Deferral (Days 1–3):**
   - Votes cast on Days 1–3 are **accumulated and preserved** in `active_vote`, NOT consumed. They resolve for the first time on **Day 4** when `huts` unlock.
3. **Resolution (Day 4+):**
   - If `votes_a + votes_b > 0`, appends a new district to `state["districts"]` at `DISTRICT_SPOTS[len(districts) % 8]`, then rotates `active_vote` to the next pair in `VOTE_ROTATION_BY_ERA`.
   - **8 District Coordinates:** `(660, 920)`, `(1740, 920)`, `(660, 1480)`, `(1740, 1480)`, `(560, 620)`, `(1840, 620)`, `(460, 1520)`, `(1940, 1420)`.
   - **Quirk:** After **8 resolved votes** (~Day 11), `len(districts) % 8` wraps around and **stacks new districts right on top of old ones!**
   - **Hardcoded Day 10 Override:** At the end of Day 10, `active_vote` is forced to **`#TRADE` vs `#WAR`** (ignoring normal Bronze Age rotation).
4. **Gameplay Effect Today:**
   - **Purely visual.** Districts draw era-accurate pads (e.g. Berry & Grain Patch, Timber Palisade, Wheat Fields + Granary, Red Barn + Rotating Windmill in Medieval+, Stone Fort) and act as destinations for ~1/3 of strolling walkers (`cid % 3 == 0`).
   - `#FARM`, `#FORT`, `#TRADE`, `#WAR`, `#MINE`, `#BANK`, `#TECH`, etc. currently give **zero passive gold, food, walls, armies, trade routes, or wars**. *(Additionally, `render_video.py` `_draw_district` only has 3 distinct art styles: farm/mill/hunt, fort/wall/castle, and a generic fallback tent/plaza — so `#TRADE` and `#WAR` render with the generic fallback!)*

### Full Vote Rotation Table (`sim_engine.py:138-174`)
| Era | Pair 1 | Pair 2 | Pair 3 |
| :--- | :--- | :--- | :--- |
| **Cave Era** | `#FARM` (Berry & Grain Patch) vs `#FORT` (Timber Palisade) | `#HUNT` (Hunter Camp) vs `#FIRE` (Great Hearth) | `#MINE` (Flint Quarry) vs `#DOCK` (Log Landing) |
| **Bronze Age** | `#BOAT` (River Boat Dock) vs `#TEMPLE` (Sun Temple) | `#FORGE` (Bronze Foundry) vs `#WALL` (Mudbrick Rampart) | `#FARM` (Irrigated Fields) vs `#MARKET` (Amber Bazaar) *(+ Day 10 override: `#TRADE` vs `#WAR`)* |
| **Classical Age** | `#AQUA` (Marble Aqueduct) vs `#ARENA` (Grand Colosseum) | `#SENATE` (Marble Forum) vs `#PORT` (Trireme Harbor) | `#ROAD` (Imperial Highway) vs `#SCHOOL` (Philosopher Hall) |
| **Medieval Age** | `#CASTLE` (High Keep) vs `#MARKET` (Guild Market) | `#MILL` (Windmill Fields) vs `#KNIGHT` (Knight Barracks) | `#PORT` (Caravel Yard) vs `#BANK` (Royal Treasury) |
| **Industrial Age** | `#RAIL` (Steam Rail Yard) vs `#POWER` (Dynamo Plant) | `#MILL` (Brick Factory) vs `#LAB` (Inventors Lab) | `#BRIDGE` (Steel Depot) vs `#PARK` (Emerald Park) |
| **Modern Age** | `#TECH` (Tech HQ Campus) vs `#METRO` (Highway Hub) | `#SOLAR` (Solar Array) vs `#TOWER` (Skyline Plaza) | `#STADIUM` (Grand Arena) vs `#LAB` (Quantum Lab) |
| **Space Age** | `#ROCKET` (Rocket Launchpad) vs `#DOME` (Neon Biodome) | `#FUSION` (Fusion Reactor) vs `#ORBIT` (Orbital Ring) | `#MARS` (Mars Colony Dock) vs `#WARP` (Starlight Relay) |

---

## 9. Disasters, Crises & Survival Loop

Implemented in `sim_engine.py:768-794`.

- **Trigger Days:** Every 7th day **except** Day 49 finale (**Days 7, 14, 21, 28, 35, 42**) **PLUS** hardcoded **Day 27** (`Great Plague`). *(Note: Medieval Age gets **back-to-back** disasters on Day 27 AND Day 28!)*
- **Warning Days (Cliffhangers):**
  - **Day 6:** `is_ice_age_warning = True` (frost tint + 56 snow particles + icy-blue warning toast)
  - **Day 13:** `is_flood_warning = True` (blue rain streaks + warning toast)
  - **Day 20:** `volcano_warning` unlocked in `unlocked_techs` *(no custom warning overlay or script yet!)*
- **Disaster Names by Era:**
  - Day 7 (Cave): `Great Ice Age`
  - Day 14 (Bronze): `Sea Raider Siege` *(**mismatch:** Day 14 narration calls it `"The Great Flood"`!)*
  - Day 21 (Classical): `Volcanic Ashfall`
  - Day 27 & 28 (Medieval): `Great Plague`
  - Day 35 (Industrial): `Iron Smog Storm`
  - Day 42 (Modern): `Category Five Superstorm`
  - *(Space Age `"Coronal Solar Flare"` is defined in dict but skipped because Day 49 is the rocket finale!)*
- **Per-Citizen Outcome on a Disaster Day:**
  - **Active (`key in commenters_today` OR `last_seen_day >= day - 1`):** Gains **`+1 hero_badges`**, status stays/becomes `"active"`.
  - **Dormant (`2 <= day - last_seen_day <= 9`):** **Nothing happens** — neither hero nor ruined.
  - **Inactive (`day - last_seen_day >= 10`):** Building switches to **`status = "ruined"`** (grey rubble; excluded from walkers; zero gold/level lost; restored immediately by 1 future comment).
  - **Consequence:** On **Day 7**, `day - last_seen_day` can be at most `6`, so **zero homes can ever freeze/ruin on the Day 7 Ice Age**!

---

## 10. 49-Day Timeline, 7 Eras, Tech Unlocks & Forever Season Rollover

### 10.1 The 7 Eras (`7 Eras × 7 Days = 49-Day Season`)
| Week | Days | Era | Years / Day (S1) | S1 Date Range | Canonical Sprite & Music Family |
| :---: | :---: | :--- | :---: | :--- | :--- |
| **1** | `1–7` | **Cave Era** | `950` | `9,050 BC → 3,350 BC` | `Stone Age` (tribal drums/flute) |
| **2** | `8–14` | **Bronze Age** | `360` | `2,990 BC → 830 BC` | `Bronze & Iron Age` (desert lyre/percussion) |
| **3** | `15–21` | **Classical Age** | `190` | `640 BC → 500 AD` | `Bronze & Iron Age` *(brighter marble palette override)* |
| **4** | `22–28` | **Medieval Age** | `180` | `680 AD → 1,760 AD` | `Medieval & Renaissance` (lute/harp chords) |
| **5** | `29–35` | **Industrial Age** | `28` | `1,788 AD → 1,956 AD` | `Industrial & Modern` (chugging brass/synth pulse) |
| **6** | `36–42` | **Modern Age** | `10` | `1,966 AD → 2,026 AD` | `Industrial & Modern` *(cool steel/glass palette override)* |
| **7** | `43–49` | **Space Age** | `9` | `2,035 AD → 2,089 AD` | `Space Age` (ambient sci-fi synth pad) |

*(In Season 2+, year increments are scaled down: `max(1, year_delta // 10)` in Week 1 and `max(1, year_delta // 4)` in Weeks 2–7.)*

### 10.2 Daily Micro-Unlocks (Implemented Days 1–20; Days 21–49 Unscripted)
| Day | Tech Key | Label | Real Visual / Gameplay Change Today | Custom Script? |
| :---: | :--- | :--- | :--- | :---: |
| **1** | `cave` *(biome starter)* | Empty Cave | Empty twilight cave trailer (when `pop == 0`), pulsing `CITIZEN #1 SPOT OPEN [OG]` beacon, 2.2s Week-1 Roadmap banner, saves `360×360` Day 1 snapshot, wolves/deer/mammoths | Yes |
| **2** | `fire` | Fire | Campfire lit + warm radial glow; valley shifts twilight → golden hour; `#1` carries torch; barefoot loincloths | Yes |
| **3** | `clothes` + `dog_tamed` | Fur Clothes | Stitched fur tunics, veteran capes, `#1` 5-feather Chief Headdress, **wild wolves replaced by tamed dog on `#1`** | Yes |
| **4** | `huts` | Wood & Huts | Roads, plaza, personal huts (L1–L4), Top-3 monuments, `pop_*` landmarks, vote district, held props, **`1.5s DAY 1` PiP** activates, stationary building labels | Yes |
| **5** | `wheel` | The Wheel | Wooden hand-carts beside homes/plaza, `1.15×` gentle walk speed boost, **`+15 gold` to all active citizens** | Yes |
| **6** | `tools`, `crisis_warning` | Stone Tools + Ice Age Warning | Full-episode icy-blue terrain grade + frosted roofs/trees/cave + `22%` blue overlay + **56 falling snow particles** | Yes |
| **7** | `bronze_evolution` | Bronze Age Evolution | Great Ice Age blizzard + opening shake; **`THE ORIGINAL CAVE`** gold stanchions & bronze plaque locked permanently | Yes |
| **8** | `bronze_docks` | Bronze Age & River Docks | Warm sunlit clay-brick architecture, wooden river docks, mammoths/deer swapped to **farm sheep & ox** | Yes |
| **9** | `granary` | Farming & Granary | Narrative highlight only *(no real food/upgrade-speed boost yet)* | Yes |
| **10** | `river_boats` | River Boats & Trade | 3 animated wooden sailboats on river; forces **`#TRADE` vs `#WAR`** vote | Yes |
| **11** | `bronze_walls` | Bronze Walls & Guards | Circular bronze-crested stone wall ring + 4 gates *(visual only; no defense stat)* | Yes |
| **12** | `great_wonder` | First Great Wonder | Spawns `great_wonder` monument south of plaza naming current Top 3 | Yes |
| **13** | `flood_warning` | Great Flood Warning | Storm-blue rain streaks + river-swelling toast | Yes |
| **14** | `classical_evolution` | Classical Age Evolution | End-of-week disaster + Hero badges + era transition | Yes |
| **15** | `marble_pillars` | Classical Age & Marble Pillars | Brighter marble palette override | Generic template |
| **16** | `aqueduct` | Grand Marble Aqueduct | Northern elevated marble aqueduct (`y = 485`) + camera beat showcase | Generic template |
| **17** | `colosseum` | Marble Colosseum | Marble Colosseum amphitheater at `(1585, 1345)` + camera beat showcase | Generic template |
| **18** | `high_academy` | High Academy & Scholars | Unlock flag only *(no unique building/buff)* | Generic template |
| **19** | `stone_roads` | Imperial Stone Roads | Unlock flag only *(palette already updates on Day 15)* | Generic template |
| **20** | `volcano_warning` | Volcanic Crisis Warning | Unlock flag only *(no lava/ash overlay yet)* | Generic template |
| **21–26** | *(none)* | Era name | Standard template; Day 21 Volcanic Ashfall disaster; Day 22 Medieval sprites | Generic template |
| **27** | *(none)* | Medieval Plague Crisis | Green plague storm streaks + custom Plague narration | Yes |
| **28–48** | *(none)* | Era name | Disasters on Days 28, 35, 42; era sprite shifts on Days 29 (`Industrial`), 36 (`Modern`), 43 (`Space`) | Generic template |
| **49** | *(none)* | Season Finale | Animated Space Age **rocket liftoff** + auto-stitches **`output/season_recap.mp4`** (`49 Days in 49 Seconds` from daily `540×960` timelapse PNGs) | Yes |

### 10.3 Forever Multi-Season Rollover (`perform_season_rollover`)
Triggered automatically on the run **after** Day 49 (`state["day"] >= 49`):
1. Archives `{season, season_name, top_3}` into `hall_of_fame`.
2. Grants `"S{old} EMPEROR"` permanent legacy badge to `#1`.
3. Keeps only citizens who were `status == "active"` **and** commented during **Week 7 (`last_seen_day >= 43`)** *(fallback: all active citizens if none commented in Week 7)*. Inactive citizens are archived/dropped.
4. For each carried founder: `seasons_survived += 1`, `is_og = True`, adds `"S{new} OG"` badge, resets `gold = 0`, `building_level = 1`, `building_name = "{Name}'s Shelter"`, `last_seen_day = 1`, `status = "active"`. *(Keeps `id`, `x`, `y`, `job`, `total_comments`, `streak`, `dynasty_gen`, `hero_badges`, `referrals_count`, `legacy_badges`!)*
5. Places permanent **`emperor_landing`** monument at `(1445, 980)` honoring last season's Emperor.
6. Cycles biome infinitely:
   - **Season 1:** `Earth` (`cave`, `10,000 BC`)
   - **Season 2:** `Mars Colony` (`crash_pod`, `2090 AD` — rusty red terrain gradually terraforms green across `era_index 0..6`!)
   - **Season 3:** `Ocean World` (`raft`, `2200 AD` — floating atoll/raft island!)
   - **Season 4:** `Frostpunk Ice Age` (`generator`, `1887 AD` — glowing orange furnace core + permanent falling snow!)
   - **Season 5:** `Sky Islands` (`air_anchor`, `2500 AD` — floating cliff islands above clouds!)
   - **Season 6+:** Loops back to `Earth` with `season = 6`, etc.

---

## 11. Visual World, Wildlife, Camera, Spotlights & Audio

### 11.1 Citizen Movement & Readability (`scripts/render_video.py`)
- **Stroll & Work 6s Cycle:** Walking speed is scaled by `0.35×` (`1.15×` gentle wheel modifier Day 5+). Each citizen runs a deterministic staggered **6.0-second cycle**: **2.0s smooth slow stroll** between home `(hx, hy)` and plaza/district `(tx, ty)`, followed by **4.0s stationary working in place** (grounded idle breathing bob, `0px` X/Y drift).
- **Frozen Spotlighted Citizens:** Any citizen matching the active camera beat's `focus_id` **or** mentioned by name in the beat's toast callout freezes at `0px` X/Y movement for the entire beat (accumulated `eff_t`, zero teleporting on entry/exit).
- **Non-Bouncing Nameplates:** Character sprites hop smoothly, but nameplates and micro speech bubbles anchor to `compute_steady_nameplate_y()` (strictly constant height above ground `sy`).
- **Day 4+ Stationary Building Labels:** Compact `#ID Name` plaques sit directly underneath visible owned huts/houses (up to **8** when zoomed `≥ 1.28`, **4** wide). Floating citizen nameplates are capped at **4** on Day 4+ (**5** on Days 1–3). All labels share strict `textbbox` bounding-box collision avoidance.
- **Road Connectors:** Local neighborhood dirt/stone lanes (`_draw_local_road_connectors`) are capped at **`≤ 185px` per segment**, reject cave/river crossings, and draw strictly underneath all walls, docks, districts, pads, buildings, cave, monuments, wildlife, and citizens.

### 11.2 Procedural Chunky Chibi Wildlife (Earth Only; Zero Nameplates)
| Species | Active Days | Count | Location & Behavior |
| :--- | :---: | :---: | :--- |
| **Woolly Mammoth** | Days 1–7 | 2 | NW `(875, 860)` & SE `(1520, 1445)` valley outskirts; 10s slow lumber + grazing cycle; snow-dusted back on Days 6–7 |
| **Grazing Deer** | Days 1–7 | 3 | Grass/river edges (1 stag w/ forked antlers); 8–9s slow step + head-dip grazing |
| **Wild Wolf** | Days 1–2 | 2 | Left & right flanks outside the dark cave (`CAVE_X ± 200`); 7s cautious prowl + crouch |
| **Tamed Wolf-Dog** | **Day 3+** *(all eras)* | 1 | Red collar, gold tag, wagging tail; follows **`#1` ranked leader** (`leader_x - facing*24, leader_y + 6`) |
| **Farm Sheep** | **Day 8+** | 2 | Flanking the `#FARM` district (or SW village meadow if no farm built yet) |
| **Horned Farm Ox** | **Day 8+** | 1 | SE sunlit plaza meadow `(1465, 1345)` |

### 11.3 Six-Beat Episode Structure & Who Gets Spotlighted
Every episode is scaled to match the `edge-tts` voiceover duration (`max(voice_dur + 0.55, 22.2)`s) across **6 camera beats** using a **0.6s snappy cubic ease-in-out pan** followed by a **rock-steady hold + 1% slow zoom**:
1. **`hook` (~0–4.2s):** Establishing city view + **1.5s `240×240` `DAY 1` Flashback PiP** (upper-left, solid `0–1.2s`, fades `1.2–1.5s` on Day 4+). Focuses `#1` leader.
2. **`spawn` (~4.2–8.6s):** Zooms to a newly spawned citizen (`spawn_pick`, skipping `up_id` so two different viewers get featured).
3. **`upgrade` (~8.6–13.4s):** Zooms to the citizen with the **highest upgraded `to_level`** today (ties = first in list).
4. **`great_work` (~13.4–17.6s):** Days 7–8 frame **`THE ORIGINAL CAVE` + `top_1`** together (`zoom=1.44`); other days zoom to `#1`'s monument.
5. **`monument` (~17.6–21.4s):** Days 8/10/13 showcase river docks/boats/flood; Day 16 showcases Aqueduct; Day 17 showcases Colosseum; other days showcase winning vote district.
6. **`cta` (~21.4–26.5s):** Wide valley pull-out (`zoom=0.88–1.02`) inviting `CITIZEN #{next_id}`.

**Spoken Shoutouts:** Up to **3 new citizens** (`new_list[:3]`, falling back to Top 3 if no new joiners), the **`#1` leader**, and (when applicable) the **top upgrader** and **Great Work winner**.

### 11.4 Megacity Performance Caps (Built for `500 → 5,000+` Citizens)
- **Baked buildings:** Up to **`850`** plots (first 450 core + 400 evenly strided outer + all dynamic focus plots).
- **Active animated walkers:** Up to **`120`** citizens (always prioritizing all beat `focus_id`s, Top 3, and Great Work winner first).
- **Dynamic pop-in building sprites:** Capped at **`32`** per episode.
- **Stationary building label pool:** Up to **`600`** candidates checked for viewport visibility (always prioritizing VIPs/focuses).
- **Audio:** `edge-tts` (`en-US-AndrewNeural`, `+15%` rate, `+2Hz` pitch), zero raw `@Name` in spoken script, procedural 35s era music bed mixed at **`-20 dB` (`volume=0.10`)**, plus warm WAV SFX (`pop.wav`, `whoosh.wav`, `level_up.wav`, `disaster_rumble.wav`).

---

## 12. Implementation Status & Future Roadmap

### Built & Verified (Live-Ready)
- Zero-commenter Day 1 launch trailer + pulsing beacon + 2.2s roadmap banner
- Full **Week 1 (Cave Era, Days 1–7)** & **Week 2 (Bronze Age, Days 8–14)** scripted progression
- **Days 15–20 (Classical Age)** unlocks + elevated **Marble Aqueduct** (Day 16) + **Marble Colosseum** (Day 17)
- Chunky Chibi citizens, era buildings (5 sprite families + 2 palette overrides), 5 seasonal biomes (incl. Mars green terraforming)
- Slow 6s Stroll & Work movement, frozen spotlight beats, steady non-bouncing nameplates, Day 4+ stationary building labels, snappy 0.6s camera hold
- `THE ORIGINAL CAVE` permanent preservation (`≥220px` monument clearance), capped short road connectors (`≤185px`), crisp `240×240` `DAY 1` Flashback PiP, full-episode Ice Age frost & 56 snow particles
- Stone Age wildlife (mammoths, deer, wild wolves) → Day 3 tamed wolf-dog → Day 8+ Bronze Age farm sheep & ox
- Automated 49-day rollover, Hall of Fame, `49 Days in 49 Seconds` recap video
- Tested up to **Day 20 / 4,100 citizens** (`25–30 MB` MP4s, `62–93s`/episode on CPU) and 1-by-1 Telegram batch delivery

### Partial / Flavor-Only Today
- `#TRADE` vs `#WAR` (Day 10) and all other hashtag votes (no real economic/combat effects; generic district art for non-farm/fort tags)
- Granary / Farming (Day 9) & Bronze Walls (Day 11) (visual/narrative only; no real food/defense mechanics)
- Days 18–20 (`high_academy`, `stone_roads`, `volcano_warning`) — flags only, no dedicated visuals/scripts
- Days 21–48 (Weeks 4–7) — generic template narration (except Day 27 Plague & Day 49 Finale); no era-specific megastructures yet (e.g., Medieval Cathedral/Castle, Industrial Steam Train, Modern Skyscraper Highway, Space Elevator)
- `POP_MILESTONES` era-specific names only customized for Cave Era & Bronze Age

### Not Built Yet (Future Design Surface)
- **Gold sinks / spending** (buying upgrades, personal statues, armies, shields, bribes, wonders, land)
- **Multi-resource city economy** (Food, Wood, Stone, Bronze/Iron, Science, Faith, Happiness, Treasury)
- **Active War / Combat / Raids** (NPC barbarians/raiders, rival city-states, civil war, `#ATTACK` / `#DEFEND` / `#RAID`, walls HP, siege visuals, soldiers fighting)
- **Real Trade / Markets / Tax / Tribute** (caravans/boats earning gold, guild profits, leader taxation)
- **Factions / Clans / Guilds / Politics** (viewer-created alliances, elections to overthrow `#1` King, rebellions, titles like General / Merchant / High Priest)
- **Interactive comment commands** (e.g. `#BUILD`, `#JOB knight`, `#SHIELD`, `#GIFT @Name`, `#DUEL @Name`, `#CLAN`)
- **True consecutive-day streak tracking** + comeback/underdog catch-up mechanics so late joiners (Day 15+) can still compete!
- **Cross-platform account linking** (optional YouTube ↔ Instagram link command)
- **Dedicated unique sprites for Classical Age & Modern Age** (currently palette overrides of Bronze & Industrial)

---

## 13. Known Gaps, Balance Weaknesses & Refinement Spec Template

### 13.1 Exact Bugs / Inconsistencies Found in Current Code
1. **`streak` never resets on missed days** (`fetch_comments.py:581`) — currently equals `total_comments`.
2. **Gold is never spent and caps at `90g` (Level 4)** — zero endgame sink; `90g` and `5,000g` buildings look identical.
3. **Referrals overpower commenting (`+50g` vs `+10g`, uncapped)** — a single Day-1 invite jumps straight to Level 2; 2 invites beat a week of loyal daily commenting; easy to snowball or game with duplicate names.
4. **Deduplication is per-video, not per-day** — commenting on all 3 recent Shorts yields `+30g` in one run; YouTube + Instagram create two separate citizens.
5. **Day 7 Ice Age can NEVER ruin any home** — ruin threshold is `day - last_seen_day >= 10`, mathematically impossible until Day 14.
6. **Day 14 disaster name mismatch** — `DISASTERS_BY_ERA["Bronze Age"]` says `"Sea Raider Siege"`, while narration says `"The Great Flood"`.
7. **Back-to-back Medieval disasters** — triggers on BOTH Day 27 (`Great Plague`) and Day 28 (`Great Plague`).
8. **Day 5 Wheel toast mismatch** — `sim_engine.py:963` prints `"1.25X SPEED + BONUS GOLD!"`, while `render_video.py` uses `1.15×` gentle speed.
9. **District overlap after 8 votes** — `DISTRICT_SPOTS` only has 8 coordinates (`len(districts) % 8` stacks on top of earlier districts around Day 11+).
10. **Rollover keeps `total_comments` & `streak` while resetting `gold = 0`** — gives Season 1 veterans a head start on Season 2 ranking even though gold resets.
11. **Top-3 statues transfer dynamically with zero memory** — dethroned leaders lose their statue completely with no historical plaque or owned statue mechanic.
12. **Jobs, Great Works, Hero Badges, and Districts have zero gameplay impact** — purely cosmetic today.
13. **Emoji-only comments are silently dropped** — `is_spam_or_empty` requires `[A-Za-z0-9]`, which rejects hype comments like `"🔥🔥🔥"`.
14. **Late-joiner hopelessness** — someone joining on Day 20 has almost zero realistic path to ever reach Top 3 or appear in a statue against Day 1 OG whales unless catch-up / rotating / seasonal / war mechanics exist.

---

### 13.2 Refinement Questions & Design Brief Template
When refining the world logic, fill in decisions for the **8 modules below** and bring the edited version back for implementation:

#### A. Economy & Gold Flow
- **Gold sources & exact amounts:** Spawn bonus? Daily comment reward (capped 1/day vs per-video)? Streak multiplier? Referral bonus (amount + daily/lifetime cap)? Passive daily income from jobs/districts/buildings? Great Work / Disaster Hero gold reward?
- **Cumulative vs. Spendable gold:** Should upgrades *consume* gold, or remain milestone thresholds?
- **Additional resources (optional):** Keep **Gold-only** *(simplest for 25s Shorts)*, or add **City-wide resources** (e.g., `Food`, `Treasury`, `Defense`, `Science`, `Morale`)?
- **Catch-up mechanics for late joiners:** Era-scaled income (e.g., Bronze Age pays more gold than Cave Era)? Inflation/tax on top whales? Weekly mini-leaderboards?

#### B. Homes & Building Progression
- **Number of tiers:** Keep `L1–L4` or expand to **`L1–L6`** (e.g., Hut → House → Manor → Villa → Castle/Estate → Citadel/Penthouse)?
- **Exact gold/requirement curve per tier:** (e.g., `0 / 30 / 80 / 160 / 300 / 500`, or require `gold + streak`?)
- **Do homes decay/downgrade or only pause as ruins?** Should ruins lose 1 level if ignored for `X` days?

#### C. Statues, Monuments & Personal Honors
- **King-of-the-Hill vs. Permanent Era Monuments:**
  - Option 1: Keep `top_1..3` dynamic thrones that transfer live.
  - Option 2: **Lock each Era's `#1` forever** (e.g., `Stone Monolith of Rahul` stays Rahul's forever from Cave Era; Bronze Age spawns a *new* `Sun Obelisk` for Bronze Age's `#1`!).
  - Option 3: **Purchasable / Milestone Personal Statues** (e.g., first citizen to reach `500g` or `10` referrals builds a permanent statue on the map).
  - Option 4: **Rotating Weekly / Daily Mini-Crowns** (Richest, Most Loyal Streak, Top Referrer, War Hero / General).
- **Ranking formula:** Replace `total_comments + gold` with what exact formula? (e.g. weighted comments + streak + referrals + hero badges + war kills?)

#### D. War, Raids, Trade & Factions
- **War style:**
  - Option 1: **PvE External Threats** (Sea Raiders, Barbarians, Rival Empire invading on specific days; city's `Guards + Walls + #WAR votes` determine victory/loot vs raid damage!).
  - Option 2: **Two-Faction Civil Rivalry** (viewers pick `#RED` vs `#BLUE` or `#TRADE` vs `#WAR`; daily border clashes, territory control, winning side gets loot/bonus!).
  - Option 3: **Micro-Duels / Raids** (comment `raid @Name` or `ally @Name`).
- **Trade mechanics:** What happens when `#TRADE` wins? (e.g., river boats deliver `+X` gold/day to all active citizens, market tax to treasury, lower upgrade costs?)
- **Visual representation (CPU-friendly 2D chibi):** Animated raider boats/marchers, crossed-sword clash sparks, catapult boulders, shields/HP bar in HUD?

#### E. Jobs & Viewer Commands
- **Should jobs give real bonuses?** (e.g., `Farmer` → city food/upgrade discount, `Builder` → cheaper/faster upgrades, `Guard` → war/disaster defense, `Scholar` → tech/XP bonus, `Merchant` → extra gold, `Engineer` → wonder/city speed).
- **Should viewers be able to pick/switch jobs via comment** (e.g., `#GUARD`, `#BUILDER`, `#TRADER`)?
- **Other comment commands to support:** Keep friction super low (1–2 tags max) so casual Shorts viewers still participate effortlessly!

#### F. Disasters, Decay & Streaks
- **True consecutive-day streak rule:** Reset to `1` after missing `1` day (or `2`-day grace window)?
- **Ruin threshold per era/week:** e.g., inactive `3` days in Week 1, `5` days in Week 2+, or `10` days globally?
- **Disaster schedule & naming fixes:** Align Day 14 (`Great Flood` vs `Sea Raider Siege`), remove duplicate Day 27/28 Medieval disaster, define Space Age crisis (e.g., Day 47 Solar Flare before Day 49 launch), and specify whether `Fort/Walls` protect dormant citizens!

#### G. Eras 3–7 Unlocks & Narrative (Days 15–49)
- Define signature daily unlocks, special megastructures, and crisis arcs for:
  - **Week 3 — Classical Age (Days 15–21)**
  - **Week 4 — Medieval Age (Days 22–28)**
  - **Week 5 — Industrial Age (Days 29–35)**
  - **Week 6 — Modern Age (Days 36–42)**
  - **Week 7 — Space Age (Days 43–49)**
- Era-specific names for `pop_25 / pop_50 / pop_100 / pop_200` and unique Classical/Modern sprite upgrades.
- Handling **more than 8 districts** (e.g., upgrade existing district to Tier 2/3 when the same type wins again instead of stacking on top!).

#### H. Season Rollover, Anti-Abuse & Growth
- On Season rollover: should **`total_comments` and `streak`** also split into `season_comments` vs `lifetime_comments` so new Season 2 viewers have a fair shot at becoming `S2 EMPEROR`?
- Should **emoji-only comments** spawn/count as returning comments?
- Should **`invited by`** allow cross-video timing forgiveness, alias matching, or a max cap per day?
- Should **daily dedupe** be `1 reward/day` (fairer) or `1 reward/video` (drives comments on older Shorts)?
