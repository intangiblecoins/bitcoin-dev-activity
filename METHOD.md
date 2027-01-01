# Method

How the figures in `data/` are made, what each word means, what was checked and what is known to be imprecise.
The code is the definition; this document says the same in words and gives the reasons.

## 1. Sources

Four public records, read in bulk:

1. The Git history of every repository in the registry (`pipeline/repos.py`), cloned as a bare mirror.
2. GitHub's record of pull requests, issues, comments and reviews, through its REST and GraphQL interfaces.
3. The public archive of the bitcoin-development and bitcoin-dev mailing lists (a public-inbox mirror).
4. The public topics of the Delving Bitcoin forum.

Nothing else is used. There is no private source and no survey.

## 2. The registry

`pipeline/repos.py` lists 98 repositories, each with a depth and a group.

- **Deep** (30): the Bitcoin Core family. `bitcoin/bitcoin`, `bitcoin/bips`, `bitcoin-core/secp256k1`, and the
  libraries, tooling, websites and release-signing repositories around them. For these the harvest holds every
  commit, pull request, issue, comment and review.
- **Wide** (68): other node implementations, libraries, Lightning implementations, wallets and signing devices,
  servers, sidechains and second layers, and mining software. For these it holds every commit, pull request and
  issue, and no comment text.
- Five more repositories are mirrored only as references: they are the origins that a registered repository
  copied its history from, and they are needed to tell a copy's own commits from the ones it inherited. They are
  never counted.

The list is a judgment about which projects matter to Bitcoin's open-source development, not a census. It leans
toward projects with a long public history. A repository can be added with one line; the harvesters resume.

The published tables in depth (pull requests, issues, review) cover three repositories: `bitcoin/bitcoin`,
`bitcoin/bips` and `bitcoin-core/secp256k1`.

## 3. A commit

A commit is a **non-merge commit in the history of a repository's default branch**, dated by its **author date**
in UTC, and counted **once**, in the repository it belongs to.

- Merge commits are counted apart (`merge_commits`) and never as commits.
- A repository that began as a copy of another is credited only with the commits its origin does not have.
- A commit that is still in several repositories goes to the smallest of them, so a library whose history was
  merged into a larger project keeps its own commits.
- Two of the 98 repositories have no commits of their own under these rules: their history is another
  repository's. Commit figures therefore cover 96.
- A repository derived from Bitcoin Core carries changes that were written for Bitcoin Core before, or without,
  their merge there. Those count as its own commits, so its number of contributors overstates the people who
  work on the derivative itself.
- Author dates are set by the author. A handful are plainly wrong (before 2009, or in the future) and fall
  outside the period.

Commit counts measure volume. A one-line fix and a long rewrite can each be one commit, and a project whose
review habits favor many small commits will show more of them. They do not measure difficulty or importance.

## 4. A year is not finished when it ends

Because a commit is dated when it was written and counted when it has reached the default branch, a year keeps
gaining commits after it ends: the ones written in it and merged later. `data/core_late_landing.csv` measures
this for `bitcoin/bitcoin` from the branch's own history: of the commits dated 2025, 397 of 2,516 (16%) entered
the branch after December 31, 2025, and of those dated 2024, 460 of 2,664 (17%).

So the latest year's commits and contributors are a floor. They will rise as pull requests opened in that year
are merged. Compare the latest year with earlier ones with that in mind.

## 5. A person

A contributor is a person with at least one commit in the period. A commit carries a name and an address, and
one person often has several of each, so identities are joined, strongest evidence first
(`pipeline/derive.py`):

1. GitHub's own link between a commit and an account.
2. An address that GitHub issues to an account.
3. A commit name equal to the login of someone with merged pull requests in the same repository.
4. The same full name on an address that was already resolved.

A single-word name is only ever matched inside one repository. Where no account can be established the commit
name stands as the person. Some people remain split in two and some remain unidentified, so counts of people
are slight overestimates.

Automated accounts are left out of every count of people and of commits (`is_bot_login` in `pipeline/derive.py`).

The figures in `data/` were computed with a short list of hand corrections to identities. That list names
people, so it is not published; `inputs/people_overrides.json` is the same file with no entries. Section 12 says
how much the figures move without it.

**No table in `data/` names a person.** Logins and names are used while counting and are never written out.

## 6. Areas of the codebase

Each file path in `bitcoin/bitcoin` belongs to one area by rule, first match first (`AREAS` in
`pipeline/derive.py`). A commit takes the area that holds most of its changed lines. An update of a bundled
third-party library is vendored code whatever paths it touches. A commit that changes no file has no area (eight
of them in all, four in 2016 and four in 2020).

## 7. Pull requests and issues

- Pull requests are counted from GitHub's pull-request records, not from its issue list: the issue list leaves
  out pull requests of accounts that no longer exist (at the harvest it held 212 fewer than the records for
  `bitcoin/bitcoin`). `github_totals.csv` says how many pull requests have no author.
- Merged means GitHub's merged flag. It includes pull requests merged into release branches.
- `prs_by_year_opened.csv` groups pull requests by the year they were opened and says what had become of them
  by the cut-off. `prs_by_year_merged.csv` groups them by the year of the merge. The two answer different
  questions and their yearly figures differ.
- Days to merge are measured for merged pull requests, by year opened. Recent years are understated: their
  slow pull requests are still open.
- The backlog is what was open at the end of each month: opened before it and not closed by it.

## 8. Review

- A **reviewer** is anyone who submitted a review, an inline comment or a written verdict on a pull request
  opened by someone else.
- **Verdicts** are read from the text of comments and review summaries: the uppercase forms ACK, utACK, tACK,
  Code Review ACK, re-ACK, Concept ACK, Concept NACK and NACK, and their common variants (`ack_kind` in
  `pipeline/derive.py`). Quoted lines and code blocks are dropped first. Automated accounts are ignored.
- **Approvals per merged pull request** count the different people who wrote an approving verdict on it. A
  Concept ACK supports the idea without reviewing the code, so it is not counted as an approval.

## 9. Releases and BIPs

- Major releases of Bitcoin Core are read from the tags: 0.3.0 to 0.21.0, then 22.0 onward. A release's commits
  are the non-merge commits reachable from its tag and not from the major release before it.
- Each document in `bitcoin/bips` is read from its header: number, title, layer, status, type, and the date it
  was assigned or created. A document with no layer is filed under Process and Informational.

## 10. Where developers talk, and about what

- The mailing list is counted by send date; senders are distinct display names, so one person who wrote under
  two spellings is two senders.
- Delving Bitcoin is counted from its public topics: posts, distinct accounts and topics begun.
- **Subjects** are keyword lists (`TOPICS` in `pipeline/build_data.py`) matched against thread subjects, forum
  topic titles, and the titles of pull requests and issues in `bitcoin/bitcoin` and `bitcoin/bips`. Only the
  message or title that begins a thread is matched. A title can count under several subjects, and many match
  none. The lists are a reading aid, not a classification.

## 11. What was checked, and how

- **Commits against Git itself.** The commits of `bitcoin/bitcoin` per year equal what `git log --no-merges`
  gives for the same branch in every year from 2009 to 2026, once the six commits by an automated account are
  removed (34,662 of 34,668).
- **Pull requests and issues against GitHub's search.** For `bitcoin/bitcoin` at the cut-off, GitHub's own
  search counted 1,551 pull requests merged during 2026, 1,392 opened in 2026 and merged, 475 issues opened in
  2026, 9,379 issues in all and 412 open: each equal to the figure here. It counted 2,621 pull requests opened
  in 2026 against 2,625 here, because the search, like the issue list, hides the pull requests of accounts that
  no longer exist.
- **Comments against each thread's counter.** GitHub reports how many comments each issue and pull request has.
  The harvest holds 252,871 of the 253,042 it reports for `bitcoin/bitcoin` (99.93%), 10,738 of 10,801 for
  `bitcoin/bips` and 9,852 of 9,859 for `bitcoin-core/secp256k1`.
- **Completeness before counting.** A review count is only built once every pass that feeds it has reached its
  last page, including the second pass that fetches a pull request's reviews beyond its first 100. Without that
  pass the busiest pull requests come out short.
- **Ties.** Every ranked query breaks ties on a key, so two builds from the same harvest are identical.
- **The published files.** `verify.py` checks the checksums, that the tables agree with each other wherever
  two of them state the same thing, that the dashboard is the one the data builds, and that the figures quoted
  in the README are the data's.

## 12. Known imprecision

- **Identity.** Without the unpublished hand corrections (section 5) a rebuild from the same harvest counts one
  person as two: 1,231 contributors to `bitcoin/bitcoin` instead of 1,230, and 6,373 across all repositories
  instead of 6,372. Every other count is identical. With the corrections, the scripts here reproduce `data/` byte
  for byte.
- **Stars over time are not available.** `repos.csv` has each repository's stars on the day of the harvest and
  no history.
- **A fork counter is not a list of forks.** GitHub's counter includes forks of forks.
- **Accounts that no longer exist** appear with no user. Their comments are counted and belong to nobody; their
  commits keep the commit's name.
- **Inline review comments** are read in windows by time of last update and, unlike ordinary comments, have no
  per-thread counter to be checked against.
- **The mailing-list archive** holds what the public mirror holds on the day of the harvest.
- **Private work is invisible.** Security fixes prepared in private, design done in person, and review given
  outside GitHub leave no record here.
