#!/usr/bin/env python3
"""Regenerate one Storyverse scene asset without rebuilding the entire reel.

Examples:
  python storyverse_studio.py --job output/20261210_203000 --scene scene_03 --regenerate image
  python storyverse_studio.py --job output/20261210_203000 --scene scene_03 --regenerate voice
  python storyverse_studio.py --job output/20261210_203000 --scene scene_03 --regenerate video
  python storyverse_studio.py --job output/20261210_203000 --scene scene_03 --regenerate all --demo

This uses the existing no-cost illustrated fallback. It does not call a paid image/video API.
"""
from __future__ import annotations

import argparse
import json
import pathlib
import shutil
import subprocess
import sys

import storyverse as sv
from storyverse_engine import (
    align_words_with_whisper,
    build_scene_prompt,
    cache_path,
    cached_generate,
    normalize_nepali_text,
    save_json,
    stable_cache_key,
    write_karaoke_ass,
)


def run_checked(command: list[str]) -> None:
    result = subprocess.run([str(part) for part in command], capture_output=True, text=True)
    if result.returncode:
        raise RuntimeError(
            f"Command failed: {' '.join(map(str, command))}\n{result.stderr[-1800:]}"
        )


def regenerate(job: pathlib.Path, scene_name: str, kind: str, demo: bool = False) -> pathlib.Path:
    story_file = job / "story.json"
    if not story_file.is_file():
        raise FileNotFoundError(f"story.json not found in job folder: {job}")
    story = json.loads(story_file.read_text(encoding="utf-8"))
    scenes = story.get("scenes") or []
    try:
        index = int(scene_name.lower().replace("scene_", "")) - 1
    except ValueError as exc:
        raise ValueError("Scene must look like scene_01, scene_02, etc.") from exc
    if index < 0 or index >= len(scenes):
        raise IndexError(f"{scene_name} is outside the story's {len(scenes)} scenes.")
    scene = scenes[index]
    scene["narration"] = normalize_nepali_text(scene.get("narration", ""))
    bible = story.get("visual_bible") or sv.build_character_bible(story)
    story["visual_bible"] = bible
    scene["visual_prompt"] = build_scene_prompt(scene, bible, index)

    assets = job / "scene_assets"
    assets.mkdir(parents=True, exist_ok=True)
    scene_dir = assets / f"scene_{index + 1:02d}"
    scene_dir.mkdir(parents=True, exist_ok=True)
    outputs: list[pathlib.Path] = []

    image_path = scene_dir / "image.jpg"
    voice_path = scene_dir / "voice.mp3"
    caption_path = scene_dir / "caption.png"
    video_path = scene_dir / "video.mp4"

    if kind in ("image", "all"):
        key = stable_cache_key(
            "studio-image-v1", bible.get("story_id"), index,
            scene.get("visual", ""), scene.get("narration", ""),
        )
        cached = cache_path(sv.ROOT / "cache", "studio-illustrations", key, ".jpg")
        cached_generate(cached, lambda target: sv.create_scene_art(scene, story, index, target))
        shutil.copy2(cached, image_path)
        outputs.append(image_path)

    if kind in ("voice", "all"):
        key = stable_cache_key(
            "studio-voice-v1", scene["narration"], demo, sv.VOICE,
            __import__("os").getenv("ELEVENLABS_MODEL_ID", "eleven_v4"),
            __import__("os").getenv("ELEVENLABS_VOICE_ID", ""),
        )
        cached = cache_path(sv.ROOT / "cache", "studio-voice", key, ".mp3")
        cached_generate(cached, lambda target: sv.make_voice(scene["narration"], target, demo))
        shutil.copy2(cached, voice_path)
        outputs.append(voice_path)

    if kind in ("video", "all"):
        if not image_path.is_file():
            raise FileNotFoundError(f"Generate the image first: {image_path}")
        if not voice_path.is_file():
            raise FileNotFoundError(f"Generate the voice first: {voice_path}")
        sv.caption_png(scene["narration"], caption_path)
        duration = sv.probe_duration(voice_path) + sv.LEAD + sv.GAP
        padded_voice = scene_dir / "voice_padded.wav"
        run_checked([
            "ffmpeg", "-y", "-i", str(voice_path), "-af",
            f"adelay={int(sv.LEAD * 1000)}|{int(sv.LEAD * 1000)},apad=pad_dur={sv.GAP}",
            "-ar", "44100", "-ac", "2", "-t", f"{duration:.3f}", str(padded_voice),
        ])
        visual_only = scene_dir / "visual_only.mp4"
        sv.image_clip(str(image_path), str(caption_path), f"{duration:.3f}", str(visual_only))
        run_checked([
            "ffmpeg", "-y", "-i", str(visual_only), "-i", str(padded_voice),
            "-map", "0:v:0", "-map", "1:a:0", "-c:v", "copy", "-c:a", "aac",
            "-b:a", "192k", "-shortest", "-movflags", "+faststart", str(video_path),
        ])
        outputs.append(video_path)

    save_json(story_file, story)
    return scene_dir


def main() -> int:
    parser = argparse.ArgumentParser(description="Regenerate individual Storyverse scene assets.")
    parser.add_argument("--job", required=True, help="Existing output job directory containing story.json")
    parser.add_argument("--scene", required=True, help="Scene identifier, e.g. scene_03")
    parser.add_argument("--regenerate", required=True, choices=("image", "voice", "video", "all"))
    parser.add_argument("--demo", action="store_true", help="Use synthetic audio; no voice service")
    parser.add_argument("--align", action="store_true", help="Also write optional Whisper word-timing JSON and ASS")
    args = parser.parse_args()

    job = pathlib.Path(args.job).resolve()
    scene_dir = regenerate(job, args.scene, args.regenerate, args.demo)
    if args.align:
        audio = scene_dir / "voice.mp3"
        if not audio.is_file():
            raise FileNotFoundError(f"Generate voice first: {audio}")
        words = align_words_with_whisper(audio)
        save_json(scene_dir / "word_timings.json", words)
        write_karaoke_ass(words, scene_dir / "captions.ass")
        print(f"Word timing: {scene_dir / 'word_timings.json'}")
        print(f"ASS captions: {scene_dir / 'captions.ass'}")
    print(f"Scene assets: {scene_dir}")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"Storyverse Studio error: {exc}", file=sys.stderr)
        raise SystemExit(1)
