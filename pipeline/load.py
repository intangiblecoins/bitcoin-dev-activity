#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""RAW -> one DuckDB file (DB/activity.duckdb): a full rebuild from whatever has been harvested so far.

    load.py            # rebuild every table
    load.py --counts   # print the row counts of the current file

Tables: repos, issues (pull requests included), pulls, issue_comments, review_comments, reviews, releases, tags, forks,
stars, commit_logins, commits, commit_files, commit_home (each commit once, in the repository it belongs to), ml_posts,
delving_posts, delving_topics. Rows harvested twice (a repeated page, a refresh) are reduced to the newest copy.

Reads RAW, LISTS and DELVING; writes only the database file under DB and a log under LOGS. Needs the `duckdb` Python
package.
"""
import sys

sys.path.insert(0, str(__import__('pathlib').Path(__file__).resolve().parent))  # the sibling modules import under `python -I` too

import duckdb

from common import DB, DB_FILE, DELVING, LISTS, RAW, ROOT, Log, ensure_dirs, load_json
from repos import REGISTRY, slug

log = Log("load")
REPO_OF = "replace(regexp_extract(filename, '/raw/([^/]+)/', 1), '__', '/')"  # the repository is the folder under raw/

STREAMS = {
    # table: (file, columns, key, newest-by)
    "issues": ("issues", {"id": "BIGINT", "number": "BIGINT", "is_pr": "BOOLEAN", "title": "VARCHAR", "user": "VARCHAR",
                          "user_id": "BIGINT", "user_type": "VARCHAR", "assoc": "VARCHAR", "state": "VARCHAR",
                          "state_reason": "VARCHAR", "locked": "BOOLEAN", "created_at": "TIMESTAMP",
                          "updated_at": "TIMESTAMP", "closed_at": "TIMESTAMP", "merged_at": "TIMESTAMP",
                          "draft": "BOOLEAN", "comments": "BIGINT", "labels": "VARCHAR[]", "milestone": "VARCHAR",
                          "assignees": "VARCHAR[]", "reactions": "JSON", "body": "VARCHAR"}, "number", "updated_at"),
    "pulls": ("pulls", {"number": "BIGINT", "title": "VARCHAR", "created_at": "TIMESTAMP", "updated_at": "TIMESTAMP",
                        "closed_at": "TIMESTAMP", "merged_at": "TIMESTAMP", "state": "VARCHAR", "draft": "BOOLEAN",
                        "user": "VARCHAR", "user_type": "VARCHAR", "assoc": "VARCHAR", "merged_by": "VARCHAR",
                        "additions": "BIGINT", "deletions": "BIGINT", "changed_files": "BIGINT", "base": "VARCHAR",
                        "labels": "VARCHAR[]", "milestone": "VARCHAR", "comments": "BIGINT", "commits": "BIGINT",
                        "review_threads": "BIGINT", "reviews": "BIGINT", "merge_commit": "VARCHAR"},
              "number", "updated_at"),
    "issue_comments": ("issue_comments", {"id": "BIGINT", "issue": "BIGINT", "user": "VARCHAR", "user_id": "BIGINT",
                                          "user_type": "VARCHAR", "assoc": "VARCHAR", "created_at": "TIMESTAMP",
                                          "updated_at": "TIMESTAMP", "reactions": "JSON", "body": "VARCHAR"},
                       "id", "updated_at"),
    "review_comments": ("review_comments", {"id": "BIGINT", "pr": "BIGINT", "review_id": "BIGINT", "user": "VARCHAR",
                                            "user_id": "BIGINT", "user_type": "VARCHAR", "assoc": "VARCHAR",
                                            "created_at": "TIMESTAMP", "updated_at": "TIMESTAMP", "path": "VARCHAR",
                                            "in_reply_to": "BIGINT", "reactions": "JSON", "body": "VARCHAR"},
                        "id", "updated_at"),
    "reviews": ("reviews", {"id": "BIGINT", "pr": "BIGINT", "user": "VARCHAR", "assoc": "VARCHAR", "state": "VARCHAR",
                            "submitted_at": "TIMESTAMP", "body": "VARCHAR"}, "id", "submitted_at"),
    "releases": ("releases", {"id": "BIGINT", "tag": "VARCHAR", "name": "VARCHAR", "draft": "BOOLEAN",
                              "prerelease": "BOOLEAN", "created_at": "TIMESTAMP", "published_at": "TIMESTAMP",
                              "author": "VARCHAR", "body_len": "BIGINT", "assets": "JSON"}, "id", "created_at"),
    "tags": ("tags", {"tag": "VARCHAR", "annotated": "BOOLEAN", "date": "VARCHAR", "commit": "VARCHAR"}, "tag", "date"),
    "commit_logins": ("commit_logins", {"oid": "VARCHAR", "a": "VARCHAR", "c": "VARCHAR"}, "oid", "oid"),
    "commits": ("commits", {"sha": "VARCHAR", "parents": "INTEGER", "first_parent": "VARCHAR", "an": "VARCHAR",
                            "ae": "VARCHAR", "at": "VARCHAR", "cn": "VARCHAR", "ce": "VARCHAR", "ct": "VARCHAR",
                            "subject": "VARCHAR", "body": "VARCHAR"}, "sha", "sha"),
}


def cols(d):
    return "{" + ", ".join(f'"{k}": \'{v}\'' for k, v in d.items()) + "}"


def files(fname):
    """the non-empty files of one stream, as a SQL list literal (an empty file is not a gzip stream); None if there are none"""
    fs = sorted(str(p) for pat in (f"*/{fname}.jsonl.gz", f"*/{fname}__*.jsonl.gz") for p in RAW.glob(pat) if p.stat().st_size > 0)  # + sliced side runs
    return "[" + ", ".join("'" + f.replace("'", "''") + "'" for f in fs) + "]" if fs else None


def build(con):
    # the registry, with whatever the API said about each repo
    con.execute("create or replace table repos(repo varchar, tier varchar, grp varchar, fork_of varchar, created_at timestamp,"
                " pushed_at timestamp, stars bigint, forks bigint, watchers bigint, language varchar, archived boolean,"
                " license varchar, default_branch varchar, description varchar)")
    for repo, tier, grp, fork_of in REGISTRY:
        j = load_json(RAW / slug(repo) / "repo.json")
        con.execute("insert into repos values (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    [repo, tier, grp, fork_of, j.get("created_at"), j.get("pushed_at"), j.get("stargazers_count"),
                     j.get("forks_count"), j.get("subscribers_count"), j.get("language"), j.get("archived"),
                     j.get("license"), j.get("default_branch"), j.get("description")])

    for table, (fname, columns, key, newest) in STREAMS.items():
        glob = files(fname)
        if not glob:
            con.execute(f"create or replace table {table} as select null::varchar as repo limit 0")
            continue
        con.execute(f"""create or replace table {table} as
            select {REPO_OF} as repo, * exclude (filename)
            from read_ndjson({glob}, columns={cols(columns)}, compression='gzip', filename=true)
            qualify row_number() over (partition by {REPO_OF}, "{key}" order by "{newest}" desc) = 1""")
        log(f"{table}: {con.execute(f'select count(*) from {table}').fetchone()[0]:,}")

    # times as UTC timestamps; the author's own clock offset is kept beside them
    con.execute("""alter table commits add column at_utc timestamp; alter table commits add column ct_utc timestamp;
                   alter table commits add column at_offset_min integer;
                   update commits set at_utc = timezone('UTC', cast("at" as timestamptz)),
                     ct_utc = timezone('UTC', cast("ct" as timestamptz)),
                     at_offset_min = case when regexp_matches("at", '[+-][0-9][0-9]:[0-9][0-9]$')
                       then (case when substr(right("at", 6), 1, 1) = '-' then -1 else 1 end)
                            * (cast(substr(right("at", 6), 2, 2) as integer) * 60 + cast(right("at", 2) as integer))
                       else 0 end""")

    for table, fname in (("commit_files", "commit_files"), ("forks", "forks"), ("stars", "stars")):
        glob = files(fname)
        if not glob:
            con.execute(f"create or replace table {table} as select null::varchar as repo limit 0")
            continue
        c = {"sha": "VARCHAR", "path": "VARCHAR", "add": "BIGINT", "del": "BIGINT"} if table == "commit_files" else {"t": "TIMESTAMP"}
        con.execute(f"""create or replace table {table} as select {REPO_OF} as repo, * exclude (filename)
                        from read_ndjson({glob}, columns={cols(c)}, compression='gzip', filename=true)""")
        log(f"{table}: {con.execute(f'select count(*) from {table}').fetchone()[0]:,}")
    con.execute("create or replace table commit_files as select distinct * from commit_files")

    # each commit once, in the repo it belongs to
    #   1. a declared fork's own commits are the ones its upstream does not have
    #   2. a commit still found in several repos belongs to the smallest of them: a library's history merged into a
    #      larger project (secp256k1, leveldb, univalue or libmultiprocess inside bitcoin/bitcoin) stays the library's
    con.execute("create or replace temp table fork_map(repo varchar, upstream varchar)")
    for repo, _t, _g, fork_of in REGISTRY:
        if fork_of:
            con.execute("insert into fork_map values (?,?)", [repo, fork_of])
    con.execute("create or replace temp table reg(repo varchar, ord integer, tier varchar)")
    for i, r in enumerate(REGISTRY):
        con.execute("insert into reg values (?,?,?)", [r[0], i, r[1]])
    con.execute("""create or replace table commit_home as
        with size as (select repo, count(*) as n from commits group by 1),
        own as (
          select c.repo, c.sha from commits c
          left join fork_map f on f.repo = c.repo
          where f.repo is null
             or not exists (select 1 from commits u where u.repo = f.upstream and u.sha = c.sha))
        select o.repo, o.sha, r.tier from own o join reg r using (repo) join size z using (repo)
        qualify row_number() over (partition by o.sha order by z.n, r.ord) = 1""")
    log(f"commit_home: {con.execute('select count(*) from commit_home').fetchone()[0]:,} distinct commits")

    # the two discussion venues
    ml = LISTS / "bitcoindev.jsonl.gz"
    if ml.exists():
        con.execute(f"""create or replace table ml_posts as select * from read_ndjson('{ml}', compression='gzip',
            columns={cols({"mid": "VARCHAR", "date": "TIMESTAMP", "from_name": "VARCHAR", "from_addr": "VARCHAR",
                           "subject": "VARCHAR", "thread_subject": "VARCHAR", "in_reply_to": "VARCHAR", "root": "VARCHAR",
                           "chars": "BIGINT", "own_chars": "BIGINT", "text": "VARCHAR"})})""")
        log(f"ml_posts: {con.execute('select count(*) from ml_posts').fetchone()[0]:,}")
    dp, dt = DELVING / "posts.jsonl.gz", DELVING / "topics_flat.jsonl.gz"
    if dp.exists() and dt.exists():
        con.execute(f"""create or replace table delving_posts as select * from read_ndjson('{dp}', compression='gzip',
            columns={cols({"id": "BIGINT", "topic": "BIGINT", "n": "BIGINT", "user": "VARCHAR", "created_at": "TIMESTAMP",
                           "reply_to": "BIGINT", "likes": "BIGINT", "reactions": "BIGINT", "chars": "BIGINT", "text": "VARCHAR"})})""")
        con.execute(f"""create or replace table delving_topics as select * from read_ndjson('{dt}', compression='gzip',
            columns={cols({"topic": "BIGINT", "title": "VARCHAR", "created_at": "TIMESTAMP", "category": "VARCHAR",
                           "tags": "VARCHAR[]", "views": "BIGINT", "posts": "BIGINT", "missing": "BIGINT"})})""")
        log(f"delving_posts: {con.execute('select count(*) from delving_posts').fetchone()[0]:,}")


def counts(con):
    for (t,) in con.execute("select table_name from information_schema.tables where table_schema='main' order by 1").fetchall():
        n = con.execute(f'select count(*) from "{t}"').fetchone()[0]
        print(f"  {t:18} {n:>12,}")


if __name__ == "__main__":
    if "/raw/" in ROOT.as_posix() + "/":
        # REPO_OF reads the repository from the first /raw/<folder>/ in a file's path
        raise SystemExit(f"the work directory's own path must not hold a folder named raw: {ROOT}")
    ensure_dirs()
    path = DB_FILE
    if "--counts" in sys.argv:
        counts(duckdb.connect(str(path), read_only=True))
        sys.exit(0)
    tmp = DB / (DB_FILE.name + ".building")
    tmp.unlink(missing_ok=True)
    con = duckdb.connect(str(tmp))
    con.execute("set preserve_insertion_order=false")
    build(con)
    counts(con)
    con.close()
    tmp.replace(path)  # readers keep the old file until the new one is whole
    log(f"built {path}")
