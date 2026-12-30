"""Delivers the review page and saves the owner's answers. It only listens on this machine.

`serve` starts it as a process of its own, which ends by itself once the owner is done. All it knows is in the folder of
the round (rounds.py), so nothing is lost when it dies.
"""

import argparse
import fcntl
import getpass
import json
import os
import re
import signal
import socket
import subprocess
import sys
import threading
import time
from collections.abc import Mapping
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import IO, Any, cast, override
from urllib.parse import unquote, urlsplit

from checks import stamp
from reviews import rounds
from reviews.changes import Pair, ReviewFailed
from reviews.rounds import Answer, runs
from swarm_cafe.website.server import file_of, refused
from website import npm

PORT = 8765
PAGE = npm.PAGE  # the built page
LARGEST = 1_000_000  # bytes of a request
PICTURE = re.compile(r"/pictures/([0-9a-f]{64}\.png)")


class Server(ThreadingHTTPServer):
    allow_reuse_port = False  # or two servers could share one
    daemon_threads = True

    def __init__(self, folder: Path, page: Path, storybook: Path, port: int):
        self.folder, self.page, self.storybook = folder, page, storybook
        super().__init__(("127.0.0.1", port), Handler)


class Handler(BaseHTTPRequestHandler):
    timeout = 60  # a connection that says nothing doesn't keep its thread for ever

    @property
    def _server(self) -> Server:
        return cast(Server, self.server)

    def do_GET(self) -> None:
        if self._refused():
            return
        path = unquote(urlsplit(self.path).path)
        picture = PICTURE.fullmatch(path)
        if path == "/api/review":
            self._json(200, rounds.review(self._server.folder))
        elif picture:
            self._file(self._server.folder / "pictures", picture[1])
        elif path.startswith("/storybook/"):
            self._file(self._server.storybook, path.removeprefix("/storybook/") or "index.html")
        else:
            self._file(self._server.page, path.removeprefix("/") or "review.html")

    def do_PUT(self) -> None:
        body = self._body()
        if body is None or self._refused():
            return
        if self.path != "/api/answers":
            return self._json(404, {"error": "There is nothing here"})
        try:
            pairs, answer = _answer(body)
            rounds.answer(self._server.folder, pairs, answer)
        except (rounds.Over, rounds.Outdated) as late:
            self._json(409, {"error": str(late), "done": isinstance(late, rounds.Over)})
        except ReviewFailed as failed:
            self._json(400, {"error": str(failed)})
        else:
            self._json(200, {})

    def do_POST(self) -> None:
        if self._body() is None or self._refused():
            return
        if self.path != "/api/done":
            return self._json(404, {"error": "There is nothing here"})
        open = rounds.done(self._server.folder)
        try:
            self._json(409 if open else 200, {"open": open})
        finally:
            if not open:  # not from this thread, which serve_forever could be waiting for
                threading.Thread(target=self._server.shutdown).start()

    def _refused(self) -> bool:
        if not refused(cast(Mapping[str, str], self.headers), self._server.server_port):
            return False
        self._json(403, {"error": "This is only for the review page itself"})
        return True

    def _body(self) -> bytes | None:
        """Read before anything is answered, or the answer could get lost."""
        length = self.headers.get("Content-Length", "0")
        if not length.isdecimal() or int(length) > LARGEST:
            self._json(413, {"error": "The request is too large"})
            return None
        return self.rfile.read(int(length))

    def _file(self, folder: Path, name: str) -> None:
        found = file_of(folder, name)
        if found is None:
            return self._json(404, {"error": "There is nothing here"})
        self._send(200, *found)

    def _json(self, status: int, content: Any) -> None:
        self._send(status, json.dumps(content, ensure_ascii=False).encode(), "application/json")

    def _send(self, status: int, content: bytes, kind: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(content)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(content)

    @override
    def log_message(self, format: str, *args: Any) -> None:
        pass


def _answer(body: bytes) -> tuple[list[Pair], Answer | None]:
    try:
        content = json.loads(body)
        screens, answer = content["screens"], content["answer"]
        if not isinstance(screens, list):
            raise TypeError
        pairs = [_pair(screen) for screen in cast(list[Any], screens)]
        if answer is None:
            return pairs, None
        kind, comment, group = answer["answer"], answer["comment"], answer["group"]
        if kind not in ("approved", "commented") or not isinstance(comment, str):
            raise TypeError
        if group is not None and not isinstance(group, str):
            raise TypeError
        return pairs, Answer(kind, comment, group)
    except ValueError, TypeError, KeyError:
        raise ReviewFailed("This isn't an answer") from None


def _pair(screen: Any) -> Pair:
    story, before, after = screen["story"], screen["before"], screen["after"]
    if not isinstance(story, str) or not all(name is None or isinstance(name, str) for name in (before, after)):
        raise TypeError
    return Pair(story, before, after)


# the commands


def serve(root: Path) -> dict[str, Any]:
    """Starts the server, unless it's running already."""
    folder = rounds.current(root)
    with rounds.locked(folder):  # until it runs, so that another `serve` finds it, and `prepare` changes nothing
        return _serve(root, folder)


def _serve(root: Path, folder: Path) -> dict[str, Any]:
    rounds.servable(folder)
    if not runs(folder):
        about = folder / "server.json"
        port = _read(about).get("port", PORT)  # the one before, which an open page and a tunnel still use
        about.unlink(missing_ok=True)
        command = [sys.executable, "-m", "reviews.server", str(root), str(folder), str(port)]
        with (folder / "server.log").open("ab") as log:
            process = subprocess.Popen(
                command, cwd=stamp.ROOT, stdin=subprocess.DEVNULL, stdout=log, stderr=log, start_new_session=True
            )
        end = time.monotonic() + 20
        while not about.exists():
            if process.poll() is not None or time.monotonic() > end:
                process.kill()
                raise ReviewFailed(f"The server didn't start, see {folder / 'server.log'}")
            time.sleep(0.02)
    about = _read(folder / "server.json")
    port = about["port"]
    return {
        "url": f"http://localhost:{port}/",
        "ssh": f"ssh -N -L {port}:localhost:{port} {getpass.getuser()}@{socket.gethostname()}",
        "pid": about["pid"],
    }


def status(root: Path) -> dict[str, Any]:
    folder = rounds.current(root)
    review = rounds.review(folder)
    answers = [screen["answer"] for screen in review["screens"]]
    return {
        "state": "done" if review["finished"] else "open" if runs(folder) else "stopped",
        "answered": len(answers) - answers.count(None),
        "total": len(answers),
    }


def stop(root: Path) -> dict[str, Any]:
    """Stops the server. The answers stay, and `serve` starts it again."""
    folder = rounds.current(root)
    if not runs(folder):
        return {"stopped": False}
    os.kill(_read(folder / "server.json")["pid"], signal.SIGTERM)
    end = time.monotonic() + 10
    while runs(folder):
        if time.monotonic() > end:
            raise ReviewFailed("The server doesn't stop")
        time.sleep(0.02)
    return {"stopped": True}


def _read(file: Path) -> dict[str, Any]:
    return json.loads(file.read_text()) if file.exists() else {}


def _take(lock: IO[str], folder: Path) -> None:
    """Takes the lock that says a server is running, see rounds.runs. It's given back when this process ends."""
    while True:
        try:
            return fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            if runs(folder):
                raise ReviewFailed("A server is running already") from None
            time.sleep(0.01)  # somebody only looked whether one is running


def _listen(folder: Path, storybook: Path, first: int) -> Server:
    for port in (first, *range(PORT, PORT + 100)):
        try:
            return Server(folder, PAGE, storybook, port)
        except OSError:
            continue
    raise ReviewFailed(f"No port from {PORT} to {PORT + 99} is free")


def main() -> int:
    parser = argparse.ArgumentParser(prog="python -m reviews.server")
    parser.add_argument("root", type=Path)
    parser.add_argument("folder", type=Path)
    parser.add_argument("port", type=int)
    options = parser.parse_args()
    with (options.folder / "server.lock").open("a") as lock:
        try:
            _take(lock, options.folder)
        except ReviewFailed as failed:
            print(failed, file=sys.stderr)
            return 1
        with _listen(options.folder, options.root / rounds.STORYBOOK, options.port) as server:
            about = {"pid": os.getpid(), "port": server.server_port}
            rounds.write(options.folder / "server.json", json.dumps(about))
            server.serve_forever()
    return 0


if __name__ == "__main__":
    sys.exit(main())
