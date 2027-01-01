#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Every published count, computed from DB/activity.duckdb and the git mirrors, then written through tables.py.

    build_data.py [--through YYYY-MM-DD] [--out DIR] [--allow-partial]

--through is the last UTC day counted (default: yesterday). A year that the cut-off leaves short is named in
manifest.json (`partial_year`). --out is the folder the tables are written into (default: data/ at the top of this
tree). A section whose data has not been harvested, or whose harvest has not reached its last page, is left out and
listed; the script then writes nothing unless --allow-partial is given.

Run load.py and derive.py first. The output is counts, shares and durations: no login, no name and no address is
written (tables.py defines every file).

Definitions
  commit        a non-merge commit in the history of the repository's default branch, counted once, in the repository
                it belongs to (load.py `commit_home`), dated by its author date in UTC
  contributor   a person with at least one such commit in the period; bots are left out
  person        a GitHub login where one can be established, otherwise the commit name (derive.py `people`)
  merged PR     GitHub's own merged flag

Needs the `duckdb` Python package and the `git` command-line tool.
"""
import argparse
import datetime as dt
import re
import subprocess
import sys
from collections import Counter, defaultdict

sys.path.insert(0, str(__import__('pathlib').Path(__file__).resolve().parent))  # the sibling modules import under `python -I` too

import duckdb

import tables
from common import DB_FILE, GIT, RAW, TREE, Log, load_json
from derive import AREA_ORDER
from repos import slug

log = Log("build_data")
CORE = "bitcoin/bitcoin"
DEEP = (CORE, "bitcoin/bips", "bitcoin-core/secp256k1")  # pull requests, issues and review are counted for these three

# debate topics, matched on thread subjects, post titles and PR / issue titles (a title can match several)
TOPICS = {
    "Block Size and Hard Forks": r"block ?size|blocksize|bip ?10[0-9]\b|\bxt\b|bitcoin classic|\b2 ?mb\b|segwit2x|hard ?fork|bip ?148|uasf|bigger blocks",
    "SegWit": r"segwit|segregated witness|bip ?14[1-7]\b|witness program",
    "Taproot and Schnorr": r"taproot|schnorr|tapscript|bip ?34[0-2]\b|musig|frost\b|tapleaf",
    "Covenants and New Opcodes": r"covenant|\bctv\b|checktemplateverify|op_?cat\b|op_?vault|anyprevout|\bapo\b|csfs|checksigfromstack|txhash"
                                 r"|lnhance|bip ?11[89]\b|bip ?34[5-9]\b|script restoration|simplicity|op_?ccv|checkcontractverify|introspection",
    "Mempool Policy and Fees": r"\brbf\b|replace[- ]by[- ]fee|mempool|package relay|\bcpfp\b|fee estimat|min ?relay|dust|\btruc\b|ephemeral|pinning|feerate",
    "Data Carrying and Spam": r"op_?return|datacarrier|inscription|ordinals?\b|brc-?20|\bspam|arbitrary data|bip-?110\b|witness discount|stamps",
    "Post-Quantum": r"quantum|\bpqc?\b|bip ?36[01]\b|p2qrh|p2mr|sphincs|slh-?dsa|lattice|shrincs|hashcover|winternitz|lamport|ml-?dsa|\becc\b.*break",
    "Lightning and Layer 2": r"lightning|\bhtlc|eltoo|ln-symmetry|\bark\b|bitvm|sidechain|drivechain|statechain|rollup|payment pool|channel factor|\bbolt",
    "Privacy": r"coinjoin|payjoin|silent payment|bip ?352\b|dandelion|confidential|privacy|stealth|bip ?47\b|coinswap|fingerprint",
    "Wallets, Keys, and Signing": r"descriptor|\bpsbt|bip ?32\b|bip ?39\b|hd wallet|miniscript|multisig|hardware wallet|\bhwi\b|signer|seed phrase|mnemonic",
    "Mining": r"mining|\bminers?\b|stratum|getblocktemplate|\bpools?\b|asicboost|selfish|difficulty|hash ?rate|block template|\bdatum\b|braidpool",
    "P2P Network": r"\bp2p\b|\bpeers?\b|addr ?v2|bip ?324\b|v2 transport|erlay|compact block|eclipse|\btor\b|\bi2p\b|asmap|block relay|\bdos\b",
    "Soft Fork Process": r"soft ?fork|activation|bip ?[89]\b|speedy trial|lot=|consensus cleanup|timewarp|bip ?54\b|version ?bits|signaling",
}
TOPIC_RE = {k: re.compile(v, re.I) for k, v in TOPICS.items()}


def rows(con, sql, params=None):
    cur = con.execute(sql, params or [])
    cols = [d[0] for d in cur.description]
    return [dict(zip(cols, r)) for r in cur.fetchall()]


def has(con, table):
    return con.execute(f"select count(*) from {table}").fetchone()[0] > 0


def setup(con, through):
    end = (through + dt.timedelta(days=1)).isoformat()
    con.execute(f"""create or replace temp view cc as
        select h.repo, r.grp, r.tier, c.sha, c.parents, c.at_utc, year(c.at_utc) as y, c.subject, c.body,
               p.author, p.committer, coalesce(pe.is_bot, false) as is_bot
        from commit_home h
        join commits c on c.sha = h.sha and c.repo = h.repo
        join repos r on r.repo = h.repo
        join commit_person p on p.sha = h.sha
        left join people pe on pe.person = p.author
        where r.tier <> 'ref' and c.at_utc >= timestamp '2009-01-03' and c.at_utc < timestamp '{end}'""")
    con.execute("create or replace temp view nm as select * from cc where parents <= 1 and not is_bot")
    con.execute(f"create or replace temp view core as select * from nm where repo = '{CORE}'")


# ---- one repo's history, from git --------------------------------------------------------------------------------
def repo_history(con, repo, view="nm"):
    f = {}
    f["by_year"] = rows(con, f"""
        with a as (select y, count(*) commits, count(distinct author) authors from {view} where repo = ? group by 1),
             first as (select author, min(y) y from {view} where repo = ? group by 1),
             n as (select y, count(*) new_authors from first group by 1),
             m as (select y, count(*) merges from cc where repo = ? and parents > 1 group by 1)
        select a.y, a.commits, a.authors, coalesce(n.new_authors, 0) new_authors, coalesce(m.merges, 0) merges
        from a left join n using (y) left join m using (y) order by 1""", [repo, repo, repo])
    tot = con.execute(f"select count(*), count(distinct author), min(at_utc), max(at_utc) from {view} where repo = ?", [repo]).fetchone()
    f["total"] = {"commits": tot[0], "authors": tot[1], "first": str(tot[2])[:10], "last": str(tot[3])[:10]}
    # concentration: the share of the year's commits written by its most active authors, and how many authors make half
    conc = []
    for (y,) in con.execute(f"select distinct y from {view} where repo = ? order by 1", [repo]).fetchall():
        c = [r[0] for r in con.execute(f"select count(*) n from {view} where repo = ? and y = ? group by author order by n desc", [repo, y]).fetchall()]
        t, run, half = sum(c), 0, 0
        for i, n in enumerate(c):
            run += n
            if run * 2 >= t:
                half = i + 1
                break
        conc.append({"y": y, "authors": len(c), "top1": c[0] / t, "top5": sum(c[:5]) / t, "top10": sum(c[:10]) / t,
                     "top25": sum(c[:25]) / t, "half": half, "one_commit_authors": sum(1 for n in c if n == 1)})
    f["concentration"] = conc
    return f


def core_git(con, F, through):
    f = repo_history(con, CORE)
    # code areas
    f["area_by_year"] = rows(con, """select c.y, a.area, count(*) commits, sum(a.lines) lines
                                     from core c join commit_area a using (sha) group by all order by 1, 2""")
    f["area_order"] = AREA_ORDER
    # cohorts: of the people whose first commit fell in year Y, how many were still committing in each later year
    f["cohorts"] = rows(con, """
        with first as (select author, min(y) cohort from core group by 1),
             act as (select distinct author, y from core)
        select f.cohort, a.y, count(*) active from first f join act a using (author) group by all order by 1, 2""")
    f["tenure"] = rows(con, """with t as (select author, count(distinct y) n_years, count(*) n_commits from core group by 1)
                               select n_years, count(*) people, sum(n_commits) commits from t group by 1 order by 1""")
    f["commits_per_author"] = rows(con, """with t as (select author, count(*) n from core group by 1)
        select case when n = 1 then '1' when n <= 5 then '2-5' when n <= 20 then '6-20' when n <= 100 then '21-100'
                    when n <= 500 then '101-500' else '500+' end bucket, min(n) lo, count(*) people, sum(n) commits
        from t group by 1 order by 2""")
    f["releases"] = releases(con, CORE)
    f["late_landing"] = late_landing(through)
    if not f["late_landing"]:
        F["missing"].append("core:late_landing")
    F["core"] = f


def late_landing(through, years=2):
    """Commits are dated by AUTHOR date, so a year keeps gaining commits after it ends: the ones written in it and merged
    later. For each of the last `years` complete years before the cut-off's year: the year's non-merge commits on the
    default branch at the cut-off, and how many of them entered the branch after the year's last day. Read from the
    mirror's own history (the first-parent tip at the year's end, then everything that arrived after it), because the
    database holds each commit's dates but not the day it was merged. [] when the mirror is not there or git fails"""
    repo = GIT / "bitcoin__bitcoin.git"
    if not repo.exists():
        return []

    def git(*a):
        return subprocess.run(["git", "-C", str(repo), *a], capture_output=True, text=True, check=True, timeout=300).stdout

    def year_of(ts):
        return dt.datetime.fromtimestamp(int(ts), dt.timezone.utc).year

    try:
        head = git("rev-list", "-1", "--first-parent", f"--before={(through + dt.timedelta(days=1)).isoformat()}T00:00:00Z", "HEAD").strip()
        every = Counter(year_of(t) for t in git("log", "--no-merges", "--format=%at", head).split())
        out = []
        for y in range(through.year - years, through.year):
            tip = git("rev-list", "-1", "--first-parent", f"--before={y + 1}-01-01T00:00:00Z", head).strip()
            late = sum(1 for t in git("log", "--no-merges", "--format=%at", f"{tip}..{head}").split() if year_of(t) == y)
            out.append({"y": y, "commits": every[y], "late": late})
        return out
    except (subprocess.SubprocessError, ValueError, OSError):
        return []


def releases(con, repo):
    """major releases from the tags: date, days since the one before, commits and authors that went in"""
    src = GIT / f"{slug(repo)}.git"
    tags = rows(con, "select tag, date, \"commit\" from tags where repo = ?", [repo])
    majors = []
    for t in tags:
        m = re.fullmatch(r"v(\d+)\.(\d+)(?:\.(\d+))?(?:\.(\d+))?", t["tag"])
        if not m:
            continue
        a, b, c, d = (int(x) if x else 0 for x in m.groups())
        if a == 0 and b >= 3 and c == 0 and d == 0 and m.group(3) is not None or (a == 0 and b >= 3 and m.group(3) is None):
            majors.append(((0, b), t))          # 0.3 ... 0.21.0
        elif a >= 22 and b == 0 and c == 0:
            majors.append(((a, 0), t))          # 22.0 onward
    majors.sort(key=lambda x: x[0])
    who = {s: a for s, a in con.execute("select sha, author from nm where repo = ?", [repo]).fetchall()}
    out, prev = [], None
    for key, t in majors:
        rng = f"{prev['tag']}..{t['tag']}" if prev else t["tag"]
        shas = subprocess.run(["git", "rev-list", "--no-merges", rng], cwd=src, capture_output=True, text=True).stdout.split()
        mine = [s for s in shas if s in who]
        day = t["date"][:10]
        out.append({"tag": t["tag"], "date": day, "commits": len(mine), "authors": len({who[s] for s in mine}),
                    "days_since_prev": (dt.date.fromisoformat(day) - dt.date.fromisoformat(prev["date"][:10])).days if prev else None})
        prev = t
    return out


# ---- the BIP catalogue, from the files in bitcoin/bips -------------------------------------------------------------
def bips_catalog(F, through):
    src = GIT / f"{slug('bitcoin/bips')}.git"
    if not src.exists():
        F["missing"].append("bips_catalog")
        return
    names_ = subprocess.run(["git", "ls-tree", "--name-only", "HEAD"], cwd=src, capture_output=True, text=True).stdout.split()
    out = []
    for name in sorted(n for n in names_ if re.fullmatch(r"bip-\d+\.(mediawiki|md)", n)):
        text = subprocess.run(["git", "show", f"HEAD:{name}"], cwd=src, capture_output=True).stdout.decode("utf-8", "replace")
        head, key = {}, None
        for line in text.splitlines()[1:60]:
            if line.strip() in ("</pre>", "```"):
                break
            m = re.match(r"^\s{0,3}([A-Za-z-]+):\s*(.*)$", line)
            if m:
                key = m.group(1).lower()
                head[key] = [m.group(2).strip()]
            elif key and line.strip():
                head[key].append(line.strip())
        day = (head.get("assigned") or head.get("created") or [""])[0][:10]
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", day) or day > through.isoformat():
            day = day if re.fullmatch(r"\d{4}-\d{2}-\d{2}", day) else None
        out.append({"bip": int(re.search(r"\d+", name).group()), "title": (head.get("title") or [""])[0],
                    "layer": (head.get("layer") or ["Process and Informational"])[0], "status": (head.get("status") or [""])[0],
                    "type": (head.get("type") or [""])[0], "date": day})
    by = defaultdict(Counter)
    for b in out:
        if b["date"]:
            by[int(b["date"][:4])][b["layer"]] += 1
    F["bips"] = {"catalog": out, "by_year_layer": {y: dict(c) for y, c in sorted(by.items())},
                 "by_status": dict(Counter(b["status"] for b in out).most_common()),
                 "by_layer": dict(Counter(b["layer"] for b in out).most_common()),
                 "by_type": dict(Counter(b["type"] for b in out).most_common()), "total": len(out)}


# ---- the wider ecosystem, from git -------------------------------------------------------------------------------
def ecosystem_git(con, F, through):
    f = {}
    f["by_group_year"] = rows(con, "select grp, y, count(*) commits, count(distinct author) authors, count(distinct repo) repos from nm group by all order by 1, 2")
    f["by_repo_year"] = rows(con, "select repo, y, count(*) commits, count(distinct author) authors from nm group by all order by 1, 2")
    f["all_by_year"] = rows(con, "select y, count(*) commits, count(distinct author) authors, count(distinct repo) repos from nm group by 1 order by 1")
    y1 = through.year
    f["repos"] = rows(con, f"""
        with a as (select repo, count(*) commits, count(distinct author) authors, min(at_utc) first_commit, max(at_utc) last_commit,
                          count(*) filter (where y = {y1}) commits_last_year, count(distinct author) filter (where y = {y1}) authors_last_year,
                          count(*) filter (where y = {y1 - 1}) commits_prev_year
                   from nm group by 1)
        select r.repo, r.grp, r.tier, r.fork_of, r.created_at, r.stars, r.forks, r.language, r.archived, r.license, a.* exclude (repo)
        from repos r left join a using (repo) where r.tier <> 'ref' order by a.commits desc nulls last, r.repo""")
    for r in f["repos"]:
        for k in ("created_at", "first_commit", "last_commit"):
            r[k] = str(r[k])[:10] if r[k] else None
    # people who wrote code in Bitcoin Core and in each other group
    f["core_overlap"] = rows(con, f"""
        with corep as (select distinct author from core),
             g as (select grp, author, count(*) n from nm where repo <> '{CORE}' group by all)
        select g.grp, count(*) people, count(*) filter (where c.author is not null) also_core,
               sum(g.n) commits, sum(g.n) filter (where c.author is not null) commits_by_core_people
        from g left join corep c using (author) group by 1 order by 2 desc, 1""")
    f["repos_per_person"] = rows(con, """with t as (select author, count(distinct repo) n from nm group by 1)
                                         select least(n, 6) repos, count(*) people from t group by 1 order by 1""")
    f["people_total"] = con.execute("select count(distinct author) from nm").fetchone()[0]
    f["commits_total"] = con.execute("select count(*) from nm").fetchone()[0]
    f["repos_with_history"] = con.execute("select count(distinct repo) from nm").fetchone()[0]
    F["eco"] = f


# ---- discussion venues -------------------------------------------------------------------------------------------
def topic_counts(titles):
    """[(year, title)] -> {topic: {year: n}}"""
    out = {k: Counter() for k in TOPICS}
    for y, t in titles:
        for k, rx in TOPIC_RE.items():
            if t and rx.search(t):
                out[k][y] += 1
    return {k: dict(sorted(v.items())) for k, v in out.items()}


def venues(con, F, through):
    end = (through + dt.timedelta(days=1)).isoformat()
    f = {}
    if has(con, "ml_posts"):
        f["ml_by_year"] = rows(con, f"""select year(date) y, count(*) posts, count(distinct lower(coalesce(nullif(from_name, ''), from_addr))) posters,
                                               count(*) filter (where in_reply_to is null) threads, sum(own_chars) chars
                                        from ml_posts where date < timestamp '{end}' group by 1 order by 1""")
        starts = con.execute(f"select year(date), thread_subject from ml_posts where in_reply_to is null and date < timestamp '{end}'").fetchall()
        f["ml_topics"] = topic_counts(starts)
        f["ml_total"] = con.execute(f"select count(*), min(date)::date::varchar, max(date)::date::varchar from ml_posts where date < timestamp '{end}'").fetchone()
    else:
        F["missing"].append("mailing_list")
    if has(con, "delving_posts"):
        f["delving_by_month"] = rows(con, f"""select strftime(created_at, '%Y-%m') m, count(*) posts, count(distinct "user") users,
                                                     count(*) filter (where n = 1) topics from delving_posts
                                              where created_at < timestamp '{end}' group by 1 order by 1""")
        f["delving_by_year"] = rows(con, f"""select year(created_at) y, count(*) posts, count(distinct "user") users,
                                                    count(*) filter (where n = 1) topics from delving_posts
                                             where created_at < timestamp '{end}' group by 1 order by 1""")
        f["delving_topics"] = topic_counts(con.execute(f"select year(created_at), title from delving_topics where created_at < timestamp '{end}'").fetchall())
        f["delving_total"] = con.execute(f"select count(*), count(distinct topic), count(distinct \"user\") from delving_posts where created_at < timestamp '{end}'").fetchone()
    else:
        F["missing"].append("delving")
    F["venues"] = f


# ---- GitHub: pull requests, issues, review ---------------------------------------------------------------------------
def github_repo(con, repo, through, deep=True):
    end = (through + dt.timedelta(days=1)).isoformat()
    f = {}
    f["prs_by_year"] = rows(con, f"""
        select year(created_at) y, count(*) opened, count(*) filter (where merged_at is not null and merged_at < timestamp '{end}') merged,
               count(*) filter (where merged_at is null and closed_at is not null and closed_at < timestamp '{end}') closed_unmerged,
               count(distinct lower("user")) authors,
               median(date_diff('hour', created_at, merged_at)) filter (where merged_at is not null) / 24.0 median_days_to_merge,
               quantile_cont(date_diff('hour', created_at, merged_at), 0.9) filter (where merged_at is not null) / 24.0 p90_days_to_merge,
               median(additions + deletions) filter (where merged_at is not null) median_lines
        from pulls where repo = ? and created_at < timestamp '{end}' group by 1 order by 1""", [repo])
    f["merged_by_year"] = rows(con, f"""select year(merged_at) y, count(*) merged, count(distinct lower("user")) authors,
                                               sum(additions) additions, sum(deletions) deletions
                                        from pulls where repo = ? and merged_at < timestamp '{end}' group by 1 order by 1""", [repo])
    f["issues_by_year"] = rows(con, f"""
        select year(created_at) y, count(*) opened, count(*) filter (where closed_at is not null and closed_at < timestamp '{end}') closed,
               count(distinct lower("user")) openers,
               median(date_diff('hour', created_at, closed_at)) filter (where closed_at is not null) / 24.0 median_days_to_close
        from issues where repo = ? and not is_pr and created_at < timestamp '{end}' group by 1 order by 1""", [repo])
    # open at each month end
    f["backlog"] = rows(con, f"""
        with m as (select least(unnest(generate_series(date '2011-01-01', date '{through.isoformat()}', interval 1 month)) + interval 1 month,
                                timestamp '{end}') as t)   -- the last point stops at the cut-off, not at the month's end
        select strftime(m.t - interval 1 day, '%Y-%m') ym,
               (select count(*) from pulls i where i.repo = ? and i.created_at < m.t and (i.closed_at is null or i.closed_at >= m.t)) open_prs,
               (select count(*) from issues i where i.repo = ? and not i.is_pr and i.created_at < m.t and (i.closed_at is null or i.closed_at >= m.t)) open_issues
        from m order by 1""", [repo, repo])
    # pull requests are counted from the PR-detail stream: GitHub's issue list leaves out the pull requests of deleted and
    # hidden accounts, the detail stream keeps them with no author
    tp = con.execute(f"""select count(*), count(*) filter (where merged_at is not null), count(*) filter (where state = 'OPEN'),
                                count(*) filter (where "user" is null)
                         from pulls where repo = ? and created_at < timestamp '{end}'""", [repo]).fetchone()
    ti = con.execute(f"""select count(*), count(*) filter (where state = 'open') from issues
                         where repo = ? and not is_pr and created_at < timestamp '{end}'""", [repo]).fetchone()
    f["total"] = {"prs": tp[0], "merged_prs": tp[1], "open_prs": tp[2], "prs_no_author": tp[3], "issues": ti[0], "open_issues": ti[1]}
    # the PR-detail stream is whole only when it holds (nearly) every pull request the issue list knows
    n_detail = con.execute("select count(*) from pulls where repo = ?", [repo]).fetchone()[0]
    n_list = con.execute("select count(*) from issues where repo = ? and is_pr", [repo]).fetchone()[0]
    f["pulls_detail_rows"], f["pulls_list_rows"] = n_detail, n_list
    f["complete"] = n_list > 0 and n_detail >= 0.995 * n_list
    # comments and inline review comments count only once BOTH downloads for this repo have reached their last page
    st = load_json(RAW / slug(repo) / "_state_rest.json")
    f["comments_complete"] = bool(st.get("issue_comments", {}).get("done") and st.get("review_comments", {}).get("done"))
    # reviews: a pull request's first 100 arrive with its details, the rest through a second pass (reviews_more). Until that
    # pass has finished for this repo the busiest pull requests are short of reviews, so review counts and verdicts are
    # computed only once it has
    sg = load_json(RAW / slug(repo) / "_state_graphql.json")
    f["reviews_complete"] = bool(sg.get("pulls", {}).get("done") and sg.get("reviews_more", {}).get("done"))
    if not deep or not f["comments_complete"] or not f["reviews_complete"]:
        return f
    f["discussion_by_year"] = rows(con, f"""
        with a as (select year(created_at) y, count(*) issue_comments, count(distinct lower("user")) commenters from issue_comments
                   where repo = ? and created_at < timestamp '{end}' and "user" is not null and lower("user") not in (select person from people where is_bot) group by 1),
             b as (select year(created_at) y, count(*) review_comments from review_comments where repo = ? and created_at < timestamp '{end}' group by 1),
             c as (select year(submitted_at) y, count(*) reviews, count(distinct lower("user")) reviewers from reviews where repo = ? and submitted_at < timestamp '{end}' group by 1),
             bot as (select year(created_at) y, count(*) bot_comments from issue_comments
                     where repo = ? and created_at < timestamp '{end}' and lower("user") in (select person from people where is_bot) group by 1)
        select a.y, a.issue_comments, a.commenters, coalesce(b.review_comments, 0) review_comments, coalesce(c.reviews, 0) reviews,
               coalesce(c.reviewers, 0) reviewers, coalesce(bot.bot_comments, 0) bot_comments
        from a left join b using (y) left join c using (y) left join bot using (y) order by 1""", [repo, repo, repo, repo])
    # everyone who took part in review of someone else's PR in the year: a review, an inline comment, or a verdict comment
    f["reviewers_by_year"] = rows(con, f"""
        with ev as (
          select r.pr, lower(r."user") person, r.submitted_at ts from reviews r where r.repo = ? and r."user" is not null
          union all select c.pr, lower(c."user"), c.created_at from review_comments c where c.repo = ? and c."user" is not null
          union all select a.pr, a.person, a.ts from acks a where a.repo = ?)
        select year(ev.ts) y, count(distinct ev.person) reviewers, count(distinct ev.pr) prs_reviewed, count(*) events
        from ev join pulls p on p.repo = ? and p.number = ev.pr
        where ev.ts < timestamp '{end}' and ev.person <> lower(coalesce(p."user", '')) and ev.person not in (select person from people where is_bot)
        group by 1 order by 1""", [repo, repo, repo, repo])
    f["acks_by_year"] = rows(con, f"select year(ts) y, kind, count(*) n, count(distinct person) people from acks where repo = ? and ts < timestamp '{end}' group by all order by 1, 2", [repo])
    f["acks_per_merged_pr"] = rows(con, f"""
        with a as (select pr, count(distinct person) filter (where kind not in ('Concept ACK', 'Concept NACK', 'NACK')) ackers
                   from acks where repo = ? group by 1)
        select year(p.merged_at) y, count(*) merged, avg(coalesce(a.ackers, 0)) mean_ackers, median(coalesce(a.ackers, 0)) median_ackers,
               count(*) filter (where coalesce(a.ackers, 0) = 0) no_ack
        from pulls p left join a on a.pr = p.number where p.repo = ? and p.merged_at < timestamp '{end}' group by 1 order by 1""", [repo, repo])
    return f


def github(con, F, through):
    if not has(con, "pulls"):
        F["missing"].append("github")
        return
    g = {}
    for repo in DEEP:
        if con.execute("select count(*) from pulls where repo = ?", [repo]).fetchone()[0]:
            g[repo] = github_repo(con, repo, through)
            F["missing"] += [f"github:{repo}:{what}" for what, gate in (("pull_requests", "complete"), ("comments", "comments_complete"),
                                                                       ("reviews", "reviews_complete")) if not g[repo][gate]]
        else:
            F["missing"].append(f"github:{repo}")
    end = (through + dt.timedelta(days=1)).isoformat()
    # debate topics on GitHub: PR and issue titles of the Core family
    t = con.execute(f"""select year(created_at), title from issues where repo in ('{CORE}', 'bitcoin/bips') and created_at < timestamp '{end}'""").fetchall()
    g["topics"] = topic_counts(t)
    F["github"] = g


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--through", default=(dt.datetime.now(dt.timezone.utc).date() - dt.timedelta(days=1)).isoformat(),
                    help="the last UTC day counted, YYYY-MM-DD (default: yesterday)")
    ap.add_argument("--out", default=str(TREE / "data"), help="the folder the tables are written into (default: data/ of this tree)")
    ap.add_argument("--allow-partial", action="store_true", help="write even when a section is missing")
    a = ap.parse_args()
    through = dt.date.fromisoformat(a.through)
    con = duckdb.connect(str(DB_FILE), read_only=True)
    setup(con, through)
    F = {"through": through.isoformat(), "missing": [],
         "partial_year": through.year if through < dt.date(through.year, 12, 31) else None, "topics": list(TOPICS)}
    core_git(con, F, through)
    ecosystem_git(con, F, through)
    for repo in DEEP[1:]:
        F.setdefault("git", {})[repo] = repo_history(con, repo)
    bips_catalog(F, through)
    venues(con, F, through)
    github(con, F, through)
    if F["missing"] and not a.allow_partial:
        log(f"NOT written: through {through}, missing {F['missing']} (--allow-partial writes what there is)")
        sys.exit(1)
    names = tables.write(F, a.out)
    log(f"{len(names)} files -> {a.out}: through {through}, partial year {F['partial_year']}, missing {F['missing']}")
