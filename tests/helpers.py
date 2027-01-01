"""Small text files and videos for the tests. The program itself never uses this."""
import subprocess
from pathlib import Path

DESCRIPTION = "A small trap.\n\nBlack is mated: 9.bxa8=Q#\n\n#chess #chesstrap"
CAPTION = "The fox waits. 🏠\n\n#chess #chesstrap #ruylopez #chesspuzzle #chessbow"


def text(title="The Fox and the Rook | A Small Trap", times="POST AT\n18:00\n",
         description=DESCRIPTION, caption=CAPTION):
    """A text file in exactly the form of the real ones."""
    return (f"TITLE\n{title}\n\n\n{times}\n"
            f"YOUTUBE SHORTS: DESCRIPTION\n{description}\n\n\n"
            f"INSTAGRAM: CAPTION\n{caption}\n\n\n"
            f"TIKTOK: CAPTION\nThe fox waits.\n#chess #chesstok\n")


def clip(path: Path, sound="tone", picture="testsrc2", seconds=4, size="270x480", index_first=True):
    """A real, very small video. sound: tone, silent or none."""
    command = ["ffmpeg", "-v", "error", "-y", "-f", "lavfi",
               "-i", f"{picture}=size={size}:rate=30:duration={seconds}"]
    if sound == "tone":
        command += ["-f", "lavfi", "-i", f"sine=frequency=440:duration={seconds}", "-c:a", "aac"]
    if sound == "silent":
        command += ["-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo", "-shortest", "-c:a", "aac"]
    command += ["-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p"]
    if index_first:
        command += ["-movflags", "+faststart"]
    subprocess.run([*command, str(path)], check=True)
    return path


def found(post):
    """What was found, as (kind, platform), without the wording."""
    return sorted((f.kind, f.platform) for f in post.findings)
