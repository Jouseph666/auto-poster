"""Reads the posting folder: day folders, videos and their text files. Changes nothing."""
import re
from dataclasses import dataclass, field
from datetime import date, datetime, time
from pathlib import Path

from autopost import settings

PLATFORMS = ("YouTube", "Instagram")
# Heading in the text file -> the platform that needs the text below it.
HEADINGS = {
    "TITLE": "YouTube",
    "YOUTUBE SHORTS: DESCRIPTION": "YouTube",
    "INSTAGRAM: CAPTION": "Instagram",
    "TIKTOK: CAPTION": None,
}
POST_AT = re.compile(r"post at\s*:?\s*((?:youtube|instagram|\d).*)?", re.IGNORECASE)
TIME = re.compile(r"(?:(youtube|instagram)\s*:?\s*)?(\d{1,2}):(\d\d)", re.IGNORECASE)
SYSTEM_FILES = ("desktop.ini", "thumbs.db")


@dataclass
class Finding:
    kind: str
    text: str
    platform: str = ""   # empty: counts for both platforms
    stops: bool = True   # False: only a hint, the video can still be posted


@dataclass
class Post:
    day: date
    name: str
    video: Path | None = None
    title: str = ""
    description: str = ""
    caption: str = ""
    times: dict[str, datetime] = field(default_factory=dict)
    findings: list[Finding] = field(default_factory=list)

    def add(self, kind, text, platform="", stops=True):
        self.findings.append(Finding(kind, text, platform, stops))


@dataclass
class Folder:
    posts: list[Post] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    closed: list[str] = field(default_factory=list)


def split(content: str) -> dict[str, list[str]]:
    """Heading -> the texts below it. More than one text means the heading is there twice."""
    blocks = {}
    lines = None
    for line in content.splitlines():
        heading, rest = line.strip(), ""
        if at := POST_AT.fullmatch(heading):
            heading, rest = "POST AT", at[1] or ""
        if heading == "POST AT" or heading in HEADINGS:
            lines = [rest]
            blocks.setdefault(heading, []).append(lines)
        elif lines is not None:
            lines.append(line)
    return {heading: ["\n".join(b).strip() for b in found] for heading, found in blocks.items()}


def read_text(post: Post, path: Path) -> None:
    try:
        blocks = split(path.read_text("utf-8-sig"))
    except (UnicodeDecodeError, OSError):
        post.add("unreadable-text", "The text file cannot be read. Save it as UTF-8 and close other programs that use it.")
        return
    for heading, platform in HEADINGS.items():
        texts = blocks.get(heading, [])
        if not texts:
            post.add("heading-missing", f'The heading "{heading}" is missing in the text file.')
        elif len(texts) > 1:
            post.add("heading-twice", f'The heading "{heading}" is there {len(texts)} times.')
        elif not texts[0] and platform:
            post.add("empty", f'There is no text under "{heading}".', platform)
    first = {heading: texts[0] for heading, texts in blocks.items()}
    post.title = first.get("TITLE") or post.title
    post.description = first.get("YOUTUBE SHORTS: DESCRIPTION", "")
    post.caption = first.get("INSTAGRAM: CAPTION", "")
    if "\n" in post.title:
        post.add("title-lines", "The title has more than one line.", "YouTube")
    read_times(post, "\n".join(blocks.get("POST AT", [])))


def read_times(post: Post, block: str) -> None:
    unreadable = False
    for line in filter(None, map(str.strip, block.splitlines())):
        match = TIME.fullmatch(line)
        if not match or int(match[2]) > 23 or int(match[3]) > 59:
            unreadable = True
            post.add("bad-time", f'I cannot read the time "{line}". Write it like this: YouTube 18:00')
            continue
        when = datetime.combine(post.day, time(int(match[2]), int(match[3])))
        for platform in PLATFORMS:
            if match[1] and match[1].casefold() != platform.casefold():
                continue
            if platform in post.times:
                post.add("two-times", f"{platform} has two times.", platform)
            post.times.setdefault(platform, when)
    if unreadable:
        return
    if not post.times:
        post.add("no-time", "There is no time. Add a line to the text file, for example: POST AT 18:00")
        return
    for platform in PLATFORMS:
        if platform not in post.times:
            post.add("one-platform", f"No time for {platform}, so it will not be posted there.", platform, stops=False)


def day_of(name: str) -> date | None:
    if not re.fullmatch(r"\d{4}-\d\d-\d\d", name):
        return None
    try:
        return date.fromisoformat(name)
    except ValueError:
        return None


def read_folder(root: Path) -> Folder:
    folder = Folder()
    closed = [name.casefold() for name in settings.CLOSED]
    for entry in sorted(root.iterdir()):
        if entry.name.casefold() in SYSTEM_FILES:
            continue
        if entry.is_dir() and entry.name.casefold() in closed:
            folder.closed.append(entry.name)
        elif entry.is_dir() and (day := day_of(entry.name)):
            read_day(folder, entry, day)
        elif entry.is_dir():
            folder.notes.append(f'The folder "{entry.name}" is not a day like 2026-12-30. Nothing in it will be posted.')
        else:
            folder.notes.append(f'"{entry.name}" is in no day folder. It will not be posted.')
    return folder


def read_day(folder: Folder, path: Path, day: date) -> None:
    videos, texts = {}, {}
    for entry in sorted(path.iterdir()):
        ending = entry.suffix.casefold()
        if entry.is_file() and ending == ".mp4":
            videos[entry.stem] = entry
        elif entry.is_file() and ending == ".txt":
            texts[entry.stem] = entry
        elif entry.name.casefold() not in SYSTEM_FILES:
            folder.notes.append(f'"{entry.name}" in {path.name} is not an .mp4 or .txt file. It will not be used.')
    for name in sorted(videos.keys() | texts.keys()):
        post = Post(day, name, videos.get(name), title=name)
        if name in texts:
            read_text(post, texts[name])
        else:
            post.add("no-text-file", "There is no text file with the same name.")
        if name not in videos:
            post.add("no-video", "There is no video with the same name.")
        folder.posts.append(post)
