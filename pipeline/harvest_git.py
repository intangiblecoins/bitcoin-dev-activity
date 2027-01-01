#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Git history: a bare mirror of every registry repository, then one row per commit and one per file it touched.

    harvest_git.py clone   [--repo owner/name ...]     # clone what is missing, fetch what is there (branches + tags)
    harvest_git.py extract [--repo owner/name ...]     # default branch -> RAW/<slug>/commits.jsonl.gz, commit_files.jsonl.gz, tags.jsonl.gz
    harvest_git.py both    [--repo owner/name ...]     # clone, then extract

A repository that carries a registered upstream's history borrows its objects while cloning, then stands alone.
Commit e-mail addresses stay in RAW, in the work directory, for matching one person's identities; no later step
prints or publishes them.

Needs the `git` command-line tool. Standard library only.
"""
import argparse
import os
import re
import shutil
import subprocess
import sys

sys.path.insert(0, str(__import__('pathlib').Path(__file__).resolve().parent))  # the sibling modules import under `python -I` too

from common import GIT, RAW, Log, append_gz, ensure_dirs, now_iso, save_json
from repos import REGISTRY, slug

ENV = {**os.environ, "GIT_TERMINAL_PROMPT": "0"}
REFSPECS = ["+refs/heads/*:refs/heads/*", "+refs/tags/*:refs/tags/*"]
RENAME = re.compile(r"\{([^{}]*) => ([^{}]*)\}")


def git(args, cwd=None, check=True, timeout=None):
    return subprocess.run(["git", *args], cwd=cwd, env=ENV, capture_output=True, check=check, timeout=timeout)


def clone(repo, fork_of, log):
    dest = GIT / f"{slug(repo)}.git"
    url = f"https://github.com/{repo}.git"
    if dest.exists():
        r = git(["fetch", "--quiet", "--prune", "--force", url, *REFSPECS], cwd=dest, check=False, timeout=3600)
        log(f"{repo}: fetched" if r.returncode == 0 else f"{repo}: FETCH FAILED {r.stderr.decode()[-200:]}")
        return r.returncode == 0
    args = ["clone", "--quiet", "--bare"]
    ref = GIT / f"{slug(fork_of)}.git" if fork_of else None
    if ref and ref.exists():
        args += ["--reference", str(ref), "--dissociate"]
    tmp = GIT / f"{slug(repo)}.git.partial"
    if tmp.exists():
        shutil.rmtree(tmp)  # what an interrupted clone left behind
    r = git([*args, url, str(tmp)], check=False, timeout=7200)
    if r.returncode != 0:
        log(f"{repo}: CLONE FAILED {r.stderr.decode()[-300:]}")
        return False
    tmp.rename(dest)
    n = git(["rev-list", "--count", "HEAD"], cwd=dest, check=False).stdout.decode().strip()
    log(f"{repo}: cloned, {n} commits on the default branch")
    return True


def new_path(p):
    """`src/{old => new}/f.cpp` and `old => new` -> the new path"""
    if " => " not in p:
        return p
    p = RENAME.sub(lambda m: m.group(2), p)
    if " => " in p:
        p = p.split(" => ", 1)[1]
    return p.replace("//", "/")


def extract(repo, log):
    src = GIT / f"{slug(repo)}.git"
    if not src.exists():
        log(f"{repo}: no mirror, skipped")
        return False
    out = RAW / slug(repo)
    out.mkdir(parents=True, exist_ok=True)
    fmt = "%x1e%H%x1f%P%x1f%an%x1f%ae%x1f%aI%x1f%cn%x1f%ce%x1f%cI%x1f%B%x1d"
    p = subprocess.Popen(["git", "log", "HEAD", "--numstat", "-M", f"--format={fmt}"], cwd=src, env=ENV,
                         stdout=subprocess.PIPE)
    data = p.stdout.read().decode("utf-8", "replace")
    if p.wait() != 0:
        log(f"{repo}: git log failed")
        return False
    commits, files = [], []
    for rec in data.split("\x1e")[1:]:
        head, _, stat = rec.partition("\x1d")
        f = head.split("\x1f", 8)
        sha, parents, body = f[0], f[1].split(), f[8]
        subject, _, rest = body.partition("\n")
        commits.append({"sha": sha, "parents": len(parents), "first_parent": parents[0] if parents else None,
                        "an": f[2], "ae": f[3].lower(), "at": f[4], "cn": f[5], "ce": f[6].lower(), "ct": f[7],
                        "subject": subject.strip(), "body": rest.strip()})
        for line in stat.splitlines():
            parts = line.split("\t")
            if len(parts) != 3:
                continue
            a, d, path = parts
            files.append({"sha": sha, "path": new_path(path), "add": None if a == "-" else int(a),
                          "del": None if d == "-" else int(d)})
    tags = []
    r = git(["for-each-ref", "refs/tags", "--format=%(refname:short)%09%(objecttype)%09%(creatordate:iso-strict)%09%(*objectname)%09%(objectname)"],
            cwd=src, check=False)
    for line in r.stdout.decode("utf-8", "replace").splitlines():
        name, typ, when, peeled, obj = (line.split("\t") + [""] * 5)[:5]
        tags.append({"tag": name, "annotated": typ == "tag", "date": when, "commit": peeled or obj})
    for name, rows in (("commits", commits), ("commit_files", files), ("tags", tags)):
        path = out / f"{name}.jsonl.gz"
        tmp = out / f"{name}.jsonl.gz.tmp"
        tmp.unlink(missing_ok=True)
        for i in range(0, len(rows), 50000):
            append_gz(tmp, rows[i:i + 50000])
        if rows:
            tmp.replace(path)
        else:
            path.unlink(missing_ok=True)  # no rows, no file: an empty file is not a gzip stream
    head = git(["rev-parse", "HEAD"], cwd=src).stdout.decode().strip()
    branch = git(["symbolic-ref", "--short", "HEAD"], cwd=src, check=False).stdout.decode().strip()
    save_json(out / "git.json", {"head": head, "branch": branch, "commits": len(commits), "files": len(files),
                                 "tags": len(tags), "extracted_at": now_iso()})
    log(f"{repo}: {len(commits):,} commits, {len(files):,} file rows, {len(tags)} tags ({branch} @ {head[:10]})")
    return True


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("step", choices=["clone", "extract", "both"])
    ap.add_argument("--repo", nargs="*")
    a = ap.parse_args()
    ensure_dirs()
    log = Log("harvest_git")
    rows = [r for r in REGISTRY if not a.repo or r[0] in a.repo]
    # upstreams first, so a fork can borrow
    rows.sort(key=lambda r: (r[3] in {x[0] for x in REGISTRY}, REGISTRY.index(r)))
    bad = []
    for repo, _tier, _group, fork_of in rows:
        try:
            ok = True
            if a.step in ("clone", "both"):
                ok = clone(repo, fork_of, log)
            if ok and a.step in ("extract", "both"):
                ok = extract(repo, log)
            if not ok:
                bad.append(repo)
        except Exception as e:
            bad.append(repo)
            log(f"{repo}: FAILED {type(e).__name__}: {str(e)[:300]}")
    log(f"== git {a.step} end: {len(rows) - len(bad)} ok, {len(bad)} failed {bad}")
    sys.exit(1 if bad else 0)
