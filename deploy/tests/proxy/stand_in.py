"""Every server behind the proxy, told apart by its port. Each answers what the
request's `X-Answers` header says it does, else 200. What each was asked is
read back at `/api/received/<X-Ask>`, and the proxy's logs at `/api/logs/`.

A download reaches Forgejo with none of the browser's headers, so it is told
apart by its credential, and answered as the request the backend had just
before it says.
"""

import json
import threading
import time
from email.message import Message
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

SERVERS = {8000: "backend", 3000: "forgejo", 3900: "garage", 8080: "frontend"}
RECEIVED = "/api/received/"
LOGS = "/api/logs/"
CREDENTIAL = "token from-the-backend"
received: dict[str, dict[str, object]] = {}


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    before: Message

    def handle_one_request(self) -> None:
        self.raw_requestline = self.rfile.readline()
        if not self.raw_requestline or not self.parse_request():
            self.close_connection = True
            return
        if self.path.startswith(RECEIVED):
            asked = received.get(self.path.removeprefix(RECEIVED), {})
            self.say(200, [], json.dumps(asked).encode())
            return
        if self.path.startswith(LOGS):
            log = Path("/var/log/nginx") / self.path.removeprefix(LOGS)
            self.say(200, [], log.read_bytes())
            return
        assert isinstance(self.server, ThreadingHTTPServer)
        server = SERVERS[self.server.server_port]
        left = int(self.headers.get("Content-Length") or 0)
        got = {
            "method": self.command,
            "path": self.path,
            "headers": {name.lower(): value for name, value in self.headers.items()},
            "length": left or self.unannounced(),
        }
        said: Message = self.headers
        if said.get("Authorization") == CREDENTIAL:
            said = Handler.before
        Handler.before = said
        received.setdefault(said.get("X-Ask", ""), {})[server] = got
        while left:
            left -= len(self.rfile.read(min(left, 1 << 20)))
        answer = json.loads(said.get("X-Answers", "{}")).get(server, {})
        if answer.get("fails"):
            self.close_connection = True
        elif answer.get("streams"):
            self.stream()
        else:
            body = answer.get("body", "").encode()
            self.say(answer.get("status", 200), answer.get("headers", []), body)

    def unannounced(self) -> int:
        """How many bytes came after headers that give no length."""
        self.connection.setblocking(False)
        held = self.rfile.read1()
        self.connection.setblocking(True)
        return len(held)

    def say(self, status: int, headers: list[tuple[str, str]], body: bytes) -> None:
        self.send_response(status)
        for name, value in headers:
            self.send_header(name, value)
        if status != 204:
            self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def stream(self) -> None:
        """One event, and then nothing for longer than a test waits."""
        self.send_response(200)
        self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(b"data: first\n\n")
        time.sleep(30)

    def log_message(self, *_: object) -> None:
        pass


class Server(ThreadingHTTPServer):
    request_queue_size = 128


for port in SERVERS:
    server = Server(("", port), Handler)
    threading.Thread(target=server.serve_forever).start()
