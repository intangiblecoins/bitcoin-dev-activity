# Other people's work in this repository

The code here is mine and is under the MIT license in `LICENSE`. The data and the documents are under Creative
Commons Attribution 4.0 (`LICENSE-DATA`). No file of anyone else's is copied here.

Everything in `data/` is a count, a share or a duration computed from public records. No commit, comment, message
or post is redistributed, and no table names a person.

## The repositories

- Source: the public Git history of the repositories listed in `data/repos.csv`, each cloned from GitHub.
- What is used: the number of commits and of distinct authors per repository and year, release tags of
  `bitcoin/bitcoin`, and for `bitcoin/bitcoin` the paths each commit changes. Each repository remains under its own
  license; none of its code is here.

## GitHub

- Source: GitHub's REST and GraphQL interfaces, read with an ordinary account's token.
- What is used: counts of pull requests, issues, comments and reviews, their dates and states, and each
  repository's public details (creation date, stars, forks, language, license). Logins are used while counting and
  are not published.

## Bitcoin Improvement Proposals

- Source: the header of each document in `bitcoin/bips`.
- What is used: number, title, layer, status, type and date, in `data/bips.csv`. The proposals themselves are not
  copied; each carries its own license.

## The bitcoin-dev mailing list

- Source: the public archive of the bitcoin-development and bitcoin-dev lists kept at gnusha.org as a public-inbox
  mirror, which invites cloning.
- What is used: the number of messages, of distinct sender names and of new threads per year, and how many thread
  subjects match each keyword list.

## Delving Bitcoin

- Source: the public topics of the forum at delvingbitcoin.org.
- What is used: the number of posts, of distinct accounts and of new topics per month and year, and how many
  topic titles match each keyword list.
