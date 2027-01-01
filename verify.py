#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Check everything in this repository that can be checked without the harvest. Standard library only.

    python3 verify.py            # exit 0 = every check passed
    python3 verify.py --figures  # also print the figures the README quotes

  1. data/SHA256SUMS matches every data file, and names every data file.
  2. No table names a person: every header is one this file knows, no cell is shaped like an address, and the
     only free text is in the columns listed in TEXT.
  3. The repository tables agree: each repository's years add up to its totals; the groups add up to the
     all-repositories series; nobody is counted more often in the whole than in its parts.
  4. The three repositories harvested in depth agree with the repository tables, year by year.
  5. bitcoin/bitcoin: the cohort table, the years-active table and the commits-per-contributor table each add up
     to the same people and commits; the areas add up to the year's commits, less the few commits that change no
     file; shares are ordered and within 0..1;
     a year's late commits are no more than its commits.
  6. Pull requests: opened = merged + closed + still open in every year; the years add up to the all-time totals;
     the last month of the backlog is the open count; the two groupings (by year opened, by year merged) hold the
     same number of merged pull requests.
  7. Discussion: the forum's months add up to its years and to the manifest; the mailing list adds up to the
     manifest; the BIP table has the manifest's number of rows and its layers add up.
  8. dashboard/index.html is what tools/build_dashboard.py makes from data/.
  9. Every figure the README quotes is the figure the data gives.
 10. DATA.md describes every file and every column.
"""
import csv
import hashlib
import json
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, "data")
CORE = "bitcoin/bitcoin"
TEXT = {"repo", "group", "depth", "fork_of", "language", "license", "area", "tag", "verdict", "title", "layer", "status", "type",
        "source", "subject", "commits_each", "created", "first_commit", "last_commit", "date", "month", "archived"}
problems = []


def check(ok, what):
    if not ok:
        problems.append(what)
    return ok


def table(name):
    with open(os.path.join(DATA, name), encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def num(v):
    return float(v) if v not in ("", None) else 0.0


def total(rows, col, **where):
    return sum(num(r[col]) for r in rows if all(r[k] == v for k, v in where.items()))


def by(rows, key, col, **where):
    out = {}
    for r in rows:
        if all(r[k] == v for k, v in where.items()):
            out[r[key]] = out.get(r[key], 0.0) + num(r[col])
    return out


def figures(M, T):
    """the figures the README quotes, each computed from the data"""
    y = M["through"][:4]
    hist = {r["year"]: r for r in T["history_by_year.csv"] if r["repo"] == CORE}
    allr = {r["year"]: r for r in T["all_year.csv"]}
    opened = {r["year_opened"]: r for r in T["prs_by_year_opened.csv"] if r["repo"] == CORE}
    merged = {r["year_merged"]: r for r in T["prs_by_year_merged.csv"] if r["repo"] == CORE}
    disc = {r["year"]: r for r in T["discussion_by_year.csv"] if r["repo"] == CORE}
    late = T["core_late_landing.csv"]
    n = lambda v: f"{int(num(v)):,}"
    f = {
        "year": y,
        "repositories": n(M["all_repositories"]["in_the_registry"]),
        "repositories_with_commits": n(M["all_repositories"]["with_commits_of_their_own"]),
        "all_commits": n(M["all_repositories"]["commits"]),
        "all_contributors": n(M["all_repositories"]["contributors"]),
        "all_commits_year": n(allr[y]["commits"]),
        "all_contributors_year": n(allr[y]["contributors"]),
        "core_commits": n(M["bitcoin_core"]["commits"]),
        "core_contributors": n(M["bitcoin_core"]["contributors"]),
        "core_commits_year": n(hist[y]["commits"]),
        "core_contributors_year": n(hist[y]["contributors"]),
        "core_first_time_year": n(hist[y]["first_time_contributors"]),
        "core_share_year": f"{num(hist[y]['commits']) / num(allr[y]['commits']):.0%}",
        "core_prs_opened_year": n(opened[y]["opened"]),
        "core_prs_merged_year": n(merged[y]["merged"]),
        "core_discussion_year": n(num(disc[y]["comments"]) + num(disc[y]["inline_review_comments"]) + num(disc[y]["reviews"])),
        "mailing_list_messages": n(M["mailing_list"]["messages"]),
        "delving_posts": n(M["delving"]["posts"]),
        "bips": n(M["bips"]["total"]),
    }
    for r in late:
        f[f"late_{r['year']}"] = f"{n(r['merged_after_year_end'])} of {n(r['commits'])} ({num(r['merged_after_year_end']) / num(r['commits']):.0%})"
    return f


def main():
    # 1. checksums
    sums = {}
    with open(os.path.join(DATA, "SHA256SUMS"), encoding="utf-8") as f:
        for line in f:
            digest, name = line.split()
            sums[name] = digest
    files = sorted(n for n in os.listdir(DATA) if n != "SHA256SUMS" and not n.startswith("."))
    check(sorted(sums) == files, f"SHA256SUMS does not name exactly the data files: {sorted(set(sums) ^ set(files))}")
    for name in files:
        with open(os.path.join(DATA, name), "rb") as f:
            check(hashlib.sha256(f.read()).hexdigest() == sums.get(name), f"{name}: checksum differs")
    M = json.load(open(os.path.join(DATA, "manifest.json"), encoding="utf-8"))
    T = {n: table(n) for n in files if n.endswith(".csv")}

    # 2. nothing names a person
    for name, rows in T.items():
        for r in rows:
            for col, v in r.items():
                check(not re.search(r"[^\s@,]+@[^\s@,]+\.[A-Za-z]{2,}", v), f"{name}: an address-shaped cell in {col}")
                if col not in TEXT:
                    check(re.fullmatch(r"-?\d*\.?\d*", v) is not None, f"{name}: {col} holds text: {v[:30]!r}")
    people_words = ("login", "user", "name", "author_name", "email", "handle", "person", "maintainer")
    for name, rows in T.items():
        for col in (rows[0] if rows else {}):
            check(col not in people_words, f"{name}: a column that could name a person: {col}")

    # 3. the repository tables agree
    repos, ry, gy, ay = T["repos.csv"], T["repo_year.csv"], T["group_year.csv"], T["all_year.csv"]
    per_repo = by(ry, "repo", "commits")
    for r in repos:
        check(per_repo.get(r["repo"], 0) == num(r["commits"]), f"{r['repo']}: its years do not add up to its commits")
    check(len(repos) == M["all_repositories"]["in_the_registry"], "repos.csv: not the registry's number of rows")
    check(sum(1 for r in repos if num(r["commits"])) == M["all_repositories"]["with_commits_of_their_own"], "repositories with commits: not the manifest's number")
    check(total(repos, "commits") == M["all_repositories"]["commits"], "repos.csv: commits do not add up to the manifest")
    grp_of = {r["repo"]: r["group"] for r in repos}
    g_from_repos = {}
    for r in ry:
        k = (grp_of[r["repo"]], r["year"])
        g_from_repos[k] = g_from_repos.get(k, 0) + num(r["commits"])
    for r in gy:
        check(g_from_repos.get((r["group"], r["year"])) == num(r["commits"]), f"{r['group']} {r['year']}: the group is not the sum of its repositories")
    all_c, grp_c, grp_p = by(ay, "year", "commits"), by(gy, "year", "commits"), by(gy, "year", "contributors")
    grp_max = {}
    for r in gy:
        grp_max[r["year"]] = max(grp_max.get(r["year"], 0), num(r["contributors"]))
    for r in ay:
        y = r["year"]
        check(all_c[y] == grp_c.get(y), f"{y}: all repositories are not the sum of the groups")
        check(grp_max[y] <= num(r["contributors"]) <= grp_p[y], f"{y}: people in the whole are not between the largest group and the sum of groups")
    last = M["through"][:4]
    for r in repos:
        check(num(r["commits_last_year"]) == total(ry, "commits", repo=r["repo"], year=last), f"{r['repo']}: commits_last_year is not its {last} row")

    # 4. the deep tables agree with the repository tables
    hy = T["history_by_year.csv"]
    for r in hy:
        check(total(ry, "commits", repo=r["repo"], year=r["year"]) == num(r["commits"]), f"{r['repo']} {r['year']}: history and repo_year disagree on commits")
        check(total(ry, "contributors", repo=r["repo"], year=r["year"]) == num(r["contributors"]), f"{r['repo']} {r['year']}: history and repo_year disagree on contributors")
        check(num(r["first_time_contributors"]) <= num(r["contributors"]), f"{r['repo']} {r['year']}: more first-time contributors than contributors")
    check(total(hy, "commits", repo=CORE) == M["bitcoin_core"]["commits"], "bitcoin/bitcoin: its years do not add up to the manifest")
    check(total(hy, "first_time_contributors", repo=CORE) == M["bitcoin_core"]["contributors"], "bitcoin/bitcoin: first-time contributors do not add up to its contributors")
    for r in T["history_concentration.csv"]:
        s = [num(r[k]) for k in ("top1_share", "top5_share", "top10_share", "top25_share")]
        check(0 < s[0] <= s[1] <= s[2] <= s[3] <= 1.000001, f"{r['repo']} {r['year']}: shares out of order")

    # 5. bitcoin/bitcoin against itself
    coh = T["core_cohorts.csv"]
    first_time = by(hy, "year", "first_time_contributors", repo=CORE)
    active = by(hy, "year", "contributors", repo=CORE)
    for r in coh:
        if r["first_year"] == r["year"]:
            check(num(r["active"]) == first_time[r["year"]], f"cohort {r['year']}: its size is not that year's first-time contributors")
    for y, n in by(coh, "year", "active").items():
        check(n == active[y], f"{y}: the cohorts active do not add up to the year's contributors")
    for name in ("core_years_active.csv", "core_commits_per_contributor.csv"):
        check(total(T[name], "people") == M["bitcoin_core"]["contributors"], f"{name}: people do not add up")
        check(total(T[name], "commits") == M["bitcoin_core"]["commits"], f"{name}: commits do not add up")
    commits_y = by(hy, "year", "commits", repo=CORE)
    for y, n in by(T["core_areas.csv"], "year", "commits").items():
        check(0 <= commits_y[y] - n <= 0.01 * commits_y[y], f"{y}: the areas do not add up to the year's commits")   # a commit that changes no file has no area
    for r in T["core_late_landing.csv"]:
        check(num(r["commits"]) == commits_y[r["year"]] and 0 <= num(r["merged_after_year_end"]) <= num(r["commits"]), f"late landing {r['year']}: not the year's commits")
    rel = T["core_releases.csv"]
    check([r["date"] for r in rel] == sorted(r["date"] for r in rel), "releases are not in date order")

    # 6. pull requests
    po, pm, tot, back = T["prs_by_year_opened.csv"], T["prs_by_year_merged.csv"], {r["repo"]: r for r in T["github_totals.csv"]}, T["backlog_by_month.csv"]
    for r in po:
        parts = num(r["merged"]) + num(r["closed_unmerged"]) + num(r["still_open"])
        check(num(r["opened"]) == parts and num(r["still_open"]) >= 0, f"{r['repo']} {r['year_opened']}: opened is not merged + closed + open")
    for repo, t in tot.items():
        check(total(po, "opened", repo=repo) == num(t["prs"]), f"{repo}: pull requests by year do not add up to the total")
        check(total(po, "merged", repo=repo) == num(t["merged_prs"]) == total(pm, "merged", repo=repo), f"{repo}: merged pull requests differ between the two groupings or the total")
        check(total(po, "still_open", repo=repo) == num(t["open_prs"]), f"{repo}: open pull requests by year do not add up to the total")
        check(total(T["issues_by_year.csv"], "opened", repo=repo) == num(t["issues"]), f"{repo}: issues by year do not add up to the total")
        lastrow = [r for r in back if r["repo"] == repo][-1]
        check(num(lastrow["open_prs"]) == num(t["open_prs"]) and num(lastrow["open_issues"]) == num(t["open_issues"]), f"{repo}: the last month of the backlog is not the open count")

    # 7. discussion and BIPs
    dm, dy = T["delving_by_month.csv"], T["delving_by_year.csv"]
    month_sum = {}
    for r in dm:
        month_sum[r["month"][:4]] = month_sum.get(r["month"][:4], 0) + num(r["posts"])
    for r in dy:
        check(month_sum.get(r["year"]) == num(r["posts"]), f"Delving {r['year']}: months do not add up to the year")
    check(total(dy, "posts") == M["delving"]["posts"], "Delving: years do not add up to the manifest")
    check(total(T["mailing_list_by_year.csv"], "messages") == M["mailing_list"]["messages"], "mailing list: years do not add up to the manifest")
    bips = T["bips.csv"]
    check(len(bips) == M["bips"]["total"] == sum(M["bips"]["by_status"].values()), "BIPs: not the manifest's number")
    check(total(T["bips_by_year_layer.csv"], "bips") == sum(1 for b in bips if b["date"]), "BIPs by year: do not add up to the dated BIPs")
    check(len({b["bip"] for b in bips}) == len(bips), "BIPs: a number appears twice")

    # 8. the dashboard is the one the data builds
    tool = os.path.join(HERE, "tools", "build_dashboard.py")
    if os.path.exists(tool):
        r = subprocess.run([sys.executable, tool, "--check"], capture_output=True, text=True)
        check(r.returncode == 0, f"dashboard/index.html is not what tools/build_dashboard.py builds: {(r.stdout + r.stderr).strip()[:200]}")
    else:
        check(False, "tools/build_dashboard.py is missing")

    # 9. the README's figures
    F = figures(M, T)
    readme = open(os.path.join(HERE, "README.md"), encoding="utf-8").read()
    block = re.search(r"<!-- figures:begin -->(.*?)<!-- figures:end -->", readme, re.S)
    if check(block is not None, "README.md has no figures block"):
        quoted = dict(re.findall(r"`([a-z_0-9]+)`\s*\|\s*([^|\n]+?)\s*\|", block.group(1)))
        check(set(quoted) == set(F), f"README figures: not the same set as the data's: {sorted(set(quoted) ^ set(F))}")
        for k, v in F.items():
            check(quoted.get(k) == v, f"README figure {k}: says {quoted.get(k)!r}, the data gives {v!r}")

    # 10. DATA.md describes every file and column
    doc = open(os.path.join(HERE, "DATA.md"), encoding="utf-8").read()
    for name, rows in T.items():
        sec = re.search(r"## `data/" + re.escape(name) + r"`(.*?)(?=\n## |\Z)", doc, re.S)
        if check(sec is not None, f"DATA.md has no section for {name}"):
            for col in (rows[0] if rows else {}):
                check(f"`{col}`" in sec.group(1), f"DATA.md: {name} column {col} is not described")

    if "--figures" in sys.argv:
        for k, v in F.items():
            print(f"{k:32} {v}")
    if problems:
        print(f"FAIL: {len(problems)} problem(s)")
        for p in problems[:40]:
            print("  -", p)
        return 1
    print(f"PASS: {len(files)} data files, {sum(len(r) for r in T.values()):,} rows, every check passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
