#!/usr/bin/env python3
"""Reads every source of reports, puts them in one shape, and counts them: per game, per emulator, per graphics card maker.

Writes data/stats.json. Only numbers are kept: no text, name or link of a report leaves its source.
A share of good results is given with its 95 % range (Wilson): a verdict is only written when the range is narrow enough.
Run several times a day by .github/workflows/daily.yml.
"""
import hashlib
import json
import math
import os
import re
import ssl
import sys
import unicodedata
import urllib.error
import urllib.request
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "stats.json"
CTX = ssl.create_default_context(cafile=os.environ.get("SSL_CERT_FILE") or None)
NOW = datetime.now(timezone.utc)
RECENT_DAYS = 21
MIN_REPORTS = 5          # below this, no verdict
WORKS_LOW = 0.60         # the low end of the range of good results must reach this for "works"
FAILS_HIGH = 0.35        # the high end must stay under this for "does not work"
GPUS = ("NVIDIA", "AMD", "Intel", "Apple")


# --- Reading ---
def get(url, kind="json"):
    headers = {"User-Agent": "nx2-compat", "Accept": "application/vnd.github+json" if "api.github.com" in url else "*/*"}
    token = os.environ.get("GITHUB_TOKEN")
    if token and url.startswith("https://api.github.com/"):
        headers["Authorization"] = f"Bearer {token}"
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=40, context=CTX) as r:
            body = r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return None
        raise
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


def day(s):
    try:
        return datetime.fromisoformat(str(s).replace("Z", "+00:00")).astimezone(timezone.utc)
    except ValueError:
        return None


def who(*parts):
    """A key to count one report per person, never written anywhere."""
    return hashlib.sha256("|".join(str(p or "").lower() for p in parts).encode()).hexdigest()[:16]


OUTCOME = {"perfect": "good", "playable": "good", "runs": "mid", "ingame": "mid", "loads": "bad", "intro": "bad",
           "loadable": "bad", "nothing": "bad", "unplayable": "bad"}


def outcome_of(text):
    f = f" {fold(text)} "
    for word in ("unplayable", "perfect", "playable", "runs", "ingame", "loads", "intro", "nothing"):
        if f" {word} " in f:
            return OUTCOME[word]
    return None


# --- Sources: each gives reports {game, fork, build, gpu, out, date, who} and problems ---
def src_lichii(games, forks):
    first = get("https://lichii.zortos.me/api/reports?page=1") or {}
    pages = min(int(first.get("pageCount") or 1), 200)
    rows = list(first.get("reports") or [])
    for p in range(2, pages + 1):
        rows += (get(f"https://lichii.zortos.me/api/reports?page={p}") or {}).get("reports") or []
    out = []
    for r in rows:
        build = r.get("build") or ""
        out.append({"game": games.find_or_add(r.get("gameTitle")), "fork": forks.find(build) or "lichii", "build": build,
                    "gpu": gpu_maker(r.get("gpu")), "out": OUTCOME.get(str(r.get("outcome", "")).lower()),
                    "date": day(r.get("createdAt")), "who": who("lichii", r.get("name") or r.get("handle") or r.get("id"))})
    return out, []


def src_here(games, forks):
    rows = get("https://api.github.com/repos/tom-tour/forkbay-compat/issues?labels=report&state=all&per_page=100") or []
    out = []
    for i in rows:
        if i.get("pull_request") or any(l["name"] in ("invalid", "spam") for l in i.get("labels", [])):
            continue
        f = form_fields(i.get("body"))
        out.append({"game": games.find(f.get("game", ""), f.get("program id", "")) or games.find_or_add(f.get("game")),
                    "fork": forks.find(f.get("emulator", "")), "build": f.get("emulator build", ""),
                    "gpu": gpu_maker(f.get("graphics card")), "out": outcome_of(f.get("result", "")),
                    "date": day(i.get("created_at")), "who": who("gh", i["user"]["login"])})
    return out, []


def src_eglantine_wiki(games, forks):
    md = get("https://raw.githubusercontent.com/wiki/Eglantine-Community/Eglantine/Game-Compatibility.md", "text") or ""
    out, inside = [], False
    for line in md.splitlines():
        l = line.strip()
        if not l.startswith("|"):
            inside = inside and not l
            continue
        c = [x.strip() for x in l.strip("|").split("|")]
        if c[0] == "Game Title":
            inside = True
            continue
        if not inside or len(c) < 5 or c[0].startswith((":--", "--")):
            continue
        badge = (re.search(r"\]\[(\w+)\]", c[2]) or [None, ""])[1]
        d = re.search(r"\d{4}-\d{2}-\d{2}", c[3])
        out.append({"game": games.find(c[0]), "fork": "eglantine", "build": c[3], "gpu": "", "out": OUTCOME.get(badge.lower()),
                    "date": day(d.group(0) + "T00:00:00Z") if d else None, "who": who("wiki", c[0])})
    return out, []


def src_wichforks(games, forks):
    doc = get("https://raw.githubusercontent.com/riyadhHDA/wichforks/main/data/performance-reports.json") or {}
    year = (re.search(r"\d{4}", str(doc.get("generated", ""))) or [str(NOW.year)])[0]
    out = []
    for r in doc.get("reports", []):
        perf = str(r.get("performance", ""))
        res = outcome_of(perf)
        if not res and re.search(r"crash|infinite loading|black screen|won.?t boot|does not boot", perf, re.I):
            res = "bad"
        if not res and isinstance(r.get("fps_mid"), (int, float)):
            # The FPS a player measured: most of these games aim at 30 or 60.
            res = "good" if r["fps_mid"] >= 28 else "mid" if r["fps_mid"] >= 18 else "bad"
        fam = str(r.get("build_family", ""))
        fork = None if fam in ("Unspecified", "") else forks.find(fam) or forks.find(r.get("build", ""))
        when = None
        if re.match(r"^\d{1,2} [A-Za-z]{3}", str(r.get("date", ""))):
            try:
                when = datetime.strptime(f"{r['date'][:6].strip()} {year}", "%d %b %Y").replace(tzinfo=timezone.utc)
            except ValueError:
                when = None
        out.append({"game": games.find(r.get("game", "")) or games.find_or_add(r.get("game")), "fork": fork,
                    "build": r.get("build", ""), "gpu": gpu_maker(r.get("gpu_vendor") or r.get("gpu")), "out": res,
                    "date": when, "who": who("wf", r.get("source"), r.get("gpu"), r.get("cpu"), r.get("game"))})
    return out, []


def issues(url_list, games, forks, default_fork, search=False):
    problems = []
    for url in url_list:
        for page in range(1, 6):
            doc = get(f"{url}&per_page=100&page={page}")
            rows = (doc or {}).get("items", []) if search else (doc or [])
            for i in rows:
                if i.get("pull_request"):
                    continue
                f = form_fields(i.get("body"))
                name = f.get("game", "")
                g = None if re.search(r"other|not listed", name, re.I) else games.find(name)
                g = g or games.find(i.get("title", "")) or games.find((f.get("steps to reproduce") or "")[:300])
                if not g:
                    continue
                problems.append({"game": g, "fork": forks.find(f.get("emulator", "")) or default_fork,
                                 "gpu": gpu_maker(f.get("graphics card")), "open": i.get("state") == "open",
                                 "date": day(i.get("created_at"))})
            if len(rows) < 100:
                break
    return [], problems


# The game labels of Banana Native's tracker.
LABEL_GAMES = {"dkb": "Donkey Kong Bananza", "mkw": "Mario Kart World", "oot": "Ocarina of Time", "pokopia": "Pokemon Pokopia",
               "splatoon": "Splatoon Raiders", "starfox": "Star Fox", "wonder": "Super Mario Bros. Wonder",
               "fire-emblem": "Fire Emblem Fortune's Weave", "mario-tennis": "Mario Tennis Fever"}


def forgejo_issues(base, repo, games, forks, fork):
    """Problems from a Forgejo tracker (git.eden-emu.dev): the game from its label, its title or its form."""
    problems = []
    for page in range(1, 21):
        rows = get(f"{base}/api/v1/repos/{repo}/issues?state=all&type=issues&limit=50&page={page}") or []
        for i in rows:
            labels = [l["name"] for l in i.get("labels") or []]
            if any(re.search(r"game-request|feature|question|duplicate|invalid", l) for l in labels):
                continue
            g = next((games.find(LABEL_GAMES[l[5:]]) for l in labels if l.startswith("game/") and l[5:] in LABEL_GAMES), None)
            f = form_fields(i.get("body"))
            g = g or games.find(i.get("title", ""), f.get("game title id and version", "")) or games.find(f.get("game", ""))
            if not g:
                continue
            problems.append({"game": g, "fork": fork, "gpu": gpu_maker(f.get("system configuration") or f.get("gpu driver")),
                             "open": i.get("state") == "open", "date": day(i.get("created_at"))})
        if len(rows) < 50:
            break
    return [], problems


def github_issues(repo, games, forks, fork, skip_title=r"^fork scan"):
    """Problems from a GitHub tracker without game labels: the game from the title or the form."""
    problems = []
    for page in range(1, 6):
        rows = get(f"https://api.github.com/repos/{repo}/issues?state=all&per_page=100&page={page}") or []
        for i in rows:
            if i.get("pull_request") or re.search(skip_title, i.get("title", ""), re.I):
                continue
            f = form_fields(i.get("body"))
            g = games.find(i.get("title", "")) or games.find(f.get("game", ""))
            if not g:
                continue
            problems.append({"game": g, "fork": fork, "gpu": gpu_maker(f.get("system configuration") or f.get("graphics card")),
                             "open": i.get("state") == "open", "date": day(i.get("created_at"))})
        if len(rows) < 100:
            break
    return [], problems


SOURCES = [
    ("lichii-site", "Lichii report site", "https://lichii.zortos.me/reports", src_lichii),
    ("here", "Players (NX2 Compat)", "https://github.com/tom-tour/forkbay-compat/issues?q=label%3Areport", src_here),
    ("eg-wiki", "Eglantine wiki", "https://github.com/Eglantine-Community/Eglantine/wiki/Game-Compatibility", src_eglantine_wiki),
    ("wf-reports", "wichforks reports", "https://github.com/riyadhHDA/wichforks", src_wichforks),
    ("eg-issues", "Eglantine issues", "https://github.com/Eglantine-Community/Eglantine/issues",
     lambda g, f: issues([f"https://api.github.com/repos/Eglantine-Community/Eglantine/issues?labels={l}&state=all" for l in ("game-bug", "game-support")], g, f, "eglantine")),
    ("li-issues", "Lichii issues", "https://github.com/zortos293/Lichii/issues",
     lambda g, f: issues(["https://api.github.com/search/issues?q=" + urllib.request.quote('repo:zortos293/Lichii is:issue "[GBug]" in:title') + "&sort=created&order=desc"], g, f, "lichii", search=True)),
    ("or-issues", "Orchid issues", "https://github.com/MythosOfs/Orchid/issues",
     lambda g, f: github_issues("MythosOfs/Orchid", g, f, "orchid")),
    ("bn-issues", "Banana Native issues", "https://git.eden-emu.dev/Wick3dPhant0m/BananaNative/issues",
     lambda g, f: forgejo_issues("https://git.eden-emu.dev", "Wick3dPhant0m/BananaNative", g, f, "banana-native")),
    ("pd-issues", "PokeDinner issues", "https://git.eden-emu.dev/Franseven/PokeDinner-a-Eglantine-Fork/issues",
     lambda g, f: forgejo_issues("https://git.eden-emu.dev", "Franseven/PokeDinner-a-Eglantine-Fork", g, f, "pokedinner")),
]


# --- Counting ---
def wilson(k, n, z=1.96):
    if not n:
        return 0.0, 0.0
    p, d = k / n, 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return max(0.0, c - h), min(1.0, c + h)


def summary(rows):
    n = len(rows)
    good = sum(r["out"] == "good" for r in rows)
    mid = sum(r["out"] == "mid" for r in rows)
    lo, hi = wilson(good, n)
    verdict = "works" if n >= MIN_REPORTS and lo >= WORKS_LOW else "fails" if n >= MIN_REPORTS and hi <= FAILS_HIGH else "unsure"
    builds = sorted({b for b in (build_number(r["build"]) for r in rows) if b is not None})
    srcs = defaultdict(int)
    for r in rows:
        srcs[r["src"]] += 1
    last = max((r["date"] for r in rows if r["date"]), default=None)
    out = {"n": n, "good": good, "mid": mid, "bad": n - good - mid, "low": round(lo, 3), "high": round(hi, 3), "verdict": verdict,
           "sources": dict(sorted(srcs.items())), "last": last.strftime("%Y-%m-%d") if last else None}
    if builds:
        out["builds"] = [builds[0], builds[-1]]
    return out


def main():
    games, forks = Games(), Forks()
    reports, problems, sources = [], [], {}
    for sid, name, url, read in SOURCES:
        try:
            rep, prob = read(games, forks)
            for r in rep:
                r["src"] = sid
            usable = [r for r in rep if r["game"] and r["fork"] and r["out"]]
            reports += usable
            problems += prob
            sources[sid] = {"name": name, "url": url, "read": len(rep) + len(prob), "used": len(usable) + len(prob)}
        except Exception as e:  # one source that fails does not stop the others; the page says it
            print(f"{sid}: {e}", file=sys.stderr)
            sources[sid] = {"name": name, "url": url, "error": True}

    # One report per person, game, emulator and build: the latest one.
    latest = {}
    for r in sorted(reports, key=lambda r: r["date"] or datetime.min.replace(tzinfo=timezone.utc)):
        latest[(r["src"], r["who"], r["game"], r["fork"], build_number(r["build"]) or fold(r["build"]))] = r
    reports = list(latest.values())

    since = NOW - timedelta(days=RECENT_DAYS)
    by = defaultdict(list)
    for r in reports:
        by[(r["game"], r["fork"])].append(r)
    prob_by = defaultdict(list)
    for p in problems:
        prob_by[(p["game"], p["fork"])].append(p)

    out_games = {}
    names = {g["slug"]: g for g in games.list}
    for (g, f) in sorted(set(by) | set(prob_by)):
        rows = by.get((g, f), [])
        entry = {"name": forks.names.get(f, f)}
        for label, part in (("recent", [r for r in rows if r["date"] and r["date"] >= since]), ("all", rows)):
            if not part:
                continue
            entry[label] = {"any": summary(part)}
            for maker in GPUS:
                sub = [r for r in part if r["gpu"] == maker]
                if sub:
                    entry[label][maker] = summary(sub)
        pl = prob_by.get((g, f), [])
        if pl:
            entry["problems"] = {"open": sum(p["open"] for p in pl), "openRecent": sum(p["open"] and p["date"] and p["date"] >= since for p in pl),
                                 "fixed": sum(not p["open"] for p in pl)}
            for maker in GPUS:
                k = sum(p["open"] and p["gpu"] == maker for p in pl)
                if k:
                    entry["problems"][maker] = k
        game = out_games.setdefault(g, {"name": names[g]["name"] if g in names else games.others.get(g, g),
                                        "ids": names[g].get("ids", []) if g in names else [], "forks": {}})
        game["forks"][f] = entry

    doc = {"every": 6, "recentDays": RECENT_DAYS, "minReports": MIN_REPORTS, "worksLow": WORKS_LOW, "failsHigh": FAILS_HIGH,
           "sources": sources, "games": out_games}
    old = json.loads(OUT.read_text(encoding="utf-8")) if OUT.exists() else {}
    # The date only changes with the numbers, so that a run with nothing new writes nothing.
    doc_cmp = {k: v for k, v in old.items() if k != "generated"}
    doc["generated"] = old.get("generated") if doc_cmp == doc else NOW.strftime("%Y-%m-%dT%H:%MZ")
    OUT.write_text(json.dumps(doc, ensure_ascii=False, indent=1, sort_keys=False) + "\n", encoding="utf-8")
    used = sum(s.get("used", 0) for s in sources.values())
    print(f"{len(reports)} reports kept, {len(problems)} problems, {len(out_games)} games, sources used: {used}")
    return 1 if all(s.get("error") for s in sources.values()) else 0


if __name__ == "__main__":
    sys.exit(main())
