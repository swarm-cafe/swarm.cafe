"""The website's server. It only listens on this machine, and runs in threads of the swarm's process.

Each open page has one lasting connection. It gets its whole content at once, and again whenever that has changed. What
you do on a page goes to the outer loop (writes.py). Nothing here uses a core or writes a database.
"""

import errno
import hashlib
import json
import mimetypes
import socket
import sqlite3
import sys
import threading
import time
from collections.abc import Callable, Mapping
from contextlib import suppress
from dataclasses import asdict
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, cast, override
from urllib.parse import parse_qs, unquote

from swarm_cafe.connectors.github_login import NotAsked
from swarm_cafe.connectors.merge_requests import Refused, SignInRefused, Unreachable
from swarm_cafe.core.inputs import NotAllowed
from swarm_cafe.home import Damaged, Home
from swarm_cafe.projects.changing import InUse, WrongAt
from swarm_cafe.projects.commands import RefusedAt
from swarm_cafe.projects.projects import Projects
from swarm_cafe.projects.store import Refusal
from swarm_cafe.runner.desk import Desk, NobodyThere
from swarm_cafe.runner.record import Cut
from swarm_cafe.settings import Wrong
from swarm_cafe.store.versions import CHAIN, Chain
from swarm_cafe.website.changes import Changes
from swarm_cafe.website.data import Hits, Missing, Page, Sent, Suggestions
from swarm_cafe.website.pages import Follows, Read, page
from swarm_cafe.website.pages.read import number
from swarm_cafe.website.pages.run import output
from swarm_cafe.website.pages.search import search
from swarm_cafe.website.pages.shell import only, project_in, shell
from swarm_cafe.website.pages.suggestions import suggestions
from swarm_cafe.website.signing_in import CAME_BACK, SETTINGS, SigningIn
from swarm_cafe.website.writes import write

HOST = "127.0.0.1"
POLICY = (
    "default-src 'none'; script-src 'self'; style-src 'self'; font-src 'self'; img-src 'self'; connect-src 'self'; "
    "frame-ancestors 'none'; base-uri 'none'; form-action 'self' https://github.com"
)
LARGEST = 1_000_000  # bytes of a request
ALIVE = 5.0  # seconds between two signs of life. Only when one is sent, it's noticed that a page has gone
LOOKS = 0.5  # seconds between two looks at the record of a run, since nobody says when a line was written into it
_PAUSE = 0.1  # seconds between two looks at the same page, as a working swarm saves something all the time
_FINISHES = 0.5  # seconds that answers get to end by themselves when the server stops
_CUT = 1.5  # and that their threads get to notice that their connection was ended
# what the machine says about them can be wrong
_TYPES = {".js": "text/javascript", ".mjs": "text/javascript", ".css": "text/css", ".json": "application/json"}


def refused(headers: Mapping[str, str], port: int) -> bool:
    """Whether a request comes from another website. Those can send some here too, and can have their name lead to this
    machine. `port`: the server's own."""
    own = {f"{name}:{port}" for name in ("localhost", HOST)}
    origin = headers.get("Origin")
    # browsers leave out the origin when a website only loads something, like a picture or a frame, but say this
    opened = [headers.get(f"Sec-Fetch-{name}") for name in ("Mode", "Dest")] == ["navigate", "document"]
    foreign = headers.get("Sec-Fetch-Site") == "cross-site" and not opened  # a link may lead here
    known = origin is None or origin in {f"http://{host}" for host in own}
    return headers.get("Host") not in own or not known or foreign


def file_of(folder: Path, name: str) -> tuple[bytes, str] | None:
    """What is in a file of this folder, and its type. None: there is no such file in it."""
    try:
        file = (folder / name).resolve()
        content = file.read_bytes() if file.is_relative_to(folder.resolve()) else None
    except OSError, ValueError:  # ValueError: a name that no file can have
        return None
    if content is None:
        return None
    kind = _TYPES.get(Path(name).suffix) or mimetypes.guess_type(name)[0] or "application/octet-stream"
    return content, f"{kind}; charset=utf-8" if kind.startswith("text/") else kind


class Website:
    def __init__(
        self,
        home: Home,
        projects: Desk[Projects],
        changes: Changes,
        port: int,
        files: Path,
        clock: Callable[[], datetime],
        *,
        chain: Chain = CHAIN,
        in_use: InUse | None = None,
        signing_in: SigningIn | None = None,
    ):
        """`projects`: the outer loop. `files`: the built website. `chain`: that of the projects' databases. `in_use`:
        the settings with which the outer loop runs. `signing_in`: without it, nobody can sign in there."""
        self.projects = projects
        self.changes = changes
        self.files = files
        self.signing_in = signing_in
        self.stopping = threading.Event()
        self._home = home
        self._port = port
        self._clock = clock
        self._chain = chain
        self._in_use = in_use
        index = file_of(files, "index.html")  # which names all other files, and those are named after what is in them
        self._version = "" if index is None else hashlib.sha256(index[0]).hexdigest()[:16]
        self._server: _Server | None = None
        self._serving: threading.Thread | None = None

    @property
    def server_address(self) -> tuple[str, int]:
        assert self._server is not None
        return HOST, self._server.server_port

    def start(self) -> None:
        """From then on it answers. Raises `Refusal` when the port is taken."""
        try:
            self._server = _Server(self, self._port)
        except OSError as error:
            if error.errno != errno.EADDRINUSE:
                raise
            how = f'Set another one in {self._home.shared}, as "port: <number>"'
            raise Refusal(f"port: {self._port} is in use by another program. {how}") from None
        if self.signing_in is not None:
            self.signing_in.address = f"http://localhost:{self._server.server_port}"
        self._serving = threading.Thread(target=self._server.serve_forever, args=(0.2,), name="website", daemon=True)
        self._serving.start()

    def stop(self) -> None:
        """Refuses what still waits for the outer loop, and ends every connection. Again, or before it was started, it
        does nothing. The loop works nothing off any more by then. It returns within 3 seconds, and sign-ins that are
        going on get up to 10 more."""
        if self._server is None or self._serving is None or self.stopping.is_set():
            return
        self.stopping.set()
        self.projects.close()  # first, so that those who asked still get their answer
        self.changes.changed()  # so that the open pages notice it
        self._server.shutdown()
        self._serving.join()
        self._server.server_close()
        self._server.end_connections()
        if self.signing_in is not None:
            self.signing_in.stop()

    def _read(self) -> Read:
        signing_in = None if self.signing_in is None else self.signing_in.shown()
        return Read(self._home, self._clock(), self._chain, self._in_use, signing_in)

    def content(self, address: str, selected: str | None = None, follows: Follows | None = None) -> Sent:
        """What the page at this address shows now. `selected`: the project that you were in before. `follows`: of the
        same page, when it has looked before."""
        found: Page
        around = only(self._version, self._home.namespace)  # when not even the shared database can be read
        try:
            with self._read() as read:
                around = shell(read, address, selected, around)
                found = page(read, address, follows)
        except (Refusal, OSError) as wrong:
            its = around.project is not None and around.project == project_in(address)
            found = Missing("missing", str(wrong), (around.note_leads_to or "settings") if its else None)
        return Sent(around, found)

    def suggestions(self, project: str, typed: str) -> Suggestions:
        with self._read() as read:
            return suggestions(read, project, typed)

    def search(self, words: str, project: str | None) -> Hits:
        """`project`: only there and in `#help`. None: everywhere."""
        with self._read() as read:
            return search(read, words, project)

    def output(self, address: str, line: int, part: Cut) -> tuple[str, str] | None:
        """The name of a file and what is in it: all of what the page of this run or this ticket has cut."""
        with self._read() as read:
            return output(read, address, line, part)


class _Server(ThreadingHTTPServer):
    allow_reuse_port = False  # or two servers could share one
    daemon_threads = True
    request_queue_size = 64

    def __init__(self, website: Website, port: int):
        self.website = website
        self._open: dict[socket.socket, threading.Thread] = {}
        super().__init__((HOST, port), _Handler)

    @override
    def process_request(self, request: Any, client_address: Any) -> None:
        """As the original does it, but it's known who still answers."""
        name = f"website answers {client_address[1]}"
        answering = threading.Thread(target=self._answer, args=(request, client_address), name=name, daemon=True)
        self._open[request] = answering
        answering.start()

    def _answer(self, request: socket.socket, client_address: Any) -> None:
        try:
            self.process_request_thread(request, client_address)
        finally:
            del self._open[request]

    def end_connections(self) -> None:
        """Once no new ones come. Some browsers connect before they have something to ask, and never end that."""
        there = list(self._open.items())
        _join([thread for _, thread in there], _FINISHES)
        for connection, thread in there:
            if thread.is_alive():
                with suppress(OSError):  # it has just ended
                    connection.shutdown(socket.SHUT_RDWR)
        _join([thread for _, thread in there], _CUT)

    @override
    def handle_error(self, request: Any, client_address: Any) -> None:
        if not isinstance(sys.exception(), OSError):  # else whoever asked has gone
            super().handle_error(request, client_address)


def _join(threads: list[threading.Thread], seconds: float) -> None:
    """All of them together get this long."""
    end = time.monotonic() + seconds
    for thread in threads:
        thread.join(max(0.0, end - time.monotonic()))


class _Handler(BaseHTTPRequestHandler):
    timeout = 60  # a connection that says nothing doesn't keep its thread for ever

    @property
    def _website(self) -> Website:
        return cast(_Server, self.server).website

    def do_GET(self) -> None:
        if self._refused():
            return
        path, _, query = self.path.partition("?")
        if path == "/live":
            asked = parse_qs(query)
            if "page" not in asked:
                return self._wrong(400, "It has to say which page")
            return self._live(asked["page"][0], asked.get("project", [None])[0])
        if path == "/api/suggestions":
            return self._suggest(parse_qs(query))
        if path == "/api/search":
            return self._search(parse_qs(query))
        if path == "/api/output":
            return self._output(parse_qs(query))
        if path == CAME_BACK:
            return self._came_back(parse_qs(query))
        files = self._website.files
        # what is no file is the address of a page
        found = file_of(files, unquote(path).removeprefix("/")) or file_of(files, "index.html")
        if found is None:
            return self._wrong(404, "The website isn't built")
        self._send(200, *found)

    def do_POST(self) -> None:
        length = self.headers.get("Content-Length", "0")
        if not length.isdecimal() or int(length) > LARGEST:
            return self._wrong(413, "The request is too large")
        body = self.rfile.read(int(length))  # before anything is answered, or the answer could get lost
        if self._refused():
            return
        if not self.path.startswith("/api/"):
            return self._wrong(404, "There is nothing here")
        try:
            given: object = json.loads(body)
        except ValueError, RecursionError:
            given = None
        if not isinstance(given, dict):
            return self._wrong(400, "This isn't what the website sends")
        try:
            what = self.path.removeprefix("/api/")
            answer = write(self._website.projects, self._website.signing_in, what, cast(dict[str, Any], given))
        except Wrong as wrong:
            self._wrong(400, str(wrong), wrong.field if isinstance(wrong, WrongAt) else None)
        except (Refusal, NotAllowed, NobodyThere, Damaged) as wrong:
            text = wrong.on_the_website if isinstance(wrong, Damaged) else str(wrong)
            self._wrong(409, text, wrong.field if isinstance(wrong, RefusedAt) else None)
        except (OSError, sqlite3.Error) as error:  # such as a full disk
            self._wrong(409, f"It couldn't be saved: {error}")
        else:
            self._json(200, answer)

    def _suggest(self, asked: Mapping[str, list[str]]) -> None:
        if not {"project", "typed"} <= asked.keys():
            return self._wrong(400, "It has to say in which project, and what was typed")
        try:
            found = self._website.suggestions(asked["project"][0], asked["typed"][0])
        except (Refusal, OSError) as wrong:
            return self._wrong(409, str(wrong))
        self._json(200, asdict(found))

    def _search(self, asked: Mapping[str, list[str]]) -> None:
        if "words" not in asked:
            return self._wrong(400, "It has to say what is searched")
        try:
            found = self._website.search(asked["words"][0], asked.get("project", [None])[0])
        except (Refusal, OSError) as wrong:
            return self._wrong(409, str(wrong))
        self._json(200, asdict(found))

    def _output(self, asked: Mapping[str, list[str]]) -> None:
        line, part = number(asked.get("line", [None])[0]), asked.get("part", [None])[0]
        if "run" not in asked or line is None or (part != "text" and part != "output"):
            return self._wrong(
                400, "It has to say of which run or ticket, from which line, and whether the text or the output"
            )
        try:
            found = self._website.output(asked["run"][0], line, part)
        except (Refusal, OSError) as wrong:
            return self._wrong(409, str(wrong))
        if found is None:
            return self._wrong(404, "There is nothing here")
        name, text = found
        more = {"Content-Disposition": f'attachment; filename="{name}"'}
        self._send(200, text.encode(errors="replace"), "text/plain; charset=utf-8", more)

    def _came_back(self, asked: Mapping[str, list[str]]) -> None:
        """GitHub sends the browser here when it has made an app. The code is taken once, and only with its state."""
        signing_in, state, code = self._website.signing_in, asked.get("state", [""])[0], asked.get("code", [""])[0]
        try:
            if signing_in is None:
                raise NotAsked
            status, to = 302, signing_in.came_back(state, code)
        except NotAsked:
            return self._wrong(404, "There is nothing here")
        except Refused, Unreachable, SignInRefused, Damaged, OSError:
            status, to = 303, SETTINGS  # which says what is wrong
        self._send(status, b"", "text/plain; charset=utf-8", {"Location": to})

    def _live(self, address: str, selected: str | None) -> None:
        """Until the page or the server has gone."""
        website = self._website
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        last, wrote, follows = b"", time.monotonic(), Follows()
        with suppress(OSError):  # the page has gone
            while not website.stopping.is_set():
                known, looked = website.changes.newer(-1, 0), time.monotonic()  # from before it looks
                content = _packed(asdict(website.content(address, selected, follows)))
                if content != last:
                    self.wfile.write(b"data: " + content + b"\n\n")
                    last, wrote = content, time.monotonic()
                while True:
                    if (left := wrote + ALIVE - time.monotonic()) <= 0:
                        self.wfile.write(b": still here\n\n")
                        left, wrote = ALIVE, time.monotonic()
                    patience = left if follows.file is None else min(left, LOOKS)
                    if website.changes.newer(known, patience) > known or follows.has_more():
                        break
                website.stopping.wait(max(0.0, looked + _PAUSE - time.monotonic()))

    def _refused(self) -> bool:
        if not refused(cast(Mapping[str, str], self.headers), cast(_Server, self.server).server_port):
            return False
        self._wrong(403, "This is only for the website itself")
        return True

    def _wrong(self, status: int, why: str, field: str | None = None) -> None:
        self._json(status, {"error": why, "field": field})

    def _json(self, status: int, content: Mapping[str, Any]) -> None:
        self._send(status, _packed(content), "application/json")

    def _send(self, status: int, content: bytes, kind: str, more: Mapping[str, str] = {}) -> None:
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(content)))
        for name, value in more.items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(content)

    @override
    def end_headers(self) -> None:
        """What every answer has, also one that something is wrong with."""
        self.send_header("Content-Security-Policy", POLICY)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cache-Control", "no-store")
        super().end_headers()

    @override
    def log_message(self, format: str, *args: Any) -> None:
        pass


def _packed(content: Mapping[str, Any]) -> bytes:
    return json.dumps(content, ensure_ascii=False).encode()
