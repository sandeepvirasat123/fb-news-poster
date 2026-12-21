"""
Today's trending cricket hashtags for CricketFeverZone.

Two free sources, refreshed every 2 hours and stored in posted.json:
  1. Google Trends "Trending now" for India (what people are searching right now) -
     only searches about cricket are kept (e.g. "ind vs sa", "smriti mandhana").
  2. What the cricket news sites are writing about most in the last hours
     (players / series / match-ups named in many headlines = today's buzz).

A trending tag is added to a post ONLY when the post is about that topic
(Meta demotes posts that use unrelated trending hashtags).
"""

import re
import urllib.request
from collections import Counter
from datetime import datetime, timedelta, timezone

import seo

TRENDS_URL = "https://trends.google.com/trending/rss?geo=IN&hl=en-IN"
CRICKET_WORDS = re.compile(
    r"cricket|क्रिकेट|\bipl\b|\bwpl\b|\bt20|\bodi\b|test match|\bbcci\b|\bicc\b|wicket|century|innings|"
    r"ranji|vijay hazare|mushtaq ali|\bbbl\b|big bash|\bpsl\b|\bsa20\b|ilt20|world cup|asia cup|trophy|"
    r"\bvs\b.*\b(ind|aus|eng|sa|nz|pak|sl|ban|afg|wi|zim|ire)\b", re.I)
REFRESH_MIN = 120


def _tag_from_phrase(phrase):
    """'ind vs sa' -> #INDvsSA, 'smriti mandhana' -> #SmritiMandhana."""
    words = re.findall(r"[A-Za-z0-9]+", phrase)
    if not words or len(words) > 5:
        return None
    out = []
    for w in words:
        if w.lower() == "vs":
            out.append("vs")
        elif len(w) <= 3 and w.isalpha():
            out.append(w.upper())
        else:
            out.append(w[:1].upper() + w[1:].lower())
    tag = "#" + "".join(out)
    return tag if 4 <= len(tag) <= 30 else None


def _expand_codes(term):
    """'ind vs sa' -> 'india vs south africa' so it gives the same #INDvSA tag as our posts."""
    names = {}
    for words, code in seo.TEAMS:
        names.setdefault(code.lower(), words[0])
    return " ".join(names.get(w, w) for w in term.lower().split())


def google_trends(log=print):
    """[(term, tag, traffic)] for cricket searches trending in India now."""
    req = urllib.request.Request(TRENDS_URL, headers={"User-Agent": "Mozilla/5.0 CricketFeverZone"})
    with urllib.request.urlopen(req, timeout=20) as r:
        xml = r.read().decode("utf-8", "ignore")
    out = []
    for item in re.findall(r"<item>(.*?)</item>", xml, re.S):
        title = re.search(r"<title>(.*?)</title>", item, re.S)
        term = re.sub(r"<!\[CDATA\[|\]\]>", "", title.group(1)).strip() if title else ""
        news = " ".join(re.findall(r"<ht:news_item_title>(.*?)</ht:news_item_title>", item, re.S))
        traffic = re.search(r"<ht:approx_traffic>([\d,+KkMm]+)", item)
        blob = f"{term} {news}"
        known = seo._find(term, seo.STARS) + seo._find(term, seo.TOPICS)
        # the search itself must be about cricket (a player/series we know, a match-up, or a cricket word);
        # cricket news under a general word ("fraud", "weather") does not make the word a cricket tag
        if not term or not (known or seo.match_tag(term) not in (None, "#TeamIndia") or CRICKET_WORDS.search(term)):
            continue
        if not (known or CRICKET_WORDS.search(blob)):
            continue
        tag = (known[0] if known else None) or seo.match_tag(_expand_codes(term)) or _tag_from_phrase(term)
        if tag:
            out.append((_expand_codes(term), tag, traffic.group(1) if traffic else ""))
    return out


def feed_buzz(items, hours=6, min_count=3):
    """Players / series / match-ups that many fresh headlines are about."""
    now = datetime.now(timezone.utc)
    c = Counter()
    for it in items:
        if it.get("date") and now - it["date"] > timedelta(hours=hours):
            continue
        text = f"{it.get('title', '')} {it.get('summary', '')}"
        found = set(seo._find(text, seo.STARS)[:3] + seo._find(text, seo.TOPICS)[:2])
        mt = seo.match_tag(text)
        if mt and mt != "#TeamIndia":
            found.add(mt)
        c.update(found)
    return [t for t, n in c.most_common(8) if n >= min_count]


def refresh(state, items, log=print):
    """Update state['trending'] (at most every 2 h) and give seo the current list."""
    tr = state.get("trending") or {}
    now = datetime.now(timezone.utc)
    fresh = tr.get("t") and (now - datetime.fromisoformat(tr["t"])).total_seconds() < REFRESH_MIN * 60
    if not fresh:
        google = []
        try:
            google = google_trends(log)
        except Exception as e:  # noqa: BLE001
            log(f"   (Google Trends unavailable: {e})")
            google = tr.get("google", [])
        tr = {"t": now.isoformat(timespec="seconds"), "google": google, "buzz": feed_buzz(items)}
        state["trending"] = tr
        shown = [g[1] for g in google] + tr["buzz"]
        log(f"🔥 Trending today: {' '.join(dict.fromkeys(shown)) or '(nothing cricket-related right now)'}")
    seo.set_trending(tr.get("google", []), tr.get("buzz", []))
    return tr
