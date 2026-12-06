"""
Poster maker for CricketFeverZone.

Builds a 1080x1350 (4:5, best size for Facebook feed) news poster:
  background photo (article photo, or an AI-generated cricket image)
  + dark gradient + brand bar + headline in Hindi or English.

Needs Pillow (installed by the GitHub workflow).
"""

import io
import os
import random
import re
import urllib.parse
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone

from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont

HERE = os.path.dirname(os.path.abspath(__file__))
FONT_DIR = os.path.join(HERE, "fonts")
W, H = 1080, 1350
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124 Safari/537.36"

# Generic scenes for AI images. No player names on purpose: we never want
# an AI "photo" that looks like a real player doing something that didn't happen.
AI_SCENES = [
    (("six", "century", "शतक", "batting", "बल्लेबाज", "runs", "रन", "fifty", "अर्धशतक"),
     "a cricket batsman in a generic blue kit hitting a huge six, ball flying, packed stadium at night, floodlights"),
    (("wicket", "विकेट", "bowl", "गेंदबाज", "pacer", "spinner", "hat-trick", "हैट्रिक"),
     "a fast bowler in a generic kit delivering the ball, stumps flying, dramatic stadium lights"),
    (("trophy", "ट्रॉफी", "final", "फाइनल", "champion", "चैंपियन", "win", "जीत", "won"),
     "a golden cricket trophy on a podium, confetti and fireworks over a packed cricket stadium"),
    (("rain", "बारिश", "weather", "मौसम"),
     "a cricket stadium under heavy rain, pitch covers on the ground, moody dramatic sky"),
    (("auction", "नीलामी", "ipl", "squad", "टीम"),
     "an empty cricket stadium at golden hour, dramatic sky, team flags, cinematic"),
]
AI_DEFAULT = "a packed cricket stadium at night with bright floodlights, a cricket ball and bat on green pitch, cinematic"


# ------------------------------------------------------------------ fetching
def _get(url, timeout=25, max_bytes=12_000_000, referer=None):
    headers = {"User-Agent": UA, "Accept": "image/avif,image/webp,image/apng,image/*,*/*;q=0.8",
               "Accept-Language": "en-IN,en;q=0.9,hi;q=0.8"}
    if referer:
        headers["Referer"] = referer
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read(max_bytes), r.geturl()


def _load_image(url, referer=None):
    # many news CDNs block downloads without the article page as Referer
    tries = [referer, urllib.parse.urljoin(referer, "/") if referer else None, None]
    last = None
    for ref in dict.fromkeys(tries):
        try:
            raw, _ = _get(url, referer=ref)
            break
        except Exception as e:  # noqa: BLE001
            last = e
    else:
        raise last
    img = Image.open(io.BytesIO(raw))
    img.load()
    if img.width < 400 or img.height < 250:
        raise ValueError(f"image too small ({img.width}x{img.height})")
    return img.convert("RGB")


def find_article_image(link):
    """Read the article page and return its main photo (og:image)."""
    host = urllib.parse.urlparse(link).netloc
    if "news.google." in host:
        return None  # Google News links are redirect pages, no article photo there
    html_bytes, _ = _get(link, max_bytes=800_000)
    html = html_bytes.decode("utf-8", errors="ignore")
    for pat in (r'<meta[^>]+property=["\']og:image(?::secure_url)?["\'][^>]+content=["\']([^"\']+)',
                r'<meta[^>]+content=["\']([^"\']+)["\'][^>]+property=["\']og:image',
                r'<meta[^>]+name=["\']twitter:image["\'][^>]+content=["\']([^"\']+)'):
        m = re.search(pat, html, re.I)
        if m:
            return urllib.parse.urljoin(link, m.group(1).replace("&amp;", "&"))
    return None


def ai_image(title, extra_prompt=""):
    """Free AI image from Pollinations (no key needed; set POLLINATIONS_TOKEN to remove limits)."""
    t = title.lower()
    scene = next((p for keys, p in AI_SCENES if any(k in t for k in keys)), AI_DEFAULT)
    prompt = f"{scene}, photorealistic, sports photography, high detail, no text, no logos, no watermark {extra_prompt}".strip()
    params = {"width": 1080, "height": 1350, "nologo": "true", "seed": random.randint(1, 10**6), "model": "flux"}
    tok = os.environ.get("POLLINATIONS_TOKEN", "").strip()
    if tok:
        params["token"] = tok
    url = "https://image.pollinations.ai/prompt/" + urllib.parse.quote(prompt) + "?" + urllib.parse.urlencode(params)
    import time
    for attempt in range(3):  # free tier allows ~1 image per 15 s
        try:
            raw, _ = _get(url, timeout=120)
            break
        except urllib.error.HTTPError as e:
            if e.code in (402, 429, 503) and attempt < 2:
                time.sleep(18)
                continue
            raise
    img = Image.open(io.BytesIO(raw))
    img.load()
    return img.convert("RGB")


def get_background(item, cfg, log=print):
    """Returns (PIL image, 'article'|'ai'|'design')."""
    mode = cfg.get("image_source", "article_then_ai")
    if mode != "ai_only":
        urls = [item.get("image")]
        try:
            urls.append(find_article_image(item["link"]))
        except Exception as e:  # noqa: BLE001
            log(f"   (no article page photo: {e})")
        for url in dict.fromkeys(u for u in urls if u):
            try:
                return _load_image(url, referer=item["link"]), "article"
            except Exception as e:  # noqa: BLE001
                log(f"   (article photo unusable: {e})")
    if mode in ("article_then_ai", "ai_only"):
        try:
            return ai_image(item["title"], cfg.get("ai_extra_prompt", "")), "ai"
        except Exception as e:  # noqa: BLE001
            log(f"   (AI image failed: {e})")
    return None, "design"


# ------------------------------------------------------------------ drawing
def _font(name, size):
    return ImageFont.truetype(os.path.join(FONT_DIR, name), size)


def _hex(c):
    c = c.lstrip("#")
    return tuple(int(c[i:i + 2], 16) for i in (0, 2, 4))


def _cover(img, w, h):
    s = max(w / img.width, h / img.height)
    img = img.resize((int(img.width * s + 1), int(img.height * s + 1)), Image.LANCZOS)
    x, y = (img.width - w) // 2, max(0, int((img.height - h) * 0.35))
    return img.crop((x, y, x + w, y + h))


def _wrap(draw, text, font, max_w):
    words, lines, cur = text.split(), [], ""
    for w in words:
        test = (cur + " " + w).strip()
        if draw.textlength(test, font=font) <= max_w:
            cur = test
        else:
            if cur:
                lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    return lines


def _design_background(accent):
    """Plain branded background when no photo is available."""
    bg = Image.new("RGB", (W, H), (10, 25, 60))
    d = ImageDraw.Draw(bg)
    for y in range(H):
        k = y / H
        d.line([(0, y), (W, y)], fill=(int(10 + 20 * k), int(25 + 60 * k), int(60 + 40 * k)))
    a = _hex(accent)
    for i in range(14):  # pitch-stripe accents
        x = -400 + i * 140
        d.polygon([(x, H), (x + 60, H), (x + 760, 0), (x + 700, 0)], fill=tuple(int(c * 0.10) + 15 for c in a))
    d.ellipse([W - 520, 120, W + 180, 820], outline=a, width=6)
    return bg


def make_poster(item, cfg, bg=None, ai_bg=False):
    accent = _hex(cfg.get("accent", "#FFC400"))
    brand = cfg.get("brand", "CRICKET FEVER ZONE")
    tag = cfg.get("tag", "CRICKET NEWS")
    handle = cfg.get("handle", "")

    if bg is None:
        canvas = _design_background(cfg.get("accent", "#FFC400"))
    else:
        canvas = _cover(bg, W, H)
        canvas = ImageEnhance.Contrast(canvas).enhance(1.08)
        canvas = ImageEnhance.Color(canvas).enhance(1.12)

    # bottom dark gradient for readable text
    grad = Image.new("L", (1, H))
    for y in range(H):
        k = max(0.0, (y - H * 0.30) / (H * 0.70))
        grad.putpixel((0, y), int(255 * min(1.0, k ** 1.1 * 1.15)))
    shade = Image.new("RGB", (W, H), (5, 8, 20))
    canvas = Image.composite(shade, canvas, grad.resize((W, H)))
    # top shade for the brand bar
    top = Image.new("L", (1, H))
    for y in range(H):
        top.putpixel((0, y), int(170 * max(0.0, 1 - y / 260)))
    canvas = Image.composite(shade, canvas, top.resize((W, H)))

    d = ImageDraw.Draw(canvas)

    # ---- brand bar (top)
    bf = _font("Anton-Regular.ttf", 54)
    d.ellipse([48, 46, 112, 110], fill=accent)                     # ball
    d.arc([58, 52, 102, 104], 290, 70, fill=(5, 8, 20), width=4)    # seam
    d.arc([58, 52, 102, 104], 110, 250, fill=(5, 8, 20), width=4)
    d.text((130, 38), brand, font=bf, fill=(255, 255, 255))
    # date (IST) on the right
    ist = datetime.now(timezone.utc) + timedelta(hours=5, minutes=30)
    df = _font("Poppins-Medium.ttf", 30)
    ds = ist.strftime("%d %b %Y")
    d.text((W - 48 - d.textlength(ds, font=df), 58), ds, font=df, fill=(230, 230, 230))

    # ---- headline
    title = re.sub(r"\s+-\s+[^-]{2,60}$", "", item["title"]).strip()
    size = 78
    while True:
        hf = _font("Poppins-Bold.ttf", size)
        lines = _wrap(d, title, hf, W - 120)
        if len(lines) <= 5 or size <= 46:
            break
        size -= 4
    if len(lines) > 5:
        lines = lines[:5]
        lines[-1] = lines[-1].rstrip(".,;:") + "…"
    lh = int(size * 1.42)
    block_h = lh * len(lines)
    bottom_band = 150
    y0 = H - bottom_band - block_h - 30

    # tag pill above headline
    tf = _font("Anton-Regular.ttf", 38)
    tw = d.textlength(tag, font=tf)
    py = y0 - 92
    d.rounded_rectangle([60, py, 60 + tw + 48, py + 64], radius=12, fill=accent)
    d.text((84, py + 5), tag, font=tf, fill=(5, 8, 20))

    # accent bar + headline text with soft shadow
    d.rectangle([60, y0 + 10, 70, y0 + block_h - 10], fill=accent)
    shadow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    sd = ImageDraw.Draw(shadow)
    for i, line in enumerate(lines):
        sd.text((96 + 3, y0 + i * lh + 4), line, font=hf, fill=(0, 0, 0, 200))
    shadow = shadow.filter(ImageFilter.GaussianBlur(4))
    canvas.paste(shadow, (0, 0), shadow)
    d = ImageDraw.Draw(canvas)
    for i, line in enumerate(lines):
        d.text((96, y0 + i * lh), line, font=hf, fill=(255, 255, 255))

    # ---- footer
    d.rectangle([0, H - bottom_band + 30, W, H], fill=(5, 8, 20))
    d.rectangle([0, H - bottom_band + 30, W, H - bottom_band + 36], fill=accent)
    ff = _font("Poppins-Medium.ttf", 30)
    left = f"Source: {item.get('source', '')}"[:48]
    d.text((60, H - 82), left, font=ff, fill=(200, 200, 200))
    if handle:
        hw = d.textlength(handle, font=ff)
        d.text((W - 60 - hw, H - 82), handle, font=ff, fill=accent)

    if ai_bg:  # be honest with readers: mark AI-made pictures
        nf = _font("Poppins-Medium.ttf", 22)
        d.text((W - 60 - d.textlength("AI-generated image", font=nf), 130), "AI-generated image",
               font=nf, fill=(220, 220, 220))

    out = io.BytesIO()
    canvas.save(out, "JPEG", quality=92, optimize=True)
    return out.getvalue()
