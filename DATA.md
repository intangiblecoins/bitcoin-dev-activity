# Data, column by column

Every file in `data/` is a CSV in UTF-8 with a header row, or JSON. Every figure is a count, a share (0 to 1) or a
number of days. No table names a person. Years and dates are UTC. The cut-off is in `data/manifest.json`.

Two words used throughout:

- **commits**: non-merge commits on the default branch, dated by author date, each counted once in the repository it belongs to.
- **contributors**: distinct people with at least one such commit in the period; automated accounts are left out.

## `data/repos.csv`

One row per repository in the registry.

| Column | Meaning |
|---|---|
| `repo` | the repository, `owner/name` |
| `group` | the part of the ecosystem the repository is filed under |
| `depth` | `deep` = commits, pull requests, issues, every comment and review; `wide` = commits, pull requests and issues |
| `fork_of` | the repository in the registry it began as a copy of, if any; its own commits are those its origin does not have |
| `created` | the day the repository was created on GitHub |
| `stars` | GitHub stars on the day of the harvest |
| `forks` | GitHub's fork counter on the day of the harvest (the whole network: forks of forks included) |
| `language` | GitHub's main language |
| `archived` | `true` if archived on GitHub |
| `license` | GitHub's license tag |
| `commits` | non-merge commits on the default branch, dated by author date, each counted once in the repository it belongs to |
| `contributors` | distinct people with at least one such commit in the period; automated accounts are left out |
| `first_commit` | author date of its earliest commit |
| `last_commit` | author date of its latest commit before the cut-off |
| `commits_last_year` | commits dated in the cut-off's year |
| `contributors_last_year` | contributors in the cut-off's year |
| `commits_prev_year` | commits dated in the year before |

## `data/repo_year.csv`

Commits and contributors per repository and year.

| Column | Meaning |
|---|---|
| `repo` | the repository, `owner/name` |
| `year` | calendar year (UTC) |
| `commits` | non-merge commits on the default branch, dated by author date, each counted once in the repository it belongs to |
| `contributors` | distinct people with at least one such commit in the period; automated accounts are left out |

## `data/group_year.csv`

The same per group of repositories. A person active in several groups is counted in each.

| Column | Meaning |
|---|---|
| `group` | the part of the ecosystem the repository is filed under |
| `year` | calendar year (UTC) |
| `commits` | non-merge commits on the default branch, dated by author date, each counted once in the repository it belongs to |
| `contributors` | distinct people with at least one such commit in the period; automated accounts are left out |
| `repos` | repositories of the group with a commit in the year |

## `data/all_year.csv`

All repositories together. Each person is counted once.

| Column | Meaning |
|---|---|
| `year` | calendar year (UTC) |
| `commits` | non-merge commits on the default branch, dated by author date, each counted once in the repository it belongs to |
| `contributors` | distinct people with at least one such commit in the period; automated accounts are left out |
| `repos` | repositories with a commit in the year |

## `data/group_core_overlap.csv`

Of the people who have committed to each group outside `bitcoin/bitcoin`, how many have also committed to `bitcoin/bitcoin`.

| Column | Meaning |
|---|---|
| `group` | the part of the ecosystem the repository is filed under |
| `people` | distinct people |
| `also_in_bitcoin_core` | of those people, the ones with a commit in `bitcoin/bitcoin` |
| `commits` | the group's commits outside `bitcoin/bitcoin` |
| `commits_by_core_people` | of those commits, the ones by people who have also committed to `bitcoin/bitcoin` |

## `data/repos_per_person.csv`

How many repositories each person has committed to.

| Column | Meaning |
|---|---|
| `repos` | number of repositories (6 = six or more) |
| `people` | distinct people |

## `data/history_by_year.csv`

Commits and people per year for the three repositories harvested in depth.

| Column | Meaning |
|---|---|
| `repo` | the repository, `owner/name` |
| `year` | calendar year (UTC) |
| `commits` | non-merge commits on the default branch, dated by author date, each counted once in the repository it belongs to |
| `merge_commits` | merge commits on the default branch (not counted as commits) |
| `contributors` | distinct people with at least one such commit in the period; automated accounts are left out |
| `first_time_contributors` | contributors whose first commit to the repository fell in the year |

## `data/history_concentration.csv`

How much of each year's commits its most active contributors wrote.

| Column | Meaning |
|---|---|
| `repo` | the repository, `owner/name` |
| `year` | calendar year (UTC) |
| `contributors` | distinct people with at least one such commit in the period; automated accounts are left out |
| `top1_share` | share of the year's commits by its most active contributor |
| `top5_share` | by its five most active |
| `top10_share` | by its 10 most active |
| `top25_share` | by its 25 most active |
| `contributors_for_half` | the smallest number of contributors who together wrote half of the year's commits |
| `one_commit_contributors` | contributors with exactly one commit in the year |

## `data/core_areas.csv`

`bitcoin/bitcoin` commits by area of the codebase. Each commit is assigned to the area holding most of its changed lines; a commit that changes no file has no area.

| Column | Meaning |
|---|---|
| `year` | calendar year (UTC) |
| `area` | the area (the path rules are in `pipeline/derive.py`) |
| `commits` | non-merge commits on the default branch, dated by author date, each counted once in the repository it belongs to |
| `lines` | lines added plus deleted by those commits |

## `data/core_cohorts.csv`

Of the people whose first commit to `bitcoin/bitcoin` fell in `first_year`, how many had a commit in each later year.

| Column | Meaning |
|---|---|
| `first_year` | the year of the group's first commits |
| `year` | calendar year (UTC) |
| `active` | people of the group with a commit in `year` |

## `data/core_years_active.csv`

`bitcoin/bitcoin` contributors by the number of different calendar years they committed in.

| Column | Meaning |
|---|---|
| `years_active` | number of different years with a commit |
| `people` | distinct people |
| `commits` | commits by those people |

## `data/core_commits_per_contributor.csv`

`bitcoin/bitcoin` contributors by how many commits they have.

| Column | Meaning |
|---|---|
| `commits_each` | the range of commits per person |
| `people` | distinct people |
| `commits` | commits by those people |

## `data/core_releases.csv`

Major releases of Bitcoin Core, from the tags (0.3.0 to 0.21.0, then 22.0 onward).

| Column | Meaning |
|---|---|
| `tag` | the release tag |
| `date` | the tag's date |
| `days_since_previous` | days since the major release before it |
| `commits` | non-merge commits reachable from the tag and not from the major release before it |
| `contributors` | their distinct authors |

## `data/core_late_landing.csv`

How much of a year's commits entered the default branch after the year ended. Commits are dated when written, so a year keeps growing.

| Column | Meaning |
|---|---|
| `year` | calendar year (UTC) |
| `commits` | the year's commits on the default branch at the cut-off |
| `merged_after_year_end` | of those, the ones that entered the branch after December 31 of the year |

## `data/prs_by_year_opened.csv`

Pull requests by the year they were opened, and what became of them by the cut-off.

| Column | Meaning |
|---|---|
| `repo` | the repository, `owner/name` |
| `year_opened` | the year the pull requests were opened |
| `opened` | pull requests opened |
| `merged` | of those, merged by the cut-off (GitHub's merged flag) |
| `closed_unmerged` | closed without merging |
| `still_open` | open at the cut-off |
| `authors` | distinct accounts that opened them |
| `median_days_to_merge` | median days from opening to merge, for those merged |
| `p90_days_to_merge` | the 90th percentile of the same |
| `median_lines_changed` | median of lines added plus deleted, for those merged |

## `data/prs_by_year_merged.csv`

Pull requests by the year they were merged.

| Column | Meaning |
|---|---|
| `repo` | the repository, `owner/name` |
| `year_merged` | the year of the merge |
| `merged` | pull requests merged |
| `authors` | distinct accounts whose pull requests were merged |
| `additions` | lines added |
| `deletions` | lines deleted |

## `data/issues_by_year.csv`

Issues (pull requests excluded) by the year they were opened.

| Column | Meaning |
|---|---|
| `repo` | the repository, `owner/name` |
| `year_opened` | the year the issues were opened |
| `opened` | issues opened |
| `closed` | of those, closed by the cut-off |
| `authors` | distinct accounts that opened them |
| `median_days_to_close` | median days from opening to closing, for those closed |

## `data/backlog_by_month.csv`

Pull requests and issues open at the end of each month (the last row stops at the cut-off).

| Column | Meaning |
|---|---|
| `repo` | the repository, `owner/name` |
| `month` | the month, `YYYY-MM` |
| `open_prs` | pull requests opened and not yet closed |
| `open_issues` | issues opened and not yet closed |

## `data/discussion_by_year.csv`

Comments and reviews written per year. Comments by automated accounts are counted apart.

| Column | Meaning |
|---|---|
| `repo` | the repository, `owner/name` |
| `year` | calendar year (UTC) |
| `comments` | comments on pull requests and issues |
| `commenters` | distinct accounts that wrote them |
| `inline_review_comments` | comments attached to lines of code |
| `reviews` | submitted reviews |
| `review_submitters` | distinct accounts that submitted a review |
| `comments_by_automated_accounts` | comments by automated accounts, not in `comments` |

## `data/reviewers_by_year.csv`

People who reviewed someone else's pull request: a review, an inline comment or a written verdict.

| Column | Meaning |
|---|---|
| `repo` | the repository, `owner/name` |
| `year` | calendar year (UTC) |
| `reviewers` | distinct reviewers |
| `prs_reviewed` | pull requests they reviewed |
| `review_events` | reviews, inline comments and verdicts counted |

## `data/verdicts_by_year.csv`

Written review verdicts (ACK, NACK and their variants) read from comments and review summaries.

| Column | Meaning |
|---|---|
| `repo` | the repository, `owner/name` |
| `year` | calendar year (UTC) |
| `verdict` | the kind of verdict |
| `count` | verdicts written |
| `people` | distinct accounts that wrote one |

## `data/approvals_per_merged_pr.csv`

How many different people approved each merged pull request in writing (Concept ACKs are not approvals).

| Column | Meaning |
|---|---|
| `repo` | the repository, `owner/name` |
| `year_merged` | the year of the merge |
| `merged` | pull requests merged |
| `mean_approvers` | mean number of approvers per merged pull request |
| `median_approvers` | the median |
| `merged_with_no_written_approval` | merged pull requests with no written approval found |

## `data/github_totals.csv`

All-time totals for the three repositories harvested in depth.

| Column | Meaning |
|---|---|
| `repo` | the repository, `owner/name` |
| `prs` | pull requests opened |
| `merged_prs` | pull requests merged |
| `open_prs` | pull requests open at the harvest |
| `prs_with_no_author` | pull requests whose author's account no longer exists |
| `issues` | issues opened |
| `open_issues` | issues open at the harvest |

## `data/bips.csv`

One row per document in `bitcoin/bips`, from its header.

| Column | Meaning |
|---|---|
| `bip` | the BIP's number |
| `title` | its title |
| `layer` | its layer; documents without one are filed as Process and Informational |
| `status` | its status |
| `type` | its type |
| `date` | the date it was assigned, or created |

## `data/bips_by_year_layer.csv`

BIPs by the year in their header and their layer.

| Column | Meaning |
|---|---|
| `year` | calendar year (UTC) |
| `layer` | the layer |
| `bips` | number of BIPs |

## `data/mailing_list_by_year.csv`

The bitcoin-dev mailing list.

| Column | Meaning |
|---|---|
| `year` | calendar year (UTC) |
| `messages` | messages sent |
| `senders` | distinct sender names |
| `threads_started` | messages that begin a thread |

## `data/delving_by_month.csv`

Delving Bitcoin, per month.

| Column | Meaning |
|---|---|
| `month` | the month, `YYYY-MM` |
| `posts` | posts in public topics |
| `posters` | distinct accounts that posted |
| `topics_started` | topics begun |

## `data/delving_by_year.csv`

Delving Bitcoin, per year.

| Column | Meaning |
|---|---|
| `year` | calendar year (UTC) |
| `posts` | posts in public topics |
| `posters` | distinct accounts that posted |
| `topics_started` | topics begun |

## `data/subjects_by_year.csv`

How many new threads or titles match each subject's keyword list. A title can match several subjects, and many match none.

| Column | Meaning |
|---|---|
| `source` | `mailing_list` (thread subjects), `delving` (topic titles) or `github` (pull request and issue titles of `bitcoin/bitcoin` and `bitcoin/bips`) |
| `subject` | the subject (the keyword lists are in `pipeline/build_data.py`) |
| `year` | calendar year (UTC) |
| `new_threads` | threads, topics or titles begun in the year that match |

## `data/manifest.json`

The cut-off (`through`), whether its year is incomplete (`partial_year`), the all-time totals for `bitcoin/bitcoin`, for
all repositories, for the mailing list and for the forum, the BIP counts by status, layer and type, and the lists of
subjects and code areas in their display order.

## `data/SHA256SUMS`

The SHA-256 of every other file in `data/`. `verify.py` checks it.
