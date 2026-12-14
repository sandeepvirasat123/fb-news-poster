"""
Post performance for CricketFeverZone (needs pages_read_engagement).
Reads the Page's recent posts + reels and their reactions / comments / shares,
groups them by type, hour and language, and saves analytics.json.
"""

import json
import os
import re
import urllib.parse
import urllib.request
from collections import defaultdict
from datetime import datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))


def _get(url):
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "CFZ"}), timeout=60) as r:
        return json.loads(r.read())


def classify(msg, log_kinds, pid):
    m = msg or ""
    if pid in log_kinds:
        return log_kinds[pid]
    if re.search(r"𝗟𝗜𝗩𝗘|𝗥𝗘𝗦𝗨𝗟𝗧|𝗜𝗡𝗡𝗜𝗡𝗚𝗦|𝗦𝗧𝗨𝗠𝗣𝗦", m):
        return "scorecard"
    if re.search(r"𝗗𝗜𝗗 𝗬𝗢𝗨 𝗞𝗡𝗢𝗪|𝗙𝗔𝗡 𝗤𝗨𝗘𝗦𝗧𝗜𝗢𝗡|𝗬𝗢𝗨𝗥 𝗣𝗜𝗖𝗞|𝗙𝗔𝗡𝗦,", m):
        return "fan post"
    return "news"


def collect(graph, page_id, token, state, limit=150, log=print):
    kinds = {}
    for e in state.get("log", []):
        if e.get("post_id"):
            kinds[e["post_id"]] = "scorecard" if e.get("score") else "fan post" if e.get("filler") else "news"
    fields = ("id,created_time,message,status_type,"
              "reactions.summary(total_count).limit(0),comments.summary(total_count).limit(0),shares")
    url = f"{graph}/{page_id}/posts?" + urllib.parse.urlencode({"fields": fields, "limit": 50, "access_token": token})
    posts = []
    while url and len(posts) < limit:
        d = _get(url)
        posts += d.get("data", [])
        url = (d.get("paging") or {}).get("next")
    rows = []
    for p in posts:
        r = (p.get("reactions") or {}).get("summary", {}).get("total_count", 0)
        c = (p.get("comments") or {}).get("summary", {}).get("total_count", 0)
        s = (p.get("shares") or {}).get("count", 0)
        t = datetime.fromisoformat(p["created_time"].replace("+0000", "+00:00")) + timedelta(hours=5, minutes=30)
        msg = p.get("message") or ""
        kind = classify(msg, kinds, p["id"])
        if p.get("status_type") == "added_video":
            kind = "reel/video"
        rows.append({"id": p["id"], "ist": t.strftime("%Y-%m-%d %H:%M"), "hour": t.hour, "kind": kind,
                     "hindi": bool(re.search(r"[ऀ-ॿ]", msg[:200])),
                     "reactions": r, "comments": c, "shares": s, "score": r + 2 * c + 3 * s,
                     "text": msg.split("\n")[0][:90]})
    page = _get(f"{graph}/{page_id}?" + urllib.parse.urlencode(
        {"fields": "name,followers_count,fan_count", "access_token": token}))
    return page, rows


def summarise(page, rows):
    def agg(key):
        g = defaultdict(list)
        for r in rows:
            g[key(r)].append(r["score"])
        return {k: {"posts": len(v), "avg_engagement": round(sum(v) / len(v), 2)} for k, v in sorted(g.items(), key=lambda x: str(x[0]))}
    slot = lambda r: "07-12" if r["hour"] < 12 else "12-18" if r["hour"] < 18 else "18-24" if r["hour"] >= 7 else "00-07"
    return {
        "page": page,
        "posts_analysed": len(rows),
        "by_type": agg(lambda r: r["kind"]),
        "by_time_ist": agg(slot),
        "by_language": agg(lambda r: "Hindi" if r["hindi"] else "English"),
        "totals": {k: sum(r[k] for r in rows) for k in ("reactions", "comments", "shares")},
        "top_posts": sorted(rows, key=lambda r: -r["score"])[:10],
        "zero_engagement_share": round(sum(1 for r in rows if r["score"] == 0) / max(1, len(rows)), 2),
        "rows": rows,
    }
