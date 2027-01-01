#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""A small, patient GitHub client (REST + GraphQL) for read-only harvesting of public data

The token comes from `gh auth token` and is never printed or written. Every request is serial, paused after every
attempt (success or failure), bounded in retries, and stops early enough to leave FLOOR calls of the hourly budget
for whatever else uses the same login.

Imported by harvest_github.py; not run by itself. Needs the `gh` command-line tool, signed in (`gh auth status`).
Standard library only.
"""
import json
import re
import subprocess
import time
import urllib.error
import urllib.request

API = "https://api.github.com"
UA = "bitcoin-dev-activity (python-urllib)"


class PaginationLimit(Exception):
    """HTTP 422: the list endpoint refuses deeper pages; narrow the window and start over"""


class Gone(Exception):
    """HTTP 404 / 410 / 451"""


class GitHub:
    def __init__(self, log=print, floor=400, pause=0.15, max_tries=8):
        self.log, self.floor, self.pause, self.max_tries = log, floor, pause, max_tries
        tok = subprocess.run(["gh", "auth", "token"], capture_output=True, text=True).stdout.strip()
        if not tok:
            raise SystemExit("no GitHub token: `gh auth status`")
        self._auth = "Bearer " + tok
        self.calls = 0
        self.remaining = {}

    # -- transport ---------------------------------------------------------------------------------------------
    def _send(self, url, body=None):
        headers = {"Authorization": self._auth, "User-Agent": UA, "Accept": "application/vnd.github+json",
                   "X-GitHub-Api-Version": "2022-11-28"}
        data = None
        if body is not None:
            data = json.dumps(body).encode()
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(url, data=data, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=90) as r:
                return r.status, dict((k.lower(), v) for k, v in r.headers.items()), r.read()
        except urllib.error.HTTPError as e:
            return e.code, dict((k.lower(), v) for k, v in e.headers.items()), e.read()

    def _budget(self, h, kind):
        """sleep through the reset when the hourly budget is down to the floor"""
        try:
            rem, reset = int(h.get("x-ratelimit-remaining", "")), int(h.get("x-ratelimit-reset", ""))
        except ValueError:
            return
        self.remaining[kind] = rem
        if rem <= self.floor:
            wait = max(5, reset - time.time() + 5)
            self.log(f"{kind} budget at {rem} (floor {self.floor}); sleeping {wait:.0f}s to the reset")
            time.sleep(wait)

    def _call(self, url, body=None, kind="rest", tries=None):
        last = None
        for attempt in range(1, (tries or self.max_tries) + 1):
            try:
                status, h, raw = self._send(url, body)
            except Exception as e:  # network, timeout
                last = f"{type(e).__name__}: {e}"
                wait = min(120, 2.0 * 2 ** attempt)
                self.log(f"{last} on {url[:120]}; attempt {attempt}; sleeping {wait:.0f}s")
                time.sleep(wait)
                continue
            self.calls += 1
            time.sleep(self.pause)
            text = raw.decode("utf-8", "replace")
            if status == 200:
                self._budget(h, kind)
                return h, json.loads(text)
            last = f"HTTP {status}: {text[:200]}"
            if status == 422 and "pagination is limited" in text:
                raise PaginationLimit(url)
            if status in (404, 410, 451):
                raise Gone(f"{status} {url}")
            if status in (403, 429):
                ra = h.get("retry-after")
                if ra and ra.isdigit():
                    wait = int(ra) + 2
                elif h.get("x-ratelimit-remaining") == "0":
                    wait = max(5, int(h.get("x-ratelimit-reset", "0")) - time.time() + 5)
                else:  # secondary limit without a hint
                    wait = 60 * attempt
            elif status >= 500:
                wait = min(120, 2.0 * 2 ** attempt)
            else:
                raise RuntimeError(f"{last} on {url}")
            self.log(f"{last[:160]} on {url[:120]}; attempt {attempt}; sleeping {wait:.0f}s")
            time.sleep(wait)
        raise RuntimeError(f"giving up on {url}: {last}")

    # -- REST --------------------------------------------------------------------------------------------------
    def rest(self, path_or_url):
        """GET one page; returns (json, next_url or None)"""
        url = path_or_url if path_or_url.startswith("http") else f"{API}/{path_or_url.lstrip('/')}"
        h, data = self._call(url)
        m = re.search(r'<([^>]+)>;\s*rel="next"', h.get("link", ""))
        return data, (m.group(1) if m else None)

    # -- GraphQL -----------------------------------------------------------------------------------------------
    def graphql(self, query, variables):
        """POST one query; returns data. Raises TimeoutError on GitHub's own time-outs so the caller can shrink the page"""
        last = None
        for attempt in range(1, self.max_tries + 1):
            try:
                # three tries only: a page GitHub cannot build in time (HTTP 502 / 504) will not build on the eighth try
                # either, and the caller's answer is a smaller page
                _, d = self._call(f"{API}/graphql", {"query": query, "variables": variables}, kind="graphql", tries=3)
            except RuntimeError as e:
                if "HTTP 50" in str(e) or "IncompleteRead" in str(e) or "timed out" in str(e):
                    raise TimeoutError(str(e)[:200])
                raise
            errs = d.get("errors") or []
            if not errs:
                return d["data"]
            last = "; ".join(str(e.get("type") or "") + " " + str(e.get("message"))[:140] for e in errs[:3])
            if any(e.get("type") == "RATE_LIMITED" for e in errs):
                self.log(f"graphql rate limited; sleeping 300s ({last})")
                time.sleep(300)
                continue
            if any(e.get("type") == "NOT_FOUND" for e in errs):
                raise Gone(last)
            if any("timeout" in str(e.get("message", "")).lower() or "something went wrong" in str(e.get("message", "")).lower()
                   for e in errs):
                raise TimeoutError(last)
            raise RuntimeError(f"graphql: {last}")
        raise RuntimeError(f"graphql gave up: {last}")
