"""Remembers what was sent. Saved before and after each step, so that nothing goes out twice."""
import sqlite3
from pathlib import Path

FIELDS = ("title", "time", "state", "session", "id")


class Memory:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path, isolation_level=None)   # each step is saved at once
        self.db.row_factory = sqlite3.Row
        self.db.execute(f"create table if not exists posts (platform, video, {', '.join(FIELDS)}, primary key (platform, video))")

    def get(self, platform: str, video: str) -> dict:
        """What is known about this video. "video" is the fingerprint of its content."""
        row = self.db.execute("select * from posts where platform = ? and video = ?", (platform, video)).fetchone()
        return dict(row) if row else {}

    def put(self, platform: str, video: str, **fields) -> None:
        new = {**dict.fromkeys(FIELDS), **self.get(platform, video), **fields, "platform": platform, "video": video}
        self.db.execute(f"insert or replace into posts ({', '.join(new)}) values ({', '.join('?' * len(new))})", tuple(new.values()))

    def close(self) -> None:
        self.db.close()
