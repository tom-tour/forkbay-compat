#!/usr/bin/env python3
"""Answers one question: is this game playable with this build of this emulator, on this hardware ?

Every source of reports is turned into the same line (game, emulator, build, graphics card maker, system, result, date,
person) and counted into data/stats.json, one count per game, emulator, build, card maker and system. Only numbers are
kept: no text, name or link of a report leaves its source. The verdict is worked out from these counts by verdict.js,
the same file in NX2 Launcher, for the build and the hardware of whoever looks.

Run every 2 hours by .github/workflows/daily.yml. Each run only reads what is new since the last one, from a state kept
between runs (.state/, never published: hashes and reduced results only); once a day, every source is read in full.
"""
import gzip
import hashlib
import hmac
import json
import os
import re
import ssl
import sys
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "stats.json"
CTX = None             # made on the first request
NOW = datetime.now(timezone.utc)
GPUS = ("NVIDIA", "AMD", "Intel", "Apple")

MAX_DAYS = 60            # older reports are not counted
# How verdict.js weighs and judges the counts (written into stats.json, read from there).
METHOD = {"buildDecay": 0.70,   # a build counts this much of the build next to it
          "ageStep": 7,         # a report without a build loses buildDecay every ageStep days
          "minReports": 5,      # below this many reports (weighted), no verdict
          "worksLow": 0.60,     # the low end of the range of good results must reach this for "works"
          "failsHigh": 0.35}    # the high end must stay under this for "does not work"

STATE_V = 1
MAX_INC_PAGES = 5        # more new pages than this on a run: read the source in full
FULL_HOUR = 3            # the full read of the day happens on the first run from this hour (UTC)
REQUESTS = Counter()


def state_file():
    return Path(os.environ.get("STATE_DIR") or ROOT / ".state") / "stats-state.json"


# --- Reading ---
def fetch(url, etag=None):
    """(status, headers, text). 304 and 404 are answers, not errors."""
    headers = {"User-Agent": "nx2-compat", "Accept-Encoding": "gzip",
               "Accept": "application/vnd.github+json" if "api.github.com" in url else "*/*"}
    token = os.environ.get("GITHUB_TOKEN")
    if token and url.startswith("https://api.github.com/"):
        headers["Authorization"] = f"Bearer {token}"
    if etag:
        headers["If-None-Match"] = etag
    global CTX
    CTX = CTX or ssl.create_default_context(cafile=os.environ.get("SSL_CERT_FILE") or None)
    REQUESTS[urllib.parse.urlsplit(url).hostname] += 1
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=40, context=CTX) as r:
            status, h, raw = r.status, r.headers, r.read()
    except urllib.error.HTTPError as e:
        if e.code in (304, 404):
            return e.code, e.headers, None
        raise
    if (h.get("Content-Encoding") or "").lower() == "gzip":
        raw = gzip.decompress(raw)
    return status, h, raw.decode("utf-8", "replace")


def get(url, kind="json"):
    status, _, body = fetch(url)
    if status == 404 or body is None:
        return None
    return json.loads(body) if kind == "json" else body


def fold(s):
    s = unicodedata.normalize("NFD", str(s or "")).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


# --- Matching games, emulators and cards ---
class Games:
    def __init__(self):
        doc = json.loads((ROOT / "data" / "games.json").read_text(encoding="utf-8"))
        self.list = doc["games"]
        for g in self.list:
            g["slug"] = fold(g["name"]).replace(" ", "-")
            g["keys"] = [k for k in (fold(x) for x in [g["name"], *g.get("aliases", [])]) if len(k) >= 3]
        self.others = {}

    def find(self, name, text=""):
        for pid in re.findall(r"\b0[14]00[0-9A-F]{12}\b", f"{name} {text}".upper()):
            for g in self.list:
                if pid in g.get("ids", []):
                    return g["slug"]
        s = f" {fold(name)} "
        if len(s.strip()) < 3:
            return None
        best, size = None, 0
        for g in self.list:
            for k in g["keys"]:
                if f" {k} " in s and len(k) > size:
                    best, size = g["slug"], len(k)
        return best

    def find_or_add(self, name):
        """A game of the table, or one only a source knows (kept by its own name)."""
        slug = self.find(name)
        if slug:
            return slug
        n = re.sub(r"\s+", " ", str(name or "")).strip()[:80]
        slug = fold(n).replace(" ", "-")
        if not slug:
            return None
        self.others.setdefault(slug, n)
        return slug


class Forks:
    def __init__(self):
        doc = json.loads((ROOT / "data" / "projects-list.json").read_text(encoding="utf-8"))
        self.names = {}
        keys = []
        for p in doc["projects"]:
            self.names[p["id"]] = p["name"]
            for k in {fold(p["name"]), fold(p["id"]), *map(fold, p.get("aliases", []))}:
                if len(k) >= 3:
                    keys.append((k, p["id"]))
        # Names the sources use for a project, besides its own.
        keys += [("djihads80", "eglantine"), ("eden nx2", "eglantine"), ("selevet", "selevet"), ("pokedinner", "pokedinner")]
        self.keys = sorted(keys, key=lambda x: -len(x[0]))

    def find(self, text):
        s = f" {fold(text)} "
        for k, pid in self.keys:
            if f" {k} " in s:
                return pid
        return None


class Ctx:
    def __init__(self):
        self.games, self.forks = Games(), Forks()


def gpu_maker(text):
    g = (text or "").lower()
    if re.search(r"nvidia|geforce|\brtx\b|\bgtx\b|quadro", g):
        return "NVIDIA"
    if re.search(r"\bamd\b|radeon|\brx\s?\d|steam deck|vangogh|rdna", g):
        return "AMD"
    if re.search(r"intel|\barc\b|iris|uhd graphics", g):
        return "Intel"
    if re.search(r"apple|\bm[1-5]\b", g):
        return "Apple"
    return ""


def os_of(text):
    o = (text or "").lower()
    if not o.strip():
        return ""
    if "android" in o:
        return "Android"
    if "windows" in o:
        return "Windows"
    if re.search(r"mac ?os|darwin|osx", o):
        return "macOS"
    return "Linux"   # SteamOS, CachyOS, Arch, Bazzite, Ubuntu...


def build_number(text):
    m = re.search(r"build[\s_-]*(\d{1,5})|^\s*(\d{2,5})\s*$", text or "", re.I)
    return int(m.group(1) or m.group(2)) if m else None


def build_key(text):
    """A build as something to order: its number, its day (Eglantine's daily-20261109), or its version x.y.z (Fritchii).
    None when there is none of them."""
    d = re.search(r"(?:daily|nightly)[\s_-]*(20\d{6})\b", text or "", re.I)
    if d:
        return (int(d.group(1)),)
    n = build_number(text)
    if n is not None:
        return (n,)
    m = re.search(r"\bv?(\d{1,4})\.(\d{1,4})(?:\.(\d{1,4}))?\b", text or "", re.I)
    return tuple(int(x or 0) for x in m.groups()) if m else None


def build_text(key):
    return ".".join(map(str, key))


def day(s):
    try:
        return datetime.fromisoformat(str(s).replace("Z", "+00:00")).astimezone(timezone.utc)
    except ValueError:
        return None


def iso(d):
    return d.strftime("%Y-%m-%dT%H:%M:%SZ") if d else None


def who(*parts):
    """A key to count one report per person, never published. Keyed with a secret when there is one."""
    data = "|".join(str(p or "").lower() for p in parts).encode()
    key = os.environ.get("STATE_KEY")
    h = hmac.new(key.encode(), data, hashlib.sha256) if key else hashlib.sha256(data)
    return h.hexdigest()[:16]


def short_hash(s, n=12):
    return hashlib.sha256(str(s).encode()).hexdigest()[:n]


OUTCOME = {"perfect": "good", "playable": "good", "runs": "mid", "ingame": "mid", "loads": "bad", "intro": "bad",
           "loadable": "bad", "nothing": "bad", "unplayable": "bad"}


def outcome_of(text):
    f = f" {fold(text)} "
    for word in ("unplayable", "perfect", "playable", "runs", "ingame", "loads", "intro", "nothing"):
        if f" {word} " in f:
            return OUTCOME[word]
    return None


# --- Reduced rows: what the state keeps (no text, no name) ---
def report(c, game, fork, build, gpu, os_name, out, date, w):
    row = {"g": game, "f": fork, "gpu": gpu, "os": os_name, "o": out, "t": iso(date), "w": w}
    key = build_key(build)
    if key:
        row["b"] = list(key)
    elif fold(build):
        row["bh"] = short_hash(fold(build), 10)
    if game and game in c.games.others:
        row["gn"] = c.games.others[game]
    return row


def today():
    return NOW.strftime("%Y-%m-%d")


# --- Sources: each one turns the state it left last time into a new one ---
LICHII = "https://lichii.zortos.me/api/reports?page={}"


def lichii_row(c, r):
    build = r.get("build") or ""
    name = (r.get("name") or "").strip()
    if name.lower() == "anonymous":   # every anonymous player has this name: count them by their report
        name = ""
    return report(c, c.games.find_or_add(r.get("gameTitle")), c.forks.find(build) or "lichii", build, gpu_maker(r.get("gpu")), os_of(r.get("os")),
                  OUTCOME.get(str(r.get("outcome", "")).lower()), day(r.get("createdAt")),
                  who("lichii", r.get("handle") or name or r.get("id")))


def src_lichii(c, prev, full):
    """Newest first: read pages until one holds a report already known."""
    first = get(LICHII.format(1)) or {}
    pages = min(int(first.get("pageCount") or 1), 200)
    total = first.get("total")
    rows = {} if full else dict(prev.get("rows") or {})
    known = set(rows)

    def take(lst):
        hit = False
        for r in lst:
            k = short_hash(r.get("id"))
            hit = hit or k in known
            rows[k] = lichii_row(c, r)
        return hit

    hit, page = take(first.get("reports") or []), 2
    while page <= pages and (full or not hit):
        if not full and page > MAX_INC_PAGES:
            return src_lichii(c, prev, True)
        hit = take((get(LICHII.format(page)) or {}).get("reports") or [])
        page += 1
    out = {"rows": rows, "total": total, "forcedAt": prev.get("forcedAt")}
    # Reports removed at the source: read it all again, once a day at most.
    if not full and isinstance(total, int) and total != len(rows) and prev.get("forcedAt") != today():
        out = src_lichii(c, prev, True)
        out["forcedAt"] = today()
    return out


def src_eglantine_wiki(c, prev, full):
    status, h, md = fetch("https://raw.githubusercontent.com/wiki/Eglantine-Community/Eglantine/Game-Compatibility.md", prev.get("etag"))
    if status == 304:
        return prev
    rows, inside = {}, False
    for n, line in enumerate((md or "").splitlines()):
        l = line.strip()
        if not l.startswith("|"):
            inside = inside and not l
            continue
        cells = [x.strip() for x in l.strip("|").split("|")]
        if cells[0] == "Game Title":
            inside = True
            continue
        if not inside or len(cells) < 5 or cells[0].startswith((":--", "--")):
            continue
        badge = (re.search(r"\]\[(\w+)\]", cells[2]) or [None, ""])[1]
        d = re.search(r"\d{4}-\d{2}-\d{2}", cells[3])
        rows[str(n)] = report(c, c.games.find(cells[0]), "eglantine", cells[3], "", "", OUTCOME.get(badge.lower()),
                              day(d.group(0) + "T00:00:00Z") if d else None, who("wiki", cells[0]))
    return {"etag": h.get("ETag"), "rows": rows}


def src_wichforks(c, prev, full):
    status, h, body = fetch("https://raw.githubusercontent.com/riyadhHDA/wichforks/main/data/performance-reports.json", prev.get("etag"))
    if status == 304:
        return prev
    doc = json.loads(body) if body else {}
    year = (re.search(r"\d{4}", str(doc.get("generated", ""))) or [str(NOW.year)])[0]
    rows = {}
    for n, r in enumerate(doc.get("reports", [])):
        perf = str(r.get("performance", ""))
        res = outcome_of(perf)
        if not res and re.search(r"crash|infinite loading|black screen|won.?t boot|does not boot", perf, re.I):
            res = "bad"
        if not res and isinstance(r.get("fps_mid"), (int, float)):
            # The FPS a player measured: most of these games aim at 30 or 60.
            res = "good" if r["fps_mid"] >= 28 else "mid" if r["fps_mid"] >= 18 else "bad"
        fam = str(r.get("build_family", ""))
        fork = None if fam in ("Unspecified", "") else c.forks.find(fam) or c.forks.find(r.get("build", ""))
        when = None
        if re.match(r"^\d{1,2} [A-Za-z]{3}", str(r.get("date", ""))):
            try:
                when = datetime.strptime(f"{r['date'][:6].strip()} {year}", "%d %b %Y").replace(tzinfo=timezone.utc)
            except ValueError:
                when = None
        rows[str(n)] = report(c, c.games.find(r.get("game", "")) or c.games.find_or_add(r.get("game")), fork,
                              r.get("build", ""), gpu_maker(r.get("gpu_vendor") or r.get("gpu")), "", res, when,
                              who("wf", r.get("source"), r.get("gpu"), r.get("cpu"), r.get("game")))
    return {"etag": h.get("ETag"), "rows": rows}


VOTES = "https://nx2-vote.nx2-launcher.workers.dev/v1/votes.json"


def src_votes(c, prev, full):
    """The votes of NX2 Launcher players (vote/ in this repository): already one per player, game, emulator and build,
    with the exact build, card maker and system. Only counts come out of it."""
    doc = get(VOTES) or {}
    rows = {}
    for game_id, name, fork, build, gpu, os_name, d, *n in doc.get("rows", []):
        if fork not in c.forks.names or gpu not in (*GPUS, "") or os_name not in ("Windows", "Linux", "macOS", "Android", ""):
            continue
        game = c.games.find(name, game_id) or c.games.find_or_add(name)
        base = "|".join(map(str, (game_id, fork, build, gpu, os_name, d)))
        for out, count in zip(("good", "mid", "bad"), n):
            for i in range(min(int(count or 0), 1000)):
                k = short_hash(f"{base}|{out}|{i}")
                rows[k] = report(c, game, fork, build, gpu, os_name, out, day(d + "T12:00:00Z"), who("vote", k))
    return {"rows": rows}


SOURCES = [
    ("nx2-votes", "NX2 Launcher votes", "https://github.com/tom-tour/nx2-launcher", src_votes),
    ("lichii-site", "Lichii report site", "https://lichii.zortos.me/reports", src_lichii),
    ("eg-wiki", "Eglantine wiki", "https://github.com/Eglantine-Community/Eglantine/wiki/Game-Compatibility", src_eglantine_wiki),
    ("wf-reports", "wichforks reports", "https://github.com/riyadhHDA/wichforks", src_wichforks),
]


# --- The state between runs ---
def rules_hash():
    """What the reduced rows depend on: when it changes, the rows kept are thrown away and every source is read again."""
    h = hashlib.sha256()
    for p in (ROOT / "data" / "games.json", ROOT / "data" / "projects-list.json", Path(__file__)):
        h.update(p.read_bytes())
    h.update(short_hash(os.environ.get("STATE_KEY") or "", 8).encode())
    return h.hexdigest()[:16]


def load_state():
    try:
        st = json.loads(state_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(st, dict) or st.get("v") != STATE_V or st.get("rules") != rules_hash():
        print("state: other rules, everything is read again")
        return {}
    return st


def save_state(st):
    p = state_file()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(st, separators=(",", ":"), sort_keys=True), encoding="utf-8")
    tmp.replace(p)


def want_full(st):
    if os.environ.get("FULL", "").lower() in ("1", "true") or not st.get("fullAt"):
        return True
    return st["fullAt"][:10] != today() and NOW.hour >= FULL_HOUR


# --- Counting ---
def known_builds(reports):
    """Per emulator: the builds seen in at least 2 reports, newest first."""
    count = defaultdict(Counter)
    for r in reports:
        if r["bkey"]:
            count[r["fork"]][r["bkey"]] += 1
    return {f: [build_text(b) for b in sorted((b for b, n in c.items() if n >= 2), reverse=True)] for f, c in count.items()}


def expand(st, c):
    """The reports of every source, from the whole state."""
    reports = []
    for sid, s in sorted(st["sources"].items()):
        for k, row in sorted((s.get("rows") or {}).items()):
            if row.get("gn"):
                c.games.others.setdefault(row["g"], row["gn"])
            reports.append({"src": sid, "id": k, "game": row["g"], "fork": row["f"], "gpu": row["gpu"], "os": row.get("os", ""),
                            "out": row["o"], "date": day(row["t"]) if row.get("t") else None, "who": row["w"],
                            "bkey": tuple(row["b"]) if row.get("b") else None, "bh": row.get("bh")})
    return reports


def changes(old, new):
    a, b = old.get("rows") or {}, new.get("rows") or {}
    return sum(k not in a for k in b), sum(k not in b for k in a), sum(k in b and a[k] != b[k] for k in a)


def emulators(c, known):
    """The emulators the counts name: their name, systems, addresses (to find them among a player's) and known builds."""
    doc = json.loads((ROOT / "data" / "projects-list.json").read_text(encoding="utf-8"))
    out = {}
    for p in doc["projects"]:
        if p.get("kind") != "emulator":
            continue
        base = "https://github.com" if p["host"] == "github" else p["host"]
        repos = [f"{base}/{r}".lower() for r in [p["repo"], *p.get("moved", [])]]
        out[p["id"]] = {"name": p["name"], "platforms": p["platforms"], "repos": repos, "builds": known.get(p["id"], [])[:12]}
    return out


def main():
    old_st = load_state()
    full = want_full(old_st)
    c = Ctx()
    st = {"v": STATE_V, "rules": rules_hash(), "fullAt": old_st.get("fullAt"), "sources": {}}
    for sid, _, _, read in SOURCES:
        prev = (old_st.get("sources") or {}).get(sid) or {}
        try:
            s = read(c, {k: v for k, v in prev.items() if k != "error"}, full)
            if full and prev and not prev.get("error"):
                print(f"{sid}: {'+%d -%d ~%d' % changes(prev, s)} since the last run")
        except Exception as e:  # one source that fails keeps its last numbers; the page says it failed
            print(f"{sid}: {e}", file=sys.stderr)
            s = dict(prev, error=True)
        st["sources"][sid] = s
    ok = any(not s.get("error") for s in st["sources"].values())
    if full and ok:
        st["fullAt"] = iso(NOW)

    reports = expand(st, c)
    sources = {}
    for sid, name, url, _ in SOURCES:
        mine = [r for r in reports if r["src"] == sid]
        sources[sid] = {"name": name, "url": url, "read": len(mine), "used": sum(bool(r["game"] and r["fork"] and r["out"]) for r in mine)}
        if st["sources"][sid].get("error"):
            sources[sid]["error"] = True
    reports = [r for r in reports if r["game"] and r["fork"] and r["out"]]

    # One report per person, game, emulator and build: the latest one; ties settled by source and report.
    latest = {}
    for r in sorted(reports, key=lambda r: (r["date"] or datetime.min.replace(tzinfo=timezone.utc), r["src"], r["id"])):
        latest[(r["src"], r["who"], r["game"], r["fork"], r["bkey"] or r["bh"] or "")] = r
    reports = [r for r in latest.values() if r["date"] and r["date"] >= NOW - timedelta(days=MAX_DAYS)]

    # One count per game, emulator, build, card maker and system. A report without a build keeps its day instead,
    # since only its age says how much it still counts.
    cells = defaultdict(lambda: [0, 0, 0])
    for r in reports:
        b = build_text(r["bkey"]) if r["bkey"] else ""
        cells[(r["game"], r["fork"], b, r["gpu"], r["os"], "" if b else r["date"].strftime("%Y-%m-%d"))][
            {"good": 0, "mid": 1, "bad": 2}[r["out"]]] += 1
    names = {g["slug"]: g for g in c.games.list}
    out_games = {}
    for (g, f, b, gpu, os_name, d), n in sorted(cells.items()):
        game = out_games.setdefault(g, {"name": names[g]["name"] if g in names else c.games.others.get(g, g),
                                        "ids": names[g].get("ids", []) if g in names else [], "cells": []})
        game["cells"].append([f, b, gpu, os_name, d, *n])

    doc = {"v": 2, "every": 2, "days": MAX_DAYS, "method": METHOD, "sources": sources,
           "emulators": emulators(c, known_builds(reports)), "games": out_games}
    old = json.loads(OUT.read_text(encoding="utf-8")) if OUT.exists() else {}
    # The date only changes with the numbers, so that a run with nothing new writes nothing.
    doc_cmp = {k: v for k, v in old.items() if k != "generated"}
    doc["generated"] = old.get("generated") if doc_cmp == doc else NOW.strftime("%Y-%m-%dT%H:%MZ")
    OUT.write_text(json.dumps(doc, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
    if ok:
        save_state(st)
    used = sum(s.get("used", 0) for s in sources.values())
    print(f"{'full' if full else 'new only'}: {sum(REQUESTS.values())} requests {dict(REQUESTS)}; "
          f"{len(reports)} reports counted, {sum(len(g['cells']) for g in out_games.values())} counts, {len(out_games)} games, sources used: {used}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
