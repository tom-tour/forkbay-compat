#!/usr/bin/env python3
"""Reads, for every project of data/projects-list.json, when its code and its builds last changed.

Writes data/projects.json. Only dates and facts about the projects are kept: nothing of their content.
Run every day by .github/workflows/daily.yml; GITHUB_TOKEN raises GitHub's limit to 1000 requests per hour.
"""
import json
import os
import ssl
import sys
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LIST = ROOT / "data" / "projects-list.json"
OUT = ROOT / "data" / "projects.json"
# SSL_CERT_FILE picks the certificates instead of the system ones, where those cannot be read.
CTX = ssl.create_default_context(cafile=os.environ.get("SSL_CERT_FILE") or None)


def get(url):
    headers = {"User-Agent": "nx2-compat", "Accept": "application/json"}
    token = os.environ.get("GITHUB_TOKEN")
    if token and url.startswith("https://api.github.com/"):
        headers["Authorization"] = f"Bearer {token}"
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=30, context=CTX) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return None
        raise


def day(s):
    """The UTC date of an ISO time, or None."""
    if not s:
        return None
    return datetime.fromisoformat(s.replace("Z", "+00:00")).astimezone(timezone.utc).strftime("%Y-%m-%d")


def github(repo):
    info = get(f"https://api.github.com/repos/{repo}")
    if info is None:
        return {"gone": True}
    commits = get(f"https://api.github.com/repos/{repo}/commits?per_page=1&sha={info['default_branch']}") or []
    releases = get(f"https://api.github.com/repos/{repo}/releases?per_page=1") or []
    out = {
        "url": info["html_url"],
        "archived": info["archived"],
        "lastCommit": day(commits[0]["commit"]["committer"]["date"]) if commits else None,
        "lastRelease": day(releases[0]["published_at"]) if releases else None,
        "release": releases[0]["tag_name"] if releases else None,
    }
    if info["full_name"].lower() != repo.lower():
        out["movedTo"] = info["full_name"]
    return out


def gitea(base, repo):
    """Forgejo and Gitea answer the same API."""
    info = get(f"{base}/api/v1/repos/{repo}")
    if info is None:
        return {"gone": True}
    commits = get(f"{base}/api/v1/repos/{repo}/commits?sha={info['default_branch']}&limit=1&stat=false&verification=false&files=false") or []
    releases = get(f"{base}/api/v1/repos/{repo}/releases?limit=1") or []
    out = {
        "url": info["html_url"],
        "archived": info["archived"],
        "lastCommit": day(commits[0]["created"]) if commits else None,
        "lastRelease": day(releases[0]["published_at"]) if releases else None,
        "release": releases[0]["tag_name"] if releases else None,
    }
    if info["full_name"].lower() != repo.lower():
        out["movedTo"] = info["full_name"]
    return out


def main():
    listed = json.loads(LIST.read_text(encoding="utf-8"))["projects"]
    old = {}
    if OUT.exists():
        old = {p["id"]: p for p in json.loads(OUT.read_text(encoding="utf-8")).get("projects", [])}
    projects, failed = [], 0
    for p in listed:
        try:
            live = github(p["repo"]) if p["host"] == "github" else gitea(p["host"], p["repo"])
        except Exception as e:  # one project that does not answer keeps its last values
            print(f"{p['id']}: {e}", file=sys.stderr)
            failed += 1
            live = {k: v for k, v in old.get(p["id"], {}).items() if k not in p}
            live["unreachable"] = True
        projects.append({**p, **live})

    sources = {}
    try:
        wf = get("https://api.github.com/repos/riyadhHDA/wichforks/commits?per_page=1&path=README.md") or []
        sources["wichforks"] = {"updated": day(wf[0]["commit"]["committer"]["date"]) if wf else None}
    except Exception as e:
        print(f"wichforks: {e}", file=sys.stderr)
    try:
        s2e = get("https://switch2e.com/directory.json") or {}
        sources["switch2e"] = {"reviewed": max(filter(None, [s2e.get("sourceReviewed"), s2e.get("toolsReviewed")]), default=None)}
    except Exception as e:
        print(f"switch2e: {e}", file=sys.stderr)

    doc = {"checked": datetime.now(timezone.utc).strftime("%Y-%m-%d"), "sources": sources, "projects": projects}
    OUT.write_text(json.dumps(doc, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"{len(projects)} projects, {failed} not reachable")
    return 1 if failed == len(listed) else 0


if __name__ == "__main__":
    sys.exit(main())
