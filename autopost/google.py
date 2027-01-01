"""The way to Google: one login in the browser, then signed requests. Keys are never printed."""
import base64
import hashlib
import http.client
import json
import secrets
import sys
import time
import urllib.error
import urllib.request
import webbrowser
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit

from autopost import settings, vault

RIGHT = "https://www.googleapis.com/auth/youtube.force-ssl"
SHORT_TROUBLE = (500, 502, 503, 504)


@dataclass(frozen=True)
class Addresses:
    login: str = "https://accounts.google.com/o/oauth2/v2/auth"
    token: str = "https://oauth2.googleapis.com/token"
    api: str = "https://www.googleapis.com/youtube/v3/"
    upload: str = "https://www.googleapis.com/upload/youtube/v3/videos"


HOME = Addresses()


class Refused(Exception):
    """Google said no. Trying again does not help."""
    reason = ""


class NoAnswer(Exception):
    """No answer, or only a short problem at Google. Trying again can help."""


def call(method: str, address: str, headers: dict, data=None):
    """One request. Returns code, headers and content, also when the answer is an error."""
    try:
        with urllib.request.urlopen(urllib.request.Request(address, data, headers, method=method), timeout=60) as answer:
            return answer.status, answer.headers, answer.read()
    except urllib.error.HTTPError as error:
        with error:
            return error.code, error.headers, error.read()
    except (OSError, http.client.HTTPException) as error:
        raise NoAnswer(f"No answer from the internet ({type(error).__name__}).") from None


def problem(code: int, content: bytes) -> Exception:
    """Google's error answer as an exception."""
    try:
        told = json.loads(content)
    except ValueError:
        told = {}
    error = told.get("error", {})
    if isinstance(error, str):
        reason, text = error, told.get("error_description", "")
    else:
        reason, text = (error.get("errors") or [{}])[0].get("reason", ""), error.get("message", "")
    found = (NoAnswer if code in SHORT_TROUBLE else Refused)(f"Google says {code} {reason}: {text}")
    found.reason = reason
    return found


def ask_token(addresses: Addresses, key: dict, **form) -> dict:
    form |= {name: key[name] for name in ("client_id", "client_secret")}
    code, _, content = call("POST", addresses.token, {"Content-Type": "application/x-www-form-urlencoded"}, urlencode(form).encode())
    if code != 200:
        raise problem(code, content)
    return json.loads(content)


def login(key: dict, open_page, addresses=HOME, patience=300) -> tuple[str, int | None]:
    """Opens Google's page, where the person allows the tool. Returns the login and, if it ends, in how many seconds.
    https://developers.google.com/identity/protocols/oauth2/native-app"""
    proof, state = secrets.token_urlsafe(64), secrets.token_urlsafe(32)
    hashed = base64.urlsafe_b64encode(hashlib.sha256(proof.encode()).digest()).decode().rstrip("=")
    result = {}

    class Page(BaseHTTPRequestHandler):
        def do_GET(self):
            query = dict(parse_qsl(urlsplit(self.path).query))
            if self.path == "/start":
                self.send_response(302)
                self.send_header("Location", f"{addresses.login}?{urlencode(question)}")
                self.end_headers()
            elif query.get("state") == state:
                # The script takes the one-time code out of the address line.
                self.show(200, "You can close this page now.<script>history.replaceState(0, '', '/')</script>")
                result.update(query)
            else:
                self.show(404, "There is nothing here.")

        def show(self, code, text):
            self.send_response(code)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(text.encode())

        def log_message(self, *_):
            pass    # the address holds the one-time code, so it is written nowhere

    with ThreadingHTTPServer(("127.0.0.1", 0), Page) as server:
        here = f"http://127.0.0.1:{server.server_port}"
        question = {"client_id": key["client_id"], "redirect_uri": here, "response_type": "code", "scope": RIGHT, "state": state,
                    "code_challenge": hashed, "code_challenge_method": "S256", "access_type": "offline", "prompt": "consent"}
        server.timeout = 0.1
        open_page(here + "/start")
        end = time.monotonic() + patience
        while not result:
            if time.monotonic() > end:
                raise Refused("Nobody answered on Google's page in time. Please start the login again.")
            server.handle_request()
    if "code" not in result:
        raise Refused("The access was not allowed on Google's page.")
    answer = ask_token(addresses, key, grant_type="authorization_code", code=result["code"], code_verifier=proof, redirect_uri=here)
    if RIGHT not in answer.get("scope", "").split():
        raise Refused("The right for YouTube is missing. Please log in again and leave the tick for YouTube.")
    return answer["refresh_token"], answer.get("refresh_token_expires_in")


class Google:
    """Signed requests. Gets a new pass by itself when the old one ends."""

    def __init__(self, stored: dict, addresses=HOME):
        self.addresses, self._stored, self._pass, self._end = addresses, stored, "", 0.0

    def access(self) -> dict:
        if time.monotonic() >= self._end:
            answer = ask_token(self.addresses, self._stored, grant_type="refresh_token", refresh_token=self._stored["refresh_token"])
            self._pass, self._end = answer["access_token"], time.monotonic() + answer["expires_in"] - 60
        return {"Authorization": f"Bearer {self._pass}"}

    def get(self, what: str, **query) -> dict:
        code, _, content = call("GET", f"{self.addresses.api}{what}?{urlencode(query)}", self.access())
        if code != 200:
            raise problem(code, content)
        return json.loads(content)


def connect() -> Google:
    """With the login that is stored on this laptop."""
    stored = vault.load(settings.VAULT)
    if "refresh_token" not in stored:
        raise Refused("There is no Google login yet.")
    return Google(stored, HOME)


def main(arguments: list[str]) -> int:
    if arguments[:1] == ["key"] and len(arguments) == 2:
        key = json.loads(Path(arguments[1]).read_text("utf-8"))["installed"]
        vault.save(settings.VAULT, {name: key[name] for name in ("client_id", "client_secret")})
        print("The key is stored in the credential store of Windows.")
        return 0
    if arguments[:1] != ["login"]:
        print("Use: key <file>, login, or login here")
        return 1
    stored = vault.load(settings.VAULT)
    if not stored:
        print("There is no key yet.")
        return 1
    try:
        open_page = (lambda page: print("Open this page:", page, flush=True)) if arguments[1:] == ["here"] else webbrowser.open
        lasting, ends = login(stored, open_page, HOME)
        vault.save(settings.VAULT, {**stored, "refresh_token": lasting})
    except (Refused, NoAnswer) as error:
        print(error)
        return 1
    print("The login is stored in the credential store of Windows.")
    if ends:
        print(f"Google ends it in {round(ends / 86400)} days.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
