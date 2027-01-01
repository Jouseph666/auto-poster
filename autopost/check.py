"""The check: shows what would be posted and every problem. It sends nothing and changes nothing."""
import filecmp
import re
import shutil
import sys
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path

from autopost import settings
from autopost.reader import PLATFORMS, Post, read_folder
from autopost.video import Unreadable, Video, look_at


@dataclass
class Report:
    root: Path
    now: datetime
    posts: list[Post] = field(default_factory=list)
    old: int = 0
    notes: list[str] = field(default_factory=list)
    closed: list[str] = field(default_factory=list)


def stopped(post: Post, platform: str) -> bool:
    return any(f.stops and f.platform in ("", platform) for f in post.findings)


def ready(post: Post, platform: str) -> bool:
    return platform in post.times and not stopped(post, platform)


def check(root: Path, now: datetime) -> Report:
    folder = read_folder(root)
    report = Report(root, now, notes=folder.notes, closed=folder.closed)
    for post in folder.posts:
        if post.day < now.date() and not post.times:
            report.old += 1
        else:
            report.posts.append(post)
    report.posts.sort(key=lambda post: (post.day, min(post.times.values(), default=datetime.max), post.name))
    for post in report.posts:
        time_rules(post, now)
        text_rules(post)
        twice_rules(post, [other for other in folder.posts if other is not post])
    with ThreadPoolExecutor() as pool:
        list(pool.map(open_video, report.posts))
    return report


def time_rules(post: Post, now: datetime) -> None:
    for platform, when in post.times.items():
        if when <= now:
            post.add("past", f"{platform}: {when:%H:%M} on this day is already over.", platform)
    days = (post.day - now.date()).days
    if days > settings.FAR_DAYS:
        post.add("far-away", f"This day is {days} days away. Is the year in the folder name right?", stops=False)


def length(text: str) -> int:
    """Counts an emoji as two. Some platforms do that, so this is the safe way to count."""
    return len(text.encode("utf-16-le")) // 2


def text_rules(post: Post) -> None:
    for kind, name, text, most, platform in (
            ("title-long", "title", post.title, settings.TITLE_MAX, "YouTube"),
            ("description-long", "description", post.description, settings.DESCRIPTION_MAX, "YouTube"),
            ("caption-long", "text", post.caption, settings.CAPTION_MAX, "Instagram")):
        if length(text) > most:
            post.add(kind, f"{platform} allows {most} characters in the {name}. This one has {length(text)}.", platform)
    if re.search("[<>]", post.title + post.description):
        post.add("forbidden-sign", 'YouTube does not allow "<" or ">" in the title or description.', "YouTube")
    tags = re.findall(r"(?<!\w)#(\w+)", post.caption)
    numbers = [tag for tag in tags if tag.isdigit()]
    most = settings.HASHTAGS_MAX
    if len(tags) - len(numbers) > most:
        post.add("hashtags", f"Instagram allows {most} hashtags. This text has {len(tags) - len(numbers)}.", "Instagram")
    elif len(tags) > most:
        post.add("number-tag", f'"#{numbers[0]}" may count as a hashtag on Instagram. That makes {len(tags)}, '
                 f'and {most} are allowed. "No. {numbers[0]}" is safe.', "Instagram", stops=False)


def same_file(one: Path, other: Path) -> bool:
    try:
        return filecmp.cmp(one, other, shallow=False)
    except OSError:     # in use by another program: open_video reports that
        return False


def twice_rules(post: Post, others: list[Post]) -> None:
    def places(posts):
        return " and ".join(f"{other.day} ({other.name})" for other in posts)

    same_video = [other for other in others
                  if post.video and other.video and same_file(post.video, other.video)]
    same_title = [other for other in others if other.title.casefold() == post.title.casefold()]
    if same_video:
        post.add("same-video", f"The same video is also in {places(same_video)}.")
    elif same_title:
        post.add("same-title", f"The same title is also in {places(same_title)}.")


def open_video(post: Post) -> None:
    if not post.video:
        return
    try:
        video_rules(post, look_at(post.video))
    except (Unreadable, OSError):
        post.add("broken-video", "The video file is broken, not complete, or in use by another program.")


def video_rules(post: Post, video: Video) -> None:
    if video.loudest is None:
        post.add("no-sound", "The video has no sound.")
    elif video.loudest < settings.SILENT_BELOW_DB:
        post.add("silent", "The video has a sound track, but it is silent.")
    if video.seconds > settings.SHORT_SECONDS_MAX or video.width > video.height:
        post.add("no-short", "YouTube shows this as a normal video, not as a Short "
                 "(longer than 3 minutes, or wider than high).", "YouTube", stops=False)
    for kind, fits, text in (
            ("index", video.index_first, 'needs the video saved with "fast start" (web optimized)'),
            ("length", settings.SECONDS_MIN <= video.seconds <= settings.SECONDS_MAX,
             f"takes videos from 3 seconds to 15 minutes. This one has {video.seconds:.1f} seconds"),
            ("width", video.width <= settings.WIDTH_MAX,
             f"takes videos up to {settings.WIDTH_MAX} wide. This one is {video.width} wide"),
            ("size", video.size <= settings.BYTES_MAX,
             f"takes files up to 300 MB. This one has {video.size / 1e6:.1f} MB"),
            ("fps", settings.FPS_MIN <= video.fps <= settings.FPS_MAX,
             f"takes 23 to 60 pictures a second. This video has {video.fps:.1f}"),
            ("codec", video.codec in settings.CODECS,
             f'takes the video types H.264 and HEVC. This one is "{video.codec}"')):
        if not fits:
            post.add(kind, f"Instagram {text}.", "Instagram")


def in_words(day: date) -> str:
    return f"{day:%A} {day.day} {day:%B} {day.year}"


def videos(number: int) -> str:
    return f"{number} video" if number == 1 else f"{number} videos"


def show(report: Report) -> str:
    lines = ["CHECK. Nothing is sent and nothing is changed.",
             f"Folder: {report.root}",
             f"Now: {in_words(report.now)}, {report.now:%H:%M}"]
    day = None
    for post in report.posts:
        if post.day != day:
            day = post.day
            lines += ["", in_words(day).upper()]
        lines += ["", " / ".join(post.title.splitlines())]
        for platform in PLATFORMS:
            time = f"{post.times[platform]:%H:%M}" if platform in post.times else "--:--"
            state = "PROBLEM" if stopped(post, platform) else "ready" if ready(post, platform) else "not planned"
            lines.append(f"   {platform:<12}{time}   {state}")
        lines += [f"   {'Problem' if finding.stops else 'Look'}: {finding.text}" for finding in post.findings]
    problems = sum(any(finding.stops for finding in post.findings) for post in report.posts)
    counts = ", ".join(f"{platform} {sum(ready(post, platform) for post in report.posts)}" for platform in PLATFORMS)
    lines += ["", "-" * 60]
    if report.posts:
        lines += [f"Ready: {counts}.", f"With a problem: {problems} of {videos(len(report.posts))}."]
    else:
        lines.append("No video is planned.")
    if report.old:
        lines.append(f"Old days: {videos(report.old)} without a time. They will not be posted.")
    lines += [f"Look: {note}" for note in report.notes]
    if report.closed:
        lines.append(f"Not opened: {', '.join(report.closed)}.")
    return "\n".join(lines)


def main(arguments: list[str]) -> int:
    root = Path(arguments[0]) if arguments else settings.FOLDER
    for program in ("ffprobe", "ffmpeg"):
        if not shutil.which(program):
            print(f'I cannot find the program "{program}". Without it I cannot look into the videos.')
            return 1
    if not root.is_dir():
        print(f'I cannot find the folder "{root}".')
        return 1
    print(show(check(root, datetime.now())))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
