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
import math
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

ROOT = pathlib.Path(__file__).parent
MUSIC_DIR = ROOT / "assets" / "music"      # optional subfolders: emotional/ hopeful/ uplifting/
FONT_PATH = os.getenv("STORYVERSE_FONT", str(ROOT / "assets" / "NotoSansDevanagari-Bold.ttf"))
VOICE = os.getenv("STORYVERSE_VOICE", "ne-NP-HemkalaNeural")   # or ne-NP-SagarNeural
TEXT_MODEL = os.getenv("STORYVERSE_TEXT_MODEL", "gemini-3.5-flash-lite")
BRAND = "Storyverse"
W, H, FPS = 1080, 1920, 30
LEAD = 0.25          # silence before each line
GAP = 0.6            # pause after each line
MIN_SCENE, MAX_SCENE = 4.0, 8.0     # Veo clips are 8 seconds
OUTRO_SECS = 2.5     # silent outro: music comes up
MUSIC_VOL = 0.6      # music level when nobody is speaking; sidechain ducks it under the voice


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
    """Generate a bespoke, no-cost illustrated Nepali story frame."""
    import hashlib
    seed = int(hashlib.sha256((story.get("title","") + str(index)).encode()).hexdigest()[:8], 16)
    rng = random.Random(seed)
    w, h = ART_W, ART_H
    words = (scene.get("visual","") + " " + scene.get("narration","")).lower()
    night = any(k in words for k in ("night","dark","lamp","रात","दियो","बत्ती"))
    rain = any(k in words for k in ("rain","वर्षा","पानी","storm"))
    school = any(k in words for k in ("school","class","study","पढ","विद्यालय","किताब"))
    city = any(k in words for k in ("city","hospital","doctor","शहर","डाक्टर"))
    top = (19,31,58) if night else ((74,104,133) if rain else (246,174,111))
    bottom = (45,54,78) if night else ((130,153,165) if rain else (255,220,164))
    img = Image.new("RGB",(w,h))
    pix = img.load()
    for yy in range(h):
        c = _lerp(top,bottom,yy/(h-1))
        for xx in range(w): pix[xx,yy] = c
    img = img.convert("RGBA")
    glow = Image.new("RGBA",(w,h),(0,0,0,0))
    gd = ImageDraw.Draw(glow)
    sx,sy=int(w*.76),int(h*(.22 if not night else .18))
    for rad,alpha in [(170,12),(120,18),(76,35)]:
        gd.ellipse((sx-rad,sy-rad,sx+rad,sy+rad),fill=(255,222,166,alpha))
    img=Image.alpha_composite(img,glow)
    d=ImageDraw.Draw(img,"RGBA")
    d.ellipse((sx-35,sy-35,sx+35,sy+35),fill=(255,231,181,245) if not night else (235,235,216,240))
    for layer in range(4):
        base=int(h*(.48+layer*.075)); pts=[(0,h)]
        for xx in range(-40,w+80,40):
            peak=base-rng.randint(25,150)*(1 if layer<2 else .55); pts.append((xx,peak))
        pts.extend([(w,h)])
        col=[(76,100,111,170),(61,83,83,190),(49,76,66,220),(35,61,52,245)][layer]
        d.polygon(pts,fill=col)
    d.polygon([(0,int(h*.70)),(w,int(h*.64)),(w,h),(0,h)],fill=(43,67,52,255))
    for row in range(4):
        yy=int(h*(.72+row*.065))
        d.arc((-100,yy-35,w+80,yy+85),190,350,fill=(166,153,103,105),width=4)
    d.polygon([(w*.43,h),(w*.55,h),(w*.51,h*.82),(w*.68,h*.68),(w*.60,h*.66),(w*.45,h*.82)],
              fill=(177,139,96,210))
    if school:
        hx,hy,hw,hh=int(w*.08),int(h*.53),int(w*.43),int(h*.24); wall=(205,185,145,255); roof=(105,55,47,255)
    elif city:
        hx,hy,hw,hh=int(w*.08),int(h*.48),int(w*.43),int(h*.28); wall=(190,197,191,255); roof=(74,87,96,255)
    else:
        hx,hy,hw,hh=int(w*.08),int(h*.55),int(w*.43),int(h*.22); wall=(177,133,91,255); roof=(87,48,42,255)
    d.rounded_rectangle((hx,hy,hx+hw,hy+hh),radius=8,fill=wall)
    d.polygon([(hx-25,hy+18),(hx+hw//2,hy-105),(hx+hw+25,hy+18)],fill=roof)
    d.rectangle((hx+hw*.40,hy+hh*.48,hx+hw*.62,hy+hh),fill=(66,45,37,255))
    for wx in (hx+int(hw*.16),hx+int(hw*.72)):
        d.rectangle((wx,hy+int(hh*.28),wx+int(hw*.13),hy+int(hh*.53)),fill=(255,211,137,230) if night else (92,125,132,255))
        d.line((wx,hy+int(hh*.40),wx+int(hw*.13),hy+int(hh*.40)),fill=(65,48,38,255),width=4)
    for tx in (int(w*.04),int(w*.91),int(w*.97)):
        d.rectangle((tx-7,int(h*.60),tx+8,int(h*.84)),fill=(75,48,35,255))
        for rad in (42,34,28):
            d.ellipse((tx-rad,int(h*.53)-rad//2,tx+rad,int(h*.65)+rad//2),
                      fill=(38,78+rng.randint(0,25),55,245))
    mother_x,child_x=int(w*.68),int(w*.82); ground_y=int(h*.79)
    if index in (0,1,2):
        _person(d,mother_x,ground_y,.72,(91,48,68,255),(150,79,75,255))
        _person(d,child_x,ground_y+25,.58,(38,59,86,255))
    else:
        _person(d,mother_x,ground_y,.76,(91,48,68,255),(150,79,75,255))
        _person(d,child_x,ground_y+8,.72,(226,226,215,255))
    if night:
        lx,ly=int(w*.52),int(h*.63)
        d.ellipse((lx-24,ly-24,lx+24,ly+24),fill=(255,183,79,120))
        d.ellipse((lx-9,ly-16,lx+9,ly+16),fill=(255,221,139,255))
    if rain:
        for _ in range(90):
            xx=rng.randrange(w); yy=rng.randrange(int(h*.25),h)
            d.line((xx,yy,xx-8,yy+22),fill=(210,224,231,90),width=2)
    if school:
        d.rectangle((int(w*.30),int(h*.63),int(w*.42),int(h*.68)),fill=(239,224,185,255))
    for _ in range(100):
        xx=rng.randrange(w); yy=rng.randrange(int(h*.78),h)
        d.line((xx,yy,xx+rng.randint(-7,7),yy-rng.randint(8,25)),fill=(105,143,91,180),width=2)
    if night:
        for _ in range(22):
            xx=rng.randrange(w); yy=rng.randrange(int(h*.12),int(h*.52))
            d.ellipse((xx,yy,xx+3,yy+3),fill=(255,229,168,180))
    img.convert("RGB").save(dest,quality=94)
    return dest

def create_original_music(path, duration, mood="emotional"):
    """Create an original ambient soundtrack locally; no external track or paid API."""
    sr=22050; total=max(8.0,float(duration))
    chords={
      "hopeful":[(130.81,164.81,196.00),(146.83,174.61,220.00),(164.81,196.00,246.94)],
      "uplifting":[(146.83,185.00,220.00),(164.81,196.00,246.94),(174.61,220.00,261.63)],
      "emotional":[(110.00,130.81,164.81),(98.00,123.47,146.83),(110.00,138.59,164.81)]}
    progression=chords.get(mood,chords["emotional"])
    with wave.open(str(path),"wb") as wf:
        wf.setnchannels(2); wf.setsampwidth(2); wf.setframerate(sr)
        block=4096; end=int(total*sr)
        for start in range(0,end,block):
            frames=[]
            for n in range(start,min(start+block,end)):
                t=n/sr; chord=progression[min(2,int(t/max(1,total/3)))]
                fade=min(1.0,t/1.8,max(0.0,(total-t)/2.0))
                pad=sum(math.sin(2*math.pi*f*t+.12*math.sin(2*math.pi*.08*t)) for f in chord)/3
                shimmer=.18*math.sin(2*math.pi*chord[1]*2*t)
                value=int(max(-1,min(1,(pad*.10+shimmer*.025)*fade))*32767)
                frames.append(struct.pack("<hh",value,value))
            wf.writeframesraw(b"".join(frames))

# ------------------------------------------------------------ video clips (illustrated)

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

        # Free, story-specific illustrated frame: no paid video API.
        bg = wd / f"scene{i}.jpg"
        create_scene_art(sc, story, i, bg)
        if i == 1:
            Image.open(bg).convert("RGB").save(wd / "poster_bg.png", quality=95)
        out = wd / f"clip{i}.mp4"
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
    if music is None:
        music = wd / "original_ambient.wav"
        create_original_music(music, total, story.get("music_mood", "emotional"))
    if music is not None:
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
    story = DEMO_STORY if args.demo else generate_story(args.theme or random.choice(THEMES))
    (out / "story.json").write_text(json.dumps(story, ensure_ascii=False, indent=2), encoding="utf-8")

    print("2/4 Building free illustrated reel...")
    with tempfile.TemporaryDirectory() as tmp:
        bg = build_reel(story, tmp, out / "reel.mp4", args.demo)
        print("3/4 Building poster...")
        build_poster(story, out / "poster.png", bg)

    print("4/4 Saving caption...")
    (out / "caption.txt").write_text(story["caption"] + "\n\n" + " ".join(story["hashtags"]), encoding="utf-8")
    print(f"Done! Files in: {out}")


if __name__ == "__main__":
    main()