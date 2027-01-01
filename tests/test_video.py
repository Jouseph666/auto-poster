import tempfile
import unittest
from pathlib import Path

from autopost import video
from tests.helpers import clip


class LookAt(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.dir = Path(temp.name)

    def test_normal_video(self):
        path = clip(self.dir / "Légal's fox, 100% & more.mp4", seconds=4, size="270x480")
        seen = video.look_at(path)
        self.assertAlmostEqual(seen.seconds, 4, delta=0.1)
        self.assertEqual((seen.width, seen.height, seen.fps, seen.codec), (270, 480, 30, "h264"))
        self.assertEqual(seen.size, path.stat().st_size)
        self.assertGreater(seen.loudest, -40)
        self.assertTrue(seen.index_first)

    def test_silent_sound_track_is_measured_as_silent(self):
        # Instagram takes such a reel without any error, so only the measured loudness helps.
        self.assertLess(video.look_at(clip(self.dir / "silent.mp4", sound="silent")).loudest, -80)

    def test_video_without_sound_track(self):
        self.assertIsNone(video.look_at(clip(self.dir / "none.mp4", sound="none")).loudest)

    def test_index_at_the_end_is_seen(self):
        self.assertFalse(video.look_at(clip(self.dir / "end.mp4", index_first=False)).index_first)

    def test_broken_or_cut_off_file_is_reported(self):
        end = clip(self.dir / "end whole.mp4", index_first=False).read_bytes()
        first = clip(self.dir / "first whole.mp4", index_first=True).read_bytes()
        cases = {"empty": b"", "no video": b"this is text", "cut off": end[:len(end) // 2],
                 # The copy was interrupted: the video tools still call this file fine.
                 "cut off, index first": first[:len(first) // 2]}
        for name, content in cases.items():
            with self.subTest(name):
                path = self.dir / f"{name}.mp4"
                path.write_bytes(content)
                with self.assertRaises(video.Unreadable):
                    video.look_at(path)


if __name__ == "__main__":
    unittest.main()
