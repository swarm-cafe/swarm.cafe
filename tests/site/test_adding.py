"""Adding a project on the website: its repositories, how far the import is, and what it asks you."""

import threading
import time
from collections.abc import Generator, Mapping
from pathlib import Path
from typing import Any

import pytest

from swarm_cafe.projects.adding import Asked
from swarm_cafe.projects.commands import orders
from swarm_cafe.projects.importing import NotAdded, Reached
from swarm_cafe.projects.projects import Projects
from swarm_cafe.repo.git import Git
from swarm_cafe.runner.desk import Desk
from swarm_cafe.website.data import ImportPage
from swarm_cafe.website.pages import page
from tests.repo.conftest import Project
from tests.site.conftest import PATIENCE, Answer, Site, asks, looking, until, website, while_it_runs
from tests.support.git_daemon import holding, is_waiting, serve
from tests.support.projects import Together, running
from tests.support.swarms import HOLD, gives

GIVES_UP = "swarm give-up 'A compiler for Fortran is missing'"
GATES = {"check": "cd api\nsh check.sh", "verify": "cd api\nsh verify.sh", "requirements": "Nothing special"}
HANDS_IN = f'{HOLD}\n{gives("import.json", GATES)}\nswarm try "$HOME/import.json"'


@pytest.fixture
def none(tmp_path: Path) -> Generator[Together]:
    """A swarm without a project, but with an account."""
    there = Together(tmp_path)
    there.sign_in()
    with running(there):
        yield there


@pytest.fixture
def its(none: Together, files: Path) -> Generator[Site]:
    with website(none.home, none.outer.asks, none.changes, files, none.clock) as site:
        yield site


def repository(there: Together, name: str = "api") -> Project:
    """One that the scripted agent can import."""
    made = Project(there.root / name)
    made.save({"check.sh": "true\n", "verify.sh": "true\n"}, "a check")
    return made


def add(*addresses: str, name: str | None = None) -> dict[str, Any]:
    return {"repositories": [{"address": one, "branch": "main"} for one in addresses], "name": name}


def shown(there: Together, project: str = "api") -> ImportPage:
    with looking(there) as read:
        found = page(read, f"/p/{project}/import")
    assert isinstance(found, ImportPage), found
    return found


def states(one: ImportPage) -> list[str]:
    return [step.state for step in one.steps]


# ---- its branches ---------------------------------------------------------------------------------------------------


def test_the_branches_of_an_address(none: Together, its: Site):
    """The default one is the first."""
    api = repository(none)
    api.git("branch", "a-first")  # beside `somebodys`, which each project of the tests has
    answer = asks(none, its, "branches", {"address": f" {api.address} "})
    assert (answer.status, answer.json) == (200, {"branches": ["main", "a-first", "somebodys"], "usual": "main"})


def test_what_cannot_be_used_is_said_at_the_address(none: Together, its: Site):
    empty = none.root / "empty.git"
    Git(empty).run("init", "--quiet", "--bare", "--initial-branch=main")
    api = repository(none)
    for address, why in {
        "/srv/shop": "a local folder can't be a project. Push it to a remote",
        "file:///srv/shop": "a local folder can't be a project. Push it to a remote",
        serve(empty): "it has no commit yet. Push one first",
        "git://127.0.0.1:9/api.git": "127.0.0.1 can't be reached",
        serve(api.path / ".git", pushing=False): "you can read it, but not push",
        "github.com/acme/shop": "Sign in under Settings, Accounts",
    }.items():
        answer = asks(none, its, "branches", {"address": address})
        assert (answer.status, answer.json["field"]) == (409, "address") and why in answer.json["error"], answer.body


@pytest.mark.parametrize("what", ["branches", "add"])
@pytest.mark.parametrize(
    "address", ["https://me:s3cret@example.com/x", "https://s3cret@example.com/x", "me:s3cret@example.com/x"]
)
def test_a_password_comes_back_in_no_answer(none: Together, its: Site, what: str, address: str):
    given = {"address": address} if what == "branches" else add(address)
    answer = asks(none, its, what, given)
    assert answer.json["field"] == "address" and "leave the password out" in answer.json["error"]
    assert b"s3cret" not in answer.body


def test_the_loop_never_waits_for_a_remote(none: Together, its: Site):
    api = repository(none)
    git = api.path / ".git"
    answers = list[Answer]()

    def does() -> None:
        with holding(git):
            asking = threading.Thread(target=lambda: answers.append(its.post("branches", {"address": api.address})))
            asking.start()
            until(lambda: is_waiting(git))
            begun = time.monotonic()
            assert none.outer.asks.ask(lambda projects: projects is none.outer, 10)
            assert time.monotonic() - begun < 1
        asking.join(PATIENCE)

    while_it_runs(none, does)
    assert answers[0].status == 200


def test_a_swarm_that_stops_waits_for_no_remote(none: Together, files: Path):
    api, answers = repository(none), list[Answer]()
    git, desk = api.path / ".git", Desk[Projects](none.outer)
    with website(none.home, desk, none.changes, files, none.clock) as site, holding(git):
        asking = threading.Thread(target=lambda: answers.append(site.post("branches", {"address": api.address})))
        asking.start()
        while not is_waiting(git):
            desk.work_off(0.01)
        begun = time.monotonic()
        site.website.stop()
        assert time.monotonic() - begun < 3
        asking.join(PATIENCE)
    assert answers[0].status == 409 and "starting or stopping" in answers[0].json["error"]


# ---- adding it ------------------------------------------------------------------------------------------------------


@pytest.mark.rule("R9.3-5")
def test_two_repositories_with_the_same_last_name(none: Together, its: Site):
    for folder in ("one", "two"):
        (none.root / folder).mkdir()
    first, second = repository(none, "one/api"), repository(none, "two/api")
    answer = asks(none, its, "add", add(first.address, second.address))
    assert (answer.status, answer.json) == (200, {"project": "api"})
    none.until(lambda: none.is_open("api"))
    assert [one.name for one in none.shown("api").repositories] == ["api", "api-2"]


def test_what_cannot_be_added_is_said_where_it_is_wrong(there: Together, its_site: Site):
    api, shop = repository(there), there.projects["shop"].address
    refused: list[tuple[Mapping[str, Any], str, str]] = [
        (add(shop), "address", "it's there already as shop"),
        (add(api.address, api.address), "address", "was given twice"),
        (add("/srv/shop"), "address", "a local folder can't be a project"),
        (add(api.address, name="shop"), "name", "there is a project shop already"),
        (add(api.address, name="My Shop"), "name", "can't be the name of a project"),
    ]
    for given, field, why in refused:
        answer = asks(there, its_site, "add", given)
        assert (answer.status, answer.json["field"]) == (409, field) and why in answer.json["error"], answer.body
    assert asks(there, its_site, "add", add()).json["field"] == "repositories"
    assert orders(there.home) == [] and there.states() == {"shop": "ready"}


# ---- its import -----------------------------------------------------------------------------------------------------


def test_the_steps_until_it_is_ready(none: Together, its: Site, monkeypatch: pytest.MonkeyPatch):
    api, saves, saved = repository(none), Reached.write, list[Reached]()

    def write(reached: Reached, file: Path) -> None:
        saved.append(reached)
        saves(reached, file)

    monkeypatch.setattr(Reached, "write", write)  # some are over before anybody looks
    none.script("api", HANDS_IN)
    given = asks(none, its, "add", add(api.address))
    assert given.json == {"project": "api"}
    seen = list[ImportPage]()

    def look() -> bool:
        now = shown(none)
        if not seen or seen[-1] != now:
            seen.append(now)
        return now.steps[2].state == "now" and now.run is not None

    none.until(look)
    assert seen[-1].since is not None and seen[-1].run == "/p/api/runs/import-1"
    assert (seen[-1].steps[0].detail, seen[-1].steps[1].what) == ("Reading and writing work", "Copied")
    none.let_go()
    none.until(lambda: (look(), none.is_open("api"))[1])
    look()
    assert states(seen[-1]) == ["done"] * 4 and (seen[-1].question, seen[-1].failed, seen[-1].since) == (None,) * 3
    tried = [(one.step, one.detail) for one in saved if one.detail is not None]
    assert tried == [("finding_out", "Trying sh check.sh"), ("running", "Trying sh verify.sh")]
    order = [[*states(one), "now"].index("now") for one in seen]
    assert order == sorted(order), "it goes on and never back when nothing fails"


def test_an_open_page_gets_each_change_at_once(none: Together, its: Site):
    """What an import saves is in files, so nobody else says that it's there."""
    api = repository(none)
    none.script("api", HANDS_IN)

    def does() -> None:
        assert its.post("add", add(api.address)).status == 200
        with its.live("/p/api/import") as live:
            until(lambda: live.sent and live.sent[-1]["page"].get("run") is not None)
            file = none.home.project("api").importing.reached
            assert '"finding_out"' in file.read_text()
            none.let_go()
            until(lambda: '"finding_out"' not in file.read_text() if file.exists() else True)
            until(lambda: live.sent[-1]["page"]["steps"][2]["state"] == "done", 1)  # it has found out how to check it
            until(lambda: all(one["state"] == "done" for one in live.sent[-1]["page"]["steps"]))

    while_it_runs(none, does)


def test_an_order_that_waits_is_shown_within_a_second(there: Together, its_site: Site):
    """No loop runs here, so only the file of the order is there."""
    api = repository(there)
    with its_site.live("/p/api/import") as live:
        assert live.until(1)["page"]["page"] == "missing"
        there.outer.yours(threading.Event()).add(_asked(api), None)
        steps = live.until(2, 1)["page"]["steps"]
        assert [one["state"] for one in steps] == ["now", "later", "later", "later"]


def _asked(project: Project) -> list[Asked]:
    return [Asked(project.address, "main")]


def test_its_question_and_your_answer(none: Together, its: Site):
    api = repository(none)
    none.script("api", f"{GIVES_UP}\nnext run\n{HANDS_IN}")
    asks(none, its, "add", add(api.address))
    none.until(lambda: none.states().get("api") == "import_failed")
    now = shown(none)
    assert now.question is not None and "A compiler for Fortran is missing" in now.question.text
    assert states(now) == ["done", "done", "failed", "later"] and now.failed is None and now.run is not None
    empty = asks(none, its, "answer_import", {"project": "api", "text": " "})
    assert empty.status == 409 and "the message is empty" in empty.json["error"]

    answers = list[Answer]()

    def does() -> None:
        with its.live("/p/api/import") as live:
            live.until(1)
            answers.extend(its.post("answer_import", {"project": "api", "text": "It's there now"}) for _ in range(2))
            until(lambda: live.sent[-1]["page"]["question"] is None, 1)
            until(lambda: live.sent[-1]["page"]["steps"][2]["state"] == "now")

    while_it_runs(none, does)
    assert [one.status for one in answers] == [200, 409] and "doesn't wait for an answer" in answers[1].json["error"]
    assert none.thread(now.question.id)[1] == ("human", "It's there now")
    none.let_go()
    none.until(lambda: none.is_open("api"))


def test_nothing_is_answered_that_was_not_asked(there: Together, its_site: Site):
    answer = asks(there, its_site, "answer_import", {"project": "shop", "text": "Yes"})
    assert answer.status == 409 and "doesn't wait for an answer" in answer.json["error"]


def test_a_question_about_more_repositories(there: Together, its_site: Site):
    """The project works on meanwhile."""
    api = repository(there)
    there.script("shop", GIVES_UP)
    there.outer.yours(threading.Event()).add_repository("shop", _asked(api))
    assert states(shown(there, "shop")) == ["now", "later", "later", "later"]
    there.until(lambda: shown(there, "shop").question is not None)
    assert there.states() == {"shop": "ready"}


@pytest.mark.parametrize("extends", [False, True], ids=["new", "more"])
def test_one_that_fails_says_why(there: Together, its_site: Site, monkeypatch: pytest.MonkeyPatch, extends: bool):
    """In `#help` and on the page, also when nothing of the project is left."""
    api, project = repository(there), "shop" if extends else "api"
    why = "The repository is gone."
    monkeypatch.setattr("swarm_cafe.projects.importing.Import._import", lambda _: NotAdded(why))
    if extends:
        there.outer.yours(threading.Event()).add_repository("shop", _asked(api))
    else:
        asks(there, its_site, "add", add(api.address))
    there.until(lambda: why in there.told() and "api" not in there.states())
    there.until(lambda: not there.home.project(project).importing.folder.exists())
    there.until(lambda: shown(there, project).failed == why)
    assert states(shown(there, project)) == ["done", "failed", "later", "later"]


def test_one_that_the_swarm_refuses_says_why(there: Together, its_site: Site):
    """It was right when you asked for it."""
    api = repository(there)
    yours = there.outer.yours(threading.Event())
    yours.add(_asked(api), None)
    there.imports(api, name="other")
    there.until(lambda: not orders(there.home))
    now = shown(there)
    assert now.failed is not None and "it's there already as other" in now.failed and now.failed in there.told()
    assert states(now) == ["failed", "later", "later", "later"]


def test_more_repositories_that_the_swarm_refuses_say_why(there: Together, its_site: Site):
    """The project works on, so nothing else says that they aren't there."""
    api = repository(there)
    there.outer.yours(threading.Event()).add_repository("shop", _asked(api))
    file = there.home.project("shop").settings / "project.yaml"
    file.write_text(
        file.read_text().replace("repositories:\n", f"repositories:\n- {{name: api, address: {api.address}}}\n")
    )
    there.until(lambda: not orders(there.home))
    now = shown(there, "shop")
    assert now.failed is not None and "api" in now.failed and now.failed in there.told()
    assert states(now) == ["failed", "later", "later", "later"]


def test_there_is_no_page_for_what_nobody_added(there: Together, its_site: Site):
    for address in ("/p/nothing/import", "/p/..%2f..%2fshop/import"):
        with looking(there) as read:
            assert page(read, address).page == "missing"
    assert states(shown(there, "shop")) == ["done"] * 4
