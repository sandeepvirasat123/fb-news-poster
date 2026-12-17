"""Merge two copies of posted.json after two bot runs overlapped (used by the workflow's save step)."""
import json
import sys


def merge(a, b):
    if isinstance(a, dict) and isinstance(b, dict):
        out = dict(b)
        for k, v in a.items():
            out[k] = merge(v, b[k]) if k in b else v
        return out
    if isinstance(a, list) and isinstance(b, list):
        seen, out = set(), []
        for x in b + a:
            key = json.dumps(x, sort_keys=True, ensure_ascii=False)
            if key not in seen:
                seen.add(key)
                out.append(x)
        if out and all(isinstance(x, dict) and "t" in x for x in out):
            out.sort(key=lambda x: x["t"])
        return out
    return a  # ours wins for single values


ours, theirs, dest = sys.argv[1:4]
m = merge(json.load(open(ours, encoding="utf-8")), json.load(open(theirs, encoding="utf-8")))
json.dump(m, open(dest, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
