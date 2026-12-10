import unittest
from storyverse_quality import evaluate_quality


class StoryverseQualityTests(unittest.TestCase):
    def test_demo_is_never_publish_ready(self):
        report = evaluate_quality(6, [{"scene": i} for i in range(1, 7)], True, "synthetic_demo")
        self.assertFalse(report["ready_for_publishing"])
        self.assertTrue(report["blocking_reasons"])

    def test_missing_visual_coverage_blocks_publishing(self):
        report = evaluate_quality(6, [{"scene": 1}, {"scene": 2}], False, "Edge TTS")
        self.assertFalse(report["ready_for_publishing"])
        self.assertEqual(report["credited_visual_scene_count"], 2)

    def test_six_scene_sourced_render_passes_gate(self):
        report = evaluate_quality(6, [{"scene": i} for i in range(1, 7)], False, "ElevenLabs")
        self.assertTrue(report["ready_for_publishing"])


if __name__ == "__main__":
    unittest.main()
