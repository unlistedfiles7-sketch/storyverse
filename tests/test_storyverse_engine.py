import json
import pathlib
import tempfile
import unittest

from storyverse_engine import (
    build_character_bible,
    build_scene_prompt,
    cached_generate,
    normalize_nepali_text,
    stable_cache_key,
    write_karaoke_ass,
)


class StoryverseEngineTests(unittest.TestCase):
    def test_normalizes_digits_and_currency(self):
        self.assertEqual(normalize_nepali_text("Rs. 250 2026"), "रुपैयाँ २५० २०२६")

    def test_bible_is_stable_for_same_cast(self):
        story = {
            "title": "पुरानो चिठी",
            "character_sheet": "A boy in a navy sweater and his mother in a maroon shawl.",
        }
        first = build_character_bible(story)
        second = build_character_bible(story)
        self.assertEqual(first["story_id"], second["story_id"])
        self.assertTrue(first["characters"][0]["identity_lock"])

    def test_scene_prompt_contains_shared_identity_and_action(self):
        story = {"title": "Test", "character_sheet": "A mother in a maroon shawl."}
        bible = build_character_bible(story)
        prompt = build_scene_prompt({
            "visual": "She opens an old letter.",
            "shot_type": "close_up",
            "action": "She reads the letter with a shocked expression.",
            "emotion": "surprise",
            "prop": "letter",
        }, bible, 0)
        self.assertIn(bible["story_id"], prompt)
        self.assertIn("A mother in a maroon shawl.", prompt)
        self.assertIn("She opens an old letter.", prompt)
        self.assertIn("SHOT TYPE: close_up", prompt)
        self.assertIn("PROP: letter", prompt)
        self.assertIn("shocked expression", prompt)

    def test_cache_generates_once_and_reuses_asset(self):
        with tempfile.TemporaryDirectory() as directory:
            target = pathlib.Path(directory) / "asset.bin"
            calls = []
            def producer(path):
                calls.append(1)
                path.write_bytes(b"storyverse")
            cached_generate(target, producer)
            cached_generate(target, producer)
            self.assertEqual(len(calls), 1)
            self.assertEqual(target.read_bytes(), b"storyverse")


    def test_karaoke_ass_has_word_timings_and_real_newlines(self):
        with tempfile.TemporaryDirectory() as directory:
            target = pathlib.Path(directory) / "captions.ass"
            write_karaoke_ass([
                {"word": "आज", "start": 0.1, "end": 0.4},
                {"word": "घर", "start": 0.5, "end": 0.9},
            ], target)
            content = target.read_text(encoding="utf-8")
            self.assertIn("{\\kf40}आज", content)
            self.assertIn("{\\kf40}घर", content)
            self.assertIn("\n[Events]\n", content)
            self.assertNotIn(chr(92) * 2 + "n", content)

    def test_cache_key_changes_when_input_changes(self):
        self.assertNotEqual(stable_cache_key("scene", 1), stable_cache_key("scene", 2))


if __name__ == "__main__":
    unittest.main()
