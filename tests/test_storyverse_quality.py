import unittest
from storyverse_quality import evaluate_quality


class StoryverseQualityTests(unittest.TestCase):
    def test_demo_is_never_publish_ready(self):
        report = evaluate_quality(6, [{"scene": i} for i in range(1, 7)], True, "synthetic_demo")
        self.assertFalse(report["ready_for_publishing"])
        self.assertTrue(report["blocking_reasons"])

    def test_missing_visual_coverage_blocks_publishing(self):
        report = evaluate_quality(6, [{"scene": 1, "provider": "Wikimedia Commons"}, {"scene": 2, "provider": "Internet Archive"}], False, "Edge TTS", "footage")
        self.assertFalse(report["ready_for_publishing"])
        self.assertEqual(report["visual_asset_scene_count"], 2)

    def test_six_scene_sourced_render_passes_gate(self):
        report = evaluate_quality(6, [{"scene": i, "provider": "Wikimedia Commons"} for i in range(1, 7)], False, "ElevenLabs", "footage")
        self.assertTrue(report["ready_for_publishing"])

    def test_original_illustrations_count_as_valid_visual_assets(self):
        credits = [
            {"scene": i, "provider": "StoryVerse Original Illustration"}
            for i in range(1, 7)
        ]
        report = evaluate_quality(6, credits, False, "Edge TTS", "illustrated")
        self.assertTrue(report["ready_for_publishing"])
        self.assertEqual(report["visual_asset_coverage"], 1.0)
        self.assertEqual(report["visual_mode"], "illustrated")

    def test_footage_mode_does_not_count_procedural_illustrations(self):
        credits = [
            {"scene": i, "provider": "StoryVerse Original Illustration"}
            for i in range(1, 7)
        ]
        report = evaluate_quality(6, credits, False, "Edge TTS", "footage")
        self.assertFalse(report["ready_for_publishing"])


if __name__ == "__main__":
    unittest.main()
