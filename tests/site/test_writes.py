"""What you do on the website is done by the outer loop, which answers at once or not at all."""

import threading
import time
import uuid
from collections.abc import Callable, Generator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pytest

from swarm_cafe.projects.projects import Projects
from swarm_cafe.runner.desk import Desk, NobodyThere
from swarm_cafe.website import writes
from tests.site.conftest import PATIENCE, Answer, Site, website
from tests.support.projects import Together


def message(text: str = "Hello", project: str | None = None, channel: str = "help", **others: Any) -> dict[str, Any]:
    place = {"channel": channel, "thread": None, "ticket": None}
    return {"project": project, "place": place, "text": text, "id": uuid.uuid4().hex, "replaces": None, **others}


def beside(there: Together, does: Callable[[], None]) -> None:
    """The loop runs in this thread, as the databases are this thread's, until that is done."""
    stop, wrong = threading.Event(), list[BaseException]()

    def work() -> None:
        try:
            does()
        except BaseException as error:
            wrong.append(error)
        finally:
            stop.set()

    thread = threading.Thread(target=work)
    thread.start()
    there.outer.run(stop)
    thread.join()
    if wrong:
        raise wrong[0]


def test_an_idle_loop_answers_at_once(there: Together):
    there.until(lambda: not there.tick())
    took: list[float] = []

    def does() -> None:
        for _ in range(5):
            time.sleep(0.3)  # it's idle again
            begun = time.monotonic()
            assert there.outer.asks.ask(lambda projects: projects is there.outer, 10)
            took.append(time.monotonic() - begun)

    beside(there, does)
    assert min(took) < 0.2 and sorted(took)[2] < 0.2, took  # a busy machine can be late once


def test_the_same_message_twice_is_saved_once(there: Together, its_site: Site):
    given, answers = message("Is somebody there?"), list[Answer]()
    beside(there, lambda: answers.extend(its_site.post("post", given) for _ in range(2)))
    assert [one.status for one in answers] == [200, 200]
    assert answers[0].json == answers[1].json and isinstance(answers[0].json["message"], int)
    with its_site.live("/help") as live:
        live.until(1)
        assert live.texts().count("Is somebody there?") == 1


def test_a_message_to_a_project_is_there_when_it_is_answered(there: Together, its_site: Site):
    def does() -> None:
        assert its_site.post("post", message("Good morning", "shop", "general")).status == 200
        with its_site.live("/p/shop/channels/general") as live:
            live.until(1)
            assert "Good morning" in live.texts()

    beside(there, does)


def test_what_is_refused_says_why(there: Together, its_site: Site):
    def does() -> None:
        no_channel = its_site.post("post", message("Hi", "shop", "nowhere"))
        assert no_channel.status == 409 and "there is no channel #nowhere" in no_channel.json["error"]
        no_project = its_site.post("post", message("Hi", "other", "general"))
        assert no_project.status == 409 and "other" in no_project.json["error"]

    beside(there, does)


@pytest.mark.parametrize(
    ("given", "field"),
    [
        (message(id=3), "id"),
        (message(id="../../x"), "id"),
        (message(replaces="3"), "replaces"),
        (message(replaces=True), "replaces"),
        (message(replaces=2**63), "replaces"),
        (message("\ud800"), "text"),
        (message(more=1), "more"),
        ({**message(), "place": {"channel": 1}}, "place.channel"),
        ({**message(), "place": None}, "place"),
        ([], None),
    ],
)
def test_what_has_the_wrong_shape_is_refused(site: Site, given: object, field: str | None):
    answer = site.post("post", given)
    assert answer.status == 400 and answer.json["field"] == field and answer.json["error"]


@pytest.mark.parametrize("body", [b"", b"{", b"\xff", b"[" * 100_000])
def test_what_is_no_json_is_refused(site: Site, body: bytes):
    assert site.ask("POST", "/api/post", body).status == 400


def test_an_unknown_request_is_refused(site: Site):
    assert site.post("explode", {}).status == 400


# ---- when no loop answers -------------------------------------------------------------------------------------------


@contextmanager
def _worked_off(desk: Desk[list[str]]) -> Generator[None]:
    stop = threading.Event()

    def work() -> None:
        while not stop.is_set():
            desk.work_off(0.01)

    thread = threading.Thread(target=work)
    thread.start()
    yield
    stop.set()
    thread.join()


def test_what_nobody_takes_is_never_done():
    done: list[str] = []
    desk = Desk(done)
    with pytest.raises(NobodyThere):
        desk.ask(lambda there: there.append("late"), 0.1)
    desk.work_off(0)
    assert done == []
    with _worked_off(desk):
        desk.ask(lambda there: there.append("in time"), 10)
    assert done == ["in time"]


def test_what_was_begun_in_time_is_answered():
    desk = Desk(list[str]())

    def slow(there: list[str]) -> str:
        time.sleep(0.3)
        there.append("done")
        return "answered"

    def too_late(there: list[str]) -> None:
        raise TimeoutError("the disk")

    with _worked_off(desk):
        assert desk.ask(slow, 0.1) == "answered"
        with pytest.raises(TimeoutError, match="the disk"):
            desk.ask(too_late, 10)


def test_a_closed_desk_refuses_at_once():
    done, refused, asked = list[str](), list[NobodyThere](), threading.Event()
    desk = Desk(done, asked)

    def waits() -> None:
        try:
            desk.ask(lambda there: there.append("waited"))
        except NobodyThere as nobody:
            refused.append(nobody)

    waiting = threading.Thread(target=waits, daemon=True)
    waiting.start()
    assert asked.wait(PATIENCE)
    desk.close()
    waiting.join(PATIENCE)
    assert len(refused) == 1
    with pytest.raises(NobodyThere):
        desk.ask(lambda there: there.append("came later"))
    desk.work_off(0)
    assert done == []


def test_a_request_to_a_swarm_that_is_stopping_is_refused(there: Together, files: Path):
    asked, answers = threading.Event(), list[Answer]()
    desk = Desk[Projects](there.outer, asked)
    with website(there.home, desk, there.changes, files, there.clock) as site:
        asking = threading.Thread(target=lambda: answers.append(site.post("post", message("Too late"))), daemon=True)
        asking.start()
        assert asked.wait(PATIENCE)
        begun = time.monotonic()
        site.website.stop()
        assert time.monotonic() - begun < 3
        asking.join(PATIENCE)
    assert [one.status for one in answers] == [409] and "starting or stopping" in answers[0].json["error"]
    desk.work_off(0)
    assert "Too late" not in there.told()


def test_a_request_to_a_swarm_that_is_starting_is_refused(
    there: Together, its_site: Site, monkeypatch: pytest.MonkeyPatch
):
    assert writes.PATIENCE == 10
    monkeypatch.setattr(writes, "PATIENCE", 0.1)
    answer = its_site.post("post", message("Too early"))
    assert answer.status == 409 and "starting or stopping" in answer.json["error"]
    for _ in range(3):
        there.tick()
    assert "Too early" not in there.told()


def test_opening_a_channel_marks_it_as_read(there: Together, its_site: Site):
    there.shared.tell("one", "Hello")

    def does() -> None:
        with its_site.live("/help") as live:
            until = live.until(1)["page"]["unread_to"]
            given = {"project": None, "place": {"channel": "help"}, "until": until, "id": uuid.uuid4().hex}
            assert its_site.post("seen", given).status == 200
            live.until(2)
            assert live.sent[-1]["shell"]["help_unread"] == 0 and live.sent[-1]["page"]["unread_to"] is None

    beside(there, does)
