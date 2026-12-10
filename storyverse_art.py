"""StoryVerse's original illustrated-story art direction.

Creates reusable, story-specific 2D frames with a consistent ink-and-parchment
look. No external image API, downloaded stock, or paid credits are required.
"""
from __future__ import annotations

import hashlib
import random
import re
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont, ImageFilter


W, H = 720, 1280
INK = (57, 39, 29, 255)
PAPER = (218, 166, 103, 255)
PALETTE = {
    "maroon": (126, 48, 55, 255), "navy": (43, 62, 87, 255),
    "teal": (52, 100, 99, 255), "ochre": (190, 119, 47, 255),
    "cream": (238, 215, 174, 255), "skin": (190, 132, 91, 255),
}


def _rounded(draw, box, fill, outline=INK, width=5, radius=18):
    draw.rounded_rectangle(box, radius=radius, fill=fill, outline=outline, width=width)


def _text_words(scene: dict, story: dict) -> str:
    return " ".join(str(scene.get(k, "")) for k in ("visual", "narration")).lower()


def _paper(seed: int) -> Image.Image:
    rng = random.Random(seed)
    im = Image.new("RGB", (W, H), (218, 169, 108))
    d = ImageDraw.Draw(im, "RGBA")
    # Warm vignette and subtle paper grain.
    for y in range(H):
        t = y / H
        shade = int(22 * abs(t - .48))
        d.line((0, y, W, y), fill=(255-shade, 222-shade, 166-shade//2, 255), width=1)
    for _ in range(16000):
        x, y = rng.randrange(W), rng.randrange(H)
        c = rng.choice([(82, 51, 31, 15), (255, 239, 205, 24), (117, 73, 43, 12)])
        d.point((x, y), fill=c)
    # Hand-inked panel border and worn corners.
    d.rounded_rectangle((18, 18, W-18, H-18), radius=24, outline=(69, 43, 29, 220), width=7)
    d.rounded_rectangle((31, 31, W-31, H-31), radius=18, outline=(255, 231, 190, 110), width=2)
    return im.convert("RGBA")


def _shop_background(im: Image.Image, seed: int, night: bool) -> None:
    d = ImageDraw.Draw(im, "RGBA")
    # Interior wall, beams, and lower plaster.
    d.rectangle((34, 42, W-34, 900), fill=(187, 126, 70, 255), outline=INK, width=6)
    d.rectangle((34, 760, W-34, 1220), fill=(72, 89, 70, 255), outline=INK, width=6)
    for y in (170, 540, 755):
        d.line((42, y, W-42, y), fill=(91, 55, 35, 255), width=15)
        d.line((42, y+9, W-42, y+9), fill=(231, 175, 105, 210), width=3)
    # Hanging bags, jars, tools, and a warm lamp.
    for x, col in ((110, (90, 61, 47, 255)), (585, (126, 57, 49, 255))):
        d.line((x, 60, x, 210), fill=INK, width=6)
        _rounded(d, (x-48, 205, x+48, 330), col, width=6, radius=14)
        d.line((x-20, 225, x+20, 225), fill=(235, 189, 123, 255), width=5)
    d.line((360, 45, 360, 125), fill=INK, width=7)
    d.ellipse((333, 112, 387, 178), fill=(255, 211, 118, 255), outline=INK, width=5)
    d.ellipse((310, 91, 410, 200), fill=(255, 208, 100, 38))
    # Counter foreground.
    d.polygon([(35, 870), (685, 870), (720, 1040), (0, 1040)], fill=(103, 59, 39, 255), outline=INK)
    d.line((20, 890, 700, 890), fill=(227, 166, 96, 255), width=10)
    for x in range(70, 690, 75):
        d.line((x, 930, x-8, 1025), fill=(47, 31, 25, 95), width=3)
    if night:
        d.rectangle((34, 42, W-34, 900), fill=(29, 37, 51, 65))


def _person(d: ImageDraw.ImageDraw, x: int, y: int, scale: float, role: str,
            variant: int = 0, action: str = "standing") -> None:
    """Stable character silhouette with a small set of readable expressions."""
    s = scale
    skin = PALETTE["skin"]
    clothes = (PALETTE["maroon"] if role in ("mother", "woman") else
               PALETTE["navy"] if role in ("boy", "son", "student") else PALETTE["teal"])
    # body and neck
    _rounded(d, (x-86*s, y-5*s, x+86*s, y+245*s), clothes, width=max(3,int(6*s)), radius=int(35*s))
    d.rectangle((x-22*s, y-42*s, x+22*s, y+20*s), fill=skin, outline=INK, width=max(2,int(4*s)))
    # head, ears and hair/headwear
    d.ellipse((x-72*s, y-190*s, x+72*s, y-35*s), fill=skin, outline=INK, width=max(3,int(6*s)))
    if role in ("old_man", "shopkeeper", "father"):
        d.pieslice((x-78*s,y-202*s,x+78*s,y-65*s),180,360,fill=(236,222,188,255),outline=INK,width=max(3,int(5*s)))
        d.arc((x-45*s,y-100*s,x+45*s,y-22*s),0,180,fill=(239,231,211,255),width=max(5,int(12*s)))
        d.arc((x-54*s,y-86*s,x+54*s,y-4*s),0,180,fill=(235,225,204,255),width=max(5,int(11*s)))
    elif role in ("mother", "woman"):
        d.pieslice((x-78*s,y-210*s,x+78*s,y-25*s),180,360,fill=(37,27,24,255),outline=INK,width=max(3,int(5*s)))
        d.polygon([(x-70*s,y-110*s),(x-105*s,y+115*s),(x-65*s,y+145*s)],fill=clothes,outline=INK)
    else:
        d.pieslice((x-78*s,y-205*s,x+78*s,y-35*s),180,360,fill=(35,27,24,255),outline=INK,width=max(3,int(5*s)))
    # face, eyebrows and emotion
    eye_y = y-116*s
    eye_gap = 27*s
    for ex in (x-eye_gap, x+eye_gap):
        d.ellipse((ex-6*s,eye_y-5*s,ex+6*s,eye_y+9*s),fill=INK)
        d.line((ex-10*s,eye_y-13*s,ex+9*s,eye_y-16*s),fill=INK,width=max(2,int(4*s)))
    d.arc((x-18*s,y-100*s,x+18*s,y-73*s),10,165,fill=INK,width=max(2,int(3*s)))
    if role in ("old_man", "shopkeeper", "father"):
        d.arc((x-38*s,y-78*s,x+38*s,y-25*s),5,175,fill=(239,229,207,255),width=max(4,int(10*s)))
    # Expression and pose are driven by the story beat, not random decoration.
    words = str(action).lower()
    if any(k in words for k in ("shock", "surprise", "twist", "reveal", "चकित", "अचम्म")):
        d.ellipse((x-42*s,y-126*s,x-18*s,y-92*s),outline=INK,width=max(3,int(5*s)))
        d.ellipse((x+18*s,y-126*s,x+42*s,y-92*s),outline=INK,width=max(3,int(5*s)))
        d.ellipse((x-13*s,y-82*s,x+13*s,y-48*s),fill=(65,35,28,255))
    elif any(k in words for k in ("sad", "cry", "tear", "दुख", "रुँ", "आँसु")):
        d.arc((x-22*s,y-78*s,x+22*s,y-45*s),185,350,fill=INK,width=max(3,int(5*s)))
        d.ellipse((x+28*s,y-108*s,x+37*s,y-78*s),fill=(104,174,199,220))
    elif any(k in words for k in ("smile", "happy", "hope", "खुसी", "हाँस")):
        d.arc((x-25*s,y-103*s,x+25*s,y-60*s),5,175,fill=INK,width=max(3,int(5*s)))
    # Arms: story actions have distinct silhouettes, not a single generic pose.
    arm_w=max(8,int(18*s))
    if any(k in words for k in ("reach", "open", "hand", "pick", "उठा", "खोल")):
        d.line((x-68*s,y+42*s,x-130*s,y-8*s),fill=skin,width=arm_w)
        d.ellipse((x-140*s,y-24*s,x-120*s,y-4*s),fill=skin,outline=INK,width=2)
        d.line((x+68*s,y+42*s,x+105*s,y+155*s),fill=skin,width=arm_w)
    elif any(k in words for k in ("point", "show", "accuse", "देखा", "औँला")):
        d.line((x-68*s,y+42*s,x-105*s,y+155*s),fill=skin,width=arm_w)
        d.line((x+68*s,y+42*s,x+135*s,y+20*s),fill=skin,width=arm_w)
        d.line((x+135*s,y+20*s,x+170*s,y-5*s),fill=skin,width=max(5,int(9*s)))
    elif any(k in words for k in ("hold", "read", "letter", "wallet", "bill", "किताब", "चिठी")):
        # Bring both hands inward so the prop interaction reads clearly.
        d.line((x-68*s,y+42*s,x-34*s,y+118*s),fill=skin,width=arm_w)
        d.line((x+68*s,y+42*s,x+34*s,y+118*s),fill=skin,width=arm_w)
        d.ellipse((x-47*s,y+104*s,x-24*s,y+127*s),fill=skin,outline=INK,width=2)
        d.ellipse((x+24*s,y+104*s,x+47*s,y+127*s),fill=skin,outline=INK,width=2)
    elif any(k in words for k in ("listen", "wait", "sit", "सुन्न", "पर्ख")):
        d.line((x-68*s,y+42*s,x-118*s,y+95*s),fill=skin,width=arm_w)
        d.line((x+68*s,y+42*s,x+118*s,y+95*s),fill=skin,width=arm_w)
    else:
        d.line((x-68*s,y+42*s,x-105*s,y+155*s),fill=skin,width=arm_w)
        d.line((x+68*s,y+42*s,x+105*s,y+155*s),fill=skin,width=arm_w)


def _draw_prop(d: ImageDraw.ImageDraw, kind: str, cx: int, cy: int, scale: float = 1) -> None:
    s = scale
    if kind in ("bill", "letter", "paper", "document"):
        _rounded(d,(cx-112*s,cy-145*s,cx+112*s,cy+145*s),(244,225,183,255),width=max(3,int(6*s)),radius=8)
        d.rectangle((cx-112*s,cy-145*s,cx+112*s,cy-102*s),fill=(161,48,39,255),outline=INK,width=3)
        for j in range(5):
            yy=cy-65*s+j*37*s
            d.line((cx-78*s,yy,cx+75*s-(j%2)*24*s,yy),fill=(75,66,51,190),width=max(2,int(5*s)))
        if kind=="bill":
            d.line((cx-95*s,cy+28*s,cx+94*s,cy+78*s),fill=(168,35,29,255),width=max(5,int(11*s)))
            d.line((cx-90*s,cy+75*s,cx+94*s,cy+25*s),fill=(168,35,29,255),width=max(5,int(11*s)))
    elif kind in ("wallet", "purse"):
        _rounded(d,(cx-145*s,cy-86*s,cx+145*s,cy+88*s),(52,48,43,255),width=max(4,int(8*s)),radius=22)
        d.rounded_rectangle((cx-45*s,cy-28*s,cx+50*s,cy+33*s),radius=9,fill=(194,151,81,255),outline=INK,width=4)
        d.ellipse((cx-7*s,cy-7*s,cx+8*s,cy+8*s),fill=INK)
    elif kind in ("phone", "mobile"):
        _rounded(d,(cx-74*s,cy-142*s,cx+74*s,cy+142*s),(35,36,39,255),width=max(4,int(8*s)),radius=20)
        d.rounded_rectangle((cx-57*s,cy-112*s,cx+57*s,cy+100*s),radius=8,fill=(125,173,165,255))
        d.ellipse((cx-9*s,cy+113*s,cx+9*s,cy+130*s),fill=(203,191,165,255))
    elif kind in ("book", "notebook", "schoolbook"):
        _rounded(d,(cx-132*s,cy-92*s,cx+132*s,cy+92*s),(42,74,101,255),width=max(4,int(7*s)),radius=8)
        d.line((cx,cy-82*s,cx,cy+80*s),fill=(226,205,161,255),width=5)
        for yy in (-48,-10,28):
            d.line((cx-104*s,cy+yy*s/50,cx-18*s,cy+yy*s/50),fill=(231,217,184,255),width=3)
    elif kind in ("cup", "tea", "glass"):
        _rounded(d,(cx-78*s,cy-66*s,cx+70*s,cy+76*s),(231,216,186,255),width=5,radius=15)
        d.arc((cx+38*s,cy-35*s,cx+120*s,cy+55*s),270,90,fill=INK,width=8)
        d.arc((cx-35*s,cy-125*s,cx+35*s,cy-55*s),180,360,fill=(245,228,195,180),width=5)
    elif kind in ("needle", "sewing", "thread", "cloth"):
        d.line((cx-145*s,cy+60*s,cx+135*s,cy-45*s),fill=(67,57,49,255),width=max(3,int(8*s)))
        d.arc((cx-75*s,cy-135*s,cx+100*s,cy+80*s),15,300,fill=(164,46,48,255),width=max(3,int(7*s)))
        d.polygon([(cx-155*s,cy+95*s),(cx+135*s,cy+95*s),(cx+110*s,cy+155*s),(cx-130*s,cy+155*s)],fill=(62,94,116,255),outline=INK)
    else:
        # parcel / gift / bag
        _rounded(d,(cx-112*s,cy-110*s,cx+112*s,cy+115*s),(151,99,57,255),width=6,radius=10)
        d.line((cx,cy-105*s,cx,cy+110*s),fill=(230,197,140,255),width=12)
        d.line((cx-108*s,cy-15*s,cx+108*s,cy-15*s),fill=(230,197,140,255),width=12)


def render_scene(scene: dict, story: dict, index: int, destination: str | Path, include_prop: bool = True) -> Path:
    text = _text_words(scene, story)
    bible = story.get("visual_bible", {})
    seed = int(hashlib.sha256((str(bible.get("story_id", story.get("title",""))) + str(index)).encode()).hexdigest()[:8],16)
    rng = random.Random(seed)
    night = any(x in text for x in ("night","dark","lamp","रात","दियो","बत्ती"))
    rain = any(x in text for x in ("rain","वर्षा","पानी","storm"))
    school = any(x in text for x in ("school","study","student","पढ","विद्यालय","किताब"))
    shop = any(x in text for x in ("shop","store","merchant","customer","दुकान","पसल","साहु","साहुजी","ग्राहक","बटुवा","wallet","bill","credit","emi"))
    # Keep the setting stable within a story, then vary shot language by beat.
    scene_type = "shop" if shop or any(x in str(story.get("character_sheet","")).lower() for x in ("shopkeeper","merchant")) else ("school" if school else "home")
    im = _paper(seed)
    d = ImageDraw.Draw(im, "RGBA")
    _shop_background(im, seed, night) if scene_type=="shop" else None
    if scene_type != "shop":
        d.rectangle((35,42,W-35,900),fill=(177,119,69,255),outline=INK,width=6)
        d.rectangle((35,900,W-35,1220),fill=(88,91,65,255),outline=INK,width=6)
        # window and a warm view
        _rounded(d,(72,112,285,415),(95,126,119,255),width=8,radius=6)
        d.line((178,116,178,412),fill=INK,width=8);d.line((75,260,282,260),fill=INK,width=8)
        d.ellipse((112,152,242,282),fill=(247,192,110,255),outline=INK,width=5)
        d.line((42,700,678,700),fill=(91,55,35,255),width=16)
        d.polygon([(35,930),(685,930),(710,1040),(10,1040)],fill=(103,63,43,255),outline=INK)
    if rain:
        for _ in range(180):
            x,y=rng.randrange(40,W-40),rng.randrange(50,900)
            d.line((x,y,x-13,y+30),fill=(211,223,219,150),width=3)
    if night:
        d.ellipse((455,70,650,265),fill=(255,206,116,65))
    # Camera composition follows the beat and changes throughout the story.
    beat = str(scene.get("action", scene.get("emotion", ""))).lower()
    shot_name = str(scene.get("shot_type", "")).lower()
    shot_map = {"insert": 0, "close_up": 1, "reaction": 1, "over_shoulder": 2, "wide": 2, "medium": 0}
    if shot_name in shot_map:
        shot = shot_map[shot_name]
    elif any(k in text for k in ("close-up", "closeup", "detail", "wallet", "bill", "letter", "phone", "चिठी", "बटुवा")):
        shot = 1 if index % 2 else 0
    elif any(k in beat for k in ("reaction", "surprise", "twist", "reveal", "shock")):
        shot = 1
    else:
        shot = index % 3
    prop_hint = str(scene.get("prop", "")).lower().strip()
    if prop_hint in {"wallet","purse","bill","letter","paper","document","phone","mobile","book","notebook","schoolbook","cup","tea","glass","needle","sewing","thread","cloth","gift","parcel","bag"}:
        prop = prop_hint
    elif any(k in text for k in ("wallet","bill","letter","paper","phone","mobile","book","किताब","चिठी","बटुवा","ऋण","रु.")):
        prop = ("wallet" if any(k in text for k in ("wallet","बटुवा")) else
                "bill" if any(k in text for k in ("bill","credit","emi","ऋण","रु.")) else
                "letter" if any(k in text for k in ("letter","चिठी")) else
                "phone" if any(k in text for k in ("phone","mobile")) else "book")
    elif any(k in text for k in ("tea","चिया")): prop="tea"
    elif any(k in text for k in ("sew","stitch","needle","सिउ","लुगा")): prop="sewing"
    else: prop="gift"
    cast = str(story.get("character_sheet","")).lower()
    role = "old_man" if any(k in cast for k in ("old","shopkeeper","merchant","दाह्री")) else ("mother" if "mother" in cast or "आमा" in cast else "boy")
    action = str(scene.get("action", scene.get("visual", "")))
    if any(k in text for k in ("shock", "surprise", "twist", "reveal", "चकित", "अचम्म")):
        action += " surprise reaction"
    elif any(k in text for k in ("sad", "cry", "tear", "दुख", "आँसु")):
        action += " sad reaction"
    elif any(k in text for k in ("read", "letter", "wallet", "bill", "किताब", "चिठी", "बटुवा")):
        action += " reading and holding"
    elif any(k in text for k in ("open", "reach", "उठा", "खोल")):
        action += " reaching and opening"
    if shot == 0:
        _person(d, 500, 760, 1.25, role, seed, action)
        if include_prop:
            _draw_prop(d, prop, 280, 900, 0.88)
    elif shot == 1:
        # Reaction close-up: face and story prop are both legible.
        _person(d, 365, 800, 1.8, role, seed, action)
        if include_prop:
            _draw_prop(d, prop, 540, 560, 0.55)
    else:
        _person(d, 245, 760, 1.0, role, seed, action)
        second = "boy" if role in ("mother","old_man") else "mother"
        _person(d, 520, 790, .88, second, seed+1, "listening")
        if include_prop:
            _draw_prop(d, prop, 380, 990, .48)
    # Ink hatching and foreground frame details.
    d.line((38,1115,682,1115),fill=(42,30,24,180),width=5)
    for x in range(48,680,24):
        d.line((x,1120,x+12,1135),fill=(46,33,25,85),width=2)
    # Soft print texture and gentle vignette; retain crisp illustrated ink.
    im = im.convert("RGB").resize((W*2,H*2),Image.Resampling.LANCZOS).resize((W,H),Image.Resampling.LANCZOS)
    target=Path(destination);target.parent.mkdir(parents=True,exist_ok=True)
    im.save(target,quality=94)
    return target


def render_prop_layer(scene: dict, story: dict, index: int, destination: str | Path) -> Path:
    """Render the scene's hero prop on transparency for independent motion."""
    text = _text_words(scene, story)
    shot_name = str(scene.get("shot_type", "")).lower()
    shot_map = {"insert": 0, "close_up": 1, "reaction": 1, "over_shoulder": 2, "wide": 2, "medium": 0}
    if shot_name in shot_map:
        shot = shot_map[shot_name]
    elif any(k in text for k in ("close-up", "closeup", "detail", "wallet", "bill", "letter", "phone", "चिठी", "बटुवा")):
        shot = 1 if index % 2 else 0
    elif any(k in str(scene.get("action", "")).lower() for k in ("reaction", "surprise", "twist", "reveal", "shock")):
        shot = 1
    else:
        shot = index % 3
    prop_hint = str(scene.get("prop", "")).lower().strip()
    valid = {"wallet","purse","bill","letter","paper","document","phone","mobile","book","notebook","schoolbook","cup","tea","glass","needle","sewing","thread","cloth","gift","parcel","bag"}
    if prop_hint in valid:
        prop = prop_hint
    elif any(k in text for k in ("wallet","bill","letter","paper","phone","mobile","book","किताब","चिठी","बटुवा","ऋण","रु.")):
        prop = ("wallet" if any(k in text for k in ("wallet","बटुवा")) else
                "bill" if any(k in text for k in ("bill","credit","emi","ऋण","रु.")) else
                "letter" if any(k in text for k in ("letter","चिठी")) else
                "phone" if any(k in text for k in ("phone","mobile")) else "book")
    elif any(k in text for k in ("tea","चिया")): prop = "tea"
    elif any(k in text for k in ("sew","stitch","needle","सिउ","लुगा")): prop = "sewing"
    else: prop = "gift"
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer, "RGBA")
    if shot == 0:
        _draw_prop(draw, prop, 280, 900, 0.88)
    elif shot == 1:
        _draw_prop(draw, prop, 540, 560, 0.55)
    else:
        _draw_prop(draw, prop, 380, 990, .48)
    target = Path(destination)
    target.parent.mkdir(parents=True, exist_ok=True)
    layer.resize((W*2,H*2),Image.Resampling.LANCZOS).resize((W,H),Image.Resampling.LANCZOS).save(target)
    return target
