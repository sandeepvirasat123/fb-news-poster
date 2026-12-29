"""
Poster maker for CricketFeverZone.

Builds a 1080x1350 (4:5, best size for Facebook feed) news poster:
  background photo (article photo, or an AI-generated cricket image)
  + dark gradient + brand bar + headline in Hindi or English.

Needs Pillow (installed by the GitHub workflow).
"""

import base64
import io
import json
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
W, H = 1080, 1080  # square, like the CricketFeverZone example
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
    if img.width < 700 or img.height < 400:  # smaller photos look blurry once stretched to 1080 px
        raise ValueError(f"image too small for a sharp post ({img.width}x{img.height})")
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


def _cf_run(model, payload, timeout=90):
    """Call Cloudflare Workers AI (free 10,000 neurons/day)."""
    acc, tok = os.environ.get("CF_ACCOUNT_ID", "").strip(), os.environ.get("CF_API_TOKEN", "").strip()
    url = f"https://api.cloudflare.com/client/v4/accounts/{acc}/ai/run/{model}"
    req = urllib.request.Request(url, data=json.dumps(payload).encode(), headers={
        "Authorization": f"Bearer {tok}", "Content-Type": "application/json", "User-Agent": UA})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = json.loads(r.read())
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"Cloudflare {e.code}: {e.read()[:300]!r}") from None
    if not data.get("success", True):
        raise RuntimeError(f"Cloudflare error: {data.get('errors')}")
    return data.get("result", data)


def _scene_for(title):
    t = title.lower()
    return next((p for keys, p in AI_SCENES if any(k in t for k in keys)), AI_DEFAULT)


def news_scene_prompt(title, summary=""):
    """Let a free text AI turn the headline into a picture idea that matches the story."""
    sys_msg = ("You write prompts for an image generator for a cricket news page. Given a news headline "
               "(Hindi or English), describe ONE photorealistic scene that illustrates the story, in English, "
               "max 55 words. Rules: never name or describe real people; players are anonymous, seen from behind "
               "or far away, in plain unbranded kits; no text, no logos, no flags with text, no scoreboards with numbers. "
               "Mention setting, action, lighting and mood. Reply with the prompt only.")
    res = _cf_run("@cf/meta/llama-3.1-8b-instruct-fast", {"messages": [
        {"role": "system", "content": sys_msg},
        {"role": "user", "content": f"Headline: {title}\nSummary: {summary[:300]}"}], "max_tokens": 120})
    text = (res.get("response") or "").strip().strip('"')
    if len(text) < 20:
        raise RuntimeError("empty scene prompt")
    return text


def ai_image(title, extra_prompt="", summary="", log=print):
    style = ("photorealistic sports photography, dramatic stadium lighting, cinematic, high detail, "
             "no text, no logos, no watermark, no recognisable faces")
    if os.environ.get("CF_ACCOUNT_ID") and os.environ.get("CF_API_TOKEN"):
        try:
            scene = news_scene_prompt(title, summary)
            log(f"   AI scene: {scene[:110]}")
        except Exception as e:  # noqa: BLE001
            log(f"   (scene writer failed: {e}; using generic scene)")
            scene = _scene_for(title)
        res = _cf_run("@cf/black-forest-labs/flux-1-schnell",
                      {"prompt": f"{scene}, {style} {extra_prompt}".strip()[:2000], "steps": 8})
        img = Image.open(io.BytesIO(base64.b64decode(res["image"])))
        img.load()
        return img.convert("RGB")

    # fallback: Pollinations (needs a free key from enter.pollinations.ai)
    prompt = f"{_scene_for(title)}, {style} {extra_prompt}".strip()
    tok = os.environ.get("POLLINATIONS_TOKEN", "").strip()
    params = {"width": 1080, "height": 1350, "nologo": "true", "seed": random.randint(1, 10**6), "model": "flux"}
    if tok:
        url = "https://gen.pollinations.ai/image/" + urllib.parse.quote(prompt) + "?" + urllib.parse.urlencode(params)
        req = urllib.request.Request(url, headers={"Authorization": f"Bearer {tok}", "User-Agent": UA})
    else:
        url = "https://image.pollinations.ai/prompt/" + urllib.parse.quote(prompt) + "?" + urllib.parse.urlencode(params)
        req = urllib.request.Request(url, headers={"User-Agent": UA})
    import time
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=120) as r:
                raw = r.read()
            break
        except urllib.error.HTTPError as e:
            if e.code in (429, 503) and attempt < 2:
                time.sleep(18)
                continue
            raise
    img = Image.open(io.BytesIO(raw))
    img.load()
    return img.convert("RGB")


WIKI_UA = "CricketFeverZoneBot/1.0 (https://github.com/sandeepvirasat123/fb-news-poster)"


def _wiki_json(url):
    req = urllib.request.Request(url, headers={"User-Agent": WIKI_UA, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.loads(r.read())


def main_player_name(title, summary=""):
    """Free text AI picks the main cricketer named in the headline (English name), or ''."""
    res = _cf_run("@cf/meta/llama-3.1-8b-instruct-fast", {"messages": [
        {"role": "system", "content": "From a cricket news headline (Hindi or English), return ONLY the full name, "
         "in English, of the ONE cricketer the story is mainly about. If no individual player is the main "
         "subject (team news, schedule, venue), return NONE. No other words."},
        {"role": "user", "content": f"{title}\n{summary[:200]}"}], "max_tokens": 20})
    name = (res.get("response") or "").strip().strip('".')
    if not name or "none" in name.lower() or len(name) > 40 or len(name.split()) > 4:
        return ""
    return name


def wiki_credit(img_url):
    """Author + licence of a Wikimedia Commons file (required by CC licences)."""
    fname = urllib.parse.unquote(img_url.split("/")[-1])
    if "/thumb/" in img_url:
        fname = urllib.parse.unquote(img_url.split("/thumb/")[1].split("/")[2])
    q = urllib.parse.urlencode({"action": "query", "titles": f"File:{fname}", "prop": "imageinfo",
                                "iiprop": "extmetadata", "format": "json"})
    pages = _wiki_json(f"https://commons.wikimedia.org/w/api.php?{q}")["query"]["pages"]
    meta = next(iter(pages.values()))["imageinfo"][0]["extmetadata"]
    artist = re.sub(r"<[^>]+>", "", meta.get("Artist", {}).get("value", "")).strip() or "Unknown author"
    lic = meta.get("LicenseShortName", {}).get("value", "").strip() or "see Wikimedia Commons"
    return f"Photo: {artist[:60]}, {lic}, via Wikimedia Commons"


def wiki_player_photo(name):
    """Free-licensed photo of the player from Wikipedia/Wikimedia Commons. Returns (url, page title)."""
    q = urllib.parse.urlencode({"action": "query", "list": "search", "srsearch": f"{name} cricketer",
                                "srlimit": 3, "format": "json"})
    hits = _wiki_json(f"https://en.wikipedia.org/w/api.php?{q}")["query"]["search"]
    last = name.split()[-1].lower()
    for h in hits:
        if last not in h["title"].lower():
            continue
        info = _wiki_json("https://en.wikipedia.org/api/rest_v1/page/summary/" + urllib.parse.quote(h["title"].replace(" ", "_")))
        desc = (info.get("description") or "") + " " + (info.get("extract") or "")[:300]
        img = (info.get("originalimage") or {}).get("source")
        if not img and (info.get("thumbnail") or {}).get("source"):  # ask Wikimedia for a big version
            img = re.sub(r"/\d+px-", "/1280px-", info["thumbnail"]["source"])
        if img and "cricket" in desc.lower():
            return img, h["title"]
    return None, None


def get_background(item, cfg, log=print):
    """Returns (PIL image, 'article'|'ai'|'design')."""
    mode = cfg.get("image_source", "ai_then_article")

    def try_article():
        urls = [item.get("image")]
        try:
            urls.append(find_article_image(item["link"]))
        except Exception as e:  # noqa: BLE001
            log(f"   (no article page photo: {e})")
        for url in dict.fromkeys(u for u in urls if u):
            try:
                return _load_image(url, referer=item["link"])
            except Exception as e:  # noqa: BLE001
                log(f"   (article photo unusable: {e})")
        return None

    def try_wiki():
        if not (os.environ.get("CF_ACCOUNT_ID") and os.environ.get("CF_API_TOKEN")):
            return None
        try:
            name = main_player_name(item["title"], item.get("summary", ""))
            if not name:
                return None
            url, page = wiki_player_photo(name)
            if not url:
                log(f"   (no free photo found for {name})")
                return None
            req = urllib.request.Request(url, headers={"User-Agent": WIKI_UA})
            with urllib.request.urlopen(req, timeout=30) as r:
                img = Image.open(io.BytesIO(r.read(15_000_000)))
                img.load()
            log(f"   Player photo: {page} (Wikimedia Commons)")
            item["_photo_credit"] = "Photo: Wikimedia Commons"
            try:
                item["_photo_credit_full"] = wiki_credit(url)
            except Exception:  # noqa: BLE001
                item["_photo_credit_full"] = f"Photo: {page}, via Wikimedia Commons"
            return img.convert("RGB")
        except Exception as e:  # noqa: BLE001
            log(f"   (player photo failed: {e})")
            return None

    def try_ai():
        try:
            return ai_image(item["title"], cfg.get("ai_extra_prompt", ""), item.get("summary", ""), log)
        except Exception as e:  # noqa: BLE001
            log(f"   (AI image failed: {e})")
            return None

    order = {"wiki_then_ai": ("wiki", "ai"), "real_first": ("article", "wiki", "ai"), "ai_then_article": ("ai", "article"),
             "article_then_ai": ("article", "ai"), "ai_only": ("ai",),
             "article_only": ("article",)}.get(mode, ("article", "wiki", "ai"))
    fns = {"ai": try_ai, "article": try_article, "wiki": try_wiki}
    for kind in order:
        img = fns[kind]()
        if img is not None:
            return img, kind
    return None, "design"


# ------------------------------------------------------------------ text plan
THEME = {}  # this week's look (set by themes.apply)

LABELS = [  # (words in headline/summary, banner text)
    (("ruled out", "injur", "चोट", "बाहर", "retire", "संन्यास", "banned", "suspend", "breaking"), "BREAKING NEWS"),
    (("record", "रिकॉर्ड", "century", "शतक", "hat-trick", "हैट्रिक", "fastest", "sixes", "छक्के"), "RECORD ALERT"),
    (("beat", "won ", "win ", "हराया", "जीत", "thrash", "clinch", "victory", "defeat"), "MATCH RESULT"),
    (("squad", "announce", "टीम का ऐलान", "named", "captain", "कप्तान", "selected"), "SQUAD UPDATE"),
    (("ipl", "auction", "नीलामी", "retain"), "IPL UPDATE"),
]


def has_hindi(t):
    return bool(re.search(r"[\u0900-\u097F]", t))


def plan_text(item):
    """Split a news headline into: banner label, big main line, sub line, details."""
    title = re.sub(r"\s+-\s+[^-]{2,60}$", "", item["title"]).strip()
    title = re.sub(r"\s+-\s+[a-z0-9 ,'-]{20,}$", "", title)  # Jagran-style english slug tails
    summary = (item.get("summary") or "").strip()
    low = (title + " " + summary).lower()
    label = next((lab for keys, lab in LABELS if any(k in low for k in keys)), "BIG UPDATE")

    main, sub = title, ""
    for sep in (": ", " | ", " – ", " — ", "; ", ", "):
        if sep in title:
            a, b = title.split(sep, 1)
            if len(a.split()) >= 2 and len(b.split()) >= 2:
                main, sub = a.strip(" '‘’\"“”"), b.strip()
                break
    if not sub and len(title.split()) > 9:  # long headline without a natural split
        words = title.split()
        cut = len(words) // 2
        for j in range(cut - 2, cut + 3):  # prefer to split before a small joining word
            if 0 < j < len(words) and words[j].lower() in (
                    "as", "after", "with", "for", "to", "in", "on", "against", "while", "amid",
                    "ने", "के", "में", "से", "पर", "को", "का", "की"):
                cut = j
                break
        main, sub = " ".join(words[:cut]), " ".join(words[cut:])
    details = ""
    if summary and summary[:40].lower() not in title.lower():
        details = re.split(r"(?<=[.!?।])\s", summary)[0]
        if len(details) > 120:
            details = details[:120].rsplit(" ", 1)[0] + "…"
    return label, main, sub, details


# ------------------------------------------------------------------ drawing
def _font(name, size):
    return ImageFont.truetype(os.path.join(FONT_DIR, name), size)


def _hex(c):
    c = c.lstrip("#")
    return tuple(int(c[i:i + 2], 16) for i in (0, 2, 4))


def _sharp_resize(img, size):
    """High-quality resize; when a picture is enlarged, sharpen it a little so it does not look soft."""
    up = size[0] / img.width
    img = img.resize(size, Image.LANCZOS)
    if up > 1.1:
        img = img.filter(ImageFilter.UnsharpMask(radius=1.4 + min(up, 2.5) * 0.4, percent=int(60 + min(up, 2.5) * 25),
                                                 threshold=2))
    return img


def save_jpeg(img, out):
    """Facebook re-compresses uploads: start from the best quality, full colour detail (sharp red/yellow text)."""
    img.convert("RGB").save(out, "JPEG", quality=96, subsampling=0, optimize=True)


def _cover(img, w, h):
    s = max(w / img.width, h / img.height)
    img = _sharp_resize(img, (int(img.width * s + 1), int(img.height * s + 1)))
    x, y = (img.width - w) // 2, max(0, int((img.height - h) * 0.4))
    return img.crop((x, y, x + w, y + h))


def _wrap(draw, text, font, max_w):
    words, lines, cur = text.split(), [], ""
    for w in words:
        test = (cur + " " + w).strip()
        if draw.textlength(test, font=font) <= max_w or not cur:
            cur = test
        else:
            lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    return lines


def _fit(draw, text, font_name, max_w, max_lines, start, smallest):
    size = start
    while True:
        f = _font(font_name, size)
        lines = _wrap(draw, text, f, max_w)
        if not lines:
            return f, [], size
        widest = max(draw.textlength(l, font=f) for l in lines)
        if (len(lines) <= max_lines and widest <= max_w) or size <= smallest:
            return f, lines[:max_lines], size
        size -= 4


def _design_background(W=1080, H=1080):
    bg = Image.new("RGB", (W, H))
    d = ImageDraw.Draw(bg)
    for y in range(H):
        k = y / H
        d.line([(0, y), (W, y)], fill=(int(12 + 18 * k), int(16 + 50 * k), int(40 + 10 * k)))
    for x, y in ((90, 120), (W - 90, 120)):  # floodlights
        for r in range(160, 0, -8):
            a = int(255 * (1 - r / 160) ** 2)
            d.ellipse([x - r, y - r, x + r, y + r], fill=(min(255, 12 + a), min(255, 16 + a), min(255, 40 + a)))
    return bg.filter(ImageFilter.GaussianBlur(6))


def _shadow_text(canvas, xy, text, font, fill, shadow=(0, 0, 0), blur=6, offset=(4, 5), anchor="ma", stroke=0):
    layer = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    ImageDraw.Draw(layer).text((xy[0] + offset[0], xy[1] + offset[1]), text, font=font,
                               fill=shadow + (230,), anchor=anchor, stroke_width=stroke)
    layer = layer.filter(ImageFilter.GaussianBlur(blur))
    canvas.paste(layer, (0, 0), layer)
    ImageDraw.Draw(canvas).text(xy, text, font=font, fill=fill, anchor=anchor,
                                stroke_width=stroke, stroke_fill=(60, 30, 0))


def _gold(canvas, xy, text, font, anchor="ma"):
    """Yellow-gold gradient text with shadow, like the example."""
    d = ImageDraw.Draw(canvas)
    l, t, r, b = d.textbbox(xy, text, font=font, anchor=anchor)
    pad = 12
    _shadow_text(canvas, xy, text, font, (0, 0, 0), blur=8, offset=(5, 7), anchor=anchor)
    mask = Image.new("L", canvas.size, 0)
    ImageDraw.Draw(mask).text(xy, text, font=font, fill=255, anchor=anchor)
    grad = Image.new("RGB", canvas.size)
    gd = ImageDraw.Draw(grad)
    for y in range(max(0, t - pad), min(H, b + pad)):
        k = (y - t) / max(1, b - t)
        gd.line([(l - pad, y), (r + pad, y)], fill=(255, int(232 - 50 * k), int(80 - 70 * max(0, k))))
    canvas.paste(grad, (0, 0), mask)


def _warning(d, cx, cy, s, fill):
    d.polygon([(cx, cy - s), (cx - s * 1.1, cy + s * 0.8), (cx + s * 1.1, cy + s * 0.8)], fill=fill)
    d.rounded_rectangle([cx - 5, cy - s * 0.45, cx + 5, cy + s * 0.3], radius=4, fill=(255, 255, 255))
    d.ellipse([cx - 6, cy + s * 0.42, cx + 6, cy + s * 0.62], fill=(255, 255, 255))


def _logo_icon(canvas, x, y, size, accent):
    custom = os.path.join(HERE, "logo.png")
    if os.path.exists(custom):
        lg = Image.open(custom).convert("RGBA")
        lg.thumbnail((size, size))
        canvas.paste(lg, (x, y + (size - lg.height) // 2), lg)
        return lg.width
    d = ImageDraw.Draw(canvas)
    d.polygon([(x + 8, y + size - 10), (x + size - 22, y + 8), (x + size - 8, y + 20), (x + 22, y + size)],
              fill=accent)  # bat
    d.ellipse([x, y + size - 30, x + 30, y + size], fill=(220, 30, 40))  # ball
    return size


def make_poster_bold(item, cfg, bg=None, ai_bg=False):
    W, H = 1080, 1080
    accent = _hex(cfg.get("accent", "#FFC400"))
    red = _hex(cfg.get("banner_color", "#D3121B"))
    label, main, sub, details = plan_text(item)
    label = item.get("_label") or label
    hindi = has_hindi(main + sub)

    # ---- background: darkened photo + vignette
    canvas = _design_background() if bg is None else _cover(bg, W, H)
    canvas = ImageEnhance.Brightness(canvas).enhance(0.62)
    canvas = ImageEnhance.Contrast(canvas).enhance(1.15)
    canvas = ImageEnhance.Color(canvas).enhance(1.15)
    vig = Image.new("L", (W, H), 0)
    vd = ImageDraw.Draw(vig)
    for i in range(60):
        vd.rectangle([i * 6, i * 6, W - i * 6, H - i * 6], outline=int(200 * (1 - i / 60) ** 2.2))
    canvas = Image.composite(Image.new("RGB", (W, H), (0, 0, 0)), canvas, vig.filter(ImageFilter.GaussianBlur(30)))
    canvas = canvas.convert("RGB")
    d = ImageDraw.Draw(canvas)

    footer_top = H - 150

    # ---- red banner with warning icons
    bf = _font("FiraSans-BlackItalic.ttf", 66)
    tw = d.textlength(label, font=bf)
    bw, bh, by = tw + 150, 96, 48
    bx = (W - bw) / 2
    d.polygon([(bx + 20, by), (bx + bw, by), (bx + bw - 20, by + bh), (bx, by + bh)], fill=red)
    d.line([(bx + 24, by + 4), (bx + bw - 6, by + 4)], fill=tuple(min(255, c + 60) for c in red), width=3)
    _shadow_text(canvas, (W / 2, by + bh / 2), label, bf, (255, 255, 255), blur=3, offset=(2, 3), anchor="mm")
    d = ImageDraw.Draw(canvas)
    tri = tuple(min(255, int(c * 1.1)) for c in red)
    _warning(d, bx - 22, by + bh / 2 + 2, 50, tri)
    _warning(d, bx + bw + 22, by + bh / 2 + 2, 50, tri)

    # ---- text blocks (sized to fit, then centred vertically)
    maxw = W - 110
    if hindi:
        mf, mlines, msize = _fit(d, main, "Poppins-Bold.ttf", maxw, 3, 118, 62)
        sf, slines, ssize = _fit(d, sub, "Poppins-Bold.ttf", maxw, 3, 64, 40) if sub else (None, [], 0)
        mlh, slh = int(msize * 1.38), int(ssize * 1.38)
    else:
        main, sub = main.upper(), sub.upper()
        mf, mlines, msize = _fit(d, main, "FiraSans-BlackItalic.ttf", maxw, 3, 150, 64)
        sf, slines, ssize = _fit(d, sub, "FiraSans-ExtraBoldItalic.ttf", maxw, 3, 74, 42) if sub else (None, [], 0)
        mlh, slh = int(msize * 1.06), int(ssize * 1.12)
    df = _font("FiraSans-SemiBold.ttf" if not has_hindi(details) else "Poppins-Medium.ttf", 34)
    dl_font = _font("FiraSans-BlackItalic.ttf", 38)
    dlabel = "खास बात:" if has_hindi(details) else "DETAILS:"
    if has_hindi(details):
        dl_font = _font("Poppins-Bold.ttf", 34)
    dlw = d.textlength(dlabel + " ", font=dl_font)
    dlines = _wrap(d, details, df, maxw - dlw - 40)[:3] if details else []
    dlh = 46

    gap1, gap2 = 26, 40
    total = mlh * len(mlines) + (gap1 + slh * len(slines) if slines else 0) + (gap2 + dlh * len(dlines) if dlines else 0)
    top_area, bottom_area = by + bh + 40, footer_top - 30
    y = top_area + max(0, (bottom_area - top_area - total) // 2)

    for line in mlines:
        _gold(canvas, (W / 2, y), line, mf)
        y += mlh
    if slines:
        y += gap1
        for line in slines:
            _shadow_text(canvas, (W / 2, y), line, sf, (255, 255, 255), blur=6)
            y += slh
    if dlines:
        y += gap2
        x0 = 70
        d = ImageDraw.Draw(canvas)
        _shadow_text(canvas, (x0, y), dlabel, dl_font, accent, blur=4, offset=(2, 3), anchor="la")
        for line in dlines:
            _shadow_text(canvas, (x0 + dlw, y + 4), line, df, (255, 255, 255), blur=4, offset=(2, 3), anchor="la")
            y += dlh

    # ---- footer
    d = ImageDraw.Draw(canvas)
    d.rectangle([0, footer_top, W, H], fill=(8, 8, 10))
    d.line([(0, footer_top), (W, footer_top)], fill=(70, 70, 70), width=2)
    brand = cfg.get("brand_name", "CricketFeverZone")
    tagline = cfg.get("tagline", "YOUR DAILY DOSE OF CRICKET")
    bfnt = _font("FiraSans-BlackItalic.ttf", 50)
    tfnt = _font("FiraSans-SemiBold.ttf", 34)
    bw_ = d.textlength(brand, font=bfnt)
    tw_ = d.textlength(tagline, font=tfnt)
    iw = 66
    total_w = iw + 14 + bw_ + 34 + tw_
    x = (W - total_w) / 2
    fy = footer_top + 22
    iw = _logo_icon(canvas, int(x), fy, 66, accent)
    d = ImageDraw.Draw(canvas)
    x += iw + 14
    d.text((x, fy + 33), brand, font=bfnt, fill=(255, 255, 255), anchor="lm")
    x += bw_ + 17
    d.line([(x, fy + 8), (x, fy + 58)], fill=(200, 200, 200), width=3)
    x += 17
    d.text((x, fy + 35), tagline, font=tfnt, fill=(235, 235, 235), anchor="lm")
    follow = cfg.get("follow_line", "FOLLOW FOR ALL CRICKET UPDATES")
    ff = _font("FiraSans-SemiBold.ttf", 28)
    fw = d.textlength(follow, font=ff)
    yy = H - 32
    d.text((W / 2, yy), follow, font=ff, fill=(220, 220, 220), anchor="mm")
    d.line([(W / 2 - fw / 2 - 150, yy), (W / 2 - fw / 2 - 20, yy)], fill=(150, 150, 150), width=2)
    d.line([(W / 2 + fw / 2 + 20, yy), (W / 2 + fw / 2 + 150, yy)], fill=(150, 150, 150), width=2)

    # small print: source + date (+ AI note) just above the footer
    ist = datetime.now(timezone.utc) + timedelta(hours=5, minutes=30)
    note = f"Source: {item.get('source', '')}  •  {ist:%d %b %Y}" + ("  •  AI-generated image" if ai_bg else "")
    nf = _font("Poppins-Medium.ttf", 22)
    d.text((W - 30, footer_top - 14), note, font=nf, fill=(205, 205, 205), anchor="rd")

    out = io.BytesIO()
    save_jpeg(canvas, out)
    return out.getvalue()


def _fit_whole_photo(img, W, H, top=118):
    """Show the WHOLE photo (never cut): sharp photo at the top, blurred copy of it fills the rest."""
    back = _cover(img, W, H).filter(ImageFilter.GaussianBlur(28))
    back = ImageEnhance.Brightness(back).enhance(0.55)
    scale = min(W / img.width, (H * 0.62) / img.height, 1.6)  # never stretch a small photo too much
    fg = _sharp_resize(img, (int(img.width * scale), int(img.height * scale)))
    x = (W - fg.width) // 2
    # soft shadow under the photo
    sh = Image.new("L", (W, H), 0)
    ImageDraw.Draw(sh).rectangle([x + 6, top + 12, x + fg.width + 6, top + fg.height + 14], fill=170)
    back = Image.composite(Image.new("RGB", (W, H), (0, 0, 0)), back, sh.filter(ImageFilter.GaussianBlur(14)))
    back.paste(fg, (x, top))
    return back, top + fg.height


def make_poster_clean(item, cfg, bg=None, ai_bg=False):
    """Clean photo post, 1080x1350 (4:5 = biggest size in the Facebook feed)."""
    W, H = 1080, 1350
    accent = _hex(cfg.get("accent", "#FFC400"))
    red = _hex(cfg.get("banner_color", "#D3121B"))
    label = item.get("_label") or plan_text(item)[0]
    title = re.sub(r"\s+-\s+[^-]{2,60}$", "", item["title"]).strip()
    title = re.sub(r"\s+-\s+[a-z0-9 ,'-]{20,}$", "", title)
    hindi = has_hindi(title)

    photo_bottom = None
    if bg is None:
        canvas = _design_background(W, H)
    elif bg.width / bg.height < 1.2:
        canvas = _cover(bg, W, H)           # square/tall pictures fill the poster
    else:
        canvas, photo_bottom = _fit_whole_photo(bg, W, H)
    canvas = ImageEnhance.Contrast(canvas).enhance(1.06)
    canvas = ImageEnhance.Color(canvas).enhance(1.08)
    # gradients: light at top (for logo), strong at bottom (for headline)
    m = Image.new("L", (1, H))
    for y in range(H):
        top = max(0.0, 1 - y / 220) * 150
        start = (photo_bottom - 60) if photo_bottom else H * 0.42
        bot = max(0.0, (y - start) / max(1, H - start)) ** 1.3 * 250
        m.putpixel((0, y), int(min(250, top + bot)))
    canvas = Image.composite(Image.new("RGB", (W, H), (6, 8, 14)), canvas, m.resize((W, H)))
    d = ImageDraw.Draw(canvas)

    # top: logo + name, date on the right
    iw = _logo_icon(canvas, 44, 40, 64, accent)
    d = ImageDraw.Draw(canvas)
    name_f = _font("FiraSans-BlackItalic.ttf", 46)
    _shadow_text(canvas, (44 + iw + 14, 72), cfg.get("brand_name", "CricketFeverZone"), name_f,
                 (255, 255, 255), blur=4, offset=(2, 3), anchor="lm")
    ist = datetime.now(timezone.utc) + timedelta(hours=5, minutes=30)
    df = _font("FiraSans-SemiBold.ttf", 30)
    ds = f"{ist:%d %b %Y}"
    dw = ImageDraw.Draw(canvas).textlength(ds, font=df)
    d = ImageDraw.Draw(canvas)
    d.rounded_rectangle([W - 44 - dw - 36, 50, W - 44, 96], radius=23, fill=(0, 0, 0, 0), outline=(255, 255, 255), width=2)
    d.text((W - 44 - dw / 2 - 18, 73), ds, font=df, fill=(255, 255, 255), anchor="mm")

    # headline block, bottom-aligned
    maxw = W - 2 * 64
    if hindi:
        hf, lines, size = _fit(d, title, "Poppins-Bold.ttf", maxw, 4, 76, 50)
        lh = int(size * 1.42)
    else:
        fen = THEME.get("font_en", "FiraSans-BlackItalic.ttf")
        hf, lines, size = _fit(d, title.upper() if fen.startswith("Anton") else title, fen, maxw, 4,
                               104 if fen.startswith("Anton") else 98, 52)
        lh = int(size * (1.16 if fen.startswith("Anton") else 1.12))
    if len(_wrap(d, title, hf, maxw)) > len(lines):
        lines[-1] = lines[-1].rstrip(".,;:") + "…"
    footer_y = H - 92
    y_end = footer_y - 40
    y0 = y_end - lh * len(lines)

    # label pill
    lf = _font("Poppins-Bold.ttf", 40) if has_hindi(label) else _font("FiraSans-BlackItalic.ttf", 44)
    lw = d.textlength(label, font=lf)
    py = y0 - 100
    d.rounded_rectangle([64, py, 64 + lw + 56, py + 72], radius=12, fill=red)
    d.rectangle([64, py, 74, py + 72], fill=accent)  # accent edge makes the label pop in the feed
    d.text((64 + 32, py + 36), label, font=lf, fill=(255, 255, 255), anchor="lm")

    for i, line in enumerate(lines):
        col = accent if i == 0 else (255, 255, 255)  # first line in yellow for punch
        _shadow_text(canvas, (64, y0 + i * lh), line, hf, col, blur=5, offset=(2, 4), anchor="la")
    d = ImageDraw.Draw(canvas)

    # slim footer
    d.line([(64, footer_y), (W - 64, footer_y)], fill=accent, width=3)
    ff = _font("FiraSans-SemiBold.ttf", 28)
    src = f"Source: {item.get('source', '')}"
    credit = "AI image" if ai_bg else item.get("_photo_credit", "")
    if credit:
        cf = _font("FiraSans-SemiBold.ttf", 22)
        _shadow_text(canvas, (W - 48, 112), credit, cf, (230, 230, 230), blur=3, offset=(1, 2), anchor="ra")
        d = ImageDraw.Draw(canvas)
    d.text((64, footer_y + 44), src, font=ff, fill=(200, 200, 200), anchor="lm")
    fl = cfg.get("follow_short", "Follow for daily cricket updates")
    d.text((W - 64, footer_y + 44), fl, font=ff, fill=accent, anchor="rm")

    out = io.BytesIO()
    save_jpeg(canvas, out)
    return out.getvalue()


def make_poster(item, cfg, bg=None, ai_bg=False):
    if cfg.get("style", "clean") == "bold":
        return make_poster_bold(item, cfg, bg, ai_bg)
    return make_poster_clean(item, cfg, bg, ai_bg)


# ------------------------------------------------------------------ live scorecard
TEAM_COLORS = {
    "india": (19, 76, 186), "australia": (232, 178, 0), "england": (12, 35, 102), "pakistan": (1, 102, 51),
    "south africa": (0, 122, 77), "new zealand": (30, 30, 30), "sri lanka": (20, 45, 140),
    "bangladesh": (0, 106, 78), "afghanistan": (0, 82, 160), "west indies": (122, 0, 38),
    "zimbabwe": (205, 32, 44), "ireland": (22, 155, 98), "netherlands": (255, 102, 0),
    "chennai": (249, 205, 5), "mumbai": (0, 75, 160), "bengaluru": (200, 16, 46), "kolkata": (58, 34, 93),
    "delhi": (0, 92, 175), "rajasthan": (234, 26, 133), "punjab": (221, 31, 45), "hyderabad": (255, 130, 42),
    "gujarat": (27, 33, 51), "lucknow": (0, 87, 226),
}
EVENT_COLORS = {"MATCH DAY": (124, 58, 237), "LIVE": (226, 29, 45), "INNINGS BREAK": (255, 179, 0), "STUMPS": (61, 123, 255), "RESULT": (29, 185, 84)}


def _team_color(name):
    low = name.lower()
    for k, c in TEAM_COLORS.items():
        if k in low:
            return c
    h = sum(map(ord, name))
    return (60 + h * 37 % 150, 60 + h * 53 % 150, 90 + h * 71 % 140)


def make_scorecard(m, event, cfg):
    import scores
    W, H = 1080, 1350
    accent = _hex(cfg.get("accent", "#FFC400"))
    canvas = _design_background(W, H).convert("RGBA")
    stripes = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    sd = ImageDraw.Draw(stripes)
    for i in range(9):  # faint pitch stripes
        x = -300 + i * 190
        sd.polygon([(x, H), (x + 70, H), (x + 470, 0), (x + 400, 0)], fill=(255, 255, 255, 9))
    canvas = Image.alpha_composite(canvas, stripes)
    d = ImageDraw.Draw(canvas)

    # brand bar
    iw = _logo_icon(canvas, 44, 40, 64, accent)
    d = ImageDraw.Draw(canvas)
    d.text((44 + iw + 14, 72), cfg.get("brand_name", "CricketFeverZone"),
           font=_font("FiraSans-BlackItalic.ttf", 46), fill=(255, 255, 255), anchor="lm")
    ist = datetime.now(timezone.utc) + timedelta(hours=5, minutes=30)
    df = _font("FiraSans-SemiBold.ttf", 30)
    ds = f"{ist:%d %b %Y}"
    dw = d.textlength(ds, font=df)
    d.rounded_rectangle([W - 44 - dw - 36, 50, W - 44, 96], radius=23, outline=(255, 255, 255), width=2)
    d.text((W - 44 - dw / 2 - 18, 73), ds, font=df, fill=(255, 255, 255), anchor="mm")

    # event pill
    ec = EVENT_COLORS[event]
    pf = _font("FiraSans-BlackItalic.ttf", 44)
    label = event
    lw = d.textlength(label, font=pf)
    dot = 34 if event == "LIVE" else 0
    pw = lw + 70 + dot
    px, py = (W - pw) / 2, 150
    d.rounded_rectangle([px, py, px + pw, py + 76], radius=38, fill=ec)
    txt_col = (20, 20, 20) if event == "INNINGS BREAK" else (255, 255, 255)
    if dot:
        d.ellipse([px + 30, py + 27, px + 52, py + 49], fill=(255, 255, 255))
    d.text((px + 35 + dot + lw / 2, py + 38), label, font=pf, fill=txt_col, anchor="mm")

    # match name
    nf, nlines, _ = _fit(d, m.get("name", ""), "FiraSans-SemiBold.ttf", W - 160, 2, 42, 30)
    y = 262
    for line in nlines:
        d.text((W / 2, y), line, font=nf, fill=(225, 230, 240), anchor="ma")
        y += 52

    # team panels
    ts = scores.team_scores(m)
    teams = list(ts.keys())[:2]
    panel_top = max(y + 40, 400)
    ph = 230
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ld = ImageDraw.Draw(layer)
    for i, team in enumerate(teams):
        top = panel_top + i * (ph + 50)
        ld.rounded_rectangle([70, top, W - 70, top + ph], radius=30, fill=(255, 255, 255, 26),
                             outline=(255, 255, 255, 60), width=2)
    canvas = Image.alpha_composite(canvas, layer)
    d = ImageDraw.Draw(canvas)
    for i, team in enumerate(teams):
        top = panel_top + i * (ph + 50)
        cx, cy, r = 70 + 40 + 72, top + ph / 2, 72
        d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=_team_color(team), outline=(255, 255, 255), width=4)
        sn = scores.short_name(m, team)
        d.text((cx, cy), sn, font=_font("FiraSans-BlackItalic.ttf", 46 if len(sn) <= 3 else 38),
               fill=(255, 255, 255), anchor="mm")
        inns = ts[team]
        sc = scores.score_text(inns) or ("" if event == "MATCH DAY" else "Yet to bat")
        ov = scores.last_overs(inns)
        sf, _, _ = _fit(d, sc, "FiraSans-BlackItalic.ttf", 430, 1, 104, 54)
        if sc in ("Yet to bat", ""):
            sf = _font("FiraSans-SemiBold.ttf", 44)
        d.text((W - 110, cy - (18 if ov else 0)), sc, font=sf, fill=accent if sc != "Yet to bat" else (200, 200, 200),
               anchor="rm")
        if ov:
            d.text((W - 110, cy + 52), f"({ov})", font=_font("FiraSans-SemiBold.ttf", 32),
                   fill=(210, 210, 210), anchor="rm")
        tf, tl, _ = _fit(d, team, "FiraSans-SemiBold.ttf", 330, 2, 40, 28)
        ty = cy - (len(tl) * 46) / 2
        for line in tl:
            d.text((cx + r + 28, ty), line, font=tf, fill=(255, 255, 255), anchor="la")
            ty += 46
    if len(teams) == 2:
        vy = panel_top + ph + 25
        d.ellipse([W / 2 - 34, vy - 34, W / 2 + 34, vy + 34], fill=(12, 16, 30), outline=accent, width=3)
        d.text((W / 2, vy), "VS", font=_font("FiraSans-BlackItalic.ttf", 30), fill=accent, anchor="mm")

    # status box
    status = scores.display_status(m, event)
    sy = panel_top + 2 * ph + 50 + 50
    if status:
        sf, sl, ss = _fit(d, status, "FiraSans-ExtraBoldItalic.ttf", W - 220, 3, 56, 34)
        bh = len(sl) * int(ss * 1.25) + 60
        res = event == "RESULT"
        d.rounded_rectangle([70, sy, W - 70, sy + bh], radius=26,
                            fill=accent if res else (255, 255, 255), outline=None)
        yy = sy + 30
        for line in sl:
            d.text((W / 2, yy), line, font=sf, fill=(15, 15, 20), anchor="ma")
            yy += int(ss * 1.25)
        sy += bh

    # venue + footer
    if m.get("venue"):
        vf, vl, _ = _fit(d, m["venue"], "FiraSans-SemiBold.ttf", W - 160, 1, 30, 22)
        d.text((W / 2, min(sy + 40, H - 160)), vl[0], font=vf, fill=(190, 195, 210), anchor="ma")
    fy = H - 92
    d.line([(64, fy), (W - 64, fy)], fill=accent, width=3)
    ff = _font("FiraSans-SemiBold.ttf", 28)
    d.text((64, fy + 44), (m.get("matchType") or "").upper() + " • LIVE SCORES", font=ff, fill=(200, 200, 200), anchor="lm")
    d.text((W - 64, fy + 44), "Follow for live cricket updates", font=ff, fill=accent, anchor="rm")

    out = io.BytesIO()
    save_jpeg(canvas, out)
    return out.getvalue()
