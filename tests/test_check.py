import msvcrt
import shutil
import tempfile
import unittest
from datetime import date, datetime
from pathlib import Path

from autopost import check
from autopost.reader import Post
from autopost.video import Video
from tests.helpers import CAPTION, clip, found, text

NOW = datetime(2026, 12, 29, 17, 0)
BOTH = ["Instagram", "YouTube"]


class WithVideos(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.clips = Path(temp.name)
        clip(cls.clips / "good.mp4")
        clip(cls.clips / "other.mp4", picture="testsrc")
        clip(cls.clips / "no sound.mp4", sound="none")
        clip(cls.clips / "silent.mp4", sound="silent")
        clip(cls.clips / "index at the end.mp4", index_first=False)
        (cls.clips / "broken.mp4").write_bytes(b"not a video")

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def put(self, name="film", day="2026-12-30", video="good", content=None):
        folder = self.root / day
        folder.mkdir(exist_ok=True)
        shutil.copy(self.clips / f"{video}.mp4", folder / f"{name}.mp4")
        if content != "":
            (folder / f"{name}.txt").write_text(content or text(), "utf-8")

    def one(self, **what):
        """Checks a folder with only this video. Returns what was found and where it is ready."""
        self.put(**what)
        posts = check.check(self.root, NOW).posts
        self.assertEqual(len(posts), 1)
        return found(posts[0]), [p for p in BOTH if check.ready(posts[0], p)]


class EightWrongExamples(WithVideos):
    """The 8 wrong examples from the first test step. Each must be found, and nothing else with it."""

    def test_0_a_good_video_is_ready(self):
        self.assertEqual(self.one(), ([], BOTH))

    def test_1_past_date(self):
        self.assertEqual(self.one(day="2026-12-28"), ([("past", "Instagram"), ("past", "YouTube")], []))

    def test_2_no_time(self):
        self.assertEqual(self.one(content=text(times="")), ([("no-time", "")], []))

    def test_3_six_hashtags_stop_only_instagram(self):
        self.assertEqual(self.one(content=text(caption=CAPTION + " #fox")), ([("hashtags", "Instagram")], ["YouTube"]))

    def test_4_long_title_stops_only_youtube(self):
        self.assertEqual(self.one(content=text(title="x" * 101)), ([("title-long", "YouTube")], ["Instagram"]))

    def test_5_no_text_file(self):
        self.assertEqual(self.one(content=""), ([("no-text-file", "")], []))

    def test_6_no_sound(self):
        self.assertEqual(self.one(video="no sound"), ([("no-sound", "")], []))

    def test_7_forbidden_sign_stops_only_youtube(self):
        self.assertEqual(self.one(content=text(title="I <3 chess")), ([("forbidden-sign", "YouTube")], ["Instagram"]))

    def test_8_same_video_twice(self):
        self.put(name="first", day="2026-12-30", content=text(title="One"))
        self.put(name="second", day="2026-12-31", content=text(title="Two"))
        posts = check.check(self.root, NOW).posts
        self.assertEqual([found(p) for p in posts], [[("same-video", "")], [("same-video", "")]])
        self.assertFalse(any(check.ready(p, platform) for p in posts for platform in BOTH))


class MoreRules(WithVideos):
    def test_today_counts_to_the_minute(self):
        times = "POST AT\nYouTube 17:00\nInstagram 17:01\n"
        self.assertEqual(self.one(day="2026-12-29", content=text(times=times)), ([("past", "YouTube")], ["Instagram"]))

    def test_silent_sound_track(self):
        self.assertEqual(self.one(video="silent"), ([("silent", "")], []))

    def test_broken_video(self):
        self.assertEqual(self.one(video="broken"), ([("broken-video", "")], []))

    def test_index_at_the_end_stops_only_instagram(self):
        self.assertEqual(self.one(video="index at the end"), ([("index", "Instagram")], ["YouTube"]))

    def test_exactly_the_allowed_length_is_fine(self):
        content = text(title="t" * 100, description="d" * 5000, caption="c" * 2200)
        self.assertEqual(self.one(content=content), ([], BOTH))

    def test_emoji_counts_as_two(self):
        # 99 letters and one emoji: a platform that counts the emoji as two would refuse this title.
        self.assertEqual(self.one(content=text(title="t" * 99 + "🏠")), ([("title-long", "YouTube")], ["Instagram"]))

    def test_one_character_too_much(self):
        self.assertEqual(self.one(content=text(description="d" * 5001)), ([("description-long", "YouTube")], ["Instagram"]))

    def test_one_character_too_much_for_instagram(self):
        self.assertEqual(self.one(content=text(caption="c" * 2201)), ([("caption-long", "Instagram")], ["YouTube"]))

    def test_forbidden_sign_in_the_description(self):
        self.assertEqual(self.one(content=text(description="a > b")), ([("forbidden-sign", "YouTube")], ["Instagram"]))

    def test_number_as_sixth_hashtag_is_only_a_hint(self):
        self.assertEqual(self.one(content=text(caption="Fox Trap #8\n" + CAPTION)), ([("number-tag", "Instagram")], BOTH))

    def test_number_that_stays_within_the_limit_is_fine(self):
        self.assertEqual(self.one(content=text(caption="Fox Trap #8 #a #b #c #d")), ([], BOTH))

    def test_chess_sign_for_mate_is_no_hashtag(self):
        self.assertEqual(self.one(content=text(caption="9.bxa8=Q#\nQh2# 1-0\n" + CAPTION)), ([], BOTH))

    def test_day_far_away_is_a_hint(self):
        self.assertEqual(self.one(day="2027-12-30"), ([("far-away", "")], BOTH))

    def test_same_title_with_another_file(self):
        # A film that was rendered again is another file, but it would still be a double post.
        self.put(name="film", day="2026-12-30", video="good", content=text(title="The Fox"))
        self.put(name="film", day="2026-12-31", video="other", content=text(title="the fox"))
        posts = check.check(self.root, NOW).posts
        self.assertEqual([found(p) for p in posts], [[("same-title", "")], [("same-title", "")]])

    def test_old_days_are_counted_and_compared(self):
        self.put(name="posted by hand", day="2026-12-23", content=text(title="One", times=""))
        self.put(name="posted by hand too", day="2026-12-24", video="other", content=text(title="Two", times=""))
        self.put(name="again", day="2026-12-30", content=text(title="Three"))
        report = check.check(self.root, NOW)
        self.assertEqual(report.old, 2)
        self.assertEqual([(p.name, found(p)) for p in report.posts], [("again", [("same-video", "")])])

    def test_posts_come_in_the_order_of_their_times(self):
        self.put(name="a", content=text(title="late", times="POST AT\nYouTube 20:00\nInstagram 19:00\n"))
        self.put(name="b", video="other", content=text(title="early", times="POST AT\n9:30\n"))
        self.put(name="c", day="2026-12-29", video="silent", content=text(title="today"))
        self.assertEqual([p.title for p in check.check(self.root, NOW).posts], ["today", "early", "late"])


class FileInUse(WithVideos):
    """A film that is still being copied is locked by Windows. The check must say so and go on."""

    def lock(self, name):
        file = open(self.root / name, "r+b")
        self.addCleanup(file.close)
        msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, (self.root / name).stat().st_size)

    def test_video_in_use(self):
        self.put(name="a", content=text(title="A"))
        self.put(name="b", video="other", content=text(title="B"))
        self.lock("2026-12-30/a.mp4")
        posts = check.check(self.root, NOW).posts
        self.assertEqual([found(p) for p in posts], [[("broken-video", "")], []])

    def test_same_video_in_use(self):
        self.put(name="a", content=text(title="A"))
        self.put(name="b", content=text(title="B"))
        self.lock("2026-12-30/a.mp4")
        posts = check.check(self.root, NOW).posts
        self.assertEqual(found(posts[0]), [("broken-video", "")])

    def test_text_file_in_use(self):
        self.put()
        self.lock("2026-12-30/film.txt")
        self.assertEqual([found(p) for p in check.check(self.root, NOW).posts], [[("unreadable-text", "")]])


class VideoLimits(unittest.TestCase):
    GOOD = dict(seconds=30, width=1080, height=1920, fps=30, codec="h264", size=25_000_000, loudest=-2, index_first=True)

    def rules(self, **change):
        post = Post(date(2026, 12, 30), "film")
        check.video_rules(post, Video(**{**self.GOOD, **change}))
        return found(post)

    def test_values_on_the_limit_are_fine(self):
        for change in ({}, {"seconds": 3}, {"seconds": 180}, {"size": 300_000_000}, {"fps": 23}, {"fps": 60},
                       {"width": 1920, "height": 1920}, {"codec": "hevc"}, {"fps": 24000 / 1001}):
            with self.subTest(change):
                self.assertEqual(self.rules(**change), [])

    def test_values_over_the_limit(self):
        cases = [({"seconds": 2.9}, [("length", "Instagram")]),
                 ({"seconds": 181}, [("no-short", "YouTube")]),
                 ({"seconds": 901}, [("length", "Instagram"), ("no-short", "YouTube")]),
                 ({"width": 1920, "height": 1080}, [("no-short", "YouTube")]),
                 ({"width": 2160, "height": 3840}, [("width", "Instagram")]),
                 ({"size": 300_000_001}, [("size", "Instagram")]),
                 ({"fps": 22}, [("fps", "Instagram")]),
                 ({"fps": 61}, [("fps", "Instagram")]),
                 ({"codec": "av1"}, [("codec", "Instagram")])]
        for change, expected in cases:
            with self.subTest(change):
                self.assertEqual(self.rules(**change), expected)


class Show(WithVideos):
    def lines(self):
        return check.show(check.check(self.root, NOW)).splitlines()

    def test_each_platform_with_time_and_state(self):
        self.put(content=text(title="The Fox", times="POST AT\nYouTube 18:00\nInstagram 19:30\n", caption=CAPTION + " #fox"))
        lines = self.lines()
        self.assertIn("WEDNESDAY 30 DECEMBER 2026", lines)
        self.assertIn("The Fox", lines)
        self.assertEqual([line.split() for line in lines if line.startswith("   YouTube")], [["YouTube", "18:00", "ready"]])
        self.assertEqual([line.split() for line in lines if line.startswith("   Instagram ")], [["Instagram", "19:30", "PROBLEM"]])
        self.assertEqual(len([line for line in lines if line.startswith("   Problem:") and "6" in line]), 1)

    def test_nothing_that_is_left_out_stays_silent(self):
        self.put(name="old", day="2026-12-23", content=text(times=""))
        (self.root / "30.12.2026").mkdir()
        (self.root / "Needs repair").mkdir()
        shown = "\n".join(self.lines())
        self.assertIn("1 video", shown)
        self.assertIn("30.12.2026", shown)
        self.assertIn("Needs repair", shown)

    def test_the_numbers_at_the_end(self):
        self.put(name="a", content=text(title="A"))
        self.put(name="b", video="other", content=text(title="B", caption=CAPTION + " #fox"))
        self.put(name="c", video="silent", content=text(title="C"))
        end = "\n".join(self.lines()[-6:])
        self.assertIn("YouTube 2, Instagram 1", end)
        self.assertIn("2 of 3", end)


if __name__ == "__main__":
    unittest.main()
