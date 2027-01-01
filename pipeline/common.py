#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Paths and small file helpers shared by the harvesters and the analysis.

Everything harvested lives in one work directory, outside version control: the folder named by the environment
variable DEV_ACTIVITY_ROOT, or work/ at the top of this tree when it is not set.
  git/    bare mirrors, one per repository       raw/      GitHub API rows, <owner>__<name>/<stream>.jsonl.gz
  lists/  the bitcoin-dev public-inbox mirror    delving/  Delving Bitcoin topics and posts
  logs/   one log per script                     db/       the DuckDB file the analysis reads

This module is imported by the other scripts and is not run by itself. Standard library only.
"""
import gzip
import json
import os
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
TREE = HERE.parent
ROOT = Path(os.environ.get("DEV_ACTIVITY_ROOT") or TREE / "work")
GIT, RAW, LISTS, DELVING, LOGS, DB = (ROOT / d for d in ("git", "raw", "lists", "delving", "logs", "db"))
DB_FILE = DB / "activity.duckdb"


def ensure_dirs():
    for d in (GIT, RAW, LISTS, DELVING, LOGS, DB):
        d.mkdir(parents=True, exist_ok=True)


def now_iso():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


class Log:
    """one line per event, to the terminal and to LOGS/<name>.log"""

    def __init__(self, name):
        LOGS.mkdir(parents=True, exist_ok=True)
        self.path = LOGS / f"{name}.log"

    def __call__(self, msg):
        line = f"{now_iso()} {msg}"
        print(line, flush=True)
        with open(self.path, "a") as f:
            f.write(line + "\n")


def append_gz(path, rows):
    """append rows as one gzip member (concatenated members read back as one stream); returns the row count"""
    data = "".join(json.dumps(r, ensure_ascii=False, separators=(",", ":")) + "\n" for r in rows).encode()
    if not data:
        return 0
    path.parent.mkdir(parents=True, exist_ok=True)
    blob = gzip.compress(data, 6)
    with open(path, "ab") as f:
        f.write(blob)
    return len(rows)


def read_gz(path):
    if not Path(path).exists():
        return
    with gzip.open(path, "rt", encoding="utf-8") as f:
        for line in f:
            if line.strip():
                yield json.loads(line)


def load_json(path, default=None):
    try:
        return json.loads(Path(path).read_text())
    except FileNotFoundError:
        return {} if default is None else default


def save_json(path, obj):
    """compute first, write last, then rename"""
    data = json.dumps(obj, ensure_ascii=False, indent=1, sort_keys=True)
    tmp = Path(str(path) + ".tmp")
    tmp.parent.mkdir(parents=True, exist_ok=True)
    tmp.write_text(data)
    tmp.replace(path)
