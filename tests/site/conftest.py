"""The website's server on a free port, and somebody who asks it things."""

import http.client
import json
import threading
import time
from collections.abc import Callable, Generator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, cast

import pytest

from swarm_cafe.home import Home
from swarm_cafe.projects.changing import InUse
from swarm_cafe.projects.projects import Projects
from swarm_cafe.runner.desk import Desk
from swarm_cafe.website.changes import Changes
from swarm_cafe.website.pages import Read
from swarm_cafe.website.server import Website
from swarm_cafe.website.signing_in import SigningIn
from tests.support.gates import Clock
from tests.support.projects import Together, together

PATIENCE = 20.0  # seconds that something may take on a busy machine


@dataclass(frozen=True)
class Answer:
    status: int
    headers: Mapping[str, str]
    body: bytes

    @property
    def json(self) -> Any:
        return json.loads(self.body)


@dataclass
class Live:
    """A lasting connection, which is read in a thread of its own."""

    response: http.client.HTTPResponse
    connection: http.client.HTTPConnection
    sent: list[Any] = field(default_factory=list[Any])
    comments: int = 0
    ended: threading.Event = field(default_factory=threading.Event)

    def read(self) -> None:
        try:
            while line := self.response.readline():
                if line.startswith(b"data: "):
                    self.sent.append(json.loads(line.removeprefix(b"data: ")))
                elif line.startswith(b":"):
                    self.comments += 1
        except OSError, ValueError, AttributeError:  # it was closed meanwhile
            pass
        self.ended.set()

    def until(self, number: int, seconds: float = PATIENCE) -> Any:
        """The last one, once so many have come."""
        until(lambda: len(self.sent) >= number, seconds)
        return self.sent[-1]

    def texts(self) -> list[str]:
        """Of the messages that begin the threads on the page now."""
        return [one["first"]["text"] for one in self.sent[-1]["page"]["threads"]]


class Site:
    def __init__(self, website: Website):
        self.website = website

    @property
    def server_address(self) -> tuple[str, int]:
        return self.website.server_address

    def ask(self, method: str, path: str, body: bytes | None = None, headers: Mapping[str, str] = {}) -> Answer:
        port = self.server_address[1]
        connection = http.client.HTTPConnection("127.0.0.1", port, timeout=PATIENCE)
        try:
            connection.request(method, path, body, {"Host": f"localhost:{port}", **headers})
            answer = connection.getresponse()
            return Answer(answer.status, dict(answer.headers), answer.read())
        finally:
            connection.close()

    def get(self, path: str, headers: Mapping[str, str] = {}) -> Answer:
        return self.ask("GET", path, headers=headers)

    def post(self, what: str, given: object, headers: Mapping[str, str] = {}) -> Answer:
        return self.ask("POST", f"/api/{what}", json.dumps(given).encode(), headers)

    @contextmanager
    def live(self, page: str) -> Generator[Live]:
        port = self.server_address[1]
        connection = http.client.HTTPConnection("127.0.0.1", port, timeout=PATIENCE)
        connection.request("GET", f"/live?page={page}", headers={"Host": f"localhost:{port}"})
        there = Live(connection.getresponse(), connection)
        assert there.response.headers["Content-Type"] == "text/event-stream"
        reading = threading.Thread(target=there.read, daemon=True)
        reading.start()
        try:
            yield there
        finally:
            hang_up(there)
            reading.join(PATIENCE)


def hang_up(there: Live) -> None:
    """As a browser does whose tab is closed."""
    raw = cast(Any, there.response.fp)
    if raw is not None:
        try:
            raw.raw._sock.shutdown(2)
        except OSError:
            pass  # the server was first


def until(condition: Any, seconds: float = PATIENCE) -> None:
    end = time.monotonic() + seconds
    while not condition():
        assert time.monotonic() < end, "it didn't happen in time"
        time.sleep(0.005)


def threads() -> list[threading.Thread]:
    """Those that answer somebody."""
    return [one for one in threading.enumerate() if one.name.startswith("website answers")]


@pytest.fixture
def files(tmp_path: Path) -> Path:
    """A website that is built."""
    folder = tmp_path / "built"
    (folder / "assets").mkdir(parents=True)
    (folder / "index.html").write_text("the page")
    (folder / "assets" / "app.js").write_text("1")
    return folder


@contextmanager
def website(
    home: Home,
    projects: Desk[Projects],
    changes: Changes,
    files: Path,
    clock: Clock | None = None,
    in_use: InUse | None = None,
    signing_in: SigningIn | None = None,
) -> Generator[Site]:
    there = Website(home, projects, changes, 0, files, clock or Clock(), in_use=in_use, signing_in=signing_in)
    there.start()
    try:
        yield Site(there)
    finally:
        there.stop()


@pytest.fixture
def site(tmp_path: Path, files: Path) -> Generator[Site]:
    """Of a swarm that is still starting, so nobody works off what it's asked to do."""
    (tmp_path / "home" / "shared.yaml").parent.mkdir(parents=True)
    (tmp_path / "home" / "shared.yaml").write_text("backup: the secret address")
    with website(Home(tmp_path / "home", "default"), Desk(cast(Any, None)), Changes(), files) as there:
        yield there


@pytest.fixture
def there(tmp_path: Path) -> Generator[Together]:
    """A swarm with one project. Its loop only runs when a test lets it."""
    with together(tmp_path, "shop") as swarm:
        yield swarm


@pytest.fixture
def its_site(there: Together, files: Path) -> Generator[Site]:
    with website(there.home, there.outer.asks, there.changes, files, there.clock, there.outer.in_use) as site:
        yield site


@contextmanager
def looking(there: Together) -> Generator[Read]:
    """The databases as they are now, without a server."""
    in_use = there.outer.in_use if hasattr(there, "outer") else None  # it hasn't started yet
    with Read(there.home, there.clock(), in_use=in_use) as read:
        yield read


def while_it_runs(there: Together, does: Callable[[], None]) -> None:
    """The loop goes on in this thread, as the databases are this thread's, until that is done. Then it can go on."""
    wrong = list[BaseException]()

    def work() -> None:
        try:
            does()
        except BaseException as error:
            wrong.append(error)

    thread = threading.Thread(target=work)
    thread.start()
    there.until(lambda: not thread.is_alive())
    if wrong:
        raise wrong[0]


def asks(there: Together, site: Site, what: str, given: object) -> Answer:
    answers = list[Answer]()
    while_it_runs(there, lambda: answers.append(site.post(what, given)))
    return answers[0]
