#!/usr/bin/env python3
"""
Storyverse: Nepali vertical story reel + poster.

Pipeline: Gemini writes story -> licensed archive footage / Commons stills /
          procedural illustrated fallback -> Nepali voiceover -> captions ->
          original instrumental score with voice-driven ducking ->
          reel.mp4 + poster.png + publishing package.

No AI video provider is currently wired in; Veo/LTX/Wan are future adapters.

Usage:
    python storyverse.py                         # random theme
    python storyverse.py --theme "a father's sacrifice"
    python storyverse.py --demo                  # offline test, no API keys, fake clips/voice
Key (environment variable): GEMINI_API_KEY
"""
import argparse
import asyncio
import copy
import datetime
import json
import math
import urllib.parse
import urllib.request
import io
import html
import os
import pathlib
import random
import re
import subprocess
import tempfile
import time
import wave
import struct

from PIL import Image, ImageDraw, ImageFont, features

from storyverse_engine import (
    build_character_bible, build_scene_prompt, normalize_nepali_text,
    stable_cache_key, cache_path, cached_generate, save_json,
)

ROOT = pathlib.Path(__file__).parent
MUSIC_DIR = ROOT / "assets" / "music"      # optional subfolders: emotional/ hopeful/ uplifting/
FONT_PATH = os.getenv("STORYVERSE_FONT", str(ROOT / "assets" / "NotoSansDevanagari-Bold.ttf"))
VOICE = os.getenv("STORYVERSE_VOICE", "ne-NP-HemkalaNeural")   # or ne-NP-SagarNeural
TEXT_MODEL = os.getenv("STORYVERSE_TEXT_MODEL", "gemini-3.8-flash")
BRAND = "Storyverse"
W, H, FPS = 1080, 1920, 30
LEAD = 0.25          # silence before each line
GAP = 0.6            # pause after each line
MIN_SCENE, MAX_SCENE = 4.0, 8.0     # keep each narrated beat concise
OUTRO_SECS = 2.5     # silent outro: music comes up
MUSIC_VOL = 0.6      # music level when nobody is speaking; sidechain ducks it under the voice


THEMES = [
    "a friendship tested when two classmates remember the same event differently",
    "a quiet mystery about a name written inside a library book",
    "a young shopkeeper discovers why a regular customer always pays twice",
    "two siblings try to repair something their grandfather made together",
    "a student decides whether to admit a mistake that affects a friend",
    "a bus passenger returns an object its owner has searched for years",
    "a village football team's final match is changed by unexpected teamwork",
    "a daughter misunderstands her father's evening walks until she follows",
    "a teacher receives an anonymous note from a former student",
    "a stranger leaves fresh flowers at an abandoned roadside bench",
    "a young musician loses confidence before a local performance",
    "a family argues over an old photograph and notices one overlooked detail",
    "a boy finds a voice recording on a phone that is not his",
    "a neighbour's daily routine quietly brings a divided community together",
    "a girl returns a borrowed umbrella and discovers why it was repaired",
    "a shop closes for one day, and its handwritten sign reveals why",
]
PALETTES = [((20, 30, 70), (120, 60, 140)), ((10, 60, 70), (30, 120, 100)),
            ((70, 25, 40), (200, 100, 70)), ((25, 25, 45), (90, 90, 160))]

DEMO_STORY = {
    "title": "एउटा सानो संकेत",
    "character_sheet": "A Nepali teenage girl named Sita, 15, with a short braid and mustard cardigan; her classmate Milan, 15, with short black hair and a dark blue school sweater. Keep their appearance and clothing consistent.",
    "music_mood": "hopeful",
    "scenes": [
        {"narration": "मिलनले सितालाई त्यो पुरानो किताब किन लुकायो?", "shot_type": "close_up", "action": "Sita notices Milan quickly hide a worn library book.", "prop": "worn library book", "visual": "Inside a modest Nepali school library, Sita watches Milan near a wooden shelf. Tight expressive framing, soft afternoon window light."},
        {"narration": "किताबभित्र उसको नाम भएको एउटा पुरानो पाना थियो।", "shot_type": "wide", "action": "Sita opens the book and finds a faded page with her name.", "prop": "handwritten page", "visual": "A wide view of the quiet library and wooden desk. Sita and Milan stand on opposite sides of the open book."},
        {"narration": "उसले मिलनलाई सोधी, यो कहाँबाट आयो?", "shot_type": "insert", "action": "Sita turns the page toward Milan and asks what it means.", "prop": "open book", "visual": "Close view of Sita's hand turning the old page toward Milan. The writing is indistinct and not readable."},
        {"narration": "मिलनले त्यो पाना आफ्नो बुवाको डायरीमा भेटेको थियो।", "shot_type": "medium", "action": "Milan explains he found the page inside his father's old diary.", "prop": "old diary", "visual": "Milan holds a small worn diary beside the library desk. Medium two-shot, warm side lighting, restrained expressions."},
        {"narration": "त्यो पानामा सिताकी आमाको धन्यवाद लेखिएको थियो।", "shot_type": "over_shoulder", "action": "Sita recognizes her mother's handwriting and understands the note.", "prop": "handwritten page", "visual": "Over Sita's shoulder, the old page rests between the classmates. Keep both students' faces and clothes consistent."},
        {"narration": "वर्षौँअघि उनकी आमाले मिलनको परिवारलाई पढ्न सघाएकी रहिछन्।", "shot_type": "reaction", "action": "Sita and Milan share a quiet smile as the old kindness connects them.", "prop": "handwritten page", "visual": "A close reaction shot of the classmates sharing a sincere smile. Gentle late-afternoon light, same faces and clothing, hopeful restrained mood."}
    ],
    "poster_quote": "सानो सहयोग पनि वर्षौँसम्म सम्झिइन्छ।",
    "caption": "कहिलेकाहीँ पुरानो सम्झनाले नयाँ सम्बन्ध जोड्छ।\\nतपाईंले पाएको सानो सहयोग कुन हो?",
    "hashtags": ["#storyverse", "#nepalistory", "#shortfilm", "#friendship", "#kindness", "#nepal"]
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


def validate_story(story):
    """Reject incomplete model output before it reaches the renderer."""
    if not isinstance(story, dict):
        raise ValueError("Story response must be a JSON object.")
    required = ("title", "character_sheet", "music_mood", "scenes", "poster_quote", "caption", "hashtags")
    missing = [key for key in required if key not in story]
    if missing:
        raise ValueError("Story is missing required fields: " + ", ".join(missing))
    if story.get("music_mood") not in ("emotional", "hopeful", "uplifting"):
        raise ValueError("music_mood must be emotional, hopeful, or uplifting.")
    scenes = story.get("scenes")
    if not isinstance(scenes, list) or len(scenes) != 6:
        raise ValueError("Story must contain exactly six scenes.")
    allowed = {"wide", "medium", "close_up", "insert", "over_shoulder", "reaction"}
    for index, scene in enumerate(scenes, 1):
        if not isinstance(scene, dict):
            raise ValueError(f"Scene {index} must be an object.")
        for key in ("narration", "shot_type", "action", "prop", "visual"):
            if not str(scene.get(key, "")).strip():
                raise ValueError(f"Scene {index} is missing {key}.")
        if scene["shot_type"] not in allowed:
            raise ValueError(f"Scene {index} has an unsupported shot_type.")
        if len(str(scene["narration"]).split()) > 13:
            raise ValueError(f"Scene {index} narration exceeds 13 words.")
    if not isinstance(story["hashtags"], (list, str)):
        raise ValueError("hashtags must be a list or string.")
    return story


# ------------------------------------------------------------ story (Gemini)
def generate_story(theme):
    from google import genai
    from google.genai import types

    prompt = f"""You are a leading Nepali short-film writer and Instagram retention editor.
Create an original 35-50 second short film for a Nepali audience.
Theme: {theme}

STORY DESIGN:
- Invent a specific premise, not a generic moral or familiar sacrifice story.
- Choose a fitting genre: quiet mystery, friendship, family misunderstanding, slice of life, gentle suspense, regret/reconciliation, community, or hopeful drama.
- Do not default to poverty, illness, death, migration, parent sacrifice, or a child becoming successful. Use these only when the theme truly requires them.
- Give the protagonist a concrete immediate goal, a believable obstacle, and a meaningful choice.
- Make every beat cause the next. Plant clues before any reveal; make the reveal reframe an earlier detail.
- A twist is optional. Never add a random secret, miracle, coincidence, or sudden rescue.
- End with a specific image, action, or short line that lingers, not a lecture or generic slogan.

RETENTION AND CINEMA:
- Open with curiosity or tension immediately; never begin with "एकादेशमा".
- Use exactly six beats: hook, context, complication, choice/action, reveal/consequence, emotional payoff.
- Ground details in everyday Nepal without forcing stereotypes or random landmarks.
- Keep names, relationships, clothing, locations, time, and props consistent.
- Use natural spoken Nepali, not textbook translation. Each narration is one concise sentence of at most 13 words.
- Every scene shows a new physical action that advances the story; avoid generic scenery.
- Use all six shot types once each, in this order: close_up, wide, insert, medium, over_shoulder, reaction.
- Use one meaningful recurring object as a visual motif.
- Avoid clichés, exaggerated poverty, fake quotations, melodrama, and vague lines like "life changed forever".
- No readable writing, captions, signs, or logos inside image prompts.

Return ONLY valid JSON (no markdown) with these keys:
- "title": compelling Nepali title, maximum 5 words
- "character_sheet": concise ENGLISH description of recurring characters and their fixed clothing/appearance
- "music_mood": exactly one of "emotional", "hopeful", "uplifting"
- "scenes": exactly 6 objects, each containing:
    "narration": one short Nepali spoken line, maximum 13 words
    "shot_type": one of wide, medium, close_up, insert, over_shoulder, reaction
    "action": concise ENGLISH description of the visible physical action and character emotion
    "prop": one everyday object relevant to the scene
    "visual": 2-3 ENGLISH sentences describing the setting, composition, lighting and character placement; no text or subtitles
- "poster_quote": strongest Nepali line, maximum 12 words
- "caption": natural Nepali Instagram caption in 2-3 short lines, ending with a thoughtful question
- "hashtags": 6-8 relevant hashtags, including #storyverse"""

    client = genai.Client(api_key=os.getenv("GEMINI_API_KEY"))
    config = types.GenerateContentConfig(
        response_mime_type="application/json",
        temperature=0.9,
        max_output_tokens=4000,
    )

    # Retry temporary capacity errors, then try a second supported Gemini model.
    last_error = None
    response = None
    models_to_try = list(dict.fromkeys([TEXT_MODEL, "gemini-3.1-flash-lite"]))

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
                    model_missing = (
                        status_code in (400, 404) or
                        "model not found" in message or
                        "not_found" in message or
                        "is not found" in message
                    )
                    if model_missing:
                        print(f"  Model {model_name} is unavailable; trying the next supported model.")
                        break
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
        print(f"  WARNING: Gemini unavailable; using the complete offline fallback story: {last_error}")
        fallback = copy.deepcopy(DEMO_STORY)
        fallback["generation_mode"] = "offline_fallback"
        return validate_story(fallback)
    story = json.loads(response.text)
    return validate_story(story)


# ------------------------------------------------------------ voice
def _elevenlabs_tts(text, path):
    """Generate narration with ElevenLabs when credentials and a voice are configured."""
    api_key = os.getenv("ELEVENLABS_API_KEY", "").strip()
    voice_id = os.getenv("ELEVENLABS_VOICE_ID", "").strip()
    if not api_key or not voice_id:
        return False

    payload = {
        "text": text,
        "model_id": os.getenv("ELEVENLABS_MODEL_ID", "eleven_v4"),
        "voice_settings": {
            "stability": 0.45,
            "similarity_boost": 0.80,
            "use_speaker_boost": True
        }
    }
    request = urllib.request.Request(
        "https://api.elevenlabs.io/v1/text-to-speech/"
        + urllib.parse.quote(voice_id, safe="")
        + "?output_format=mp3_44100_128",
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "xi-api-key": api_key,
            "Content-Type": "application/json",
            "Accept": "audio/mpeg",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=90) as response:
            audio = response.read()
        is_mpeg_frame = len(audio) > 1 and audio[0] == 0xFF and (audio[1] & 0xE0) == 0xE0
        if not audio.startswith(b"ID3") and not is_mpeg_frame:
            raise RuntimeError("ElevenLabs returned an unexpected audio format.")
        pathlib.Path(path).write_bytes(audio)
        print("  narration: ElevenLabs")
        return True
    except urllib.error.HTTPError as exc:
        if exc.code in (401, 403):
            raise RuntimeError("ElevenLabs authentication/permission failed. Check ELEVENLABS_API_KEY and ELEVENLABS_VOICE_ID.") from exc
        print(f"  ElevenLabs failed; using Edge TTS fallback: {exc}")
        return False
    except Exception as exc:
        print(f"  ElevenLabs failed; using Edge TTS fallback: {exc}")
        return False


async def _tts(text, path):
    import edge_tts
    await edge_tts.Communicate(text, VOICE, rate="-5%").save(str(path))


def make_voice(text, path, demo):
    if demo:
        run(["ffmpeg", "-y", "-f", "lavfi", "-i", f"sine=frequency=220:duration={max(1.5, len(text) * 0.07)}", path])
    else:
        if not _elevenlabs_tts(text, path):
            asyncio.run(_tts(text, path))



# ------------------------------------------------------------ free licensed visual sourcing
def commons_scene_image(scene, story, index, dest, used, credits):
    """Find a relevant openly licensed photograph on Wikimedia Commons; no API key."""
    visual = re.sub(r"[^a-zA-Z0-9 ]", " ", scene.get("visual", ""))
    visual = re.sub(r"\s+", " ", visual).strip()
    query = (visual[:115] + " Nepal").strip()
    params = {
        "action": "query", "generator": "search", "gsrsearch": query,
        "gsrnamespace": 6, "gsrlimit": 15, "prop": "imageinfo",
        "iiprop": "url|extmetadata", "iiurlwidth": 1600, "format": "json"
    }
    url = "https://commons.wikimedia.org/w/api.php?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers={"User-Agent":"StoryverseReelBot/1.0 (personal creative project)"})
    try:
        with urllib.request.urlopen(req, timeout=18) as response:
            payload = json.loads(response.read().decode("utf-8"))
        pages = list(payload.get("query", {}).get("pages", {}).values())
        pages.sort(key=lambda p: (p.get("imageinfo", [{}])[0].get("width",0) < 900))
        for page in pages:
            info = (page.get("imageinfo") or [{}])[0]
            image_url = info.get("thumburl") or info.get("url")
            if not image_url or image_url in used:
                continue
            if info.get("width",0) < 700 or info.get("height",0) < 500:
                continue
            if not image_url.lower().split("?")[0].endswith((".jpg",".jpeg",".png",".webp")):
                continue
            try:
                image_req=urllib.request.Request(image_url,headers={"User-Agent":"StoryverseReelBot/1.0"})
                with urllib.request.urlopen(image_req,timeout=22) as image_response:
                    raw=image_response.read()
                im=Image.open(io.BytesIO(raw)).convert("RGB")
                if im.width < 500 or im.height < 350:
                    continue
                im.save(dest,quality=94)
                used.add(image_url)
                meta=info.get("extmetadata",{})
                def meta_value(key):
                    return html.unescape(re.sub("<[^>]+>","",meta.get(key,{}).get("value",""))).strip()
                credits.append({
                    "scene": index+1,
                    "title": page.get("title","Untitled").replace("File:",""),
                    "creator": meta_value("Artist") or "Creator not listed",
                    "license": meta_value("LicenseShortName") or "See source page",
                    "license_url": meta_value("LicenseUrl"),
                    "source_url": "https://commons.wikimedia.org/wiki/" + urllib.parse.quote(page.get("title","").replace(" ","_")),
                })
                print(f"    licensed photo: {page.get('title','')}")
                return True
            except Exception:
                continue
    except Exception as exc:
        print(f"    Commons search unavailable for scene {index+1}: {exc}")
    return False


# ------------------------------------------------------------ free public-domain video sourcing
def archive_scene_video(scene, story, index, dest, credits):
    """Search Internet Archive for short public-domain/CC0/CC-BY footage. No API key."""
    visual = re.sub(r"[^a-zA-Z ]", " ", scene.get("visual", "")).lower()
    stop = {"with","from","that","this","camera","close","wide","shot","light","lighting",
            "scene","soft","warm","natural","cinematic","angle","slow","over","under"}
    words = [w for w in re.findall(r"[a-z]{4,}", visual) if w not in stop]
    words = list(dict.fromkeys(words))[:4]
    if not words:
        words = ["Nepal", "village"]
    clauses = " OR ".join(f'title:"{w}" OR description:"{w}"' for w in words)
    params = [
        ("q", f"mediatype:movies AND ({clauses})"),
        ("fl[]", "identifier"), ("fl[]", "title"), ("fl[]", "licenseurl"),
        ("fl[]", "description"), ("rows", "12"), ("page", "1"), ("output", "json")
    ]
    search_url = "https://archive.org/advancedsearch.php?" + urllib.parse.urlencode(params)
    headers = {"User-Agent": "StoryverseReelBot/1.0 (personal creative project)"}
    try:
        req = urllib.request.Request(search_url, headers=headers)
        with urllib.request.urlopen(req, timeout=18) as response:
            docs = json.loads(response.read().decode("utf-8")).get("response", {}).get("docs", [])
        # Relevance first; never trust a search hit without checking its item-level license.
        def score(doc):
            text = (str(doc.get("title", "")) + " " + str(doc.get("description", ""))).lower()
            return sum(1 for word in words if word in text)
        docs.sort(key=score, reverse=True)
        for doc in docs[:5]:
            identifier = doc.get("identifier")
            if not identifier:
                continue
            try:
                meta_req = urllib.request.Request(
                    "https://archive.org/metadata/" + urllib.parse.quote(identifier, safe=""),
                    headers=headers
                )
                with urllib.request.urlopen(meta_req, timeout=18) as response:
                    item = json.loads(response.read().decode("utf-8"))
                metadata = item.get("metadata", {})
                license_url = str(metadata.get("licenseurl") or doc.get("licenseurl") or "")
                license_lower = license_url.lower()
                allowed = (
                    "publicdomain" in license_lower or
                    "creativecommons.org/licenses/zero" in license_lower or
                    "creativecommons.org/licenses/by/" in license_lower
                )
                if not allowed:
                    continue
                files = item.get("files", [])
                candidates = []
                for file in files:
                    name = str(file.get("name", ""))
                    fmt = str(file.get("format", "")).lower()
                    size = int(file.get("size", 0) or 0)
                    ext = pathlib.Path(name).suffix.lower()
                    if ext in (".mp4", ".m4v", ".webm") and size and size <= 75 * 1024 * 1024:
                        candidates.append((0 if ext == ".mp4" else 1, -size, name, size, fmt))
                if not candidates:
                    continue
                candidates.sort()
                _, _, filename, size, fmt = candidates[0]
                download_url = (
                    "https://archive.org/download/" +
                    urllib.parse.quote(identifier, safe="") + "/" +
                    urllib.parse.quote(filename, safe="")
                )
                download_req = urllib.request.Request(download_url, headers=headers)
                with urllib.request.urlopen(download_req, timeout=45) as response:
                    raw = response.read(75 * 1024 * 1024 + 1)
                if len(raw) > 75 * 1024 * 1024 or len(raw) < 100_000:
                    continue
                pathlib.Path(dest).write_bytes(raw)
                credits.append({
                    "scene": index + 1,
                    "title": str(metadata.get("title") or doc.get("title") or identifier),
                    "creator": str(metadata.get("creator") or "Creator not listed"),
                    "license": license_url,
                    "source_url": "https://archive.org/details/" + identifier,
                    "provider": "Internet Archive"
                })
                print(f"    public-domain/CC video: {metadata.get('title') or identifier}")
                return True
            except Exception as exc:
                print(f"    archive candidate skipped: {exc}")
    except Exception as exc:
        print(f"    Internet Archive search unavailable for scene {index + 1}: {exc}")
    return False

# ------------------------------------------------------------ free illustrated scene art
ART_W, ART_H = 720, 1280

def _lerp(a, b, t):
    return tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))

def _person(draw, x, y, scale, clothes, shawl=None, facing=1):
    head = int(48 * scale)
    body_w, body_h = int(94 * scale), int(190 * scale)
    skin = (190, 133, 94, 255)
    draw.ellipse((x-head//2, y-head-int(105*scale), x+head//2, y-int(105*scale)), fill=skin)
    draw.pieslice((x-head//2-3, y-head-int(115*scale), x+head//2+3, y-int(80*scale)),
                  180, 360, fill=(30, 25, 23, 255))
    draw.rounded_rectangle((x-body_w//2, y-int(100*scale), x+body_w//2, y+body_h),
                           radius=int(28*scale), fill=clothes)
    if shawl:
        draw.polygon([(x-body_w//2, y-int(85*scale)), (x-int(8*scale), y-int(55*scale)),
                      (x+body_w//2, y+int(85*scale)), (x+int(22*scale), y+int(120*scale))], fill=shawl)
    draw.line((x-body_w//2+5, y-int(55*scale), x-int(75*scale), y+int(75*scale)),
              fill=skin, width=max(5, int(17*scale)))
    draw.line((x+body_w//2-5, y-int(55*scale), x+int(75*scale), y+int(75*scale)),
              fill=skin, width=max(5, int(17*scale)))
    eye_x = x + int(10*scale*facing)
    draw.ellipse((eye_x, y-head-int(82*scale), eye_x+int(5*scale), y-head-int(77*scale)), fill=(35,25,20,255))

def create_scene_art(scene, story, index, dest):
    """Render a consistent, story-specific illustrated frame."""
    from storyverse_art import render_scene
    return render_scene(scene, story, index, dest, include_prop=False)


def create_scene_prop_layer(scene, story, index, dest):
    from storyverse_art import render_prop_layer
    return render_prop_layer(scene, story, index, dest)


def create_original_music(path, duration, mood="emotional"):
    """Compose an original multi-instrument score with a free General MIDI soundfont."""
    from midiutil import MIDIFile
    total=max(8.0,float(duration))
    tempo=76 if mood=="uplifting" else 68
    progressions={
      "emotional":[[57,60,64],[53,57,60],[55,59,62],[52,55,59]],
      "hopeful":[[60,64,67],[57,60,64],[62,65,69],[55,59,62]],
      "uplifting":[[60,64,67],[65,69,72],[57,60,64],[67,71,74]]
    }
    chords=progressions.get(mood,progressions["emotional"])
    midi=MIDIFile(3)
    for track,name,program,vol in [(0,"Warm piano",0,88),(1,"Soft strings",48,54),(2,"Airy flute",73,35)]:
        midi.addTrackName(track,0,name)
        midi.addProgramChange(track,track,0,program)
    midi.addTempo(0,0,tempo)
    beat=60.0/tempo
    bars=int(math.ceil(total/(beat*4)))+1
    for bar in range(bars):
        chord=chords[bar%len(chords)]
        start=bar*4
        # sustained string bed
        for note in chord:
            midi.addNote(1,1,note+12,start,3.85,42)
        # gentle broken-chord piano pattern
        pattern=[chord[0]+12,chord[1]+12,chord[2]+12,chord[1]+12,
                 chord[0]+24,chord[1]+12,chord[2]+12,chord[1]+12]
        for j,note in enumerate(pattern):
            midi.addNote(0,0,note,start+j*.5,.42,58 if j%2==0 else 43)
        # occasional high melodic response, never busy under speech
        if bar%2==1:
            midi.addNote(2,2,chord[2]+24,start+2.2,1.0,25)
            midi.addNote(2,2,chord[1]+24,start+3.1,.7,22)
    midi.writeFile(open(path,"wb"))
    soundfont="/usr/share/sounds/sf2/FluidR3_GM.sf2"
    if not pathlib.Path(soundfont).exists():
        soundfont="/usr/share/sounds/sf2/default-GM.sf2"
    run(["fluidsynth","-ni",soundfont,path,"-F",str(path)+".wav","-r","44100","-g","0.55"])
    run(["ffmpeg","-y","-i",str(path)+".wav","-t",total,"-af","afade=t=in:d=1.5,afade=t=out:st="+str(max(0,total-2.0))+":d=2.0","-ac","2","-ar","44100",str(path)+".mix.wav"])
    pathlib.Path(str(path)+".wav").replace(pathlib.Path(str(path)+".rendered.wav"))
    pathlib.Path(str(path)+".mix.wav").replace(path)
    pathlib.Path(str(path)+".rendered.wav").unlink(missing_ok=True)
    return pathlib.Path(path)

# ------------------------------------------------------------ video clips (illustrated)

def fake_clip(dest, idx):
    run(["ffmpeg", "-y", "-f", "lavfi", "-i", f"testsrc2=size=720x1280:rate=24:duration=8",
         "-f", "lavfi", "-i", "sine=frequency=330:duration=8", "-shortest", "-pix_fmt", "yuv420p", dest])


def image_clip(img_path, cap_path, d, out, scene_index=0, prop_path=None):
    """Animate an illustrated still with a gentle scene-specific camera move."""
    # Alternate slow push-ins, pull-ins and lateral pans so consecutive frames
    # do not all feel like the same centered Ken Burns zoom.
    progress = f"min(on/({FPS}*{float(d):.3f}),1)"
    moves = [
        ("min(zoom+0.00045,1.10)", f"(iw-iw/zoom)*(0.34+0.28*{progress})", f"(ih-ih/zoom)*(0.40+0.08*{progress})"),
        ("min(zoom+0.00035,1.08)", f"(iw-iw/zoom)*(0.68-0.28*{progress})", f"(ih-ih/zoom)*(0.52-0.10*{progress})"),
        ("min(zoom+0.00040,1.09)", f"(iw-iw/zoom)*(0.22+0.30*{progress})", f"(ih-ih/zoom)*(0.30+0.28*{progress})"),
        ("max(1.0,1.10-on*0.00035)", f"(iw-iw/zoom)*(0.52+0.12*{progress})", f"(ih-ih/zoom)*(0.62-0.25*{progress})"),
    ]
    z, x, y = moves[scene_index % len(moves)]
    prop_phase = (scene_index % 6) * 0.72
    inputs = ["ffmpeg", "-y", "-loop", "1", "-framerate", FPS, "-t", d, "-i", img_path,
              "-loop", "1", "-framerate", FPS, "-t", d, "-i", cap_path]
    if prop_path and pathlib.Path(prop_path).exists():
        inputs.extend(["-loop", "1", "-framerate", FPS, "-t", d, "-i", prop_path])
        filters = (
            f"[0:v]scale=1188:2112:force_original_aspect_ratio=increase,crop=1188:2112,"
            f"zoompan=z='{z}':x='{x}':y='{y}':d=1:s={W}x{H}:fps={FPS},"
            f"fade=t=in:st=0:d=0.22,fade=t=out:st={max(0.0, float(d)-0.22):.3f}:d=0.22[bg];"
            f"[2:v]scale=w='iw*(1+0.018*sin(2*PI*t*0.65+{prop_phase:.2f}))':h='ih*(1+0.018*sin(2*PI*t*0.65+{prop_phase:.2f}))':eval=frame,"
            f"format=rgba,fade=t=in:st=0:d=0.22:alpha=1,"
            f"fade=t=out:st={max(0.0, float(d)-0.22):.3f}:d=0.22:alpha=1[prop];"
            f"[bg][prop]overlay=x='(W-w)/2+8*sin(2*PI*t*0.7+{prop_phase:.2f})':y='(H-h)/2+12*sin(2*PI*t*0.7+{prop_phase:.2f})':shortest=1[moving];"
            f"[1:v]format=rgba,fade=t=in:st=0:d=0.16:alpha=1,"
            f"fade=t=out:st={max(0.0, float(d)-0.18):.3f}:d=0.18:alpha=1[caption];"
            f"[moving][caption]overlay=0:0:shortest=1,format=yuv420p[v]"
        )
    else:
        filters = (
            f"[0:v]scale=1188:2112:force_original_aspect_ratio=increase,crop=1188:2112,"
            f"zoompan=z='{z}':x='{x}':y='{y}':d=1:s={W}x{H}:fps={FPS},"
            f"fade=t=in:st=0:d=0.22,fade=t=out:st={max(0.0, float(d)-0.22):.3f}:d=0.22[bg];"
            f"[1:v]format=rgba,fade=t=in:st=0:d=0.16:alpha=1,"
            f"fade=t=out:st={max(0.0, float(d)-0.18):.3f}:d=0.18:alpha=1[caption];"
            f"[bg][caption]overlay=0:0:shortest=1,format=yuv420p[v]"
        )
    inputs.extend(["-filter_complex", filters, "-map", "[v]", "-t", d, "-r", FPS,
                   "-c:v", "libx264", "-preset", "veryfast", "-crf", 20, out])
    run(inputs)


def video_clip(src, cap_path, d, out):
    """Scale source footage to 1080x1920, burn caption, trim/extend and remove source audio."""
    run(["ffmpeg", "-y", "-i", src, "-loop", "1", "-framerate", FPS, "-t", d, "-i", cap_path, "-filter_complex",
         f"[0:v]scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},fps={FPS},"
         f"tpad=stop_mode=clone:stop_duration=8[bg];"
         f"[1:v]format=rgba,fade=t=in:st=0:d=0.16:alpha=1,"
         f"fade=t=out:st=max(0\\,{float(d)-0.18}):d=0.18:alpha=1[caption];"
         f"[bg][caption]overlay=0:0:shortest=1,trim=duration={d},"
         f"setpts=PTS-STARTPTS,format=yuv420p[v]",
         "-map", "[v]", "-an", "-r", FPS, "-c:v", "libx264", "-preset", "veryfast", "-crf", 20, out])


# ------------------------------------------------------------ music
def pick_music(mood):
    for folder in (MUSIC_DIR / mood, MUSIC_DIR):
        tracks = [p for p in folder.glob("*") if p.suffix.lower() in (".mp3", ".wav", ".m4a")] if folder.exists() else []
        if tracks:
            return random.choice(tracks)
    return None



def build_scene_sound_design(scene_durations, scenes, out_path):
    """Create a restrained, original scene-accent track from synthesized tones.

    This is deliberately subtle: short tonal punctuation for reveals and
    transitions, not loud stock SFX or copyrighted samples.
    """
    total = sum(float(x) for x in scene_durations)
    cues = []
    elapsed = 0.0
    for index, scene in enumerate(scenes):
        text = " ".join(str(scene.get(k, "")) for k in ("action", "emotion", "visual", "narration")).lower()
        if any(word in text for word in ("reveal", "twist", "shock", "surprise", "चकित", "अचम्म")):
            freq, gain = 190, 0.11
        elif any(word in text for word in ("sad", "cry", "tear", "दुख", "आँसु")):
            freq, gain = 260, 0.055
        elif any(word in text for word in ("hope", "smile", "happy", "खुसी", "आशा")):
            freq, gain = 520, 0.045
        else:
            freq, gain = 360, 0.025
        cues.append((max(0.0, elapsed + 0.06), freq, gain))
        elapsed += float(scene_durations[index])

    args = ["ffmpeg", "-y"]
    for _, freq, _ in cues:
        args.extend(["-f", "lavfi", "-i", f"sine=frequency={freq}:sample_rate=44100:duration=0.48"])
    filters = []
    labels = []
    for i, (start, _, gain) in enumerate(cues):
        delay = int(start * 1000)
        label = f"cue{i}"
        filters.append(
            f"[{i}:a]volume={gain},afade=t=in:st=0:d=0.08,"
            f"afade=t=out:st=0.25:d=0.22,adelay={delay}|{delay}[{label}]"
        )
        labels.append(f"[{label}]")
    if labels:
        filters.append("".join(labels) + f"amix=inputs={len(labels)}:duration=longest:normalize=0,"
                       f"apad=whole_dur={total:.3f},atrim=duration={total:.3f}[mix]")
        args.extend(["-filter_complex", ";".join(filters), "-map", "[mix]",
                     "-ar", "44100", "-ac", "2", str(out_path)])
    else:
        args.extend(["-f", "lavfi", "-i", f"anullsrc=r=44100:cl=stereo:d={total:.3f}",
                     "-t", f"{total:.3f}", str(out_path)])
    run(args)
    return pathlib.Path(out_path)

# ------------------------------------------------------------ reel
def build_reel(story, workdir, out_path, demo):
    wd = pathlib.Path(workdir)
    scenes = story["scenes"]
    vclips, aclips, firstframes = [], [], []
    used_images, visual_credits, scene_durations = set(), [], []

    for i, sc in enumerate(scenes):
        print(f"  scene {i + 1}/{len(scenes)}")
        mp3 = wd / f"v{i}.mp3"
        narration = normalize_nepali_text(sc["narration"])
        sc["narration"] = narration
        voice_key = stable_cache_key(
            "voice", narration, demo, VOICE,
            os.getenv("ELEVENLABS_MODEL_ID", "eleven_v4"),
            os.getenv("ELEVENLABS_VOICE_ID", ""),
            bool(os.getenv("ELEVENLABS_API_KEY") and os.getenv("ELEVENLABS_VOICE_ID")),
        )
        cached_voice = cache_path(ROOT / "cache", "voice", voice_key, ".mp3")
        cached_generate(cached_voice, lambda target: make_voice(narration, target, demo))
        mp3.write_bytes(cached_voice.read_bytes())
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

        # Illustrated-story mode is the default: one coherent art direction across every scene.
        # Optional footage mode remains available for experiments, but never mixes styles silently.
        out = wd / f"clip{i}.mp4"
        bg = wd / f"scene{i}.jpg"
        visual_mode = os.getenv("STORYVERSE_VISUAL_MODE", "illustrated").strip().lower()
        moving_found = False
        still_found = False
        if visual_mode == "footage":
            stock_video = wd / f"stock{i}.mp4"
            moving_found = archive_scene_video(sc, story, i, stock_video, visual_credits)
            if not moving_found:
                still_found = commons_scene_image(sc, story, i, bg, used_images, visual_credits)
        if moving_found:
            video_clip(stock_video, cap, d, out)
            if i == 0:
                run(["ffmpeg", "-y", "-ss", "1", "-i", out, "-frames:v", "1", wd / "poster_bg.png"])
        else:
            if not still_found:
                art_key = stable_cache_key(
                    "illustrated-story-v2", story.get("visual_bible", {}).get("story_id"),
                    i, sc.get("visual", ""), sc.get("narration", ""),
                    sc.get("shot_type", ""), sc.get("action", ""),
                    sc.get("emotion", ""), sc.get("prop", ""),
                )
                cached_art = cache_path(ROOT / "cache", "illustrations", art_key, ".jpg")
                cached_generate(cached_art, lambda target: create_scene_art(sc, story, i, target))
                bg.write_bytes(cached_art.read_bytes())
                visual_credits.append({
                    "scene": i + 1,
                    "provider": "StoryVerse Original Illustration",
                    "title": "Original generated 2D story artwork",
                    "creator": "StoryVerse renderer",
                    "license": "Original project artwork",
                    "source_url": "",
                })
            if i == 0:
                Image.open(bg).convert("RGB").save(wd / "poster_bg.png", quality=95)
            prop_layer = wd / f"prop{i}.png"
            create_scene_prop_layer(sc, story, i, prop_layer)
            image_clip(bg, cap, d, out, i, prop_layer)
        vclips.append(out)
        scene_durations.append(d)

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
    # Smooth crossfades instead of six abrupt slideshow cuts.
    xfade_inputs=[]
    for clip in vclips:
        xfade_inputs.extend(["-i",clip])
    filters=[]
    for i in range(len(vclips)):
        filters.append(f"[{i}:v]settb=AVTB,setpts=PTS-STARTPTS,format=yuv420p[v{i}]")
    current="v0"
    elapsed=scene_durations[0]
    fade=0.32
    for i in range(1,len(vclips)):
        next_label=f"vx{i}"
        offset=max(0.05,elapsed-fade)
        filters.append(f"[{current}][v{i}]xfade=transition=fade:duration={fade}:offset={offset:.3f}[{next_label}]")
        current=next_label
        elapsed += (OUTRO_SECS if i==len(vclips)-1 else scene_durations[i])-fade
    run(["ffmpeg","-y",*xfade_inputs,"-filter_complex",";".join(filters),
         "-map",f"[{current}]","-an","-r",FPS,"-c:v","libx264","-preset","veryfast","-crf","20",
         "-pix_fmt","yuv420p",wd/"video.mp4"])
    run(["ffmpeg", "-y", "-f", "concat", "-safe", 0, "-i", wd / "a.txt", "-c", "copy", wd / "voice.wav"])
    total = probe_duration(wd / "video.mp4")
    (pathlib.Path(out_path).parent / "visual_credits.json").write_text(json.dumps(visual_credits, ensure_ascii=False, indent=2), encoding="utf-8")

    # Original score + voice ducking + subtle story-aware sound accents.
    music = create_original_music(wd / "original_score.mid", total, story.get("music_mood", "emotional"))
    sfx = build_scene_sound_design(scene_durations, scenes, wd / "scene_accents.wav")
    print("  audio: narration + ducked score + original scene accents")
    if music is not None:
        print(f"  original score: {music.name}")
        flt = (f"[2:a]volume=0.30[m];[1:a]asplit=2[v1][v2];"
               f"[m][v2]sidechaincompress=threshold=0.018:ratio=16:attack=20:release=650[duck];"
               f"[v1][duck]amix=inputs=2:duration=first:normalize=0[base];"
               f"[3:a]volume=0.75[sfx];[base][sfx]amix=inputs=2:duration=first:normalize=0,"
               f"alimiter=limit=0.92,afade=t=out:st={max(0, total - 1.5)}:d=1.5[a]")
        run(["ffmpeg", "-y", "-i", wd / "video.mp4", "-i", wd / "voice.wav",
             "-stream_loop", "-1", "-i", music, "-i", sfx,
             "-filter_complex", flt, "-map", "0:v", "-map", "[a]", "-c:v", "copy",
             "-c:a", "aac", "-b:a", "192k", "-t", total, "-movflags", "+faststart", out_path])
    else:
        # Never leave a missing/empty reel when the optional score renderer fails.
        run(["ffmpeg", "-y", "-i", wd / "video.mp4", "-i", wd / "voice.wav", "-i", sfx,
             "-filter_complex", f"[1:a]volume=1.0[v];[2:a]volume=0.75[s];"
             f"[v][s]amix=inputs=2:duration=first:normalize=0,alimiter=limit=0.92[a]",
             "-map", "0:v", "-map", "[a]", "-c:v", "copy", "-c:a", "aac",
             "-b:a", "192k", "-t", total, "-movflags", "+faststart", out_path])

    # a frame from scene 2 becomes the poster background
    run(["ffmpeg", "-y", "-ss", 3, "-i", vclips[min(1, len(vclips) - 2)], "-frames:v", 1,
         wd / "poster_bg.png"])
    return wd / "poster_bg.png"


# ------------------------------------------------------------ poster
def build_poster(story, path, bg_frame=None):
    pw, ph = 1080, 1350
    if bg_frame and pathlib.Path(bg_frame).exists():
        src=Image.open(bg_frame).convert("RGB")
        scale=max(pw/src.width,ph/src.height)
        src=src.resize((int(src.width*scale),int(src.height*scale)),Image.Resampling.LANCZOS)
        left,top_crop=(src.width-pw)//2,(src.height-ph)//2
        img=src.crop((left,top_crop,left+pw,top_crop+ph)).convert("RGBA")
    else:
        img=gradient((pw,ph),(34,48,65),(98,74,67)).convert("RGBA")
    shade=Image.new("RGBA",(pw,ph),(0,0,0,0)); sd=ImageDraw.Draw(shade)
    for y in range(ph):
        sd.line((0,y,pw,y),fill=(8,15,24,int(18+190*(y/ph)**1.7)))
    img=Image.alpha_composite(img,shade); d=ImageDraw.Draw(img)
    small,mid,big=load_font(34),load_font(54),load_font(76)
    d.rounded_rectangle((70,72,390,142),radius=30,fill=(255,255,255,35),outline=(255,255,255,125),width=2)
    d.text((230,107),BRAND.upper(),font=small,fill=(255,239,213,255),anchor="mm")
    lines=wrap(d,story.get("poster_quote",story.get("title","")),big,pw-190)
    line_h=116; block_h=len(lines)*line_h+100; y0=int(ph*.53-block_h/2)
    d.rounded_rectangle((52,y0-42,pw-52,y0+block_h),radius=34,fill=(7,13,22,145),outline=(255,255,255,65),width=2)
    for i,line in enumerate(lines):
        d.text((pw/2,y0+i*line_h),line,font=big,fill=(255,250,239,255),anchor="mt",
               stroke_width=1,stroke_fill=(15,20,28,180))
    y=y0+len(lines)*line_h+25
    d.rounded_rectangle((pw/2-55,y,pw/2+55,y+6),radius=3,fill=(241,190,119,255))
    d.text((pw/2,y+68),story.get("title",""),font=mid,fill=(255,231,198,255),anchor="mm")
    d.text((pw/2,ph-75),"A STORY THAT STAYS WITH YOU",font=small,fill=(255,255,255,210),anchor="mm")
    img.convert("RGB").save(path,quality=95)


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
    story = copy.deepcopy(DEMO_STORY) if args.demo else generate_story(args.theme or random.choice(THEMES))
    bible = build_character_bible(story)
    story["visual_bible"] = bible
    for index, scene in enumerate(story.get("scenes", [])):
        scene["narration"] = normalize_nepali_text(scene.get("narration", ""))
        scene["visual_prompt"] = build_scene_prompt(scene, bible, index)
    save_json(out / "visual_bible.json", bible)
    save_json(out / "story.json", story)

    print("2/4 Building illustrated story reel with designed audio...")
    with tempfile.TemporaryDirectory() as tmp:
        bg = build_reel(story, tmp, out / "reel.mp4", args.demo)
        print("3/4 Building poster...")
        build_poster(story, out / "poster.png", bg)

    print("4/4 Saving publishing package...")
    caption = story.get("caption", "").strip()
    hashtags = story.get("hashtags", [])
    if isinstance(hashtags, str):
        hashtags = hashtags.split()
    caption_text = caption + "\n\n" + " ".join(str(h) for h in hashtags if str(h).startswith("#"))
    credits_path = out / "visual_credits.json"
    if credits_path.exists():
        credits = json.loads(credits_path.read_text(encoding="utf-8"))
        if credits:
            credit_lines = []
            for item in credits:
                credit_lines.append(
                    f"- Scene {item['scene']}: {item['title']} — {item['creator']} "
                    f"({item['license']}) {item['source_url']}"
                )
            caption_text += "\n\nVisual credits:\n" + "\n".join(credit_lines)
    (out / "caption.txt").write_text(caption_text, encoding="utf-8")
    (out / "posting_notes.txt").write_text(
        "POSTING CHECKLIST\n"
        "1. Upload reel.mp4 as an Instagram Reel.\n"
        "2. Paste caption.txt.\n"
        "3. Use poster.png as the cover.\n"
        "4. The original instrumental is already mixed into reel.mp4.\n"
        "5. Instagram's licensed Music-library track cannot be attached by the standard publishing API; add a licensed track in Instagram if desired.\n",
        encoding="utf-8")
    (out / "storyverse_manifest.json").write_text(json.dumps({
        "title": story.get("title",""), "music_mood": story.get("music_mood","emotional"),
        "duration_seconds": round(probe_duration(out / "reel.mp4"),2),
        "visual_credits_file": "visual_credits.json",
        "visual_sources": sorted(set(x.get("provider", "Wikimedia Commons") for x in json.loads((out / "visual_credits.json").read_text(encoding="utf-8")))) if (out / "visual_credits.json").exists() else [],
        "assets": ["reel.mp4","poster.png","caption.txt","posting_notes.txt","story.json","visual_bible.json","visual_credits.json"]
    },ensure_ascii=False,indent=2),encoding="utf-8")
    # A successful FFmpeg render is not proof of publishable creative quality.
    from storyverse_quality import evaluate_quality
    visual_credits = json.loads(credits_path.read_text(encoding="utf-8")) if credits_path.exists() else []
    voice_provider = ("synthetic_demo" if args.demo else
                      "ElevenLabs" if os.getenv("ELEVENLABS_API_KEY") and os.getenv("ELEVENLABS_VOICE_ID")
                      else f"Edge TTS ({VOICE})")
    quality = evaluate_quality(
        len(story.get("scenes", [])), visual_credits, args.demo, voice_provider,
        os.getenv("STORYVERSE_VISUAL_MODE", "illustrated"),
    )
    save_json(out / "quality_report.json", quality)
    manifest_path = out / "storyverse_manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["quality_report_file"] = "quality_report.json"
    manifest["quality_gate"] = quality
    manifest["assets"].append("quality_report.json")
    save_json(manifest_path, manifest)
    if not quality["ready_for_publishing"]:
        reasons = "\\n".join(f"- {reason}" for reason in quality["blocking_reasons"])
        (out / "posting_notes.txt").write_text(
            "DO NOT PUBLISH THIS RENDER YET.\\n"
            "Technical rendering succeeded, but the production-quality gate failed:\\n"
            + reasons + "\\nReview and fix the blockers before publishing.\\n",
            encoding="utf-8",
        )
    print("  production gate: " + ("READY" if quality["ready_for_publishing"] else "NOT READY"))
    for reason in quality["blocking_reasons"]:
        print("   - " + reason)
    print(f"Done! Files in: {out}")


if __name__ == "__main__":
    main()