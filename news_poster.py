#!/usr/bin/env python3
"""
FB News Auto-Poster
-------------------
Pulls the latest headlines from news RSS feeds and posts them to a Facebook Page
through the official Graph API. Remembers what it already posted, so nothing is
posted twice. Uses only the Python standard library (nothing to install).

Usage:
  python news_poster.py --check        # verify token, page and feeds (posts nothing)
  python news_poster.py --dry-run      # show what WOULD be posted
  python news_poster.py                # post for real
  python news_poster.py --get-token    # turn a short token into a never-expiring Page token

Secrets come from environment variables:
  FB_PAGE_ID       your Page ID
  FB_PAGE_TOKEN    your Page access token
  (only for --get-token)  FB_APP_ID, FB_APP_SECRET, FB_USER_TOKEN
"""

import argparse
import email.utils
import hashlib
import html
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(HERE, "config.json")
STATE_PATH = os.path.join(HERE, "posted.json")
UA = "Mozilla/5.0 (compatible; FBNewsPoster/1.0)"


# ---------------------------------------------------------------- helpers
def log(msg):
    print(f"[{datetime.now().strftime('%H:%M:%S')}] {msg}", flush=True)


def load_json(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return default


def save_json(path, data):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


def http(url, data=None, timeout=30):
    """GET (data=None) or POST form data. Returns (status, parsed JSON or text)."""
    body = urllib.parse.urlencode(data).encode() if data is not None else None
    req = urllib.request.Request(url, data=body, headers={"User-Agent": UA})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read()
            status = r.status
    except urllib.error.HTTPError as e:
        raw, status = e.read(), e.code
    text = raw.decode("utf-8", errors="replace")
    try:
        return status, json.loads(text)
    except ValueError:
        return status, text


def clean_text(s):
    if not s:
        return ""
    s = html.unescape(re.sub(r"<[^>]+>", " ", s))
    return re.sub(r"\s+", " ", s).strip()


def norm_title(t):
    t = re.sub(r"\s+-\s+[^-]{2,60}$", "", t)  # drop " - Source Name" (Google News style)
    return re.sub(r"[^\w]+", "", t.lower())


def item_key(title, link):
    return hashlib.sha1(norm_title(title).encode()).hexdigest()[:16]


def parse_date(s):
    if not s:
        return None
    try:
        d = email.utils.parsedate_to_datetime(s)
    except (TypeError, ValueError):
        try:
            d = datetime.fromisoformat(s.replace("Z", "+00:00"))
        except ValueError:
            return None
    if d.tzinfo is None:
        d = d.replace(tzinfo=timezone.utc)
    return d


# ---------------------------------------------------------------- feeds
def local(tag):
    return tag.rsplit("}", 1)[-1]


def fetch_feed(feed):
    url = feed["url"]
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=30) as r:
        raw = r.read()
    return parse_feed(raw, feed.get("name", url))


def parse_feed(raw, source_name):
    root = ET.fromstring(raw)
    items = []
    for el in root.iter():
        if local(el.tag) not in ("item", "entry"):
            continue
        d = {"source": source_name, "title": "", "link": "", "summary": "", "date": None, "image": ""}
        for ch in el:
            t = local(ch.tag)
            if t == "title":
                d["title"] = clean_text(ch.text)
            elif t == "link":
                d["link"] = (ch.text or "").strip() or ch.get("href", "")
            elif t in ("description", "summary") and not d["summary"]:
                d["summary"] = clean_text(ch.text)
                if not d["image"]:
                    m = re.search(r'<img[^>]+src="([^"]+)"', ch.text or "")
                    if m:
                        d["image"] = m.group(1)
            elif t in ("pubDate", "published", "updated") and not d["date"]:
                d["date"] = parse_date((ch.text or "").strip())
            elif t in ("content", "thumbnail") and ch.get("url") and not d["image"]:
                d["image"] = ch.get("url")
            elif t == "enclosure" and "image" in (ch.get("type") or "") and not d["image"]:
                d["image"] = ch.get("url", "")
            elif "image" in t.lower() and not d["image"]:
                # NDTV <StoryImage>, <fullimage>, ESPN <coverImages>, etc.
                txt = (ch.text or "").strip() or ch.get("url", "") or ch.get("href", "")
                if not txt.startswith("http"):
                    sub = next((c for c in ch.iter() if (c.text or "").strip().startswith("http")), None)
                    txt = sub.text.strip() if sub is not None else ""
                if txt.startswith("http"):
                    d["image"] = txt
        if d["title"] and d["link"]:
            m = re.search(r"\s+-\s+([^-]{2,60})$", d["title"])
            if "news.google." in d["link"] and m:
                d["source"] = m.group(1).strip()  # real publisher, e.g. "Aaj Tak"
            items.append(d)
    return items


def _has_word(text, w):
    """Whole-word match for English keywords ('bbl' must not hit 'bubble'); plain match for Hindi."""
    w = w.strip() if w.strip().isascii() else w
    if w.isascii():
        return re.search(r"(?<![a-z0-9])" + re.escape(w) + r"(?![a-z0-9])", text) is not None
    return w in text


def pick_items(cfg, state, items):
    now = datetime.now(timezone.utc)
    max_age = cfg.get("max_age_hours", 6) * 3600
    inc = [k.lower() for k in cfg.get("include_keywords", [])]
    exc = [k.lower() for k in cfg.get("exclude_keywords", [])]
    seen = set(state.get("keys", []))
    out, batch_keys = [], set()
    for it in items:
        k = item_key(it["title"], it["link"])
        if k in seen or k in batch_keys:
            continue
        if it["date"] and (now - it["date"]).total_seconds() > max_age:
            continue
        text = (it["title"] + " " + it["summary"]).lower()
        if inc and not any(w in text for w in inc):
            continue
        if any(_has_word(text, w) for w in exc):
            continue
        if cfg.get("skip_google_links") and "news.google." in it["link"]:
            continue  # their link preview on Facebook is blank
        it["key"] = k
        batch_keys.add(k)
        out.append(it)
    # newest first; optionally prefer real publisher links (they have article photos)
    out.sort(key=lambda x: x["date"] or datetime(1970, 1, 1, tzinfo=timezone.utc), reverse=True)
    if cfg.get("prefer_direct_sources"):
        out.sort(key=lambda x: "news.google." in x["link"])
    if cfg.get("viral_first", True):
        import seo
        out.sort(key=lambda x: -seo.viral_score(x["title"] + " " + x["summary"]))  # stable: keeps newest first within a score
    return out[: cfg.get("max_posts_per_run", 2)]


def bold(text):
    """Unicode bold for English letters/digits (Facebook has no font size; this makes headlines stand out).
    Hindi letters have no bold version, so they stay as they are."""
    out = []
    for ch in text:
        o = ord(ch)
        if 65 <= o <= 90:
            out.append(chr(0x1D5D4 + o - 65))
        elif 97 <= o <= 122:
            out.append(chr(0x1D5EE + o - 97))
        elif 48 <= o <= 57:
            out.append(chr(0x1D7EC + o - 48))
        else:
            out.append(ch)
    return "".join(out)


ALL_ITEMS = []  # every feed item of this run (other sites' reports of the same story add facts)


def related_facts(it, limit=4):
    """Titles + summaries of other feed items about the same story (more details, e.g. record numbers)."""
    import seo
    words = topic_words(it["title"])
    stars = set(seo._find(it["title"], seo.STARS))
    out = []
    for o in ALL_ITEMS:
        if o is it or o.get("link") == it.get("link"):
            continue
        ow = topic_words(o["title"])
        common = stars & set(seo._find(o["title"], seo.STARS))
        if len(words & ow) >= 3 or (common and len(words & ow) >= 1) or len(common) >= 2:
            out.append(clean_text(f"{o['title']}. {o.get('summary', '')}")[:400])
        if len(out) >= limit:
            break
    return out


def article_text(link, max_chars=1800):
    """First paragraphs of the article itself (used for record stories, which need the exact numbers)."""
    if "news.google." in link:
        return ""
    req = urllib.request.Request(link, headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                                 "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124 Safari/537.36"})
    with urllib.request.urlopen(req, timeout=20) as r:
        page = r.read(900_000).decode("utf-8", errors="ignore")
    paras = [clean_text(re.sub(r"<[^>]+>", " ", p)) for p in re.findall(r"<p[^>]*>(.*?)</p>", page, re.S | re.I)]
    text = " ".join(p for p in paras if len(p) > 60)
    return text[:max_chars]


def article_description(link):
    """The news site's own short description of the story (meta / og:description)."""
    if "news.google." in link:
        return ""
    req = urllib.request.Request(link, headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                                 "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124 Safari/537.36"})
    with urllib.request.urlopen(req, timeout=20) as r:
        page = r.read(600_000).decode("utf-8", errors="ignore")
    best = ""
    for pat in (r'<meta[^>]+(?:property|name)=["\'](?:og:description|description|twitter:description)["\'][^>]+content=["\']([^"\']+)',
                r'<meta[^>]+content=["\']([^"\']+)["\'][^>]+(?:property|name)=["\'](?:og:description|description)["\']'):
        for m in re.finditer(pat, page, re.I):
            d = clean_text(m.group(1))
            if len(d) > len(best):
                best = d
    return best


# Viral label = the short punchy tag on top of every post, poster and Reel (matches the story's content)
LABELS = [  # (words in headline/summary, emoji, English label, Hindi label) - first match wins
    (("retire", "retirement", "संन्यास"), "👋", "RETIREMENT NEWS", "संन्यास की खबर"),
    (("ruled out", "injur", "चोट", "fitness", "फिटनेस"), "🚑", "INJURY UPDATE", "इंजरी अपडेट"),
    (("banned", "suspend", "fined", "controvers", "विवाद", "slams", "hits out", "lashes out", "blasts", "फटकार"),
     "💥", "BIG CONTROVERSY", "बड़ा विवाद"),
    (("record", "रिकॉर्ड", "century", "शतक", "hat-trick", "हैट्रिक", "fastest", "sixes", "छक्के", "milestone"),
     "🔥", "RECORD ALERT", "रिकॉर्ड अलर्ट"),
    (("beat", "won ", "win ", "हराया", "जीत", "thrash", "clinch", "victory", "defeat", " title", "खिताब",
      "trophy", "champion"), "🏆", "MATCH RESULT", "मैच रिजल्ट"),
    (("captain", "captaincy", "कप्तान", "कप्तानी", "skipper"), "👑", "CAPTAINCY NEWS", "कप्तानी पर बड़ी खबर"),
    (("squad", "announce", "टीम का ऐलान", "named", "selected", "dropped", "recall", "चयन"), "📋", "SQUAD UPDATE",
     "टीम अपडेट"),
    (("ipl", "auction", "नीलामी", "retain", "wpl"), "🏏", "IPL UPDATE", "आईपीएल अपडेट"),
    (("says", "said", "reveals", "opens up", "statement", "बयान", "खुलासा", "कहा", "बोले", "advice", "praises"),
     "🎙️", "BIG STATEMENT", "बड़ा बयान"),
    (("breaking",), "🚨", "BREAKING NEWS", "ब्रेकिंग न्यूज़"),
]
VIRAL_DEFAULT = ("⚡", "BIG UPDATE", "बड़ी खबर")


CAPTION_FORMATS = [
    # 0: classic
    "{emoji} {label}\n{hook}\n\n{headline_b}\n\n{summary}\n\n📌 {why}\n\n🗞️ Source: {source}  |  📅 {date}{credit}\n\n{hashtags}",
    # 1: bullet points
    "{emoji} {label}\n{hook}\n━━━━━━━━━━━━━━━\n{bullets}\n\n💡 {why_label}: {why}\n\n📰 {source} {credit}\n\n{hashtags}",
    # 2: short story
    "{emoji} {label}\n{hook}\n\n{summary}\n\n👉 {why}\n\n({credit_word}: {source}){credit}\n\n{hashtags}",
]


def label_for(text_list, hindi=False):
    """(emoji, label) for the story; English label for reels/posters is label_for(...)[1] with hindi=False."""
    for text in text_list:
        low = (text or "").lower()
        hit = next((row for row in LABELS if any(k in low for k in row[0])), None)
        if hit:
            return hit[1], (hit[3] if hindi else hit[2])
    return VIRAL_DEFAULT[0], (VIRAL_DEFAULT[2] if hindi else VIRAL_DEFAULT[1])


def build_message(cfg, it):
    """Own-words caption. Returns the caption, or None if no safe write-up could be made."""
    import seo
    import writer
    title = re.sub(r"\s+-\s+[^-]{2,60}$", "", it["title"]).strip()
    title = re.sub(r"\s+-\s+[a-z0-9 ,'-]{20,}$", "", title)
    summary = it["summary"] if not norm_title(it["summary"]).startswith(norm_title(title)[:30]) else ""
    desc = ""
    if cfg.get("fetch_article_description", True):
        try:
            desc = it.get("_desc") if "_desc" in it else article_description(it["link"])
            it["_desc"] = desc
        except Exception as e:  # noqa: BLE001
            log(f"   (no article description: {e})")
    try:
        import poster
        cf = poster._cf_run
    except Exception:  # noqa: BLE001
        log("   (no AI writer available)")
        return None
    if writer.is_record_story(title, summary):
        extra = related_facts(it)
        try:
            body = article_text(it["link"])
        except Exception:  # noqa: BLE001
            body = ""
        desc = "\n".join(x for x in [desc, body] + extra if x)
        log(f"   Record story: using {len(extra)} other reports{' + article text' if body else ''} for exact details")
    story = writer.write_story(title, summary, desc, it["source"], cf, log=log)
    if not story:
        log("   Skipped: could not write this story safely in own words.")
        return None
    it["_story"] = story
    it["_headline"] = story["headline"]
    hindi = bool(re.search(r"[\u0900-\u097F]", story["headline"]))
    emoji, label = label_for([title, summary], hindi)
    it["_label"] = label  # same viral label on the poster
    fmt_i = int(it.get("key", "0")[:4] or "0", 16) % len(CAPTION_FORMATS)
    it["_format"] = fmt_i
    ist = datetime.now(timezone.utc).astimezone(timezone(timedelta(hours=5, minutes=30)))
    credit = f"\n📷 {it['_photo_credit_full']}" if it.get("_photo_credit_full") else ""
    msg = CAPTION_FORMATS[fmt_i].format(
        emoji=emoji, label=label if hindi else bold(label), headline=story["headline"],
        headline_b=story["headline"] if hindi else bold(story["headline"]),
        summary=story["summary"], why=story["why"],
        why_label="यह क्यों अहम है" if hindi else "Why it matters",
        bullets="\n".join("🔹 " + x for x in writer.sentences(story["summary"])),
        source=it["source"], link=it["link"], date=f"{ist:%d %b %Y}", credit=credit,
        credit_word="स्रोत" if hindi else "Credit", hook=story.get("hook") or story["headline"],
        hashtags=" ".join(seo.hashtags(" ".join([title, summary, desc, story["headline"], story["summary"]]),
                                       extra=seo.valid_ai_tags(story.get("tags"), title + " " + summary + " " + desc),
                                       hindi=hindi)),
    )
    if story.get("question") and cfg.get("fan_question", True):
        head, sep, tags = msg.rpartition("\n\n")
        if "#" in tags:
            msg = f"{head}\n\n💬 {story['question']}\n\n{tags}"
        else:
            msg = f"{msg}\n\n💬 {story['question']}"
    return re.sub(r"\n{3,}", "\n\n", msg).strip()


# ---------------------------------------------------------------- facebook
def graph(cfg):
    return f"https://graph.facebook.com/{cfg.get('graph_version', 'v26.0')}"


def upload_photo(cfg, page_id, token, jpeg_bytes, caption, published=True):
    boundary = "----fbposter" + hashlib.sha1(jpeg_bytes[:4096]).hexdigest()
    parts = []
    fields = [("caption", caption), ("access_token", token)] + ([] if published else [("published", "false")])
    for k, v in fields:
        parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode())
    parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="source"; filename="poster.jpg"\r\n'
                 f'Content-Type: image/jpeg\r\n\r\n'.encode() + jpeg_bytes + b"\r\n")
    parts.append(f"--{boundary}--\r\n".encode())
    req = urllib.request.Request(f"{graph(cfg)}/{page_id}/photos", data=b"".join(parts), headers={
        "User-Agent": UA, "Content-Type": f"multipart/form-data; boundary={boundary}"})
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            status, raw = r.status, r.read()
    except urllib.error.HTTPError as e:
        status, raw = e.code, e.read()
    try:
        return status, json.loads(raw)
    except ValueError:
        return status, raw.decode("utf-8", "replace")


def make_poster_for(cfg, it, save_name=None):
    """Returns JPEG bytes of the poster, or None if posters are unavailable."""
    try:
        import poster  # needs Pillow
    except ImportError as e:
        log(f"   Poster disabled (Pillow missing: {e}) — using link post.")
        return None
    pcfg = dict(cfg.get("poster", {}))
    styles = pcfg.get("styles") or [pcfg.get("style", "clean")]
    pcfg["style"] = styles[(it.get("_format", 0) + len(it.get("key", ""))) % len(styles)]
    bg, kind = poster.get_background(it, pcfg, log=log)
    story = it.get("_story") or {}
    shown = dict(it, title=it.get("_headline") or it["title"], summary=story.get("summary", ""))
    jpeg = poster.make_poster(shown, pcfg, bg, ai_bg=(kind == "ai"))
    log(f"   Poster made (background: {kind})")
    if save_name:
        os.makedirs(os.path.join(HERE, "posters"), exist_ok=True)
        with open(os.path.join(HERE, "posters", save_name), "wb") as f:
            f.write(jpeg)
    return jpeg


def page_comment(cfg, token, state, post_id, text, dry=False):
    """The Page comments on one of its own posts (updates keep the old post alive in feeds)."""
    ccfg = cfg.get("update_comments", {})
    if not ccfg.get("enabled", True) or not post_id:
        return False
    today = _ist().strftime("%Y-%m-%d")
    cnt = state.setdefault("comments_day", {})
    if cnt.get("d") != today:
        cnt.clear(); cnt.update({"d": today, "n": 0})
    if cnt["n"] >= ccfg.get("max_per_day", 20):
        return False
    if dry:
        log(f"[DRY RUN] would comment on {post_id}:\n{text}")
        return True
    st, res = http(f"{graph(cfg)}/{post_id}/comments", {"message": text, "access_token": token})
    if st == 200:
        cnt["n"] += 1
        log(f"   💬 Update comment added on earlier post {post_id}")
        return True
    log(f"   (update comment failed: {res})")
    return False


_STOP = set("""the and for with from that this after before over into about their they have has will what when
were been more than says said news live today latest watch video photos check here full list india indian cricket
team match series test odi t20i t20 first second third final against vs report update after while amid""".split())


def topic_words(title):
    t = re.sub(r"\s+-\s+[^-]{2,60}$", "", title or "").lower()
    return {w for w in re.findall(r"[a-z]{4,}|[\u0900-\u097f]{3,}", t) if w not in _STOP}


def _ai_same_story(it, recent, log=print):
    """Ask the AI whether the new headline reports the same news as one already posted (any language)."""
    import poster
    if not recent or not os.environ.get("CF_API_TOKEN"):
        return None
    clean = [re.sub(r"\s+-\s+[^-]{2,60}$", "", e["title"])[:140] for e in recent]
    lines = "\n".join(f"{i + 1}. {t}" for i, t in enumerate(clean))
    sys_msg = ("You check a cricket news Facebook page for repeated stories. Headlines can be in English or Hindi. "
               "Answer with the NUMBER of the already-posted headline that reports the SAME news event as the new "
               "headline (same announcement, same quote/interview, same record, same match result, same squad or "
               "captaincy decision, same injury) - even if worded differently or in another language. "
               "Same player but a DIFFERENT event is NOT the same. Answer 0 if none. Reply with the number only.")
    user = f"Already posted:\n{lines}\n\nNew headline: {it['title'][:200]}\n{(it.get('summary') or '')[:200]}"
    try:
        res = poster._cf_run("@cf/meta/llama-3.3-70b-instruct-fp8-fast", {
            "messages": [{"role": "system", "content": sys_msg}, {"role": "user", "content": user}],
            "max_tokens": 5, "temperature": 0})
        m = re.search(r"\d+", str(res.get("response", "")))
        n = int(m.group(0)) if m else 0
        return recent[n - 1] if 1 <= n <= len(recent) else None
    except Exception as e:  # noqa: BLE001
        log(f"   (same-story AI check skipped: {str(e)[:80]})")
        return None


def same_story(cfg, state, it):
    """An earlier post (last N hours) about the same story, or None."""
    import seo
    hours = cfg.get("same_story_hours", 8)
    now = datetime.now(timezone.utc)
    words = topic_words(it["title"])
    stars = set(seo._find(it["title"], seo.STARS))
    hi = bool(re.search(r"[\u0900-\u097f]", it["title"]))
    for e in reversed(state.get("log", [])):
        try:
            age = (now - datetime.fromisoformat(e["t"])).total_seconds() / 3600
        except (KeyError, ValueError):
            continue
        if age > hours:
            break
        if e.get("score") or e.get("filler") or not e.get("post_id"):
            continue
        w2 = topic_words(e.get("title", ""))
        shared = words & w2
        if len(shared) >= 3 or (words and w2 and len(shared) / len(words | w2) >= 0.4):
            return e
        common = stars & set(seo._find(e.get("title", ""), seo.STARS))
        hi2 = bool(re.search(r"[\u0900-\u097f]", e.get("title", "")))
        if len(common) >= 2 and (shared or hi != hi2):
            return e
    # the words don't match (other language / new wording): let the AI judge against the last day's news posts
    day = [e for e in state.get("log", []) if not e.get("score") and not e.get("filler") and e.get("post_id")
           and (now - datetime.fromisoformat(e["t"])).total_seconds() < cfg.get("same_story_ai_hours", 30) * 3600]
    return _ai_same_story(it, day[-30:])


def post_to_facebook(cfg, page_id, token, it, message, jpeg=None):
    if jpeg:
        # No links in the post itself: Facebook limits link posts and shows them to very few people.
        # The source link goes in the first comment (needs pages_manage_engagement), else it is left out.
        status, res = upload_photo(cfg, page_id, token, jpeg, message)
        pid = isinstance(res, dict) and (res.get("post_id") or res.get("id"))
        if status == 200 and pid and it.get("link") and cfg.get("link_placement", "comment") == "comment":
            st2, _ = http(f"{graph(cfg)}/{pid}/comments",
                          {"message": f"📰 {it['source']}: {it['link']}", "access_token": token})
            log("   Source link added as first comment" if st2 == 200 else
                "   (source link not added: token needs pages_manage_engagement)")
    else:  # no poster: plain text post, still without a link
        url, data = f"{graph(cfg)}/{page_id}/feed", {"message": message, "access_token": token}
    if not jpeg:
        status, res = http(url, data)
    if status == 200 and isinstance(res, dict) and ("id" in res or "post_id" in res):
        return res.get("post_id") or res.get("id")
    err = res.get("error", {}) if isinstance(res, dict) else {}
    raise RuntimeError(f"Facebook error {err.get('code', status)}: {err.get('message', res)}")


def check(cfg, page_id, token):
    ok = True
    log("Checking Facebook token & Page…")
    if not page_id or not token:
        log("  ❌ FB_PAGE_ID or FB_PAGE_TOKEN is not set.")
        ok = False
    else:
        st, res = http(f"{graph(cfg)}/me?fields=id,name&access_token={urllib.parse.quote(token)}")
        if st != 200:
            log(f"  ❌ Token rejected: {res.get('error', {}).get('message', res) if isinstance(res, dict) else res}")
            ok = False
        elif res.get("id") != str(page_id):
            log(f"  ❌ This token belongs to '{res.get('name')}' (id {res.get('id')}), not Page {page_id}.")
            log("     Put the token listed under THIS Page in me/accounts into FB_PAGE_TOKEN "
                "(each Page has its own token; a user token also shows up here).")
            ok = False
        else:
            log(f"  ✅ Token works for Page: {res.get('name')} ({page_id})")
            st, res = http(f"{graph(cfg)}/debug_token?input_token={urllib.parse.quote(token)}"
                           f"&access_token={urllib.parse.quote(token)}")
            data = res.get("data", {}) if isinstance(res, dict) else {}
            scopes = data.get("scopes", [])
            if scopes:
                for extra in ("pages_read_user_content", "pages_manage_engagement"):
                    if extra not in scopes:
                        log(f"  ⚠️  For auto-replies also add permission: {extra}")
                need = ["pages_manage_posts", "pages_read_engagement"]
                missing = [p for p in need if p not in scopes]
                log(f"  {'✅' if not missing else '❌'} Permissions: {', '.join(scopes)}")
                if missing:
                    log(f"     Missing: {', '.join(missing)}")
                    ok = False
            exp = data.get("expires_at")
            if exp == 0:
                log("  ✅ Token never expires")
            elif exp:
                log(f"  ⚠️  Token expires {datetime.fromtimestamp(exp)} — run --get-token for a permanent one")
    log("Checking free AI images (Cloudflare)…")
    acc, tok = os.environ.get("CF_ACCOUNT_ID", "").strip(), os.environ.get("CF_API_TOKEN", "").strip()
    if tok:
        log(f"  Token: {len(tok)} characters, starts '{tok[:4]}…', fingerprint {hashlib.sha256(tok.encode()).hexdigest()[:10]} ; Account ID: {len(acc)} characters, starts '{acc[:4]}…'")
        if tok.startswith(("gh", "github_pat")):
            log("  ❌ CF_API_TOKEN looks like a GitHub token, not a Cloudflare one")
        for name, url in (("user token", "https://api.cloudflare.com/client/v4/user/tokens/verify"),
                          ("account token", f"https://api.cloudflare.com/client/v4/accounts/{acc}/tokens/verify"),
                          ("account access", f"https://api.cloudflare.com/client/v4/accounts/{acc}/ai/models/search?per_page=1")):
            try:
                req = urllib.request.Request(url, headers={"Authorization": f"Bearer {tok}"})
                with urllib.request.urlopen(req, timeout=20) as r:
                    res = json.loads(r.read())
                log(f"  {name}: OK {res.get('result', {}).get('status', '') if isinstance(res.get('result'), dict) else ''}")
            except urllib.error.HTTPError as e:
                log(f"  {name}: HTTP {e.code} {e.read()[:160]!r}")
            except Exception as e:  # noqa: BLE001
                log(f"  {name}: {e}")
    if os.environ.get("CF_ACCOUNT_ID") and os.environ.get("CF_API_TOKEN"):
        try:
            import poster
            scene = poster.news_scene_prompt("India beat Australia by 6 wickets in Perth")
            log(f"  ✅ Cloudflare AI works. Sample scene: {scene[:90]}…")
        except Exception as e:  # noqa: BLE001
            log(f"  ❌ Cloudflare AI: {e}")
            ok = False
    else:
        log("  ⚠️  CF_ACCOUNT_ID / CF_API_TOKEN secrets not set — AI images may fail (see SETUP.md)")
    log("Checking news feeds…")
    for f in cfg["feeds"]:
        try:
            items = fetch_feed(f)
            log(f"  ✅ {f['name']}: {len(items)} items  e.g. “{items[0]['title'][:70]}”" if items
                else f"  ⚠️  {f['name']}: reachable but 0 items")
        except Exception as e:  # noqa: BLE001
            log(f"  ❌ {f['name']}: {e}")
    log("Checking live scores (CricketData.org)…")
    if os.environ.get("CRICKETDATA_API_KEY"):
        try:
            import scores
            ms = scores.fetch_matches(log=log)
            scfg = cfg.get("scores", {})
            for mm in (ms or []):
                tag = "followed" if scores.interesting(mm, scfg) else "ignored"
                log(f"  • [{tag}] {mm.get('name', '')[:60]} | {mm.get('status', '')[:50]}")
            ev = scores.find_event(ms or [], {}, scfg)
            log(f"  ✅ Next scorecard would be: {ev[1]} – {ev[0].get('name')}" if ev else "  ✅ Works (no scorecard event right now)")
        except Exception as e:  # noqa: BLE001
            log(f"  ❌ Live scores: {e}")
            ok = False
    else:
        log("  ⚠️  CRICKETDATA_API_KEY secret not set — live scorecards are off")
    if os.environ.get("CF_ACCOUNT_ID") and os.environ.get("CF_API_TOKEN"):
        log("Sample own-words write-ups (not posted):")
        sample = []
        for f in cfg["feeds"]:
            try:
                sample += fetch_feed(f)[:1]
            except Exception:  # noqa: BLE001
                pass
        for it in sample[:3]:
            it["key"] = item_key(it["title"], it["link"])
            msg = build_message(cfg, it)
            log(f"--- from: {it['title'][:80]}\n{msg}\n---" if msg else f"--- skipped: {it['title'][:80]}")
    log("All good — ready to post." if ok else "Fix the ❌ items above, then run --check again.")
    return ok


def get_permanent_token(cfg):
    app_id, secret, short = (os.environ.get(k) for k in ("FB_APP_ID", "FB_APP_SECRET", "FB_USER_TOKEN"))
    if not all([app_id, secret, short]):
        sys.exit("Set FB_APP_ID, FB_APP_SECRET and FB_USER_TOKEN (from Graph API Explorer) first.")
    st, res = http(f"{graph(cfg)}/oauth/access_token?" + urllib.parse.urlencode({
        "grant_type": "fb_exchange_token", "client_id": app_id,
        "client_secret": secret, "fb_exchange_token": short}))
    if st != 200:
        sys.exit(f"Could not extend token: {res}")
    long_user = res["access_token"]
    st, res = http(f"{graph(cfg)}/me/accounts?fields=id,name,access_token&access_token={long_user}")
    if st != 200 or not res.get("data"):
        sys.exit(f"No Pages found for this user (did you tick pages_show_list?): {res}")
    print("\nYour Pages and their NEVER-EXPIRING Page tokens:\n")
    for p in res["data"]:
        print(f"Page:  {p['name']}\nFB_PAGE_ID    = {p['id']}\nFB_PAGE_TOKEN = {p['access_token']}\n")
    print("Copy the ID and token of your news Page into GitHub Secrets. Keep the token private.")


# ---------------------------------------------------------------- main
def _ist(dt=None):
    return (dt or datetime.now(timezone.utc)) + timedelta(hours=5, minutes=30)


def post_filler(cfg, page_id, token, state, dry, force=False):
    """No fresh news: post a fan question or a 'Did you know?' record to keep the Page active."""
    ecfg = cfg.get("engagement", {})
    if not ecfg.get("enabled", True):
        return False
    import engagement
    now = datetime.now(timezone.utc)
    h0, h1 = ecfg.get("hours_ist", [8, 22])
    if not (h0 <= _ist(now).hour < h1):
        return False
    last = max((datetime.fromisoformat(e["t"]) for e in state.get("log", [])), default=None)
    gap = ecfg.get("after_minutes_without_post", 90)
    if not force and last and (now - last).total_seconds() < gap * 60:
        return False
    today = _ist(now).strftime("%Y-%m-%d")
    n_today = sum(1 for e in state.get("log", []) if e.get("filler")
                  and _ist(datetime.fromisoformat(e["t"])).strftime("%Y-%m-%d") == today)
    if n_today >= ecfg.get("max_per_day", 6):
        return False
    f = engagement.pick_filler(state)
    caption = engagement.filler_caption(f, cfg)
    item = {"title": f["en"], "summary": "", "link": "", "source": "CricketFeverZone Fan Corner",
            "key": f["id"], "_label": f["label"]}
    jpeg = None
    if cfg.get("post_style") == "poster":
        try:
            fcfg = dict(cfg)
            fcfg["poster"] = dict(cfg.get("poster", {}), image_source="ai_only")
            jpeg = make_poster_for(fcfg, item, save_name=f"{datetime.now():%Y%m%d-%H%M}-{f['id']}.jpg")
        except Exception as e:  # noqa: BLE001
            log(f"   Poster failed ({e}) — text post instead.")
    if dry:
        log(f"[DRY RUN] would post engagement ({f['id']}):\n---\n{caption}\n---")
        return True
    if jpeg:
        st, res = upload_photo(cfg, page_id, token, jpeg, caption)
    else:
        st, res = http(f"{graph(cfg)}/{page_id}/feed", {"message": caption, "access_token": token})
    pid = isinstance(res, dict) and (res.get("post_id") or res.get("id"))
    if st == 200 and pid:
        log(f"✅ Engagement post ({f['label']}): {f['en'][:70]}")
        if f["label"] == "DID YOU KNOW?" and not _count_today(state, "reels") and _ist().hour >= 17:
            import reels
            fb, fv = reels.fact_beats(f)
            maybe_reel(cfg, page_id, token, state, dry, fb, fv, None, caption, why="evening fact reel")
        state.setdefault("filler_used", []).append(f["id"])
        state["filler_used"] = state["filler_used"][-60:]
        state["log"].append({"t": now.isoformat(timespec="seconds"), "title": f["en"],
                             "post_id": pid, "filler": True})
        return True
    log(f"❌ Engagement post failed: {res}")
    return False


def auto_reply(cfg, page_id, token, state, dry):
    """Reply to new comments on recent posts (needs pages_read_user_content + pages_manage_engagement)."""
    rcfg = cfg.get("auto_reply", {})
    if not rcfg.get("enabled", True) or not token:
        return
    import engagement
    try:
        import poster
        cf = poster._cf_run
    except Exception:  # noqa: BLE001
        cf = None
    replied = set(state.setdefault("replied", []))
    now = datetime.now(timezone.utc)
    hours = rcfg.get("hours", 48)
    posts = [e for e in state.get("log", [])[-rcfg.get("posts_to_watch", 25):]
             if e.get("post_id") and (now - datetime.fromisoformat(e["t"])).total_seconds() < hours * 3600]
    budget, done = rcfg.get("max_per_run", 15), 0
    for e in reversed(posts):
        if done >= budget:
            break
        st, res = http(f"{graph(cfg)}/{e['post_id']}/comments?" + urllib.parse.urlencode({
            "fields": "id,message,from,created_time", "limit": 50, "access_token": token}))
        if st != 200:
            err = res.get("error", {}) if isinstance(res, dict) else {}
            log(f"   Auto-reply: can't read comments ({err.get('code')}: {str(err.get('message'))[:90]}). "
                "Add pages_read_user_content + pages_manage_engagement to the token.")
            return
        for c in res.get("data", []):
            if done >= budget:
                break
            if c["id"] in replied or (c.get("from") or {}).get("id") == str(page_id):
                continue
            if not engagement.should_reply(c):
                replied.add(c["id"])
                continue
            reply = engagement.write_reply(c.get("message", ""), e.get("title", ""), cf)
            if dry:
                log(f"   [DRY RUN] reply to “{c.get('message', '')[:50]}” → {reply}")
                done += 1
                continue
            st2, r2 = http(f"{graph(cfg)}/{c['id']}/comments", {"message": reply, "access_token": token})
            if st2 == 200:
                done += 1
                replied.add(c["id"])
                log(f"   💬 Replied to “{c.get('message', '')[:40]}”: {reply[:60]}")
                time.sleep(3)
            else:
                err = r2.get("error", {}) if isinstance(r2, dict) else {}
                log(f"   Auto-reply failed ({err.get('code')}: {str(err.get('message'))[:90]})")
                return
    if done:
        log(f"Auto-replied to {done} comment(s)")
    state["replied"] = list(replied)[-3000:]


def _count_today(state, key):
    today = _ist().strftime("%Y-%m-%d")
    return [e for e in state.get(key, []) if _ist(datetime.fromisoformat(e["t"])).strftime("%Y-%m-%d") == today]


def reel_caption(text, cfg, limit=200, min_tags=6):
    """Facebook's Reel tips: caption of 100-200 characters and MORE than 5 hashtags.
    So: the hook line (cut at a word if needed) + 6 hashtags (story tags first, then short reel tags)."""
    tags = list(dict.fromkeys(re.findall(r"#\w+", text)))
    extra = sorted(cfg.get("reels", {}).get("extra_tags", ["#CricketReels", "#Reels"]) + ["#Cricket"], key=len)
    for t in extra:
        if len(tags) >= min_tags + 1:
            break
        if t.lower() not in {x.lower() for x in tags}:
            tags.append(t)
    body = re.sub(r"#\w+", "", text)
    lines = [ln.strip() for ln in body.split("\n") if ln.strip() and not ln.strip().startswith("👉 Follow")]
    hook = lines[0] if lines else ""
    question = next((ln for ln in lines if ln.startswith("💬")), "")
    story_tags = [t for t in tags if t not in extra]
    tags = (story_tags[:3] + [t for t in tags if t not in story_tags[:3]])[:min_tags + 1]

    def build(h, q, tg):
        return "\n\n".join(x for x in (h, q) if x) + "\n\n" + " ".join(tg)

    out = build(hook, question, tags)
    if len(out) > limit:
        out = build(hook, "", tags)
    while len(out) > limit and len(tags) > min_tags:
        tags.pop()
        out = build(hook, "", tags)
    if len(out) > limit:  # shorten the hook at a word boundary
        room = limit - len(" ".join(tags)) - 3
        h = hook[:room].rsplit(" ", 1)[0].rstrip(",;:-") + "…"
        out = build(h, "", tags)
    return out


def maybe_reel(cfg, page_id, token, state, dry, beats, voice, bg, description, why=""):
    """Make + publish a Reel if today's Reel budget allows. Never breaks the normal post."""
    description = reel_caption(description, cfg)
    rcfg = cfg.get("reels", {})
    if not rcfg.get("enabled", True):
        return False
    now = datetime.now(timezone.utc)
    h0, h1 = rcfg.get("hours_ist", [9, 23])
    done = _count_today(state, "reels")
    last = max((datetime.fromisoformat(e["t"]) for e in state.get("reels", [])), default=None)
    if not (h0 <= _ist(now).hour < h1) or len(done) >= rcfg.get("max_per_day", 3) or \
            (last and (now - last).total_seconds() < rcfg.get("min_gap_minutes", 150) * 60):
        return False
    try:
        import reels
        path = os.path.join(HERE, "posters", f"reel-{now:%Y%m%d-%H%M}.mp4")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        dur = reels.make_reel(beats, bg, voice if rcfg.get("voiceover", True) else "", cfg.get("poster", {}), path, log=log)
        log(f"🎬 Reel made ({dur:.0f}s) — {why}")
        if dry:
            log(f"[DRY RUN] would publish reel:\n---\n{description}\n---")
            return True
        vid = reels.publish_reel(graph(cfg), cfg.get("graph_version", "v26.0"), page_id, token, path, description, log=log)
        state.setdefault("reels", []).append({"t": now.isoformat(timespec="seconds"), "video_id": vid, "why": why})
        state["reels"] = state["reels"][-60:]
        log("✅ Reel published")
        return True
    except Exception as e:  # noqa: BLE001
        log(f"   (reel skipped: {str(e)[:200]})")
        return False


def extras_for_news(cfg, page_id, token, state, dry, it, msg):
    """Top stories also become a Reel and/or a Story (budgets in config)."""
    import seo
    story = it.get("_story")
    if not story:
        return
    v = seo.viral_score(it["title"] + " " + it.get("summary", ""))
    label = label_for([it["title"], it.get("summary", "")])[1]
    import reels
    beats, voice = reels.news_beats(story, label)
    tags = msg.rsplit("\n\n", 1)[-1] if "#" in msg.rsplit("\n\n", 1)[-1] else ""
    q = f"\n\n💬 {story['question']}" if story.get("question") else ""
    desc = (f"{story.get('hook') or story['headline']}\n\n{story['summary']}{q}\n\n"
            f"👉 Follow CricketFeverZone for every big cricket update\n\n{tags}").strip()
    if v >= cfg.get("reels", {}).get("min_viral", 4):
        maybe_reel(cfg, page_id, token, state, dry, beats, voice, it.get("_bg"), desc, why=f"top story (score {v})")
    if v >= cfg.get("stories", {}).get("min_viral", 2):
        maybe_story(cfg, page_id, token, state, dry, beats[0], it.get("_bg"), why="top story")


def maybe_story(cfg, page_id, token, state, dry, beat, bg, why=""):
    scfg = cfg.get("stories", {})
    if not scfg.get("enabled", True) or len(_count_today(state, "stories")) >= scfg.get("max_per_day", 6):
        return False
    try:
        import reels
        jpeg = reels.story_image(beat, bg, cfg.get("poster", {}))
        if dry:
            log(f"[DRY RUN] would publish story: {beat[1][:60]}")
            return True
        sid = reels.publish_photo_story(graph(cfg), page_id, token, jpeg,
                                        lambda j, published: upload_photo(cfg, page_id, token, j, "", published))
        state.setdefault("stories", []).append({"t": datetime.now(timezone.utc).isoformat(timespec="seconds"), "id": sid})
        state["stories"] = state["stories"][-60:]
        log(f"✅ Story published ({why})")
        return True
    except Exception as e:  # noqa: BLE001
        log(f"   (story skipped: {str(e)[:200]})")
        return False


def score_extras(cfg, page_id, token, state, dry, m, event, cap, card=None):
    import reels
    import scores
    plain, _ = reels.score_beats(m, event)
    beats, voice = reels.score_beats(m, event, card)
    maybe_story(cfg, page_id, token, state, dry, (plain[0][0], " | ".join(b[1] for b in plain[1:3]),
                                                  scores.display_status(m, event), plain[0][3]), None, why=event)
    if event in ("RESULT", "INNINGS BREAK") and scores.priority(m, cfg.get("scores", {})):
        maybe_reel(cfg, page_id, token, state, dry, beats, voice, None, cap, why=f"{event} {m.get('name', '')[:40]}")


def post_match_day(cfg, page_id, token, state, dry, matches):
    """'Who will win today?' poster a few hours before a main-event match."""
    import scores
    import poster
    found = scores.find_upcoming(matches or [], state, cfg.get("scores", {}))
    if not found:
        return False
    m, start = found
    scfg = cfg.get("scores", {})
    if not scores.priority(m, scfg) and "MATCH DAY" not in scfg.get("others_events", ["MATCH DAY"]):
        state.setdefault("scores", {}).setdefault(m["id"], {})["preview"] = True
        return False
    ist = start + timedelta(hours=5, minutes=30)
    card_m = dict(m, status=f"Starts {ist:%I:%M %p} IST • Who will win?", score=[])
    jpeg = poster.make_scorecard(card_m, "MATCH DAY", cfg.get("poster", {}))
    cap = scores.preview_caption(m, start, scores.score_hashtags(m))
    if dry:
        log(f"[DRY RUN] would post Match Day:\n---\n{cap}\n---")
        return True
    st, res = upload_photo(cfg, page_id, token, jpeg, cap)
    pid = isinstance(res, dict) and (res.get("post_id") or res.get("id"))
    if st == 200 and pid:
        state.setdefault("scores", {}).setdefault(m["id"], {})["preview"] = True
        state["log"].append({"t": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                             "title": f"MATCH DAY: {m.get('name', '')}", "post_id": pid, "score": True})
        log(f"✅ Match Day post: {m.get('name', '')}")
        maybe_story(cfg, page_id, token, state, dry, ("MATCH DAY", " vs ".join((m.get("teams") or [])[:2]),
                                                      f"Starts {ist:%I:%M %p} IST • Who will win?", (124, 58, 237)),
                    None, why="match day")
        return True
    log(f"❌ Match Day post failed: {res}")
    return False


def roundup_reel(cfg, page_id, token, state, dry):
    """Evening Reel: today's top 3 stories (one guaranteed Reel a day)."""
    rcfg = cfg.get("reels", {})
    now_ist = _ist()
    today = now_ist.strftime("%Y-%m-%d")
    if not rcfg.get("roundup", True) or now_ist.hour < rcfg.get("roundup_hour_ist", 20) or \
            state.get("roundup_day") == today:
        return False
    import seo
    news = [e for e in state.get("log", []) if not e.get("score") and not e.get("filler") and e.get("hook")
            and _ist(datetime.fromisoformat(e["t"])).strftime("%Y-%m-%d") == today]
    if len(news) < 3:
        return False
    top = sorted(news, key=lambda e: -seo.viral_score(e["title"]))[:3]
    import reels
    beats = [("TODAY'S TOP 3", "Cricket news of the day", now_ist.strftime("%d %B %Y"), reels.GOLD)]
    for i, e in enumerate(top, 1):
        beats.append((f"#{i}", e["hook"], "", reels.RED if i == 1 else reels.GOLD))
    beats.append(reels._cta(False))
    voice = "Today's top cricket stories. " + " ".join(f"Number {i}. {e['hook']}." for i, e in enumerate(top, 1))
    tags = " ".join(seo.hashtags(" ".join(e["title"] for e in top)))
    desc = "🏏 Today's top 3 cricket stories\n\n" + "\n".join(f"{i}. {e['hook']}" for i, e in enumerate(top, 1)) + f"\n\n{tags}"
    state["roundup_day"] = today
    return maybe_reel(cfg, page_id, token, state, dry, beats, voice, None, desc, why="evening top-3 roundup")


def post_score(cfg, page_id, token, state, dry):
    """Live score / result scorecard. Returns True if something was posted."""
    scfg = cfg.get("scores", {})
    if not scfg.get("enabled", True) or not os.environ.get("CRICKETDATA_API_KEY"):
        return False
    import scores
    if not scores.should_fetch(state, scfg):
        log("Live scores: checked recently, nothing due — skipped this time (saves API requests)")
        return False
    try:
        matches = scores.fetch_matches(log=log)
        scores.remember_schedule(matches or [], state, scfg)
    except Exception as e:  # noqa: BLE001
        log(f"   (live scores unavailable: {e})")
        return False
    now = datetime.now(timezone.utc)
    today = _ist(now).strftime("%Y-%m-%d")
    n_today = sum(1 for e in state.get("log", []) if e.get("score")
                  and _ist(datetime.fromisoformat(e["t"])).strftime("%Y-%m-%d") == today)
    if n_today >= scfg.get("max_per_day", 12):
        return False
    found = scores.find_event(matches or [], state, scfg, now)
    if not found:
        return post_match_day(cfg, page_id, token, state, dry, matches)
    m, event = found
    import seo
    cap = scores.caption(m, event, scores.score_hashtags(m))
    try:
        import poster
        jpeg = poster.make_scorecard(m, event, cfg.get("poster", {}))
    except Exception as e:  # noqa: BLE001
        log(f"   Scorecard failed ({e})")
        return False
    if dry:
        os.makedirs(os.path.join(HERE, "posters"), exist_ok=True)
        with open(os.path.join(HERE, "posters", f"score-{m['id'][:8]}-{event.replace(' ', '_')}.jpg"), "wb") as f:
            f.write(jpeg)
        log(f"[DRY RUN] would post scorecard ({event}):\n---\n{cap}\n---")
        PENDING.append(lambda: score_extras(cfg, page_id, token, state, dry, m, event, cap, jpeg))
        return True
    st, res = upload_photo(cfg, page_id, token, jpeg, cap)
    pid = isinstance(res, dict) and (res.get("post_id") or res.get("id"))
    if st == 200 and pid:
        scores.mark_posted(m, event, state, now)
        state["log"].append({"t": now.isoformat(timespec="seconds"), "title": f"{event}: {m.get('name', '')}",
                             "post_id": pid, "score": True})
        log(f"✅ Scorecard posted ({event}): {m.get('name', '')}")
        for e in reversed(state["log"][:-1]):
            if e.get("score") and e.get("post_id") and e.get("title", "").split(": ", 1)[-1] == m.get("name", ""):
                lines = [x for x in cap.split("\n") if x.strip() and not x.strip().startswith("#")][:4]
                page_comment(cfg, token, state, e["post_id"], "🔄 " + event + " UPDATE\n" + "\n".join(lines))
                break
        PENDING.append(lambda: score_extras(cfg, page_id, token, state, dry, m, event, cap, jpeg))
        return True
    log(f"❌ Scorecard post failed: {res}")
    return False


def score_test(cfg, page_id, token):
    """Post ONE real scorecard right now (to preview the design on the Page)."""
    import scores
    import poster
    ms = [m for m in (scores.fetch_matches(log=log) or []) if m.get("matchStarted") and m.get("score")]
    if not ms:
        log("No started matches with scores right now.")
        return 1
    scfg = cfg.get("scores", {})
    live = [m for m in ms if not m.get("matchEnded")]
    pool = [m for m in live if scores.interesting(m, scfg)] or live or ms
    m = max(pool, key=lambda x: x.get("dateTimeGMT") or "")
    event = "RESULT" if m.get("matchEnded") else ("INNINGS BREAK" if len(m["score"]) >= 2 and
                                                  (m.get("matchType") or "") in ("t20", "odi") else "LIVE")
    cap = scores.caption(m, event, scores.score_hashtags(m))
    jpeg = poster.make_scorecard(m, event, cfg.get("poster", {}))
    os.makedirs(os.path.join(HERE, "posters"), exist_ok=True)
    with open(os.path.join(HERE, "posters", "score-test.jpg"), "wb") as f:
        f.write(jpeg)
    st, res = upload_photo(cfg, page_id, token, jpeg, cap)
    if st == 200:
        log(f"✅ Test scorecard posted ({event}): {m.get('name')}\n{cap}")
        return 0
    log(f"❌ Test scorecard failed: {res}")
    return 1


def reel_test(cfg, page_id, token, dry):
    """Make (and unless dry, publish) one 'Did you know?' Reel + Story to test the setup."""
    import engagement
    import reels
    state = load_json(STATE_PATH, {"keys": [], "log": []})
    f = engagement.pick_filler({"filler_used": ["q"]})  # a fact
    beats, voice = reels.fact_beats(f)
    path = os.path.join(HERE, "posters", "reel-test.mp4")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    dur = reels.make_reel(beats, None, voice, cfg.get("poster", {}), path, log=log)
    log(f"🎬 Test reel made: {dur:.1f}s, {os.path.getsize(path) // 1024} KB")
    if dry:
        return 0
    desc = reel_caption(engagement.filler_caption(f, cfg), cfg)
    try:
        vid = reels.publish_reel(graph(cfg), cfg.get("graph_version", "v26.0"), page_id, token, path, desc, log=log)
        state.setdefault("reels", []).append({"t": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                                              "video_id": vid, "why": "test"})
        log("✅ Test reel published")
    except Exception as e:  # noqa: BLE001
        log(f"❌ Reel: {e}")
    maybe_story(cfg, page_id, token, state, False, beats[0], None, why="test")
    save_json(STATE_PATH, state)
    return 0


PENDING = []      # Reels/Stories queued during a run; made after all posts are out
_RUN_STATE = {}


def run(cfg, page_id, token, dry):
    code = _run(cfg, page_id, token, dry)
    import writer
    if writer.AUTH_FAILED.get("yes"):
        log("❌ Cloudflare AI rejected CF_API_TOKEN (401) — no news can be written. "
            "Make a new Cloudflare API token (Workers AI: Read + Edit) and update the CF_API_TOKEN secret.")
        code = 1  # failed run = GitHub sends you an email
    state = _RUN_STATE.get("state")
    if PENDING and state is not None:
        for job in PENDING:
            try:
                job()
            except Exception as e:  # noqa: BLE001
                log(f"   (extra skipped: {e})")
        PENDING.clear()
        if not dry:
            save_json(STATE_PATH, state)
    return code


def _run(cfg, page_id, token, dry):
    state = load_json(STATE_PATH, {"keys": [], "log": []})
    _RUN_STATE["state"] = state
    items = []
    for n, f in enumerate(cfg["feeds"]):
        if n:
            time.sleep(1.5)  # be gentle, Google rate-limits fast requests
        for attempt in range(2):
            try:
                got = fetch_feed(f)
                items += got
                log(f"{f['name']}: {len(got)} items")
                break
            except Exception as e:  # noqa: BLE001
                if attempt == 0 and "429" in str(e):
                    time.sleep(8)
                    continue
                log(f"⚠️  {f['name']} failed: {e}")
    ALL_ITEMS[:] = items
    try:  # today's trending cricket tags (Google Trends India + news buzz)
        import trends
        trends.refresh(state, items, log=log)
    except Exception as e:  # noqa: BLE001
        log(f"   (trending tags skipped: {e})")
    # weekly performance snapshot (Sunday night) -> analytics.json in the repo
    wk = _ist().strftime("%G-W%V")
    if _ist().weekday() == 6 and _ist().hour >= 21 and state.get("analytics_week") != wk and not dry:
        try:
            import analytics
            page, rows = analytics.collect(graph(cfg), page_id, token, state, log=log)
            rep = analytics.summarise(page, rows)
            hist = load_json(os.path.join(HERE, "analytics.json"), {}).get("history", [])
            hist.append({"week": wk, "followers": page.get("followers_count"), "totals": rep["totals"],
                         "zero_engagement_share": rep["zero_engagement_share"]})
            rep["history"] = hist[-26:]
            save_json(os.path.join(HERE, "analytics.json"), rep)
            state["analytics_week"] = wk
            log(f"📊 Weekly analytics saved: {page.get('followers_count')} followers")
        except Exception as e:  # noqa: BLE001
            log(f"   (weekly analytics failed: {e})")
    # live scores first: most time-sensitive, own daily limit, allowed at any hour
    if post_score(cfg, page_id, token, state, dry):
        if not dry:
            save_json(STATE_PATH, state)  # scorecard saved; news still gets its turn in this run
    if roundup_reel(cfg, page_id, token, state, dry):  # own budget, not limited by the post cap
        if not dry:
            save_json(STATE_PATH, state)
    now_ist = _ist()
    ist_today = now_ist.strftime("%Y-%m-%d")
    done_today = sum(1 for e in state.get("log", []) if not e.get("score")
                     and _ist(datetime.fromisoformat(e["t"])).strftime("%Y-%m-%d") == ist_today)
    q0, q1 = cfg.get("quiet_hours_ist", [0, 7])
    if q0 <= now_ist.hour < q1:
        log(f"Quiet hours ({q0}:00-{q1}:00 IST): only scorecards are posted now.")
        auto_reply(cfg, page_id, token, state, dry)
        if not dry:
            save_json(STATE_PATH, state)
        return 0
    cap = cfg.get("max_posts_per_day", 0)
    if cap:
        # spread the day's posts so the evening prime time (7-11 PM) still has room
        day_start, day_end = q1, 23
        frac = min(1.0, max(0.0, (now_ist.hour + now_ist.minute / 60 - day_start) / (day_end - day_start)))
        allowed_now = min(cap, int(cap * frac) + cfg.get("pacing_buffer", 3))
        # big stories (star players / India / records) skip the pacing queue, up to a hard daily limit
        import seo
        fresh = pick_items(dict(cfg, max_posts_per_run=3), state, items)
        hot = any(seo.viral_score(x["title"] + " " + x.get("summary", "")) >= cfg.get("breaking_viral_score", 6)
                  for x in fresh)
        state["_hot"] = bool(hot)
        if hot and done_today < cfg.get("hard_max_posts_per_day", 20):
            log("Big story fresh — posting now, outside the normal pacing.")
            allowed_now = done_today + 1
        if done_today >= allowed_now:
            log(f"Pacing: {done_today} posts so far today, {allowed_now} allowed by now (of {cap}) — saving room for later.")
            auto_reply(cfg, page_id, token, state, dry)
            if not dry:
                save_json(STATE_PATH, state)
            return 0
    # every N news posts, put a fan-engagement post in between
    every = cfg.get("engagement", {}).get("every_n_news", 3)
    news_since = 0
    for e in reversed(state.get("log", [])):
        if e.get("filler"):
            break
        news_since += 1
    if every and news_since >= every and not state.pop("_hot", False) and \
            post_filler(cfg, page_id, token, state, dry, force=True):
        auto_reply(cfg, page_id, token, state, dry)
        if not dry:
            save_json(STATE_PATH, state)
        return 0
    want = cfg.get("max_posts_per_run", 1)
    if cap:
        limit = cfg.get("hard_max_posts_per_day", cap) if hot else cap
        want = min(want, limit - done_today)
    hour_ago = datetime.now(timezone.utc) - timedelta(hours=1)
    last_hour = sum(1 for e in state.get("log", []) if not e.get("score")
                    and datetime.fromisoformat(e["t"]) > hour_ago)
    want = min(want, cfg.get("max_posts_per_hour", 3) - last_hour)
    if want <= 0:
        log(f"Spacing: {last_hour} posts in the last hour / {done_today} today — next run.")
        auto_reply(cfg, page_id, token, state, dry)
        if not dry:
            save_json(STATE_PATH, state)
        return 0
    state.pop("_hot", None)
    picks = pick_items(dict(cfg, max_posts_per_run=want + 4), state, items)
    if not picks:
        log("Nothing new to post.")
        if not post_filler(cfg, page_id, token, state, dry):
            pass
        auto_reply(cfg, page_id, token, state, dry)
        if not dry:
            save_json(STATE_PATH, state)
        return 0
    failures, posted, later = 0, 0, []
    for i, it in enumerate(picks):
        if posted >= want:
            break
        prev = same_story(cfg, state, it)
        if prev:
            # same story already on the Page: add the new detail as an update comment, not a new post
            head = re.sub(r"\s+-\s+[^-]{2,60}$", "", it["title"]).strip()
            if page_comment(cfg, token, state, prev["post_id"], f"🆕 UPDATE: {head}", dry):
                log(f"   Same story as an earlier post — added as update comment: {head[:70]}")
            if not dry:
                state["keys"].append(it["key"])
            continue
        msg = build_message(cfg, it)
        if not msg:
            continue
        posted += 1
        jpeg = None
        if cfg.get("post_style") == "poster":
            try:
                jpeg = make_poster_for(cfg, it, save_name=f"{datetime.now():%Y%m%d-%H%M}-{it['key']}.jpg")
            except Exception as e:  # noqa: BLE001
                log(f"   Poster failed ({e}) — using link post instead.")
            if jpeg and it.get("_photo_credit_full"):
                body, tags = msg.rsplit("\n\n", 1) if "\n\n" in msg else (msg, "")
                msg = f"{body}\n📷 {it['_photo_credit_full']}\n\n{tags}".strip()
        if dry:
            log(f"[DRY RUN] would post{' (with poster)' if jpeg else ''}:\n---\n{msg}\n---")
            later.append((it, msg))
            continue
        try:
            pid = post_to_facebook(cfg, page_id, token, it, msg, jpeg)
            log(f"✅ Posted: {it['title'][:80]}  (post {pid})")
            state["keys"].append(it["key"])
            state["log"].append({"t": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                                 "title": it["title"], "post_id": pid,
                                 "hook": (it.get("_story") or {}).get("hook") or (it.get("_story") or {}).get("headline", "")})
            later.append((it, msg))  # Reel/Story made after every post of this run is out
        except RuntimeError as e:
            failures += 1
            log(f"❌ {e}")
            code = str(e).split(":")[0].split()[-1]
            if code in ("190", "200", "10", "102"):
                log("Token/permission problem — stopping. Run --check.")
                break
        if posted < want:
            time.sleep(cfg.get("seconds_between_posts", 5))
    for it, msg in later:  # lowest priority: videos and stories never delay a post
        extras_for_news(cfg, page_id, token, state, dry, it, msg)
    if not posted:
        log("No story could be written safely — trying a fan post instead.")
        post_filler(cfg, page_id, token, state, dry)
    auto_reply(cfg, page_id, token, state, dry)
    if not dry:
        state["keys"] = state["keys"][-3000:]
        state["log"] = state["log"][-300:]
        save_json(STATE_PATH, state)
    return 1 if failures else 0  # a red run in GitHub = you get an email


def main():
    ap = argparse.ArgumentParser(description="Auto-post news to a Facebook Page")
    ap.add_argument("--check", action="store_true", help="test token, page and feeds")
    ap.add_argument("--dry-run", action="store_true", help="show posts without posting")
    ap.add_argument("--get-token", action="store_true", help="get a permanent Page token")
    ap.add_argument("--score-test", action="store_true", help="post one real scorecard now")
    ap.add_argument("--reel-test", action="store_true", help="make + publish one test Reel and Story")
    ap.add_argument("--analytics", action="store_true", help="read post performance, save analytics.json")
    ap.add_argument("--delete", default="", help="comma-separated post/video ids to delete from the Page")
    ap.add_argument("--write-test", action="store_true", help="write up current record stories (no posting)")
    a = ap.parse_args()
    cfg = load_json(CONFIG_PATH, None)
    if cfg:
        try:
            import themes
            themes.apply(cfg, log)
        except Exception as e:  # noqa: BLE001
            log(f"   (weekly theme not applied: {e})")
    if not cfg:
        sys.exit("config.json not found next to this script.")
    page_id, token = os.environ.get("FB_PAGE_ID", "").strip(), os.environ.get("FB_PAGE_TOKEN", "").strip()
    if a.get_token:
        return get_permanent_token(cfg)
    if a.check:
        sys.exit(0 if check(cfg, page_id, token) else 1)
    if a.score_test:
        sys.exit(score_test(cfg, page_id, token))
    if a.write_test:
        import writer
        for f in cfg["feeds"]:
            try:
                ALL_ITEMS.extend(fetch_feed(f))
            except Exception as e:  # noqa: BLE001
                log(f"{f['name']} failed: {e}")
        recs = [i for i in ALL_ITEMS if writer.is_record_story(i["title"], i.get("summary", ""))][:4]
        log(f"{len(recs)} record stories found")
        for it in recs:
            log(f"\n=== {it['title']}")
            log(build_message(cfg, it) or "(not posted)")
        return 0
    if a.reel_test:
        sys.exit(reel_test(cfg, page_id, token, a.dry_run))
    if a.delete:
        bad = 0
        for pid in [x.strip() for x in a.delete.split(",") if x.strip()]:
            req = urllib.request.Request(f"{graph(cfg)}/{pid}?access_token={urllib.parse.quote(token)}", method="DELETE")
            try:
                with urllib.request.urlopen(req, timeout=60) as r:
                    log(f"🗑️  Deleted {pid}: {r.read().decode()[:60]}")
            except urllib.error.HTTPError as e:
                bad += 1
                log(f"❌ Could not delete {pid}: {e.read().decode()[:200]}")
        sys.exit(1 if bad else 0)
    if a.analytics:
        import analytics
        page, rows = analytics.collect(graph(cfg), page_id, token, load_json(STATE_PATH, {}), limit=300, log=log)
        ins = analytics.insights(graph(cfg), page_id, token, rows, log=log)
        rep = analytics.summarise(page, rows)
        rep["insights"] = ins
        rep["rows"] = rows
        save_json(os.path.join(HERE, "analytics.json"), rep)
        log(json.dumps({k: v for k, v in rep.items() if k not in ("rows",)}, ensure_ascii=False, indent=1))
        sys.exit(0)
    if not a.dry_run and (not page_id or not token):
        sys.exit("FB_PAGE_ID / FB_PAGE_TOKEN not set. Use --dry-run to test without them.")
    sys.exit(run(cfg, page_id, token, a.dry_run))


if __name__ == "__main__":
    main()
