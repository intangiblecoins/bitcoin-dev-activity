#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Derived tables, written into DB/activity.duckdb after load.py.

    derive.py [people] [areas] [acks]      # default: all three

people  one key per person. A commit's author is a name and an e-mail address; a person is a GitHub login where one can
        be established, otherwise the name. Evidence, strongest first: GitHub's own commit -> account link, a GitHub
        no-reply address, a commit name equal to the login of someone with merged pull requests in that repository,
        the same full name on an address that did resolve. Hand corrections are read from inputs/people_overrides.json
        at the top of this tree, or from the file named by the environment variable DEV_ACTIVITY_OVERRIDES.
        -> commit_person(sha, author, committer), people(person, display, kind, is_bot)
areas   bitcoin/bitcoin only: every path -> one of the areas below (first matching rule wins), then each commit ->
        the area that holds most of its changed lines. -> path_area(path, area), commit_area(sha, area, lines)
acks    review verdicts written in pull request comments and review summaries (ACK, utACK, tACK, Concept ACK, NACK,
        ...), quoted text and bots left out. -> acks(repo, pr, person, kind, ts, source)

The overrides file is one JSON object. The copy in this tree is empty: identities then rest on the evidence above.
    email_login   {e-mail address: GitHub login}    an address that belongs to a login
    alias         {person key: person key}          two keys that are one person
    display       {person key: name to show}
    bots          [person key]                      automated accounts that the login rules do not catch
    _reasons      free text, not read
A person key is a login in lower case or, for a person with no login, name:<name> with the name in lower case and
reduced to ASCII letters, digits and single spaces.

Names, logins and addresses stay in the work directory's database; build_data.py publishes counts only. Needs the
`duckdb` Python package.
"""
import os
import re
import sys
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))  # the sibling modules import under `python -I` too

import duckdb

from common import DB_FILE, TREE, Log, load_json

log = Log("derive")
OVERRIDES = Path(os.environ.get("DEV_ACTIVITY_OVERRIDES") or TREE / "inputs" / "people_overrides.json")
NOREPLY = re.compile(r"^(?:\d+\+)?([A-Za-z0-9-]+)@users\.noreply\.github\.com$", re.I)
GENERIC_NAMES = {"", "merge script", "unknown", "root", "ubuntu", "user", "bitcoin", "github", "none", "admin", "test",
                 "no author", "your name", "name", "dev", "developer", "anonymous", "author", "me", "git", "nobody",
                 "github actions", "github action", "builder", "ci", "bot", "travis ci", "runner"}
# automated accounts; a login that ends in [bot] or -bot is caught by is_bot_login() and is not listed here
BOT_LOGINS = {"drahtbot", "dependabot", "dependabot-preview", "github-actions", "renovate", "transifex-integration",
              "bitcoin-core-ci", "codecov", "codecov-io", "coveralls", "stale", "mergify", "netlify", "vercel",
              "greenkeeper", "weblate", "allcontributors", "imgbot", "lgtm-com", "cla-assistant",
              "claassistantio", "bors", "actions-user", "web-flow", "copilot", "github-merge-queue",
              "gitter-badger", "rust-bitcoin-ci", "lightninglabs-deploy", "merge-script", "pre-commit-ci",
              "deepsource-autofix", "sonarcloud", "kodiakhq", "restyled-io", "sourcery-ai", "coderabbitai", "trezor-ci",
              "blockstream-ci", "translatewiki", "hosted-weblate"}


def norm(s):
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode()
    return " ".join(re.sub(r"[^a-z0-9 ]+", " ", s.lower()).split())


def placeholder(login):
    """accounts GitHub attaches to commits that belong to no one person: the web editor, and the stand-in accounts
    that hold a project's pre-GitHub (SVN) authors together (their logins start with non-github-)"""
    l = (login or "").lower()
    return l in ("web-flow", "ghost", "invalid-email-address") or l.startswith("non-github-")


def is_bot_login(login):
    l = (login or "").lower()
    return l.endswith("[bot]") or l.endswith("-bot") or l in BOT_LOGINS


class UF:
    def __init__(self):
        self.p = {}

    def find(self, x):
        self.p.setdefault(x, x)
        while self.p[x] != x:
            self.p[x] = self.p[self.p[x]]
            x = self.p[x]
        return x

    def union(self, a, b):
        self.p[self.find(a)] = self.find(b)


# ---- people ----------------------------------------------------------------------------------------------------
def people(con):
    if os.environ.get("DEV_ACTIVITY_OVERRIDES") and not OVERRIDES.exists():
        raise SystemExit("DEV_ACTIVITY_OVERRIDES names a file that is not there")
    ov = load_json(OVERRIDES)
    n_ov = sum(len(ov.get(k) or ()) for k in ("email_login", "alias", "display", "bots"))
    commits = con.execute("""select sha, any_value(an), any_value(ae), any_value(cn), any_value(ce),
                                    min(repo), count(distinct repo) from commits group by sha""").fetchall()
    when = dict(con.execute("select sha, any_value(at_utc) from commits group by sha").fetchall())
    link = {oid: (a, c) for oid, a, c in con.execute("select oid, a, c from commit_logins").fetchall()} \
        if con.execute("select count(*) from commit_logins").fetchone()[0] else {}
    # 1. e-mail -> login, by GitHub's own link (majority) or a no-reply address
    votes = defaultdict(Counter)
    for sha, an, ae, cn, ce, _r, _n in commits:
        a, c = link.get(sha, (None, None))
        if a and ae and not placeholder(a):
            votes[ae][a] += 1
        if c and ce and not placeholder(c):
            votes[ce][c] += 1
    email_login = {}
    for e, v in votes.items():
        login, n = v.most_common(1)[0]
        if n / sum(v.values()) >= 0.6:
            email_login[e] = login
    for sha, an, ae, cn, ce, _r, _n in commits:
        for e in (ae, ce):
            m = NOREPLY.match(e or "")
            if m and e not in email_login:
                email_login[e] = m.group(1)
    for e, login in (ov.get("email_login") or {}).items():
        email_login[e.lower()] = login
    # 2. a commit name that IS the login of someone with merged PRs in that repo
    merged_by_repo = defaultdict(set)
    if con.execute("select count(*) from issues").fetchone()[0]:
        for repo, user in con.execute("""select repo, lower("user") from issues where is_pr and merged_at is not null
                                         and "user" is not null group by all""").fetchall():
            merged_by_repo[repo].add(user)
    case = {}  # lower login -> the login as GitHub spells it
    for t in ("issues", "pulls", "issue_comments", "review_comments", "reviews"):
        if con.execute(f"select count(*) from {t}").fetchone()[0]:
            for (u,) in con.execute(f'select distinct "user" from {t} where "user" is not null').fetchall():
                case.setdefault(u.lower(), u)
    for login in email_login.values():
        case.setdefault(login.lower(), login)
    # 3. full name -> login, where the name's resolved commits agree (single-word names only within one repo)
    name_votes = defaultdict(Counter)
    for sha, an, ae, cn, ce, repo, _n in commits:
        n = norm(an)
        if n in GENERIC_NAMES or ae not in email_login:
            continue
        key = n if " " in n else (repo, n)
        name_votes[key][email_login[ae].lower()] += 1
    name_login = {}
    for key, v in name_votes.items():
        login, n = v.most_common(1)[0]
        if n / sum(v.values()) >= 0.8:
            name_login[key] = login
    alias = {k.lower(): v for k, v in (ov.get("alias") or {}).items()}

    def name_key(name, repo):
        n = norm(name)
        return None if n in GENERIC_NAMES else (n if " " in n else (repo, n))

    # 3b. an address GitHub does not link, used under a name that does resolve, is that person's too (and then every
    #     other name on that address: a contributor who changed the name on their commits stays one person). Two rounds
    for _round in range(2):
        by_email = defaultdict(Counter)
        for sha, an, ae, cn, ce, repo, _n in commits:
            for name, email in ((an, ae), (cn, ce)):
                if not email or email in email_login or "@" not in email or email.endswith(("@localhost", "@example.com", ".local", "@none")):
                    continue
                k = name_key(name, repo)
                raw = (name or "").strip().lower()
                hit = name_login.get(k) if k else None
                if not hit and k and " " not in raw and raw in merged_by_repo.get(repo, ()):
                    hit = raw
                by_email[email][hit] += 1
        added = 0
        for e, v in by_email.items():
            known = {k: n for k, n in v.items() if k}
            if not known:
                continue
            login, n = max(known.items(), key=lambda kv: kv[1])
            if n >= 2 and n / sum(known.values()) >= 0.9:
                email_login[e] = login
                added += 1
        name_votes = defaultdict(Counter)
        for sha, an, ae, cn, ce, repo, _n in commits:
            k = name_key(an, repo)
            if k and ae in email_login:
                name_votes[k][email_login[ae].lower()] += 1
        for key, v in name_votes.items():
            login, n = v.most_common(1)[0]
            if n / sum(v.values()) >= 0.8:
                name_login[key] = login
        if not added:
            break

    def resolve(name, email, repo):
        n = norm(name)
        if email in email_login:
            return email_login[email].lower()
        if n not in GENERIC_NAMES:
            key = n if " " in n else (repo, n)
            if key in name_login:
                return name_login[key]
            raw = (name or "").strip().lower()
            if raw and " " not in raw and raw in merged_by_repo.get(repo, ()):
                return raw
        return None

    # 4. what is left: one cluster per e-mail / name (single-word names only within one repo)
    uf = UF()
    pending = []
    for sha, an, ae, cn, ce, repo, _n in commits:
        for name, email in ((an, ae), (cn, ce)):
            if resolve(name, email, repo):
                continue
            n = norm(name)
            nodes = []
            if email and "@" in email and not email.endswith(("@localhost", "@example.com", ".local", "@none")):
                nodes.append(("e", email))
            if n not in GENERIC_NAMES:
                nodes.append(("n", n) if " " in n else ("n", repo, n))
            for x in nodes[1:]:
                uf.union(nodes[0], x)
            pending.append((name, email, repo, nodes[0] if nodes else None))
    cluster_names = defaultdict(Counter)
    for name, email, repo, node in pending:
        if node:
            cluster_names[uf.find(node)][(name or "").strip()] += 1

    def person_of(name, email, repo):
        r = resolve(name, email, repo)
        if r:
            return alias.get(r, r)
        n = norm(name)
        node = None
        if email and "@" in email and not email.endswith(("@localhost", "@example.com", ".local", "@none")):
            node = ("e", email)
        elif n not in GENERIC_NAMES:
            node = ("n", n) if " " in n else ("n", repo, n)
        if node is None:
            return "name:unknown"
        best = cluster_names[uf.find(node)].most_common(1)
        key = "name:" + (norm(best[0][0]) if best and norm(best[0][0]) else n or "unknown")
        return alias.get(key, key)

    rows, shown = [], defaultdict(dict)
    for sha, an, ae, cn, ce, repo, _n in commits:
        a, c = person_of(an, ae, repo), person_of(cn, ce, repo)
        rows.append((sha, a, c))
        nm_ = (an or "").strip()
        if nm_ and (nm_ not in shown[a] or when[sha] > shown[a][nm_]):
            shown[a][nm_] = when[sha]  # the name a person uses NOW is the one on their latest commit
    con.execute("create or replace table commit_person(sha varchar, author varchar, committer varchar)")
    _bulk(con, "commit_person", rows)
    display_ov = {k.lower(): v for k, v in (ov.get("display") or {}).items()}
    bots_ov = {b.lower() for b in ov.get("bots") or []}
    ppl = {}
    for p in set(r[1] for r in rows) | set(r[2] for r in rows) | set(case):
        if p.startswith("name:"):
            real = {k: v for k, v in (shown.get(p) or {}).items() if len(norm(k)) >= 2} or shown.get(p)  # not a one-letter stand-in
            disp = max(real, key=real.get) if real else p[5:].title()
            kind = "name"
        else:
            disp, kind = case.get(p, p), "login"
        bot = is_bot_login(p) or p in bots_ov or p == "name:merge script"
        ppl[p] = (p, display_ov.get(p, disp), kind, bot)
    con.execute("create or replace table people(person varchar, display varchar, kind varchar, is_bot boolean)")
    _bulk(con, "people", list(ppl.values()))
    n_login = sum(1 for r in rows if not r[1].startswith("name:"))
    log(f"people: {len(rows):,} commits, {n_login / max(1, len(rows)):.1%} of authors tied to a GitHub login; "
        f"{len(ppl):,} people ({sum(1 for p in ppl.values() if p[2] == 'login'):,} logins); "
        f"e-mail links {len(email_login):,} ({'with' if link else 'WITHOUT'} GitHub's commit links); "
        f"{n_ov} hand corrections read")


def _bulk(con, table, rows, chunk=500):
    """insert tuples with multi-row statements: duckdb and the standard library are enough"""
    if not rows:
        return
    one = "(" + ",".join("?" * len(rows[0])) + ")"
    for i in range(0, len(rows), chunk):
        part = rows[i:i + chunk]
        con.execute(f"insert into {table} values " + ",".join([one] * len(part)), [v for r in part for v in r])


# ---- areas (bitcoin/bitcoin) -------------------------------------------------------------------------------------
AREAS = [
    ("Translations", r"(^|/)locale/|\.(ts|po|mo|qm)$|^src/qt/bitcoinstrings\.cpp$|^\.tx/"),
    ("Vendored Libraries", r"^src/(secp256k1|leveldb|univalue|crc32c|minisketch|json|cryptopp|ipc/libmultiprocess|crypto/ctaes)/"
                           r"|^(json|cryptopp)/|^src/tinyformat\.h$|^src/(sha256|ripemd160)_sse"),
    ("Tests and Fuzzing", r"^src/test/|^test/|^qa/|^src/bench/|^src/(qt|wallet|ipc|zmq|util|kernel)/test/|^contrib/(testgen|devtools/test-)"
                          r"|^src/test_|^src/bench_|_tests?\.(cpp|h|py)$"),
    ("Docs", r"^doc/|\.md$|^(README|INSTALL|COPYING|CONTRIBUTING|SECURITY|CODEOWNERS|license|readme|changelog|build-[a-z]+)[^/]*$"
             r"|^contrib/.*\.(md|txt)$|\.(1|5)$|^share/examples/|^[^/]+\.txt$|^(TODO|REVIEWERS|AUTHORS|NEWS|ChangeLog)$"),
    ("Build, CI, and Release", r"^(configure\.ac|Makefile\.am|autogen\.sh|CMakeLists\.txt|CMakePresets\.json|vcpkg\.json|libbitcoinconsensus\.pc\.in"
                               r"|\.travis\.yml|\.cirrus\.yml|\.appveyor\.yml|appveyor\.yml|\.git[a-z]+|\.editorconfig|\.style\.yapf|\.python-version"
                               r"|pkg\.m4|setup\.nsi|bitcoin-qt\.pro|makefile[^/]*|Makefile[^/]*|\.clang-[a-z]+|\.iwyu[^/]*)$"
                               r"|(^|/)(CMakeLists\.txt|Makefile[^/]*|makefile[^/]*)$|\.(pro|pri|cmake|m4|nsi|vcxproj|sln|props|mk|am|ac|in)$"
                               r"|^(cmake|depends|build-aux|build_msvc|ci|\.github|\.travis|\.tx)/"
                               r"|^contrib/(guix|gitian[^/]*|macdeploy|windeploy|debian|rpm|devtools|verify-commits|verify-binaries|verifybinaries"
                               r"|builder-keys|shell|docker|snap|qt-de|valgrind|sanitizers|install_db4\.sh|asmap|filter-lcov\.py|wxwidgets|verifysfbinaries)"
                               r"|^share/|^src/(config|build|obj|obj-test)/|^src/(build\.h|version\.h|clientversion\.|genbuild|\.clang-[a-z]+|\.bear)"),
    ("GUI", r"^src/qt/|^gui/|^src/(ui|uibase|ui_interface|noui|guiutil|xpm|rc)\b|^(ui|uibase|uiproject)\.|^(xpm|rc)/|^src/node/interface_ui|^src/interfaces/(node|handler)\."),
    ("Wallet, Descriptors, and PSBT", r"^src/wallet/|^src/(wallet|walletdb|db|crypter|keystore|coincontrol|coinselection|psbt|outputtype|key_io|base58|bech32"
                                      r"|addresstype|external_signer|bitcoin-wallet|rpcwallet|rpcdump|bip39|dummywallet)\b|^src/interfaces/wallet"
                                      r"|^src/script/(descriptor|miniscript|sign|signingprovider|keyorigin|parsing|solver|standard|ismine)\b"
                                      r"|^src/(common/signmessage|node/psbt|util/(bip32|message|spanparsing))|^src/rpc/(rawtransaction_util|output_script)"
                                      r"|^contrib/(descriptors|spendfrom|wallettools|signet)"),
    ("Mempool and Policy", r"^src/(txmempool|rbf|cluster_linearize|txgraph|feerate)\b|^src/policy/|^src/kernel/mempool|^src/node/(mempool|mini_miner)"
                           r"|^src/util/(feefrac|rbf)|^src/rpc/(mempool|fees)"),
    ("Mining", r"^src/(miner|bitcoin-mine)\b|^src/node/miner|^src/rpc/mining|^src/rpcmining|^src/interfaces/mining|^contrib/(pyminer|miniminer|mining)"),
    ("P2P and Networking", r"^src/(net|net_processing|netaddress|netbase|netgroup|netmessagemaker|net_permissions|net_types|addrman|addrman_impl|addrdb"
                           r"|banman|protocol|torcontrol|i2p|headerssync|txrequest|txorphanage|blockencodings|bloom|merkleblock|blockfilter|irc"
                           r"|limitedmap|mapport|timedata|bip324|chainparamsseeds|alert|rpcnet)\b"
                           r"|^src/node/(connection_types|eviction|txreconciliation|peerman_args|txdownloadman|timeoffsets|protocol_version)"
                           r"|^src/rpc/net|^contrib/(seeds|qos)/|^src/common/(netif|pcp)|^src/util/(sock|asmap|threadinterrupt)|^src/compat/(sock|netaddress)"),
    ("RPC, REST, and ZMQ", r"^src/rpc/|^src/(rpc|bitcoinrpc|rest|httprpc|httpserver|bitcoin-cli|bitcoin-tx|bitcoin-util|rpcserver|rpcclient|rpcprotocol"
                           r"|rpcmisc|rpcblockchain|rpcrawtransaction|json_spirit|univalue)\b|^src/zmq/|^contrib/(zmq|bitrpc|completions|message-capture)"
                           r"|^src/common/(url|args)"),
    ("Cryptography", r"^src/crypto/|^src/(key|pubkey|hash|random|randomenv|bip32|musig|sha256|sha|ripemd160|bignum|allocators|secure|cryptopp)\b"
                     r"|^src/support/(cleanse|lockedpool|allocators)|^(sha|bignum|key)\.(cpp|h)$"),
    ("Consensus, Validation, and Storage", r"^src/(validation|main|chain|chainparams|chainparamsbase|checkpoints|versionbits|deploymentinfo|deploymentstatus"
                                           r"|pow|coins|txdb|undo|dbwrapper|leveldbwrapper|flatfile|checkqueue|cuckoocache|signet|core|core_io|core_read"
                                           r"|core_write|script|validationinterface|uint256|arith_uint256|bitcoin-chainstate|compressor|amount"
                                           r"|consensus|primitives|kernel|index|headers|market|rpcblockchain)\b"
                                           r"|^src/(consensus|primitives|kernel|index|script)/"
                                           r"|^src/node/(blockstorage|chainstate|utxo_snapshot|coinstats|blockmanager|validation_cache|caches|transaction|coin)"
                                           r"|^contrib/(linearize|utxo-tools|verify-commits)"),
    ("Node Infrastructure and Utilities", r"^src/|^contrib/(init|bitcoind\.bash|tracing|debian/examples)|^(main|net|util|db|irc|rpc|script|serialize|uint256|bignum|base58|headers|key|market|sha)\.(cpp|h)$"),
]
AREA_RE = [(a, re.compile(r)) for a, r in AREAS]
AREA_ORDER = [a for a, _ in AREAS] + ["Other"]


def area_of(path):
    p = path
    if "/" not in p and p.endswith((".cpp", ".h", ".hpp", ".c")):
        p = "src/" + p  # the 2009-2011 flat layout
    elif p.startswith(("core/src/", "core/include/")):
        p = "src/" + p.split("/", 2)[2]  # the 2011 bitcoin-qt import
    for a, rx in AREA_RE:
        if rx.search(p):
            return a
    return "Other"


def areas(con):
    paths = [r[0] for r in con.execute("select distinct path from commit_files where repo = 'bitcoin/bitcoin'").fetchall()]
    con.execute("create or replace table path_area(path varchar, area varchar)")
    _bulk(con, "path_area", [(p, area_of(p)) for p in paths])
    # a commit's area: the one holding most of its changed lines, real code first (vendored code and translations only
    # when nothing else was touched)
    con.execute("""create or replace table commit_area as
        with f as (
          select cf.sha, pa.area, sum(coalesce(cf."add", 0) + coalesce(cf."del", 0)) as lines, count(*) as files
          from commit_files cf join path_area pa using (path)
          where cf.repo = 'bitcoin/bitcoin' group by all)
        select sha, area, lines, files from f
        qualify row_number() over (partition by sha order by
          (area in ('Vendored Libraries', 'Translations'))::int, lines desc, files desc, area) = 1""")
    # a subtree update ("Squashed 'src/secp256k1/' changes from ...") carries the library's own layout: vendored, whatever its paths say
    con.execute("""update commit_area set area = 'Vendored Libraries' where sha in
                   (select sha from commits where repo = 'bitcoin/bitcoin' and subject like 'Squashed ''%')""")
    n = con.execute("select count(*) from path_area").fetchone()[0]
    other = con.execute("select count(*) from commit_area where area = 'Other'").fetchone()[0]
    log(f"areas: {n:,} paths, {other:,} commits left in 'Other'; {con.execute('select count(*) from commit_area').fetchone()[0]:,} commits with an area")


# ---- acks ------------------------------------------------------------------------------------------------------
ACK_RE = re.compile(r"(?<![A-Za-z0-9_`/#-])(?:((?i:concept|approach))[ -]+)?"
                    r"((?:(?i:re-?(?:ut|t)?|post-merge |code[- ]review |tested |light |lgtm |strong |weak )|ut|t|cr|cr-)?(N?ACK))(?![A-Za-z0-9_])")
FENCE = re.compile(r"```.*?```", re.S)


def ack_kind(body):
    """the verdict a comment gives, or None. Lowercase 'ack' is ignored (it is mostly 'acknowledged')"""
    if not body or "ACK" not in body:
        return None
    text = FENCE.sub(" ", body)
    text = "\n".join(l for l in text.splitlines() if not l.lstrip().startswith(">"))
    found = []
    for m in ACK_RE.finditer(text):
        concept = bool(m.group(1)) or bool(re.search(r"(concept|approach)[ -]+$", text[max(0, m.start() - 12):m.start()], re.I))
        word, prefix = m.group(3), m.group(2)[:-len(m.group(3))].strip().lower().replace("-", " ").strip()
        prefix = {"re ut": "reut", "re t": "ret", "reut": "reut", "ret": "ret"}.get(prefix, prefix)
        if word == "NACK":
            found.append("Concept NACK" if concept else "NACK")
        elif concept:
            found.append("Concept ACK")
        elif prefix in ("ut", "reut"):
            found.append("utACK")
        elif prefix in ("t", "tested", "ret"):
            found.append("tACK")
        elif prefix in ("cr", "code review", "codereview", "code-review"):
            found.append("Code Review ACK")
        elif prefix == "re":
            found.append("re-ACK")
        else:
            found.append("ACK")
    if not found:
        return None
    for strong in ("NACK",):
        if strong in found:
            return strong
    full = [k for k in found if k not in ("Concept ACK", "Concept NACK")]
    return full[0] if full else found[0]


def acks(con):
    con.execute("create or replace table acks(repo varchar, pr bigint, person varchar, kind varchar, ts timestamp, source varchar)")
    n_c = con.execute("select count(*) from issue_comments").fetchone()[0]
    n_r = con.execute("select count(*) from reviews").fetchone()[0]
    rows = []
    if n_c:
        for repo, pr, user, at, body in con.execute("""
                select c.repo, c.issue, c."user", c.created_at, c.body from issue_comments c
                join pulls i on i.repo = c.repo and i.number = c.issue
                where c.body like '%ACK%' and c."user" is not null""").fetchall():
            if is_bot_login(user):
                continue
            k = ack_kind(body)
            if k:
                rows.append((repo, pr, user.lower(), k, at, "comment"))
    if n_r:
        for repo, pr, user, at, body in con.execute("""select repo, pr, "user", submitted_at, body from reviews
                where body like '%ACK%' and "user" is not null""").fetchall():
            if is_bot_login(user):
                continue
            k = ack_kind(body)
            if k:
                rows.append((repo, pr, user.lower(), k, at, "review"))
    if rows:
        _bulk(con, "acks", rows)
    log(f"acks: {len(rows):,} verdicts from {n_c:,} comments and {n_r:,} reviews; {dict(Counter(r[3] for r in rows).most_common())}")


if __name__ == "__main__":
    con = duckdb.connect(str(DB_FILE))
    for step in sys.argv[1:] or ["people", "areas", "acks"]:
        {"people": people, "areas": areas, "acks": acks}[step](con)
    con.close()
