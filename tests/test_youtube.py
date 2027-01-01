import io
import os
import subprocess
import tempfile
import unittest
from contextlib import closing, redirect_stdout
from datetime import date, datetime, timedelta
from pathlib import Path
from unittest import mock

from autopost import google, settings, vault, youtube
from autopost.google import Google, NoAnswer, Refused
from autopost.memory import Memory
from autopost.reader import Post
from tests.fake_google import KEY, REFRESH, FakeGoogle
from tests.helpers import clip, text

POST = Post(date(2026, 12, 30), "The Fox", title="The Fox | Légal's house 🏠", description="Line 1\n\nLine 3 #chess",
            times={"YouTube": datetime(2026, 12, 30, 18, 0), "Instagram": datetime(2026, 12, 30, 19, 30)})
ANSWERS = youtube.Answers(kids=False, ai=False, advert=False, category="24", language="en", notify=True)


class Details(unittest.TestCase):
    def test_time_is_sent_in_world_time(self):
        self.assertEqual(youtube.publish_at(datetime(2026, 12, 30, 18, 0)), "2026-12-30T17:00:00Z")   # winter
        self.assertEqual(youtube.publish_at(datetime(2027, 3, 28, 12, 0)), "2027-03-28T10:00:00Z")    # summer, day of the change

    def test_video_is_private_until_its_time_and_every_question_is_answered(self):
        wanted = youtube.details(POST, youtube.Answers(kids=True, ai=True, advert=True, category="24", language="de", notify=True))
        self.assertEqual((wanted["snippet"]["title"], wanted["snippet"]["description"], wanted["snippet"]["categoryId"]),
                         (POST.title, POST.description, "24"))
        self.assertEqual(wanted["snippet"]["defaultLanguage"], "de")
        self.assertEqual((wanted["status"]["privacyStatus"], wanted["status"]["publishAt"]), ("private", "2026-12-30T17:00:00Z"))
        self.assertEqual((wanted["status"]["selfDeclaredMadeForKids"], wanted["status"]["containsSyntheticMedia"]), (True, True))
        self.assertIs(wanted["paidProductPlacementDetails"]["hasPaidProductPlacement"], True)
        no = youtube.details(POST, ANSWERS)
        self.assertEqual((no["status"]["selfDeclaredMadeForKids"], no["status"]["containsSyntheticMedia"]), (False, False))
        self.assertIs(no["paidProductPlacementDetails"]["hasPaidProductPlacement"], False)


class WithFilm(unittest.TestCase):
    def setUp(self):
        self.fake = FakeGoogle()
        self.addCleanup(self.fake.close)
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.film = Path(temp.name) / "The Fox.mp4"
        self.film.write_bytes(os.urandom(2_000_001))
        self.memory = Path(temp.name) / "private" / "memory.db"
        self.wanted = youtube.details(POST, ANSWERS)

    def plan(self, **more):
        google = Google({**KEY, "refresh_token": REFRESH}, self.fake.addresses)
        with closing(Memory(self.memory)) as memory:
            return youtube.plan(google, memory, self.film, self.wanted, waits=(0,) * 5, **more)


class Plan(WithFilm):
    def assert_there_once(self, video):
        self.assertEqual(list(self.fake.videos), [video])
        self.assertEqual(self.fake.files[video][0], self.film.read_bytes())
        self.assertEqual({part: self.fake.videos[video][part] for part in self.wanted}, self.wanted)

    def test_normal_upload(self):
        self.assert_there_once(self.plan())
        query = self.fake.files["video-1"][1]
        self.assertEqual(set(query["part"].split(",")), set(self.wanted))
        self.assertEqual(query["notifySubscribers"], "true")
        self.assertEqual(self.fake.log.count("file"), 1)

    def test_without_a_message_to_the_subscribers(self):
        self.plan(notify=False)
        self.assertEqual(self.fake.files["video-1"][1]["notifySubscribers"], "false")

    def test_short_troubles_never_lead_to_two_videos(self):
        for trouble in (["cut in the middle"], ["answer lost"], [503], [500, 502, 504], ["cut in the middle", 503, "cut in the middle"],
                        ["cut in the middle", "answer lost", "answer lost"]):
            with self.subTest(trouble):
                self.setUp()
                self.fake.trouble = list(trouble)
                self.assert_there_once(self.plan())
                self.assertEqual(self.fake.log.count("start"), 1)

    def test_only_the_missing_part_is_sent_again(self):
        self.fake.trouble = ["cut in the middle"]
        self.plan()
        self.assertEqual([entry for entry in self.fake.log if entry in ("start", "file", "ask")], ["start", "file", "ask", "file"])

    def test_after_the_program_was_stopped_it_goes_on_with_the_same_upload(self):
        self.fake.trouble = ["cut in the middle"] + [503] * 9
        with self.assertRaises(NoAnswer):
            self.plan()
        self.fake.trouble = []
        self.fake.log.clear()
        self.assert_there_once(self.plan())
        self.assertEqual([entry for entry in self.fake.log if entry in ("start", "file", "ask")], ["ask", "file"])

    def test_a_begun_upload_is_never_used_for_another_time_or_title(self):
        for part, name, value in (("status", "publishAt", "2026-12-31T17:00:00Z"), ("snippet", "title", "Other")):
            with self.subTest(name):
                self.setUp()
                self.fake.trouble = ["cut in the middle"] + [503] * 9
                with self.assertRaises(NoAnswer):
                    self.plan()
                self.fake.trouble = []
                self.wanted[part][name] = value
                with self.assertRaises(youtube.Unsure):
                    self.plan()
                self.assertEqual((self.fake.videos, self.fake.log.count("start")), ({}, 1))

    def test_it_gives_up_when_youtube_takes_nothing(self):
        self.fake.trouble = ["takes nothing"] * 50
        with self.assertRaises(NoAnswer):
            self.plan()

    def test_a_second_run_sends_nothing(self):
        first = self.plan()
        self.fake.log.clear()
        self.assertEqual(self.plan(), first)
        self.assertEqual(self.fake.log, [])

    def test_no_internet_blocks_nothing_for_later(self):
        self.fake.gone = True
        with self.assertRaises(NoAnswer):
            self.plan()
        self.fake.gone = False
        self.assert_there_once(self.plan())

    def test_a_clear_no_is_not_tried_again(self):
        self.fake.trouble = [403]
        with self.assertRaises(Refused) as caught:
            self.plan()
        self.assertEqual((caught.exception.reason, self.fake.log.count("file"), self.fake.videos), ("testTrouble", 1, {}))

    def test_a_forgotten_upload_is_never_started_again_blindly(self):
        self.fake.trouble = ["cut in the middle"] + [503] * 9
        with self.assertRaises(NoAnswer):
            self.plan()
        self.fake.trouble = []
        self.fake.sessions.clear()
        with self.assertRaises(youtube.Unsure):
            self.plan()
        self.assertEqual((self.fake.log.count("start"), self.fake.videos), (1, {}))

    def test_a_film_that_is_on_the_channel_is_not_sent_again(self):
        for there in (POST.title.upper(), "The Fox", "The Fox | Another Trap"):    # by hand, titles were sometimes shorter
            with self.subTest(there):
                self.setUp()
                self.fake.add({"snippet": {"title": there}})
                with self.assertRaises(youtube.AlreadyThere) as caught:
                    self.plan()
                self.assertIn(there, str(caught.exception))
                self.assertNotIn("start", self.fake.log)

    def test_a_similar_title_is_another_film(self):
        self.fake.add({"snippet": {"title": "The Fox and the King"}})
        self.plan()
        self.assertEqual(len(self.fake.videos), 2)


class ReadBack(WithFilm):
    def differences(self):
        return youtube.differences(Google({**KEY, "refresh_token": REFRESH}, self.fake.addresses), "video-1", self.wanted)

    def test_all_as_planned(self):
        self.plan()
        self.fake.videos["video-1"]["status"]["publishAt"] = "2026-12-30T18:00:00.000+01:00"   # the same moment
        self.assertEqual(self.differences(), [])

    def test_each_difference_is_named(self):
        for part, name, value in (("snippet", "title", "Other"), ("snippet", "description", ""), ("snippet", "defaultLanguage", "de"), ("status", "privacyStatus", "public"),
                                  ("status", "publishAt", None), ("status", "publishAt", "2026-12-30T18:00:00Z"),
                                  ("status", "selfDeclaredMadeForKids", True)):
            with self.subTest(name=name, value=value):
                self.setUp()
                self.plan()
                self.fake.videos["video-1"][part][name] = value
                if value is None:
                    del self.fake.videos["video-1"][part][name]
                self.assertEqual(len(self.differences()), 1)
                self.assertIn(name, self.differences()[0])

    def test_a_film_that_youtube_cannot_use_is_named(self):
        self.plan()
        for state, bad in (("uploaded", 0), ("processed", 0), ("failed", 1), ("rejected", 1), ("deleted", 1)):
            with self.subTest(state):
                self.fake.videos["video-1"]["status"]["uploadStatus"] = state
                self.assertEqual(len(self.differences()), bad)

    def test_a_missing_video_is_a_difference(self):
        self.assertEqual(len(self.differences()), 1)


class Command(unittest.TestCase):
    """The command for one video. It shows everything first and sends only with the word "send"."""
    NAME = "auto-posting-test"

    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.dir = Path(temp.name)
        cls.film = clip(cls.dir / "The Fox.mp4")
        clip(cls.dir / "silent.mp4", sound="none")
        for name in ("The Fox", "silent"):
            (cls.dir / f"{name}.txt").write_text(text(title="The Fox | Trap", times="", description="Line 1\n\nLine 3"), "utf-8")

    def setUp(self):
        self.fake = FakeGoogle()
        self.addCleanup(self.fake.close)
        self.addCleanup(subprocess.run, ["cmdkey", f"/delete:{self.NAME}"], capture_output=True)
        vault.save(self.NAME, {**KEY, "refresh_token": REFRESH})
        memory = tempfile.TemporaryDirectory()
        self.addCleanup(memory.cleanup)
        for where, name, value in ((settings, "VAULT", self.NAME), (settings, "MEMORY", Path(memory.name) / "memory.db"),
                                   (settings, "YOUTUBE", dict(kids=False, ai=False, advert=False, category="24", language="en", notify=True)),
                                   (google, "HOME", self.fake.addresses), (youtube, "READ_WAITS", (0, 0))):
            patch = mock.patch.object(where, name, value, create=True)
            patch.start()
            self.addCleanup(patch.stop)
        self.time = f"{datetime.now() + timedelta(days=1):%Y-%m-%d} 18:00"

    def run_main(self, *arguments):
        with redirect_stdout(io.StringIO()) as shown:
            code = youtube.main([str(argument) for argument in arguments])
        for secret in (KEY["client_secret"], REFRESH, "pass-", "session-"):
            self.assertNotIn(secret, shown.getvalue())
        return code, shown.getvalue()

    def test_channel_and_last_videos_are_shown(self):
        self.fake.add({"snippet": {"title": "Old film", "categoryId": "24"},
                       "status": {"privacyStatus": "public", "selfDeclaredMadeForKids": False}})
        code, shown = self.run_main("channel")
        self.assertEqual(code, 0)
        self.assertIn("chessbow", shown)
        self.assertIn("Old film", shown)

    def test_without_the_word_send_nothing_is_sent(self):
        code, shown = self.run_main("plan", self.film, self.time)
        self.assertEqual((code, self.fake.videos, "start" in self.fake.log), (0, {}, False))
        self.assertIn("The Fox | Trap", shown)
        self.assertIn("18:00", shown)
        self.assertIn("Nothing is sent", shown)

    def test_send(self):
        code, shown = self.run_main("plan", self.film, self.time, "send")
        self.assertEqual((code, list(self.fake.videos)), (0, ["video-1"]))
        self.assertEqual(self.fake.files["video-1"][0], self.film.read_bytes())
        self.assertEqual(self.fake.videos["video-1"]["snippet"]["description"], "Line 1\n\nLine 3")
        self.assertEqual(self.fake.videos["video-1"]["status"]["publishAt"],
                         youtube.publish_at(datetime.fromisoformat(self.time)))
        self.assertIn("video-1", shown)

    def test_send_twice_sends_once(self):
        for _ in range(2):
            self.assertEqual(self.run_main("plan", self.film, self.time, "send")[0], 0)
        self.assertEqual(len(self.fake.videos), 1)

    def test_a_video_with_a_problem_is_never_sent(self):
        for film, when in ((self.dir / "silent.mp4", self.time), (self.film, "2026-12-01 18:00"), (self.film, "tomorrow"),
                           (self.dir / "missing.mp4", self.time)):
            with self.subTest(film=film.name, when=when):
                code, shown = self.run_main("plan", film, when, "send")
                self.assertEqual((code, "start" in self.fake.log), (1, False))
                self.assertTrue(shown.strip())

    def test_open_questions_stop_everything(self):
        with mock.patch.object(settings, "YOUTUBE", None):
            code, _ = self.run_main("plan", self.film, self.time, "send")
        self.assertEqual((code, "start" in self.fake.log), (1, False))

    def test_a_difference_on_youtube_is_reported(self):
        def locked(wanted, data=b"", query=None, add=self.fake.add):
            video = add(wanted, data, query)
            del video["status"]["publishAt"]
            return video
        self.fake.add = locked
        code, shown = self.run_main("plan", self.film, self.time, "send")
        self.assertEqual(code, 1)
        self.assertIn("publishAt", shown)

    def test_without_a_login_it_says_so(self):
        vault.save(self.NAME, KEY)
        code, shown = self.run_main("plan", self.film, self.time, "send")
        self.assertEqual(code, 1)
        self.assertIn("login", shown)


if __name__ == "__main__":
    unittest.main()
