#!/usr/bin/env python3
"""Reads every source of reports, puts them in one shape, and counts them: per game, per emulator, per graphics card maker.

Writes data/stats.json. Only numbers are kept: no text, name or link of a report leaves its source.
A share of good results is given with its 95 % range (Wilson): a verdict is only written when the range is narrow enough.
The latest builds of an emulator count most: each older build counts 30 % less than the one after it.

Run every 2 hours by .github/workflows/daily.yml. Each run only reads what is new since the last one, from a state kept
between runs (.state/, never published: hashes and reduced results only); once a day, every source is read in full.
"""
import gzip
import hashlib
import hmac
import json
import math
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

MAX_DAYS = 60            # older reports are not counted for the verdict
BUILD_DECAY = 0.70       # a build counts this much of the build after it
AGE_STEP = 7.0           # a report without a build loses BUILD_DECAY every AGE_STEP days
MIN_EFFECTIVE = 5        # below this many reports (weighted), no verdict
WORKS_LOW = 0.60         # the low end of the range of good results must reach this for "works"
FAILS_HIGH = 0.35        # the high end must stay under this for "does not work"
PROBLEM_DAYS = 21        # an open problem is "recent" this long

STATE_V = 1
MAX_INC_PAGES = 5        # more new pages than this on a run: read the source in full
MARGIN = timedelta(minutes=15)
SEARCH_MARGIN = timedelta(hours=2)   # the GitHub search index lags behind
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


def form_fields(body):
    """The "### Label" sections of a GitHub issue form."""
    out, body = {}, body or ""
    marks = [(m.group(1).strip().lower(), m.start(), m.end()) for m in re.finditer(r"^###\s+(.+?)\s*$", body, re.M)]
    for i, (k, _, end) in enumerate(marks):
        v = body[end: marks[i + 1][1] if i + 1 < len(marks) else len(body)]
        v = re.sub(r"```.*?```", "", v, flags=re.S).strip()
        out[k] = "" if v == "_No response_" else v
    return out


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


def build_number(text):
    m = re.search(r"build[\s_-]*(\d{1,5})|^\s*(\d{2,5})\s*$", text or "", re.I)
    return int(m.group(1) or m.group(2)) if m else None


def build_key(text):
    """A build as something to order: its number, or its version x.y.z (Fritchii). None when there is neither."""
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
def report(c, game, fork, build, gpu, out, date, w):
    row = {"g": game, "f": fork, "gpu": gpu, "o": out, "t": iso(date), "w": w}
    key = build_key(build)
    if key:
        row["b"] = list(key)
    elif fold(build):
        row["bh"] = short_hash(fold(build), 10)
    if game and game in c.games.others:
        row["gn"] = c.games.others[game]
    return row


def problem(game, fork, gpu, is_open, date):
    return {"g": game, "f": fork, "gpu": gpu, "open": is_open, "t": iso(date)}


def since(prev, margin):
    at = day(prev.get("at")) if prev.get("at") else None
    return iso(at - margin) if at else None


def today():
    return NOW.strftime("%Y-%m-%d")


# --- Sources: each one turns the state it left last time into a new one ---
LICHII = "https://lichii.zortos.me/api/reports?page={}"


def lichii_row(c, r):
    build = r.get("build") or ""
    name = (r.get("name") or "").strip()
    if name.lower() == "anonymous":   # every anonymous player has this name: count them by their report
        name = ""
    return report(c, c.games.find_or_add(r.get("gameTitle")), c.forks.find(build) or "lichii", build, gpu_maker(r.get("gpu")),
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


def gh_list(url, since_at, per=100, pages=5):
    url += ("&" if "?" in url else "?") + (f"since={since_at}&" if since_at else "")
    for page in range(1, pages + 1):
        rows = get(f"{url}per_page={per}&page={page}") or []
        yield from rows
        if len(rows) < per:
            break


HERE = "https://api.github.com/repos/tom-tour/forkbay-compat/issues?labels=report&state=all"


def src_here(c, prev, full):
    start, s = NOW, None if full else since(prev, MARGIN)
    rows = {} if s is None else dict(prev.get("rows") or {})
    for i in gh_list(HERE, s):
        k = str(i["number"])
        if i.get("pull_request") or any(l["name"] in ("invalid", "spam") for l in i.get("labels", [])):
            rows.pop(k, None)
            continue
        f = form_fields(i.get("body"))
        rows[k] = report(c, c.games.find(f.get("game", ""), f.get("program id", "")) or c.games.find_or_add(f.get("game")),
                         c.forks.find(f.get("emulator", "")), f.get("emulator build", ""), gpu_maker(f.get("graphics card")),
                         outcome_of(f.get("result", "")), day(i.get("created_at")), who("gh", i["user"]["login"]))
    return {"at": iso(start), "rows": rows}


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
        rows[str(n)] = report(c, c.games.find(cells[0]), "eglantine", cells[3], "", OUTCOME.get(badge.lower()),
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
                              r.get("build", ""), gpu_maker(r.get("gpu_vendor") or r.get("gpu")), res, when,
                              who("wf", r.get("source"), r.get("gpu"), r.get("cpu"), r.get("game")))
    return {"etag": h.get("ETag"), "rows": rows}


def issue_problem(c, i, fork):
    """A GitHub issue as a problem for a game, or None when it names none."""
    if i.get("pull_request"):
        return None
    f = form_fields(i.get("body"))
    name = f.get("game", "")
    g = None if re.search(r"other|not listed", name, re.I) else c.games.find(name)
    g = g or c.games.find(i.get("title", "")) or c.games.find((f.get("steps to reproduce") or "")[:300])
    if not g:
        return None
    return problem(g, c.forks.find(f.get("emulator", "")) or fork, gpu_maker(f.get("graphics card")), i.get("state") == "open",
                   day(i.get("created_at")))


EGLANTINE = "https://api.github.com/repos/Eglantine-Community/Eglantine/issues?state=all"
EG_LABELS = ("game-bug", "game-support")


def src_eglantine_issues(c, prev, full):
    """Issues with a game label. In full: one list per label, merged by number; else every issue changed since."""
    start, s = NOW, None if full else since(prev, MARGIN)
    probs = {} if s is None else dict(prev.get("probs") or {})
    urls = [f"{EGLANTINE}&labels={l}" for l in EG_LABELS] if s is None else [EGLANTINE]
    for url in urls:
        for i in gh_list(url, s):
            k = str(i["number"])
            labelled = any(l["name"] in EG_LABELS for l in i.get("labels") or [])
            p = issue_problem(c, i, "eglantine") if labelled else None
            if p:
                probs[k] = p
            else:
                probs.pop(k, None)
    return {"at": iso(start), "probs": probs}


def src_lichii_issues(c, prev, full):
    start, s = NOW, None if full else since(prev, SEARCH_MARGIN)
    probs = {} if s is None else dict(prev.get("probs") or {})
    q = 'repo:zortos293/Lichii is:issue "[GBug]" in:title' + (f" updated:>={s}" if s else "")
    for page in range(1, 6):
        doc = get(f"https://api.github.com/search/issues?q={urllib.parse.quote(q)}&sort={'updated' if s else 'created'}&order=desc&per_page=100&page={page}") or {}
        rows = doc.get("items", [])
        for i in rows:
            p = issue_problem(c, i, "lichii")
            if p:
                probs[str(i["number"])] = p
            else:
                probs.pop(str(i["number"]), None)
        if len(rows) < 100:
            break
    return {"at": iso(start), "probs": probs}


def src_github_issues(repo, fork, skip_title=r"^fork scan"):
    """Problems from a GitHub tracker without game labels: the game from the title or the form."""
    def read(c, prev, full):
        start, s = NOW, None if full else since(prev, MARGIN)
        probs = {} if s is None else dict(prev.get("probs") or {})
        for i in gh_list(f"https://api.github.com/repos/{repo}/issues?state=all", s):
            k = str(i["number"])
            f = form_fields(i.get("body"))
            g = None if i.get("pull_request") or re.search(skip_title, i.get("title", ""), re.I) else \
                c.games.find(i.get("title", "")) or c.games.find(f.get("game", ""))
            if g:
                probs[k] = problem(g, fork, gpu_maker(f.get("system configuration") or f.get("graphics card")),
                                   i.get("state") == "open", day(i.get("created_at")))
            else:
                probs.pop(k, None)
        return {"at": iso(start), "probs": probs}
    return read


# The game labels of Banana Native's tracker.
LABEL_GAMES = {"dkb": "Donkey Kong Bananza", "mkw": "Mario Kart World", "oot": "Ocarina of Time", "pokopia": "Pokemon Pokopia",
               "splatoon": "Splatoon Raiders", "starfox": "Star Fox", "wonder": "Super Mario Bros. Wonder",
               "fire-emblem": "Fire Emblem Fortune's Weave", "mario-tennis": "Mario Tennis Fever"}


def src_forgejo_issues(base, repo, fork):
    """Problems from a Forgejo tracker (git.eden-emu.dev): the game from its label, its title or its form."""
    def read(c, prev, full):
        start, s = NOW, None if full else since(prev, MARGIN)
        probs = {} if s is None else dict(prev.get("probs") or {})
        for page in range(1, 21):
            rows = get(f"{base}/api/v1/repos/{repo}/issues?state=all&type=issues&limit=50&page={page}" + (f"&since={s}" if s else "")) or []
            for i in rows:
                k = str(i["number"])
                labels = [l["name"] for l in i.get("labels") or []]
                g = None
                if not any(re.search(r"game-request|feature|question|duplicate|invalid", l) for l in labels):
                    g = next((c.games.find(LABEL_GAMES[l[5:]]) for l in labels if l.startswith("game/") and l[5:] in LABEL_GAMES), None)
                    f = form_fields(i.get("body"))
                    g = g or c.games.find(i.get("title", ""), f.get("game title id and version", "")) or c.games.find(f.get("game", ""))
                if g:
                    probs[k] = problem(g, fork, gpu_maker(f.get("system configuration") or f.get("gpu driver")),
                                       i.get("state") == "open", day(i.get("created_at")))
                else:
                    probs.pop(k, None)
            if len(rows) < 50:
                break
        return {"at": iso(start), "probs": probs}
    return read


SOURCES = [
    ("lichii-site", "Lichii report site", "https://lichii.zortos.me/reports", src_lichii),
    ("here", "Players (NX2 Compat)", "https://github.com/tom-tour/forkbay-compat/issues?q=label%3Areport", src_here),
    ("eg-wiki", "Eglantine wiki", "https://github.com/Eglantine-Community/Eglantine/wiki/Game-Compatibility", src_eglantine_wiki),
    ("wf-reports", "wichforks reports", "https://github.com/riyadhHDA/wichforks", src_wichforks),
    ("eg-issues", "Eglantine issues", "https://github.com/Eglantine-Community/Eglantine/issues", src_eglantine_issues),
    ("li-issues", "Lichii issues", "https://github.com/zortos293/Lichii/issues", src_lichii_issues),
    ("or-issues", "Orchid issues", "https://github.com/MythosOfs/Orchid/issues", src_github_issues("MythosOfs/Orchid", "orchid")),
    ("bn-issues", "Banana Native issues", "https://git.eden-emu.dev/Wick3dPhant0m/BananaNative/issues",
     src_forgejo_issues("https://git.eden-emu.dev", "Wick3dPhant0m/BananaNative", "banana-native")),
    ("pd-issues", "PokeDinner issues", "https://git.eden-emu.dev/Franseven/PokeDinner-a-Eglantine-Fork/issues",
     src_forgejo_issues("https://git.eden-emu.dev", "Franseven/PokeDinner-a-Eglantine-Fork", "pokedinner")),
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
def wilson(k, n, z=1.96):
    if not n:
        return 0.0, 0.0
    p, d = k / n, 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(max(0.0, p * (1 - p) / n + z * z / (4 * n * n))) / d
    return max(0.0, c - h), min(1.0, c + h)


def verdict(lo, hi, n):
    return "works" if n >= MIN_EFFECTIVE and lo >= WORKS_LOW else "fails" if n >= MIN_EFFECTIVE and hi <= FAILS_HIGH else "unsure"


def known_builds(reports):
    """Per emulator: the builds seen in at least 2 reports, newest first."""
    count = defaultdict(Counter)
    for r in reports:
        if r["bkey"]:
            count[r["fork"]][r["bkey"]] += 1
    return {f: sorted((b for b, n in c.items() if n >= 2), reverse=True) for f, c in count.items()}


def weight(r, known):
    kb = known.get(r["fork"])
    if r["bkey"] and kb:
        return BUILD_DECAY ** sum(1 for b in kb if b > r["bkey"])
    return BUILD_DECAY ** ((NOW - r["date"]).total_seconds() / 86400 / AGE_STEP)


def counts(rows):
    n = len(rows)
    good = sum(r["out"] == "good" for r in rows)
    mid = sum(r["out"] == "mid" for r in rows)
    builds = sorted({r["bkey"] for r in rows if r["bkey"]})
    srcs = Counter(r["src"] for r in rows)
    last = max((r["date"] for r in rows if r["date"]), default=None)
    out = {"n": n, "good": good, "mid": mid, "bad": n - good - mid, "sources": dict(sorted(srcs.items())),
           "last": last.strftime("%Y-%m-%d") if last else None}
    if builds:
        out["builds"] = [build_text(builds[0]), build_text(builds[-1])]
    return out


def summary(rows):
    """Every report counted the same."""
    out = counts(rows)
    lo, hi = wilson(out["good"], out["n"])
    out.update(share=round(out["good"] / out["n"], 3), nEff=out["n"], low=round(lo, 3), high=round(hi, 3), verdict=verdict(lo, hi, out["n"]))
    return out


def weighted(rows, known):
    """The latest builds count most. The range is taken on the effective number of reports (Kish)."""
    out = counts(rows)
    w = [weight(r, known) for r in rows]
    sw, sw2 = sum(w), sum(x * x for x in w)
    p = sum(x for x, r in zip(w, rows) if r["out"] == "good") / sw
    n_eff = sw * sw / sw2
    lo, hi = wilson(p * n_eff, n_eff)
    out.update(share=round(p, 3), nEff=round(n_eff, 1), low=round(lo, 3), high=round(hi, 3), verdict=verdict(lo, hi, n_eff))
    return out


def expand(st, c):
    """The reports and problems of every source, from the whole state."""
    reports, problems = [], []
    for sid, s in sorted(st["sources"].items()):
        for k, row in sorted((s.get("rows") or {}).items()):
            if row.get("gn"):
                c.games.others.setdefault(row["g"], row["gn"])
            reports.append({"src": sid, "id": k, "game": row["g"], "fork": row["f"], "gpu": row["gpu"], "out": row["o"],
                            "date": day(row["t"]) if row.get("t") else None, "who": row["w"],
                            "bkey": tuple(row["b"]) if row.get("b") else None, "bh": row.get("bh")})
        for k, p in sorted((s.get("probs") or {}).items()):
            problems.append({"game": p["g"], "fork": p["f"], "gpu": p["gpu"], "open": p["open"],
                             "date": day(p["t"]) if p.get("t") else None})
    return reports, problems


def changes(old, new):
    a, b = old.get("rows") or old.get("probs") or {}, new.get("rows") or new.get("probs") or {}
    return sum(k not in a for k in b), sum(k not in b for k in a), sum(k in b and a[k] != b[k] for k in a)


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

    reports, problems = expand(st, c)
    sources = {}
    for sid, name, url, _ in SOURCES:
        s = st["sources"][sid]
        mine = [r for r in reports if r["src"] == sid]
        probs = len(s.get("probs") or {})
        sources[sid] = {"name": name, "url": url, "read": len(mine) + probs,
                        "used": sum(bool(r["game"] and r["fork"] and r["out"]) for r in mine) + probs}
        if s.get("error"):
            sources[sid]["error"] = True
    reports = [r for r in reports if r["game"] and r["fork"] and r["out"]]

    # One report per person, game, emulator and build: the latest one; ties settled by source and report.
    latest = {}
    for r in sorted(reports, key=lambda r: (r["date"] or datetime.min.replace(tzinfo=timezone.utc), r["src"], r["id"])):
        latest[(r["src"], r["who"], r["game"], r["fork"], r["bkey"] or r["bh"] or "")] = r
    reports = list(latest.values())

    window = [r for r in reports if r["date"] and r["date"] >= NOW - timedelta(days=MAX_DAYS)]
    known = known_builds(window)
    by, by_win, prob_by = defaultdict(list), defaultdict(list), defaultdict(list)
    for r in reports:
        by[(r["game"], r["fork"])].append(r)
    for r in window:
        by_win[(r["game"], r["fork"])].append(r)
    for p in problems:
        prob_by[(p["game"], p["fork"])].append(p)

    out_games = {}
    names = {g["slug"]: g for g in c.games.list}
    since_p = NOW - timedelta(days=PROBLEM_DAYS)
    for (g, f) in sorted(set(by) | set(prob_by)):
        entry = {"name": c.forks.names.get(f, f)}
        for label, rows, count in (("recent", by_win.get((g, f), []), lambda x: weighted(x, known)), ("all", by.get((g, f), []), summary)):
            if not rows:
                continue
            entry[label] = {"any": count(rows)}
            for maker in GPUS:
                sub = [r for r in rows if r["gpu"] == maker]
                if sub:
                    entry[label][maker] = count(sub)
        kb = known.get(f)
        last = [r for r in by_win.get((g, f), []) if kb and r["bkey"] == kb[0]]
        if last:
            entry["latest"] = {"build": build_text(kb[0]), "n": len(last), "good": sum(r["out"] == "good" for r in last)}
        pl = prob_by.get((g, f), [])
        if pl:
            entry["problems"] = {"open": sum(p["open"] for p in pl), "openRecent": sum(p["open"] and bool(p["date"]) and p["date"] >= since_p for p in pl),
                                 "fixed": sum(not p["open"] for p in pl)}
            for maker in GPUS:
                k = sum(p["open"] and p["gpu"] == maker for p in pl)
                if k:
                    entry["problems"][maker] = k
        game = out_games.setdefault(g, {"name": names[g]["name"] if g in names else c.games.others.get(g, g),
                                        "ids": names[g].get("ids", []) if g in names else [], "forks": {}})
        game["forks"][f] = entry

    doc = {"every": 2, "method": "builds", "recentDays": MAX_DAYS, "buildDecay": BUILD_DECAY, "minReports": MIN_EFFECTIVE,
           "worksLow": WORKS_LOW, "failsHigh": FAILS_HIGH, "sources": sources, "games": out_games}
    old = json.loads(OUT.read_text(encoding="utf-8")) if OUT.exists() else {}
    # The date only changes with the numbers, so that a run with nothing new writes nothing.
    doc_cmp = {k: v for k, v in old.items() if k != "generated"}
    doc["generated"] = old.get("generated") if doc_cmp == doc else NOW.strftime("%Y-%m-%dT%H:%MZ")
    OUT.write_text(json.dumps(doc, ensure_ascii=False, indent=1, sort_keys=False) + "\n", encoding="utf-8")
    if ok:
        save_state(st)
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as fh:
            fh.write(f"full={'true' if full else 'false'}\n")
    used = sum(s.get("used", 0) for s in sources.values())
    print(f"{'full' if full else 'new only'}: {sum(REQUESTS.values())} requests {dict(REQUESTS)}; "
          f"{len(reports)} reports kept, {len(problems)} problems, {len(out_games)} games, sources used: {used}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
