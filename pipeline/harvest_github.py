#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""GitHub harvester: public issue, pull request, comment, review, release, star and fork data for the registry

Two independent workers, because GitHub meters them separately (5,000 an hour each):
    harvest_github.py rest     [--tier deep|wide] [--repo owner/name ...] [--streams a,b] [--refresh]
    harvest_github.py graphql  [--tier deep|wide] [--repo owner/name ...] [--streams a,b] [--refresh]
    harvest_github.py status

rest streams      repo · issues (PRs included) · releases · issue_comments* · review_comments*      (* deep tier only)
graphql streams   pulls (deep: with reviews) · reviews_more* · commit_logins · stars · forks

Every stream is resumable: rows are appended to RAW/<owner>__<name>/<stream>.jsonl.gz one page at a time and the
position is saved after each page. A crash between the two repeats a page; the loader removes duplicates by id.
A stream is marked done only when its last page came back. --refresh re-reads what changed since the last run.
Rows are trimmed to the fields the analysis uses (logins, dates, counts, labels, text) and stay in the work directory;
nothing is written back to GitHub.

Needs the `gh` command-line tool, signed in (gh.py reads its token). Standard library only.
"""
import argparse
import sys
import time

sys.path.insert(0, str(__import__('pathlib').Path(__file__).resolve().parent))  # the sibling modules import under `python -I` too

from common import RAW, Log, append_gz, ensure_dirs, load_json, now_iso, read_gz, save_json
from gh import Gone, GitHub, PaginationLimit
from repos import DEEP, REF, REGISTRY, slug

PER = 100
REACTIONS = ("total_count", "+1", "-1", "laugh", "hooray", "confused", "heart", "rocket", "eyes")


# ---- row trimmers ----------------------------------------------------------------------------------------------
def _user(x):
    u = x.get("user") or {}
    return {"user": u.get("login"), "user_id": u.get("id"), "user_type": u.get("type"),
            "assoc": x.get("author_association")}


def _react(x):
    r = x.get("reactions") or {}
    return {k: r[k] for k in REACTIONS if r.get(k)}


def slim_issue(x):
    pr = x.get("pull_request")
    return {"id": x["id"], "number": x["number"], "is_pr": pr is not None, "title": x.get("title"), **_user(x),
            "state": x.get("state"), "state_reason": x.get("state_reason"), "locked": x.get("locked"),
            "created_at": x.get("created_at"), "updated_at": x.get("updated_at"), "closed_at": x.get("closed_at"),
            "merged_at": (pr or {}).get("merged_at"), "draft": x.get("draft"), "comments": x.get("comments"),
            "labels": [l["name"] for l in x.get("labels") or []],
            "milestone": (x.get("milestone") or {}).get("title"),
            "assignees": [a["login"] for a in x.get("assignees") or []],
            "reactions": _react(x), "body": x.get("body")}


def slim_issue_comment(x):
    return {"id": x["id"], "issue": int(x["issue_url"].rsplit("/", 1)[1]), **_user(x),
            "created_at": x.get("created_at"), "updated_at": x.get("updated_at"),
            "reactions": _react(x), "body": x.get("body")}


def slim_review_comment(x):
    return {"id": x["id"], "pr": int(x["pull_request_url"].rsplit("/", 1)[1]),
            "review_id": x.get("pull_request_review_id"), **_user(x),
            "created_at": x.get("created_at"), "updated_at": x.get("updated_at"), "path": x.get("path"),
            "in_reply_to": x.get("in_reply_to_id"), "reactions": _react(x), "body": x.get("body")}


def slim_release(x):
    return {"id": x["id"], "tag": x.get("tag_name"), "name": x.get("name"), "draft": x.get("draft"),
            "prerelease": x.get("prerelease"), "created_at": x.get("created_at"), "published_at": x.get("published_at"),
            "author": (x.get("author") or {}).get("login"), "body_len": len(x.get("body") or ""),
            "assets": [{"name": a.get("name"), "size": a.get("size"), "downloads": a.get("download_count")}
                       for a in x.get("assets") or []]}


def slim_repo(x):
    keep = ("id", "full_name", "description", "fork", "created_at", "updated_at", "pushed_at", "homepage", "size",
            "stargazers_count", "subscribers_count", "forks_count", "open_issues_count", "language", "archived",
            "default_branch", "topics", "has_issues", "has_discussions")
    d = {k: x.get(k) for k in keep}
    d["license"] = (x.get("license") or {}).get("spdx_id")
    d["parent"] = (x.get("parent") or {}).get("full_name")
    d["fetched_at"] = now_iso()
    return d


# ---- state -----------------------------------------------------------------------------------------------------
class State:
    TAG = ""  # --state-tag: a side run keeps its own positions, so it never overwrites a running worker's

    def __init__(self, repo, worker):
        self.dir = RAW / slug(repo)
        self.path = self.dir / f"_state_{worker}{State.TAG}.json"
        self.d = load_json(self.path)

    def get(self, stream):
        return self.d.setdefault(stream, {"done": False, "rows": 0})

    def save(self):
        save_json(self.path, self.d)


# ---- REST streams ----------------------------------------------------------------------------------------------
def rest_repo(g, repo, st, log, refresh):
    s = st.get("repo")
    if s["done"] and not refresh:
        return
    data, _ = g.rest(f"repos/{repo}")
    save_json(st.dir / "repo.json", slim_repo(data))
    s.update(done=True, rows=1, finished=now_iso())
    st.save()


def rest_releases(g, repo, st, log, refresh):
    s = st.get("releases")
    if s["done"] and not refresh:
        return
    rows, url = [], f"repos/{repo}/releases?per_page={PER}"
    while url:
        page, url = g.rest(url)
        rows += [slim_release(x) for x in page]
    path = st.dir / "releases.jsonl.gz"
    if path.exists():
        path.unlink()  # a small list, rewritten whole
    append_gz(path, rows)
    s.update(done=True, rows=len(rows), finished=now_iso())
    st.save()
    log(f"{repo} releases: {len(rows)}")


def rest_issues(g, repo, st, log, refresh):
    """first pass: every issue and PR in creation order (a stable cursor); refresh: whatever changed since"""
    s = st.get("issues")
    if s["done"] and not refresh:
        return
    if s["done"] and refresh:
        return rest_windowed(g, repo, st, log, "issues", f"repos/{repo}/issues?state=all", slim_issue,
                             since=s.get("started"))
    s.setdefault("started", now_iso())
    url = s.get("next") or f"repos/{repo}/issues?state=all&sort=created&direction=asc&per_page={PER}"
    path = st.dir / "issues.jsonl.gz"
    while url:
        page, nxt = g.rest(url)
        s["rows"] += append_gz(path, [slim_issue(x) for x in page])
        s["next"] = url = nxt
        st.save()
        if s["rows"] % 5000 < PER:
            log(f"{repo} issues: {s['rows']:,} rows (rest budget {g.remaining.get('rest')})")
    s.update(done=True, finished=now_iso(), since=s["started"])
    s.pop("next", None)
    st.save()
    log(f"{repo} issues: done, {s['rows']:,} rows")


SLICE = {"since": None, "until": None}  # --since / --until: one date range of a windowed stream, for side-by-side runs


def rest_windowed(g, repo, st, log, stream, base, slim, since=None, max_pages=10):
    """a list sorted by last update, read in windows: GitHub refuses pages past a depth, so when a window ends on a
    full page the next one starts at the newest update seen. The stream is done when a window ends on a short page"""
    s = st.get(stream)
    key = "refresh_since" if s["done"] else "since"
    if s["done"]:
        s[key] = s.get(key) or since or s.get("since")
    # a sliced side run (--state-tag with --since / --until) reads one range of last-update dates into its own file,
    # <stream>__<tag>.jsonl.gz; the loader reads every such file and removes the overlap at the edges
    path = st.dir / f"{stream}{State.TAG.replace('_', '__', 1) if State.TAG else ''}.jsonl.gz"
    if not s["done"] and SLICE["since"] and not s.get("since"):
        s["since"] = SLICE["since"]
    until = SLICE["until"]
    seen_tail = set(s.get("tail_ids", []))
    sep = "&" if "?" in base else "?"
    while True:
        cur = s.get(key)
        url = f"{base}{sep}sort=updated&direction=asc&per_page={PER}" + (f"&since={cur}" if cur else "")
        newest, fresh, last_len, tail, pages = cur, 0, 0, [], 0
        try:
            while url:
                page, url = g.rest(url)
                rows = [slim(x) for x in page]
                last_len = len(rows)
                fresh += sum(1 for r in rows if r["id"] not in seen_tail)
                s["rows"] += append_gz(path, rows)
                pages += 1
                if rows:
                    newest = max(newest or "", max(r["updated_at"] for r in rows))
                    tail = (tail + [r["id"] for r in rows])[-3 * PER:]
                # deep pages of this listing are slow on GitHub's side and start failing (HTTP 502 around page 20), so a
                # window is cut after max_pages and the next one starts at the newest update seen; only once the
                # timestamp has moved, or the same window would repeat forever
                if pages >= max_pages and url and newest and newest > (cur or ""):
                    last_len = PER
                    break
        except PaginationLimit:
            last_len = PER  # the window was cut short by the depth limit, not by the end of the list
        s[key], s["tail_ids"] = newest, tail
        seen_tail = set(tail)
        st.save()
        if s["rows"] % 10000 < max_pages * PER or last_len < PER:
            log(f"{repo} {stream}: {s['rows']:,} rows, through {newest} (rest budget {g.remaining.get('rest')})")
        if last_len < PER or fresh == 0 or (until and newest and newest >= until):
            break
    if not s["done"]:
        s.update(done=True, finished=now_iso())
    else:
        s["refreshed"] = now_iso()
    s["since"] = s.get(key) or s.get("since")
    s.pop("refresh_since", None)
    st.save()


def rest_issue_comments(g, repo, st, log, refresh):
    s = st.get("issue_comments")
    if s["done"] and not refresh:
        return
    rest_windowed(g, repo, st, log, "issue_comments", f"repos/{repo}/issues/comments", slim_issue_comment)


def rest_review_comments(g, repo, st, log, refresh):
    s = st.get("review_comments")
    if s["done"] and not refresh:
        return
    rest_windowed(g, repo, st, log, "review_comments", f"repos/{repo}/pulls/comments", slim_review_comment)


REST_STREAMS = {"repo": (rest_repo, False), "issues": (rest_issues, False), "releases": (rest_releases, False),
                "issue_comments": (rest_issue_comments, True), "review_comments": (rest_review_comments, True)}

# ---- GraphQL streams -------------------------------------------------------------------------------------------
REVIEW_FIELDS = "databaseId author{login} authorAssociation state submittedAt body"
PULLS_Q = """
query($owner:String!,$name:String!,$n:Int!,$after:String){
  repository(owner:$owner,name:$name){
    pullRequests(first:$n, after:$after, orderBy:{field:%(order)s,direction:%(dir)s}){
      pageInfo{hasNextPage endCursor}
      nodes{ number title createdAt updatedAt closedAt mergedAt state isDraft
        author{login __typename} authorAssociation mergedBy{login}
        %(stats)s baseRefName
        labels(first:30){nodes{name}} milestone{title}
        comments{totalCount} commits{totalCount} reviewThreads{totalCount} mergeCommit{oid}
        %(reviews)s } } } }"""
REVIEWS_DEEP = "reviews(first:100){totalCount pageInfo{hasNextPage endCursor} nodes{%s}}" % REVIEW_FIELDS
REVIEWS_WIDE = "reviews{totalCount}"
MORE_Q = """
query($owner:String!,$name:String!,$num:Int!,$after:String){
  repository(owner:$owner,name:$name){ pullRequest(number:$num){
    reviews(first:100, after:$after){ pageInfo{hasNextPage endCursor} nodes{%s} } } } }""" % REVIEW_FIELDS
STARS_Q = """
query($owner:String!,$name:String!,$after:String){
  repository(owner:$owner,name:$name){
    stargazers(first:100, after:$after, orderBy:{field:STARRED_AT,direction:ASC}){
      pageInfo{hasNextPage endCursor} edges{starredAt} } } }"""
FORKS_Q = """
query($owner:String!,$name:String!,$after:String){
  repository(owner:$owner,name:$name){
    forks(first:100, after:$after, orderBy:{field:CREATED_AT,direction:ASC}){
      pageInfo{hasNextPage endCursor} nodes{createdAt} } } }"""
LOGINS_Q = """
query($owner:String!,$name:String!,$after:String){
  repository(owner:$owner,name:$name){ defaultBranchRef{ target{ ... on Commit{
    history(first:100, after:$after){ pageInfo{hasNextPage endCursor}
      nodes{oid author{user{login}} committer{user{login}}} } } } } } }"""


def _review(pr_number, r):
    return {"id": r["databaseId"], "pr": pr_number, "user": (r.get("author") or {}).get("login"),
            "assoc": r.get("authorAssociation"), "state": r.get("state"), "submitted_at": r.get("submittedAt"),
            "body": r.get("body")}


def _pull(n):
    rv = n.get("reviews") or {}
    return {"number": n["number"], "title": n.get("title"), "created_at": n.get("createdAt"),
            "updated_at": n.get("updatedAt"), "closed_at": n.get("closedAt"), "merged_at": n.get("mergedAt"),
            "state": n.get("state"), "draft": n.get("isDraft"), "user": (n.get("author") or {}).get("login"),
            "user_type": (n.get("author") or {}).get("__typename"), "assoc": n.get("authorAssociation"),
            "merged_by": (n.get("mergedBy") or {}).get("login"), "additions": n.get("additions"),
            "deletions": n.get("deletions"), "changed_files": n.get("changedFiles"), "base": n.get("baseRefName"),
            "labels": [l["name"] for l in (n.get("labels") or {}).get("nodes") or []],
            "milestone": (n.get("milestone") or {}).get("title"),
            "comments": n["comments"]["totalCount"], "commits": n["commits"]["totalCount"],
            "review_threads": n["reviewThreads"]["totalCount"], "reviews": rv.get("totalCount"),
            "merge_commit": (n.get("mergeCommit") or {}).get("oid")}


def gql_pulls(g, repo, tier, st, log, refresh):
    """first pass: every PR in creation order; refresh: newest update first, until one older than the last run"""
    s = st.get("pulls")
    if s["done"] and not refresh:
        return
    owner, name = repo.split("/")
    deep = tier == DEEP
    first_pass = not s["done"]
    parts = {"order": "CREATED_AT" if first_pass else "UPDATED_AT", "dir": "ASC" if first_pass else "DESC",
             "reviews": REVIEWS_DEEP if deep else REVIEWS_WIDE}
    q = PULLS_Q % {**parts, "stats": "additions deletions changedFiles"}
    # a PR whose diff GitHub cannot size in time (fuzz corpora with tens of thousands of files) is read without its
    # line and file counts: the row keeps nulls there
    q_lite = PULLS_Q % {**parts, "stats": ""}
    lite = False
    stop_at = None if first_pass else s.get("since")
    started = now_iso()
    if first_pass:
        s.setdefault("started", started)
    n = s.get("page", 50 if deep else 100)
    after = s.get("cursor") if first_pass else None
    while True:
        try:
            d = g.graphql(q_lite if lite else q, {"owner": owner, "name": name, "n": n, "after": after})
        except TimeoutError as e:
            if n > 1:
                n = max(1, n // 4)
                log(f"{repo} pulls: GitHub timed out, page size -> {n}")
            elif not lite:
                lite = True
                log(f"{repo} pulls: one PR still times out; reading it without diff statistics")
            else:
                raise RuntimeError(f"a single PR cannot be read even without statistics: {str(e)[:120]}")
            time.sleep(3)
            continue
        conn = d["repository"]["pullRequests"]
        pulls, reviews, more = [], [], []
        hit_old = False
        for node in conn["nodes"]:
            if stop_at and node["updatedAt"] < stop_at:
                hit_old = True
                break
            pulls.append(_pull(node))
            if deep:
                rv = node["reviews"]
                reviews += [_review(node["number"], r) for r in rv["nodes"]]
                if rv["pageInfo"]["hasNextPage"]:
                    more.append({"pr": node["number"], "cursor": rv["pageInfo"]["endCursor"]})
        append_gz(st.dir / "reviews.jsonl.gz", reviews)
        append_gz(st.dir / "reviews_more_todo.jsonl.gz", more)
        s["rows"] += append_gz(st.dir / "pulls.jsonl.gz", pulls)
        after = conn["pageInfo"]["endCursor"]
        if first_pass:
            s["cursor"], s["page"] = after, n
        st.save()
        if s["rows"] % 2000 < n:
            log(f"{repo} pulls: {s['rows']:,} rows (graphql budget {g.remaining.get('graphql')})")
        if hit_old or not conn["pageInfo"]["hasNextPage"]:
            break
        lite = False
        if n < (50 if deep else 100):
            n = min(n * 2, 50 if deep else 100)  # recover after a slow stretch
    s.update(done=True, since=s.get("started", started) if first_pass else started)
    s["finished" if first_pass else "refreshed"] = now_iso()
    st.get("reviews_more")["done"] = False  # new overflow rows may have been queued
    st.save()
    log(f"{repo} pulls: done, {s['rows']:,} rows")


def gql_reviews_more(g, repo, tier, st, log, refresh):
    """PRs with more than 100 reviews: read the rest, one PR at a time"""
    if tier != DEEP:
        return
    s = st.get("reviews_more")
    if s["done"]:
        return
    owner, name = repo.split("/")
    todo = list(read_gz(st.dir / "reviews_more_todo.jsonl.gz") or [])
    start = s.get("index", 0)
    for i in range(start, len(todo)):
        pr, after = todo[i]["pr"], todo[i]["cursor"]
        while after:
            d = g.graphql(MORE_Q, {"owner": owner, "name": name, "num": pr, "after": after})
            rv = d["repository"]["pullRequest"]["reviews"]
            s["rows"] += append_gz(st.dir / "reviews.jsonl.gz", [_review(pr, r) for r in rv["nodes"]])
            after = rv["pageInfo"]["endCursor"] if rv["pageInfo"]["hasNextPage"] else None
        s["index"] = i + 1
        st.save()
    s.update(done=True, finished=now_iso())
    st.save()
    if todo:
        log(f"{repo} reviews_more: {len(todo) - start} PRs, {s['rows']:,} extra reviews in all")


def _gql_cursor_stream(g, repo, st, log, stream, query, pick, row, refresh, every=20000):
    s = st.get(stream)
    if s["done"] and not refresh:
        return
    owner, name = repo.split("/")
    after = s.get("cursor")
    while True:
        d = g.graphql(query, {"owner": owner, "name": name, "after": after})
        conn = pick(d)
        if conn is None:
            break
        s["rows"] += append_gz(st.dir / f"{stream}.jsonl.gz", [row(x) for x in conn.get("edges") or conn.get("nodes") or []])
        if conn["pageInfo"]["endCursor"]:
            after = s["cursor"] = conn["pageInfo"]["endCursor"]  # kept after the end: a refresh continues from here
        st.save()
        if s["rows"] % every < 100:
            log(f"{repo} {stream}: {s['rows']:,} rows (graphql budget {g.remaining.get('graphql')})")
        if not conn["pageInfo"]["hasNextPage"]:
            break
    s.update(done=True, finished=now_iso())
    st.save()
    log(f"{repo} {stream}: done, {s['rows']:,} rows")


def gql_stars(g, repo, tier, st, log, refresh):
    _gql_cursor_stream(g, repo, st, log, "stars", STARS_Q, lambda d: d["repository"]["stargazers"],
                       lambda e: {"t": e["starredAt"]}, refresh)


def gql_forks(g, repo, tier, st, log, refresh):
    _gql_cursor_stream(g, repo, st, log, "forks", FORKS_Q, lambda d: d["repository"]["forks"],
                       lambda n: {"t": n["createdAt"]}, refresh)


def gql_commit_logins(g, repo, tier, st, log, refresh):
    """commit -> GitHub login of its author, default branch. Skipped for a repo that carries a registered upstream's
    history (its authors resolve through the upstream and through e-mail). History runs newest first, so a refresh
    re-reads it from the top"""
    in_registry = {r[0] for r in REGISTRY}
    fork_of = next(r[3] for r in REGISTRY if r[0] == repo)
    if fork_of in in_registry:
        return
    s = st.get("commit_logins")

    def pick(d):
        ref = d["repository"]["defaultBranchRef"]
        return ref["target"]["history"] if ref else None

    def row(n):
        return {"oid": n["oid"], "a": ((n.get("author") or {}).get("user") or {}).get("login"),
                "c": ((n.get("committer") or {}).get("user") or {}).get("login")}

    if s["done"] and refresh:
        # history runs newest first, so a refresh reads from the top and stops at the first page that holds nothing new
        have = {r["oid"] for r in read_gz(st.dir / "commit_logins.jsonl.gz") or []}
        owner, name = repo.split("/")
        after, added = None, 0
        while True:
            conn = pick(g.graphql(LOGINS_Q, {"owner": owner, "name": name, "after": after}))
            if conn is None:
                break
            new = [row(n) for n in conn["nodes"] if n["oid"] not in have]
            added += append_gz(st.dir / "commit_logins.jsonl.gz", new)
            have.update(r["oid"] for r in new)
            after = conn["pageInfo"]["endCursor"]
            if not new or not conn["pageInfo"]["hasNextPage"]:
                break
        s["rows"] = s.get("rows", 0) + added
        s["refreshed"] = now_iso()
        st.save()
        if added:
            log(f"{repo} commit_logins: +{added} new commits")
        return
    _gql_cursor_stream(g, repo, st, log, "commit_logins", LOGINS_Q, pick, row, False)


GQL_STREAMS = {"pulls": gql_pulls, "reviews_more": gql_reviews_more, "commit_logins": gql_commit_logins,
               "stars": gql_stars, "forks": gql_forks}


# ---- drivers ---------------------------------------------------------------------------------------------------
def pick_repos(args):
    rows = [r for r in REGISTRY if r[1] != REF and (not args.tier or r[1] == args.tier) and (not args.repo or r[0] in args.repo)]
    if args.repo and len(rows) != len(args.repo):
        raise SystemExit(f"not in the registry: {set(args.repo) - {r[0] for r in rows}}")
    return rows


def run(worker, args):
    ensure_dirs()
    log = Log(f"harvest_{worker}{State.TAG}")
    g = GitHub(log=log)
    table = REST_STREAMS if worker == "rest" else GQL_STREAMS
    wanted = [x for x in (args.streams.split(",") if args.streams else table)]
    bad = [x for x in wanted if x not in table]
    if bad:
        raise SystemExit(f"unknown {worker} streams: {bad}")
    rows = pick_repos(args)
    log(f"== {worker} start: {len(rows)} repos, streams {wanted}, refresh={args.refresh}")
    # streams in priority order across all repos: the cheap, valuable ones first everywhere, then the bulky ones
    failures = []
    for stream in wanted:
        for repo, tier, _group, _fork in rows:
            st = State(repo, worker)
            try:
                if worker == "rest":
                    fn, deep_only = table[stream]
                    if deep_only and tier != DEEP:
                        continue
                    fn(g, repo, st, log, args.refresh)
                else:
                    table[stream](g, repo, tier, st, log, args.refresh)
            except Gone as e:
                st.get(stream).update(done=True, gone=str(e)[:200])
                st.save()
                log(f"{repo} {stream}: GONE ({e}); marked and skipped")
            except Exception as e:  # leave the state as it is: the next run resumes here
                failures.append((repo, stream, f"{type(e).__name__}: {e}"[:300]))
                log(f"{repo} {stream}: FAILED {type(e).__name__}: {str(e)[:300]}")
    log(f"== {worker} end: {g.calls:,} calls, {len(failures)} failed streams")
    for f in failures:
        log(f"   FAILED {f}")
    return 1 if failures else 0


def status():
    tot = {}
    print(f"{'repo':40} {'tier':5} " + " ".join(f"{s[:9]:>9}" for s in list(REST_STREAMS) + list(GQL_STREAMS)))
    for repo, tier, _g, _f in REGISTRY:
        if tier == REF:
            continue
        d = {**load_json(RAW / slug(repo) / "_state_rest.json"), **load_json(RAW / slug(repo) / "_state_graphql.json")}
        cells = []
        for s in list(REST_STREAMS) + list(GQL_STREAMS):
            x = d.get(s)
            cells.append(f"{'-':>9}" if not x else f"{x.get('rows', 0):>8,}{'' if x.get('done') else '…'}"[-9:].rjust(9))
            if x:
                tot[s] = tot.get(s, 0) + x.get("rows", 0)
        print(f"{repo:40} {tier:5} " + " ".join(cells))
    print("TOTAL".ljust(46), " ".join(f"{tot.get(s, 0):>9,}" for s in list(REST_STREAMS) + list(GQL_STREAMS)))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("worker", choices=["rest", "graphql", "status"])
    ap.add_argument("--tier", choices=["deep", "wide"])
    ap.add_argument("--repo", nargs="*")
    ap.add_argument("--streams")
    ap.add_argument("--refresh", action="store_true")
    ap.add_argument("--state-tag", default="", help="keep positions in _state_<worker>_<tag>.json (a side run beside a live worker)")
    ap.add_argument("--since", help="with --state-tag: start a windowed stream at this last-update time (ISO, Z)")
    ap.add_argument("--until", help="with --state-tag: stop once the stream has passed this last-update time (ISO, Z)")
    a = ap.parse_args()
    State.TAG = f"_{a.state_tag}" if a.state_tag else ""
    if (a.since or a.until) and not a.state_tag:
        raise SystemExit("--since / --until need --state-tag: a slice keeps its own positions and its own file")
    SLICE.update(since=a.since, until=a.until)
    if a.worker == "status":
        status()
    else:
        sys.exit(run(a.worker, a))
