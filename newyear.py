"""
New Year 2027 celebration post + Reel for CricketFeverZone (one-off).
  python newyear.py --render            -> make the poster + reel files only (posters/)
  python newyear.py --post              -> make them and publish photo post + Reel on the Page
"""

import argparse
import json
import math
import os
import random
import sys

from PIL import Image, ImageDraw, ImageFilter

import poster
import reels

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "posters")

GOLD = (255, 200, 40)
SAFFRON = (255, 153, 51)
PINK = (255, 64, 160)
CYAN = (90, 230, 255)
WHITE = (255, 255, 255)

POST_CAPTION = """🎆 Goodbye 2026, Welcome 2027! 🏏

Every boundary, every wicket, every last-over thriller of 2026 — we lived it together with you. Thank you for being part of the CricketFeverZone family. ❤️

And 2027 is going to be massive: the ICC Men's Cricket World Cup comes to South Africa, Zimbabwe and Namibia from 2 October to 21 November, plus a full year of IPL and India cricket. 🏆

We'll bring you every big update, scorecard and Reel, all year long. 🙏

💬 Which cricket moment of 2026 will you never forget?

आप सभी को नया साल 2027 मुबारक हो! 🎉

#HappyNewYear2027 #CricketFeverZone #NewYear2027 #Cricket #TeamIndia #CWC27"""

REEL_CAPTION = ("🎆 Goodbye 2026, Welcome 2027! Thank you for being part of the CricketFeverZone family 🏏\n\n"
                "#HappyNewYear2027 #CricketFeverZone #NewYear2027 #Cricket #TeamIndia #CWC27 #Reels")

REEL_VOICE = ("Goodbye 2026. Thank you for every boundary and every wicket we enjoyed together. "
              "Welcome 2027, the year of the World Cup. Happy New Year from CricketFeverZone!")


def sky(W, H, seed=7):
    """Night sky + fireworks + stadium lights (drawn, no copyrighted art)."""
    random.seed(seed)
    img = Image.new("RGB", (W, H))
    d = ImageDraw.Draw(img)
    for y in range(H):
        k = y / H
        d.line([(0, y), (W, y)], fill=(int(14 + 30 * k), int(8 + 6 * k), int(40 + 20 * (1 - k))))
    # stars
    for _ in range(int(W * H / 4500)):
        x, y = random.randrange(W), random.randrange(int(H * 0.7))
        r = random.choice((1, 1, 1, 2))
        d.ellipse([x - r, y - r, x + r, y + r], fill=(255, 255, 255))
    # fireworks (additive glow layer)
    glow = Image.new("RGB", (W, H), (0, 0, 0))
    g = ImageDraw.Draw(glow)
    bursts = [(0.2, 0.17, 210, GOLD), (0.8, 0.13, 180, PINK), 
              (0.12, 0.42, 120, SAFFRON), (0.9, 0.38, 140, GOLD)]
    for fx, fy, R, col in bursts:
        cx, cy, R = int(W * fx), int(H * fy), int(R * W / 1080)
        for i in range(56):
            a = 2 * math.pi * i / 56 + random.uniform(-0.03, 0.03)
            r1 = R * random.uniform(0.75, 1.05)
            for t in range(10):  # dotted trail fading outwards
                rr = r1 * (0.25 + 0.075 * t)
                x, y = cx + rr * math.cos(a), cy + rr * math.sin(a) + 0.0006 * rr * rr
                s = 2 + t * 0.35
                c = tuple(int(v * (0.35 + 0.065 * t)) for v in col)
                g.ellipse([x - s, y - s, x + s, y + s], fill=c)
        g.ellipse([cx - 10, cy - 10, cx + 10, cy + 10], fill=(255, 255, 230))
    soft = glow.filter(ImageFilter.GaussianBlur(10))
    from PIL import ImageChops
    img = ImageChops.add(img, soft)
    img = ImageChops.add(img, glow)
    # stadium bowl silhouette + floodlights at the bottom
    d = ImageDraw.Draw(img, "RGBA")
    base = int(H * 0.86)
    d.ellipse([-W * 0.25, base - H * 0.06, W * 1.25, base + H * 0.25], fill=(10, 8, 24, 255))
    for _ in range(int(W * 1.6)):  # crowd: phone torches and flags in the stands
        x = random.uniform(0, W)
        y = random.uniform(base - H * 0.04, H)
        if (x - W / 2) ** 2 / (W * 0.75) ** 2 + (y - (base + H * 0.095)) ** 2 / (H * 0.155) ** 2 > 1:
            continue
        col = random.choice([(255, 240, 200), (255, 153, 51), (255, 255, 255), (19, 136, 8), (255, 200, 40)])
        r = random.choice((1.5, 2, 2.5))
        d.ellipse([x - r, y - r, x + r, y + r], fill=col + (random.randint(120, 230),))
    for x in (int(W * 0.1), int(W * 0.9)):
        d.line([(x, base - int(H * 0.2)), (x, base)], fill=(20, 20, 30, 255), width=8)
        d.rectangle([x - 40, base - int(H * 0.22), x + 40, base - int(H * 0.19)], fill=(255, 250, 220, 255))
    lights = Image.new("L", (W, H), 0)
    ld = ImageDraw.Draw(lights)
    for x in (int(W * 0.1), int(W * 0.9)):
        ld.ellipse([x - 160, base - int(H * 0.2) - 140, x + 160, base - int(H * 0.2) + 140], fill=120)
    lights = lights.filter(ImageFilter.GaussianBlur(70))
    img = Image.composite(Image.new("RGB", (W, H), (255, 240, 200)), img, lights)
    return img


def cricket_ball(canvas, cx, cy, r):
    d = ImageDraw.Draw(canvas)
    d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=(196, 22, 28))
    d.ellipse([cx - r * 0.75, cy - r * 0.8, cx - r * 0.1, cy - r * 0.2], fill=(232, 70, 70))  # shine
    d.arc([cx - r * 1.6, cy - r * 1.05, cx + r * 0.25, cy + r * 1.05], -40, 40, fill=(255, 235, 235), width=max(2, r // 10))
    d.arc([cx - r * 1.45, cy - r * 0.9, cx + r * 0.1, cy + r * 0.9], -38, 38, fill=(255, 235, 235), width=max(2, r // 14))


def brand(canvas, W, y=50, size=56):
    d = ImageDraw.Draw(canvas)
    f = poster._font("FiraSans-BlackItalic.ttf", size)
    tw = d.textlength("CricketFeverZone", font=f)
    x = (W - tw - size - 14) // 2
    poster._logo_icon(canvas, x, y, size, GOLD)
    d.text((x + size + 14, y + size // 2), "CricketFeverZone", font=f, fill=WHITE, anchor="lm")


def make_post():
    W, H = 1080, 1350
    c = sky(W, H)
    brand(c, W)
    d = ImageDraw.Draw(c)
    f1 = poster._font("FiraSans-BlackItalic.ttf", 58)
    poster._shadow_text(c, (W // 2, 360), "GOODBYE 2026", f1, (230, 230, 240), anchor="mm")
    big = poster._font("Anton-Regular.ttf", 330)
    poster._gold(c, (W // 2, 560), "2027", big, anchor="mm")
    cricket_ball(c, int(W * 0.83), 450, 46)
    f2 = poster._font("FiraSans-BlackItalic.ttf", 92)
    poster._shadow_text(c, (W // 2, 790), "HAPPY NEW YEAR", f2, GOLD, anchor="mm", stroke=2)
    f3 = poster._font("Poppins-Bold.ttf", 54)
    poster._shadow_text(c, (W // 2, 880), "नया साल मुबारक!", f3, WHITE, anchor="mm")
    # pill
    f4 = poster._font("FiraSans-SemiBold.ttf", 38)
    msg = "Thank you, CricketFeverZone family"
    tw = d.textlength(msg, font=f4)
    d.rounded_rectangle([(W - tw) / 2 - 34, 960, (W + tw) / 2 + 34, 1030], radius=35, fill=(211, 18, 27))
    d.text((W // 2, 995), msg, font=f4, fill=WHITE, anchor="mm")
    f5 = poster._font("FiraSans-BoldItalic.ttf", 36)
    poster._shadow_text(c, (W // 2, 1100), "2027: THE WORLD CUP YEAR", f5, (255, 220, 140), anchor="mm")
    path = os.path.join(OUT, "newyear-2027-post.jpg")
    poster.save_jpeg(c, path)
    return path


def reel_background():
    return sky(1300, 2300, seed=11)


def make_reel():
    cfg = json.load(open(os.path.join(HERE, "config.json"), encoding="utf-8"))
    pc = cfg.get("poster", {})
    reels.THEME.update({"banner": "#D3121B", "panel": (10, 6, 26), "layout": "center",
                        "font_en": "Anton-Regular.ttf"})
    beats = [
        ("GOODBYE 2026", "Thank you for every boundary and every wicket", "", reels._banner()),
        ("WELCOME 2027", "The World Cup year is here", "South Africa, Zimbabwe & Namibia | 2 Oct to 21 Nov", GOLD),
        ("HAPPY NEW YEAR", "नया साल मुबारक!", "From the CricketFeverZone family", GOLD),
    ]
    path = os.path.join(OUT, "newyear-2027-reel.mp4")
    reels.make_reel(beats, reel_background(), REEL_VOICE if os.environ.get("NY_VOICE", "1") == "1" else "", pc, path)
    return path


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--render", action="store_true")
    ap.add_argument("--post", action="store_true")
    a = ap.parse_args()
    os.makedirs(OUT, exist_ok=True)
    reels.ensure_ffmpeg()
    post_img = make_post()
    reel = make_reel()
    print("made", post_img, reel)
    if not a.post:
        return 0
    import news_poster as n
    cfg = n.load_json(n.CONFIG_PATH, {})
    page_id, token = os.environ["FB_PAGE_ID"], os.environ["FB_PAGE_TOKEN"]
    st, res = n.upload_photo(cfg, page_id, token, open(post_img, "rb").read(), POST_CAPTION)
    if st != 200:
        print("❌ photo post failed:", res)
        return 1
    print("✅ New Year photo post:", res.get("post_id") or res.get("id"))
    vid = reels.publish_reel(n.graph(cfg), cfg.get("graph_version", "v26.0"), page_id, token, reel, REEL_CAPTION)
    print("✅ New Year Reel:", vid)
    return 0


if __name__ == "__main__":
    sys.exit(main())
