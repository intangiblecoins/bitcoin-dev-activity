#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Delving Bitcoin (delvingbitcoin.org): every public topic and post, through the public Discourse JSON API (no login)

    harvest_delving.py topics      # the topic list, newest activity first -> DELVING/topics.json
    harvest_delving.py posts       # each topic with all of its posts -> DELVING/topics/<id>.json (skips unchanged topics)
    harvest_delving.py flatten     # -> DELVING/posts.jsonl.gz (one row per post) + DELVING/topics_flat.jsonl.gz
    harvest_delving.py             # all three steps

Requests are serial and throttled, with bounded retries and a pause after every attempt. Downloads are data and are
never executed.

Standard library only.
"""
import html
import json
import re
import sys
import time
import urllib.error
import urllib.request

sys.path.insert(0, str(__import__('pathlib').Path(__file__).resolve().parent))  # the sibling modules import under `python -I` too

from common import DELVING, Log, append_gz, ensure_dirs, load_json, save_json

BASE = "https://delvingbitcoin.org"
UA = "Mozilla/5.0 (research-reader)"
PAUSE = 0.7
MAX_TRIES = 6
log = Log("harvest_delving")


def get(url, pause=PAUSE, tries=MAX_TRIES):
    last = None
    for attempt in range(1, tries + 1):
        req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=40) as r:
                body = r.read()
            time.sleep(pause)
            return json.loads(body)
        except urllib.error.HTTPError as e:
            last = e
            wait = pause * (2 ** attempt)
            if e.code == 429:
                ra = e.headers.get("Retry-After")
                wait = max(wait, float(ra) if ra and ra.replace(".", "").isdigit() else 10.0, 15.0 * attempt)
            elif e.code in (400, 403, 404, 410):
                time.sleep(pause)
                return {"_http_error": e.code}
            log(f"HTTP {e.code} on {url}; attempt {attempt}; sleeping {wait:.1f}s")
            time.sleep(wait)
        except Exception as e:
            last = e
            wait = pause * (2 ** attempt)
            log(f"{type(e).__name__} on {url}: {e}; attempt {attempt}; sleeping {wait:.1f}s")
            time.sleep(wait)
    raise RuntimeError(f"giving up on {url}: {last}")


def topics():
    cats = {c["id"]: c["name"] for c in get(f"{BASE}/categories.json").get("category_list", {}).get("categories", [])}
    out, page = {}, 0
    while page < 400:
        d = get(f"{BASE}/latest.json?no_definitions=true&page={page}")
        ts = d.get("topic_list", {}).get("topics", [])
        if not ts:
            break
        for t in ts:
            out[t["id"]] = {"id": t["id"], "title": t.get("title"), "created_at": t.get("created_at"),
                            "last_posted_at": t.get("last_posted_at"), "posts_count": t.get("posts_count"),
                            "views": t.get("views"), "like_count": t.get("like_count"),
                            "category": cats.get(t.get("category_id"), t.get("category_id")),
                            "tags": [x["name"] if isinstance(x, dict) else x for x in (t.get("tags") or [])]}
        page += 1
    save_json(DELVING / "topics.json", sorted(out.values(), key=lambda t: t["id"]))
    log(f"topics: {len(out)} over {page} pages")


def fetch_topic(t):
    dest = DELVING / "topics" / f"{t['id']}.json"
    if dest.exists():
        old = load_json(dest)
        if old.get("_last_posted_at") == t.get("last_posted_at") and not old.get("_missing_post_ids"):
            return 0
    d = get(f"{BASE}/t/{t['id']}.json")
    if "_http_error" in d:
        log(f"topic {t['id']}: HTTP {d['_http_error']}")
        return 0
    stream = d["post_stream"]["stream"]
    have = {p["id"]: p for p in d["post_stream"]["posts"]}
    missing = [pid for pid in stream if pid not in have]
    for i in range(0, len(missing), 20):
        qs = "&".join(f"post_ids[]={pid}" for pid in missing[i:i + 20])
        dd = get(f"{BASE}/t/{t['id']}/posts.json?{qs}")
        for p in dd.get("post_stream", {}).get("posts", []):
            have[p["id"]] = p
    d["post_stream"]["posts"] = [have[pid] for pid in stream if pid in have]
    d["_fetched_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    d["_last_posted_at"] = t.get("last_posted_at")
    d["_missing_post_ids"] = [pid for pid in stream if pid not in have]
    save_json(dest, d)
    return len(d["post_stream"]["posts"])


def posts():
    ts = load_json(DELVING / "topics.json", [])
    (DELVING / "topics").mkdir(parents=True, exist_ok=True)
    n = 0
    for i, t in enumerate(ts):
        n += fetch_topic(t)
        if (i + 1) % 100 == 0:
            log(f"posts: {i + 1}/{len(ts)} topics, {n:,} posts fetched this run")
    log(f"posts: done, {len(ts)} topics, {n:,} posts fetched this run")


TAG = re.compile(r"<[^>]+>")


def flatten():
    ts = {t["id"]: t for t in load_json(DELVING / "topics.json", [])}
    rows, trows = [], []
    for f in sorted((DELVING / "topics").glob("*.json"), key=lambda p: int(p.stem)):
        d = json.loads(f.read_text())
        t = ts.get(d["id"], {})
        trows.append({"topic": d["id"], "title": d.get("title"), "created_at": d.get("created_at"),
                      "category": t.get("category"), "tags": t.get("tags") or [], "views": d.get("views"),
                      "posts": len(d["post_stream"]["posts"]), "missing": len(d.get("_missing_post_ids") or [])})
        for p in d["post_stream"]["posts"]:
            text = html.unescape(TAG.sub(" ", p.get("cooked") or ""))
            likes = sum(a.get("count", 0) for a in (p.get("actions_summary") or []) if a.get("id") == 2)
            rows.append({"id": p["id"], "topic": d["id"], "n": p.get("post_number"), "user": p.get("username"),
                         "created_at": p.get("created_at"), "reply_to": p.get("reply_to_post_number"),
                         "likes": likes, "reactions": p.get("reaction_users_count") or 0,
                         "chars": len(text), "text": " ".join(text.split())})
    for name, data in (("posts", rows), ("topics_flat", trows)):
        path = DELVING / f"{name}.jsonl.gz"
        path.unlink(missing_ok=True)
        for i in range(0, len(data), 20000):
            append_gz(path, data[i:i + 20000])
    log(f"flatten: {len(trows)} topics, {len(rows):,} posts")


if __name__ == "__main__":
    ensure_dirs()
    for step in sys.argv[1:] or ["topics", "posts", "flatten"]:
        {"topics": topics, "posts": posts, "flatten": flatten}[step]()
