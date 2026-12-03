"""Tests of stats.py without the network: every source answers from the data below.

Run: python tools/test_stats.py
"""
import json
import os
import sys
import tempfile
import unittest
import urllib.parse
from datetime import datetime, timedelta, timezone
from email.message import Message
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import stats  # noqa: E402

NOW = datetime(2026, 12, 3, 10, 17, tzinfo=timezone.utc)


def at(days):
    return (NOW - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ")


def headers(**kw):
    m = Message()
    for k, v in kw.items():
        m[k] = v
    return m


class Web:
    """The sources, as lists that a test can change between two runs."""

    def __init__(self):
        self.lichii = []          # newest first
        self.wiki = "| Game Title | a | b | c | d |\n|--|--|--|--|--|\n| Mario Kart World | x | [![]][Playable] | 2026-11-20 | y |\n"
        self.votes = []           # rows of votes.json
        self.calls = []

    def fetch(self, url, etag=None):
        self.calls.append(url)
        u = urllib.parse.urlsplit(url)
        q = dict(urllib.parse.parse_qsl(u.query))
        if u.hostname == "lichii.zortos.me":
            page, per = int(q["page"]), 15
            rows = self.lichii[(page - 1) * per: page * per]
            body = {"reports": rows, "pageCount": max(1, -(-len(self.lichii) // per)), "total": len(self.lichii)}
            return 200, headers(), json.dumps(body)
        if u.hostname == "raw.githubusercontent.com":
            if "wiki" in url:
                tag = f'"{hash(self.wiki)}"'
                return (304, headers(ETag=tag), None) if etag == tag else (200, headers(ETag=tag), self.wiki)
            return 200, headers(), json.dumps({"reports": []})
        if u.hostname == "nx2-vote.nx2-launcher.workers.dev":
            return 200, headers(), json.dumps({"v": 1, "rows": self.votes})
        return 200, headers(), "[]"


def lichii(n, game="Mario Kart World", outcome="Playable", build="Lichii build 457", name="Anonymous", days=1, gpu="RTX 4070", os_name="Windows 11"):
    return {"id": f"id-{n}", "gameTitle": game, "outcome": outcome, "build": build, "name": name, "gpu": gpu, "os": os_name, "createdAt": at(days)}


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.web = Web()
        self.saved = (stats.fetch, stats.OUT, stats.NOW, os.environ.get("STATE_DIR"), os.environ.get("FULL"), os.environ.get("STATE_KEY"))
        stats.fetch = self.web.fetch
        stats.OUT = Path(self.tmp.name) / "stats.json"
        stats.NOW = NOW
        os.environ["STATE_DIR"] = self.tmp.name
        os.environ.pop("FULL", None)
        os.environ.pop("STATE_KEY", None)

    def tearDown(self):
        stats.fetch, stats.OUT, stats.NOW = self.saved[:3]
        for k, v in zip(("STATE_DIR", "FULL", "STATE_KEY"), self.saved[3:]):
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        self.tmp.cleanup()

    def run_stats(self, full=False):
        os.environ["FULL"] = "1" if full else ""
        self.web.calls = []
        stats.REQUESTS.clear()
        self.assertEqual(stats.main(), 0)
        doc = json.loads(stats.OUT.read_text(encoding="utf-8"))
        doc.pop("generated")
        return doc


class Reading(Base):
    def test_new_only_gives_the_same_numbers_as_reading_everything(self):
        self.web.lichii = [lichii(i, name=f"p{i}") for i in range(40)]
        self.run_stats(full=True)
        self.web.lichii = [lichii(100 + i, name=f"q{i}", outcome="Unplayable") for i in range(3)] + self.web.lichii
        new_only = self.run_stats()
        self.assertEqual(sum("lichii" in u for u in self.web.calls), 1, "one page of Lichii holds a known report")
        self.assertEqual(new_only, self.run_stats(full=True))

    def test_anonymous_players_are_not_one_person(self):
        self.web.lichii = [lichii(i) for i in range(6)]
        doc = self.run_stats(full=True)
        self.assertEqual(sum(sum(c[5:]) for c in doc["games"]["mario-kart-world"]["cells"] if c[0] == "lichii"), 6)

    def test_a_file_that_did_not_change_is_not_read_again(self):
        self.run_stats(full=True)
        self.run_stats()
        self.assertEqual(self.run_stats()["sources"]["eg-wiki"]["used"], 1)

    def test_many_new_pages_read_the_source_in_full(self):
        self.web.lichii = [lichii(i, name=f"p{i}") for i in range(5)]
        self.run_stats(full=True)
        self.web.lichii = [lichii(100 + i, name=f"q{i}") for i in range(15 * 6)] + self.web.lichii
        doc = self.run_stats()
        self.assertEqual(doc["sources"]["lichii-site"]["read"], 95)

    def test_the_state_keeps_no_text_and_no_name(self):
        self.web.lichii = [lichii(1, name="SomePlayerName", build="Lichii secret-build")]
        self.run_stats(full=True)
        state = (Path(self.tmp.name) / "stats-state.json").read_text(encoding="utf-8")
        for word in ("SomePlayerName", "secret-build", "id-1"):
            self.assertNotIn(word, state)

    def test_a_lost_or_old_state_reads_everything_again(self):
        self.run_stats(full=True)
        p = Path(self.tmp.name) / "stats-state.json"
        p.write_text("{not json", encoding="utf-8")
        self.assertEqual(stats.load_state(), {})
        p.write_text(json.dumps({"v": stats.STATE_V, "rules": "other", "fullAt": at(0)}), encoding="utf-8")
        self.assertEqual(stats.load_state(), {})

    def test_the_full_read_happens_once_a_day_from_3_am(self):
        yesterday = {"fullAt": "2026-12-02T04:17:00Z"}
        for hour, full in ((2, False), (4, True), (6, True)):
            stats.NOW = NOW.replace(hour=hour)
            self.assertEqual(stats.want_full(yesterday), full)
        stats.NOW = NOW.replace(hour=6)
        self.assertFalse(stats.want_full({"fullAt": "2026-12-03T04:17:00Z"}))


class Counting(Base):
    def test_one_count_per_game_emulator_build_card_and_system(self):
        self.web.lichii = [lichii(1, name="a"), lichii(2, name="b"), lichii(3, name="c", outcome="Runs", gpu="Radeon RX 7800", os_name="SteamOS"),
                           lichii(4, name="d", build="nightly", outcome="Unplayable", days=3), lichii(5, name="e", build="Lichii build 450")]
        doc = self.run_stats(full=True)
        cells = doc["games"]["mario-kart-world"]["cells"]
        self.assertIn(["lichii", "457", "NVIDIA", "Windows", "", 2, 0, 0], cells)
        self.assertIn(["lichii", "457", "AMD", "Linux", "", 0, 1, 0], cells)
        self.assertIn(["lichii", "", "NVIDIA", "Windows", "2026-11-30", 0, 0, 1], cells)   # no build: its day instead
        self.assertEqual(doc["emulators"]["lichii"]["builds"], ["457"])                 # seen in 2 reports at least
        self.assertIn("https://github.com/zortos293/lichii", doc["emulators"]["lichii"]["repos"])
        self.assertEqual(set(doc["method"]), {"buildDecay", "ageStep", "minReports", "worksLow", "failsHigh"})

    def test_reports_older_than_the_window_are_left_out(self):
        self.web.lichii = [lichii(1, name="a", days=61), lichii(2, name="b", days=59)]
        doc = self.run_stats(full=True)
        self.assertEqual(sum(sum(c[5:]) for c in doc["games"]["mario-kart-world"]["cells"] if c[0] == "lichii"), 1)

    def test_versions_order_like_builds(self):
        self.assertEqual(stats.build_key("Lichii build 457"), (457,))
        self.assertEqual(stats.build_key("Fritchii v5.8.4"), (5, 8, 4))
        self.assertGreater(stats.build_key("v5.10.0"), stats.build_key("v5.9.2"))
        self.assertIsNone(stats.build_key("nightly"))
        self.assertEqual(stats.build_key("daily-20261109"), (20261109,))
        self.assertGreater(stats.build_key("Eglantine nightly 20261120"), stats.build_key("daily-20261109"))

    def test_systems(self):
        for text, want in (("Windows 11 Version 26H2", "Windows"), ("CachyOS", "Linux"), ("SteamOS", "Linux"), ("Android 14", "Android"), ("macOS 15", "macOS"), ("", "")):
            self.assertEqual(stats.os_of(text), want)

    def test_votes_count_with_their_build_and_hardware(self):
        self.web.votes = [["0100F8F0000A2000", "Some game", "lichii", "457", "NVIDIA", "Windows", "2026-12-02", 3, 1, 0],
                          ["", "Mario Kart World", "fritchii", "v5.8.4", "AMD", "Linux", "2026-12-01", 0, 0, 2],
                          ["", "Mario Kart World", "not-an-emulator", "1", "AMD", "Linux", "2026-12-01", 5, 0, 0]]
        doc = self.run_stats(full=True)
        cells = doc["games"]["mario-kart-world"]["cells"]
        self.assertIn(["fritchii", "5.8.4", "AMD", "Linux", "", 0, 0, 2], cells)
        self.assertFalse([c for c in cells if c[0] == "not-an-emulator"])
        self.assertIn(["lichii", "457", "NVIDIA", "Windows", "", 3, 1, 0], doc["games"]["some-game"]["cells"])
        self.assertEqual(doc["sources"]["nx2-votes"]["used"], 6)

    def test_reports_that_tie_have_the_same_winner_in_any_order(self):
        self.web.lichii = [lichii(1, name="same", outcome="Playable"), lichii(2, name="same", outcome="Unplayable")]
        a = self.run_stats(full=True)
        self.web.lichii.reverse()
        self.assertEqual(a, self.run_stats(full=True))


if __name__ == "__main__":
    unittest.main(verbosity=1)
