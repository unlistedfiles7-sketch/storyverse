"""Honest production-readiness checks for StoryVerse outputs."""
from __future__ import annotations
from typing import Any


def evaluate_quality(scene_count: int, visual_credits: list[dict[str, Any]],
                     demo: bool, voice_provider: str) -> dict[str, Any]:
    """Fail closed: a rendered MP4 is not automatically publish-ready."""
    sourced = sorted({int(x["scene"]) for x in visual_credits
                      if str(x.get("scene", "")).isdigit()})
    coverage = len(sourced) / max(1, int(scene_count))
    reasons: list[str] = []
    if demo:
        reasons.append("Demo mode uses synthetic narration and is for pipeline testing only.")
    if scene_count < 6:
        reasons.append(f"Only {scene_count} scenes were rendered; production stories require at least 6.")
    if coverage < 0.8:
        reasons.append(f"Only {len(sourced)}/{scene_count} scenes use credited source visuals; procedural fallback art is not publish-ready.")
    if voice_provider == "synthetic_demo":
        reasons.append("Synthetic test audio is not narration.")
    return {
        "schema_version": 1, "ready_for_publishing": not reasons,
        "scene_count": int(scene_count), "credited_visual_scene_count": len(sourced),
        "visual_coverage": round(coverage, 3), "voice_provider": voice_provider,
        "demo": bool(demo), "blocking_reasons": reasons,
    }
