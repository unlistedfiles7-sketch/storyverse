"""Honest production-readiness checks for StoryVerse outputs."""
from __future__ import annotations
from typing import Any


def evaluate_quality(scene_count: int, visual_credits: list[dict[str, Any]],
                     demo: bool, voice_provider: str,
                     visual_mode: str = "illustrated") -> dict[str, Any]:
    """Check that every scene has a traceable asset; this is not an aesthetic score."""
    mode = str(visual_mode or "illustrated").strip().lower()
    valid_scene_ids = {
        int(item["scene"]) for item in visual_credits
        if str(item.get("scene", "")).isdigit()
        and (mode == "illustrated"
             and item.get("provider") == "StoryVerse Original Illustration"
             or mode == "footage" and item.get("provider") != "StoryVerse Original Illustration")
    }
    coverage = len(valid_scene_ids) / max(1, int(scene_count))
    reasons: list[str] = []
    if demo:
        reasons.append("Demo mode uses synthetic narration and is for pipeline testing only.")
    if scene_count < 6:
        reasons.append(f"Only {scene_count} scenes were rendered; production stories require at least 6.")
    if coverage < 0.8:
        asset_label = "original illustrated assets" if mode == "illustrated" else "credited footage assets"
        reasons.append(f"Only {len(valid_scene_ids)}/{scene_count} scenes have valid {asset_label}; visual asset coverage must reach 80%.")
    if voice_provider == "synthetic_demo":
        reasons.append("Synthetic test audio is not narration.")
    return {
        "schema_version": 2, "ready_for_publishing": not reasons,
        "scene_count": int(scene_count), "visual_mode": mode,
        "visual_asset_scene_count": len(valid_scene_ids),
        "visual_asset_coverage": round(coverage, 3), "voice_provider": voice_provider,
        "demo": bool(demo), "blocking_reasons": reasons,
    }
