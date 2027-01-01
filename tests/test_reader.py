import tempfile
import unittest
from datetime import date, datetime
from pathlib import Path

from autopost import reader
from tests.helpers import found, text

DAY = date(2026, 12, 30)
SIX = datetime(2026, 12, 30, 18, 0)


class InFolder(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def put(self, name, content="x"):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content if isinstance(content, bytes) else content.encode("utf-8"))
        return path

    def read(self, content):
        post = reader.Post(DAY, "The Fox")
        reader.read_text(post, self.put("The Fox.txt", content))
        return post


class TextFile(InFolder):
    def test_each_text_lands_under_its_heading(self):
        post = self.read("TITLE\nThe Fox | A Trap\n\n\nPOST AT\n18:00\n\n"
                         "YOUTUBE SHORTS: DESCRIPTION\nLine one 🏠\n\nMate: 9.bxa8=Q#\n\n\n"
                         "INSTAGRAM: CAPTION\nFor Instagram\n#chess\n\n\n"
                         "TIKTOK: CAPTION\nFor TikTok\n")
        self.assertEqual(post.title, "The Fox | A Trap")
        self.assertEqual(post.description, "Line one 🏠\n\nMate: 9.bxa8=Q#")
        self.assertEqual(post.caption, "For Instagram\n#chess")
        self.assertEqual(found(post), [])

    def test_windows_line_ends_and_start_mark_do_not_matter(self):
        post = self.read(b"\xef\xbb\xbf" + text(title="The Fox").replace("\n", "\r\n").encode("utf-8"))
        self.assertEqual(post.title, "The Fox")
        self.assertEqual(post.times, {"YouTube": SIX, "Instagram": SIX})
        self.assertNotIn("\r", post.description)

    def test_misspelled_heading_stops_both_platforms(self):
        # Without this, the whole Instagram text would be posted as part of the YouTube text.
        post = self.read(text().replace("INSTAGRAM: CAPTION", "INSTAGRAM CAPTION"))
        self.assertEqual(found(post), [("heading-missing", "")])

    def test_heading_that_is_there_twice_stops_both_platforms(self):
        post = self.read(text() + "\nINSTAGRAM: CAPTION\nA second text\n")
        self.assertEqual(found(post), [("heading-twice", "")])

    def test_heading_without_text_stops_its_platform(self):
        self.assertEqual(found(self.read(text(caption=""))), [("empty", "Instagram")])
        self.assertEqual(found(self.read(text(description=""))), [("empty", "YouTube")])
        self.assertEqual(found(self.read(text(title=""))), [("empty", "YouTube")])

    def test_title_with_two_lines_stops_youtube(self):
        post = self.read(text(title="The Fox\nand the Rook"))
        self.assertEqual(found(post), [("title-lines", "YouTube")])

    def test_text_file_that_is_not_utf8_is_reported(self):
        post = self.read(text(title="Légal's Mate", caption="A trap").encode("cp1252"))
        self.assertEqual(found(post), [("unreadable-text", "")])


class Times(InFolder):
    def times(self, block):
        return self.read(text(times=block))

    def test_one_time_counts_for_both_platforms(self):
        self.assertEqual(self.times("POST AT\n18:00\n").times, {"YouTube": SIX, "Instagram": SIX})

    def test_each_platform_can_have_its_own_time(self):
        post = self.times("POST AT\nYouTube 9:05\ninstagram: 19:30\n")
        self.assertEqual(post.times, {"YouTube": datetime(2026, 12, 30, 9, 5),
                                      "Instagram": datetime(2026, 12, 30, 19, 30)})
        self.assertEqual(found(post), [])

    def test_time_on_the_heading_line_never_stays_in_the_text(self):
        # "POST AT: 18:00" after the title must not become part of the title.
        for line in ("POST AT: 18:00", "POST AT 18:00", "Post at 18:00"):
            with self.subTest(line):
                post = self.read(text(title="The Fox", times=line + "\n"))
                self.assertEqual(post.title, "The Fox")
                self.assertEqual(post.times, {"YouTube": SIX, "Instagram": SIX})

    def test_a_sentence_that_starts_with_post_at_stays_text(self):
        post = self.read(text(description="Post at your own risk."))
        self.assertEqual(post.description, "Post at your own risk.")

    def test_no_time_is_a_problem(self):
        self.assertEqual(found(self.times("")), [("no-time", "")])
        self.assertEqual(found(self.times("POST AT\n\n")), [("no-time", "")])

    def test_time_that_cannot_be_read_is_a_problem_and_never_guessed(self):
        for wrong in ("6 pm", "25:00", "18:60", "18.00", "18", "TikTok 18:00"):
            with self.subTest(wrong):
                post = self.times(f"POST AT\n{wrong}\n")
                self.assertEqual(found(post), [("bad-time", "")])
                self.assertEqual(post.times, {})

    def test_two_times_for_one_platform_is_a_problem(self):
        post = self.times("POST AT\nYouTube 18:00\nYouTube 20:00\nInstagram 18:00\n")
        self.assertEqual(found(post), [("two-times", "YouTube")])

    def test_only_one_platform_is_allowed_but_shown(self):
        post = self.times("POST AT\nYouTube 18:00\n")
        self.assertEqual(post.times, {"YouTube": SIX})
        self.assertEqual(found(post), [("one-platform", "Instagram")])
        self.assertFalse(post.findings[0].stops)


class DayFolders(InFolder):
    def test_only_day_folders_are_opened(self):
        for place in ("2026-12-30", "Already posted", "Needs repair", "Old versions"):
            self.put(f"{place}/film in {place}.mp4")
            self.put(f"{place}/film in {place}.txt", text())
        folder = reader.read_folder(self.root)
        self.assertEqual([(p.day, p.name) for p in folder.posts], [(DAY, "film in 2026-12-30")])
        self.assertEqual(folder.posts[0].video, self.root / "2026-12-30" / "film in 2026-12-30.mp4")
        self.assertEqual(folder.posts[0].title, "The Fox and the Rook | A Small Trap")
        self.assertEqual(folder.closed, ["Already posted", "Needs repair", "Old versions"])
        self.assertEqual(folder.notes, [])

    def test_everything_that_is_left_out_is_named(self):
        # A wrong folder name must never mean "nothing happens and nobody notices".
        left_out = ["2026-13-01", "30.12.2026", "2026-12-30 new"]
        for name in left_out:
            self.put(f"{name}/film.mp4")
        self.put("loose film.mp4")
        self.put("2026-12-30/deeper/hidden film.mp4")
        self.put("2026-12-30/film.mkv")
        self.put("2026-12-30/desktop.ini")
        folder = reader.read_folder(self.root)
        self.assertEqual(folder.posts, [])
        notes = "\n".join(folder.notes)
        for name in [*left_out, "loose film.mp4", "deeper", "film.mkv"]:
            self.assertIn(name, notes)
        self.assertEqual(len(folder.notes), 6)

    def test_video_and_text_file_belong_together_by_name(self):
        self.put("2026-12-30/alone.mp4")
        self.put("2026-12-30/only text.txt", text())
        posts = {p.name: p for p in reader.read_folder(self.root).posts}
        self.assertEqual(found(posts["alone"]), [("no-text-file", "")])
        self.assertEqual(posts["alone"].title, "alone")
        self.assertEqual(found(posts["only text"]), [("no-video", "")])


if __name__ == "__main__":
    unittest.main()
