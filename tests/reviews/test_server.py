"""The server of the review page, in this process and in one of its own."""

import fcntl
import http.client
import json
import os
import signal
import socket
import subprocess
import sys
import threading
import time
from collections.abc import Generator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import pytest

from checks import stamp
from reviews import rounds, server
from reviews.changes import ReviewFailed
from tests.reviews.conftest import Repository, drawn, name_of

APPROVED = {"answer": "approved", "comment": "", "group": None}
# the two screens of `judged`
BUTTON = {"story": "button--main", "before": name_of("button--main on main"), "after": name_of("ours")}
SIDEBAR = {"story": "sidebar--empty", "before": name_of("sidebar--empty on main"), "after": name_of("ours too")}


class Client:
    def __init__(self, port: int):
        self.port = port

    def ask(self, method: str, path: str, body: Any = None, **headers: str) -> tuple[int, bytes, str]:
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=60)
        content = body if isinstance(body, bytes) else None if body is None else json.dumps(body).encode()
        connection.request(method, path, content, {"Host": f"localhost:{self.port}"} | headers)
        answer = connection.getresponse()
        return answer.status, answer.read(), answer.headers.get("Content-Type", "")

    def json(self, method: str, path: str, body: Any = None) -> tuple[int, Any]:
        status, content, _ = self.ask(method, path, body)
        return status, json.loads(content)


@pytest.fixture
def judged(repository: Repository) -> Repository:
    """Two screens are open: button--main and sidebar--empty."""
    repository.draw("button--main", "ours")
    repository.draw("sidebar--empty", "ours too")
    repository.judge()
    return repository


@pytest.fixture
def folders(tmp_path: Path) -> tuple[Path, Path]:
    page, storybook = tmp_path / "page", tmp_path / "storybook"
    for folder, first, title in ((page, "review.html", "the page"), (storybook, "index.html", "the Storybook")):
        folder.mkdir()
        (folder / first).write_text(title)
        (folder / "app.js").write_text("1")
    (tmp_path / "secret.txt").write_text("secret")
    (page / "link.txt").symlink_to(tmp_path / "secret.txt")
    return page, storybook


@pytest.fixture
def client(judged: Repository, folders: tuple[Path, Path]) -> Generator[Client]:
    with server.Server(rounds.current(judged.root), *folders, port=0) as running:
        thread = threading.Thread(target=running.serve_forever, args=(0.02,))
        thread.start()
        yield Client(running.server_port)
        running.shutdown()
        thread.join()


def test_it_can_only_be_reached_on_this_machine(client: Client, judged: Repository, folders: tuple[Path, Path]):
    with server.Server(rounds.current(judged.root), *folders, port=0) as other:
        assert other.server_address[0] == "127.0.0.1"
    with pytest.raises(OSError):
        socket.create_connection(("127.0.0.2", client.port), timeout=5)


@pytest.mark.parametrize("host", ["evil.example", "evil.example:{port}", "localhost", "localhost:1", "0.0.0.0:{port}"])
def test_another_host_is_refused(client: Client, host: str):
    assert client.ask("GET", "/api/review", Host=host.format(port=client.port))[0] == 403


@pytest.mark.parametrize("origin", ["https://evil.example", "http://localhost:1", "https://localhost:{port}", "null"])
@pytest.mark.parametrize("method, path", [("GET", "/api/review"), ("PUT", "/api/answers"), ("POST", "/api/done")])
def test_another_website_is_refused(client: Client, method: str, path: str, origin: str):
    body = {"screens": [BUTTON], "answer": APPROVED}
    assert client.ask(method, path, body, Origin=origin.format(port=client.port))[0] == 403
    assert client.json("GET", "/api/review")[1]["screens"][0]["answer"] is None


@pytest.mark.parametrize(
    "mode, destination", [("no-cors", "image"), ("navigate", "iframe"), ("cors", "empty"), ("no-cors", "document")]
)
def test_what_another_website_loads_from_here_is_refused(client: Client, mode: str, destination: str):
    """Browsers send no Origin for these."""
    headers = {"Sec-Fetch-Site": "cross-site", "Sec-Fetch-Mode": mode, "Sec-Fetch-Dest": destination}
    for path in ("/", "/api/review", f"/pictures/{name_of('ours')}.png"):
        assert client.ask("GET", path, **headers)[0] == 403


def test_a_link_on_another_website_opens_the_page(client: Client):
    headers = {"Sec-Fetch-Site": "cross-site", "Sec-Fetch-Mode": "navigate", "Sec-Fetch-Dest": "document"}
    assert client.ask("GET", "/", **headers)[:2] == (200, b"the page")


@pytest.mark.parametrize("site", ["same-origin", "none"])
def test_what_the_page_loads_is_not_refused(client: Client, site: str):
    headers = {"Sec-Fetch-Site": site, "Sec-Fetch-Mode": "no-cors", "Sec-Fetch-Dest": "image"}
    assert client.ask("GET", f"/pictures/{name_of('ours')}.png", **headers)[0] == 200


@pytest.mark.parametrize("name", ["localhost", "127.0.0.1"])
def test_the_page_itself_is_not_refused(client: Client, name: str):
    address = f"{name}:{client.port}"
    body = {"screens": [BUTTON], "answer": APPROVED}
    assert client.ask("PUT", "/api/answers", body, Host=address, Origin=f"http://{address}")[0] == 200


def test_it_delivers_the_page_the_storybook_and_the_pictures(client: Client):
    assert client.ask("GET", "/")[:2] == (200, b"the page")
    assert client.ask("GET", "/?a=b")[:2] == (200, b"the page")
    assert client.ask("GET", "/app.js")[2].startswith("text/javascript")
    assert client.ask("GET", "/storybook/")[:2] == (200, b"the Storybook")
    assert client.ask("GET", "/storybook/index.html?path=/story/button--main")[:2] == (200, b"the Storybook")
    assert client.ask("GET", f"/pictures/{name_of('ours')}.png") == (200, drawn("ours"), "image/png")


@pytest.mark.parametrize(
    "path",
    [
        "/../secret.txt",
        "/%2e%2e/secret.txt",
        "/..%2fsecret.txt",
        "/storybook/../../secret.txt",
        "/storybook/%2e%2e/%2e%2e/secret.txt",
        "/pictures/../round.json",
        "/pictures/..%2Fround.json",
        "/pictures/round.png",
        "//etc/passwd",
        "/%2Fetc/passwd",
        "/link.txt",
        "/a%00b",
        "/storybook/gone.js",
        "/api/gone",
    ],
)
def test_nothing_else_is_delivered(client: Client, path: str):
    assert client.ask("GET", path)[0] == 404


def test_answers_are_saved_and_taken_back(client: Client):
    both = [BUTTON, SIDEBAR]
    comment = {"answer": "commented", "comment": "<b>Too dark</b>", "group": "Accent"}
    assert client.ask("PUT", "/api/answers", {"screens": both, "answer": comment})[0] == 200
    assert [screen["answer"] for screen in client.json("GET", "/api/review")[1]["screens"]] == [comment, comment]
    assert client.ask("PUT", "/api/answers", {"screens": both[:1], "answer": None})[0] == 200
    assert [screen["answer"] for screen in client.json("GET", "/api/review")[1]["screens"]] == [None, comment]


@pytest.mark.parametrize(
    "body",
    [
        b"{",
        [],
        {"stories": ["button--main"], "answer": APPROVED},
        {"screens": BUTTON, "answer": APPROVED},
        {"screens": [], "answer": APPROVED},
        {"screens": ["button--main"], "answer": APPROVED},
        {"screens": [{"story": "button--main", "after": BUTTON["after"]}], "answer": APPROVED},
        {"screens": [BUTTON | {"before": 1}], "answer": APPROVED},
        {"screens": [BUTTON]},
        {"screens": [BUTTON], "answer": "approved"},
        {"screens": [BUTTON], "answer": APPROVED | {"answer": "maybe"}},
        {"screens": [BUTTON], "answer": APPROVED | {"group": 1}},
        {"screens": [BUTTON], "answer": {"answer": "commented", "comment": " ", "group": None}},
    ],
)
def test_an_answer_that_makes_no_sense_is_refused(client: Client, body: Any):
    status, said = client.json("PUT", "/api/answers", body)
    assert status == 400 and said["error"]
    assert client.json("GET", "/api/review")[1]["screens"][0]["answer"] is None


@pytest.mark.parametrize(
    "other",
    [
        SIDEBAR | {"after": name_of("before it changed")},
        SIDEBAR | {"before": None},
        SIDEBAR | {"after": None},
        {"story": "button--plain", "before": None, "after": name_of("ours")},
    ],
)
def test_an_answer_for_other_pictures_saves_nothing(client: Client, other: dict[str, Any]):
    status, said = client.json("PUT", "/api/answers", {"screens": [BUTTON, other], "answer": APPROVED})
    assert status == 409 and said["error"] and not said["done"]
    assert [screen["answer"] for screen in client.json("GET", "/api/review")[1]["screens"]] == [None, None]


def test_done_is_refused_while_a_screen_is_open(client: Client):
    client.ask("PUT", "/api/answers", {"screens": [BUTTON], "answer": APPROVED})
    assert client.json("POST", "/api/done") == (409, {"open": ["sidebar--empty"]})


def test_an_answer_after_done_is_refused(client: Client, judged: Repository):
    both = {"screens": [BUTTON, SIDEBAR], "answer": APPROVED}
    client.ask("PUT", "/api/answers", both)
    assert rounds.done(rounds.current(judged.root)) == []  # not over the page, after which the server ends
    status, said = client.json("PUT", "/api/answers", both | {"answer": None})
    assert status == 409 and said["done"]
    review = client.json("GET", "/api/review")[1]
    assert review["finished"] and review["screens"][0]["answer"] == APPROVED


# in a process of its own


@pytest.fixture
def own_port(monkeypatch: pytest.MonkeyPatch) -> None:
    """A port that no server of another test takes when this one's stops for a moment."""
    with socket.socket() as free:
        free.bind(("127.0.0.1", 0))
        monkeypatch.setattr(server, "PORT", free.getsockname()[1])


@pytest.mark.usefixtures("own_port")
def test_answers_are_there_again_after_it_was_killed(judged: Repository, monkeypatch: pytest.MonkeyPatch):
    first = server.serve(judged.root)
    monkeypatch.undo()  # it has to remember the port
    client = Client(int(first["url"].rstrip("/").rsplit(":", 1)[1]))
    assert first["ssh"].startswith(f"ssh -N -L {client.port}:localhost:{client.port} ")
    assert server.serve(judged.root) == first  # it's running already
    assert server.status(judged.root) == {"state": "open", "answered": 0, "total": 2}
    client.ask("PUT", "/api/answers", {"screens": [BUTTON], "answer": APPROVED})
    os.kill(first["pid"], signal.SIGKILL)
    wait_until(lambda: server.status(judged.root)["state"] == "stopped")
    assert server.status(judged.root) == {"state": "stopped", "answered": 1, "total": 2}
    second = server.serve(judged.root)
    assert (second["url"], second["pid"] != first["pid"]) == (first["url"], True)  # the tunnel still fits
    assert client.json("GET", "/api/review")[1]["screens"][0]["answer"] == APPROVED


@pytest.mark.usefixtures("own_port")
def test_a_page_from_before_the_pictures_changed_approves_nothing(judged: Repository):
    client = client_of(server.serve(judged.root))
    before = client.json("GET", "/api/review")[1]["screens"]
    pairs = [{key: screen[key] for key in ("story", "before", "after")} for screen in before]
    server.stop(judged.root)
    judged.draw("button--main", "changed meanwhile")
    judged.judge()
    assert client_of(server.serve(judged.root)).port == client.port
    assert client.ask("PUT", "/api/answers", {"screens": pairs, "answer": APPROVED})[0] == 409
    assert server.status(judged.root) == {"state": "open", "answered": 0, "total": 2}


def test_two_started_at_the_same_moment_are_one(judged: Repository, monkeypatch: pytest.MonkeyPatch):
    def slowly(folder: Path) -> bool:
        found = rounds.runs(folder)
        time.sleep(0.3)  # so that the other one looks too, before anything has started
        return found

    with monkeypatch.context() as usual, ThreadPoolExecutor() as both:
        usual.setattr(server, "runs", slowly)
        first, second = both.map(server.serve, [judged.root, judged.root])
    assert first == second
    assert client_of(first).json("GET", "/api/review")[0] == 200
    os.kill(first["pid"], signal.SIGTERM)
    time.sleep(1)  # one that waited would take over now
    assert server.status(judged.root)["state"] == "stopped"


def test_a_second_process_ends_at_once(judged: Repository):
    served, folder = server.serve(judged.root), rounds.current(judged.root)
    command = [sys.executable, "-m", "reviews.server", str(judged.root), str(folder), "0"]
    second = subprocess.run(command, cwd=stamp.ROOT, capture_output=True, text=True, timeout=60)
    assert second.returncode == 1 and "running already" in second.stderr
    assert server.serve(judged.root) == served


def test_a_look_at_the_lock_does_not_keep_it_from_starting(judged: Repository):
    with (rounds.current(judged.root) / "server.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_SH)  # as rounds.runs does for an instant
        ending = threading.Timer(1, fcntl.flock, (lock, fcntl.LOCK_UN))
        ending.start()
        assert client_of(server.serve(judged.root)).json("GET", "/api/review")[0] == 200
        ending.join()


def test_it_ends_by_itself_after_done(judged: Repository):
    served = server.serve(judged.root)
    client = Client(int(served["url"].rstrip("/").rsplit(":", 1)[1]))
    client.ask("PUT", "/api/answers", {"screens": [BUTTON, SIDEBAR], "answer": APPROVED})
    assert client.json("POST", "/api/done") == (200, {"open": []})
    wait_until(lambda: not server.runs(rounds.current(judged.root)))
    assert server.status(judged.root) == {"state": "done", "answered": 2, "total": 2}
    with pytest.raises(ReviewFailed, match="done"):
        server.serve(judged.root)


def test_a_taken_port_is_passed_over(judged: Repository, monkeypatch: pytest.MonkeyPatch):
    with socket.socket() as taken:
        taken.bind(("127.0.0.1", 0))  # one of our own: servers of other tests take and leave the usual one
        taken.listen()
        port = taken.getsockname()[1]
        monkeypatch.setattr(server, "PORT", port)
        client = client_of(server.serve(judged.root))
        assert client.port != port
        assert client.json("GET", "/api/review")[0] == 200


def test_the_screens_do_not_change_while_the_owner_looks_at_them(judged: Repository):
    server.serve(judged.root)
    assert rounds.prepare(judged.root)["round"] == 1  # nothing has changed
    judged.draw("button--main", "changed meanwhile")
    with pytest.raises(ReviewFailed, match="stop"):
        rounds.prepare(judged.root)
    assert server.stop(judged.root) == {"stopped": True}
    assert server.stop(judged.root) == {"stopped": False}
    assert [pair["story"] for pair in rounds.prepare(judged.root)["to_judge"]] == ["button--main"]


def test_a_round_is_only_served_with_all_its_verdicts(repository: Repository):
    with pytest.raises(ReviewFailed, match="prepare"):
        server.serve(repository.root)
    repository.draw("button--main", "ours")
    rounds.prepare(repository.root)
    with pytest.raises(ReviewFailed, match="button--main has no verdict"):
        server.serve(repository.root)


# the commands


def command(repository: Repository, *arguments: str) -> Any:
    done = subprocess.run(
        [sys.executable, "-m", "reviews", *arguments, "--root", str(repository.root)],
        cwd=stamp.ROOT,
        capture_output=True,
        text=True,
        timeout=60,
    )
    if done.returncode != 0:
        return done.stderr.strip()
    assert done.stdout.count("\n") == 1
    return json.loads(done.stdout)


def test_a_review_with_the_commands(repository: Repository, tmp_path: Path):
    repository.draw("button--main", "ours")
    prepared = command(repository, "prepare")
    assert (prepared["round"], prepared["unexpected"], prepared["expected"]) == (1, 0, 0)
    verdicts = tmp_path / "verdicts.json"
    verdicts.write_text(json.dumps([{**prepared["to_judge"][0], "bucket": "unexpected", "reason": "?", "group": None}]))
    assert command(repository, "verdicts", str(verdicts))["unexpected"] == 1
    client = Client(int(command(repository, "serve")["url"].rstrip("/").rsplit(":", 1)[1]))
    comment = {"answer": "commented", "comment": "Why?", "group": None}
    client.ask("PUT", "/api/answers", {"screens": [BUTTON], "answer": comment})
    client.ask("POST", "/api/done")
    assert command(repository, "status")["state"] == "done"
    assert command(repository, "finish")["findings"] == [{"stories": ["button--main"], "comment": "Why?"}]
    assert command(repository, "close", "button--main", "--outcome", "As planned") == {"closed": ["button--main"]}
    assert command(repository, "close", "button--main", "--outcome", "Again") == "button--main has no open comment"
    assert command(repository, "prepare")["closed"][0]["outcome"] == "As planned"
    assert command(repository, "stop") == {"stopped": False}


def client_of(served: dict[str, Any]) -> Client:
    return Client(int(served["url"].rstrip("/").rsplit(":", 1)[1]))


def wait_until(condition: Any) -> None:
    end = time.monotonic() + 60
    while not condition():
        assert time.monotonic() < end, "It takes too long"
        time.sleep(0.02)
