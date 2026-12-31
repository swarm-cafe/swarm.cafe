"""What you ask for with your projects, while the swarm runs. When it's stopped before it has done that, its next start
does it."""

import subprocess
from collections.abc import Generator
from pathlib import Path
from threading import Event

import pytest

from swarm_cafe.projects.adding import Asked
from swarm_cafe.projects.commands import orders
from swarm_cafe.projects.store import Refusal
from swarm_cafe.runner.swarm import Swarm
from tests.repo.conftest import Project
from tests.support.git_daemon import holding, is_waiting, serve
from tests.support.projects import Together, running, together
from tests.support.swarms import configure


class You:
    """Beside a swarm that runs, or that was stopped before it took in what you asked for."""

    def __init__(self, there: Together, runs: bool = True):
        self.there = there
        self.runs = runs
        if not runs:
            there.close()

    def __call__(self, what: str, *given: str, typed: str = "", name: str | None = None) -> None:
        """`given`: a project, a repository of it, or addresses such as `<address>#<branch>`. `typed`: to confirm it.
        Raises `Refusal`."""
        yours = self.there.yours()
        match what, given:
            case "add", _:
                yours.add([asked_for(one) for one in given], name)
            case "add-repository", (project, *addresses):
                yours.add_repository(project, [asked_for(one) for one in addresses])
            case "adopt", (project, *repository):
                yours.adopt(project, *(repository or [None]))
            case "archive", (project,):
                yours.archive(project)
            case "unarchive", (project,):
                yours.unarchive(project)
            case "delete", (project,):
                yours.delete(project, typed)
            case "backup", (address,):
                yours.back_up(address)
            case _:
                raise AssertionError(what, given)

    def asks(self, what: str, *given: str, typed: str = "", name: str | None = None) -> None:
        """Then the swarm has done it."""
        self(what, *given, typed=typed, name=name)
        assert len(orders(self.there.home)) == 1
        self.start()
        self.there.until(lambda: not orders(self.there.home))

    def refused(self, what: str, *given: str, typed: str = "", name: str | None = None) -> str:
        """Why. Nothing is asked of the swarm."""
        before = orders(self.there.home)
        with pytest.raises(Refusal) as refused:
            self(what, *given, typed=typed, name=name)
        assert orders(self.there.home) == before
        return str(refused.value)

    def start(self) -> None:
        if not self.runs:
            self.there.open()
            self.runs = True

    def until_ready(self, name: str) -> None:
        """Its loop runs."""
        self.there.until(lambda: self.there.states().get(name) == "ready" and self.there.is_open(name))

    def again(self, what: str, *given: str, typed: str = "") -> str:
        """The swarm is killed after it has done this, and before it has saved that. Gives back what you're told
        afterwards."""
        self(what, *given, typed=typed)
        ((_, file),) = orders(self.there.home)
        kept = file.read_bytes()
        self.there.until(lambda: not orders(self.there.home))
        self.there.restart()
        before = len(self.there.told())
        file.write_bytes(kept)
        self.there.until(lambda: not orders(self.there.home))
        return "\n".join(self.there.told()[before:])


def asked_for(given: str) -> Asked:
    address, _, branch = given.partition("#")
    return Asked(address, branch or None)


@pytest.fixture
def open_swarm(tmp_path: Path) -> Generator[Together]:
    with together(tmp_path, "shop") as there:
        yield there


@pytest.fixture
def you(open_swarm: Together) -> You:
    return You(open_swarm)


@pytest.fixture(params=[True, False], ids=["running", "stopped"])
def either(open_swarm: Together, request: pytest.FixtureRequest) -> Generator[You]:
    """While the swarm runs, and while it doesn't."""
    there = You(open_swarm, request.param)
    yield there
    there.start()


def imported(root: Path, name: str) -> Project:
    """One that the scripted agent can import."""
    there = Project(root / name)
    there.save({"check.sh": "true\n", "verify.sh": "true\n"}, "a check")
    return there


# ---- adding ---------------------------------------------------------------------------------------------------------


@pytest.mark.rule("R1.2-5")
def test_a_new_project(either: You):
    api = imported(either.there.root, "api")
    api.git("branch", "trunk")
    either.asks("add", f"{api.address}#trunk")
    either.until_ready("api")
    (its,) = either.there.shown("api").repositories
    assert (its.name, its.address, its.adopted) == ("api", api.address, False)
    assert either.there["api"].settings.repository.branch == "trunk"


@pytest.mark.rule("R9.3-5")
def test_a_new_project_with_two_repositories_and_a_name(either: You):
    web, api = imported(either.there.root, "web"), imported(either.there.root, "api")
    either.asks("add", web.address, f"{api.address}#main", name="both")
    assert [one.name for one in either.there.shown("both").repositories] == ["web", "api"]
    either.until_ready("both")


def test_what_cannot_be_added(either: You):
    api, shop = imported(either.there.root, "api"), either.there.projects["shop"]
    for words, reasons in {
        (str(api.path),): ["a local folder can't be a project"],
        ("https://me:s3cret@example.com/api",): ["leave the password out"],
        (f"{api.address}#develop",): ["there is no branch develop"],
        ("git://127.0.0.1:9/api.git",): ["git://127.0.0.1:9/api.git"],
        (shop.address,): ["it's there already as shop"],
        (api.address, f"{api.address}#main"): ["was given twice"],
    }.items():
        said = either.refused("add", *words)
        assert all(reason in said for reason in reasons) and "s3cret" not in said, said
    assert "there is a project shop already" in either.refused("add", api.address, name="shop")
    assert "can't be the name of a project" in either.refused("add", api.address, name="My Shop")
    assert not (either.there.home.settings / "api").exists()


def test_two_that_wait_have_two_names(you: You):
    """Also when nobody has taken in the first one yet."""
    for folder in ("one", "two"):
        (you.there.root / folder).mkdir()
    first, second = imported(you.there.root / "one", "api"), imported(you.there.root / "two", "api")
    you("add", first.address)
    assert "it's there already as api" in you.refused("add", first.address)
    you("add", second.address)
    assert [str(one) for one, _ in orders(you.there.home)] == [
        f"add api, with {first.address}",
        f"add api-2, with {second.address}",
    ]
    you.there.tick()
    assert you.there.states().keys() == {"api", "api-2", "shop"} and not orders(you.there.home)


@pytest.mark.rule("R9.3-5")
def test_another_repository_for_a_project(either: You):
    api = imported(either.there.root, "api")
    either.asks("add-repository", "shop", f"{api.address}#main")
    either.there.until(lambda: len(either.there.shown("shop").repositories) == 2 and either.there.is_open("shop"))
    assert "there is no project velvet" in either.refused("add-repository", "velvet", api.address)
    assert "is in shop already" in either.refused("add-repository", "shop", api.address)


def test_what_is_refused_only_by_the_swarm_is_told(you: You):
    """It was right when you asked for it."""
    api = imported(you.there.root, "api")
    you.there.close()
    you.runs = False
    you("add", api.address)
    configure(you.there.home, api.address, name="other")
    you.start()
    you.there.until(lambda: not orders(you.there.home))
    (told,) = [one for one in you.there.told() if "You asked to" in one]
    assert told.startswith(f"You asked to add api, with {api.address}. That can't be done: ")
    assert "it's there already as other" in told and "api" not in you.there.states()


# ---- adopting, archiving and deleting -------------------------------------------------------------------------------


@pytest.mark.rule("R9.3-2")
@pytest.mark.parametrize("runs", [True, False], ids=["running", "stopped"])
def test_a_repository_is_adopted(tmp_path: Path, runs: bool):
    with running(Together(tmp_path)) as there:
        there.sign_in()
        there.imports(web := imported(tmp_path, "web"), imported(tmp_path, "api"))
        there.until(lambda: there.is_open("shop"))
        you = You(there, runs)
        assert "Say which one: web and api" in you.refused("adopt", "shop")
        assert "there is no repository velvet in shop" in you.refused("adopt", "shop", "velvet")
        you.asks("adopt", "shop", "web")
        assert "That is epic 1 of shop. It's Ready already" in there.told()[-1]
        assert there["shop"].one("SELECT title FROM version WHERE ticket = 1") == "Adopt web"
        assert web.git("status", "--porcelain") == ""


def test_an_adopted_one_is_not_adopted_again(either: You):
    assert "shop is adopted already" in either.refused("adopt", "shop")


def test_archived_and_back_and_deleted(either: You):
    there = either.there
    assert "Archive shop first" in either.refused("delete", "shop", typed="shop")
    assert "shop isn't archived" in either.refused("unarchive", "shop")
    either.asks("archive", "shop")
    there.until_settled("shop")
    assert there.states() == {"shop": "archived"}
    assert "archived already" in either.refused("archive", "shop")
    either.asks("unarchive", "shop")
    either.until_ready("shop")
    either.asks("archive", "shop")
    there.until_settled("shop")
    for typed in ("", "velvet"):
        assert "Type its name, shop, to confirm it" in either.refused("delete", "shop", typed=typed)
    either.asks("delete", "shop", typed="shop")
    there.until(lambda: there.states() == {})
    assert not there.home.project("shop").folder.exists() and "The project shop is deleted" in there.told()[-1]


def test_one_that_is_not_there(either: You):
    for words in (("archive", "velvet"), ("unarchive", "velvet"), ("delete", "velvet"), ("adopt", "velvet")):
        assert "there is no project velvet, only shop" in either.refused(*words)


# ---- one after another, for the same project ------------------------------------------------------------------------


def given(there: Together, first: str, what: str) -> tuple[tuple[str, ...], str]:
    """What you give for this, and what you type to confirm it. `first`: what you asked for before."""
    name = "api" if first == "add" else "shop"
    match what:
        case "add":
            return (what, there.projects[name].address), ""
        case "add-repository":
            return (what, name, there.projects["more"].address), ""
        case "adopt" if first == "add-repository":
            return (what, name, "more"), ""
        case _:
            return (what, name), name


@pytest.fixture(params=[True, False], ids=["running", "stopped"])
def waits(tmp_path: Path, first: str, request: pytest.FixtureRequest) -> Generator[You]:
    """The first one still waits, for a project that can be adopted."""
    with running(Together(tmp_path)) as there:
        there.sign_in()
        for name in ("shop", "api", "more"):
            there.projects[name] = imported(tmp_path, name)
        there.imports(there.projects["shop"])
        there.until(lambda: there.is_open("shop"))
        you = You(there)
        if first in ("unarchive", "delete"):
            you.asks("archive", "shop")
            there.until_settled("shop")
        if not request.param:
            there.close()
            you.runs = False
        words, typed = given(there, first, first)
        you(*words, typed=typed)
        yield you
        you.start()


@pytest.mark.parametrize(
    ("first", "reasons"),
    {
        "add": {
            "add": "it's there already as api",
            "add-repository": "api is still being imported. Add more once that is done",
            "adopt": "api is still being imported. Adopt it once that is done",
            "unarchive": "api isn't archived",
            "delete": "Archive api first",
        },
        "add-repository": {
            "add": "it's there already as shop",
            "add-repository": "other repositories are being added to shop",
            "adopt": "more is still being added to shop. Adopt it once that is done",
            "unarchive": "shop isn't archived",
            "delete": "Archive shop first",
        },
        "adopt": {
            "add": "it's there already as shop",
            "unarchive": "shop isn't archived",
            "delete": "Archive shop first",
        },
        "archive": {
            "add": "shop is archived, unarchive it",
            "add-repository": "shop is archived. Unarchive it first",
            "adopt": "shop is archived. Unarchive it first",
            "archive": "shop is being archived already",
        },
        "unarchive": {
            "add": "it's there already as shop",
            "add-repository": "shop is being unarchived. Add more once that is done",
            "unarchive": "shop is being unarchived already",
        },
        "delete": {
            "add": "it's there as shop, which is being deleted",
            "add-repository": "shop is being deleted",
            "adopt": "shop is being deleted",
            "archive": "shop is being deleted",
            "unarchive": "shop is being deleted",
            "delete": "shop is being deleted",
        },
    }.items(),
    ids=lambda one: one if isinstance(one, str) else "refused",
)
def test_what_is_refused_while_another_one_waits(waits: You, first: str, reasons: dict[str, str]):
    """With the true reason."""
    for second, reason in reasons.items():
        words, typed = given(waits.there, first, second)
        assert reason in waits.refused(*words, typed=typed), second


@pytest.mark.parametrize(
    ("first", "second"),
    [
        ("add", "archive"),
        ("add-repository", "archive"),
        ("adopt", "add-repository"),
        ("adopt", "adopt"),  # it's the same epic
        ("adopt", "archive"),
        ("archive", "unarchive"),
        ("archive", "delete"),
        ("unarchive", "adopt"),
        ("unarchive", "archive"),
        ("unarchive", "delete"),
    ],
)
def test_the_last_one_counts_while_another_one_waits(waits: You, first: str, second: str):
    there, name = waits.there, "api" if first == "add" else "shop"
    words, typed = given(there, first, second)
    waits(*words, typed=typed)
    waits.start()
    there.until(lambda: not orders(there.home))
    match second:
        case "archive":
            there.until_settled(name)
            assert there.states()[name] == "archived"
        case "delete":
            there.until(lambda: name not in there.states())
        case "add-repository":
            there.until(lambda: len(there.shown(name).repositories) == 2)
        case _:
            waits.until_ready(name)
    if "adopt" in (first, second):
        assert any("That is epic 1 of shop" in one for one in there.told())
    assert not [one for one in there.told() if "can't be done" in one]


@pytest.mark.parametrize("runs", [True, False], ids=["running", "stopped"])
@pytest.mark.parametrize("second", ["archive", "delete", "adopt", "unarchive", "add-repository"])
def test_while_its_remote_is_asked(tmp_path: Path, runs: bool, second: str):
    """It's being unarchived, and the swarm has begun with that."""
    with together(tmp_path, "shop") as there:
        you, remote = You(there), there.projects["shop"].path / ".git"
        you.asks("archive", "shop")
        there.until_settled("shop")
        with holding(remote):
            you.asks("unarchive", "shop")
            there.until(lambda: is_waiting(remote))
            if not runs:
                there.close()
                you.runs = False
            match second:
                case "unarchive":
                    assert "shop is being unarchived already" in you.refused(second, "shop")
                case "add-repository":
                    more = imported(tmp_path, "more")
                    assert "shop is being unarchived. Add" in you.refused(second, "shop", more.address)
                case "adopt":
                    assert "shop is adopted already" in you.refused(second, "shop")
                case _:
                    you(second, "shop", typed="shop")
            if not runs:
                there.open(settled=False)
                you.runs = True
            if second in ("archive", "delete"):  # nobody waits for the answer any more
                there.until(lambda: not orders(there.home))
                there.until_settled("shop")
                assert there.states() == ({"shop": "archived"} if second == "archive" else {})
        if second not in ("archive", "delete"):
            you.until_ready("shop")
        assert not [one for one in there.told() if "can't be done" in one]


def test_a_name_that_is_being_deleted(you: You):
    you.asks("archive", "shop")
    you.there.until_settled("shop")
    you("delete", "shop", typed="shop")
    api = imported(you.there.root, "api")
    assert "shop is being deleted. Give the new one another name" in you.refused("add", api.address, name="shop")


def test_several_in_a_row_before_the_next_start(open_swarm: Together):
    """Each counts on the one before, also for a project that nobody has begun with."""
    you = You(open_swarm, runs=False)
    api = imported(open_swarm.root, "api")
    you("add", api.address)
    for what in ("archive", "unarchive", "archive"):
        you(what, "api")
        you(what, "shop")
    you("delete", "api", typed="api")
    you.start()
    open_swarm.until(lambda: not orders(open_swarm.home) and open_swarm.states() == {"shop": "archived"})
    assert not [one for one in open_swarm.told() if "can't be done" in one]


def test_an_archived_one_adopts_nothing_while_it_ends(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Its loop still finishes a merge then."""
    with running(Together(tmp_path)) as there:
        there.sign_in()
        there.imports(imported(tmp_path, "shop"))
        there.until(lambda: there.is_open("shop"))
        ends = Event()
        finish = Swarm.finish
        monkeypatch.setattr(Swarm, "finish", lambda self, how: finish(self, how) or not ends.is_set())
        there.outer.archive("shop")
        there.tick()
        assert there.is_open("shop")
        with pytest.raises(Refusal, match="shop doesn't run now: archived"):
            there.outer.adopt("shop", None)
        you = You(there)
        you("unarchive", "shop")
        you("adopt", "shop")
        there.tick()
        assert [one.what for one, _ in orders(there.home)] == ["adopt"]  # it waits until the project runs again
        ends.set()
        there.until(lambda: not orders(there.home))
        assert "That is epic 1 of shop" in there.told()[-1] and there.states() == {"shop": "ready"}


# ---- the backup -----------------------------------------------------------------------------------------------------


@pytest.mark.rule("R9.4-2")
def test_a_backup_is_named(either: You):
    remote = either.there.root / "backup.git"
    subprocess.run(["git", "init", "--quiet", "--bare", "--initial-branch=main", str(remote)], check=True)
    either.asks("backup", address := serve(remote))
    settings = either.there.home.settings

    def commit(repository: Path) -> str:
        command = ["git", f"--git-dir={repository}", "rev-parse", "--verify", "--quiet", "main"]
        return subprocess.run(command, capture_output=True, text=True, check=False).stdout

    either.there.until(lambda: commit(remote) == commit(settings / ".git") != "")
    assert f"backup: {address}\n" in (settings / "shared.yaml").read_text()
    either.there.restart()
    assert either.there.states() == {"shop": "ready"}


def test_what_cannot_be_a_backup(either: You):
    reading = Project(either.there.root / "theirs")
    for address, reason in {
        str(reading.path): "a local folder can't be a project",
        "https://me:s3cret@example.com/x": "leave the password out",
        "git://127.0.0.1:9/x.git": "git://127.0.0.1:9/x.git: ",
        serve(reading.path / ".git", pushing=False): "you can read it, but not push",
    }.items():
        said = either.refused("backup", address)
        assert reason in said and "s3cret" not in said


# ---- killed in the middle -------------------------------------------------------------------------------------------


def test_what_was_done_is_not_done_again(you: You):
    """You're told nothing about it either."""
    api, more = imported(you.there.root, "api"), imported(you.there.root, "more")
    assert "You asked" not in you.again("add", api.address)
    you.until_ready("api")
    assert "You asked" not in you.again("add-repository", "api", more.address)
    you.there.until(lambda: len(you.there.shown("api").repositories) == 2 and you.there.is_open("api"))
    assert "You asked" not in you.again("archive", "shop")
    you.there.until_settled("shop")
    assert "You asked" not in you.again("unarchive", "shop")
    you.until_ready("shop")
    you.asks("archive", "shop")
    you.there.until_settled("shop")
    assert "You asked" not in you.again("delete", "shop", typed="shop")
    you.there.until(lambda: you.there.states().keys() == {"api"})
