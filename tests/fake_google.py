"""A small Google on this laptop, only for the tests. It follows Google's official pages:
https://developers.google.com/youtube/v3/guides/using_resumable_upload_protocol
https://developers.google.com/identity/protocols/oauth2/native-app"""
import base64
import hashlib
import json
import re
import socket
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qsl, urlencode, urlsplit

from autopost.google import RIGHT, Addresses

KEY = {"client_id": "123-test.apps.googleusercontent.com", "client_secret": "test-client-secret"}
REFRESH = "test-refresh-token"


def only_this_laptop(event, args):
    if event == "socket.connect" and args[1][0] != "127.0.0.1":
        raise PermissionError(f"A test wanted to leave the laptop: {args[1]}")


sys.addaudithook(only_this_laptop)


class FakeGoogle:
    def __init__(self):
        self.asked, self.passes, self.log = {}, set(), []
        self.videos, self.files, self.sessions = {}, {}, {}
        self.trouble = []            # what goes wrong with the next file requests, one after the other
        self.says_no = self.login_ended = False
        self.gone = False            # like no internet: every connection breaks
        self.gives, self.lasts = RIGHT, 3599
        self.login_lasts = {}        # Google adds a field only if the login itself ends
        fake = self

        class Door(BaseHTTPRequestHandler):
            def parse_request(self):
                return super().parse_request() and not (fake.gone and (fake.drop(self) or True))

            def do_GET(self):
                fake.get(self, urlsplit(self.path).path, dict(parse_qsl(urlsplit(self.path).query)))

            def do_POST(self):
                fake.post(self, self.path, self.rfile.read(int(self.headers["Content-Length"])))

            def do_PUT(self):
                fake.put(self, dict(parse_qsl(urlsplit(self.path).query)))

            def log_message(self, *_):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Door)
        self.home = f"http://127.0.0.1:{self.server.server_port}"
        self.addresses = Addresses(*(self.home + door for door in ("/auth", "/token", "/youtube/v3/", "/upload/youtube/v3/videos")))
        threading.Thread(target=self.server.serve_forever, args=(0.02,), daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()

    def reply(self, door, code, content=None, **headers):
        body = b"" if content is None else json.dumps(content).encode()
        door.send_response(code)
        for name, value in {"Content-Length": len(body), **headers}.items():
            door.send_header(name, value)
        door.end_headers()
        door.wfile.write(body)

    def refuse(self, door, code, reason):
        self.reply(door, code, {"error": {"code": code, "message": f"Text about {reason}", "errors": [{"reason": reason}]}})

    def drop(self, door):
        door.close_connection = True
        door.connection.shutdown(socket.SHUT_RDWR)

    def allowed(self, door):
        if door.headers.get("Authorization", "").removeprefix("Bearer ") in self.passes:
            return True
        self.reply(door, 401, {"error": {"message": "Bad pass", "errors": [{"reason": "authError"}], "sent": door.headers["Authorization"]}})

    def get(self, door, path, query):
        self.log.append(path)
        if path == "/auth":
            self.asked = query
            back = {"error": "access_denied"} if self.says_no else {"code": "one-time-code", "scope": self.gives}
            self.reply(door, 302, Location=query["redirect_uri"] + "?" + urlencode({"state": query["state"], **back}))
        elif self.allowed(door):
            if path.endswith("/channels"):
                items = [{"id": "UC-test", "snippet": {"title": "chessbow"},
                          "contentDetails": {"relatedPlaylists": {"uploads": "UU-test"}}}]
            elif path.endswith("/playlistItems"):
                items = [{"contentDetails": {"videoId": name}} for name in reversed(self.videos)]
            else:
                items = [self.videos[name] for name in query["id"].split(",") if name in self.videos]
            self.reply(door, 200, {"items": items})

    def post(self, door, path, body):
        if path == "/token":
            return self.token(door, dict(parse_qsl(body.decode())))
        self.log.append("start")
        if self.allowed(door):
            name = f"session-{len(self.sessions) + 1}"
            self.sessions[name] = {"wanted": json.loads(body), "query": dict(parse_qsl(urlsplit(path).query)), "data": b"",
                                   "size": int(door.headers["X-Upload-Content-Length"]), "answer": None}
            self.reply(door, 200, Location=f"{self.home}/upload/youtube/v3/videos?uploadType=resumable&upload_id={name}")

    def token(self, door, form):
        self.log.append("token")
        right = {**form, **KEY} == form
        if form["grant_type"] == "authorization_code":
            hashed = base64.urlsafe_b64encode(hashlib.sha256(form["code_verifier"].encode()).digest()).decode().rstrip("=")
            right &= form["code"] == "one-time-code" and form["redirect_uri"] == self.asked["redirect_uri"]
            right &= hashed == self.asked["code_challenge"] and self.asked["code_challenge_method"] == "S256"
        else:
            right &= form["refresh_token"] == REFRESH and not self.login_ended
        if not right:
            return self.reply(door, 400, {"error": "invalid_grant", "error_description": "Bad Request", "sent": form})
        self.passes.add(new := f"pass-{len(self.passes) + 1}")
        self.reply(door, 200, {"access_token": new, "expires_in": self.lasts, "refresh_token": REFRESH, "scope": self.gives,
                              **self.login_lasts})

    def put(self, door, query):
        """The file, or the question how much of it has arrived."""
        length, span = int(door.headers["Content-Length"]), door.headers.get("Content-Range", "")
        asks = span.startswith("bytes */")
        self.log.append("ask" if asks else "file")
        trouble = self.trouble.pop(0) if self.trouble else None
        session = self.sessions.get(query["upload_id"])
        if trouble == "cut in the middle":
            session["data"] += door.rfile.read(length // 2)
            return self.drop(door)
        sent = door.rfile.read(length)
        if trouble == "takes nothing":
            sent = b""
        if isinstance(trouble, int):
            return self.refuse(door, trouble, "testTrouble")
        if not session:
            return self.refuse(door, 404, "notFound")
        if not self.allowed(door):
            return
        if not asks and not session["answer"]:
            first = int(re.match(r"bytes (\d+)-", span)[1]) if span else 0
            if first == len(session["data"]):       # Google takes only the byte that comes next
                session["data"] += sent
            if len(session["data"]) == session["size"]:
                session["answer"] = self.add(session["wanted"], session["data"], session["query"])
        if trouble == "answer lost":
            return self.drop(door)
        if session["answer"]:
            return self.reply(door, 200 if asks else 201, session["answer"])
        self.reply(door, 308, **({"Range": f"bytes=0-{len(session['data']) - 1}"} if session["data"] else {}))

    def add(self, wanted, data=b"", query=None):
        name = f"video-{len(self.videos) + 1}"
        self.videos[name] = {"id": name, **json.loads(json.dumps(wanted))}
        self.files[name] = (data, query)
        return self.videos[name]
