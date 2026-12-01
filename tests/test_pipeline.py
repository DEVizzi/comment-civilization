"""Unit tests covering Comment Civilization ingestion, simulation, publishing, and security rules."""
from __future__ import annotations

import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR / "scripts") not in sys.path:
    sys.path.insert(0, str(ROOT_DIR / "scripts"))

import fetch_comments
import publish
import sim_engine


def _fresh_day0_state() -> dict:
    return {
        "day": 0,
        "year": -10000,
        "era": "Stone Age",
        "total_population": 0,
        "next_citizen_id": 1,
        "dynasty_year_bank": 0,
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


class TestCommentCivilization(unittest.TestCase):
    def test_sanitize_display_name_and_spam_filter(self):
        self.assertEqual(fetch_comments.sanitize_display_name("@Ráhül_99!!! ExtraLongName", 1), "Rahul99 ExtraL")
        self.assertLessEqual(len(fetch_comments.sanitize_display_name("VeryLongUsername123456789", 2)), 14)
        self.assertEqual(fetch_comments.sanitize_display_name("🔥✨", 7), "Citizen7")

        self.assertTrue(fetch_comments.is_spam_or_empty(""))
        self.assertTrue(fetch_comments.is_spam_or_empty("Check https://scam.example.com now"))
        self.assertTrue(fetch_comments.is_spam_or_empty("DM me on telegram for crypto profit"))
        self.assertTrue(fetch_comments.is_spam_or_empty("aaaaaaaaaaaaaaa"))
        self.assertFalse(fetch_comments.is_spam_or_empty("Count me in! #FARM invited by @Rahul"))

    def test_mock_ingest_dedupe_referrals_upgrades_and_votes(self):
        state = _fresh_day0_state()
        mock = fetch_comments.build_mock_comments(state)
        self.assertEqual(len(mock), 15)
        # Append a duplicate user comment on the same video and a spam link.
        mock.append(dict(mock[0]))
        mock.append({
            "platform": "yt", "user_id": "UC_spam", "display_name": "SpamBot",
            "video_key": mock[0]["video_key"], "text": "free robux at http://evil.xyz",
        })

        events = fetch_comments.process_comments(state, mock)
        self.assertEqual(events["skipped_duplicate"], 1)
        self.assertEqual(events["skipped_spam"], 1)
        self.assertEqual(len(events["new_citizens"]), 13)
        self.assertEqual(len(events["returning_citizens"]), 2)
        self.assertEqual(len(events["referrals"]), 5)
        self.assertEqual(state["total_population"], 13)
        self.assertEqual(state["next_citizen_id"], 14)

        # Rahul received 2 referrals (+100g) + 1 returning comment (+10g) = 110g -> Tower (level 4)!
        rahul = state["citizens"]["yt:UC_rahul_01"]
        self.assertEqual(rahul["gold"], 110)
        self.assertEqual(rahul["building_level"], 4)
        self.assertEqual(rahul["referrals_count"], 2)
        self.assertEqual(rahul["streak"], 2)

        # Votes: 1 vote per unique user (13 voters total).
        self.assertEqual(state["active_vote"]["votes_a"] + state["active_vote"]["votes_b"], 13)
        self.assertGreater(state["active_vote"]["votes_a"], state["active_vote"]["votes_b"])

        # Re-running the same exact batch is fully idempotent (0 new, 0 returning).
        events_dup = fetch_comments.process_comments(state, mock)
        self.assertEqual(len(events_dup["new_citizens"]), 0)
        self.assertEqual(len(events_dup["returning_citizens"]), 0)

    def test_no_overlapping_plots_and_safe_from_river(self):
        state = _fresh_day0_state()
        raw = [
            {"platform": "yt", "user_id": f"UC_{i}", "display_name": f"User{i}", "video_key": "yt:v1", "text": "#FARM"}
            for i in range(40)
        ]
        fetch_comments.process_comments(state, raw)
        coords = [(c["x"], c["y"]) for c in state["citizens"].values()]
        self.assertEqual(len(coords), 40)
        for i, (x1, y1) in enumerate(coords):
            self.assertLess(y1, fetch_comments.river_center_y(x1) - 150)
            for x2, y2 in coords[i + 1:]:
                self.assertGreaterEqual((x1 - x2) ** 2 + (y1 - y2) ** 2, 100 * 100)

    def test_simulation_era_scaling_monuments_votes_and_day7_disaster(self):
        self.assertEqual(sim_engine.era_for_day(1), ("Stone Age", 700))
        self.assertEqual(sim_engine.era_for_day(11), ("Bronze & Iron Age", 175))
        self.assertEqual(sim_engine.era_for_day(31), ("Medieval & Renaissance", 50))
        self.assertEqual(sim_engine.era_for_day(56), ("Industrial & Modern", 9))
        self.assertEqual(sim_engine.era_for_day(86), ("Space Age", 100))

        state = _fresh_day0_state()
        events = fetch_comments.process_comments(state, fetch_comments.build_mock_comments(state))
        plan = sim_engine.simulate_day(state, events)
        self.assertEqual(plan["day"], 1)
        self.assertEqual(plan["year"], -9300)
        self.assertEqual(plan["era"], "Stone Age")
        self.assertIsNotNone(plan["great_work"])
        self.assertIsNotNone(plan["vote_result"])
        self.assertEqual(plan["vote_result"]["winner"], "#FARM")
        self.assertEqual(len(state["districts"]), 1)
        self.assertEqual(len(plan["top3"]), 3)
        self.assertEqual(len(plan["waypoints"]), 6)
        self.assertGreaterEqual(plan["word_count"], 50)
        self.assertLessEqual(plan["word_count"], 95)
        self.assertEqual(state["citizens"]["yt:UC_rahul_01"]["dynasty_gen"], 2)

        # Simulate Day 14 disaster: inactive citizen (>=10 days) becomes ruined, active gets Hero badge.
        state["day"] = 13
        state["citizens"]["yt:UC_noah_09"]["last_seen_day"] = 1
        state["citizens"]["yt:UC_rahul_01"]["last_seen_day"] = 14
        plan14 = sim_engine.simulate_day(state, {"commenters_today": ["yt:UC_rahul_01"]})
        self.assertIsNotNone(plan14["disaster"])
        self.assertEqual(state["citizens"]["yt:UC_noah_09"]["status"], "ruined")
        self.assertEqual(state["citizens"]["yt:UC_rahul_01"]["hero_badges"], 1)

        # Returning comment restores ruined citizen back to active.
        fetch_comments.process_comments(state, [{
            "platform": "yt", "user_id": "UC_noah_09", "display_name": "Noah",
            "video_key": "yt:v_restore", "text": "I am back!",
        }])
        self.assertEqual(state["citizens"]["yt:UC_noah_09"]["status"], "active")

    def test_instagram_fetch_graceful_when_unconfigured(self):
        buf = io.StringIO()
        with patch.dict(os.environ, {"IG_ACCESS_TOKEN": "", "IG_USER_ID": ""}, clear=False), \
             contextlib.redirect_stdout(buf):
            res = fetch_comments.fetch_instagram_comments(["178414000001"])
        self.assertEqual(res, [])

    def test_publish_dry_run_does_not_mutate_state(self):
        with tempfile.TemporaryDirectory() as tmp:
            tdir = Path(tmp)
            st_p = tdir / "world_state.json"
            pl_p = tdir / "episode_plan.json"
            vid_p = tdir / "short.mp4"
            st_p.write_text(json.dumps(_fresh_day0_state()), encoding="utf-8")
            pl_p.write_text(json.dumps({
                "day": 1, "year_label": "9,300 BC", "era": "Stone Age",
                "title": "Day 1 Test #Shorts", "youtube_description": "Desc",
                "instagram_caption": "Cap", "tags": ["commentciv"],
            }), encoding="utf-8")
            vid_p.write_bytes(b"fake-mp4")
            before = st_p.read_text(encoding="utf-8")
            buf = io.StringIO()
            with patch.dict(
                os.environ,
                {"DRY_RUN": "true", "TELEGRAM_BOT_TOKEN": "", "TELEGRAM_CHAT_ID": ""},
                clear=False,
            ), contextlib.redirect_stdout(buf):
                rc = publish.main(["--state", str(st_p), "--plan", str(pl_p), "--video", str(vid_p)])
            self.assertEqual(rc, 0)
            self.assertEqual(st_p.read_text(encoding="utf-8"), before)
            self.assertIn("DRY_RUN", buf.getvalue())

    def test_telegram_token_redacted_in_logs(self):
        leaked = "https://api.telegram.org/bot123456789:AAFakeSecretTokenValue1234567890/sendVideo"
        self.assertNotIn("AAFakeSecretTokenValue", publish._redact(leaked))

    def test_stone_age_era_names_and_high_retention_hook(self):
        state = _fresh_day0_state()
        events = fetch_comments.process_comments(state, fetch_comments.build_mock_comments(state))
        plan = sim_engine.simulate_day(state, events)
        # Hook opens with curiosity/stakes, not a dry "Day 1, ..." lecture; no clunky "Gen 2" in spoken script.
        self.assertFalse(plan["script"].startswith("Day 1"))
        self.assertNotIn("Gen 2", plan["script"])
        self.assertIn("Rahul, Maya, and Kaito", plan["script"])
        # Stone Age monuments & vote districts use era-accurate names (no modern hospital/fountain/windmill).
        mon_names = " | ".join(m["name"] for m in state["monuments"])
        self.assertIn("Stone Monolith of Rahul", mon_names)
        self.assertIn("Shaman Tent of Kaito", mon_names)
        self.assertIn("Watering Hole of Maya", mon_names)
        self.assertIn("Stone Circle", mon_names)
        self.assertEqual(plan["vote_result"]["district_name"], "Berry & Grain Patch")
        # Event toast banner does not repeat the date/era bar.
        self.assertNotIn("9,300 BC", plan["waypoints"][0]["callout"])
        self.assertIn("1", plan["upgraded_levels"])

    def test_phrase_aware_caption_chunking_and_pop_scale(self):
        try:
            import render_video
        except ImportError:
            self.skipTest("numpy/Pillow not installed in local test interpreter (verified in CI)")
        raw = "Welcome Rahul, Maya, and Kaito! 8 homes upgraded fast. Hero Rahul tamed fire!"
        # Simulate edge-tts WordBoundary tokens with punctuation stripped!
        words = ["Welcome", "Rahul", "Maya", "and", "Kaito", "8", "homes", "upgraded", "fast", "Hero", "Rahul", "tamed", "fire"]
        evs = [{"text": w, "start": i * 0.3, "end": i * 0.3 + 0.25} for i, w in enumerate(words)]
        chunks = render_video.build_caption_chunks(evs, raw_script=raw, max_words=3, max_chars=24)
        texts = [" ".join(w["text"] for w in ch["words"]) for ch in chunks]
        for t in texts:
            self.assertFalse("Kaito" in t and "8" in t, f"Sentence boundary leaked into chunk: {t}")
            self.assertFalse("fast" in t and "Hero" in t, f"Sentence boundary leaked into chunk: {t}")
            self.assertFalse("Rahul" in t and "Maya" in t, f"Comma boundary leaked into chunk: {t}")
            self.assertLessEqual(len(t.split()), 3)
        self.assertAlmostEqual(render_video.pop_in_scale(0.0), 0.20, places=2)
        self.assertAlmostEqual(render_video.pop_in_scale(0.24), 1.15, places=2)
        self.assertAlmostEqual(render_video.pop_in_scale(0.40), 1.00, places=2)

    def test_sfx_assets_present_and_valid_wav(self):
        import wave
        for fname in ("pop.wav", "whoosh.wav", "level_up.wav", "disaster_rumble.wav"):
            p = ROOT_DIR / "assets" / "sfx" / fname
            self.assertTrue(p.is_file(), f"Missing SFX asset: {p}")
            with wave.open(str(p), "rb") as wf:
                self.assertEqual(wf.getframerate(), 44100)
                self.assertGreater(wf.getnframes(), 1000)


if __name__ == "__main__":
    unittest.main()
