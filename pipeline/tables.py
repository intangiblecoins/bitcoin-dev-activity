#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""The published dataset, defined once: counts only.

write(F, out) turns the facts that build_data.py computes into the CSV files of data/ and data/manifest.json.
Every table here is a count, a share or a duration. No table names a person: no login, no display name, no
address. The only names are those of repositories, groups of repositories, releases and BIPs.

Standard library only.
"""
import csv
import hashlib
import json
import os

DEEP = ("bitcoin/bitcoin", "bitcoin/bips", "bitcoin-core/secp256k1")


def fmt(v):
    """one spelling per value, so two builds from the same harvest are byte-identical"""
    if v is None:
        return ""
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, float):
        s = f"{round(v, 6):.6f}".rstrip("0").rstrip(".")
        return s if s not in ("", "-0") else "0"
    return str(v)


def _table(rows, columns):
    """columns: [(header, key or function)]"""
    return [h for h, _ in columns], [[fmt(k(r) if callable(k) else r.get(k)) for _, k in columns] for r in rows]


def _per_repo(section, key, columns):
    rows = []
    for repo in DEEP:
        for r in (section.get(repo) or {}).get(key) or []:
            rows.append(dict(r, repo=repo))
    return _table(rows, [("repo", "repo")] + columns)


def tables(F):
    """{file name: (header, rows)} in a fixed order"""
    core, eco, git, gh, v, bips = F["core"], F["eco"], F.get("git", {}), F.get("github", {}), F.get("venues", {}), F.get("bips", {})
    hist = dict(git, **{DEEP[0]: core})
    out = {}
    # ---- every repository ----
    out["repos.csv"] = _table(eco["repos"], [
        ("repo", "repo"), ("group", "grp"), ("depth", "tier"), ("fork_of", "fork_of"), ("created", "created_at"), ("stars", "stars"),
        ("forks", "forks"), ("language", "language"), ("archived", "archived"), ("license", "license"), ("commits", "commits"),
        ("contributors", "authors"), ("first_commit", "first_commit"), ("last_commit", "last_commit"),
        ("commits_last_year", "commits_last_year"), ("contributors_last_year", "authors_last_year"), ("commits_prev_year", "commits_prev_year")])
    out["repo_year.csv"] = _table(eco["by_repo_year"], [("repo", "repo"), ("year", "y"), ("commits", "commits"), ("contributors", "authors")])
    out["group_year.csv"] = _table(eco["by_group_year"], [("group", "grp"), ("year", "y"), ("commits", "commits"), ("contributors", "authors"), ("repos", "repos")])
    out["all_year.csv"] = _table(eco["all_by_year"], [("year", "y"), ("commits", "commits"), ("contributors", "authors"), ("repos", "repos")])
    out["group_core_overlap.csv"] = _table(eco["core_overlap"], [
        ("group", "grp"), ("people", "people"), ("also_in_bitcoin_core", "also_core"), ("commits", "commits"), ("commits_by_core_people", "commits_by_core_people")])
    out["repos_per_person.csv"] = _table(eco["repos_per_person"], [("repos", "repos"), ("people", "people")])
    # ---- the three repositories harvested in depth: history from git ----
    out["history_by_year.csv"] = _per_repo(hist, "by_year", [
        ("year", "y"), ("commits", "commits"), ("merge_commits", "merges"), ("contributors", "authors"), ("first_time_contributors", "new_authors")])
    out["history_concentration.csv"] = _per_repo(hist, "concentration", [
        ("year", "y"), ("contributors", "authors"), ("top1_share", "top1"), ("top5_share", "top5"), ("top10_share", "top10"), ("top25_share", "top25"),
        ("contributors_for_half", "half"), ("one_commit_contributors", "one_commit_authors")])
    # ---- bitcoin/bitcoin only ----
    out["core_areas.csv"] = _table(core["area_by_year"], [("year", "y"), ("area", "area"), ("commits", "commits"), ("lines", "lines")])
    out["core_cohorts.csv"] = _table(core["cohorts"], [("first_year", "cohort"), ("year", "y"), ("active", "active")])
    out["core_years_active.csv"] = _table(core["tenure"], [("years_active", "n_years"), ("people", "people"), ("commits", "commits")])
    out["core_commits_per_contributor.csv"] = _table(core["commits_per_author"], [("commits_each", "bucket"), ("people", "people"), ("commits", "commits")])
    out["core_releases.csv"] = _table(core["releases"], [
        ("tag", "tag"), ("date", "date"), ("days_since_previous", "days_since_prev"), ("commits", "commits"), ("contributors", "authors")])
    out["core_late_landing.csv"] = _table(core.get("late_landing") or [], [("year", "y"), ("commits", "commits"), ("merged_after_year_end", "late")])
    # ---- the three repositories harvested in depth: pull requests, issues and review, from GitHub ----
    out["prs_by_year_opened.csv"] = _per_repo(gh, "prs_by_year", [
        ("year_opened", "y"), ("opened", "opened"), ("merged", "merged"), ("closed_unmerged", "closed_unmerged"),
        ("still_open", lambda r: r["opened"] - r["merged"] - r["closed_unmerged"]), ("authors", "authors"),
        ("median_days_to_merge", "median_days_to_merge"), ("p90_days_to_merge", "p90_days_to_merge"), ("median_lines_changed", "median_lines")])
    out["prs_by_year_merged.csv"] = _per_repo(gh, "merged_by_year", [
        ("year_merged", "y"), ("merged", "merged"), ("authors", "authors"), ("additions", "additions"), ("deletions", "deletions")])
    out["issues_by_year.csv"] = _per_repo(gh, "issues_by_year", [
        ("year_opened", "y"), ("opened", "opened"), ("closed", "closed"), ("authors", "openers"), ("median_days_to_close", "median_days_to_close")])
    out["backlog_by_month.csv"] = _per_repo(gh, "backlog", [("month", "ym"), ("open_prs", "open_prs"), ("open_issues", "open_issues")])
    out["discussion_by_year.csv"] = _per_repo(gh, "discussion_by_year", [
        ("year", "y"), ("comments", "issue_comments"), ("commenters", "commenters"), ("inline_review_comments", "review_comments"),
        ("reviews", "reviews"), ("review_submitters", "reviewers"), ("comments_by_automated_accounts", "bot_comments")])
    out["reviewers_by_year.csv"] = _per_repo(gh, "reviewers_by_year", [
        ("year", "y"), ("reviewers", "reviewers"), ("prs_reviewed", "prs_reviewed"), ("review_events", "events")])
    out["verdicts_by_year.csv"] = _per_repo(gh, "acks_by_year", [("year", "y"), ("verdict", "kind"), ("count", "n"), ("people", "people")])
    out["approvals_per_merged_pr.csv"] = _per_repo(gh, "acks_per_merged_pr", [
        ("year_merged", "y"), ("merged", "merged"), ("mean_approvers", "mean_ackers"), ("median_approvers", "median_ackers"), ("merged_with_no_written_approval", "no_ack")])
    out["github_totals.csv"] = _table([dict(gh[r]["total"], repo=r) for r in DEEP if r in gh], [
        ("repo", "repo"), ("prs", "prs"), ("merged_prs", "merged_prs"), ("open_prs", "open_prs"), ("prs_with_no_author", "prs_no_author"),
        ("issues", "issues"), ("open_issues", "open_issues")])
    # ---- Bitcoin Improvement Proposals ----
    out["bips.csv"] = _table(bips.get("catalog") or [], [("bip", "bip"), ("title", "title"), ("layer", "layer"), ("status", "status"), ("type", "type"), ("date", "date")])
    out["bips_by_year_layer.csv"] = _table(
        [{"y": int(y), "layer": layer, "n": n} for y, d in sorted((bips.get("by_year_layer") or {}).items(), key=lambda kv: int(kv[0])) for layer, n in sorted(d.items())],
        [("year", "y"), ("layer", "layer"), ("bips", "n")])
    # ---- where developers talk ----
    out["mailing_list_by_year.csv"] = _table(v.get("ml_by_year") or [], [("year", "y"), ("messages", "posts"), ("senders", "posters"), ("threads_started", "threads")])
    out["delving_by_month.csv"] = _table(v.get("delving_by_month") or [], [("month", "m"), ("posts", "posts"), ("posters", "users"), ("topics_started", "topics")])
    out["delving_by_year.csv"] = _table(v.get("delving_by_year") or [], [("year", "y"), ("posts", "posts"), ("posters", "users"), ("topics_started", "topics")])
    subjects = []
    for source, d in (("mailing_list", v.get("ml_topics")), ("delving", v.get("delving_topics")), ("github", gh.get("topics"))):
        for subject in F.get("topics") or sorted(d or {}):
            for y, n in sorted(((d or {}).get(subject) or {}).items(), key=lambda kv: int(kv[0])):
                subjects.append({"source": source, "subject": subject, "y": int(y), "n": n})
    out["subjects_by_year.csv"] = _table(subjects, [("source", "source"), ("subject", "subject"), ("year", "y"), ("new_threads", "n")])
    return out


def manifest(F):
    core, eco, v, bips = F["core"], F["eco"], F.get("venues", {}), F.get("bips", {})
    ml, dv = v.get("ml_total") or [None] * 3, v.get("delving_total") or [None] * 3
    return {
        "through": F["through"],
        "partial_year": F.get("partial_year"),
        "bitcoin_core": {"commits": core["total"]["commits"], "contributors": core["total"]["authors"],
                         "first_commit": core["total"]["first"], "last_commit": core["total"]["last"]},
        "all_repositories": {"in_the_registry": len(eco["repos"]), "with_commits_of_their_own": eco["repos_with_history"],
                             "commits": eco["commits_total"], "contributors": eco["people_total"]},
        "mailing_list": {"messages": ml[0], "first": ml[1], "last": ml[2]},
        "delving": {"posts": dv[0], "topics": dv[1], "accounts": dv[2]},
        "bips": {"total": bips.get("total"), "by_status": bips.get("by_status"), "by_layer": bips.get("by_layer"), "by_type": bips.get("by_type")},
        "subjects": F.get("topics"),
        "areas": core.get("area_order"),
    }


def write(F, out):
    """writes every table, manifest.json and SHA256SUMS into `out`; returns the file names"""
    os.makedirs(out, exist_ok=True)
    names = []
    for name, (header, rows) in tables(F).items():
        with open(os.path.join(out, name), "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f, lineterminator="\n")
            w.writerow(header)
            w.writerows(rows)
        names.append(name)
    with open(os.path.join(out, "manifest.json"), "w", encoding="utf-8") as f:
        json.dump(manifest(F), f, indent=1, ensure_ascii=False, sort_keys=True)
        f.write("\n")
    names.append("manifest.json")
    with open(os.path.join(out, "SHA256SUMS"), "w", encoding="utf-8") as f:
        for name in sorted(names):
            with open(os.path.join(out, name), "rb") as g:
                f.write(f"{hashlib.sha256(g.read()).hexdigest()}  {name}\n")
    return names
