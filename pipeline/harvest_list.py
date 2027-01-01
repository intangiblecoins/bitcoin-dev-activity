#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""The bitcoin-dev mailing list (2011-), from the public-inbox mirror at gnusha.org

    harvest_list.py clone     # git clone --mirror, or fetch if it is there (the archive's own page invites mirroring)
    harvest_list.py parse     # every message -> LISTS/bitcoindev.jsonl.gz (one row per message)
    harvest_list.py           # both steps

The mirror is a git repository with one file per message. The parser reads headers and the plain-text body. Sender
names and addresses stay in the rows, in the work directory, for counting distinct senders; no later step prints or
publishes them. Messages are data and are never executed.

Needs the `git` command-line tool. Standard library only.
"""
import email
import email.policy
import email.utils
import re
import subprocess
import sys
from datetime import timezone

sys.path.insert(0, str(__import__('pathlib').Path(__file__).resolve().parent))  # the sibling modules import under `python -I` too

from common import LISTS, Log, append_gz, ensure_dirs

URL = "https://gnusha.org/pi/bitcoindev"
REPO = LISTS / "bitcoindev.git"
log = Log("harvest_list")
PREFIX = re.compile(r"^\s*((re|fwd?|aw|sv)\s*:\s*|\[(bitcoin-dev(elopment)?|bitcoindev)\]\s*)+", re.I)


def clone():
    if REPO.exists():
        r = subprocess.run(["git", "fetch", "--quiet", "--prune", "origin"], cwd=REPO, capture_output=True)
    else:
        r = subprocess.run(["git", "clone", "--quiet", "--mirror", URL, str(REPO)], capture_output=True)
    log("clone/fetch " + ("ok" if r.returncode == 0 else "FAILED " + r.stderr.decode()[-200:]))
    return r.returncode == 0


def body_text(msg):
    part = msg.get_body(preferencelist=("plain",)) if msg.is_multipart() else msg
    if part is None or part.get_content_maintype() != "text":
        return ""
    try:
        return part.get_content()
    except Exception:
        raw = part.get_payload(decode=True) or b""
        return raw.decode("utf-8", "replace")


def own_text(text):
    """the sender's own words: quoted lines, the signature and the list footer dropped"""
    out = []
    for line in text.splitlines():
        if line.startswith(">") or re.match(r"^On .{10,120} wrote:\s*$", line):
            continue
        if line.strip() in ("--", "-- ") or line.startswith("_______________________________________________") \
                or line.startswith("You received this message because you are subscribed"):
            break
        out.append(line)
    return "\n".join(out).strip()


def parse():
    ref = subprocess.run(["git", "for-each-ref", "--format=%(refname)", "refs/heads"], cwd=REPO, capture_output=True,
                         text=True).stdout.split()[0]
    blobs = [l.split()[2] for l in subprocess.run(["git", "ls-tree", "-r", ref], cwd=REPO, capture_output=True,
                                                   text=True).stdout.splitlines()]
    ids = LISTS / "bitcoindev.blobs.txt"  # a file, not a pipe: writing 25,000 ids into a pipe while git fills the other one deadlocks
    ids.write_text("\n".join(blobs) + "\n")
    p = subprocess.Popen(["git", "cat-file", "--batch"], cwd=REPO, stdin=open(ids, "rb"), stdout=subprocess.PIPE)
    rows, bad = [], 0
    for _ in blobs:
        head = p.stdout.readline().split()
        raw = p.stdout.read(int(head[2]))
        p.stdout.read(1)
        try:
            m = email.message_from_bytes(raw, policy=email.policy.default)
            name, addr = email.utils.parseaddr(str(m.get("From", "")))
            dt = email.utils.parsedate_to_datetime(str(m.get("Date")))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            text = body_text(m)
            mine = own_text(text)
            subj = " ".join(str(m.get("Subject", "")).split())
            refs = str(m.get("References", "")).split()
            rows.append({"mid": str(m.get("Message-ID", "")).strip(), "date": dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                         "from_name": name.strip().strip('"'), "from_addr": addr.lower(), "subject": subj,
                         "thread_subject": PREFIX.sub("", subj).strip().lower(),
                         "in_reply_to": str(m.get("In-Reply-To", "")).strip() or None,
                         "root": refs[0] if refs else None, "chars": len(text), "own_chars": len(mine),
                         "text": mine[:20000]})
        except Exception:
            bad += 1
    p.wait()
    path = LISTS / "bitcoindev.jsonl.gz"
    tmp = LISTS / "bitcoindev.jsonl.gz.tmp"
    tmp.unlink(missing_ok=True)
    for i in range(0, len(rows), 5000):
        append_gz(tmp, rows[i:i + 5000])
    tmp.replace(path)
    log(f"parse: {len(rows):,} messages, {bad} unreadable, {min(r['date'] for r in rows)[:10]} to {max(r['date'] for r in rows)[:10]}")


if __name__ == "__main__":
    ensure_dirs()
    for step in sys.argv[1:] or ["clone", "parse"]:
        {"clone": clone, "parse": parse}[step]()
