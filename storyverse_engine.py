"""Reusable production helpers for Storyverse's continuity-aware pipeline.

This module deliberately uses only the Python standard library. Optional Whisper
alignment is loaded lazily so the normal GitHub Actions render stays lightweight.
"""
from __future__ import annotations

import hashlib
import json
import os
import pathlib
import re
import tempfile
import unicodedata
from typing import Any, Callable

ENGINE_VERSION = "1.0"


def normalize_nepali_text(text: str) -> str:
    """Normalize Unicode and common currency notation without guessing number names.

    ASCII digits are converted to Devanagari digits. Number-to-word conversion is
    intentionally not guessed: Nepali dates, decimals and large amounts need
    context-aware wording and should be written out by the story model.
    """
    value = unicodedata.normalize("NFC", str(text or ""))
    value = re.sub(r"(?i)(?:npr\.?|rs\.?|रु\.?|रू\.?)[ \t]*", "रुपैयाँ ", value)
    devanagari_digits = str.maketrans("0123456789", "०१२३४५६७८९")
    value = value.translate(devanagari_digits)
    value = re.sub(r"[ \t]+", " ", value)
    value = re.sub(r" *([,;:!?।]) *", r"\1 ", value)
    value = re.sub(r" +", " ", value).strip()
    return value


def build_character_bible(story: dict[str, Any]) -> dict[str, Any]:
    """Create a stable, versioned visual bible from the story's cast description."""
    title = str(story.get("title") or "untitled")
    cast = str(story.get("character_sheet") or "Keep the same characters and clothing across all scenes.")
    digest = hashlib.sha256((title + "\n" + cast).encode("utf-8")).hexdigest()[:12]
    return {
        "schema_version": 1,
        "engine_version": ENGINE_VERSION,
        "story_id": digest,
        "title": title,
        "cast_description": cast,
        "visual_style": {
            "format": "vertical 9:16 illustrated Nepali story reel",
            "look": "hand-inked 2D illustrated story animation; expressive readable characters; warm textured parchment and ink outlines",
            "palette": ["warm amber", "muted teal", "earth brown", "deep navy"],
            "lighting": "motivated natural light; consistent time-of-day within a scene",
            "camera": "alternating object inserts, expressive close-ups, and character two-shots; illustrated depth and clear silhouettes",
            "continuity": [
                "Preserve each recurring character's face, age, hairstyle and clothing.",
                "Do not add or remove accessories between adjacent scenes.",
                "Keep geography, weather and time-of-day continuity plausible.",
                "Never render text, subtitles, logos or watermarks inside the image."
            ]
        },
        "characters": [{
            "id": "cast_primary",
            "description": cast,
            "identity_lock": True
        }]
    }


def build_scene_prompt(scene: dict[str, Any], bible: dict[str, Any], index: int) -> str:
    """Inject the same character and visual rules into every scene prompt."""
    style = bible["visual_style"]
    return (
        f"STORYVERSE CHARACTER BIBLE — {bible['story_id']}\n"
        f"FIXED CAST: {bible['cast_description']}\n"
        f"STYLE: {style['look']}; {style['format']}.\n"
        f"PALETTE: {', '.join(style['palette'])}.\n"
        f"LIGHTING: {style['lighting']}. CAMERA: {style['camera']}.\n"
        f"CONTINUITY RULES: {' '.join(style['continuity'])}\n"
        f"SCENE {index + 1}: {scene.get('visual', '')}\n"
        f"SHOT TYPE: {scene.get('shot_type', 'medium')}. ACTION: {scene.get('action', '')}. "
        f"EMOTION: {scene.get('emotion', '')}. PROP: {scene.get('prop', '')}.\n"
        "Show one clear, filmable action. Match the same cast identity exactly. "
        "Keep the composition readable at phone size and leave the lower caption-safe area uncluttered."
    )


def stable_cache_key(*parts: Any) -> str:
    payload = json.dumps(parts, ensure_ascii=False, sort_keys=True, default=str)
    return hashlib.sha256((ENGINE_VERSION + payload).encode("utf-8")).hexdigest()


def cache_path(root: str | pathlib.Path, kind: str, key: str, suffix: str) -> pathlib.Path:
    safe_kind = re.sub(r"[^a-zA-Z0-9_-]", "_", kind)
    safe_suffix = suffix if suffix.startswith(".") else "." + suffix
    return pathlib.Path(root) / safe_kind / key[:2] / (key + safe_suffix)


def cached_generate(
    destination: str | pathlib.Path,
    producer: Callable[[pathlib.Path], Any],
) -> pathlib.Path:
    """Generate once into a temporary file, then atomically publish the cache entry."""
    target = pathlib.Path(destination)
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.is_file() and target.stat().st_size:
        return target
    fd, temporary_name = tempfile.mkstemp(prefix=target.stem + ".", suffix=target.suffix, dir=target.parent)
    os.close(fd)
    temporary = pathlib.Path(temporary_name)
    try:
        producer(temporary)
        if not temporary.is_file() or temporary.stat().st_size == 0:
            raise RuntimeError(f"Generator did not create a non-empty asset: {target.name}")
        os.replace(temporary, target)
    finally:
        temporary.unlink(missing_ok=True)
    return target


def align_words_with_whisper(audio_path: str | pathlib.Path, model_name: str = "small") -> list[dict[str, Any]]:
    """Optional local Whisper word timestamps; returns estimated timings, not perfect alignment."""
    try:
        import whisper  # type: ignore
    except ImportError as exc:
        raise RuntimeError(
            "Word alignment requires optional package 'openai-whisper' and its local model files."
        ) from exc
    model = whisper.load_model(model_name)
    result = model.transcribe(
        str(audio_path),
        language="ne",
        word_timestamps=True,
        initial_prompt="यो नेपाली कथा हो।",
        fp16=False,
    )
    words: list[dict[str, Any]] = []
    for segment in result.get("segments", []):
        for item in segment.get("words") or []:
            words.append({
                "word": str(item.get("word", "")).strip(),
                "start": max(0.0, float(item.get("start", 0.0))),
                "end": max(0.0, float(item.get("end", 0.0))),
            })
    return [item for item in words if item["word"] and item["end"] >= item["start"]]


def save_json(path: str | pathlib.Path, data: Any) -> pathlib.Path:
    target = pathlib.Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return target

def write_karaoke_ass(words: list[dict[str, Any]], path: str | pathlib.Path,
                      font_name: str = "Noto Sans Devanagari") -> pathlib.Path:
    """Write phrase-level ASS karaoke events from Whisper's estimated word timings."""
    def ass_time(seconds: float) -> str:
        centiseconds = max(0, round(float(seconds) * 100))
        hours, remainder = divmod(centiseconds, 360000)
        minutes, remainder = divmod(remainder, 6000)
        whole_seconds, cs = divmod(remainder, 100)
        return f"{hours}:{minutes:02d}:{whole_seconds:02d}.{cs:02d}"

    clean = [
        {"word": str(item.get("word", "")).strip(),
         "start": max(0.0, float(item.get("start", 0.0))),
         "end": max(0.0, float(item.get("end", 0.0)))}
        for item in words
        if str(item.get("word", "")).strip()
    ]
    clean = [item for item in clean if item["end"] > item["start"]]
    lines = [
        "[Script Info]", "ScriptType: v4.00+", "PlayResX: 1080", "PlayResY: 1920",
        "ScaledBorderAndShadow: yes", "WrapStyle: 2", "",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding",
        f"Style: Karaoke,{font_name},66,&H00FFFFFF,&H0000D7FF,&H00101010,&H96000000,-1,0,0,0,100,100,0,0,1,4,1,2,90,90,330,1",
        "", "[Events]",
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
    ]
    # Five-word phrases keep lines readable on a phone while retaining word-level timing.
    for offset in range(0, len(clean), 5):
        group = clean[offset:offset + 5]
        if not group:
            continue
        start, end = group[0]["start"], group[-1]["end"]
        if end <= start:
            continue
        chunks = []
        for item in group:
            next_start = group[group.index(item) + 1]["start"] if group.index(item) + 1 < len(group) else item["end"]
            duration = max(1, round((max(item["end"], next_start) - item["start"]) * 100))
            word = item["word"].replace("{", "\\{").replace("}", "\\}")
            chunks.append(f"{{\\kf{duration}}}{word}")
        text = " ".join(chunks)
        lines.append(
            f"Dialogue: 0,{ass_time(start)},{ass_time(end)},Karaoke,,0,0,0,,{{\\an2}}{text}"
        )
    target = pathlib.Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return target

