#!/usr/bin/env python3
"""
Storyverse v2: cinematic Nepali story reel + poster, with Veo (Gemini API) video scenes.

Pipeline: Gemini writes story + scene prompts -> Veo makes one 9:16 clip per scene
          -> Nepali voiceover (edge-tts) -> captions -> mood-matched music, auto-ducked
          -> reel.mp4 + poster.png + caption.txt

Usage:
    python storyverse.py                         # random theme
    python storyverse.py --theme "a father's sacrifice"
    python storyverse.py --demo                  # offline test, no API keys, fake clips/voice
Key (environment variable): GEMINI_API_KEY
"""
import argparse
import asyncio
import datetime
import json
import os
import pathlib
import random
import re
import subprocess
import tempfile
import time

from PIL import Image, ImageDraw, ImageFont, features

ROOT = pathlib.Path(__file__).parent
MUSIC_DIR = ROOT / "assets" / "music"      # optional subfolders: emotional/ hopeful/ uplifting/
FONT_PATH = os.getenv("STORYVERSE_FONT", str(ROOT / "assets" / "NotoSansDevanagari-Bold.ttf"))
VOICE = os.getenv("STORYVERSE_VOICE", "ne-NP-HemkalaNeural")   # or ne-NP-SagarNeural
TEXT_MODEL = os.getenv("STORYVERSE_TEXT_MODEL", "gemini-3.5-flash-lite")
VEO_MODEL = os.getenv("STORYVERSE_VEO_MODEL", "veo-3.1-generate-preview")
VEO_RES = os.getenv("STORYVERSE_VEO_RES", "720p")
BRAND = "Storyverse"
W, H, FPS = 1080, 1920, 30
LEAD = 0.25          # silence before each line
GAP = 0.6            # pause after each line
MIN_SCENE, MAX_SCENE = 4.0, 8.0     # Veo clips are 8 seconds
OUTRO_SECS = 2.5     # silent outro: music comes up
MUSIC_VOL = 0.6      # music level when nobody is speaking; sidechain ducks it under the voice

LOOK = ("Cinematic realistic film look, 35mm, warm golden-hour natural light, shallow depth of field, "
        "gentle camera movement, authentic Nepali hill-village setting, emotional and understated.")
NEGATIVE = "text, subtitles, captions, watermark, logo, speech, dialogue, distorted faces, extra fingers"

THEMES = [
    "a mother's silent sacrifice so her son can study",
    "a father sells his treasured watch for his son's school fees",
    "a poor student who keeps going and finally graduates",
    "a migrant worker's phone call home on a festival night",
    "an old teacher remembered by the student he never gave up on",
    "kindness to a stranger that returns years later",
]
PALETTES = [((20, 30, 70), (120, 60, 140)), ((10, 60, 70), (30, 120, 100)),
            ((70, 25, 40), (200, 100, 70)), ((25, 25, 45), (90, 90, 160))]

DEMO_STORY = {
    "title": "आमाको माया",
    "character_sheet": "A Nepali boy aged 12 with short black hair, navy sweater; his mother in her 40s, maroon shawl.",
    "music_mood": "emotional",
    "scenes": [
        {"narration": "पहाडको सानो गाउँमा रामु आमासँग बस्थ्यो।", "visual": "Boy looks over misty hills at sunrise."},
        {"narration": "आमा हरेक बिहान उसको लागि चिया बनाउँथिन्।", "visual": "Mother prepares tea in a mud kitchen."},
        {"narration": "रातभर आमा उसको स्वेटर सिउँथिन्।", "visual": "Mother stitches a sweater by lamplight."},
        {"narration": "आज रामु डाक्टर बनेको छ।", "visual": "Grown man in white coat hugs his mother."},
    ],
    "poster_quote": "आमाको माया सबैभन्दा ठूलो सम्पत्ति हो।",
    "caption": "तपाईंको आमाले तपाईंको लागि के त्याग गर्नुभयो? कमेन्टमा लेख्नुहोस् 💛",
    "hashtags": ["#storyverse", "#nepalistory", "#mothersacrifice", "#nepal", "#emotional"],
}


# ------------------------------------------------------------ helpers
def run(cmd):
    r = subprocess.run([str(c) for c in cmd], capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(f"Command failed: {' '.join(map(str, cmd))}\n{r.stderr[-1500:]}")
    return r.stdout


def probe_duration(path):
    return float(run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                      "-of", "default=nw=1:nk=1", path]).strip())


def load_font(size):
    if not pathlib.Path(FONT_PATH).exists():
        raise SystemExit(f"Font not found: {FONT_PATH}\nPut NotoSansDevanagari-Bold.ttf in assets/.")
    if features.check("raqm"):
        return ImageFont.truetype(FONT_PATH, size, layout_engine=ImageFont.Layout.RAQM)
    print("WARNING: Pillow lacks libraqm; Nepali conjuncts may render wrongly (pip install -U pillow).")
    return ImageFont.truetype(FONT_PATH, size)


def wrap(draw, text, font, max_w):
    lines, cur = [], ""
    for word in text.split():
        trial = (cur + " " + word).strip()
        if draw.textlength(trial, font=font) <= max_w:
            cur = trial
        else:
            if cur:
                lines.append(cur)
            cur = word
    if cur:
        lines.append(cur)
    return lines


def gradient(size, c1, c2):
    w, h = size
    img = Image.new("RGB", size)
    d = ImageDraw.Draw(img)
    for y in range(h):
        t = y / (h - 1)
        d.line([(0, y), (w, y)], fill=tuple(int(c1[i] + (c2[i] - c1[i]) * t) for i in range(3)))
    return img


def caption_png(text, path, size=64, center_y=0.74):
    img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    font = load_font(size)
    lines = wrap(d, text, font, W - 200)
    lh = int(size * 1.55)
    top = int(H * center_y - lh * len(lines) / 2)
    d.rounded_rectangle([60, top - 36, W - 60, top + lh * len(lines) + 26], radius=36, fill=(0, 0, 0, 140))
    for i, line in enumerate(lines):
        d.text(((W - d.textlength(line, font=font)) / 2, top + i * lh), line, font=font, fill="white")
    img.save(path)


# ------------------------------------------------------------ story (Gemini)
def generate_story(theme):
    from google import genai
    from google.genai import types

    prompt = f"""Create a short emotional story for an Instagram reel, narrated in simple natural NEPALI (Devanagari).
Theme: {theme}

Return ONLY valid JSON (no markdown) with keys:
- "title": Nepali title (max 5 words)
- "character_sheet": ENGLISH description of every recurring character (age, face, hair, clothing, colours) and the village setting. It is pasted into every video prompt so characters look the same in each scene. Be specific.
- "music_mood": one of "emotional", "hopeful", "uplifting"
- "scenes": list of exactly 6 objects, each with
    "narration": 1 short Nepali sentence (max 16 words), the story told in order with an emotional turn and a hopeful ending
    "visual": ENGLISH, 1-2 sentences: what the camera sees (action, framing, emotion, light). No text, no dialogue.
- "poster_quote": strongest Nepali line (max 14 words)
- "caption": Nepali Instagram caption (2-3 lines) ending with a question that invites comments
- "hashtags": 8 hashtags including #storyverse"""

    client = genai.Client(api_key=os.getenv("GEMINI_API_KEY"))
    config = types.GenerateContentConfig(
        response_mime_type="application/json",
        temperature=0.9,
        max_output_tokens=3000,
    )

    # Retry temporary capacity errors, then try a second supported Gemini model.
    last_error = None
    response = None
    models_to_try = [TEXT_MODEL]
    if TEXT_MODEL != "gemini-4-hydrogen":
        models_to_try.append("gemini-4-hydrogen")

    for model_name in models_to_try:
        for attempt in range(3):
            try:
                print(f"  story model: {model_name} (attempt {attempt + 1}/3)")
                response = client.models.generate_content(
                    model=model_name,
                    contents=prompt,
                    config=config,
                )
                if response.text:
                    break
                raise RuntimeError(f"Gemini model {model_name} returned an empty response.")
            except Exception as exc:
                last_error = exc
                status_code = getattr(exc, "code", None)
                if status_code is None:
                    status_code = getattr(exc, "status_code", None)
                message = str(exc).lower()
                temporary = status_code in (429, 500, 502, 503, 504) or any(
                    marker in message for marker in ("503", "unavailable", "high demand", "overloaded", "429")
                )
                if not temporary:
                    raise
                if attempt < 2:
                    delay = 5 * (2 ** attempt)
                    print(f"  Gemini temporarily unavailable; retrying in {delay}s: {exc}")
                    time.sleep(delay)
                else:
                    print(f"  {model_name} still unavailable after retries.")
        if response is not None and response.text:
            break
        response = None

    if response is None or not response.text:
        raise RuntimeError(f"All Gemini story models failed after retries: {last_error}")
    story = json.loads(response.text)
    if len(story.get("scenes", [])) != 6:
        raise ValueError("Gemini story must contain exactly 6 scenes.")
    return story


# ------------------------------------------------------------ voice
async def _tts(text, path):
    import edge_tts
    await edge_tts.Communicate(text, VOICE, rate="-5%").save(str(path))


def make_voice(text, path, demo):
    if demo:
        run(["ffmpeg", "-y", "-f", "lavfi", "-i", f"sine=frequency=220:duration={max(1.5, len(text) * 0.07)}", path])
    else:
        asyncio.run(_tts(text, path))


# ------------------------------------------------------------ video clips (Veo)
def veo_clip(prompt, dest, retries=2):
    """Generate one 8s 9:16 clip with Veo via the Gemini API. Returns True on success."""
    from google import genai
    from google.genai import types
    client = genai.Client()  # reads GEMINI_API_KEY
    for attempt in range(retries + 1):
        try:
            try:
                cfg = types.GenerateVideosConfig(aspect_ratio="9:16", resolution=VEO_RES, negative_prompt=NEGATIVE)
            except Exception:
                cfg = None
            op = client.models.generate_videos(model=VEO_MODEL, prompt=prompt, config=cfg)
            waited = 0
            while not op.done:
                time.sleep(10)
                waited += 10
                if waited > 900:
                    raise TimeoutError("Veo took too long")
                op = client.operations.get(op)
            vids = op.response.generated_videos if op.response else None
            if not vids:
                raise RuntimeError("no video returned (possibly blocked by safety filters)")
            client.files.download(file=vids[0].video)
            vids[0].video.save(str(dest))
            return True
        except Exception as e:
            print(f"    Veo attempt {attempt + 1} failed: {e}")
            time.sleep(8)
    return False


def fake_clip(dest, idx):
    run(["ffmpeg", "-y", "-f", "lavfi", "-i", f"testsrc2=size=720x1280:rate=24:duration=8",
         "-f", "lavfi", "-i", "sine=frequency=330:duration=8", "-shortest", "-pix_fmt", "yuv420p", dest])


def image_clip(img_path, cap_path, d, out):
    """Fallback visual (used if Veo fails for a scene): slow-zoom still."""
    run(["ffmpeg", "-y", "-loop", "1", "-framerate", FPS, "-t", d, "-i", img_path, "-i", cap_path,
         "-filter_complex",
         f"[0:v]scale=1188:2112:force_original_aspect_ratio=increase,crop=1188:2112,"
         f"zoompan=z='min(zoom+0.0005,1.10)':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)'"
         f":d=1:s={W}x{H}:fps={FPS}[bg];[bg][1:v]overlay=0:0,format=yuv420p[v]",
         "-map", "[v]", "-t", d, "-r", FPS, "-c:v", "libx264", "-preset", "veryfast", "-crf", 20, out])


def video_clip(src, cap_path, d, out):
    """Scale Veo clip to 1080x1920, burn caption, trim/extend to d seconds, drop Veo's audio."""
    run(["ffmpeg", "-y", "-i", src, "-i", cap_path, "-filter_complex",
         f"[0:v]scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},fps={FPS},"
         f"tpad=stop_mode=clone:stop_duration=8[bg];[bg][1:v]overlay=0:0,trim=duration={d},"
         f"setpts=PTS-STARTPTS,format=yuv420p[v]",
         "-map", "[v]", "-an", "-r", FPS, "-c:v", "libx264", "-preset", "veryfast", "-crf", 20, out])


# ------------------------------------------------------------ music
def pick_music(mood):
    for folder in (MUSIC_DIR / mood, MUSIC_DIR):
        tracks = [p for p in folder.glob("*") if p.suffix.lower() in (".mp3", ".wav", ".m4a")] if folder.exists() else []
        if tracks:
            return random.choice(tracks)
    return None


# ------------------------------------------------------------ reel
def build_reel(story, workdir, out_path, demo):
    wd = pathlib.Path(workdir)
    scenes = story["scenes"]
    vclips, aclips, firstframes = [], [], []

    for i, sc in enumerate(scenes):
        print(f"  scene {i + 1}/{len(scenes)}")
        mp3 = wd / f"v{i}.mp3"
        make_voice(sc["narration"], mp3, demo)
        dv = probe_duration(mp3)
        tempo = 1.0
        total_voice = dv + LEAD + GAP
        if total_voice > MAX_SCENE:                       # speak a little faster instead of cutting
            tempo = min(1.3, dv / (MAX_SCENE - LEAD - GAP))
            total_voice = dv / tempo + LEAD + GAP
        d = round(min(MAX_SCENE, max(MIN_SCENE, total_voice)), 3)

        wav = wd / f"a{i}.wav"
        run(["ffmpeg", "-y", "-i", mp3, "-af",
             f"atempo={tempo},adelay={int(LEAD * 1000)}|{int(LEAD * 1000)},apad=whole_dur={d}",
             "-ar", 44100, "-ac", 2, "-t", d, wav])
        aclips.append(wav)

        cap = wd / f"cap{i}.png"
        caption_png(sc["narration"], cap)

        clip_src = wd / f"veo{i}.mp4"
        prompt = (f"{LOOK} Characters and setting: {story['character_sheet']} "
                  f"Scene: {sc['visual']} No speech, no on-screen text.")
        if demo:
            fake_clip(clip_src, i)
            ok = True
        else:
            ok = veo_clip(prompt, clip_src)
        out = wd / f"clip{i}.mp4"
        if ok and clip_src.exists():
            video_clip(clip_src, cap, d, out)
        else:
            print("    using fallback still for this scene")
            bg = wd / f"bg{i}.jpg"
            gradient((W, H), *PALETTES[i % len(PALETTES)]).save(bg)
            image_clip(bg, cap, d, out)
        vclips.append(out)

    # silent outro on the last frame: music rises
    last_png = wd / "last.png"
    run(["ffmpeg", "-y", "-sseof", "-0.2", "-i", vclips[-1], "-frames:v", 1, last_png])
    outro_cap = wd / "cap_outro.png"
    caption_png(BRAND, outro_cap, size=96, center_y=0.5)
    outro = wd / "clip_outro.mp4"
    image_clip(last_png, outro_cap, OUTRO_SECS, outro)
    vclips.append(outro)
    run(["ffmpeg", "-y", "-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo", "-t", OUTRO_SECS, wd / "a_outro.wav"])
    aclips.append(wd / "a_outro.wav")

    (wd / "v.txt").write_text("".join(f"file '{c.name}'\n" for c in vclips))
    (wd / "a.txt").write_text("".join(f"file '{c.name}'\n" for c in aclips))
    run(["ffmpeg", "-y", "-f", "concat", "-safe", 0, "-i", wd / "v.txt", "-c", "copy", wd / "video.mp4"])
    run(["ffmpeg", "-y", "-f", "concat", "-safe", 0, "-i", wd / "a.txt", "-c", "copy", wd / "voice.wav"])
    total = probe_duration(wd / "video.mp4")

    music = pick_music(story.get("music_mood", "emotional"))
    if demo and not music:
        music = wd / "music.wav"
        run(["ffmpeg", "-y", "-f", "lavfi", "-i", "sine=frequency=110:duration=20", music])
    if music is None:
        print("  WARNING: no music found in assets/music/ - reel will have voice only.")
        run(["ffmpeg", "-y", "-i", wd / "video.mp4", "-i", wd / "voice.wav", "-map", "0:v", "-map", "1:a",
             "-c:v", "copy", "-c:a", "aac", "-b:a", 192000, "-t", total, "-movflags", "+faststart", out_path])
    else:
        print(f"  music: {music.name}")
        # voice drives a sidechain compressor: music ducks under speech, rises in silent moments
        flt = (f"[2:a]volume={MUSIC_VOL}[m];[1:a]asplit=2[v1][v2];"
               f"[m][v2]sidechaincompress=threshold=0.02:ratio=14:attack=30:release=700[duck];"
               f"[v1][duck]amix=inputs=2:duration=first:normalize=0,"
               f"afade=t=out:st={max(0, total - 1.5)}:d=1.5[a]")
        run(["ffmpeg", "-y", "-i", wd / "video.mp4", "-i", wd / "voice.wav", "-stream_loop", -1, "-i", music,
             "-filter_complex", flt, "-map", "0:v", "-map", "[a]", "-c:v", "copy", "-c:a", "aac",
             "-b:a", "192k", "-t", total, "-movflags", "+faststart", out_path])

    # a frame from scene 2 becomes the poster background
    run(["ffmpeg", "-y", "-ss", 3, "-i", vclips[min(1, len(vclips) - 2)], "-frames:v", 1,
         wd / "poster_bg.png"])
    return wd / "poster_bg.png"


# ------------------------------------------------------------ poster
def build_poster(story, path, bg_frame=None):
    pw, ph = 1080, 1350
    if bg_frame and pathlib.Path(bg_frame).exists():
        src = Image.open(bg_frame).convert("RGB")
        scale = max(pw / src.width, ph / src.height)
        src = src.resize((int(src.width * scale), int(src.height * scale)))
        l, t = (src.width - pw) // 2, (src.height - ph) // 2
        img = src.crop((l, t, l + pw, t + ph))
    else:
        img = gradient((pw, ph), *random.choice(PALETTES))
    shade = Image.new("RGBA", (pw, ph), (0, 0, 0, 0))
    sd = ImageDraw.Draw(shade)
    for y in range(ph):
        sd.line([(0, y), (pw, y)], fill=(0, 0, 0, int(70 + 130 * y / ph)))
    img = Image.alpha_composite(img.convert("RGBA"), shade).convert("RGB")
    d = ImageDraw.Draw(img)
    big, mid, small = load_font(80), load_font(56), load_font(40)
    lines = wrap(d, story["poster_quote"], big, pw - 180)
    lh = 130
    top = ph * 0.55 - len(lines) * lh / 2
    for i, line in enumerate(lines):
        d.text((pw / 2, top + i * lh), line, font=big, fill="white", anchor="mm")
    y = top + len(lines) * lh + 20
    d.line([(pw / 2 - 80, y), (pw / 2 + 80, y)], fill="white", width=4)
    d.text((pw / 2, y + 65), story["title"], font=mid, fill="white", anchor="mm")
    d.text((pw / 2, ph - 80), f"— {BRAND} —", font=small, fill="white", anchor="mm")
    img.save(path)


# ------------------------------------------------------------ main
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--theme")
    ap.add_argument("--out", default=str(ROOT / "output"))
    ap.add_argument("--demo", action="store_true", help="offline test: sample story, fake clips and voice")
    args = ap.parse_args()

    if not args.demo:
        for key in ("GEMINI_API_KEY",):
            if not os.getenv(key):
                raise SystemExit(f"Missing environment variable: {key}")

    out = pathlib.Path(args.out) / datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    out.mkdir(parents=True, exist_ok=True)

    print("1/4 Writing story...")
    story = DEMO_STORY if args.demo else generate_story(args.theme or random.choice(THEMES))
    (out / "story.json").write_text(json.dumps(story, ensure_ascii=False, indent=2), encoding="utf-8")

    print("2/4 Building reel (Veo clips take a few minutes)...")
    with tempfile.TemporaryDirectory() as tmp:
        bg = build_reel(story, tmp, out / "reel.mp4", args.demo)
        print("3/4 Building poster...")
        build_poster(story, out / "poster.png", bg)

    print("4/4 Saving caption...")
    (out / "caption.txt").write_text(story["caption"] + "\n\n" + " ".join(story["hashtags"]), encoding="utf-8")
    print(f"Done! Files in: {out}")


if __name__ == "__main__":
    main()