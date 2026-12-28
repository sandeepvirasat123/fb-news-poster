"""
Own-words news write-ups for CricketFeverZone (needed for Facebook monetization: no copied text).

The free Cloudflare text AI rewrites each story from the facts in the news feed.
Safety checks:
  * every number in the write-up must appear in the source facts (no made-up scores/dates)
  * no 8-word run copied from the source text
If a write-up fails the checks, the story is skipped (never posted with copied text).
"""

import json
import re

AUTH_FAILED = {}  # set when the Cloudflare token is rejected
MODELS = ["@cf/meta/llama-3.3-70b-instruct-fp8-fast", "@cf/meta/llama-3.3-70b-instruct-fp8-fast",
          "@cf/meta/llama-3.1-8b-instruct-fast"]  # 2 tries on the big model, then the small one
DEVANAGARI = re.compile(r"[ऀ-ॿ]")


def _numbers(text):
    return set(re.findall(r"\d+(?:\.\d+)?", text or ""))


def _words(text):
    return re.findall(r"[\wऀ-ॿ]+", (text or "").lower())


def _copied(out, src, n=8):
    s = _words(src)
    grams = {" ".join(s[i:i + n]) for i in range(len(s) - n + 1)}
    o = _words(out)
    return any(" ".join(o[i:i + n]) in grams for i in range(len(o) - n + 1))


def _parse(text):
    m = re.search(r"\{.*\}", text or "", re.S)
    if not m:
        return None
    try:
        d = json.loads(m.group(0))
    except ValueError:
        return None
    if not all(isinstance(d.get(k), str) and d.get(k).strip() for k in ("headline", "summary", "why")):
        return None
    out = {k: re.sub(r"\s+", " ", d[k]).strip() for k in ("headline", "summary", "why")}
    out["hook"] = re.sub(r"\s+", " ", str(d.get("hook") or "")).strip()
    out["tags"] = d.get("tags") if isinstance(d.get("tags"), list) else []
    q = re.sub(r"\s+", " ", str(d.get("question") or "")).strip()
    # an honest opinion question only - no "comment YES / type 1 / tag a friend" bait (Meta demotes that)
    bait = r"\b(comment|type|tag|share|like)\b.{0,15}\b(yes|no|if|below|friend|\d)\b|कमेंट|टाइप|शेयर"
    out["question"] = q if q.endswith("?") and 12 <= len(q) <= 110 and not re.search(bait, q, re.I) else ""
    return out


RECORD_RE = re.compile(r"record|रिकॉर्ड|milestone|fastest|youngest|most (runs|wickets|sixes|centuries|hundreds)|"
                       r"सबसे (ज्यादा|तेज|कम उम्र)|world first|first ever", re.I)
# the write-up must name the KIND of record (a superlative), not just the word "record"
RECORD_KIND = re.compile(r"\b(most|fastest|highest|lowest|youngest|oldest|first|only|quickest|longest|biggest|"
                         r"best|maximum|joint[- ]most)\b|सबसे|पहल[ेीा]\s|सर्वाधिक", re.I)


def is_record_story(title, summary=""):
    return bool(RECORD_RE.search(f"{title} {summary}"))


def _stat_numbers(text):
    """Real stat numbers (runs, wickets, balls, centuries) - not 'T20I', 'U19' or a year."""
    t = re.sub(r"\b[A-Za-z]+\d+[A-Za-z]*\b", " ", text or "")
    return {n for n in re.findall(r"\d+(?:\.\d+)?", t) if not re.fullmatch(r"(19|20)\d\d", n)}


def record_is_specific(d, facts):
    """A record post must say WHICH record (most/fastest/first... - as the sources say) AND its number."""
    text = " ".join([d.get("headline", ""), d.get("summary", ""), d.get("hook", "")])
    kinds = {m.group(0).lower().strip() for m in RECORD_KIND.finditer(text)}
    src_kinds = {m.group(0).lower().strip() for m in RECORD_KIND.finditer(facts or "")}
    return bool(kinds & src_kinds) and bool(_stat_numbers(text) & _stat_numbers(facts))


def write_story(title, summary, desc, source, cf_run, log=print):
    """Returns {"headline", "summary", "why"} in the story's language, or None."""
    facts = "\n".join(x for x in (title, summary, desc) if x)
    hindi = bool(DEVANAGARI.search(title))
    lang = "Hindi (Devanagari script)" if hindi else "simple English"
    system = (
        "You are the editor of CricketFeverZone, a cricket news Facebook page. Rewrite the story below "
        f"COMPLETELY IN YOUR OWN WORDS, in {lang}. Rules: use ONLY facts given in the input; do not add any "
        "name, number, score, date or claim that is not in the input; do not copy sentences; no opinions about "
        "people; no clickbait; no emojis. The headline and the FIRST sentence of the summary must report the "
        "same main news as the ORIGINAL HEADLINE (who did what), using the same names. Never reuse more than 5 words in a row from the input. The 'why' line must be specific to this story "
        "(series, team selection, records, rivalry, upcoming match), must NOT contain the word 'matters' and must NOT start with "
        "'यह घटना'. Return ONLY JSON: "
        '{"headline": "new headline, max 12 words", '
        '"summary": "2-3 short sentences, max 60 words, explaining what happened", '
        '"why": "1 sentence on why this matters for cricket fans, no new facts", '
        '"hook": "a punchy first line, max 14 words, that starts with the main player or team name and makes '
        'fans want to read on - factual, no question marks, no clickbait words like SHOCKING", '
        '"question": "one short opinion question for fans about this story, max 14 words, ending with ?, '
        'e.g. Should Rohit open in the next ODI? - never ask fans to comment/type/tag/share", '
        '"tags": ["2 hashtags of the main player/team/series names in the input, e.g. #ShubmanGill"]}'
    )
    record = is_record_story(title, summary)
    if record:
        system += (" THIS IS A RECORD STORY: the headline or the first sentence of the summary MUST say exactly WHICH "
                   "record it is (for example 'most runs in a single T20 World Cup edition'), the record number, and "
                   "whose record was broken with their number, when the input gives them. Never write only "
                   "'breaks record' or 'big record' without saying what the record is.")
    user = f"Source: {source}\nORIGINAL HEADLINE: {title}\nOther facts:\n{(summary + chr(10) + desc).strip()[:2200]}"
    for model in MODELS:
        try:
            res = cf_run(model, {"messages": [{"role": "system", "content": system},
                                              {"role": "user", "content": user}], "max_tokens": 380})
        except Exception as e:  # noqa: BLE001
            if "401" in str(e) or "Authentication error" in str(e):
                AUTH_FAILED["yes"] = True
                return None  # bad token: other models will fail the same way
            log(f"   (writer {model.split('/')[-1]} failed: {e})")
            continue
        raw = res.get("response")
        if isinstance(raw, dict):
            raw = json.dumps(raw, ensure_ascii=False)
        d = _parse(raw)
        if not d:
            log("   (writer: bad format, retrying)")
            continue
        out = " ".join([d["headline"], d["summary"], d["why"], d["hook"]])
        extra = _numbers(out) - _numbers(facts)
        if extra:
            log(f"   (writer: rejected, numbers not in source: {sorted(extra)[:5]})")
            continue
        if _copied(out, facts):
            log("   (writer: rejected, too close to source wording)")
            continue
        if hindi and not DEVANAGARI.search(d["summary"]):
            log("   (writer: rejected, wrong language)")
            continue
        if len(d["summary"]) < 40:
            continue
        if record and not record_is_specific(d, facts):
            log("   (writer: rejected, record story does not say which record / the numbers)")
            continue
        d["why"] = re.sub(r"^\s*(why\s+)?(this|it)\s+matters(\s+for\s+(cricket\s+)?fans)?(\s+is)?(\s+(due\s+to|because(\s+of)?))?\s*[:,-]?\s*",
                          "", d["why"], flags=re.I)
        d["why"] = re.sub(r"\s+matters for (cricket )?fans (due to|because( of)?)\s+", " is key because of ", d["why"], flags=re.I)
        d["why"] = (d["why"][:1].upper() + d["why"][1:]).rstrip(" ,;")
        if d["why"] and d["why"][-1] not in ".!।":
            d["why"] += "।" if hindi else "."
        d["summary"] = d["summary"].rstrip(" ,;")
        if d["summary"][-1] not in ".!।":
            d["summary"] += "।" if hindi else "."
        if not d["hook"] or len(d["hook"]) > 120 or re.search(r"shocking|you won.t believe|गजब|हैरान", d["hook"], re.I):
            d["hook"] = d["headline"]
        outw = set(_words(d["headline"] + " " + d["summary"]))
        names = {w.lower() for w in re.findall(r"\b[A-Z][a-z]{3,}", title)}
        if names:
            on_topic = sum(n in outw for n in names) >= (len(names) + 1) // 2
        else:  # Hindi / no capitals: share at least 30% of the longer words
            key = {w for w in _words(title) if len(w) > 3 and not w.isdigit()}
            on_topic = not key or sum(w in outw for w in key) >= max(1, int(len(key) * 0.3))
        if not on_topic:
            log("   (writer: rejected, drifted from the main story)")
            continue
        if re.match(r"\s*(this matters|यह घटना)", d["why"], re.I):
            d["why"] = re.sub(r"^\s*(this matters for cricket fans because|this matters because)\s*", "", d["why"], flags=re.I)
            d["why"] = d["why"][:1].upper() + d["why"][1:]
        return d
    if record:
        log("   Skipped: record story, but the write-up could not say exactly which record it is.")
    return None


def sentences(text):
    parts = re.split(r"(?<=[.!?।])\s+", text.strip())
    return [p for p in parts if p]
