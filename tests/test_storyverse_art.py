import tempfile
import unittest
from pathlib import Path
from PIL import Image
from storyverse_art import render_scene, render_prop_layer


class StoryverseArtTests(unittest.TestCase):
    def test_renderer_creates_vertical_illustrated_frame(self):
        story = {
            "title": "पुरानो चिठी",
            "character_sheet": "A mother in a maroon shawl and her son in a navy sweater.",
            "visual_bible": {"story_id": "stable-test-cast"},
        }
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "scene.jpg"
            render_scene({
                "visual": "Mother opens an old letter beside a warm lamp.",
                "narration": "आमाले पुरानो चिठी खोलिन्।",
            }, story, 0, target)
            self.assertTrue(target.is_file())
            with Image.open(target) as image:
                self.assertEqual(image.size, (720, 1280))
                self.assertEqual(image.mode, "RGB")

    def test_different_scene_beats_produce_distinct_frames(self):
        story = {
            "title": "The shop",
            "character_sheet": "An old shopkeeper with a white cap and beard.",
            "visual_bible": {"story_id": "shop-cast"},
        }
        with tempfile.TemporaryDirectory() as directory:
            first, second = Path(directory) / "one.jpg", Path(directory) / "two.jpg"
            render_scene({"visual":"Close-up of a wallet on a counter.","narration":"उसले बटुवा खोल्यो।"},story,0,first)
            render_scene({"visual":"The shopkeeper reads a large bill.","narration":"बिल देखेर ऊ चकित भयो।"},story,1,second)
            self.assertNotEqual(first.read_bytes(), second.read_bytes())

    def test_storyboard_shot_and_prop_change_composition(self):
        story = {
            "title": "The reveal",
            "character_sheet": "An old shopkeeper with a white cap and beard.",
            "visual_bible": {"story_id": "same-shot-seed"},
        }
        with tempfile.TemporaryDirectory() as directory:
            first, second = Path(directory) / "insert.jpg", Path(directory) / "reaction.jpg"
            render_scene({
                "visual": "A quiet shop counter.",
                "narration": "उसले बटुवा खोल्यो।",
                "shot_type": "insert",
                "prop": "wallet",
                "action": "He opens the wallet carefully.",
            }, story, 2, first)
            render_scene({
                "visual": "A quiet shop counter.",
                "narration": "उसले बटुवा खोल्यो।",
                "shot_type": "reaction",
                "prop": "bill",
                "action": "He is shocked by the reveal.",
            }, story, 2, second)
            self.assertNotEqual(first.read_bytes(), second.read_bytes())

    def test_prop_is_rendered_as_separate_transparent_layer(self):
        story = {
            "title": "पुरानो चिठी",
            "character_sheet": "A boy in a navy sweater.",
            "visual_bible": {"story_id": "prop-layer-test"},
        }
        scene = {"visual": "A boy opens a letter.", "narration": "उसले चिठी खोल्यो।",
                 "shot_type": "insert", "prop": "letter"}
        with tempfile.TemporaryDirectory() as directory:
            background = Path(directory) / "background.jpg"
            prop = Path(directory) / "prop.png"
            render_scene(scene, story, 0, background, include_prop=False)
            render_prop_layer(scene, story, 0, prop)
            with Image.open(prop) as layer:
                self.assertEqual(layer.mode, "RGBA")
                self.assertEqual(layer.size, (720, 1280))
                self.assertLess(layer.getchannel("A").getbbox()[0], 720)
                self.assertGreater(layer.getchannel("A").getbbox()[2], 0)
            with Image.open(background) as image:
                self.assertEqual(image.mode, "RGB")

    def test_scene_sound_design_creates_full_length_audio(self):
        import shutil
        import unittest
        if not shutil.which("ffmpeg"):
            self.skipTest("ffmpeg is not installed")
        from storyverse import build_scene_sound_design
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "accents.wav"
            build_scene_sound_design(
                [1.2, 1.4],
                [
                    {"action": "A quiet character walks into the room."},
                    {"action": "A surprise reveal changes everything."},
                ],
                target,
            )
            self.assertTrue(target.is_file())
            self.assertGreater(target.stat().st_size, 1000)

    def test_animated_caption_fade_renders_a_video_clip(self):
        import shutil
        if not shutil.which("ffmpeg"):
            self.skipTest("ffmpeg is not installed")
        from PIL import Image
        from storyverse import image_clip
        with tempfile.TemporaryDirectory() as directory:
            bg = Path(directory) / "background.png"
            cap = Path(directory) / "caption.png"
            prop = Path(directory) / "prop.png"
            out = Path(directory) / "clip.mp4"
            Image.new("RGB", (720, 1280), (70, 55, 45)).save(bg)
            Image.new("RGBA", (1080, 1920), (0, 0, 0, 0)).save(cap)
            Image.new("RGBA", (720, 1280), (0, 0, 0, 0)).save(prop)
            image_clip(bg, cap, 1.0, out, 1, prop)
            self.assertTrue(out.is_file())
            self.assertGreater(out.stat().st_size, 1000)


if __name__ == "__main__":
    unittest.main()
