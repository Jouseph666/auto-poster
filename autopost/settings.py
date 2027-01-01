"""All settings and limits in one place. Links to the official platform pages are listed in the README."""
import os
from pathlib import Path

# Your posting folder. Set AUTOPOST_FOLDER, or pass the folder as an argument to Check.cmd.
FOLDER = Path(os.environ.get("AUTOPOST_FOLDER", "Ready to post"))

# Folders inside FOLDER that are never opened.
CLOSED = ("Already posted", "Needs repair", "Old versions")

# YouTube
TITLE_MAX = 100
DESCRIPTION_MAX = 5000
SHORT_SECONDS_MAX = 180

# Instagram
CAPTION_MAX = 2200
HASHTAGS_MAX = 5
SECONDS_MIN = 3
SECONDS_MAX = 15 * 60
BYTES_MAX = 300 * 1000 * 1000
WIDTH_MAX = 1920
FPS_MIN, FPS_MAX = 23, 60
CODECS = ("h264", "hevc")

# Below this loudness a video counts as silent. Your films reach about -2, a video without any sound -91.
SILENT_BELOW_DB = -60

# A day further away than this may be a wrong year in the folder name.
FAR_DAYS = 30

# Your answers to YouTube's questions, given on 29 December 2026. Category 22 is "People & Blogs".
# None would mean: not answered yet, so nothing can be sent.
YOUTUBE = dict(kids=False, ai=False, advert=False, category="22", language="en", notify=True)

# Name of the Google login in the credential store of Windows.
VAULT = "auto-posting-google"
# What was sent. The folder "private" never goes into git.
MEMORY = Path(__file__).parent.parent / "private" / "memory.db"
