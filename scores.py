"""
Live score posts for CricketFeverZone (data: CricketData.org free API, 100 hits/day).

Posts a scorecard poster when something worth posting happens:
  LIVE          - update during an important match (max every 90 min, max 3 per match)
  INNINGS BREAK - first innings of a limited-overs match is done (target set)
  STUMPS        - end of a day's play in a Test
  RESULT        - match finished
Set the GitHub secret CRICKETDATA_API_KEY (free key from cricketdata.org).
"""

import json
import os
import re
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

API = "https://api.cricapi.com/v1/currentMatches"
UA = "CricketFeverZoneBot/1.0"


def _parse_team(t):
    """'India [IND]' -> ('India', 'IND')"""
    m = re.match(r"\s*(.*?)\s*\[(\w+)\]\s*$", t or "")
    return (m.group(1), m.group(2)) if m else ((t or "").strip(), "")


def _parse_innings(team, txt):
    """'245/6 (50)' or '210 & 180/3 (55.2)' -> score entries."""
    out = []
    for i, part in enumerate([p for p in (txt or "").split("&") if p.strip()]):
        m = re.search(r"(\d+)(?:/(\d+))?(?:\s*\(([\d.]+)(?:/\d+)?\))?", part)
        if m:
            out.append({"r": int(m.group(1)), "w": int(m.group(2)) if m.group(2) else 10,
                        "o": float(m.group(3)) if m.group(3) else None, "inning": f"{team} Inning {i + 1}"})
    return out


def _guess_type(x, score):
    """The API often leaves matchType empty: work it out from the series name and the overs."""
    series = (x.get("series") or "").lower()
    if "test" in series:
        return "test"
    if any("&" in (x.get(k) or "") for k in ("t1s", "t2s")):
        return "test"
    overs = [s.get("o") or 0 for s in score]
    if overs and max(overs) > 50:
        return "test"
    if overs and max(overs) > 20:
        return "odi"
    if overs:
        return "t20"
    return ""


def fetch_all_live(key, log=print):
    """cricScore: ALL current matches in ONE request (currentMatches pages 25 at a time)."""
    url = "https://api.cricapi.com/v1/cricScore?" + urllib.parse.urlencode({"apikey": key})
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": UA}), timeout=30) as r:
        data = json.loads(r.read())
    if data.get("status") != "success":
        raise RuntimeError(f"cricScore: {data.get('status')} {data.get('reason', '')}")
    rows = data.get("data") or []
    if os.environ.get("SCORES_DEBUG"):
        for x in rows:
            if "India" in (x.get("t1") or "") + (x.get("t2") or "") or "Pakistan Women" in (x.get("t1") or ""):
                log("RAW " + json.dumps(x, ensure_ascii=False))
    matches = []
    for x in rows:
        t1, s1 = _parse_team(x.get("t1"))
        t2, s2 = _parse_team(x.get("t2"))
        ms = (x.get("ms") or "").lower()
        score = _parse_innings(t1, x.get("t1s")) + _parse_innings(t2, x.get("t2s"))
        mtype = (x.get("matchType") or "").lower() or _guess_type(x, score)
        matches.append({
            "id": x.get("id"), "name": f"{t1} vs {t2}, {x.get('series') or ''}".strip(", "),
            "matchType": mtype, "status": x.get("status") or "",
            "dateTimeGMT": x.get("dateTimeGMT"), "teams": [t1, t2],
            "teamInfo": [{"name": t1, "shortname": s1}, {"name": t2, "shortname": s2}],
            "score": score, "matchStarted": ms in ("live", "result"), "matchEnded": ms == "result",
            "venue": "",
        })
    info = data.get("info") or {}
    log(f"Live scores: {len(matches)} matches, all in one request "
        f"(API hits today {info.get('hitsToday')}/{info.get('hitsLimit')})")
    return matches


def fetch_matches(log=print):
    key = os.environ.get("CRICKETDATA_API_KEY", "").strip()
    if not key:
        return None
    try:
        return fetch_all_live(key, log=log)
    except Exception as e:  # noqa: BLE001
        log(f"   (cricScore failed: {e}; using currentMatches)")
    url = API + "?" + urllib.parse.urlencode({"apikey": key, "offset": 0})
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=30) as r:
        data = json.loads(r.read())
    if data.get("status") != "success":
        raise RuntimeError(f"CricketData: {data.get('status')} {data.get('reason', '')}")
    info = data.get("info") or {}
    if info:
        log(f"Live scores: {len(data.get('data') or [])} matches of {info.get('totalRows')} "
            f"(API hits today {info.get('hitsToday')}/{info.get('hitsLimit')})")
    return data.get("data") or []


def _fmt_overs(o):
    if o in (None, ""):
        return ""
    return f"{o} ov"


def team_scores(m):
    """{team name: [(runs, wkts, overs), ...]} in innings order."""
    teams = m.get("teams") or [t.get("name") for t in (m.get("teamInfo") or [])]
    out = {t: [] for t in teams if t}
    for s in m.get("score") or []:
        inning = (s.get("inning") or "").lower()
        owner = next((t for t in out if inning.startswith(t.lower())), None)
        if owner is None:
            owner = next((t for t in out if t.lower() in inning), None)
        if owner is None:
            continue
        out[owner].append((s.get("r"), s.get("w"), s.get("o")))
    return out


def score_text(innings):
    parts = []
    for r, w, o in innings:
        if r is None:
            continue
        sc = f"{r}" if w in (None, 10) else f"{r}/{w}"
        parts.append(sc)
    return " & ".join(parts)


def last_overs(innings):
    return _fmt_overs(innings[-1][2]) if innings else ""


def short_name(m, team):
    for t in m.get("teamInfo") or []:
        if t.get("name") == team and t.get("shortname"):
            return t["shortname"].upper()[:4]
    words = re.findall(r"[A-Za-z]+", team)
    return ("".join(w[0] for w in words[:3]) if len(words) > 1 else team[:3]).upper()


FULL_MEMBERS = ["india", "australia", "england", "pakistan", "south africa", "new zealand", "sri lanka",
                "bangladesh", "afghanistan", "west indies", "zimbabwe", "ireland"]


def _national(team):
    """'India' / 'India Women' -> True; 'India A', 'India Under-19', 'Mumbai' -> False."""
    t = team.lower().strip()
    t = re.sub(r"\s+women$", "", t)
    return t in FULL_MEMBERS


def interesting(m, cfg):
    """Only main events: ICC events, full-member internationals (men + women), IPL and WPL."""
    name = (m.get("name") or "").lower()
    teams = list(m.get("teams") or [])
    text = " ".join([name] + [t.lower() for t in teams])
    if any(k.lower() in text for k in cfg.get("skip", [])):
        return False
    if any(k.lower() in text for k in cfg.get("leagues", [])):
        return True
    if len(teams) == 2 and all(_national(t) for t in teams):
        return True
    return any(k.lower() in name for k in cfg.get("icc_events", []))


def priority(m, cfg):
    text = " ".join([m.get("name") or ""] + list(m.get("teams") or [])).lower()
    return any(k.lower() in text for k in cfg.get("live_updates_for", []))


def _too_old(m, mtype, now):
    """A result is only news shortly after the match ends."""
    try:
        start = datetime.fromisoformat((m.get("dateTimeGMT") or "").replace("Z", "")).replace(tzinfo=timezone.utc)
    except ValueError:
        return False
    hours = {"t20": 8, "t10": 6, "odi": 14, "test": 24 * 6}.get(mtype, 14)
    return (now - start).total_seconds() > hours * 3600


def find_upcoming(matches, state, cfg, now=None, hours_ahead=5):
    """A main-event match starting within the next few hours that has no Match Day post yet."""
    now = now or datetime.now(timezone.utc)
    st = state.setdefault("scores", {})
    best = None
    for m in matches:
        mid = m.get("id")
        if not mid or m.get("matchStarted") or not interesting(m, cfg) or st.get(mid, {}).get("preview"):
            continue
        try:
            start = datetime.fromisoformat((m.get("dateTimeGMT") or "").replace("Z", "")).replace(tzinfo=timezone.utc)
        except ValueError:
            continue
        ahead = (start - now).total_seconds() / 3600
        if 0.25 <= ahead <= hours_ahead and (best is None or priority(m, cfg) > priority(best[0], cfg)):
            best = (m, start)
    return best


FLAGS = {"india": "🇮🇳", "australia": "🇦🇺", "england": "🏴󠁧󠁢󠁥󠁮󠁧󠁿", "pakistan": "🇵🇰", "south africa": "🇿🇦",
         "new zealand": "🇳🇿", "sri lanka": "🇱🇰", "bangladesh": "🇧🇩", "afghanistan": "🇦🇫", "zimbabwe": "🇿🇼",
         "ireland": "🇮🇪", "west indies": "🌴"}


def _flag(team):
    return FLAGS.get(re.sub(r"\s+women$", "", team.lower()), "🏏")


def preview_caption(m, start, hashtags):
    teams = (m.get("teams") or ["Team 1", "Team 2"])[:2]
    ist = start + timedelta(hours=5, minutes=30)
    lines = [f"🏟️ 𝗠𝗔𝗧𝗖𝗛 𝗗𝗔𝗬 | {m.get('name', '')}", "",
             f"🕐 Starts {ist:%I:%M %p} IST" + (f"\n📍 {m['venue']}" if m.get("venue") else ""), "",
             f"Who will win today? {_flag(teams[0])} {teams[0]} or {_flag(teams[1])} {teams[1]}",
             f"आज कौन जीतेगा? {teams[0]} या {teams[1]}", "", " ".join(hashtags)]
    return "\n".join(lines)


def find_event(matches, state, cfg, now=None):
    """Most important new event across matches, or None. Returns (match, event)."""
    now = now or datetime.now(timezone.utc)
    st = state.setdefault("scores", {})
    events = []
    for m in matches:
        mid = m.get("id")
        if not mid or not m.get("matchStarted") or not interesting(m, cfg):
            continue
        status = (m.get("status") or "").lower()
        if "not started" in status or "starts at" in status or not (m.get("score") or []):
            continue
        s = st.get(mid, {})
        mtype = (m.get("matchType") or "").lower()
        if m.get("matchEnded") and not s.get("result") and _too_old(m, mtype, now):
            st.setdefault(mid, {})["result"] = True  # finished long ago: never post it
            continue
        if m.get("matchEnded"):
            if not s.get("result") and re.search(r"won|draw|tied|no result|abandon", status):
                events.append((0, m, "RESULT"))
            continue
        n_inn = len(m.get("score") or [])
        if mtype in ("t20", "odi", "t10") and n_inn >= 2 and not s.get("break"):
            events.append((1, m, "INNINGS BREAK"))
            continue
        day = (now + timedelta(hours=5, minutes=30)).strftime("%Y-%m-%d")
        if mtype == "test" and "stumps" in status and s.get("stumps") != day:
            if priority(m, cfg) or "STUMPS" in cfg.get("others_events", ["RESULT", "INNINGS BREAK", "STUMPS"]):
                events.append((2, m, "STUMPS"))
            else:
                st.setdefault(mid, {})["stumps"] = day  # low-interest match: no day-by-day cards
            continue
        if priority(m, cfg) and s.get("live_n", 0) < cfg.get("max_live_per_match", 3):
            last = s.get("live_t")
            gap = cfg.get("live_every_minutes", 90) * 60
            if not last or (now - datetime.fromisoformat(last)).total_seconds() >= gap:
                events.append((3, m, "LIVE"))
    if not events:
        return None
    events.sort(key=lambda e: e[0])
    return events[0][1], events[0][2]


def mark_posted(m, event, state, now=None):
    now = now or datetime.now(timezone.utc)
    s = state.setdefault("scores", {}).setdefault(m["id"], {})
    if event == "RESULT":
        s["result"] = True
    elif event == "INNINGS BREAK":
        s["break"] = True
        s["live_t"] = now.isoformat(timespec="seconds")  # next LIVE card an hour later, not right away
    elif event == "STUMPS":
        s["stumps"] = (now + timedelta(hours=5, minutes=30)).strftime("%Y-%m-%d")
        s["live_t"] = now.isoformat(timespec="seconds")
    elif event == "LIVE":
        s["live_n"] = s.get("live_n", 0) + 1
        s["live_t"] = now.isoformat(timespec="seconds")
    # keep state small: forget matches older than ~10 days
    sc = state["scores"]
    if len(sc) > 80:
        for k in list(sc)[:-80]:
            sc.pop(k, None)


def display_status(m, event):
    """Status line for the scorecard; replaces stale toss lines with the current run rate."""
    status = (m.get("status") or "").strip()
    if event in ("LIVE", "INNINGS BREAK") and re.search(r"opt to|elected to|won the toss|chose to", status, re.I):
        inns = m.get("score") or []
        if inns:
            cur = inns[-1]
            o = cur.get("o") or 0
            whole, part = int(o), round((o - int(o)) * 10)
            balls = whole * 6 + part
            if balls and cur.get("r") is not None:
                team = next((t for t in (m.get("teams") or []) if (cur.get("inning") or "").lower().startswith(t.lower())), "")
                rr = cur["r"] * 6 / balls
                return f"{team} batting • Run rate {rr:.2f}".strip(" •")
    return status


EVENT_STYLE = {
    "LIVE": ("🔴", "𝗟𝗜𝗩𝗘"),
    "INNINGS BREAK": ("⏸️", "𝗜𝗡𝗡𝗜𝗡𝗚𝗦 𝗕𝗥𝗘𝗔𝗞"),
    "STUMPS": ("🌙", "𝗦𝗧𝗨𝗠𝗣𝗦"),
    "RESULT": ("🏆", "𝗥𝗘𝗦𝗨𝗟𝗧"),
}


def caption(m, event, hashtags):
    icon, label = EVENT_STYLE[event]
    lines = [f"{icon} {label} | {m.get('name', '')}", ""]
    for team, inns in team_scores(m).items():
        sc = score_text(inns)
        if sc:
            ov = last_overs(inns)
            lines.append(f"🏏 {team}: {sc}" + (f" ({ov})" if ov else ""))
        else:
            lines.append(f"🏏 {team}: yet to bat")
    status = display_status(m, event)
    if status:
        lines += ["", ("✅ " if event == "RESULT" else "📢 ") + status]
    if m.get("venue"):
        lines.append(f"📍 {m['venue']}")
    lines += ["", " ".join(hashtags)]
    return "\n".join(lines).strip()


def score_hashtags(m):
    """#CricketFeverZone #INDvAUS #IPL ... from the teams and series of this match."""
    import seo
    names = [short_name(m, t) for t in (m.get("teams") or [])[:2]]
    vs = f"#{names[0]}v{names[1]}" if len(names) == 2 and all(n.isalpha() for n in names) else None
    if names and "IND" in names and vs:
        other = next(n for n in names if n != "IND")
        vs = f"#INDv{other}"
    text = " ".join([m.get("name") or ""] + list(m.get("teams") or []))
    tags = seo.hashtags(text, extra=[vs] if vs else [], limit=5)
    if "#LiveScore" not in tags and len(tags) < 5:
        tags.append("#LiveScore")
    return tags


def remember_schedule(matches, state, cfg):
    """Keep what we need to decide when to call the API next (followed matches live or starting soon)."""
    now = datetime.now(timezone.utc)
    live, starts = [], []
    for m in matches:
        if not interesting(m, cfg):
            continue
        if m.get("matchStarted") and not m.get("matchEnded"):
            live.append(m.get("id"))
        elif not m.get("matchStarted"):
            try:
                t = datetime.fromisoformat((m.get("dateTimeGMT") or "").replace("Z", "")).replace(tzinfo=timezone.utc)
                if t > now:
                    starts.append(t.isoformat())
            except ValueError:
                pass
    state["score_sched"] = {"fetched": now.isoformat(timespec="seconds"), "live": len(live),
                            "starts": sorted(starts)[:20]}


def should_fetch(state, cfg):
    """Call the API only when it can matter: a followed match is live / starts within 5 h, or hourly."""
    sc = state.get("score_sched")
    if not sc:
        return True
    now = datetime.now(timezone.utc)
    last = datetime.fromisoformat(sc["fetched"])
    mins = (now - last).total_seconds() / 60
    if mins >= cfg.get("idle_refresh_minutes", 60):
        return True
    if sc.get("live"):
        return mins >= cfg.get("live_refresh_minutes", 9)
    for t in sc.get("starts", []):
        ahead = (datetime.fromisoformat(t) - now).total_seconds() / 3600
        if -0.5 <= ahead <= 5:
            return mins >= cfg.get("live_refresh_minutes", 9)
    return False
