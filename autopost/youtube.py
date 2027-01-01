"""Plans videos on YouTube: uploads them as private, with a time. YouTube makes them public by itself."""
import hashlib
import json
import sys
import time
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlencode

from autopost import settings
from autopost.check import in_words, open_video, stopped, text_rules, time_rules
from autopost.google import SHORT_TROUBLE, Google, NoAnswer, Refused, call, connect, problem
from autopost.memory import Memory
from autopost.reader import Post, read_text

READ_WAITS = (0, 3, 6, 12)   # YouTube needs a moment until it shows a new video


class AlreadyThere(Refused):
    """This film is on the channel already."""


class Unsure(Exception):
    """Nobody can say if the video arrived. Never try again blindly."""


@dataclass(frozen=True)
class Answers:
    kids: bool       # made for kids?
    ai: bool         # realistic content made or changed by AI?
    advert: bool     # paid advertising in the video?
    category: str    # YouTube's number for the category
    language: str    # of title and description, for example "en"
    notify: bool     # tell the subscribers?


def publish_at(when: datetime) -> str:
    """The time on this laptop as world time, the way YouTube wants it."""
    return when.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def details(post: Post, answers: Answers) -> dict:
    return {"snippet": {"title": post.title, "description": post.description, "categoryId": answers.category,
                        "defaultLanguage": answers.language},
            "status": {"privacyStatus": "private", "publishAt": publish_at(post.times["YouTube"]),
                       "selfDeclaredMadeForKids": answers.kids, "containsSyntheticMedia": answers.ai,
                       "embeddable": True, "publicStatsViewable": True, "license": "youtube"},
            "paidProductPlacementDetails": {"hasPaidProductPlacement": answers.advert}}


def uploads(google: Google) -> list[dict]:
    """The last 50 videos of the channel, the private ones too."""
    channel = google.get("channels", part="contentDetails", mine="true")["items"][0]
    films = google.get("playlistItems", part="contentDetails", maxResults=50,
                       playlistId=channel["contentDetails"]["relatedPlaylists"]["uploads"])["items"]
    ids = ",".join(film["contentDetails"]["videoId"] for film in films)
    return google.get("videos", part="snippet,status", id=ids)["items"] if ids else []


def film_name(title: str) -> str:
    """The part before the line. By hand, films went out with and without the part after it."""
    return title.partition("|")[0].strip().casefold()


def plan(google: Google, memory: Memory, path: Path, wanted: dict, notify=True, waits=(0, 2, 4, 8, 16)) -> str:
    """Uploads the video once and returns its id. Called again, it goes on where it stopped."""
    with path.open("rb") as file:
        film = hashlib.file_digest(file, "sha256").hexdigest()
    size, known = path.stat().st_size, memory.get("YouTube", film)
    if known.get("id"):
        return known["id"]
    title, when, session = wanted["snippet"]["title"], wanted["status"]["publishAt"], known.get("session")
    if session and (known["title"], known["time"]) != (title, when):
        raise Unsure(f'An upload of this video was begun as "{known["title"]}" for {known["time"]} and is not finished.')
    if not session:
        session = start(google, wanted, notify, size)
        memory.put("YouTube", film, title=title, time=when, state="sending", session=session)
    video = send(google, session, path, size, waits, fresh=not known.get("session"))["id"]
    memory.put("YouTube", film, state="planned", id=video)
    return video


def start(google: Google, wanted: dict, notify: bool, size: int) -> str:
    """Announces the video. Returns the address for the file. Before the file has arrived, there is no video."""
    for video in uploads(google):
        if film_name(video["snippet"]["title"]) == film_name(wanted["snippet"]["title"]):
            raise AlreadyThere(f'The channel already has "{video["snippet"]["title"]}". Nothing is sent.')
    query = urlencode({"uploadType": "resumable", "part": ",".join(wanted), "notifySubscribers": str(notify).lower()})
    code, headers, content = call("POST", f"{google.addresses.upload}?{query}", {
        **google.access(), "Content-Type": "application/json; charset=UTF-8",
        "X-Upload-Content-Length": str(size), "X-Upload-Content-Type": "video/mp4"}, json.dumps(wanted).encode())
    if code != 200:
        raise problem(code, content)
    return headers["Location"]


def send(google: Google, session: str, path: Path, size: int, waits, fresh: bool) -> dict:
    """Sends the file. After each trouble it first asks how much has arrived, and sends only the rest.
    https://developers.google.com/youtube/v3/guides/using_resumable_upload_protocol"""
    waits, asks, begin = list(waits), not fresh, 0
    while True:
        try:
            if asks:
                span = {"Content-Length": "0", "Content-Range": f"bytes */{size}"}
                code, headers, content = call("PUT", session, {**google.access(), **span}, b"")
            else:
                span = {"Content-Length": str(size - begin), "Content-Type": "video/mp4"}
                if begin:
                    span["Content-Range"] = f"bytes {begin}-{size - 1}/{size}"
                with path.open("rb") as file:
                    file.seek(begin)
                    code, headers, content = call("PUT", session, {**google.access(), **span}, file)
            if code in SHORT_TROUBLE:
                raise problem(code, content)
            if code == 308 and not asks:
                raise NoAnswer("YouTube did not get the whole file.")
        except NoAnswer:
            if not waits:
                raise
            time.sleep(waits.pop(0))
            asks = True
            continue
        if code in (200, 201):
            return json.loads(content)
        if code == 308:
            asks, begin = False, int(headers["Range"].rpartition("-")[2]) + 1 if headers["Range"] else 0
        elif code == 404:
            raise Unsure("YouTube does not know this upload any more. Please look in YouTube Studio if the video is there.")
        else:
            raise problem(code, content)


def differences(google: Google, video: str, wanted: dict) -> list[str]:
    """Reads the video back from YouTube and names everything that is not as planned."""
    found = google.get("videos", part="snippet,status", id=video)["items"]
    if not found:
        return ["YouTube does not show this video."]
    different, state = [], found[0]["status"].get("uploadStatus")
    if state in ("failed", "rejected", "deleted"):
        why = found[0]["status"].get("failureReason") or found[0]["status"].get("rejectionReason") or "no reason given"
        different.append(f"YouTube cannot use this video: {state}, {why}")
    for part, names in {"snippet": ("title", "description", "categoryId", "defaultLanguage"),
                        "status": ("privacyStatus", "publishAt", "selfDeclaredMadeForKids")}.items():
        for name in names:
            real, planned = found[0][part].get(name), wanted[part][name]
            same = real == planned
            if name == "publishAt" and real:
                same = datetime.fromisoformat(real) == datetime.fromisoformat(planned)
            if not same:
                different.append(f"{name}: planned {planned!r}, on YouTube {real!r}")
    return different


def show_channel(google: Google) -> int:
    print("Channel:", google.get("channels", part="snippet", mine="true")["items"][0]["snippet"]["title"])
    for video in uploads(google):
        words, status = video["snippet"], video["status"]
        print(f"   {status['privacyStatus']:<8} made for kids: {yes(status.get('selfDeclaredMadeForKids'))}, "
              f"category {words['categoryId']}, time: {status.get('publishAt', '-')}, {words['title']}")
    return 0


def yes(answer) -> str:
    return {True: "yes", False: "no"}.get(answer, "not answered")


def prepare(path: Path, when: datetime, now: datetime) -> Post:
    """One video with its text file and this time, checked with the same rules as the whole folder."""
    post = Post(when.date(), path.stem, path, title=path.stem)
    read_text(post, path.with_suffix(".txt"))
    post.findings = [found for found in post.findings if found.kind not in ("no-time", "one-platform", "bad-time", "two-times")]
    post.times = {"YouTube": when}
    time_rules(post, now)
    text_rules(post)
    open_video(post)
    return post


def plan_one(path: Path, time_text: str, really: bool) -> int:
    """Shows one video exactly as YouTube will get it. Sends it only if "really" is true."""
    try:
        when = datetime.strptime(time_text, "%Y-%m-%d %H:%M")
    except ValueError:
        print(f'I cannot read the time "{time_text}". Write it like this: 2026-12-30 18:00')
        return 1
    if settings.YOUTUBE is None:
        print("The questions of YouTube are not answered yet. Nothing is sent.")
        return 1
    post, answers = prepare(path, when, datetime.now()), Answers(**settings.YOUTUBE)
    print(post.title, f"   Public on {in_words(when)}, {when:%H:%M}. Private until then.",
          f"   Made for kids: {yes(answers.kids)}. Realistic AI content: {yes(answers.ai)}. Paid advertising: {yes(answers.advert)}.",
          f"   Category: {answers.category}. Language of the text: {answers.language}. Message to subscribers: {yes(answers.notify)}.", sep="\n")
    for found in post.findings:
        if found.platform in ("", "YouTube"):
            print(f"   {'Problem' if found.stops else 'Look'}: {found.text}")
    if stopped(post, "YouTube") or not really:
        print("Nothing is sent.")
        return int(stopped(post, "YouTube"))
    google, wanted = connect(), details(post, answers)
    with closing(Memory(settings.MEMORY)) as memory:
        video = plan(google, memory, path, wanted, answers.notify)
    print(f"Uploaded: https://youtu.be/{video}")
    for wait in READ_WAITS:
        time.sleep(wait)
        if not (different := differences(google, video, wanted)):
            print("I read it back from YouTube: everything is as planned.")
            return 0
    print(*(f"Not as planned: {one}" for one in different), sep="\n")
    return 1


def main(arguments: list[str]) -> int:
    try:
        if arguments == ["channel"]:
            return show_channel(connect())
        if arguments[:1] == ["plan"] and arguments[3:] in ([], ["send"]) and len(arguments) > 2:
            return plan_one(Path(arguments[1]), arguments[2], arguments[3:] == ["send"])
    except (Refused, NoAnswer, Unsure) as error:
        print(error)
        return 1
    print('Use: channel, or: plan <video> "2026-12-30 18:00", or the same with the word send at the end')
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
