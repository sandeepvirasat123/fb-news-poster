"""
Auto Reels + Stories for CricketFeverZone.

Reel = 9:16 vertical video (1080x1920, 15-40 s):
  moving background picture + 3-5 text "beats" + optional voiceover (free Microsoft voices via edge-tts)
Story = 9:16 picture (first beat of the reel style).

Facebook APIs used: /{page}/video_reels (Reels), /{page}/photos + /{page}/photo_stories (Stories).
"""

import asyncio
import io
import json
import os
import re
import subprocess
import tempfile
import urllib.error
import urllib.parse
import urllib.request

from PIL import Image, ImageDraw, ImageEnhance, ImageFilter

import poster

W, H = 1080, 1920
SAFE_TOP, SAFE_BOTTOM = 330, 1480   # keep text clear of Facebook's Reels buttons and caption
VOICES = {"hi": "hi-IN-MadhurNeural", "en": "en-IN-PrabhatNeural"}
THEME = {}  # this week's look (set by themes.apply)
HINDI = re.compile(r"[ऀ-ॿ]")


# ------------------------------------------------------------------ pictures
def _design_bg(w, h):
    """Colourful full-frame background (theme colours, stadium lights, stripes) when there is no photo."""
    c1 = [v * 0.55 for v in poster._hex(THEME.get("banner", "#D3121B"))]
    c2 = [v + 18 for v in tuple(THEME.get("panel", (8, 10, 24)))]
    img = Image.new("RGB", (w, h))
    d = ImageDraw.Draw(img, "RGBA")
    for y in range(h):
        k = y / h
        d.line([(0, y), (w, y)], fill=tuple(int(min(255, a * (1 - k) + b * k)) for a, b in zip(c1, c2)))
    for x in range(-h, w, 120):  # diagonal stripes
        d.line([(x, h), (x + h, 0)], fill=(255, 255, 255, 14), width=46)
    glow = Image.new("L", (w, h), 0)
    gd = ImageDraw.Draw(glow)
    for cx in (int(w * 0.15), int(w * 0.85)):  # floodlights
        gd.ellipse([cx - 260, 60, cx + 260, 580], fill=150)
    glow = glow.filter(ImageFilter.GaussianBlur(120))
    img = Image.composite(Image.new("RGB", (w, h), (255, 244, 214)), img, glow)
    return img


def _bg(img):
    """Background canvas a bit larger than the video so it can slowly pan."""
    big_w, big_h = int(W * 1.12), int(H * 1.12)
    if img is None:
        base = _design_bg(big_w, big_h)
    else:
        base = poster._cover(img, big_w, big_h)
        base = ImageEnhance.Brightness(base).enhance(0.82)  # keep the picture visible edge to edge
        base = ImageEnhance.Color(base).enhance(1.15)
    # darken bottom + top a little for readable text
    shade = Image.new("L", (1, big_h))
    for y in range(big_h):
        k = y / big_h
        # soft fade only - strong dark bands at top/bottom look like a "border" to Facebook's quality check
        shade.putpixel((0, y), int(70 * max(0, 1 - k / 0.14) + 80 * max(0, (k - 0.6) / 0.4)))
    return Image.composite(Image.new("RGB", base.size, (5, 8, 18)), base, shade.resize(base.size))


def _brand_layer(cfg, accent):
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    iw = poster._logo_icon(layer, 70, SAFE_TOP - 150, 60, accent)
    d = ImageDraw.Draw(layer)
    d.text((70 + iw + 14, SAFE_TOP - 120), cfg.get("brand_name", "CricketFeverZone"),
           font=poster._font("FiraSans-BlackItalic.ttf", 50), fill=(255, 255, 255), anchor="lm")
    return layer


def _beat_layer(label, big, small, accent, label_color):
    """One text card. label = small pill, big = main line, small = supporting line."""
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    maxw = W - 2 * 90
    hindi_big = bool(HINDI.search(big))
    fen = THEME.get("font_en", "FiraSans-BlackItalic.ttf")
    if not hindi_big and fen.startswith("Anton"):
        big = big.upper()
    bf, blines, bsize = poster._fit(d, big, "Poppins-Bold.ttf" if hindi_big else fen,
                                    maxw, 5, 104 if not hindi_big else 86, 54)
    blh = int(bsize * (1.4 if hindi_big else 1.12))
    sl, sf, slh = [], None, 0
    if small:
        hs = bool(HINDI.search(small))
        sf, sl, ssize = poster._fit(d, small, "Poppins-Medium.ttf" if hs else "FiraSans-SemiBold.ttf", maxw, 4, 50, 34)
        slh = int(ssize * (1.45 if hs else 1.25))
    lf = poster._font("FiraSans-BlackItalic.ttf", 42)
    total = (90 if label else 0) + blh * len(blines) + (30 + slh * len(sl) if sl else 0)
    room = max(0, SAFE_BOTTOM - SAFE_TOP - 60 - total)
    layout = THEME.get("layout", "center")
    y = SAFE_TOP + 60 + (room if layout == "bottom" else int(room * 0.12) if layout == "top" else room // 2)
    # soft dark panel behind the text
    pad = 46
    panel = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ImageDraw.Draw(panel).rounded_rectangle([50, y - pad, W - 50, y + total + pad], radius=40, fill=tuple(THEME.get("panel", (6, 10, 24))) + (170,))
    layer = Image.alpha_composite(layer, panel)
    d = ImageDraw.Draw(layer)
    if label:
        if HINDI.search(label):
            lf = poster._font("Poppins-Bold.ttf", 38)
        lw = d.textlength(label, font=lf)
        d.rounded_rectangle([90, y, 90 + lw + 50, y + 66], radius=14, fill=label_color)
        d.text((90 + 25, y + 33), label, font=lf, fill=(20, 20, 20) if sum(label_color) > 500 else (255, 255, 255),
               anchor="lm")
        y += 90
    for i, line in enumerate(blines):
        d.text((90, y), line, font=bf, fill=accent if i == 0 else (255, 255, 255))
        y += blh
    if sl:
        y += 30
        for line in sl:
            d.text((90, y), line, font=sf, fill=(225, 228, 235))
            y += slh
    return layer


def story_image(beat, bg_img, cfg):
    """9:16 picture for a Facebook Story: background + brand + the main beat."""
    accent = poster._hex(cfg.get("accent", "#FFC400"))
    base = _bg(bg_img)
    ox, oy = (base.width - W) // 2, (base.height - H) // 2
    canvas = base.crop((ox, oy, ox + W, oy + H)).convert("RGBA")
    canvas = Image.alpha_composite(canvas, _brand_layer(cfg, accent))
    canvas = Image.alpha_composite(canvas, _beat_layer(beat[0], beat[1], beat[2], accent, beat[3]))
    out = io.BytesIO()
    canvas.convert("RGB").save(out, "JPEG", quality=96, subsampling=0)
    return out.getvalue()


# ------------------------------------------------------------------ voice
def make_voice(text, path, lang):
    """Free neural voice (edge-tts). Returns duration in seconds, or 0 if unavailable."""
    try:
        import edge_tts
    except ImportError:
        return 0.0
    try:
        async def go():
            await edge_tts.Communicate(text, VOICES[lang], rate=THEME.get("rate", "+6%")).save(path)
        asyncio.run(go())
        out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "json", path],
                             capture_output=True, text=True, timeout=30)
        return float(json.loads(out.stdout)["format"]["duration"])
    except Exception:  # noqa: BLE001
        return 0.0


# ------------------------------------------------------------------ video
def ensure_ffmpeg(log=print):
    """GitHub's runner may not have ffmpeg: install it only when a reel is actually made (saves minutes)."""
    import shutil
    if shutil.which("ffmpeg") and shutil.which("ffprobe"):
        return
    log("   Installing ffmpeg for this reel…")
    subprocess.run("sudo apt-get update -qq && sudo apt-get install -y -qq --no-install-recommends ffmpeg",
                   shell=True, check=True, timeout=400, stdout=subprocess.DEVNULL)


def make_reel(beats, bg_img, voice_text, cfg, out_path, log=print):
    """beats: [(label, big, small, label_rgb), ...]. Writes an MP4 and returns its duration."""
    ensure_ffmpeg(log)
    accent = poster._hex(cfg.get("accent", "#FFC400"))
    tmp = tempfile.mkdtemp(prefix="reel")
    bg_path = os.path.join(tmp, "bg.jpg")
    _bg(bg_img).save(bg_path, quality=97, subsampling=0)
    brand_path = os.path.join(tmp, "brand.png")
    _brand_layer(cfg, accent).save(brand_path)
    beat_paths = []
    for i, b in enumerate(beats):
        p = os.path.join(tmp, f"b{i}.png")
        if b[0] == "__image__":  # a picture card (e.g. the scorecard poster)
            card = Image.open(io.BytesIO(b[1])).convert("RGB")
            card.thumbnail((W - 100, SAFE_BOTTOM - SAFE_TOP))
            layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
            x, y = (W - card.width) // 2, SAFE_TOP + (SAFE_BOTTOM - SAFE_TOP - card.height) // 2
            sh = Image.new("RGBA", (W, H), (0, 0, 0, 0))
            ImageDraw.Draw(sh).rounded_rectangle([x + 8, y + 14, x + card.width + 8, y + card.height + 14],
                                                 radius=24, fill=(0, 0, 0, 150))
            layer = Image.alpha_composite(layer, sh.filter(ImageFilter.GaussianBlur(16)))
            layer.paste(card, (x, y))
            layer.save(p)
        else:
            _beat_layer(b[0], b[1], b[2], accent, b[3]).save(p)
        beat_paths.append(p)

    lang = "hi" if HINDI.search(voice_text or "") else "en"
    voice_path = os.path.join(tmp, "voice.mp3")
    # Facebook: Reels under 15 s get the most views (and they must be over 10 s)
    max_s = float(cfg.get("reel_max_seconds", 14.5))
    tempo_max = 1.25
    vdur = make_voice(voice_text, voice_path, lang) if voice_text else 0.0
    sents = [x for x in re.split(r"(?<=[.!?।])\s+", voice_text or "") if x.strip()]
    while vdur and vdur > (max_s - 1.0) * tempo_max and len(sents) > 1:
        sents = sents[:-1]  # drop the last sentence until it fits
        vdur = make_voice(" ".join(sents), voice_path, lang)
    tempo = 1.0
    if vdur > max_s - 1.0:
        tempo = min(tempo_max, vdur / (max_s - 1.0))
        vdur = vdur / tempo
    if vdur:
        log(f"   Voiceover: {vdur:.1f}s ({VOICES[lang]}{f', {tempo:.2f}x' if tempo > 1 else ''})")
    dur = min(max_s, max(10.8, (vdur + 0.9) if vdur else 3.4 * len(beats)))

    # beat timings: proportional to text length, first beat a bit longer (hook)
    weights = [110 if b[0] == "__image__" else len(b[1]) + 0.6 * len(b[2] or "") + 25 for b in beats]
    weights[0] *= 1.15
    total_w = sum(weights)
    starts, t = [], 0.0
    for w in weights:
        starts.append(t)
        t += dur * w / total_w

    inputs = ["-loop", "1", "-t", f"{dur:.2f}", "-i", bg_path, "-loop", "1", "-t", f"{dur:.2f}", "-i", brand_path]
    for p in beat_paths:
        inputs += ["-loop", "1", "-t", f"{dur:.2f}", "-i", p]
    if vdur and tempo > 1:
        fast = os.path.join(tmp, "voice-fast.m4a")
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", voice_path, "-filter:a", f"atempo={tempo:.3f}",
                        fast], check=True, timeout=120)
        voice_path = fast
    if vdur:
        inputs += ["-i", voice_path]
    else:
        inputs += ["-f", "lavfi", "-t", f"{dur:.2f}", "-i", "anullsrc=r=44100:cl=stereo"]
    audio_idx = 2 + len(beat_paths)

    bw, bh = int(W * 1.12), int(H * 1.12)
    f = [f"[0:v]crop={W}:{H}:x='({bw}-{W})*(0.5+0.45*sin(t/{dur:.2f}*3.14))':y='({bh}-{H})*t/{dur:.2f}',"
         f"setsar=1,fps=30[bg]", f"[bg][1:v]overlay=0:0[v0]"]
    last = "v0"
    for i in range(len(beat_paths)):
        a = starts[i]
        b = starts[i + 1] if i + 1 < len(starts) else dur
        fade_in = f"fade=t=in:st={a:.2f}:d=0.35:alpha=1," if i else ""  # 1st card visible from frame 0 (cover)
        f.append(f"[{i + 2}:v]format=rgba,{fade_in}"
                 f"fade=t=out:st={max(a, b - 0.3):.2f}:d=0.3:alpha=1[o{i}]")
        f.append(f"[{last}][o{i}]overlay=0:0:enable='between(t,{a:.2f},{b:.2f})'[v{i + 1}]")
        last = f"v{i + 1}"
    f.append(f"[{last}]format=yuv420p[vout]")  # no bar on the frame edge (Facebook reads edge bars as a border)
    cmd = ["ffmpeg", "-y", "-loglevel", "error"] + inputs + [
        "-filter_complex", ";".join(f), "-map", "[vout]", "-map", f"{audio_idx}:a",
        "-c:v", "libx264", "-preset", "medium", "-crf", "18", "-profile:v", "high", "-level", "4.2",
        "-maxrate", "16M", "-bufsize", "32M", "-g", "60", "-r", "30",
        "-c:a", "aac", "-b:a", "128k", "-ar", "44100", "-t", f"{dur:.2f}", "-movflags", "+faststart", out_path]
    subprocess.run(cmd, check=True, timeout=600)
    # cover picture: a frame with the first card fully shown (Facebook otherwise may pick a dark frame)
    t_cover = min(1.0, (starts[1] if len(starts) > 1 else dur) * 0.5)
    try:
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-ss", f"{t_cover:.2f}", "-i", out_path,
                        "-frames:v", "1", "-q:v", "2", cover_path(out_path)], check=True, timeout=60)
    except Exception as e:  # noqa: BLE001
        log(f"   (cover frame failed: {e})")
    return dur


def cover_path(mp4_path):
    return os.path.splitext(mp4_path)[0] + "-cover.jpg"


def _multipart(url, fields, file_field, file_name, file_bytes, timeout=120):
    import uuid
    bnd = uuid.uuid4().hex
    body = b""
    for k, v in fields.items():
        body += f"--{bnd}\r\nContent-Disposition: form-data; name=\"{k}\"\r\n\r\n{v}\r\n".encode()
    body += (f"--{bnd}\r\nContent-Disposition: form-data; name=\"{file_field}\"; filename=\"{file_name}\"\r\n"
             f"Content-Type: image/jpeg\r\n\r\n").encode() + file_bytes + f"\r\n--{bnd}--\r\n".encode()
    req = urllib.request.Request(url, data=body, headers={"Content-Type": f"multipart/form-data; boundary={bnd}"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read())
        except ValueError:
            return e.code, {}


def set_cover(graph_url, token, vid, jpeg_path, log=print):
    """Custom thumbnail for the Reel (Graph API /{video-id}/thumbnails)."""
    if not jpeg_path or not os.path.exists(jpeg_path):
        return False
    st, res = _multipart(f"{graph_url}/{vid}/thumbnails", {"is_preferred": "true", "access_token": token},
                         "source", "cover.jpg", open(jpeg_path, "rb").read())
    ok = st == 200 and (res.get("success") or res.get("id"))
    log("   Reel cover picture set" if ok else f"   (reel cover not set yet: {res})")
    return bool(ok)


# ------------------------------------------------------------------ Facebook
def _post(url, data, timeout=120):
    body = urllib.parse.urlencode(data).encode()
    req = urllib.request.Request(url, data=body)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read())
        except ValueError:
            return e.code, {}


def _title(description):
    """Short title (the hook) - helps Facebook understand what the Reel is about."""
    first = re.sub(r"#\w+", "", description).strip().split("\n")[0]
    first = re.sub(r"^[^\w\u0900-\u097f]+", "", first).strip()
    return first[:90].rsplit(" ", 1)[0] if len(first) > 90 else first


def publish_reel(graph_url, version, page_id, token, mp4_path, description, log=print):
    """Reels Publishing API: start -> upload to rupload.facebook.com -> finish."""
    st, res = _post(f"{graph_url}/{page_id}/video_reels", {"upload_phase": "start", "access_token": token})
    if st != 200 or "video_id" not in res:
        raise RuntimeError(f"reel start failed: {res}")
    vid = res["video_id"]
    data = open(mp4_path, "rb").read()
    req = urllib.request.Request(f"https://rupload.facebook.com/video-upload/{version}/{vid}", data=data, headers={
        "Authorization": f"OAuth {token}", "offset": "0", "file_size": str(len(data)),
        "Content-Type": "application/octet-stream"})
    try:
        with urllib.request.urlopen(req, timeout=300) as r:
            up = json.loads(r.read())
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"reel upload failed: {e.read()[:300]!r}") from None
    if not up.get("success", True):
        raise RuntimeError(f"reel upload failed: {up}")
    covered = set_cover(graph_url, token, vid, cover_path(mp4_path), log)
    st, res = _post(f"{graph_url}/{page_id}/video_reels", {
        "upload_phase": "finish", "video_id": vid, "video_state": "PUBLISHED",
        "description": description, "title": _title(description), "access_token": token})
    if st != 200 or not res.get("success", False):
        raise RuntimeError(f"reel publish failed: {res}")
    if not covered:  # some videos accept the cover only after publishing
        import time
        for wait in (20, 40):
            time.sleep(wait)
            if set_cover(graph_url, token, vid, cover_path(mp4_path), log):
                break
    log(f"   Reel uploaded (video {vid}) — Facebook processes it for a few minutes")
    return vid


def publish_photo_story(graph_url, page_id, token, jpeg, upload_photo):
    """Stories API: upload an unpublished photo, then publish it as a Page story."""
    st, res = upload_photo(jpeg, published=False)
    pid = isinstance(res, dict) and res.get("id")
    if st != 200 or not pid:
        raise RuntimeError(f"story photo upload failed: {res}")
    st, res = _post(f"{graph_url}/{page_id}/photo_stories", {"photo_id": pid, "access_token": token})
    if st != 200 or not res.get("success", True):
        raise RuntimeError(f"story publish failed: {res}")
    return res.get("post_id") or pid


# ------------------------------------------------------------------ beat builders
HI_LABELS = {"BREAKING NEWS": "ब्रेकिंग न्यूज़", "RECORD ALERT": "रिकॉर्ड अलर्ट", "MATCH RESULT": "मैच रिजल्ट",
             "SQUAD UPDATE": "टीम अपडेट", "IPL UPDATE": "आईपीएल अपडेट", "BIG UPDATE": "बड़ी खबर",
             "RETIREMENT NEWS": "संन्यास की खबर", "INJURY UPDATE": "इंजरी अपडेट", "BIG CONTROVERSY": "बड़ा विवाद",
             "CAPTAINCY NEWS": "कप्तानी पर बड़ी खबर", "BIG STATEMENT": "बड़ा बयान"}
RED, GOLD, GREEN = (226, 29, 45), (255, 196, 0), (29, 185, 84)


def _banner():
    return poster._hex(THEME["banner"]) if THEME.get("banner") else RED


def _cta(hindi):
    return ("", "फॉलो करें CricketFeverZone", "क्रिकेट की हर बड़ी खबर सबसे पहले", GOLD) if hindi else \
           ("", "Follow CricketFeverZone", "for every big cricket update, first", GOLD)


def news_beats(story, label):
    import writer
    hindi = bool(HINDI.search(story["headline"] + story["summary"]))
    sents = writer.sentences(story["summary"])
    beats = [((HI_LABELS.get(label, label) if hindi else label), story.get("hook") or story["headline"], "", _banner())]
    if sents:
        beats.append(("", sents[0], " ".join(sents[1:3]), GOLD))
    beats.append((("यह क्यों अहम है" if hindi else "WHY IT MATTERS"), story["why"], "", GOLD))
    beats.append(_cta(hindi))
    voice = ". ".join([story.get("hook") or story["headline"], story["summary"], story["why"]])
    return beats, voice


def score_beats(m, event, card_jpeg=None):
    import scores
    color = {"RESULT": GREEN, "INNINGS BREAK": GOLD, "STUMPS": (61, 123, 255), "LIVE": RED}[event]
    beats = [(event, m.get("name", "").split(",")[0], ", ".join(m.get("name", "").split(",")[1:3]).strip(), color)]
    spoken = []
    for team, inns in list(scores.team_scores(m).items())[:2]:
        sc = scores.score_text(inns) or "Yet to bat"
        ov = scores.last_overs(inns)
        beats.append(("", f"{team}: {sc}", f"({ov})" if ov else "", GOLD))
        if inns:
            spoken.append(f"{team} {sc.replace('/', ' for ')}")
    status = scores.display_status(m, event)
    if card_jpeg:  # show the real scorecard instead of plain score lines
        beats = [beats[0], ("__image__", card_jpeg, "", GOLD)]
    if status:
        beats.append(("", status, m.get("venue", ""), GOLD))
    beats.append(_cta(False))
    return beats, ". ".join(spoken + ([status] if status else []))


def fact_beats(f):
    return [("DID YOU KNOW?", f["en"], "", GOLD), ("क्या आप जानते हैं?", f["hi"], "", GOLD), _cta(True)], f["hi"]
