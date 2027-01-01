import io
import json
import subprocess
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

from autopost import google, settings, vault
from autopost.google import RIGHT, Google, NoAnswer, Refused
from tests.fake_google import KEY, REFRESH, FakeGoogle

NAME = "auto-posting-test"    # the real entry in the Windows store is never touched by a test


def open_quietly(address):
    try:
        with urllib.request.urlopen(address) as page:
            return page.read().decode()
    except urllib.error.HTTPError as error:
        error.close()


def browser(page):
    """Opens the page like a browser, while the program waits."""
    threading.Thread(target=open_quietly, args=(page,)).start()


class WithGoogle(unittest.TestCase):
    def setUp(self):
        self.fake = FakeGoogle()
        self.addCleanup(self.fake.close)
        self.google = Google({**KEY, "refresh_token": REFRESH}, self.fake.addresses)


class Login(WithGoogle):
    def login(self, open_page=browser, patience=5):
        return google.login(KEY, open_page, self.fake.addresses, patience)

    def test_login_gives_the_lasting_key(self):
        self.assertEqual(self.login(), (REFRESH, None))
        self.assertEqual((self.fake.asked["client_id"], self.fake.asked["scope"]), (KEY["client_id"], RIGHT))
        self.assertTrue(self.fake.asked["redirect_uri"].startswith("http://127.0.0.1:"))

    def test_the_page_promises_nothing(self):
        for self.fake.says_no in (False, True):     # the page cannot know yet if the login works
            shown = []
            opener = threading.Thread(target=lambda: shown.append(open_quietly(address[0])))
            address = []
            try:
                self.login(lambda page: (address.append(page), opener.start()))
            except Refused:
                pass
            opener.join()
            self.assertIn("close this page", shown[0])
            self.assertNotIn("Done", shown[0])

    def test_no_is_a_no(self):
        self.fake.says_no = True
        with self.assertRaises(Refused):
            self.login()

    def test_an_answer_from_somebody_else_is_ignored(self):
        def stranger_first(page):
            open_quietly(page.rpartition("/")[0] + "/?code=stolen&state=wrong")
            open_quietly(page)
        self.assertEqual(self.login(lambda page: threading.Thread(target=stranger_first, args=(page,)).start())[0], REFRESH)

    def test_waiting_for_the_login_ends(self):
        with self.assertRaises(Refused):
            self.login(lambda page: None, patience=0.2)

    def test_a_missing_right_is_noticed(self):
        self.fake.gives = "openid"     # the person can leave out the tick for YouTube
        with self.assertRaises(Refused):
            self.login()


class Calls(WithGoogle):
    def test_reads_the_channel(self):
        self.assertEqual(self.google.get("channels", part="snippet", mine="true")["items"][0]["snippet"]["title"], "chessbow")

    def test_one_pass_is_used_until_it_ends(self):
        for _ in range(3):
            self.google.get("channels", mine="true")
        self.assertEqual(self.fake.log.count("token"), 1)

    def test_a_new_pass_comes_when_the_old_one_ends(self):
        self.fake.lasts = 30
        for _ in range(2):
            self.google.get("channels", mine="true")
        self.assertEqual(self.fake.log.count("token"), 2)

    def test_an_ended_login_has_a_name(self):
        self.fake.login_ended = True
        with self.assertRaises(Refused) as caught:
            self.google.get("channels", mine="true")
        self.assertEqual(caught.exception.reason, "invalid_grant")

    def test_no_internet(self):
        self.fake.gone = True
        with self.assertRaises(NoAnswer):
            self.google.get("channels", mine="true")

    def test_no_message_shows_a_key(self):
        self.google.get("channels", mine="true")
        self.fake.login_ended, self.fake.passes = True, set()
        new = Google({**KEY, "refresh_token": REFRESH}, self.fake.addresses)
        for bad, gone in ((self.google, False), (new, False), (new, True)):   # old pass, ended login, no internet
            self.fake.gone = gone
            with self.assertRaises((Refused, NoAnswer)) as caught:
                bad.get("channels", mine="true")
            shown = f"{caught.exception} {caught.exception!r} {bad} {bad!r} {caught.exception.__cause__}"
            for secret in (KEY["client_secret"], REFRESH, "pass-1"):
                self.assertNotIn(secret, shown)


class Vault(unittest.TestCase):
    def setUp(self):
        self.addCleanup(subprocess.run, ["cmdkey", f"/delete:{NAME}"], capture_output=True)
        store = mock.patch.object(settings, "VAULT", NAME, create=True)
        store.start()
        self.addCleanup(store.stop)

    def run_main(self, *arguments):
        with redirect_stdout(io.StringIO()) as shown:
            code = google.main(list(arguments))
        return code, shown.getvalue()

    def test_what_goes_in_comes_out(self):
        for secret in ({"a": "1"}, {"a": "Légal 🏠", "b": "x" * 900}):
            vault.save(NAME, secret)
            self.assertEqual(vault.load(NAME), secret)

    def test_nothing_stored(self):
        self.assertEqual(vault.load(NAME), {})

    def test_key_file_goes_into_the_store_and_is_not_shown(self):
        with tempfile.TemporaryDirectory() as folder:
            file = Path(folder) / "client_secret.json"
            file.write_text(json.dumps({"installed": {**KEY, "project_id": "p", "token_uri": "t"}}), "utf-8")
            code, shown = self.run_main("key", str(file))
        self.assertEqual((code, vault.load(NAME)), (0, KEY))
        self.assertNotIn(KEY["client_secret"], shown)

    def test_login_is_added_to_the_key(self):
        fake = FakeGoogle()
        self.addCleanup(fake.close)
        vault.save(NAME, KEY)
        with mock.patch.object(google, "HOME", fake.addresses, create=True), mock.patch("webbrowser.open", browser):
            code, shown = self.run_main("login")
        self.assertEqual((code, vault.load(NAME)), (0, {**KEY, "refresh_token": REFRESH}))
        self.assertNotIn(REFRESH, shown)

    def test_a_login_that_ends_soon_is_said_at_once(self):
        fake = FakeGoogle()
        self.addCleanup(fake.close)
        vault.save(NAME, KEY)
        with mock.patch.object(google, "HOME", fake.addresses), mock.patch("webbrowser.open", browser):
            self.assertNotIn("days", self.run_main("login")[1])
            fake.login_lasts = {"refresh_token_expires_in": 604799}
            self.assertIn("7 days", self.run_main("login")[1])

    def test_login_without_a_key_is_explained(self):
        code, shown = self.run_main("login")
        self.assertEqual(code, 1)
        self.assertIn("key", shown)


if __name__ == "__main__":
    unittest.main()
