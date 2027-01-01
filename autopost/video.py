"""Facts about a video file. Reads the file on this laptop only, changes nothing."""
import json
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path


class Unreadable(Exception):
    pass


@dataclass
class Video:
    seconds: float
    width: int
    height: int
    fps: float
    codec: str
    size: int
    loudest: float | None   # in dB, None: the file has no sound at all
    index_first: bool


def parts(path: Path) -> list[bytes]:
    """The names of the big parts of an MP4 file, in their order."""
    names, position, end = [], 0, path.stat().st_size
    with path.open("rb") as file:
        while position < end:
            file.seek(position)
            head = file.read(16)
            size = int.from_bytes(head[:4], "big")
            if size == 1:       # a very big part: its size stands after the name
                size = int.from_bytes(head[8:16], "big")
            elif size == 0:     # the last part: goes on to the end of the file
                size = end - position
            if size < 8 or position + size > end:
                raise Unreadable("not a whole MP4 file")
            names.append(head[4:8])
            position += size
    if b"moov" not in names or b"mdat" not in names:
        raise Unreadable("no picture or no index in the file")
    return names


def run(*command) -> subprocess.CompletedProcess:
    done = subprocess.run(command, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if done.returncode:
        raise Unreadable(done.stderr.strip()[-200:])
    return done


def look_at(path: Path) -> Video:
    names = parts(path)
    # "protocol_whitelist file" means: these two programs may open files, but no internet address.
    probe = run("ffprobe", "-v", "error", "-protocol_whitelist", "file", "-show_entries",
                "format=duration:stream=codec_type,codec_name,width,height,avg_frame_rate", "-of", "json", str(path))
    facts = json.loads(probe.stdout)
    streams = {stream["codec_type"]: stream for stream in reversed(facts["streams"])}
    if "video" not in streams:
        raise Unreadable("no picture")
    picture = streams["video"]
    pictures, seconds = map(int, picture["avg_frame_rate"].split("/"))
    loudest = None
    if "audio" in streams:
        heard = run("ffmpeg", "-hide_banner", "-nostats", "-protocol_whitelist", "file", "-i", str(path),
                    "-vn", "-af", "volumedetect", "-f", "null", "-")
        volume = re.search(r"max_volume: (\S+) dB", heard.stderr)
        if not volume:
            raise Unreadable("the sound cannot be read")
        loudest = float(volume[1])
    return Video(seconds=float(facts["format"]["duration"]), width=picture["width"], height=picture["height"],
                 fps=pictures / seconds if seconds else 0, codec=picture["codec_name"], size=path.stat().st_size,
                 loudest=loudest, index_first=names.index(b"moov") < names.index(b"mdat"))
