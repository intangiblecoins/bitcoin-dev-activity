#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Write dashboard/index.html: one self-contained page of charts over the tables in data/.

    python3 tools/build_dashboard.py            # write dashboard/index.html
    python3 tools/build_dashboard.py --check    # exit 1 if the file on disk is not what this would write

Every chart is drawn here, at build time, as inline SVG, so the page shows all of them where no script runs (a
file preview, a reader with scripts off). The page also carries its tables as one inert JSON block, and a script
draws the charts again at the exact width and adds tooltips, the switches, the repository explorer and table
sorting. It loads nothing from the network and opens from a file. The output depends on data/ alone: the same
data gives the same bytes (no clock, no random value, every list in a fixed order). Standard library only.

Colors. One categorical order is used on the whole page, assigned in sequence and never cycled: orange, blue,
green, magenta, violet, aqua, red. Both modes were checked against the page surface for separation under
simulated color-vision deficiency (neighbors in the order at least 9 apart in OKLab x100), for normal-vision
separation, lightness band and chroma. Three light-mode colors sit below 3:1 contrast on white, so every chart
also has a legend or direct labels and a table view. An eighth series is never given a new hue: it is folded
into a gray "other" series.
"""
import argparse
import csv
import html
import json
import math
import os
import sys
from decimal import ROUND_HALF_UP, Decimal

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "data")
OUT = os.path.join(ROOT, "dashboard", "index.html")

CORE = "bitcoin/bitcoin"
DEEP = (CORE, "bitcoin/bips", "bitcoin-core/secp256k1")
CORE_GROUP = "Bitcoin Core"
COLORED_GROUPS = 7          # the Bitcoin Core group and the six other groups with the most commits; the rest fold
APPROVALS = ("ACK", "utACK", "tACK", "Code Review ACK", "re-ACK", "Concept ACK")
OBJECTIONS = ("NACK", "Concept NACK")
LAYERS = ("Consensus (soft fork)", "Consensus (hard fork)", "Peer Services", "API/RPC", "Applications", "Process and Informational")
STATUSES = ("Draft", "Complete", "Deployed", "Closed")
SOURCES = ("mailing_list", "delving", "github")
MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December")


# ---------------------------------------------------------------- reading data/

def rows(name):
    with open(os.path.join(DATA, name), newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def num(s):
    """a CSV cell as a number: '' is None, a whole number is an int"""
    if s is None or s == "":
        return None
    try:
        return int(s)
    except ValueError:
        return float(s)


def aligned(rs, year_key, fields, years, fill=None):
    """{name: [value per year]} for the given years; a year with no row gets `fill`"""
    by = {int(r[year_key]): r for r in rs}
    return {name: [num(by[y][col]) if y in by else fill for y in years] for name, col in fields.items()}


def ordered(found, known):
    """the known names that occur, in their known order, then any other name, sorted"""
    return [k for k in known if k in found] + sorted(set(found) - set(known))


def model():
    """everything the page draws, as one JSON-ready dict"""
    with open(os.path.join(DATA, "manifest.json"), encoding="utf-8") as f:
        man = json.load(f)
    cut = int(man["through"][:4])
    head_year = cut - 1 if man.get("partial_year") else cut

    # ---- bitcoin/bitcoin, from its Git history
    hist_rows = [r for r in rows("history_by_year.csv") if r["repo"] == CORE]
    years = list(range(min(int(r["year"]) for r in hist_rows), cut + 1))
    hist = aligned(hist_rows, "year", {"commits": "commits", "merges": "merge_commits", "people": "contributors",
                                       "first": "first_time_contributors"}, years, 0)
    hist["y"] = years
    conc = aligned([r for r in rows("history_concentration.csv") if r["repo"] == CORE], "year",
                   {"people": "contributors", "t1": "top1_share", "t5": "top5_share", "t10": "top10_share", "t25": "top25_share",
                    "half": "contributors_for_half", "one": "one_commit_contributors"}, years)
    coh = {}
    for r in rows("core_cohorts.csv"):
        coh.setdefault(int(r["first_year"]), {})[int(r["year"])] = int(r["active"])
    cohorts = [[fy, [coh[fy].get(y, 0) for y in range(fy, cut + 1)]] for fy in sorted(coh)]
    area_rows = rows("core_areas.csv")
    area_names = ordered({r["area"] for r in area_rows}, man.get("areas") or [])
    by_area = {}
    for r in area_rows:
        by_area[(r["area"], int(r["year"]))] = int(r["commits"])
    areas = {"names": area_names, "commits": [[by_area.get((a, y), 0) for y in years] for a in area_names]}
    rel_rows = rows("core_releases.csv")
    rel = {"tag": [r["tag"] for r in rel_rows], "date": [r["date"] for r in rel_rows],
           "days": [num(r["days_since_previous"]) for r in rel_rows], "commits": [num(r["commits"]) for r in rel_rows],
           "people": [num(r["contributors"]) for r in rel_rows]}
    late = [[int(r["year"]), int(r["commits"]), int(r["merged_after_year_end"])] for r in rows("core_late_landing.csv")]

    # ---- the three repositories harvested in depth, from GitHub
    tables = {n: rows(n) for n in ("prs_by_year_opened.csv", "prs_by_year_merged.csv", "backlog_by_month.csv", "discussion_by_year.csv",
                                   "reviewers_by_year.csv", "verdicts_by_year.csv", "github_totals.csv")}
    kinds = ordered({r["verdict"] for r in tables["verdicts_by_year.csv"]}, APPROVALS + OBJECTIONS)
    unknown = [k for k in kinds if k not in APPROVALS + OBJECTIONS]
    if unknown:
        raise SystemExit(f"verdicts_by_year.csv has a kind of verdict this page does not know: {unknown}")
    gh = {}
    for repo in DEEP:
        t = {n: [r for r in rs if r["repo"] == repo] for n, rs in tables.items()}
        first = min(int(r[k]) for n, k in (("prs_by_year_opened.csv", "year_opened"), ("prs_by_year_merged.csv", "year_merged"),
                                           ("discussion_by_year.csv", "year"), ("reviewers_by_year.csv", "year"),
                                           ("verdicts_by_year.csv", "year")) for r in t[n])
        ys = list(range(first, cut + 1))
        verd = {}
        for r in t["verdicts_by_year.csv"]:
            verd[(r["verdict"], int(r["year"]))] = (int(r["count"]), int(r["people"]))
        months = [r for r in t["backlog_by_month.csv"]]
        while months and not (int(months[0]["open_prs"]) or int(months[0]["open_issues"])):
            months.pop(0)                                  # the months before the repository had anything open
        tot = t["github_totals.csv"][0]
        gh[repo] = {
            "y": ys,
            "o": aligned(t["prs_by_year_opened.csv"], "year_opened", {
                "opened": "opened", "merged": "merged", "closed": "closed_unmerged", "open": "still_open", "authors": "authors",
                "med": "median_days_to_merge", "p90": "p90_days_to_merge"}, ys),
            "m": aligned(t["prs_by_year_merged.csv"], "year_merged", {"merged": "merged", "authors": "authors", "add": "additions",
                                                                       "del": "deletions"}, ys),
            "b": {"m": [r["month"] for r in months], "prs": [int(r["open_prs"]) for r in months],
                  "issues": [int(r["open_issues"]) for r in months]},
            "d": aligned(t["discussion_by_year.csv"], "year", {
                "comments": "comments", "commenters": "commenters", "inline": "inline_review_comments", "reviews": "reviews",
                "submitters": "review_submitters", "auto": "comments_by_automated_accounts"}, ys),
            "r": aligned(t["reviewers_by_year.csv"], "year", {"reviewers": "reviewers", "prs": "prs_reviewed", "events": "review_events"}, ys),
            "v": {k: {"n": [verd.get((k, y), (0, 0))[0] for y in ys], "p": [verd.get((k, y), (0, 0))[1] for y in ys]} for k in kinds},
            "t": {k: num(tot[k]) for k in ("prs", "merged_prs", "open_prs", "issues", "open_issues")},
        }

    # ---- Bitcoin Improvement Proposals
    bl = rows("bips_by_year_layer.csv")
    layers = ordered({r["layer"] for r in bl} | set(man["bips"]["by_layer"]), LAYERS)
    if len(layers) > 7:
        raise SystemExit(f"bips_by_year_layer.csv has {len(layers)} layers; the page has seven colors")
    by_layer = {(r["layer"], int(r["year"])): int(r["bips"]) for r in bl}
    bip_years = list(range(min(int(r["year"]) for r in bl), cut + 1))
    statuses = ordered(set(man["bips"]["by_status"]), STATUSES)
    bips = {"total": man["bips"]["total"], "y": bip_years, "layers": layers,
            "n": [[by_layer.get((la, y), 0) for y in bip_years] for la in layers],
            "status": [[s, man["bips"]["by_status"][s]] for s in statuses],
            "layer": [[la, man["bips"]["by_layer"].get(la, 0)] for la in layers],
            "type": sorted(([k, v] for k, v in man["bips"]["by_type"].items()), key=lambda kv: (-kv[1], kv[0]))}

    # ---- every repository
    all_rows = rows("all_year.csv")
    eyears = list(range(min(int(r["year"]) for r in all_rows), cut + 1))
    gy_rows = rows("group_year.csv")
    total_by_group = {}
    for r in gy_rows:
        total_by_group[r["group"]] = total_by_group.get(r["group"], 0) + int(r["commits"])
    by_size = sorted(total_by_group, key=lambda g: (-total_by_group[g], g))
    top = ([CORE_GROUP] if CORE_GROUP in total_by_group else []) + [g for g in by_size if g != CORE_GROUP]
    top = top[:COLORED_GROUPS]
    groups = top + [g for g in by_size if g not in top]
    gy = {g: aligned([r for r in gy_rows if r["group"] == g], "year", {"c": "commits", "p": "contributors", "r": "repos"}, eyears, 0)
          for g in groups}
    repo_rows = rows("repos.csv")
    repos = [[r["repo"], r["group"], r["fork_of"], r["language"], r["archived"] == "true", num(r["stars"]), num(r["commits"]),
              num(r["contributors"]), r["first_commit"], r["last_commit"], num(r["commits_last_year"]),
              num(r["contributors_last_year"])] for r in repo_rows]
    ry = {}
    for r in rows("repo_year.csv"):
        ry.setdefault(r["repo"], {})[int(r["year"])] = (int(r["commits"]), int(r["contributors"]))
    repo_year = {}
    for name in sorted(ry):
        y0 = min(ry[name])
        repo_year[name] = [y0, [ry[name].get(y, (0, 0))[0] for y in range(y0, cut + 1)], [ry[name].get(y, (0, 0))[1] for y in range(y0, cut + 1)]]
    eco = {"y": eyears, "groups": groups, "top": top, "gy": gy,
           "all": aligned(all_rows, "year", {"c": "commits", "p": "contributors", "r": "repos"}, eyears, 0),
           "repos": repos, "ry": repo_year}

    # ---- where developers talk
    ml_rows = rows("mailing_list_by_year.csv")
    ml_years = list(range(min(int(r["year"]) for r in ml_rows), cut + 1))
    ml = aligned(ml_rows, "year", {"messages": "messages", "senders": "senders", "threads": "threads_started"}, ml_years, 0)
    ml["y"] = ml_years
    dm = {r["month"]: r for r in rows("delving_by_month.csv")}
    first_month = min(dm)
    months, (y, m) = [], (int(first_month[:4]), int(first_month[5:]))
    last = (cut, int(man["through"][5:7]))
    while (y, m) <= last:
        months.append(f"{y:04d}-{m:02d}")
        y, m = (y, m + 1) if m < 12 else (y + 1, 1)
    forum = {"m": months}
    for name, col in (("posts", "posts"), ("posters", "posters"), ("topics", "topics_started")):
        forum[name] = [int(dm[k][col]) if k in dm else 0 for k in months]      # a month with no row had no post
    subj_rows = rows("subjects_by_year.csv")
    subj_names = ordered({r["subject"] for r in subj_rows}, man.get("subjects") or [])
    subj_years = list(range(min(int(r["year"]) for r in subj_rows), cut + 1))
    by_subj = {(r["source"], r["subject"], int(r["year"])): int(r["new_threads"]) for r in subj_rows}
    sources = ordered({r["source"] for r in subj_rows}, SOURCES)
    if set(sources) - set(SOURCES):
        raise SystemExit(f"subjects_by_year.csv has a source this page does not know: {sorted(set(sources) - set(SOURCES))}")
    subjects = {"names": subj_names, "y": subj_years,
                "src": {s: [[by_subj.get((s, n, y), 0) for y in subj_years] for n in subj_names] for s in SOURCES}}

    return {"through": man["through"], "year": cut, "head_year": head_year, "partial": bool(man.get("partial_year")),
            "deep": list(DEEP), "hist": hist, "conc": conc, "cohorts": cohorts, "areas": areas, "rel": rel, "late": late,
            "gh": gh, "kinds": {"yes": [k for k in APPROVALS if k in kinds], "no": [k for k in OBJECTIONS if k in kinds]},
            "bips": bips, "eco": eco, "ml": ml, "forum": forum, "subjects": subjects}, man


# ---------------------------------------------------------------- the charts, drawn at build time
#
# Every chart is in the page as inline SVG, so it shows where no script runs. Each is laid out twice, for a wide
# page and for a phone, and a media query shows one of the two; a viewBox lets either follow the width it gets.
# The script in the page draws the same charts again at the exact width and adds what needs a script (tooltips,
# switches, sorting). The functions here are that script's twins: the same margins, ticks, marks and labels.
# A browser measures text and this file cannot, so widths of text are estimated from classes of characters.

HALF, FULL, PAIR, PHONE = 482, 1014, 495, 335   # plot widths: two cards in a row, a full-width card, one of two panels side by side, a phone
SMALL, SMALL_PHONE = 186.8, 160.5               # one small panel, wide page and phone
GROW = {"c-conc": 44, "g-backlog": 18, "g-merged": 126, "g-no": 18, "b-year": 134}
# ^ extra plot height on the wide page for a card that would end above its neighbor in the row; the script
#   measures the spare height itself, so these only shape the page where no script runs
BINS = (1, 5, 10, 25, 50, 100)
BIN_NAMES = ("None", "1 to 4", "5 to 9", "10 to 24", "25 to 49", "50 to 99", "100 or more")
SOURCE_UNIT = {"mailing_list": "New threads on the mailing list in the year:", "delving": "New topics on the forum in the year:",
               "github": "New pull requests and issues on GitHub in the year:", "all": "New threads, topics and titles in the year:"}


def r1(v):
    """a coordinate with at most one decimal"""
    s = f"{v:.1f}"
    s = s[:-2] if s.endswith(".0") else s
    return "0" if s == "-0" else s


def tag(name, text=None, **a):
    """one SVG element; class_ is class, text_anchor is text-anchor, numbers are rounded"""
    at = "".join(f' {k.rstrip("_").replace("_", "-")}="{esc(v) if isinstance(v, str) else r1(v)}"' for k, v in a.items())
    return f"<{name}{at}/>" if text is None else f"<{name}{at}>{esc(text)}</{name}>"


def svg_open(W, H, label, cls):
    return f'<svg class="st {cls}" viewBox="0 0 {r1(W)} {r1(H)}" width="100%" role="img" aria-label="{esc(label)}">'


def tw(t, px=11, bold=False):
    """the width of a text in the page's sans-serif, estimated"""
    w = 0.0
    for ch in str(t):
        w += (0.62 if ch.isdigit() else 0.28 if ch in ",.:;'|ijl!" else 0.27 if ch == " " else 0.36 if ch in "ftrI()-/"
              else 0.86 if ch in "mwMW" else 0.82 if ch == "%" else 0.68 if ch.isupper() else 0.56)
    return w * px * (1.06 if bold else 1.0)


def nfmt(v):
    """a number as the page writes it: thousands separators, at most three decimals"""
    if v is None:
        return ""
    if float(v) == int(v):
        return f"{int(v):,}"
    return f"{v:,.3f}".rstrip("0").rstrip(".")


def f1(v):
    """one decimal, a half rounded away from zero as the browser's number format does"""
    return "" if v is None else f"{Decimal(repr(float(v))).quantize(Decimal('0.1'), rounding=ROUND_HALF_UP):,}"


def p0(v):
    return "" if v is None else f"{math.floor(v + 0.5)}%"


def p1(v):
    if v is None:
        return ""
    return (str(Decimal(float(v)).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)) if v < 10 else str(math.floor(v + 0.5))) + "%"


def top_of(a):
    return max([v for v in a if v is not None] + [0])


def last_of(a):
    return next((v for v in reversed(a) if v is not None), None)


def ticks(mx, n, whole=True):
    """round steps from zero, the last one at or above the largest value"""
    if not mx or mx <= 0:
        mx = 1
    raw, p = mx / n, 1.0
    while p * 10 <= raw:
        p *= 10
    while p > raw:
        p /= 10
    q = raw / p
    st = (1 if q <= 1 else 2 if q <= 2 else 2.5 if q <= 2.5 else 5 if q <= 5 else 10) * p
    if whole and st < 1:
        st = 1
    if whole and st % 1:
        st = math.ceil(st / 5) * 5
    out, k = [], 0
    while k * st < mx - st * 1e-9:
        out.append(round(k * st, 9))
        k += 1
    out.append(round(k * st, 9))
    return out


def tick_format(mx, suf=""):
    return lambda v: (nfmt(v / 1000) + "K" if mx >= 10000 and v else nfmt(v)) + suf


def gutter(*specs):
    """the left margin that the widest tick label of several stacked panels needs: (largest value, ticks, whole)"""
    w = 0
    for mx, nt, whole in specs:
        tk = ticks(mx, nt, whole)
        tf = tick_format(tk[-1])
        w = max(w, max(tw(tf(t)) for t in tk))
    return math.ceil(w) + 8


def cap_path(x, y, w, h, r):
    """a column with its top corners rounded and a square foot"""
    r = max(0, min(r, w / 2, h))
    return (f"M{r1(x)},{r1(y + h)}V{r1(y + r)}Q{r1(x)},{r1(y)} {r1(x + r)},{r1(y)}H{r1(x + w - r)}"
            f"Q{r1(x + w)},{r1(y)} {r1(x + w)},{r1(y + r)}V{r1(y + h)}Z")


def spread(labels, gap, lo, hi):
    """labels that would touch move apart as a block around their middle; one moved too far from its mark is dropped"""
    labels.sort(key=lambda l: l["y"])
    groups = []
    for l in labels:
        l["y0"] = l["y"]
        groups.append({"s": l["y"], "items": [l]})
    i = 0
    while i < len(groups) - 1:
        a, b = groups[i], groups[i + 1]
        na, nb = len(a["items"]), len(b["items"])
        if (b["s"] / nb - (nb - 1) * gap / 2) - (a["s"] / na + (na - 1) * gap / 2) < gap:
            a["s"] += b["s"]
            a["items"] += b["items"]
            del groups[i + 1]
            i -= 1 if i else 0
        else:
            i += 1
    for g in groups:
        n = len(g["items"])
        top = max(lo, min(hi - (n - 1) * gap, g["s"] / n - (n - 1) * gap / 2))
        for k, l in enumerate(g["items"]):
            l["y"] = top + k * gap
    return [l for l in labels if abs(l["y"] - l["y0"]) <= 7]


class Frame:
    """the plot area of one chart: margins, scales, gridlines, tick labels and position labels"""

    def __init__(self, W, o, n, mx, label, cls):
        self.H = H = o.get("h") or 224 + o.get("grow", 0)
        tk = ticks(o.get("max") or mx, o.get("nt", 4), o.get("whole", True))
        self.ymax = tk[-1]
        tf = tick_format(self.ymax, o.get("suf", ""))
        self.ml = ml = max(o.get("ml", 0), math.ceil(max(tw(tf(t)) for t in tk)) + 8)
        self.mt = mt = 26 if o.get("unit") else 12
        self.pw = pw = max(60, W - ml - o.get("mr", 8))
        self.ph = ph = H - mt - (38 if o.get("xTitle") else 22)
        self.bw = pw / n
        self.out = [svg_open(W, H, label, cls)]
        if o.get("unit"):
            self.add("text", o["unit"], x=0, y=11, class_="ax")
        for t in tk:
            y = math.floor(self.Y(t) + 0.5) + 0.5
            if t:
                self.add("line", x1=ml, x2=ml + pw, y1=y, y2=y, class_="gl")
            self.add("text", tf(t), x=ml - 6, y=y + 4, class_="ax", text_anchor="end")
        marks = o.get("xt") or [(i, str(t)) for i, t in enumerate(o["x"])]
        if marks:                                                   # as many position labels as fit, the last one always
            widest = max(tw(t) for _, t in marks)
            gap = (self.X(marks[-1][0]) - self.X(marks[0][0])) / (len(marks) - 1) if len(marks) > 1 else 1e9
            for i, t in marks[::-1][::max(1, math.ceil((widest + 8) / gap))]:
                self.add("text", t, x=self.X(i), y=mt + ph + 15, class_="ax", text_anchor="middle")
        if o.get("xTitle"):
            self.add("text", o["xTitle"], x=ml + pw / 2, y=H - 4, class_="ax", text_anchor="middle")

    def X(self, i):
        return self.ml + self.bw * (i + 0.5)

    def Y(self, v):
        return self.mt + self.ph - self.ph * v / self.ymax

    def add(self, name, text=None, **a):
        self.out.append(tag(name, text, **a))

    def base(self):
        y = math.floor(self.Y(0) + 0.5) + 0.5
        self.add("line", x1=self.ml, x2=self.ml + self.pw, y1=y, y2=y, class_="bl")

    def done(self):
        return "".join(self.out) + "</svg>"


def cols(W, o, label, cls):
    """columns, one series or stacked"""
    n, S = len(o["x"]), o["series"]
    tot = [sum(s["v"][i] or 0 for s in S) for i in range(n)]
    f = Frame(W, o, n, top_of(tot), label, cls)
    wide = max(1, min(24, f.bw - (2 if f.bw >= 9 else 1 if f.bw >= 4 else 0.3)))
    for i in range(n):
        live = [j for j, s in enumerate(S) if (s["v"][i] or 0) > 0]
        base = 0
        for j in live:
            v = S[j]["v"][i]
            y0, y1, x = f.Y(base), f.Y(base + v), f.X(i) - wide / 2
            base += v
            if j == live[-1]:
                f.add("path", d=cap_path(x, y1, wide, y0 - y1, 4), class_="m " + S[j]["c"])
            else:                                                   # two units of surface between a segment and the one above it
                g = 2 if y0 - y1 > 3 else 0
                f.add("rect", x=x, y=y1 + g, width=wide, height=max(0.5, y0 - y1 - g), class_="m " + S[j]["c"])
    f.base()
    if o.get("cap"):                                                # the value on the latest column and on the tallest one
        last, peak, done = n - 1, tot.index(max(tot)), []
        for i in ([last] if peak == last else [last, peak]):
            t = nfmt(tot[i])
            w = tw(t, 11, True)
            x, y = max(f.ml + w / 2, min(f.ml + f.pw + 6 - w / 2, f.X(i))), f.Y(tot[i])
            for k in range(n):
                if abs(f.X(k) - x) < w / 2 + wide / 2:
                    y = min(y, f.Y(tot[k]))
            if done and abs(x - done[0][0]) < (w + done[0][1]) / 2 + 6:
                continue
            done.append((x, w))
            f.add("text", t, x=x, y=y - 5, class_="cap", text_anchor="middle")
    return f.done()


def lines(W, o, label, cls):
    """lines, each ending in a dot and its latest value (or its name)"""
    o = dict(o)
    n, S, vf = len(o["x"]), o["series"], o.get("vf", nfmt)
    ends = [next((i for i in range(n - 1, -1, -1) if s["v"][i] is not None), -1) for s in S]
    labs = ["" if i < 0 else s["name"] if o.get("endText") else vf(s["v"][i]) for s, i in zip(S, ends)]
    o["mr"] = max(o.get("mrMin", 0), 14 + math.ceil(max([tw(t, 11, True) for t in labs] + [0])))
    f = Frame(W, o, n, top_of([v for s in S for v in s["v"]]), label, cls)
    for s in S:
        d, pen, first = [], False, -1
        for i, v in enumerate(s["v"]):
            if v is None:
                pen = False
                continue
            first = i if first < 0 else first
            d.append(("L" if pen else "M") + r1(f.X(i)) + "," + r1(f.Y(v)))
            pen = True
        if not d:
            continue
        if o.get("area"):
            f.add("path", d="".join(d) + "V" + r1(f.Y(0)) + "H" + r1(f.X(first)) + "Z", class_="ar " + s["c"])
        f.add("path", d="".join(d), class_="ln " + s["c"])
    f.base()
    labels = []
    for s, i, t in zip(S, ends, labs):
        if i >= 0:
            f.add("circle", cx=f.X(i), cy=f.Y(s["v"][i]), r=4, class_="dot " + s["c"])
            labels.append({"x": f.X(i) + 8, "y": f.Y(s["v"][i]), "t": t})
    for l in (labels if o.get("endText") else spread(labels, 12, f.mt, f.mt + f.ph)):
        f.add("text", l["t"], x=l["x"], y=l["y"] + 4, class_="cap")
    return f.done()


def small_panel(W, x, v, tk, tf, ml, c, name, cls, H=88):
    n, mt = len(x), 6
    ph, pw = H - mt - 15, W - ml - 6
    X = lambda i: ml + pw / n * (i + 0.5)                           # noqa: E731
    Y = lambda val: mt + ph - ph * (val or 0) / tk[-1]              # noqa: E731
    out = [svg_open(W, H, name, cls)]
    for t in tk:
        y = math.floor(Y(t) + 0.5) + 0.5
        if t:
            out.append(tag("line", x1=ml, x2=ml + pw, y1=y, y2=y, class_="gl"))
        out.append(tag("text", tf(t), x=ml - 4, y=y + 3.5, class_="ax x10", text_anchor="end"))
    d = "".join(("L" if i else "M") + r1(X(i)) + "," + r1(Y(val)) for i, val in enumerate(v))
    y0 = math.floor(Y(0) + 0.5) + 0.5
    out += [tag("path", d=d + "V" + r1(Y(0)) + "H" + r1(X(0)) + "Z", class_="ar " + c), tag("path", d=d, class_="ln " + c),
            tag("line", x1=ml, x2=ml + pw, y1=y0, y2=y0, class_="bl"), tag("text", str(x[0]), x=ml, y=H - 3, class_="ax x10"),
            tag("text", str(x[-1]), x=ml + pw, y=H - 3, class_="ax x10", text_anchor="end")]
    return "".join(out) + "</svg>"


def multiples(x, panels, c, vf, suf=""):
    """small panels on one shared scale, one per name; beside each name its latest figure"""
    tk = ticks(max(top_of(q["v"]) for q in panels), 2, not suf)
    tf = tick_format(tk[-1], suf)
    ml = math.ceil(max(tw(tf(t), 10) for t in tk)) + 5
    cells = "".join(
        f'<div class="smc"><div class="smh"><span>{esc(q["name"])}</span><b>{esc(vf(q["v"][-1] or 0))}</b></div>'
        + small_panel(max(110, SMALL), x, q["v"], tk, tf, ml, c, q["name"], "vd")
        + small_panel(max(110, SMALL_PHONE), x, q["v"], tk, tf, ml, c, q["name"], "vp") + "</div>" for q in panels)
    return f'<div class="smcap">Beside each name: its figure for {esc(x[-1])}.</div><div class="sm">{cells}</div>'


def heat_class(v):
    return sum(1 for b in BINS if v >= b)


def heat(W, o, label, cls):
    """a grid of cells in fixed classes; on a narrow page each row's name sits above it"""
    above, R, n = W < 560, len(o["rows"]), len(o["cols"])
    lw = 0 if above else math.ceil(max(tw(t, 12) for t in o["rows"])) + 12
    cw, ch, lh = (W - lw) / n, 22, 17 if above else 0
    rh = ch + lh + (5 if above else 0)
    out = [svg_open(W, R * rh + 20, label, cls)]
    for r, name in enumerate(o["rows"]):
        out.append(tag("text", name, x=0, y=r * rh + 12, class_="ax") if above
                   else tag("text", name, x=lw - 10, y=r * rh + 15, class_="ax", text_anchor="end"))
        for k in range(n):
            out.append(tag("rect", x=lw + k * cw + 1, y=r * rh + lh + 1, width=max(1, cw - 2), height=ch - 2, rx=2,
                           class_=f"hc h{heat_class(o['v'][r][k])}"))
    for k in range(n - 1, -1, -max(1, math.ceil((tw("2000") + 8) / cw))):
        out.append(tag("text", str(o["cols"][k]), x=lw + (k + 0.5) * cw, y=R * rh + 13, class_="ax", text_anchor="middle"))
    return "".join(out) + "</svg>"


def legend(S, line=False, lead=""):
    if len(S) < 2:
        return ""
    key = '<i class="l"></i>' if line else "<i></i>"
    return (f"<span>{esc(lead)}</span>" if lead else "") + "".join(f'<span class="{s["c"]}">{key}{esc(s["name"])}</span>' for s in S)


def hbars(title, rows, wide=False):
    """horizontal bars as rows of name, bar and figure: (name, value, class, text after the figure, group)"""
    top = max([r[1] for r in rows] + [0])
    body = "".join(
        f'<div class="hr{" w" if wide else ""}"><span class="hn">{esc(name)}</span><span class="ht"><i class="{c}" '
        f'style="width:{(100 * v / top if top else 0):.2f}%"></i></span><span class="hv">{nfmt(v)}'
        + (f"<small> {esc(extra)}</small>" if extra else "") + "</span>" + (f'<span class="hg">{esc(group)}</span>' if wide else "") + "</div>"
        for name, v, c, extra, group in rows)
    return (f'<div class="hbt">{esc(title)}</div>' if title else "") + f'<div class="hb">{body}</div>'


def panel(title, inner):
    return f'<div class="pn"><div class="pt">{esc(title)}</div><div>{inner}</div></div>'


def both(kind, o, label, grow=0, wide=HALF):
    """one chart laid out for the wide page and for the phone"""
    return kind(wide, dict(o, grow=grow), label, "vd") + kind(PHONE, o, label, "vp")


def drawn(m, T):
    """{card id: (legend, plot, note)}: every chart as the script first draws it, T being the cards' titles"""
    S = lambda name, c, v: {"name": name, "c": c, "v": v}             # noqa: E731
    cut, out = m["year"], {}

    def put(cid, kind, o, S_=None, line=False, lead="", wide=HALF, note=""):
        out[cid] = (legend(S_ or [], line, lead), both(kind, o, T[cid], GROW.get(cid, 0), wide), note)

    # ---- bitcoin/bitcoin, from its Git history
    hist, yrs = m["hist"], m["hist"]["y"]
    put("c-commits", cols, {"x": yrs, "series": [S("commits", "s1", hist["commits"])], "unit": "Commits", "cap": True})
    s = [S("Returning", "s1", [p - f for p, f in zip(hist["people"], hist["first"])]), S("First-time", "s2", hist["first"])]
    put("c-people", cols, {"x": yrs, "series": s, "unit": "People"}, s)
    pc = lambda a: [None if v is None else 100 * v for v in a]       # noqa: E731
    conc = m["conc"]
    s = [S("The 10 most active", "o1", pc(conc["t10"])), S("The 5 most active", "o2", pc(conc["t5"])), S("The most active", "o3", pc(conc["t1"]))]
    put("c-conc", lines, {"x": yrs, "series": s, "unit": "Share of the year's commits", "suf": "%", "max": 100, "vf": p0}, s, True)
    groups = [c for c in m["cohorts"] if len(c[1]) > 1 and c[1][0] >= 20]
    if groups:
        want = [y for y in (2011, 2014, 2018, 2022) if any(c[0] == y for c in groups)] or [c[0] for c in groups[-4:]]
        x = list(range(1, max(len(c[1]) for c in groups)))
        s = [S(str(c[0]), f"s{want.index(c[0]) + 1}", [100 * c[1][k] / c[1][0] if k < len(c[1]) else None for k in x])
             for c in groups if c[0] in want]
        put("c-cohorts", lines, {"x": x, "series": s, "unit": "Share of the group with a commit that year", "suf": "%",
                                 "xTitle": "Years after the first commit", "vf": p0, "h": 250, "endText": True}, s, True, "First commit in:")
    areas = m["areas"]
    tot = [sum(r[i] for r in areas["commits"]) for i in range(len(yrs))]
    P = [{"name": nm, "v": [100 * v / tot[i] if tot[i] else 0 for i, v in enumerate(areas["commits"][k])]} for k, nm in enumerate(areas["names"])]
    out["c-areas"] = ("", multiples(yrs, sorted(P, key=lambda q: (-q["v"][-1], q["name"])), "s1", p1, "%"), "")
    rel = m["rel"]
    x = [(t[1:] if t.startswith("v") else t) for t in rel["tag"]]
    x = [t[:-2] if t.endswith(".0") else t for t in x]
    ml = gutter((top_of(rel["commits"]), 3, True), (top_of(rel["people"]), 3, True))
    out["c-rel"] = ("", "".join(panel(name, both(cols, {"x": x, "series": [S(name.lower(), "s1", rel[key])], "h": 170, "nt": 3, "ml": ml,
                                                         "cap": True}, T["c-rel"], 0, FULL))
                                for name, key in (("Commits", "commits"), ("Contributors", "people"))), "")

    # ---- pull requests and review, for bitcoin/bitcoin
    g = m["gh"][CORE]
    gy, o, b, d = g["y"], g["o"], g["b"], g["d"]
    s = [S("Merged", "s1", o["merged"]), S("Closed without merging", "so", o["closed"]), S("Still open", "s2", o["open"])]
    put("g-opened", cols, {"x": gy, "series": s, "unit": "Pull requests"}, s)
    s = [S("Open pull requests", "s1", b["prs"])] + ([S("Open issues", "s2", b["issues"])] if top_of(b["issues"]) else [])
    januaries = lambda months: [(i, t[:4]) for i, t in enumerate(months) if t[5:] == "01"]     # noqa: E731
    put("g-backlog", lines, {"x": b["m"], "xt": januaries(b["m"]), "series": s, "unit": "Open at the end of the month"}, s, True,
        note="" if len(s) > 1 else "No issues are recorded for this repository.")
    put("g-merged", cols, {"x": gy, "series": [S("merged", "s1", g["m"]["merged"])], "unit": "Pull requests", "cap": True})
    ml = gutter((top_of(o["med"]), 3, False), (top_of(o["p90"]), 3, False))
    mr = 14 + math.ceil(max(tw(f1(last_of(o["med"])), 11, True), tw(f1(last_of(o["p90"])), 11, True)))
    out["g-days"] = ("", "".join(panel(title, both(lines, {"x": gy, "series": [S(title, c, o[key])], "h": 128, "nt": 3, "whole": False,
                                                           "ml": ml, "mrMin": mr, "vf": f1}, T["g-days"]))
                                 for title, c, key in (("Median, days", "s1", "med"), ("90th percentile, days", "s2", "p90"))), "")
    s = [S("Comments", "s1", d["comments"]), S("Inline review comments", "s2", d["inline"]), S("Reviews", "s3", d["reviews"])]
    put("g-disc", lines, {"x": gy, "series": s, "unit": "Written in the year"}, s, True)
    s = [S("Reviewers", "s1", g["r"]["reviewers"]), S("Authors of merged pull requests", "s2", g["m"]["authors"])]
    put("g-people", lines, {"x": gy, "series": s, "unit": "Accounts"}, s, True)
    for cid, kinds in (("g-yes", m["kinds"]["yes"]), ("g-no", m["kinds"]["no"])):
        s = [S(k, f"s{i + 1}", g["v"][k]["n"]) for i, k in enumerate(kinds)]
        if any(top_of(q["v"]) for q in s):
            put(cid, cols, {"x": gy, "series": s, "unit": "Verdicts written"}, s)
        else:
            out[cid] = (legend(s), '<div class="empty">None found for this repository.</div>', "")

    # ---- Bitcoin Improvement Proposals
    bips = m["bips"]
    s = [S(nm, f"s{k + 1}", bips["n"][k]) for k, nm in enumerate(bips["layers"])]
    put("b-year", cols, {"x": bips["y"], "series": s, "unit": "BIPs"}, s)
    share = lambda part: [(name, n, "s1", f"({p0(100 * n / bips['total'])})", "") for name, n in part]      # noqa: E731
    out["b-status"] = ("", hbars("By status", share(bips["status"])) + hbars("By layer", share(bips["layer"]))
                       + hbars("By type", share(bips["type"])), "")

    # ---- every repository
    eco = m["eco"]
    ey, top, rest = eco["y"], eco["top"], [grp for grp in eco["groups"] if grp not in eco["top"]]
    color = {grp: f"s{k + 1}" for k, grp in enumerate(top)}
    s = [S(grp, color[grp], eco["gy"][grp]["c"]) for grp in top]
    if rest:
        s.append(S(f"Other groups ({len(rest)})", "so", [sum(eco["gy"][grp]["c"][i] for grp in rest) for i in range(len(ey))]))
    put("e-commits", cols, {"x": ey, "series": s, "unit": "Commits", "h": 320}, s, wide=FULL)
    P = sorted(({"name": grp, "v": eco["gy"][grp]["p"]} for grp in eco["groups"]), key=lambda q: (-q["v"][-1], q["name"]))
    out["e-people"] = ("", panel("All repositories, each person counted once",
                                 both(lines, {"x": ey, "series": [S("contributors", "s1", eco["all"]["p"])], "h": 210, "area": True},
                                      T["e-people"], 0, FULL))
                       + panel("By group. A person active in several groups is counted in each.", multiples(ey, P, "s1", nfmt)), "")
    repos = [dict(zip(("repo", "group", "fork", "lang", "arch", "stars", "commits", "people", "first", "last", "cly", "ply"), r))
             for r in eco["repos"]]
    by_name = {r["repo"]: r for r in repos}
    shown = by_name.get(CORE) or repos[0]
    yearly = eco["ry"].get(shown["repo"])
    series = {"c": [0] * len(ey), "p": [0] * len(ey)}
    if yearly:
        for i in range(len(yearly[1])):
            series["c"][yearly[0] - ey[0] + i], series["p"][yearly[0] - ey[0] + i] = yearly[1][i], yearly[2][i]
    facts = "".join(f"<div><dt>{esc(k)}</dt><dd>{esc(v)}</dd></div>" for k, v in (
        ("Group", shown["group"]), ("First commit", long_date(shown["first"]) if shown["first"] else "None of its own"),
        ("Latest commit", long_date(shown["last"]) if shown["last"] else "None of its own"), ("Stars on GitHub", nfmt(shown["stars"])),
        ("Commits, all time", nfmt(shown["commits"] or 0)), ("Contributors, all time", nfmt(shown["people"] or 0)),
        (f"Commits in {cut}", nfmt(shown["cly"] or 0)), (f"Contributors in {cut}", nfmt(shown["ply"] or 0))))
    out["facts"], out["shown"] = facts, shown["repo"]
    out["e-repo"] = ("", "".join(
        panel(title, both(cols, {"x": ey, "series": [S(key, "s1", series[key])], "h": 200, "cap": True}, f"{title}, {shown['repo']}", 0, PAIR))
        for title, key in (("Commits per year", "c"), ("Contributors per year", "p")))
        if yearly else '<div class="empty">No commits of its own: its history is counted in another repository.</div>', "")
    ranked = sorted(repos, key=lambda r: (r["commits"] is None, -(r["commits"] or 0), r["repo"].lower()))
    head = ("Repository", "Group", "First commit", "Commits", "Contributors", f"Commits in {cut}", f"Contributors in {cut}", "Stars")
    sort = {"Commits": ' aria-sort="descending"'}
    out["e-table"] = ("", '<table aria-label="All repositories"><thead><tr>' + "".join(
        f'<th scope="col"{sort.get(h, "")}>{esc(h)}</th>' for h in head)
        + "</tr></thead><tbody>" + "".join(
            f'<tr><th scope="row">{esc(r["repo"])}</th><td>{esc(r["group"])}</td><td>{esc(r["first"] or "")}</td>'
            + "".join(f"<td>{nfmt(r[k])}</td>" for k in ("commits", "people", "cly", "ply", "stars")) + "</tr>" for r in ranked)
        + "</tbody></table>", "")
    busiest = sorted((r for r in repos if (r["ply"] or 0) > 0), key=lambda r: (-r["ply"], -(r["cly"] or 0), r["repo"]))[:25]
    present = {r["group"] for r in busiest}
    s = [S(grp, color[grp], []) for grp in top if grp in present]
    if any(grp in present for grp in rest):
        s.append(S(f"Other groups ({len(rest)})", "so", []))
    out["e-top"] = (legend(s), hbars("", [(r["repo"], r["ply"], color.get(r["group"], "so"), "", r["group"]) for r in busiest], True), "")

    # ---- where developers talk
    ml_, forum, subj = m["ml"], m["forum"], m["subjects"]

    def two(cid, x, xt, left, right):
        """two measures of one thing on scales of their own, as two panels with their plots lined up"""
        ml = gutter((top_of(left[1]), 3, True), (top_of(right[1]), 3, True))
        return "".join(panel(name, both(cols, {"x": x, "xt": xt, "series": [S(name.lower(), c, v)], "h": 128, "nt": 3, "ml": ml,
                                               "cap": True}, f"{T[cid]}: {name.lower()}")) for (name, v), c in ((left, "s1"), (right, "s2")))

    out["t-list"] = ("", two("t-list", ml_["y"], None, ("Messages", ml_["messages"]), ("Senders", ml_["senders"])), "")
    out["t-forum"] = ("", two("t-forum", forum["m"], januaries(forum["m"]), ("Posts", forum["posts"]), ("Posters", forum["posters"])), "")
    grid = {"rows": subj["names"], "cols": subj["y"], "v": subj["src"]["mailing_list"]}
    out["t-subjects"] = (f'<span>{esc(SOURCE_UNIT["mailing_list"])}</span>' + "".join(
        f'<span class="h{k}"><i></i>{esc(nm)}</span>' for k, nm in enumerate(BIN_NAMES)),
        heat(FULL, grid, T["t-subjects"], "vd") + heat(PHONE, grid, T["t-subjects"], "vp"), "")
    return out


# ---------------------------------------------------------------- the page

CSS = """
:root{--bg:#fff;--fg:#1f2328;--mut:#59636e;--line:#d1d9e0;--card:#f6f8fa;--hot:#b35900;--gl:#e6eaef;--bl:#8c959f;
--s1:#f7931a;--s2:#257de0;--s3:#008a17;--s4:#ee7fac;--s5:#6a4ce2;--s6:#00b894;--s7:#ec4647;--so:#8b949e;
--o1:#f7931a;--o2:#bc6d04;--o3:#834b05;
--h0:#f3f5f7;--h1:#ffe2c9;--h2:#fec490;--h3:#fd9e38;--h4:#de8207;--h5:#af6608;--h6:#804800}
@media (prefers-color-scheme:dark){:root{--bg:#0d1117;--fg:#e6edf3;--mut:#9198a1;--line:#30363d;--card:#151b23;--hot:#f7931a;--gl:#21262d;--bl:#6e7681;
--s1:#df830d;--s2:#338ced;--s3:#0aac23;--s4:#e24d8b;--s5:#9887ef;--s6:#00a888;--s7:#cb4549;--so:#6e7681;
--o1:#8f5206;--o2:#c47206;--o3:#faa043;
--h0:#161b22;--h1:#462400;--h2:#623602;--h3:#844b00;--h4:#ac6301;--h5:#d57c07;--h6:#fd9e38}}
*{box-sizing:border-box}
html{-webkit-text-size-adjust:100%}
body{margin:0 auto;max-width:1080px;padding:24px 16px 48px;background:var(--bg);color:var(--fg);
 font:15px/1.5 -apple-system,BlinkMacSystemFont,"Segoe UI",Helvetica,Arial,sans-serif}
h1{font-size:24px;margin:0 0 4px}
h2{font-size:19px;margin:44px 0 4px;scroll-margin-top:12px}
h3{font-size:15px;margin:0;line-height:1.35}
a{color:var(--hot)}
p.lead,p.note{color:var(--mut);margin:6px 0 14px}
p.note{font-size:13px}
nav{display:flex;flex-wrap:wrap;gap:4px 18px;font-size:13px;margin:14px 0 18px;padding:8px 0;border-top:1px solid var(--line);border-bottom:1px solid var(--line)}
nav a{color:var(--fg);text-decoration:none}
nav a:hover,nav a:focus{color:var(--hot);text-decoration:underline}
.tiles{display:grid;grid-template-columns:repeat(12,1fr);gap:12px}
.tile{grid-column:span 3;background:var(--card);border:1px solid var(--line);border-radius:8px;padding:12px 14px;min-width:0}
.tile.w{grid-column:span 4}
.tile .lbl{font-size:12px;color:var(--mut)}
.tile .val{font-size:24px;font-weight:600;line-height:1.25;margin:2px 0 0}
.tile .val small{font-size:12px;font-weight:400;color:var(--mut);margin-left:6px}
.tile .sub{font-size:12px;color:var(--mut)}
.sp{display:block;margin-top:8px}
.sp polyline{fill:none;stroke:var(--bl);stroke-width:1.5;stroke-linejoin:round;stroke-linecap:round}
.sp circle{fill:var(--s1)}
.cards{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:16px;margin:14px 0}
.card{margin:0;border:1px solid var(--line);border-radius:8px;padding:14px 16px 12px;background:var(--bg);min-width:0;display:flex;flex-direction:column}
.card.full{grid-column:1/-1}
.card .sub{font-size:12.5px;line-height:1.45;color:var(--mut);margin:3px 0 10px}
.card .fn{font-size:12px;color:var(--mut);margin:8px 0 0}
.legend{display:flex;flex-wrap:wrap;gap:3px 14px;font-size:12px;color:var(--mut);margin:0 0 8px}
.legend:empty{display:none}
.legend span{display:inline-flex;align-items:center;white-space:nowrap}
.legend i{display:inline-block;width:10px;height:10px;border-radius:2px;margin-right:5px;background:var(--c);flex:none}
.legend i.l{height:2px;width:14px;border-radius:1px}
.legend .h0 i{box-shadow:inset 0 0 0 1px var(--line)}
.plot{position:relative}
.plot.two{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:8px 24px}
.plot svg{display:block;overflow:visible;touch-action:pan-y;outline:none;-webkit-tap-highlight-color:transparent}
.plot svg.st{width:100%;height:auto}
.plot svg.vp{display:none}
html:not(.js) .jsonly,.js .nojs{display:none}
.plot svg:focus-visible{outline:2px solid var(--hot);outline-offset:2px;border-radius:4px}
.pn{min-width:0}
.pn+.pn{margin-top:10px}
.plot.two .pn+.pn{margin-top:0}
.pt{font-size:12px;color:var(--mut);margin:0 0 2px}
.ax{font-size:11px;fill:var(--mut);font-variant-numeric:tabular-nums}
.x10{font-size:10px}
.gl{stroke:var(--gl);stroke-width:1}
.bl{stroke:var(--bl);stroke-width:1}
.m{fill:var(--c)}
.ln{fill:none;stroke:var(--c);stroke-width:2;stroke-linejoin:round;stroke-linecap:round}
.ar{fill:var(--c);opacity:.12}
.dot{fill:var(--c);stroke:var(--bg);stroke-width:2}
.hl{fill:var(--fg);opacity:.07}
.xh{stroke:var(--bl);stroke-width:1}
.cap{font-size:11px;font-weight:600;fill:var(--fg);font-variant-numeric:tabular-nums;paint-order:stroke;stroke:var(--bg);stroke-width:3px;stroke-linejoin:round}
.s1{--c:var(--s1)}.s2{--c:var(--s2)}.s3{--c:var(--s3)}.s4{--c:var(--s4)}.s5{--c:var(--s5)}.s6{--c:var(--s6)}.s7{--c:var(--s7)}.so{--c:var(--so)}
.o1{--c:var(--o1)}.o2{--c:var(--o2)}.o3{--c:var(--o3)}
.h0{--c:var(--h0)}.h1{--c:var(--h1)}.h2{--c:var(--h2)}.h3{--c:var(--h3)}.h4{--c:var(--h4)}.h5{--c:var(--h5)}.h6{--c:var(--h6)}
.hc{fill:var(--c)}
.m,.ln,.ar,.dot,.hc,.legend i,.ht i,.chip i,.tg i,.sp circle{forced-color-adjust:none}
.hsel{fill:none;stroke:var(--fg);stroke-width:1.5}
.empty{font-size:13px;color:var(--mut);padding:28px 0;text-align:center}
.foot{display:flex;justify-content:space-between;align-items:center;gap:10px;font-size:12px;color:var(--mut);margin-top:auto;padding-top:10px}
.foot a{color:var(--mut)}
.tvb,.seg button,.chip{font:inherit;font-size:12px;color:var(--fg);background:var(--card);border:1px solid var(--line);border-radius:6px;padding:3px 10px;cursor:pointer}
.tvb{flex:none}
.tvb:hover,.chip:hover:not(:disabled),.seg button:hover{border-color:var(--bl)}
.tw{overflow:auto;max-height:330px;margin-top:10px;border:1px solid var(--line);border-radius:6px}
table{border-collapse:collapse;width:100%;font-size:12.5px}
th,td{padding:4px 9px;text-align:right;white-space:nowrap;border-bottom:1px solid var(--line);font-variant-numeric:tabular-nums;font-weight:400}
th:first-child,td:first-child{text-align:left}
thead th{position:sticky;top:0;background:var(--card);font-weight:600;z-index:1}
tbody tr:last-child th,tbody tr:last-child td{border-bottom:0}
.bar{display:flex;flex-wrap:wrap;align-items:center;gap:8px 12px;margin:12px 0 4px;font-size:13px}
.bar .k{color:var(--mut)}
.seg{display:inline-flex;flex-wrap:wrap;gap:6px}
.seg button{font-size:13px;padding:5px 12px}
.seg button[aria-pressed=true]{background:var(--fg);color:var(--bg);border-color:var(--fg)}
.chips{display:flex;flex-wrap:wrap;gap:5px;margin:0 0 10px}
.chip{padding:2px 8px;border-radius:12px;display:inline-flex;align-items:center}
.chip i{display:none;width:8px;height:8px;border-radius:50%;background:var(--c);margin-right:5px}
.chip.on{border-color:var(--bl);background:var(--bg);font-weight:600}
.chip.on i{display:inline-block}
.chip:disabled{opacity:.45;cursor:default}
.sm{display:grid;grid-template-columns:repeat(auto-fill,minmax(176px,1fr));gap:14px 20px}
.smcap{font-size:12px;color:var(--mut);margin:0 0 8px}
.smc{min-width:0}
.smh{display:flex;justify-content:space-between;align-items:flex-end;gap:8px;font-size:12.5px;line-height:1.3;min-height:2.6em;margin-bottom:3px}
.smh span{overflow-wrap:anywhere}
.smh b{font-variant-numeric:tabular-nums}
.hb{display:grid;gap:4px}
.hbt{font-size:12px;color:var(--mut);margin:10px 0 4px}
.hbt:first-child{margin-top:0}
.hr{display:grid;grid-template-columns:minmax(0,200px) minmax(0,1fr) 78px;gap:10px;align-items:center;width:100%;font:inherit;font-size:13px;
 text-align:left;color:inherit;background:none;border:0;border-radius:4px;padding:1px 0}
.hr.w{grid-template-columns:minmax(0,250px) minmax(0,1fr) 40px minmax(0,190px)}
button.hr{cursor:pointer}
button.hr:hover .hn,button.hr:focus-visible .hn{text-decoration:underline}
.hn,.hg{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.ht{display:block;height:14px}
.ht i{display:block;height:100%;min-width:2px;background:var(--c);border-radius:0 4px 4px 0}
.hv{text-align:right;font-variant-numeric:tabular-nums;font-weight:600;white-space:nowrap}
.hv small{font-weight:400;color:var(--mut);font-size:12px}
.hg{color:var(--mut);font-size:12px}
.ex{display:flex;flex-wrap:wrap;gap:10px 16px;align-items:end;margin:0 0 12px}
.ex label{display:block;font-size:12px;color:var(--mut)}
.ex input,.ex select{display:block;margin-top:3px;width:290px;max-width:100%;padding:7px 8px;border:1px solid var(--line);border-radius:6px;background:var(--bg);color:var(--fg);font:inherit}
.ex .msg{font-size:12px;color:var(--mut);padding-bottom:8px}
.facts{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:10px 16px;margin:0 0 6px}
.facts div{min-width:0}
.facts dt{font-size:12px;color:var(--mut)}
.facts dd{margin:0;font-weight:600;overflow-wrap:anywhere}
.rt{overflow:auto;max-height:540px;border:1px solid var(--line);border-radius:6px}
.rt thead th{white-space:normal;vertical-align:bottom}
.rt thead button{all:unset;cursor:pointer;font-weight:600}
.rt button:focus-visible{outline:2px solid var(--hot);outline-offset:2px}
.rt th[aria-sort=ascending] button::after{content:"\\00A0\\25B2";font-size:9px}
.rt th[aria-sort=descending] button::after{content:"\\00A0\\25BC";font-size:9px}
.rt tbody button{all:unset;cursor:pointer;color:var(--hot)}
.rt tbody button:hover{text-decoration:underline}
.rt td:nth-child(2),.rt th:nth-child(2),.rt td:nth-child(3),.rt th:nth-child(3){text-align:left}
.tip{position:fixed;z-index:10;left:0;top:0;pointer-events:none;background:var(--bg);color:var(--fg);border:1px solid var(--line);border-radius:6px;
 box-shadow:0 4px 14px rgba(0,0,0,.18);padding:7px 10px;font-size:12.5px;line-height:1.45;max-width:min(330px,calc(100vw - 16px))}
.tip .tt{font-weight:600;margin-bottom:2px}
.tg{display:grid;grid-template-columns:auto auto minmax(0,1fr);gap:0 6px;align-items:center}
.tg i{width:10px;height:2px;border-radius:1px;background:var(--c)}
.tg i.none{background:none}
.tg b{font-variant-numeric:tabular-nums;white-space:nowrap;text-align:right}
.tg span{color:var(--mut)}
.read li{margin:6px 0}
footer{margin-top:36px;padding-top:12px;border-top:1px solid var(--line);font-size:13px;color:var(--mut)}
@media (max-width:860px){
 .plot svg.vd{display:none}
 .plot svg.vp{display:block}
 html:not(.js) .cards{max-width:520px}
 .cards{grid-template-columns:minmax(0,1fr)}
 .tile,.tile.w{grid-column:span 6}
 .tile:last-child{grid-column:span 12}
 .plot.two{grid-template-columns:minmax(0,1fr)}
 .facts{grid-template-columns:repeat(2,minmax(0,1fr))}
 .hr,.hr.w{grid-template-columns:minmax(0,1fr) auto;gap:2px 10px}
 .hr .hn{grid-column:1/-1}
 .hr .hg{display:none}
 .sm{grid-template-columns:repeat(2,minmax(0,1fr));gap:14px}
 .card{padding:12px 12px 10px}
}
"""

JS = r"""
(function () {
'use strict';
var D = JSON.parse(document.getElementById('bda-data').textContent);
var NS = document.querySelector('svg').namespaceURI;
var nf = new Intl.NumberFormat('en-US'), nf1 = new Intl.NumberFormat('en-US', {minimumFractionDigits: 1, maximumFractionDigits: 1});
var MON = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December'];
function fmt(v) { return v == null ? '' : nf.format(v); }
function f1(v) { return v == null ? '' : nf1.format(v); }
function p0(v) { return v == null ? '' : Math.round(v) + '%'; }
function p1(v) { return v == null ? '' : (v < 10 ? v.toFixed(1) : Math.round(v)) + '%'; }
function x100(v) { return v == null ? null : 100 * v; }
function day(iso) { if (!iso) return ''; var p = iso.split('-'); return MON[+p[1] - 1] + ' ' + (+p[2]) + ', ' + p[0]; }
function month(ym) { var p = ym.split('-'); return MON[+p[1] - 1] + ' ' + p[0]; }
function h(tag, cls, text) { var e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; }
function s(tag, a, text) { var e = document.createElementNS(NS, tag), k; for (k in a) e.setAttribute(k, a[k]); if (text != null) e.textContent = text; return e; }
function max(a) { var m = 0, i; for (i = 0; i < a.length; i++) if (a[i] != null && a[i] > m) m = a[i]; return m; }
function sum(a) { var t = 0, i; for (i = 0; i < a.length; i++) t += a[i] || 0; return t; }
var cx = document.createElement('canvas').getContext('2d'), FONT = getComputedStyle(document.body).fontFamily;
function tw(t, px, wt) { cx.font = (wt || 400) + ' ' + (px || 11) + 'px ' + FONT; return cx.measureText(String(t)).width; }

// ---- axis ticks: round steps from zero, the last one at or above the largest value
function ticks(mx, n, whole) {
  if (!(mx > 0)) mx = 1;
  var raw = mx / n, p = Math.pow(10, Math.floor(Math.log(raw) / Math.LN10)), q = raw / p, st = (q <= 1 ? 1 : q <= 2 ? 2 : q <= 2.5 ? 2.5 : q <= 5 ? 5 : 10) * p, out = [], v = 0;
  if (whole && st < 1) st = 1;
  if (whole && st % 1) st = Math.ceil(st / 5) * 5;
  for (; v < mx - st * 1e-9; v += st) out.push(+v.toPrecision(12));
  out.push(+v.toPrecision(12));
  return out;
}
function tfmt(mx, suf) { suf = suf || ''; return function (v) { return (mx >= 10000 && v ? (v / 1000) + 'K' : fmt(v)) + suf; }; }
// the left margin that the widest tick label of several stacked panels needs, so their plots line up
function gutter(list) {
  var w = 0;
  list.forEach(function (a) { var tk = ticks(a[0], a[1] || 4, a[2] !== false), tf = tfmt(tk[tk.length - 1], a[3]); w = Math.max(w, max(tk.map(function (t) { return tw(tf(t)); }))); });
  return Math.ceil(w) + 8;
}
function lastOf(a) { var i = a.length - 1; while (i >= 0 && a[i] == null) i--; return i < 0 ? null : a[i]; }

// ---- one tooltip for the page: values lead, names follow
var tip = h('div', 'tip'), live = null;
tip.hidden = true; tip.setAttribute('role', 'status'); document.body.appendChild(tip);
function showTip(title, rows, x, y, touch) {
  tip.textContent = '';
  if (title) tip.appendChild(h('div', 'tt', title));
  var g = h('div', 'tg');
  rows.forEach(function (r) { g.appendChild(h('i', r.k || 'none')); g.appendChild(h('b', null, r.v)); g.appendChild(h('span', null, r.n)); });
  tip.appendChild(g);
  tip.hidden = false;
  var w = tip.offsetWidth, hh = tip.offsetHeight, vw = document.documentElement.clientWidth, vh = window.innerHeight;
  var left = touch ? x - w / 2 : x + 14, top = y - hh - (touch ? 26 : 12);
  if (!touch && left + w > vw - 8) left = x - w - 14;
  left = Math.max(8, Math.min(left, vw - w - 8));
  if (top < 8) top = Math.min(vh - hh - 8, y + 20);
  tip.style.left = Math.round(left) + 'px'; tip.style.top = Math.round(top) + 'px';
}
function release() { var c = live; live = null; if (c) c(); tip.hidden = true; }
document.addEventListener('pointerdown', function (e) { if (!e.target.closest || !e.target.closest('[data-tip]')) release(); }, true);
window.addEventListener('scroll', release, {passive: true});
document.addEventListener('keydown', function (e) { if (e.key === 'Escape') release(); });
// locate(px, py) gives the index under the pointer or -1; show(i) marks it and returns {title, rows, x, y}; clear() unmarks
function interact(node, count, locate, show, clear, opt) {
  var cur = -1, step = (opt && opt.down) || 0;
  node.setAttribute('data-tip', '');
  function clr() { cur = -1; clear(); }
  function go(i, e) {
    if (i < 0 || i >= count) { if (live === clr && !(e && e.pointerType === 'touch')) release(); return; }
    if (live !== clr) { release(); live = clr; }
    cur = i;
    var t = show(i), r = node.getBoundingClientRect();
    if (!t) { release(); return; }
    showTip(t.title, t.rows, e ? e.clientX : r.left + t.x, e ? e.clientY : r.top + t.y, !!e && e.pointerType === 'touch');
  }
  function at(e) { var r = node.getBoundingClientRect(); go(locate(e.clientX - r.left, e.clientY - r.top), e); }
  node.addEventListener('pointermove', at);
  node.addEventListener('pointerdown', at);
  node.addEventListener('pointerleave', function (e) { if (e.pointerType !== 'touch' && live === clr) release(); });
  node.addEventListener('keydown', function (e) {
    var d = e.key === 'ArrowRight' ? 1 : e.key === 'ArrowLeft' ? -1 : step && e.key === 'ArrowDown' ? step : step && e.key === 'ArrowUp' ? -step : 0;
    if (!d) return;
    e.preventDefault();
    go(cur < 0 ? (d > 0 ? 0 : count - 1) : Math.max(0, Math.min(count - 1, cur + d)));
  });
  if (opt && opt.focus) node.addEventListener('focus', function () { if (node.matches(':focus-visible')) go(0); });
  node.addEventListener('blur', function () { if (live === clr) release(); });
}

// ---- pieces shared by the charts
var label = '', grow = 0, KEYS = '. Use the arrow keys to read the values.';
function legend(lg, S, line) {
  if (!lg || S.length < 2) return;
  S.forEach(function (q) { var sp = h('span', q.c); sp.appendChild(h('i', line ? 'l' : '')); sp.appendChild(document.createTextNode(q.name)); lg.appendChild(sp); });
}
function panel(host, title) { var d = h('div', 'pn'), p = h('div'); if (title) d.appendChild(h('div', 'pt', title)); d.appendChild(p); host.appendChild(d); return p; }
function empty(host, text) { host.appendChild(h('div', 'empty', text)); }
function note(fig, text) { var p = h('p', 'fn dyn', text); fig.insertBefore(p, fig.querySelector('.foot')); }
function cap(x, y, w, hh, r) {
  r = Math.max(0, Math.min(r, w / 2, hh));
  return 'M' + x + ',' + (y + hh) + 'V' + (y + r) + 'Q' + x + ',' + y + ' ' + (x + r) + ',' + y + 'H' + (x + w - r) + 'Q' + (x + w) + ',' + y + ' ' + (x + w) + ',' + (y + r) + 'V' + (y + hh) + 'Z';
}
// labels that would touch are moved apart as a block around their middle; one moved too far from its mark is dropped
function spread(L, gap, lo, hi) {
  L.sort(function (a, b) { return a.y - b.y; });
  var G = L.map(function (l) { l.y0 = l.y; return {s: l.y, items: [l]}; }), i = 0;
  while (i < G.length - 1) {
    var a = G[i], b = G[i + 1];
    if ((b.s / b.items.length - (b.items.length - 1) * gap / 2) - (a.s / a.items.length + (a.items.length - 1) * gap / 2) < gap) { a.s += b.s; a.items = a.items.concat(b.items); G.splice(i + 1, 1); if (i) i--; } else i++;
  }
  G.forEach(function (g) {
    var n = g.items.length, top = Math.max(lo, Math.min(hi - (n - 1) * gap, g.s / n - (n - 1) * gap / 2));
    g.items.forEach(function (l, k) { l.y = top + k * gap; });
  });
  return L.filter(function (l) { return Math.abs(l.y - l.y0) <= 7; });
}
function frame(host, o, n, mx) {
  var W = Math.max(200, host.clientWidth), H = o.h || 224 + grow, tk = ticks(o.max || mx, o.nt || 4, o.whole !== false), ymax = tk[tk.length - 1], tf = tfmt(ymax, o.suf);
  var ml = Math.max(o.ml || 0, Math.ceil(max(tk.map(function (t) { return tw(tf(t)); }))) + 8), mr = o.mr == null ? 8 : o.mr, mt = o.unit ? 26 : 12, mb = o.xTitle ? 38 : 22;
  var pw = Math.max(60, W - ml - mr), ph = H - mt - mb, bw = pw / n;
  var svg = s('svg', {width: W, height: H, role: 'img', tabindex: 0, 'aria-label': (o.label || label) + KEYS});
  var f = {svg: svg, W: W, H: H, ml: ml, mt: mt, pw: pw, ph: ph, bw: bw, X: function (i) { return ml + bw * (i + 0.5); }, Y: function (v) { return mt + ph - ph * v / ymax; }};
  if (o.unit) svg.appendChild(s('text', {x: 0, y: 11, class: 'ax'}, o.unit));
  tk.forEach(function (t) {
    var y = Math.round(f.Y(t)) + 0.5;
    if (t) svg.appendChild(s('line', {x1: ml, x2: ml + pw, y1: y, y2: y, class: 'gl'}));
    svg.appendChild(s('text', {x: ml - 6, y: y + 4, class: 'ax', 'text-anchor': 'end'}, tf(t)));
  });
  var c = o.xt || o.x.map(function (t, i) { return [i, String(t)]; });
  if (c.length) {
    var wm = max(c.map(function (q) { return tw(q[1]); })), gap = c.length > 1 ? (f.X(c[c.length - 1][0]) - f.X(c[0][0])) / (c.length - 1) : 1e9, k = Math.max(1, Math.ceil((wm + 8) / gap)), j;
    for (j = c.length - 1; j >= 0; j -= k) svg.appendChild(s('text', {x: f.X(c[j][0]), y: mt + ph + 15, class: 'ax', 'text-anchor': 'middle'}, c[j][1]));
  }
  if (o.xTitle) svg.appendChild(s('text', {x: ml + pw / 2, y: H - 4, class: 'ax', 'text-anchor': 'middle'}, o.xTitle));
  f.base = function () { var y = Math.round(f.Y(0)) + 0.5; svg.appendChild(s('line', {x1: ml, x2: ml + pw, y1: y, y2: y, class: 'bl'})); };
  f.at = function (px) { return px < ml - 6 || px > ml + pw + 6 ? -1 : Math.max(0, Math.min(n - 1, Math.floor((px - ml) / bw))); };
  host.appendChild(svg);
  return f;
}

// ---- columns, one series or stacked
function cols(host, o) {
  var n = o.x.length, S = o.series, tot = o.x.map(function (_, i) { return S.reduce(function (a, q) { return a + (q.v[i] || 0); }, 0); });
  var f = frame(host, o, n, max(tot)), svg = f.svg, bwid = Math.max(1, Math.min(24, f.bw - (f.bw >= 9 ? 2 : f.bw >= 4 ? 1 : 0.3))), i, j;
  var hl = s('rect', {class: 'hl', x: 0, y: f.mt, width: Math.max(f.bw, 3), height: f.ph, visibility: 'hidden'});
  svg.appendChild(hl);
  for (i = 0; i < n; i++) {
    var top = -1, base = 0;
    for (j = 0; j < S.length; j++) if (S[j].v[i] > 0) top = j;
    for (j = 0; j <= top; j++) {
      var v = S[j].v[i] || 0, y0 = f.Y(base), y1 = f.Y(base + v), x = f.X(i) - bwid / 2, g;
      if (!(v > 0)) continue;
      base += v;
      if (j === top) svg.appendChild(s('path', {d: cap(x, y1, bwid, y0 - y1, 4), class: 'm ' + S[j].c}));
      else { g = y0 - y1 > 3 ? 2 : 0; svg.appendChild(s('rect', {x: x, y: y1 + g, width: bwid, height: Math.max(0.5, y0 - y1 - g), class: 'm ' + S[j].c})); }
    }
  }
  f.base();
  if (o.cap) {                                   // the value on the latest column and on the tallest one
    var last = n - 1, pk = tot.indexOf(max(tot)), done = [];
    (pk === last ? [last] : [last, pk]).forEach(function (i) {
      var t = fmt(tot[i]), w = tw(t, 11, 600), x = Math.max(f.ml + w / 2, Math.min(f.ml + f.pw + 6 - w / 2, f.X(i))), y = f.Y(tot[i]), k;
      for (k = 0; k < n; k++) if (Math.abs(f.X(k) - x) < w / 2 + bwid / 2) y = Math.min(y, f.Y(tot[k]));
      if (done.length && Math.abs(x - done[0].x) < (w + done[0].w) / 2 + 6) return;
      done.push({x: x, w: w});
      svg.appendChild(s('text', {x: x, y: y - 5, class: 'cap', 'text-anchor': 'middle'}, t));
    });
  }
  interact(svg, n, f.at, function (i) {
    var rows;
    hl.setAttribute('x', f.X(i) - Math.max(f.bw, 3) / 2); hl.setAttribute('visibility', 'visible');
    if (o.tip) rows = o.tip(i);
    else {
      rows = S.map(function (q) { return {k: q.c, v: fmt(q.v[i] || 0), n: q.name}; }).reverse();
      if (S.length > 1) rows.push({v: fmt(tot[i]), n: o.total || 'total'});
    }
    return {title: o.tt ? o.tt(i) : String(o.x[i]), rows: rows, x: f.X(i), y: f.Y(tot[i])};
  }, function () { hl.setAttribute('visibility', 'hidden'); });
}

// ---- lines, with a crosshair that reads every series at one position
function lines(host, o) {
  var n = o.x.length, S = o.series, vf = o.vf || fmt, all = [], ends = [], labs = [];
  S.forEach(function (q) {
    var i = n - 1;
    while (i >= 0 && q.v[i] == null) i--;
    ends.push(i); all = all.concat(q.v);
    labs.push(i < 0 ? '' : o.endText ? o.endText(q) : vf(q.v[i]));
  });
  o.mr = Math.max(o.mrMin || 0, 14 + Math.ceil(max(labs.map(function (t) { return tw(t, 11, 600); }))));
  var f = frame(host, o, n, max(all)), svg = f.svg;
  S.forEach(function (q) {
    var d = '', pen = 0, first = -1, lastI = -1, i;
    for (i = 0; i < n; i++) {
      if (q.v[i] == null) { pen = 0; continue; }
      if (first < 0) first = i;
      lastI = i;
      d += (pen ? 'L' : 'M') + f.X(i).toFixed(1) + ',' + f.Y(q.v[i]).toFixed(1); pen = 1;
    }
    if (!d) return;
    if (o.area) svg.appendChild(s('path', {d: d + 'V' + f.Y(0).toFixed(1) + 'H' + f.X(first).toFixed(1) + 'Z', class: 'ar ' + q.c}));
    svg.appendChild(s('path', {d: d, class: 'ln ' + q.c}));
  });
  f.base();
  var L = [];
  S.forEach(function (q, k) {
    var i = ends[k];
    if (i < 0) return;
    svg.appendChild(s('circle', {cx: f.X(i), cy: f.Y(q.v[i]), r: 4, class: 'dot ' + q.c}));
    L.push({x: f.X(i) + 8, y: f.Y(q.v[i]), t: labs[k]});
  });
  (o.endText ? L : spread(L, 12, f.mt, f.mt + f.ph)).forEach(function (l) { svg.appendChild(s('text', {x: l.x, y: l.y + 4, class: 'cap'}, l.t)); });
  var xh = s('line', {class: 'xh', y1: f.mt, y2: f.mt + f.ph, visibility: 'hidden'}), dots = S.map(function (q) { return s('circle', {r: 4, class: 'dot ' + q.c, visibility: 'hidden'}); });
  svg.appendChild(xh); dots.forEach(function (c) { svg.appendChild(c); });
  function clear() { xh.setAttribute('visibility', 'hidden'); dots.forEach(function (c) { c.setAttribute('visibility', 'hidden'); }); }
  interact(svg, n, f.at, function (i) {
    var rows = [], ytop = f.mt + f.ph;
    S.forEach(function (q, k) {
      var v = q.v[i];
      if (v == null) { dots[k].setAttribute('visibility', 'hidden'); return; }
      dots[k].setAttribute('cx', f.X(i)); dots[k].setAttribute('cy', f.Y(v)); dots[k].setAttribute('visibility', 'visible');
      ytop = Math.min(ytop, f.Y(v));
      rows.push({k: q.c, v: vf(v), n: o.rowName ? o.rowName(q, i) : q.name, y: v});
    });
    if (!rows.length) { clear(); return null; }
    xh.setAttribute('x1', f.X(i)); xh.setAttribute('x2', f.X(i)); xh.setAttribute('visibility', 'visible');
    rows.sort(function (a, b) { return b.y - a.y; });
    if (o.tip) rows = o.tip(i);
    if (o.more) rows = rows.concat(o.more(i));
    return {title: o.tt ? o.tt(i) : String(o.x[i]), rows: rows, x: f.X(i), y: ytop};
  }, clear);
}

// ---- small multiples: one panel per name, one shared scale; pointing at a year reads it in every panel
function multiples(host, o) {
  var capt = h('div', 'smcap'), grid = h('div', 'sm'), n = o.x.length, mx = 0, parts = [];
  host.appendChild(capt); host.appendChild(grid);
  o.panels.forEach(function (q) { mx = Math.max(mx, max(q.v)); });
  var tk = ticks(mx, 2, !o.suf), ymax = tk[tk.length - 1], tf = tfmt(ymax, o.suf), ml = Math.ceil(max(tk.map(function (t) { return tw(tf(t), 10); }))) + 5;
  var H = o.h || 88, mt = 6, mb = 15, ph = H - mt - mb;
  function year(i) { capt.textContent = 'Beside each name: its figure for ' + o.x[i] + '. Point at a panel to read another year.'; parts.forEach(function (pt) { pt.val.textContent = o.vf(pt.q.v[i] || 0); }); }
  o.panels.forEach(function (q) {
    var cell = h('div', 'smc'), head = h('div', 'smh'), val = h('b');
    head.appendChild(h('span', null, q.name)); head.appendChild(val); cell.appendChild(head); grid.appendChild(cell);
    var W = Math.max(110, cell.clientWidth), pw = W - ml - 6, bw = pw / n, X = function (i) { return ml + bw * (i + 0.5); }, Y = function (v) { return mt + ph - ph * (v || 0) / ymax; };
    var svg = s('svg', {width: W, height: H, role: 'img', 'aria-label': q.name}), d = '', i;
    tk.forEach(function (t) {
      var y = Math.round(Y(t)) + 0.5;
      if (t) svg.appendChild(s('line', {x1: ml, x2: ml + pw, y1: y, y2: y, class: 'gl'}));
      svg.appendChild(s('text', {x: ml - 4, y: y + 3.5, class: 'ax x10', 'text-anchor': 'end'}, tf(t)));
    });
    for (i = 0; i < n; i++) d += (i ? 'L' : 'M') + X(i).toFixed(1) + ',' + Y(q.v[i]).toFixed(1);
    svg.appendChild(s('path', {d: d + 'V' + Y(0).toFixed(1) + 'H' + X(0).toFixed(1) + 'Z', class: 'ar ' + o.c}));
    svg.appendChild(s('path', {d: d, class: 'ln ' + o.c}));
    svg.appendChild(s('line', {x1: ml, x2: ml + pw, y1: Math.round(Y(0)) + 0.5, y2: Math.round(Y(0)) + 0.5, class: 'bl'}));
    svg.appendChild(s('text', {x: ml, y: H - 3, class: 'ax x10'}, o.x[0]));
    svg.appendChild(s('text', {x: ml + pw, y: H - 3, class: 'ax x10', 'text-anchor': 'end'}, o.x[n - 1]));
    var xh = s('line', {class: 'xh', y1: mt, y2: mt + ph, visibility: 'hidden'}), dot = s('circle', {r: 3.5, class: 'dot ' + o.c, visibility: 'hidden'});
    svg.appendChild(xh); svg.appendChild(dot); cell.appendChild(svg);
    parts.push({q: q, val: val, mark: function (i) { xh.setAttribute('x1', X(i)); xh.setAttribute('x2', X(i)); xh.setAttribute('visibility', 'visible'); dot.setAttribute('cx', X(i)); dot.setAttribute('cy', Y(q.v[i])); dot.setAttribute('visibility', 'visible'); },
      unmark: function () { xh.setAttribute('visibility', 'hidden'); dot.setAttribute('visibility', 'hidden'); }});
    interact(svg, n, function (px) { return px < ml - 6 || px > ml + pw + 6 ? -1 : Math.max(0, Math.min(n - 1, Math.floor((px - ml) / bw))); },
      function (i) { year(i); parts.forEach(function (pt) { pt.mark(i); }); return {title: q.name + ', ' + o.x[i], rows: o.tip(q, i), x: X(i), y: Y(q.v[i])}; },
      function () { year(n - 1); parts.forEach(function (pt) { pt.unmark(); }); });
  });
  year(n - 1);
}

// ---- heat map in fixed classes, so a color means the same count under every source
var BINS = [1, 5, 10, 25, 50, 100], BINNAMES = ['None', '1 to 4', '5 to 9', '10 to 24', '25 to 49', '50 to 99', '100 or more'];
function bin(v) { var b = 0, k; for (k = 0; k < BINS.length; k++) if (v >= BINS[k]) b = k + 1; return b; }
function heat(host, o) {
  var W = Math.max(240, host.clientWidth), above = W < 560, R = o.rows.length, n = o.cols.length;
  var lw = above ? 0 : Math.ceil(max(o.rows.map(function (t) { return tw(t, 12); }))) + 12, cw = (W - lw) / n, ch = 22, lh = above ? 17 : 0, rh = ch + lh + (above ? 5 : 0), H = R * rh + 20, r, c;
  var svg = s('svg', {width: W, height: H, role: 'img', tabindex: 0, 'aria-label': label + KEYS});
  for (r = 0; r < R; r++) {
    svg.appendChild(above ? s('text', {x: 0, y: r * rh + 12, class: 'ax'}, o.rows[r]) : s('text', {x: lw - 10, y: r * rh + 15, class: 'ax', 'text-anchor': 'end'}, o.rows[r]));
    for (c = 0; c < n; c++) svg.appendChild(s('rect', {x: lw + c * cw + 1, y: r * rh + lh + 1, width: Math.max(1, cw - 2), height: ch - 2, rx: 2, class: 'hc h' + bin(o.v[r][c])}));
  }
  var k = Math.max(1, Math.ceil((tw('2000') + 8) / cw));
  for (c = n - 1; c >= 0; c -= k) svg.appendChild(s('text', {x: lw + (c + 0.5) * cw, y: R * rh + 13, class: 'ax', 'text-anchor': 'middle'}, o.cols[c]));
  var sel = s('rect', {class: 'hsel', width: Math.max(1, cw - 2), height: ch - 2, rx: 2, visibility: 'hidden'});
  svg.appendChild(sel); host.appendChild(svg);
  interact(svg, R * n, function (px, py) {
    var c = Math.floor((px - lw) / cw), r = Math.floor(py / rh);
    return c < 0 || c >= n || r < 0 || r >= R ? -1 : r * n + c;
  }, function (i) {
    var r = Math.floor(i / n), c = i % n;
    sel.setAttribute('x', lw + c * cw + 1); sel.setAttribute('y', r * rh + lh + 1); sel.setAttribute('visibility', 'visible');
    return {title: o.rows[r] + ', ' + o.cols[c], rows: o.tip(r, c), x: lw + (c + 0.5) * cw, y: r * rh + lh};
  }, function () { sel.setAttribute('visibility', 'hidden'); }, {down: n});
}

// ---- horizontal bars as rows of text, bar and figure
function hbars(host, title, rows, o) {
  var box = h('div', 'hb'), mx = max(rows.map(function (r) { return r.v; }));
  if (title) host.appendChild(h('div', 'hbt', title));
  rows.forEach(function (r) {
    var row = h(r.go ? 'button' : 'div', 'hr' + (o && o.wide ? ' w' : '')), t = h('span', 'ht'), b = h('i', r.c), v = h('span', 'hv', fmt(r.v));
    if (r.go) { row.type = 'button'; row.addEventListener('click', r.go); }
    b.style.width = (mx ? 100 * r.v / mx : 0).toFixed(2) + '%';
    t.appendChild(b); row.appendChild(h('span', 'hn', r.name)); row.appendChild(t);
    if (r.extra) v.appendChild(h('small', null, ' ' + r.extra));
    row.appendChild(v);
    if (o && o.wide) row.appendChild(h('span', 'hg', r.g || ''));
    if (r.tip) interact(row, 1, function () { return 0; }, function () { return {title: r.name, rows: r.tip, x: row.clientWidth / 2, y: 0}; }, function () {}, {focus: true});
    box.appendChild(row);
  });
  host.appendChild(box);
}

// ---- the cards: each is drawn over the chart the page came with, at the exact width, and returns its table
var reg = {}, order = [];
function tab(head, rows) { return function () { return {head: head, rows: rows}; }; }
function fill(c) {
  var t = c.tab && c.tab(), tb = h('table'), th = h('thead'), tr = h('tr'), bd = h('tbody');
  c.box.textContent = '';
  if (!t) return;
  tb.setAttribute('aria-label', c.fig.querySelector('h3').textContent);
  t.head.forEach(function (x) { var e = h('th', null, x); e.scope = 'col'; tr.appendChild(e); });
  th.appendChild(tr); tb.appendChild(th);
  t.rows.forEach(function (r) {
    var tr = h('tr');
    r.forEach(function (v, i) { var e = h(i ? 'td' : 'th', null, i && typeof v === 'number' ? fmt(v) : v == null ? '' : String(v)); if (!i) e.scope = 'row'; tr.appendChild(e); });
    bd.appendChild(tr);
  });
  tb.appendChild(bd); c.box.appendChild(tb);
}
function draw(c) {
  var old = c.fig.querySelector('.fn.dyn');
  release();
  if (old) old.parentNode.removeChild(old);
  c.plot.textContent = ''; c.plot.className = 'plot';
  if (c.lg) c.lg.textContent = '';
  label = c.fig.querySelector('h3').textContent; grow = c.grow || 0;
  c.tab = c.fn(c.plot, c.lg, c.fig) || null;
  grow = 0;
  if (c.box && !c.box.hidden) fill(c);
}
function chart(id, fn) {
  var fig = document.getElementById(id);
  if (!fig) return;
  var c = {fig: fig, plot: fig.querySelector('.plot'), lg: fig.querySelector('.legend'), box: fig.querySelector('.tw'), btn: fig.querySelector('.tvb'), fn: fn, tab: null};
  reg[id] = c; order.push(c);
  if (c.btn) c.btn.addEventListener('click', function () {
    var open = c.box.hidden;
    c.box.hidden = !open; c.btn.setAttribute('aria-expanded', String(open)); c.btn.textContent = open ? 'Hide table' : 'Show table';
    if (open) fill(c);
  });
  draw(c);
}
function balance() {
  order.forEach(function (c) { if (c.grow) { c.grow = 0; draw(c); } });
  order.forEach(function (c) {
    var foot = c.fig.querySelector('.foot'), prev = foot && foot.previousElementSibling, slack;
    if (!prev || c.fig.className.indexOf('full') >= 0) return;
    slack = Math.floor(foot.getBoundingClientRect().top - prev.getBoundingClientRect().bottom);
    if (slack > 12) { c.grow = Math.min(slack, 150); draw(c); }
  });
}
function redraw(ids) { ids.forEach(function (id) { if (reg[id]) draw(reg[id]); }); balance(); }
function segment(id, fn) {
  var box = document.getElementById(id);
  if (!box) return;
  box.addEventListener('click', function (e) {
    var b = e.target.closest('button'), all = box.querySelectorAll('button'), i;
    if (!b) return;
    for (i = 0; i < all.length; i++) all[i].setAttribute('aria-pressed', String(all[i] === b));
    fn(b.getAttribute('data-v'));
  });
}

// ================= Bitcoin Core, from its Git history
var HY = D.hist.y, LAST = HY.length - 1;
chart('c-commits', function (p) {
  cols(p, {x: HY, series: [{name: 'commits', c: 's1', v: D.hist.commits}], unit: 'Commits', cap: true});
  return tab(['Year', 'Commits', 'Merge commits (not counted as commits)'], HY.map(function (y, i) { return [y, D.hist.commits[i], D.hist.merges[i]]; }));
});
chart('c-people', function (p, lg) {
  var back = HY.map(function (_, i) { return D.hist.people[i] - D.hist.first[i]; });
  var S = [{name: 'Returning', c: 's1', v: back}, {name: 'First-time', c: 's2', v: D.hist.first}];
  legend(lg, S);
  cols(p, {x: HY, series: S, unit: 'People', total: 'contributors'});
  return tab(['Year', 'Contributors', 'First-time', 'Returning'], HY.map(function (y, i) { return [y, D.hist.people[i], D.hist.first[i], back[i]]; }));
});
chart('c-conc', function (p, lg) {
  var C = D.conc, S = [{name: 'The 10 most active', c: 'o1', v: C.t10.map(x100)}, {name: 'The 5 most active', c: 'o2', v: C.t5.map(x100)}, {name: 'The most active', c: 'o3', v: C.t1.map(x100)}];
  legend(lg, S, true);
  lines(p, {x: HY, series: S, unit: "Share of the year's commits", suf: '%', max: 100, vf: p0,
    more: function (i) { return [{v: fmt(C.people[i]), n: 'contributors in the year'}, {v: fmt(C.half[i]), n: 'of them wrote half of the commits'}]; }});
  return tab(['Year', 'Contributors', 'Most active', '5 most active', '10 most active', '25 most active', 'Contributors who wrote half', 'Contributors with one commit'],
    HY.map(function (y, i) { return [y, C.people[i], p1(x100(C.t1[i])), p1(x100(C.t5[i])), p1(x100(C.t10[i])), p1(x100(C.t25[i])), C.half[i], C.one[i]]; }));
});

var CO = D.cohorts.filter(function (c) { return c[1].length > 1 && c[1][0] >= 20; }), pick = {}, PICKS = 4;
(function () {
  var box = document.getElementById('coh-chips'), want = [2011, 2014, 2018, 2022].filter(function (y) { return CO.some(function (c) { return c[0] === y; }); });
  if (!box) return;
  if (!want.length) want = CO.slice(-PICKS).map(function (c) { return c[0]; });
  want.forEach(function (y, k) { pick[y] = k; });
  function paint() {
    var full = Object.keys(pick).length >= PICKS;
    CO.forEach(function (c) { var k = pick[c[0]], on = k != null; c.b.className = 'chip' + (on ? ' on s' + (k + 1) : ''); c.b.setAttribute('aria-pressed', String(on)); c.b.disabled = !on && full; });
  }
  CO.forEach(function (c) {
    var b = h('button', 'chip');
    b.type = 'button'; b.appendChild(h('i')); b.appendChild(document.createTextNode(c[0]));
    b.addEventListener('click', function () {
      var used = Object.keys(pick).map(function (y) { return pick[y]; }), k = 0;
      if (pick[c[0]] != null) delete pick[c[0]];
      else { while (used.indexOf(k) >= 0) k++; if (k >= PICKS) return; pick[c[0]] = k; }
      paint(); redraw(['c-cohorts']);
    });
    c.b = b; box.appendChild(b);
  });
  paint();
})();
chart('c-cohorts', function (p) {
  var on = CO.filter(function (c) { return pick[c[0]] != null; }), N = max(CO.map(function (c) { return c[1].length - 1; })), x = [], i;
  for (i = 1; i <= N; i++) x.push(i);
  if (!on.length) empty(p, 'Pick a first-year group above.');
  else lines(p, {x: x, unit: 'Share of the group with a commit that year', suf: '%', xTitle: 'Years after the first commit', vf: p0, h: 250,
    series: on.map(function (c) { return {name: String(c[0]), c: 's' + (pick[c[0]] + 1), co: c[1], v: x.map(function (k) { return k < c[1].length ? 100 * c[1][k] / c[1][0] : null; })}; }),
    endText: function (q) { return q.name; },
    tt: function (i) { return x[i] + (x[i] === 1 ? ' year' : ' years') + ' after the first commit'; },
    rowName: function (q, i) { return 'of the ' + q.name + ' group: ' + fmt(q.co[x[i]]) + ' of ' + fmt(q.co[0]) + ' people'; }});
  return tab(['First year', 'People'].concat(x.map(function (k) { return k + (k === 1 ? ' year later' : ' years later'); })),
    D.cohorts.map(function (c) { return [c[0], c[1][0]].concat(x.map(function (k) { return k < c[1].length ? p0(100 * c[1][k] / c[1][0]) + ' (' + fmt(c[1][k]) + ')' : ''; })); }));
});
chart('c-areas', function (p) {
  var A = D.areas, tot = HY.map(function (_, i) { return A.commits.reduce(function (a, r) { return a + r[i]; }, 0); });
  var P = A.names.map(function (nm, k) { return {name: nm, n: A.commits[k], v: A.commits[k].map(function (v, i) { return tot[i] ? 100 * v / tot[i] : 0; })}; });
  var byName = P.slice();
  P.sort(function (a, b) { return b.v[LAST] - a.v[LAST] || (a.name < b.name ? -1 : 1); });
  multiples(p, {x: HY, panels: P, c: 's1', suf: '%', vf: p1, tip: function (q, i) { return [{k: 's1', v: p1(q.v[i]), n: "of the year's commits"}, {v: fmt(q.n[i]), n: 'commits'}]; }});
  return tab(['Year'].concat(A.names), HY.map(function (y, i) { return [y].concat(byName.map(function (q) { return p1(q.v[i]) + ' (' + fmt(q.n[i]) + ')'; })); }));
});
chart('c-rel', function (p) {
  var R = D.rel, x = R.tag.map(function (t) { return t.replace(/^v/, '').replace(/\.0$/, ''); });
  var tt = function (i) { return R.tag[i] + ', ' + day(R.date[i]); };
  var tp = function (i) { return [{k: 's1', v: fmt(R.commits[i]), n: 'commits'}, {k: 's1', v: fmt(R.people[i]), n: 'contributors'}].concat(R.days[i] == null ? [] : [{v: fmt(R.days[i]), n: 'days after the release before it'}]); };
  var ml = gutter([[max(R.commits), 3], [max(R.people), 3]]);
  cols(panel(p, 'Commits'), {x: x, series: [{name: 'commits', c: 's1', v: R.commits}], h: 170, nt: 3, ml: ml, tt: tt, tip: tp, cap: true});
  cols(panel(p, 'Contributors'), {x: x, series: [{name: 'contributors', c: 's1', v: R.people}], h: 170, nt: 3, ml: ml, tt: tt, tip: tp, cap: true});
  return tab(['Release', 'Date', 'Days since the release before', 'Commits', 'Contributors'], R.tag.map(function (t, i) { return [t, R.date[i], R.days[i], R.commits[i], R.people[i]]; }));
});

// ================= pull requests and review, for the chosen repository
var RP = D.deep[0], GH = ['g-opened', 'g-backlog', 'g-merged', 'g-days', 'g-disc', 'g-people', 'g-yes', 'g-no'];
function G() { return D.gh[RP]; }
function totals() {
  var e = document.getElementById('gh-tot'), t = G().t;
  if (e) e.textContent = RP + ': ' + fmt(t.prs) + ' pull requests opened since ' + G().y[0] + ', ' + fmt(t.merged_prs) + ' merged and ' + fmt(t.open_prs) + ' open at the cut-off; ' +
    (t.issues ? fmt(t.issues) + ' issues, ' + fmt(t.open_issues) + ' open.' : 'no issues recorded.');
}
function verdicts(kinds, unit) {
  return function (p, lg) {
    var g = G(), S = kinds.map(function (k, i) { return {name: k, c: 's' + (i + 1), v: g.v[k].n, p: g.v[k].p}; });
    legend(lg, S);
    if (!max(S.map(function (q) { return max(q.v); }))) empty(p, 'None found for this repository.');
    else cols(p, {x: g.y, series: S, unit: unit, total: 'in all'});
    return tab(['Year'].concat(kinds).concat(kinds.map(function (k) { return k + ': accounts'; })), g.y.map(function (y, i) { return [y].concat(S.map(function (q) { return q.v[i]; })).concat(S.map(function (q) { return q.p[i]; })); }));
  };
}
chart('g-opened', function (p, lg) {
  var g = G(), o = g.o, S = [{name: 'Merged', c: 's1', v: o.merged}, {name: 'Closed without merging', c: 'so', v: o.closed}, {name: 'Still open', c: 's2', v: o.open}];
  legend(lg, S);
  cols(p, {x: g.y, series: S, unit: 'Pull requests', total: 'opened'});
  return tab(['Year opened', 'Opened', 'Merged', 'Closed without merging', 'Still open', 'Accounts that opened them'], g.y.map(function (y, i) { return [y, o.opened[i], o.merged[i], o.closed[i], o.open[i], o.authors[i]]; }));
});
chart('g-backlog', function (p, lg, fig) {
  var b = G().b, S = [{name: 'Open pull requests', c: 's1', v: b.prs}], xt = [];
  if (max(b.issues)) S.push({name: 'Open issues', c: 's2', v: b.issues}); else note(fig, 'No issues are recorded for this repository.');
  legend(lg, S, true);
  b.m.forEach(function (m, i) { if (m.slice(5) === '01') xt.push([i, m.slice(0, 4)]); });
  lines(p, {x: b.m, xt: xt, series: S, unit: 'Open at the end of the month', tt: function (i) { return month(b.m[i]); }});
  return tab(['Month', 'Open pull requests', 'Open issues'], b.m.map(function (m, i) { return [m, b.prs[i], b.issues[i]]; }));
});
chart('g-merged', function (p) {
  var g = G(), m = g.m;
  cols(p, {x: g.y, series: [{name: 'merged', c: 's1', v: m.merged}], unit: 'Pull requests', cap: true});
  return tab(['Year merged', 'Merged', 'Accounts with a merged pull request', 'Lines added', 'Lines deleted'], g.y.map(function (y, i) { return [y, m.merged[i], m.authors[i], m.add[i], m.del[i]]; }));
});
chart('g-days', function (p) {
  var g = G(), o = g.o;
  var tp = function (i) { return [{k: 's1', v: f1(o.med[i]), n: 'days, median'}, {k: 's2', v: f1(o.p90[i]), n: 'days, 90th percentile'}, {v: fmt(o.merged[i]), n: 'merged of ' + fmt(o.opened[i]) + ' opened'}]; };
  var tt = function (i) { return 'Opened in ' + g.y[i]; };
  var ml = gutter([[max(o.med), 3, false], [max(o.p90), 3, false]]), mr = 14 + Math.ceil(Math.max(tw(f1(lastOf(o.med)), 11, 600), tw(f1(lastOf(o.p90)), 11, 600)));
  lines(panel(p, 'Median, days'), {x: g.y, series: [{name: 'median', c: 's1', v: o.med}], h: 128, nt: 3, whole: false, ml: ml, mrMin: mr, vf: f1, tip: tp, tt: tt});
  lines(panel(p, '90th percentile, days'), {x: g.y, series: [{name: '90th percentile', c: 's2', v: o.p90}], h: 128, nt: 3, whole: false, ml: ml, mrMin: mr, vf: f1, tip: tp, tt: tt});
  return tab(['Year opened', 'Merged', 'Median days to merge', '90th percentile'], g.y.map(function (y, i) { return [y, o.merged[i], f1(o.med[i]), f1(o.p90[i])]; }));
});
chart('g-disc', function (p, lg) {
  var g = G(), d = g.d, S = [{name: 'Comments', c: 's1', v: d.comments}, {name: 'Inline review comments', c: 's2', v: d.inline}, {name: 'Reviews', c: 's3', v: d.reviews}];
  legend(lg, S, true);
  lines(p, {x: g.y, series: S, unit: 'Written in the year', more: function (i) { return [{v: fmt(d.commenters[i]), n: 'accounts that commented'}, {v: fmt(d.submitters[i]), n: 'accounts that submitted a review'}, {v: fmt(d.auto[i]), n: 'comments by automated accounts, counted apart'}]; }});
  return tab(['Year', 'Comments', 'Accounts that commented', 'Inline review comments', 'Reviews', 'Accounts that submitted a review', 'Comments by automated accounts (counted apart)'],
    g.y.map(function (y, i) { return [y, d.comments[i], d.commenters[i], d.inline[i], d.reviews[i], d.submitters[i], d.auto[i]]; }));
});
chart('g-people', function (p, lg) {
  var g = G(), S = [{name: 'Reviewers', c: 's1', v: g.r.reviewers}, {name: 'Authors of merged pull requests', c: 's2', v: g.m.authors}];
  legend(lg, S, true);
  lines(p, {x: g.y, series: S, unit: 'Accounts', more: function (i) { return [{v: fmt(g.r.prs[i]), n: 'pull requests reviewed'}, {v: fmt(g.m.merged[i]), n: 'pull requests merged'}]; }});
  return tab(['Year', 'Reviewers', 'Pull requests reviewed', 'Reviews, inline comments and verdicts', 'Authors of merged pull requests', 'Pull requests merged'],
    g.y.map(function (y, i) { return [y, g.r.reviewers[i], g.r.prs[i], g.r.events[i], g.m.authors[i], g.m.merged[i]]; }));
});
chart('g-yes', verdicts(D.kinds.yes, 'Verdicts written'));
chart('g-no', verdicts(D.kinds.no, 'Verdicts written'));
totals();
segment('gh-repo', function (v) { RP = v; totals(); redraw(GH); });

// ================= BIPs
chart('b-year', function (p, lg) {
  var B = D.bips, S = B.layers.map(function (nm, k) { return {name: nm, c: 's' + (k + 1), v: B.n[k]}; });
  legend(lg, S);
  cols(p, {x: B.y, series: S, unit: 'BIPs', total: 'BIPs'});
  return tab(['Year'].concat(B.layers), B.y.map(function (y, i) { return [y].concat(B.n.map(function (r) { return r[i]; })); }));
});
chart('b-status', function (p) {
  var B = D.bips, rowsOf = function (a) { return a.map(function (e) { return {name: e[0], v: e[1], c: 's1', extra: '(' + p0(100 * e[1] / B.total) + ')'}; }); };
  hbars(p, 'By status', rowsOf(B.status)); hbars(p, 'By layer', rowsOf(B.layer)); hbars(p, 'By type', rowsOf(B.type));
  return tab(['', 'BIPs', 'Share'], [['By status', '', '']].concat(B.status.map(function (e) { return [e[0], e[1], p1(100 * e[1] / B.total)]; }), [['By layer', '', '']], B.layer.map(function (e) { return [e[0], e[1], p1(100 * e[1] / B.total)]; }),
    [['By type', '', '']], B.type.map(function (e) { return [e[0], e[1], p1(100 * e[1] / B.total)]; })));
});

// ================= every repository
var E = D.eco, EY = E.y, EL = EY.length - 1, GC = {}, REST = E.groups.filter(function (g) { return E.top.indexOf(g) < 0; });
E.top.forEach(function (g, k) { GC[g] = 's' + (k + 1); });
var REPOS = E.repos.map(function (r) { return {repo: r[0], group: r[1], fork: r[2], lang: r[3], arch: r[4], stars: r[5], commits: r[6], people: r[7], first: r[8], last: r[9], cly: r[10], ply: r[11]}; });
var BYNAME = {};
REPOS.forEach(function (r) { BYNAME[r.repo] = r; });
function glegend(lg, present) {
  var S = E.top.filter(function (g) { return !present || present[g]; }).map(function (g) { return {name: g, c: GC[g]}; });
  if (!present || REST.some(function (g) { return present[g]; })) S.push({name: 'Other groups (' + REST.length + ')', c: 'so'});
  legend(lg, S);
}
chart('e-commits', function (p, lg) {
  var S = E.top.map(function (g) { return {name: g, c: GC[g], v: E.gy[g].c}; });
  if (REST.length) S.push({name: 'Other groups (' + REST.length + ')', c: 'so', v: EY.map(function (_, i) { return REST.reduce(function (a, g) { return a + E.gy[g].c[i]; }, 0); })});
  legend(lg, S);
  cols(p, {x: EY, series: S, unit: 'Commits', h: 320, total: 'all repositories'});
  return tab(['Year', 'All repositories'].concat(E.groups), EY.map(function (y, i) { return [y, E.all.c[i]].concat(E.groups.map(function (g) { return E.gy[g].c[i]; })); }));
});
chart('e-people', function (p) {
  lines(panel(p, 'All repositories, each person counted once'), {x: EY, series: [{name: 'contributors', c: 's1', v: E.all.p}], h: 210, area: true,
    more: function (i) { return [{v: fmt(E.all.c[i]), n: 'commits'}, {v: fmt(E.all.r[i]), n: 'repositories with a commit'}]; }});
  var P = E.groups.map(function (g) { return {name: g, v: E.gy[g].p, n: E.gy[g].c, r: E.gy[g].r}; });
  P.sort(function (a, b) { return b.v[EL] - a.v[EL] || (a.name < b.name ? -1 : 1); });
  multiples(panel(p, 'By group. A person active in several groups is counted in each.'), {x: EY, panels: P, c: 's1', vf: fmt,
    tip: function (q, i) { return [{k: 's1', v: fmt(q.v[i]), n: 'contributors'}, {v: fmt(q.n[i]), n: 'commits'}, {v: fmt(q.r[i]), n: 'repositories with a commit'}]; }});
  return tab(['Year', 'All repositories (each person once)'].concat(E.groups), EY.map(function (y, i) { return [y, E.all.p[i]].concat(E.groups.map(function (g) { return E.gy[g].p[i]; })); }));
});

var RX = BYNAME[D.deep[0]] ? D.deep[0] : REPOS[0].repo, rxSel = document.getElementById('rx-sel'), rxQ = document.getElementById('rx-q'), rxMsg = document.getElementById('rx-msg');
function series(repo) {
  var t = E.ry[repo], c = EY.map(function () { return 0; }), p = c.slice(), i;
  if (t) for (i = 0; i < t[1].length; i++) { c[t[0] - EY[0] + i] = t[1][i]; p[t[0] - EY[0] + i] = t[2][i]; }
  return {c: c, p: p, any: !!t};
}
chart('e-repo', function (p, lg, fig) {
  var r = BYNAME[RX], q = series(RX), facts = fig.querySelector('.facts');
  function fact(k, v) { var d = h('div'); d.appendChild(h('dt', null, k)); d.appendChild(h('dd', null, v)); facts.appendChild(d); }
  facts.textContent = '';
  fact('Group', r.group);
  fact('First commit', r.first ? day(r.first) : 'None of its own');
  fact('Latest commit', r.last ? day(r.last) : 'None of its own');
  fact('Stars on GitHub', fmt(r.stars));
  fact('Commits, all time', r.commits == null ? '0' : fmt(r.commits));
  fact('Contributors, all time', r.people == null ? '0' : fmt(r.people));
  fact('Commits in ' + D.year, r.cly == null ? '0' : fmt(r.cly));
  fact('Contributors in ' + D.year, r.ply == null ? '0' : fmt(r.ply));
  if (r.fork) note(fig, 'Began as a copy of ' + r.fork + '. Only the commits its origin does not have are counted here.' + (r.arch ? ' Archived on GitHub.' : ''));
  else if (r.arch) note(fig, 'Archived on GitHub.');
  if (!q.any) { empty(p, 'No commits of its own: its history is counted in another repository.'); return null; }
  p.className = 'plot two';
  cols(panel(p, 'Commits per year'), {x: EY, series: [{name: 'commits', c: 's1', v: q.c}], h: 200, cap: true, label: 'Commits per year, ' + RX});
  cols(panel(p, 'Contributors per year'), {x: EY, series: [{name: 'contributors', c: 's1', v: q.p}], h: 200, cap: true, label: 'Contributors per year, ' + RX});
  return tab(['Year', 'Commits', 'Contributors'], EY.map(function (y, i) { return [y, q.c[i], q.p[i]]; }));
});
function openRepo(name, scroll) {
  if (!BYNAME[name]) return;
  RX = name; rxSel.value = name; rxMsg.textContent = '';
  redraw(['e-repo']);
  if (scroll) reg['e-repo'].fig.scrollIntoView({block: 'start'});
}
(function () {
  var list = document.getElementById('rx-list');
  E.groups.forEach(function (g) {
    var og = h('optgroup');
    og.label = g;
    REPOS.filter(function (r) { return r.group === g; }).map(function (r) { return r.repo; }).sort(function (a, b) { return a.toLowerCase() < b.toLowerCase() ? -1 : 1; })
      .forEach(function (nm) { var o = h('option', null, nm); o.value = nm; og.appendChild(o); });
    rxSel.appendChild(og);
  });
  REPOS.forEach(function (r) { var o = h('option'); o.value = r.repo; list.appendChild(o); });
  rxSel.value = RX;
  rxSel.addEventListener('change', function () { rxQ.value = ''; openRepo(rxSel.value); });
  function find(done) {
    var q = rxQ.value.trim().toLowerCase(), hit;
    if (!q) { rxMsg.textContent = ''; return; }
    if (BYNAME[rxQ.value.trim()]) { openRepo(rxQ.value.trim()); return; }
    hit = REPOS.filter(function (r) { return r.repo.toLowerCase().indexOf(q) >= 0; });
    hit.sort(function (a, b) { return (b.commits || 0) - (a.commits || 0) || (a.repo < b.repo ? -1 : 1); });
    if (hit.length === 1 || (done && hit.length)) { openRepo(hit[0].repo); if (done) rxQ.value = hit[0].repo; if (hit.length > 1) rxMsg.textContent = hit.length + ' repositories match; showing the one with the most commits.'; }
    else rxMsg.textContent = hit.length ? hit.length + ' repositories match.' : 'No repository matches.';
  }
  rxQ.addEventListener('input', function () { find(false); });
  rxQ.addEventListener('change', function () { find(true); });
})();

(function () {
  var box = document.getElementById('rt'), key = 'commits', dir = -1;
  var C = [['repo', 'Repository', 1], ['group', 'Group', 1], ['first', 'First commit', 1], ['commits', 'Commits', 0], ['people', 'Contributors', 0], ['cly', 'Commits in ' + D.year, 0], ['ply', 'Contributors in ' + D.year, 0], ['stars', 'Stars', 0]];
  if (!box) return;
  function paint() {
    var tb = h('table'), th = h('thead'), tr = h('tr'), bd = h('tbody'), R = REPOS.slice();
    R.sort(function (a, b) {
      var x = a[key], y = b[key];
      if (x == null || x === '') return y == null || y === '' ? (a.repo < b.repo ? -1 : 1) : 1;
      if (y == null || y === '') return -1;
      if (typeof x === 'string') { x = x.toLowerCase(); y = y.toLowerCase(); }
      return x < y ? -dir : x > y ? dir : a.repo.toLowerCase() < b.repo.toLowerCase() ? -1 : 1;
    });
    tb.setAttribute('aria-label', 'All repositories');
    C.forEach(function (c) {
      var e = h('th'), b = h('button', null, c[1]);
      e.scope = 'col'; b.type = 'button';
      if (c[0] === key) e.setAttribute('aria-sort', dir > 0 ? 'ascending' : 'descending');
      b.addEventListener('click', function () { if (key === c[0]) dir = -dir; else { key = c[0]; dir = c[2] ? 1 : -1; } paint(); });
      e.appendChild(b); tr.appendChild(e);
    });
    th.appendChild(tr); tb.appendChild(th);
    R.forEach(function (r) {
      var tr = h('tr'), td = h('th'), b = h('button', null, r.repo);
      td.scope = 'row'; b.type = 'button'; b.addEventListener('click', function () { openRepo(r.repo, true); });
      td.appendChild(b); tr.appendChild(td);
      tr.appendChild(h('td', null, r.group)); tr.appendChild(h('td', null, r.first || ''));
      ['commits', 'people', 'cly', 'ply', 'stars'].forEach(function (k) { tr.appendChild(h('td', null, r[k] == null ? '' : fmt(r[k]))); });
      bd.appendChild(tr);
    });
    tb.appendChild(bd); box.textContent = ''; box.appendChild(tb);
  }
  paint();
})();
chart('e-top', function (p, lg) {
  var R = REPOS.filter(function (r) { return r.ply > 0; }), present = {};
  R.sort(function (a, b) { return b.ply - a.ply || b.cly - a.cly || (a.repo < b.repo ? -1 : 1); });
  R = R.slice(0, 25);
  R.forEach(function (r) { present[r.group] = 1; });
  glegend(lg, present);
  hbars(p, '', R.map(function (r) { return {name: r.repo, v: r.ply, c: GC[r.group] || 'so', g: r.group, go: function () { openRepo(r.repo, true); },
    tip: [{k: GC[r.group] || 'so', v: fmt(r.ply), n: 'contributors in ' + D.year}, {v: fmt(r.cly), n: 'commits in ' + D.year}, {v: fmt(r.people), n: 'contributors, all time'}, {v: '', n: r.group}]}; }), {wide: true});
  return tab(['Repository', 'Group', 'Contributors in ' + D.year, 'Commits in ' + D.year], R.map(function (r) { return [r.repo, r.group, r.ply, r.cly]; }));
});

// ================= where developers talk
chart('t-list', function (p) {
  var M = D.ml, tp = function (i) { return [{k: 's1', v: fmt(M.messages[i]), n: 'messages'}, {k: 's2', v: fmt(M.senders[i]), n: 'senders'}, {v: fmt(M.threads[i]), n: 'threads started'}]; };
  var ml = gutter([[max(M.messages), 3], [max(M.senders), 3]]);
  cols(panel(p, 'Messages'), {x: M.y, series: [{name: 'messages', c: 's1', v: M.messages}], h: 128, nt: 3, ml: ml, tip: tp, cap: true});
  cols(panel(p, 'Senders'), {x: M.y, series: [{name: 'senders', c: 's2', v: M.senders}], h: 128, nt: 3, ml: ml, tip: tp, cap: true});
  return tab(['Year', 'Messages', 'Senders', 'Threads started'], M.y.map(function (y, i) { return [y, M.messages[i], M.senders[i], M.threads[i]]; }));
});
chart('t-forum', function (p) {
  var F = D.forum, xt = [], tt = function (i) { return month(F.m[i]); };
  var tp = function (i) { return [{k: 's1', v: fmt(F.posts[i]), n: 'posts'}, {k: 's2', v: fmt(F.posters[i]), n: 'posters'}, {v: fmt(F.topics[i]), n: 'topics started'}]; };
  F.m.forEach(function (m, i) { if (m.slice(5) === '01') xt.push([i, m.slice(0, 4)]); });
  var ml = gutter([[max(F.posts), 3], [max(F.posters), 3]]);
  cols(panel(p, 'Posts'), {x: F.m, xt: xt, series: [{name: 'posts', c: 's1', v: F.posts}], h: 128, nt: 3, ml: ml, tip: tp, tt: tt, cap: true});
  cols(panel(p, 'Posters'), {x: F.m, xt: xt, series: [{name: 'posters', c: 's2', v: F.posters}], h: 128, nt: 3, ml: ml, tip: tp, tt: tt, cap: true});
  return tab(['Month', 'Posts', 'Posters', 'Topics started'], F.m.map(function (m, i) { return [m, F.posts[i], F.posters[i], F.topics[i]]; }));
});
var SRC = 'mailing_list', SRCNAME = {mailing_list: 'new threads on the mailing list', delving: 'new topics on the forum', github: 'new pull requests and issues on GitHub'};
var SRCUNIT = {mailing_list: 'New threads on the mailing list in the year:', delving: 'New topics on the forum in the year:', github: 'New pull requests and issues on GitHub in the year:', all: 'New threads, topics and titles in the year:'};
chart('t-subjects', function (p, lg) {
  var U = D.subjects, keys = SRC === 'all' ? Object.keys(U.src) : [SRC];
  var v = U.names.map(function (_, r) { return U.y.map(function (_, c) { return keys.reduce(function (a, k) { return a + U.src[k][r][c]; }, 0); }); });
  lg.appendChild(h('span', null, SRCUNIT[SRC]));
  BINNAMES.forEach(function (nm, k) { var sp = h('span', 'h' + k); sp.appendChild(h('i')); sp.appendChild(document.createTextNode(nm)); lg.appendChild(sp); });
  heat(p, {rows: U.names, cols: U.y, v: v, tip: function (r, c) {
    var rows = keys.map(function (k) { return {v: fmt(U.src[k][r][c]), n: SRCNAME[k]}; });
    if (keys.length > 1) rows.push({v: fmt(v[r][c]), n: 'in all'});
    return rows;
  }});
  return tab(['Subject'].concat(U.y), U.names.map(function (nm, r) { return [nm].concat(v[r]); }));
});
segment('subj-src', function (v) { SRC = v; redraw(['t-subjects']); });

// ---- the script draws each chart at the width it has, so a change of width draws them again
var lastW = document.documentElement.clientWidth, timer = 0;
window.addEventListener('resize', function () {
  clearTimeout(timer);
  timer = setTimeout(function () { var w = document.documentElement.clientWidth; if (w !== lastW) { lastW = w; order.forEach(function (c) { c.grow = 0; draw(c); }); balance(); } }, 120);
});
balance();
})();
"""


def esc(v):
    return html.escape(str(v), quote=True)


def fmt(n):
    return f"{n:,}"


def long_date(iso):
    y, m, d = iso.split("-")
    return f"{MONTHS[int(m) - 1]} {int(d)}, {y}"


def spark(values, w=120, h=26):
    """a small trend line for a headline figure; the last year is marked"""
    vals = [v or 0 for v in values]
    top = max(vals) or 1
    pts = [(3 + (w - 7) * i / max(1, len(vals) - 1), h - 4 - (h - 8) * v / top) for i, v in enumerate(vals)]
    line = " ".join(f"{x:.1f},{y:.1f}" for x, y in pts)
    return (f'<svg class="sp" width="{w}" height="{h}" viewBox="0 0 {w} {h}" aria-hidden="true"><polyline points="{line}"/>'
            f'<circle cx="{pts[-1][0]:.1f}" cy="{pts[-1][1]:.1f}" r="3"/></svg>')


def titles(m):
    """{card id: title}, shared by the cards and by the charts drawn into them"""
    return {
        "c-commits": "Commits per year", "c-people": "Contributors per year: first-time and returning",
        "c-conc": "Share of commits by the most active contributors", "c-cohorts": "How long new contributors stay",
        "c-areas": "Where the work goes", "c-rel": "Major releases",
        "g-opened": "Pull requests by year opened", "g-backlog": "Open pull requests and issues at each month end",
        "g-merged": "Pull requests merged per year", "g-days": "Days from opening to merge",
        "g-disc": "Comments, inline review comments and reviews per year",
        "g-people": "Reviewers and authors of merged pull requests per year",
        "g-yes": "Written approvals by kind", "g-no": "Written objections by kind",
        "b-year": "BIPs per year by layer", "b-status": "BIPs by status, layer and type",
        "e-commits": "Commits per year by group", "e-people": "Contributors per year", "e-repo": "Repository explorer",
        "e-table": "All repositories", "e-top": f"The 25 repositories with the most contributors in {m['year']}",
        "t-list": "Mailing list: messages and senders per year", "t-forum": "Delving Bitcoin forum: posts and posters per month",
        "t-subjects": "Subjects by year",
    }


def page(m, man):
    hy, cut = m["head_year"], m["year"]
    core, allr = man["bitcoin_core"], man["all_repositories"]
    hist, eco, gh = m["hist"], m["eco"], m["gh"][CORE]
    i_core, i_eco, i_gh = hist["y"].index(hy), eco["y"].index(hy), gh["y"].index(hy)
    talk = [(gh["d"]["comments"][i] or 0) + (gh["d"]["inline"][i] or 0) + (gh["d"]["reviews"][i] or 0) for i in range(len(gh["y"]))]
    tiles = [
        ("Bitcoin Core commits", hist["commits"][i_core], f"{fmt(core['commits'])} all time", hist["commits"], ""),
        ("Bitcoin Core contributors", hist["people"][i_core], f"{fmt(core['contributors'])} all time", hist["people"], ""),
        ("Commits, all repositories", eco["all"]["c"][i_eco], f"{fmt(allr['commits'])} all time", eco["all"]["c"], ""),
        ("Contributors, all repositories", eco["all"]["p"][i_eco], f"{fmt(allr['contributors'])} all time", eco["all"]["p"], ""),
        ("Pull requests opened, Bitcoin Core", gh["o"]["opened"][i_gh], f"{fmt(gh['t']['prs'])} all time", gh["o"]["opened"], " w"),
        ("Pull requests merged, Bitcoin Core", gh["m"]["merged"][i_gh], f"{fmt(gh['t']['merged_prs'])} all time", gh["m"]["merged"], " w"),
        ("Comments and reviews, Bitcoin Core", talk[i_gh], f"{fmt(sum(talk))} all time", talk, " w"),
    ]
    tile_html = "".join(
        f'<div class="tile{cls}"><div class="lbl">{esc(lbl)}</div><div class="val">{fmt(val)}<small>in {hy}</small></div>'
        f'<div class="sub">{esc(sub)}</div>{spark(series)}</div>' for lbl, val, sub, series, cls in tiles)

    late = sorted(m["late"], reverse=True)
    late_text = ", and ".join(f"{fmt(n)} of the {fmt(c)} commits dated {y} ({round(100 * n / c)}%) entered the branch after December 31, {y}"
                              for y, c, n in late)
    floor = (f"{cut} is a floor: commits written in {cut} and merged later will be added." if not m["partial"]
             else f"{cut} is incomplete: the data stops on {long_date(m['through'])}.")
    n_groups, n_rest = len(eco["groups"]), len(eco["groups"]) - len(eco["top"])
    first_ml = man["mailing_list"]["first"]
    small = [c[0] for c in m["cohorts"] if c[1][0] < 20]
    left_out = (f" Groups of fewer than 20 people ({', '.join(str(y) for y in small)}) are left out." if small else "")
    t = gh["t"]
    gh_total = (f"{CORE}: {fmt(t['prs'])} pull requests opened since {gh['y'][0]}, {fmt(t['merged_prs'])} merged and {fmt(t['open_prs'])} "
                "open at the cut-off; " + (f"{fmt(t['issues'])} issues, {fmt(t['open_issues'])} open." if t["issues"] else "no issues recorded."))

    T = titles(m)
    art = drawn(m, T)

    def card(cid, sub, files, full=False, note="", before="", pick="", plot="plot"):
        """one chart in its frame: title, what it shows, the chart as drawn at build time, its source; `pick` is said only where a script runs"""
        leg, svg, dyn = art.get(cid, ("", "", ""))
        src = ", ".join(f'<a href="../data/{esc(f)}">data/{esc(f)}</a>' for f in files)
        return (f'<figure class="card{" full" if full else ""}" id="{cid}"><figcaption><h3>{esc(T[cid])}</h3><p class="sub">{esc(sub)}'
                + (f'<span class="jsonly"> {esc(pick)}</span>' if pick else "")
                + f'</p></figcaption>{before}<div class="legend">{leg}</div><div class="{plot}">{svg}</div>'
                + (f'<p class="fn">{esc(note)}</p>' if note else "") + (f'<p class="fn dyn">{esc(dyn)}</p>' if dyn else "")
                + f'<div class="foot"><span>Data: {src}</span><button type="button" class="tvb jsonly" aria-expanded="false">Show table'
                '</button></div><div class="tw" hidden></div></figure>\n')

    seg_repo = "".join(f'<button type="button" data-v="{esc(r)}" aria-pressed="{"true" if r == CORE else "false"}">{esc(r)}</button>'
                       for r in DEEP)
    seg_src = "".join(f'<button type="button" data-v="{v}" aria-pressed="{"true" if v == "mailing_list" else "false"}">{esc(name)}</button>'
                      for v, name in (("mailing_list", "Mailing list"), ("delving", "Forum"), ("github", "GitHub titles"), ("all", "All three")))
    explorer = ('<div class="ex jsonly"><label>Search<input type="search" id="rx-q" list="rx-list" placeholder="for example: lightning" '
                'autocomplete="off" spellcheck="false"></label><datalist id="rx-list"></datalist><label>Repository<select id="rx-sel">'
                '</select></label><span class="msg" id="rx-msg" role="status"></span></div>'
                f'<p class="sub nojs">Shown here: {esc(art["shown"])}.</p><dl class="facts">{art["facts"]}</dl>')

    core_cards = (
        card("c-commits", "Non-merge commits on the default branch of bitcoin/bitcoin, by the year they were written.",
             ["history_by_year.csv"], note=floor)
        + card("c-people", "People with at least one commit in the year. First-time means their first commit to the repository fell in "
               "that year.", ["history_by_year.csv"])
        + card("c-conc", "Share of each year's commits written by its 1, 5 and 10 most active contributors.", ["history_concentration.csv"])
        + card("c-cohorts", "Of the people whose first commit fell in a given year, the share with a commit N years later." + left_out,
               ["core_cohorts.csv"], pick="Pick up to four first-year groups.",
               before='<div class="chips jsonly" id="coh-chips" role="group" aria-label="First-year groups"></div>')
        + card("c-areas", "Share of each year's commits by area of the codebase. Each commit is assigned to the area that holds most of "
               "its changed lines. Every panel has the same scale.", ["core_areas.csv"], full=True)
        + card("c-rel", "Commits first included in each major release, and the people who wrote them.", ["core_releases.csv"], full=True))
    gh_cards = (
        card("g-opened", "What had become of each year's pull requests by the cut-off: merged, closed without merging, or still open.",
             ["prs_by_year_opened.csv"])
        + card("g-backlog", "Opened before the end of the month and not yet closed.", ["backlog_by_month.csv"])
        + card("g-merged", "By the year of the merge.", ["prs_by_year_merged.csv"])
        + card("g-days", "Median and 90th percentile for merged pull requests, by the year they were opened.", ["prs_by_year_opened.csv"],
               note="Recent years are understated: their slow pull requests are still open.")
        + card("g-disc", "Comments on pull requests and issues, comments attached to lines of code, and submitted reviews. "
               "Comments by automated accounts are left out.", ["discussion_by_year.csv"])
        + card("g-people", "A reviewer submitted a review, an inline comment or a written verdict on someone else's pull request. "
               "An author had at least one pull request merged in the year.", ["reviewers_by_year.csv", "prs_by_year_merged.csv"])
        + card("g-yes", "Verdicts read from the text of comments and review summaries. A Concept ACK supports the idea without "
               "reviewing the code.", ["verdicts_by_year.csv"])
        + card("g-no", "NACK and Concept NACK verdicts read from the same text.", ["verdicts_by_year.csv"]))
    bip_cards = (
        card("b-year", "By the year in each document's header: the date it was assigned, or created.", ["bips_by_year_layer.csv"])
        + card("b-status", f"All {fmt(m['bips']['total'])} documents at the cut-off.", ["manifest.json", "bips.csv"]))
    eco_cards = (
        card("e-commits", f"All repositories. The Bitcoin Core group and the {len(eco['top']) - 1} other groups with the most commits "
             f"are drawn; the other {n_rest} are added together.", ["group_year.csv", "all_year.csv"], full=True)
        + card("e-people", "People with at least one commit in the year. The panels by group have the same scale.",
               ["all_year.csv", "group_year.csv"], full=True)
        + card("e-repo", f"Commits and contributors per year for any one of the {fmt(allr['in_the_registry'])} repositories.",
               ["repos.csv", "repo_year.csv"], full=True, before=explorer, pick="Pick one from the list, or search.", plot="plot two")
        + f'<figure class="card full" id="e-table"><figcaption><h3>{esc(T["e-table"])}</h3><p class="sub">Every repository in the '
          'registry, by number of commits.<span class="jsonly"> Select a column heading to sort. Select a repository to open it in the '
          f'explorer above.</span></p></figcaption><div class="rt" id="rt">{art["e-table"][1]}</div>'
          '<div class="foot"><span>Data: <a href="../data/repos.csv">data/repos.csv</a></span></div></figure>\n'
        + card("e-top", f"People with at least one commit in the repository in {cut}.", ["repos.csv"], full=True,
               pick="Select a repository to open it in the explorer."))
    talk_cards = (
        card("t-list", "The bitcoin-dev mailing list, by send date. Senders are distinct display names.", ["mailing_list_by_year.csv"])
        + card("t-forum", "Posts in public topics and the distinct accounts that wrote them.", ["delving_by_month.csv"]))
    subj_card = card(
        "t-subjects", "New mailing-list threads, forum topics, and pull request and issue titles in bitcoin/bitcoin and bitcoin/bips "
        "that match each subject's keyword list. A title can match several subjects, and many match none.", ["subjects_by_year.csv"],
        full=True)

    data = json.dumps(m, separators=(",", ":"), ensure_ascii=True).replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")
    return (
        '<!DOCTYPE html>\n<html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1"><meta name="color-scheme" content="light dark">'
        f'<title>Bitcoin development activity</title><style>{CSS}</style>'
        '<script>document.documentElement.className="js"</script></head><body>\n'
        '<header><h1>Bitcoin development activity</h1>\n'
        f'<p class="lead">Counts of open-source development around Bitcoin: commits, contributors, pull requests, review and discussion '
        f'across {fmt(allr["in_the_registry"])} repositories, from {hist["y"][0]} through {esc(long_date(m["through"]))}. '
        'Counts only: no person is named.</p>\n'
        '<nav aria-label="Sections"><a href="#core">Bitcoin Core</a><a href="#review">Pull requests and review</a><a href="#bips">BIPs</a>'
        '<a href="#eco">The wider ecosystem</a><a href="#talk">Where developers talk</a><a href="#read">How to read this</a></nav>\n'
        f'<div class="tiles">{tile_html}</div>\n'
        f'<p class="note">Each figure is for {hy}, the latest complete year, with the all-time total beneath it and the yearly '
        f'trend. Bitcoin Core is the bitcoin/bitcoin repository. Comments and reviews are comments, inline review comments and submitted '
        f'reviews together. Data through {esc(long_date(m["through"]))}.</p></header>\n'
        '<noscript><p class="note">This page is showing its default views. The repository and source switches, the other repositories '
        'of the explorer, the choice of first-year groups, table sorting, the data tables and the tooltips need a script. The same '
        'figures are in the CSV files of the data folder.</p></noscript>\n'
        '<main>\n'
        '<h2 id="core">Bitcoin Core</h2>\n'
        f'<p class="lead">The bitcoin/bitcoin repository, read from its Git history: {fmt(core["commits"])} commits by '
        f'{fmt(core["contributors"])} people since {esc(long_date(core["first_commit"]))}.</p>\n'
        f'<div class="cards">{core_cards}</div>\n'
        '<h2 id="review">Pull requests and review</h2>\n'
        '<p class="lead">From GitHub\'s record of pull requests, issues, comments and reviews.<span class="jsonly"> The charts in this '
        'section follow the repository chosen here.</span></p>\n'
        f'<div class="bar jsonly"><span class="k">Repository</span><span class="seg" id="gh-repo" role="group" aria-label="Repository">'
        f'{seg_repo}</span></div>\n<p class="note" id="gh-tot" role="status">{esc(gh_total)}</p>\n'
        f'<div class="cards">{gh_cards}</div>\n'
        '<h2 id="bips">BIPs</h2>\n'
        f'<p class="lead">Bitcoin Improvement Proposals, read from the header of each document in bitcoin/bips: '
        f'{fmt(m["bips"]["total"])} in all.</p>\n'
        f'<div class="cards">{bip_cards}</div>\n'
        '<h2 id="eco">The wider ecosystem</h2>\n'
        f'<p class="lead">{fmt(allr["in_the_registry"])} repositories in {n_groups} groups. {fmt(allr["with_commits_of_their_own"])} '
        f'have commits of their own: {fmt(allr["commits"])} commits by {fmt(allr["contributors"])} people, each counted once. '
        'The list is a selection, not a census.</p>\n'
        f'<div class="cards">{eco_cards}</div>\n'
        '<h2 id="talk">Where developers talk</h2>\n'
        f'<p class="lead">The bitcoin-dev mailing list ({fmt(man["mailing_list"]["messages"])} messages since '
        f'{MONTHS[int(first_ml[5:7]) - 1]} {first_ml[:4]}) and the Delving Bitcoin forum ({fmt(man["delving"]["posts"])} posts in '
        f'{fmt(man["delving"]["topics"])} topics).</p>\n'
        f'<div class="cards">{talk_cards}</div>\n'
        f'<div class="bar jsonly"><span class="k">Source for the subjects</span><span class="seg" id="subj-src" role="group" '
        f'aria-label="Source for the subjects">{seg_src}</span></div>\n'
        f'<div class="cards">{subj_card}</div>\n'
        '<h2 id="read">How to read this</h2>\n<ul class="read">\n'
        '<li>A commit is a non-merge commit on a repository\'s default branch, dated by its author date (UTC) and counted once, in the '
        'repository it belongs to.</li>\n'
        '<li>A contributor is a person with at least one such commit in the period. Automated accounts are left out.</li>\n'
        '<li>Commit counts measure volume, not importance. A one-line fix and a long rewrite can each be one commit.</li>\n'
        f'<li>The latest year is still rising, because commits are dated when they were written and counted once they reach the default '
        f'branch. In bitcoin/bitcoin, {late_text}. Read the latest year\'s commits and contributors as a floor.</li>\n'
        '<li>Pull requests are grouped two ways, by the year they were opened and by the year they were merged. The two answer different '
        'questions and their yearly figures differ.</li>\n'
        '<li>Counts of people are slight overestimates: some people remain split between two identities.</li>\n'
        '<li>The full method is in <a href="../METHOD.md">METHOD.md</a> and every table is described in <a href="../DATA.md">DATA.md</a>. '
        'Each chart names the file in the <a href="../data/">data</a> folder it is drawn from.</li>\n</ul>\n'
        '</main>\n<footer>Code MIT, data CC BY 4.0.</footer>\n'
        f'<script type="application/json" id="bda-data">{data}</script>\n'
        f'<script>{JS}</script>\n</body></html>\n')


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--out", default=OUT, help="where to write the page (default: dashboard/index.html)")
    ap.add_argument("--check", action="store_true", help="write nothing; exit 1 if the file on disk differs")
    a = ap.parse_args()
    out = page(*model()).encode("utf-8")
    where = os.path.relpath(a.out, ROOT)
    if a.check:
        try:
            with open(a.out, "rb") as f:
                same = f.read() == out
        except FileNotFoundError:
            same = False
        print(f"{where}: {'up to date' if same else 'NOT what the data builds; run tools/build_dashboard.py'}")
        return 0 if same else 1
    os.makedirs(os.path.dirname(a.out), exist_ok=True)
    with open(a.out, "wb") as f:
        f.write(out)
    print(f"wrote {where} ({len(out):,} bytes)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
