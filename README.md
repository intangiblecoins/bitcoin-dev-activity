# Bitcoin development activity

Who writes, reviews and discusses Bitcoin's open-source software, counted from the public record: every commit in
98 repositories since `bitcoin/bitcoin`'s first public commit on August 30, 2009, every pull request, issue, comment
and review in Bitcoin Core, the BIPs and libsecp256k1, the bitcoin-dev mailing list and the Delving Bitcoin forum.

This repository holds three things:

- **The method**: what is counted and how (`METHOD.md`).
- **The scripts** that harvest the records and count them (`pipeline/`), so anyone can run the collection again.
- **A dashboard** (`dashboard/index.html`): one self-contained page over the counts in `data/`.

Everything published here is a count. **No table names a person.** Logins and names are used while counting and are
never written out.

## The figures, through December 31, 2026

<!-- figures:begin -->
| Figure | Value | What it is |
|---|---|---|
| `year` | 2026 | the latest complete year |
| `repositories` | 98 | repositories in the registry |
| `repositories_with_commits` | 96 | of those, with commits of their own |
| `all_commits` | 386,677 | commits in all repositories, all time |
| `all_contributors` | 6,372 | people who wrote them |
| `all_commits_year` | 44,510 | commits in all repositories in the latest year |
| `all_contributors_year` | 1,140 | people who wrote them (each person once) |
| `core_commits` | 34,662 | commits in `bitcoin/bitcoin`, all time |
| `core_contributors` | 1,230 | people who wrote them |
| `core_commits_year` | 2,926 | commits in `bitcoin/bitcoin` in the latest year |
| `core_contributors_year` | 158 | people who wrote them |
| `core_first_time_year` | 85 | of those, with no earlier commit |
| `core_share_year` | 7% | `bitcoin/bitcoin`'s share of the latest year's commits in all repositories |
| `core_prs_opened_year` | 2,625 | pull requests opened against `bitcoin/bitcoin` in the latest year |
| `core_prs_merged_year` | 1,551 | pull requests merged into `bitcoin/bitcoin` during the latest year |
| `core_discussion_year` | 55,569 | comments, inline review comments and reviews on `bitcoin/bitcoin` in the latest year |
| `mailing_list_messages` | 24,998 | messages in the mailing-list archive |
| `delving_posts` | 6,970 | posts in Delving Bitcoin's public topics |
| `bips` | 220 | documents in `bitcoin/bips` |
| `late_2024` | 460 of 2,664 (17%) | commits dated 2024 that entered `bitcoin/bitcoin`'s default branch after that year ended |
| `late_2025` | 397 of 2,516 (16%) | commits dated 2025 that entered `bitcoin/bitcoin`'s default branch after that year ended |
<!-- figures:end -->

Two cautions before quoting any of it. Commit counts measure volume, not difficulty or importance. And the latest
year is a floor: commits are dated when they were written and counted once they reach the default branch, so a
year keeps growing after it ends (see `late_2025` and `late_2024` above, and `METHOD.md` section 4).

## The dashboard

Open `dashboard/index.html` in a browser. It needs no server and makes no network request: the data is inside the
page. It covers Bitcoin Core (commits, contributors, pull requests, review, areas of the codebase, releases), the
BIPs, every repository in the registry with a per-repository explorer, and the two discussion venues.

`python3 tools/build_dashboard.py` rebuilds it from `data/`.

## The data

`data/` is 29 small CSV files and a manifest, about 140 KB in all. `DATA.md` describes every column. The ones most
people will want:

| File | What it holds |
|---|---|
| `repos.csv` | every repository: group, first commit, commits, contributors, stars |
| `repo_year.csv` | commits and contributors per repository and year |
| `group_year.csv`, `all_year.csv` | the same by part of the ecosystem, and for everything together |
| `history_by_year.csv` | Bitcoin Core, the BIPs and libsecp256k1 per year, with first-time contributors |
| `prs_by_year_opened.csv`, `prs_by_year_merged.csv` | pull requests, by year opened and by year merged |
| `discussion_by_year.csv`, `reviewers_by_year.csv`, `verdicts_by_year.csv` | comments, reviews, reviewers and written verdicts (ACK, NACK and their variants) |
| `core_areas.csv` | Bitcoin Core commits by area of the codebase |
| `mailing_list_by_year.csv`, `delving_by_month.csv`, `subjects_by_year.csv` | where developers talk, and about what |

## What is counted

- A **commit** is a non-merge commit on a repository's default branch, dated by its author date in UTC and counted
  once, in the repository it belongs to. A copy of another repository is credited only with the commits its origin
  does not have.
- A **contributor** is a person with at least one such commit in the period. One person's several names and
  addresses are joined where the public record allows. Automated accounts are left out.
- A **reviewer** is anyone who submitted a review, an inline comment or a written verdict on someone else's pull
  request.
- **Merged** is GitHub's merged flag.

`METHOD.md` has the rest: the registry, how identities are joined, the areas of the codebase, how verdicts are
read, what was checked against Git and against GitHub's own totals, and what is known to be imprecise.

## Check it

```
python3 verify.py
```

Standard library only, a few seconds, no network. It checks the checksums, that the tables agree with each other
wherever two of them state the same thing (a repository's years against its totals, the groups against the whole,
pull requests opened against merged plus closed plus open, the cohorts against the yearly contributors, and so
on), that no table can name a person, that the dashboard is the one the data builds, and that every figure quoted
above is the data's.

## Run it yourself

The harvest needs `git`, the GitHub command-line tool `gh` logged in to any account (public data only; the token is
read in memory and never written), Python 3.9 or later and `duckdb` (`pip install -r requirements.txt`). Everything
it downloads goes under `work/` (or wherever `DEV_ACTIVITY_ROOT` points).

```
python3 pipeline/repos.py                    # the registry: what will be harvested
python3 pipeline/harvest_git.py both         # mirror every repository, then list commits, changed files and tags
python3 pipeline/harvest_github.py rest      # issues, pull requests, comments (run beside the next one:
python3 pipeline/harvest_github.py graphql --streams pulls,reviews_more,commit_logins,forks   # details, reviews)
python3 pipeline/harvest_github.py status    # rows per repository and stream
python3 pipeline/harvest_list.py             # the mailing-list archive: clone, then parse
python3 pipeline/harvest_delving.py          # the forum's public topics
python3 pipeline/load.py                     # everything into one DuckDB file
python3 pipeline/derive.py                   # identities, code areas, review verdicts
python3 pipeline/build_data.py --through 2026-12-31   # the tables in data/
python3 tools/build_dashboard.py             # the dashboard
python3 verify.py
```

Both GitHub harvesters resume where they stopped, keep 400 requests of the hourly budget free for whatever else
the account is doing, and sleep until the budget resets. GitHub meters the two separately, which is why they run
side by side. A first harvest of all 98 repositories takes most of a day (the rate limit is the bottleneck) and
about 15 GB of disk, nearly all of it the Git mirrors. Running the same commands again with `--refresh` on the
two GitHub harvesters reads only what changed and takes under an hour.

A rebuild will not match `data/` to the last digit, for two honest reasons. The record keeps moving: commits dated
in past years keep arriving, pull requests get merged and closed, accounts are deleted. And the published counts of
people used a short list of hand corrections to identities that names individuals and is therefore not published
(`inputs/people_overrides.json` is the same file, empty). Rebuilt from the same harvest without it, one person is
counted as two: 1,231 contributors to `bitcoin/bitcoin` instead of 1,230 and 6,373 across all repositories instead of
6,372. No count of commits, pull requests, reviews or messages changes. With it, the scripts here reproduce `data/`
byte for byte.

## Layout

```
pipeline/    the harvesters, the loader, the rules, and build_data.py with tables.py (the definition of data/)
data/        the published counts, manifest.json and SHA256SUMS
dashboard/   index.html, built by tools/build_dashboard.py
inputs/      people_overrides.json (empty: see "Run it yourself")
tools/       build_dashboard.py
verify.py    the offline checks
```

## Limits

- The registry is a judgment, not a census: 98 repositories that matter to Bitcoin's open-source development,
  leaning toward projects with a long public history.
- Counts of people are slight overestimates, because some people remain split across two names.
- A repository derived from Bitcoin Core carries commits written for Bitcoin Core, so its contributor count
  overstates the people who work on the derivative itself.
- The three repositories harvested in depth have review figures. The others have commits, pull requests and issues
  only, and this release publishes their commits.
- Work done in private leaves no record here.

## License

Code: MIT (`LICENSE`). Data and documents: Creative Commons Attribution 4.0 (`LICENSE-DATA`). What comes from
where: `THIRD_PARTY.md`.
