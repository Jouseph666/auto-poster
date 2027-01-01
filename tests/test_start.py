"""Starts the check like you do, and proves its promise: it sends nothing and changes nothing."""
import hashlib
import os
import subprocess
import sys
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path

from tests.helpers import clip, text

PROJECT = Path(__file__).parent.parent
# Runs a program and ends it with code 9 at the first network call or the first change to a file.
GUARD = """
import os, runpy, sys
CHANGES = ("os.remove", "os.rename", "os.mkdir", "os.rmdir", "os.truncate", "os.utime", "os.chmod", "os.link", "os.symlink")
def guard(event, args):
    writes = event == "open" and isinstance(args[0], str) and (
        set(args[1] or "") & set("wax+") or (args[2] or 0) & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_APPEND))
    if event.startswith("socket.") or writes or event in CHANGES:
        os.write(2, f"FORBIDDEN: {event} {args}".encode())
        os._exit(9)
program = sys.argv.pop(1)
sys.addaudithook(guard)
if program == "check":
    runpy.run_module("autopost.check", run_name="__main__")
else:
    exec(program)
"""


def start(*command, cwd=PROJECT, **more):
    return subprocess.run(command, cwd=cwd, capture_output=True, text=True, encoding="utf-8",
                          stdin=subprocess.DEVNULL, **more)


def state(root):
    return {str(p.relative_to(root)): (p.stat().st_size, p.stat().st_mtime_ns, hashlib.sha256(p.read_bytes()).hexdigest())
            for p in root.rglob("*") if p.is_file()}


class Start(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / "Ready to post"
        day = self.root / f"{date.today() + timedelta(days=1)}"
        day.mkdir(parents=True)
        clip(day / "film.mp4")
        (day / "film.txt").write_text(text(title="Légal's house 🏠"), "utf-8")

    def guarded(self, program, *arguments):
        return start(sys.executable, "-B", "-X", "utf8", "-c", GUARD, program, *arguments)

    def test_check_sends_nothing_and_changes_nothing(self):
        before = state(self.root)
        done = self.guarded("check", str(self.root))
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        self.assertIn("Ready: YouTube 1, Instagram 1.", done.stdout)
        self.assertEqual(state(self.root), before)

    def test_the_guard_really_catches_sending_and_changing(self):
        file = str(self.root / "new.txt")
        for program in ("import socket; socket.create_connection(('127.0.0.1', 9))",
                        "import urllib.request; urllib.request.urlopen('http://127.0.0.1:9')",
                        f"open({file!r}, 'w')", f"import os; os.mkdir({file!r})"):
            with self.subTest(program):
                self.assertEqual(self.guarded(program).returncode, 9)

    def test_double_click_file_works_from_anywhere_and_shows_every_sign(self):
        done = start("cmd", "/c", str(PROJECT / "Check.cmd"), str(self.root), cwd=tempfile.gettempdir())
        self.assertIn("Légal's house 🏠", done.stdout)
        self.assertIn("Ready: YouTube 1, Instagram 1.", done.stdout)

    def test_missing_folder_is_said_in_one_sentence(self):
        done = start(sys.executable, "-B", "-X", "utf8", "-m", "autopost.check", str(self.root / "not there"))
        self.assertEqual((done.returncode, done.stderr), (1, ""))
        self.assertIn("not there", done.stdout)

    def test_missing_video_program_is_said_in_one_sentence(self):
        done = start(sys.executable, "-B", "-X", "utf8", "-m", "autopost.check", str(self.root),
                     env={**os.environ, "PATH": ""})
        self.assertEqual((done.returncode, done.stderr), (1, ""))
        self.assertIn("ffprobe", done.stdout)


if __name__ == "__main__":
    unittest.main()
