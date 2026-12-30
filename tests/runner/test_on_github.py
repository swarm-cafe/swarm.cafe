"""A whole swarm on a project on GitHub, from CI to the merge, also while GitHub is away."""

import hashlib
import re
import threading
from collections.abc import Callable, Generator
from contextlib import AbstractContextManager
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from swarm_cafe.connectors.merge_requests import SignInRefused, Unreachable
from swarm_cafe.connectors.stand_in import StandIn, requests_in
from swarm_cafe.core.inputs import TaskPlan
from swarm_cafe.repo.git import Git, GitFailed
from swarm_cafe.repo.remote import Remote
from swarm_cafe.runner.request import ticket
from swarm_cafe.runner.service import Contact, Pauses, Service, There
from swarm_cafe.workflow.types import CI_AGENT, CODER
from tests.repo.conftest import Project
from tests.runner.conftest import Opens
from tests.support.fake_github import FakeGitHub
from tests.support.git_over_http import file_of
from tests.support.swarms import HAND_IN, SwarmUnderTest, plan

ONE, TWO = f"echo one > one\n{HAND_IN}", f"echo two > two\n{HAND_IN}"
LOGIN = "Sign in under Settings, Accounts"


@pytest.fixture
def github(project: Project) -> Generator[FakeGitHub]:
    with FakeGitHub(Git(project.path / ".git")) as fake:
        fake.required_checks = ("verify",)
        fake.ci = lambda commit: fake.check("verify", commit, "success")
        yield fake


@pytest.fixture
def on_github(opens: Opens, github: FakeGitHub) -> Callable[..., AbstractContextManager[SwarmUnderTest]]:
    return lambda **settings: opens(on_github=github, **settings)


@pytest.fixture
def there(on_github: Callable[..., AbstractContextManager[SwarmUnderTest]]) -> Generator[SwarmUnderTest]:
    with on_github() as swarm:
        yield swarm


def head(project: Project) -> str:
    return project.git("rev-parse", "main")


def landed(project: Project) -> list[str]:
    """The epics in main, the last one first. Each is there with one commit."""
    return re.findall(
        r"^Swarm-Ticket: (\d+)$", project.git("log", "--first-parent", "--format=%B", "main"), re.MULTILINE
    )


def until_done(there: SwarmUnderTest, epic: int) -> None:
    there.until(lambda: there.state(epic) == "done" and not there.tick())


def failures(there: SwarmUnderTest) -> list[Any]:
    return there.all("SELECT ticket, text FROM result WHERE kind = 'failure'")


def passed_ci(there: SwarmUnderTest, epic: int) -> str:
    query = "SELECT sha FROM result WHERE ticket = ? AND kind = 'ci' AND ok = 1 ORDER BY id DESC LIMIT 1"
    return there.one(query, epic)


def is_merged_once(there: SwarmUnderTest, project: Project, github: FakeGitHub, epic: int) -> None:
    """And nothing of it is left there or here."""
    (request,) = github.requests.values()
    assert request.merged_as is not None and request.merged_by == github.me and request.branch == f"swarm/epic-{epic}"
    assert landed(project) == [str(epic)] and failures(there) == []
    assert github.at(request.branch) is None
    assert there.git("for-each-ref", "--format=%(refname)", "refs/heads", "refs/swarm") == ""
    assert there.core.sending("merge") == [] and there.core.open_work() == []


# ---- the usual way --------------------------------------------------------------------------------------------------


def test_an_epic_is_merged_by_itself(there: SwarmUnderTest, project: Project, github: FakeGitHub):
    before, epic = head(project), there.epic(ONE)
    until_done(there, epic)
    is_merged_once(there, project, github, epic)
    assert project.git("rev-list", f"{before}..main").split() == [head(project)]
    tested = passed_ci(there, epic)
    assert tested != head(project) and project.git("diff", tested, "main") == ""
    assert there.one("SELECT sha FROM main_version ORDER BY id DESC LIMIT 1") == head(project)
    said = " ".join(text for _, text in there.said(f"#{epic}"))
    assert f"epic #{epic}, An epic, is merged into main." in said and "isn't exactly" not in said
    assert there.told() == []


def test_the_next_epic_begins_on_what_github_has_merged(there: SwarmUnderTest, project: Project, github: FakeGitHub):
    first = there.epic(ONE)
    until_done(there, first)
    second = there.epic(TWO)
    until_done(there, second)
    assert landed(project) == [str(second), str(first)] and "main-moved" not in there.moves(second)


@pytest.mark.parametrize("methods", [{"squash"}, {"merge", "squash", "rebase"}])
def test_every_way_to_merge_gives_the_tested_content(
    on_github: Callable[..., AbstractContextManager[SwarmUnderTest]],
    project: Project,
    github: FakeGitHub,
    methods: set[str],
):
    github.methods = methods
    with on_github(merge="commit" if "merge" in methods else "rebase") as there:
        epic = there.epic(ONE)
        until_done(there, epic)
        assert project.git("diff", passed_ci(there, epic), "main") == "" and failures(there) == []


def test_a_fix_of_the_ci_agent_is_pushed_too(there: SwarmUnderTest, project: Project, github: FakeGitHub):
    epic = there.epic(f"echo no > broken\n{HAND_IN}")
    until_done(there, epic)
    is_merged_once(there, project, github, epic)
    assert there.ends(epic, CI_AGENT) == ["handed_in"] and "broken" not in there.files("origin/main")


@pytest.mark.parametrize("lines", [ONE, f"echo no > broken\n{HAND_IN}"], ids=["as it was built", "with a fix"])
def test_an_epic_of_a_project_whose_gates_are_only_in_the_settings(
    on_github: Callable[..., AbstractContextManager[SwarmUnderTest]], project: Project, github: FakeGitHub, lines: str
):
    """What is tested is a version then, and what GitHub has is one commit of the project. With the fix, nothing is left
    that the epic changes, and it's merged all the same."""
    with on_github(imported=True) as there:
        before, epic = head(project), there.epic(lines)
        until_done(there, epic)
        assert project.git("log", "--format=%s", f"{before}..main") == "An epic"
        (request,) = github.requests.values()
        assert request.merged_as == head(project) and failures(there) == []
        tested = there.worktrees.commit_in(passed_ci(there, epic), "shop")
        assert there.git("rev-parse", f"{tested}^{{tree}}") == project.git("rev-parse", "main^{tree}")
        assert (there.ends(epic, CI_AGENT) == ["handed_in"]) == (lines != ONE)
        assert not (project.git("log", "--format=%B", "main").count("Swarm-"))
        assert there.git("for-each-ref", "--format=%(refname)", "refs/heads", "refs/swarm") == ""


# ---- main moves -----------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("at", ["epic is open", "merge begins"])
def test_main_moves_between_ci_and_the_merge(there: SwarmUnderTest, project: Project, github: FakeGitHub, at: str):
    yours: list[str] = []

    def moves(point: str) -> None:
        if point == at and not yours:
            yours.append(github.push("bob", "main", {"yours.txt": "yours\n"}))

    there.at = moves
    epic = there.epic(ONE)
    until_done(there, epic)
    is_merged_once(there, project, github, epic)
    assert "main-moved" in there.moves(epic)
    tested = passed_ci(there, epic)
    assert project.git("log", "-1", "--format=%P", tested) == yours[0] and project.git("diff", tested, "main") == ""


@pytest.mark.parametrize("strict", [False, True])
def test_main_moves_in_the_moment_of_the_merge(
    there: SwarmUnderTest, project: Project, github: FakeGitHub, strict: bool
):
    github.main_moves_at_merge, github.strict = True, strict
    epic = there.epic(ONE)
    until_done(there, epic)
    is_merged_once(there, project, github, epic)
    said = " ".join(text for _, text in there.said(f"#{epic}"))
    assert ("main-moved" in there.moves(epic)) is strict
    assert ("so main isn't exactly what was tested" in said) is not strict
    assert (project.git("diff", passed_ci(there, epic), "main") == "") is strict
    assert there.one("SELECT sha FROM main_version ORDER BY id DESC LIMIT 1") == head(project)


# ---- GitHub is away -------------------------------------------------------------------------------------------------

# what is asked there when it goes away, and whether the epic waits in CI or in Release
OUTAGES = {
    "listen": r"GET .*/pulls/\d+",
    "push": r"POST .*/git-receive-pack",
    "open": r"POST .*/pulls",
    "checks": r"GET .*/check-runs",
    "merge": r"PUT .*/merge",
    "fetching main": r"POST .*/git-upload-pack",
}


@pytest.mark.rule("R11.2-5")
@pytest.mark.parametrize("asked", OUTAGES)
def test_github_is_away(there: SwarmUnderTest, project: Project, github: FakeGitHub, asked: str):
    gone = threading.Event()

    def goes() -> None:
        github.away = True
        gone.set()
        raise Unreachable("the connection failed")

    epic = there.epic(ONE)
    second = there.epic(f'while [ ! -e "$SCRIPTED/on" ]; do sleep 0.02; done\n{TWO}')
    (task,) = there.tasks(second)
    if asked != "fetching main":
        there.until(lambda: there.state(epic) == "ci")
    github.meanwhile(OUTAGES[asked], goes)
    there.until(gone.is_set)
    (there.home.caches / "scripted/on").touch()
    there.until(lambda: there.state(task) == "done")  # another epic goes on
    assert there.told() == []
    there.move_clock(11)
    there.until(lambda: there.told())
    for _ in range(3):
        there.move_clock(20)
        there.tick()
    (away,) = there.told()
    assert away.startswith("GitHub can't be reached since ") and there.state(epic) != "done"
    github.away = False
    there.until(lambda: there.state(epic) == there.state(second) == "done" and not there.tick())
    assert there.told() == [away, "GitHub can be reached again, so everything goes on."]
    assert failures(there) == [] and sorted(landed(project)) == [str(epic), str(second)]
    assert [request.merged_by for request in github.requests.values()] == [github.me] * 2


@pytest.mark.parametrize("when", ["before the suite", "after the suite", "after a fix of the CI agent"])
def test_ci_goes_on_with_others_while_github_is_away(
    there: SwarmUnderTest, project: Project, github: FakeGitHub, when: str
):
    """An epic that waits for GitHub doesn't keep CI's only worktree."""
    fixed = when == "after a fix of the CI agent"
    gone = threading.Event()

    def goes() -> None:
        github.away = True
        gone.set()
        raise Unreachable("the connection failed")

    def at(point: str) -> None:
        if point == "epic work taken" and there.state(epic) == "ci" and not gone.is_set():
            github.away = True
            gone.set()

    second = there.epic()
    (story,) = [number for (number,) in there.all("SELECT id FROM ticket WHERE parent = ?", second)]
    waits = f'while [ ! -e "$SCRIPTED/on" ]; do sleep 0.02; done\n{TWO}'
    (task,) = there.planned(story, TaskPlan("Two", plan(waits), (1,), requires_ci=True))
    epic = there.epic(f"echo no > broken\n{HAND_IN}" if fixed else ONE)
    if when == "before the suite":
        there.at = at
    else:
        github.meanwhile(OUTAGES["push"], goes)
    there.until(gone.is_set)
    (there.home.caches / "scripted/on").touch()
    there.until(lambda: there.state(task) == "done")
    assert there.gates(task, "verify") == [1] and github.away and there.state(epic) == "ci"
    github.away = False
    there.until(lambda: there.state(epic) == there.state(second) == "done" and not there.tick())
    assert failures(there) == [] and sorted(landed(project)) == sorted([str(epic), str(second)])
    assert there.ends(epic, CI_AGENT) == (["interrupted"] if fixed else [])
    if fixed:
        assert "Swarm-Fix: Removed what was broken" in project.git("log", "--format=%B", "main").splitlines()
        shown = there.core.shown(epic)
        assert shown is not None and ticket(shown).count("- Removed what was broken") == 1


def test_an_outage_is_no_failed_try_of_the_ci_agent(there: SwarmUnderTest, project: Project, github: FakeGitHub):
    """However long it is. What the agent fixed is on the epic's branch, so plain code goes on from there."""
    gone = threading.Event()

    def goes() -> None:
        github.away = True
        gone.set()
        raise Unreachable("the connection failed")

    epic = there.epic(f"echo no > broken\n{HAND_IN}")
    github.meanwhile(OUTAGES["push"], goes)
    there.until(gone.is_set)
    there.move_clock(there.settings.limits.ci.total_seconds() / 60 + 1)
    there.until(lambda: there.ends(epic, CI_AGENT) != [None])
    assert there.ends(epic, CI_AGENT) == ["interrupted"] and failures(there) == []
    github.away = False
    until_done(there, epic)
    is_merged_once(there, project, github, epic)
    assert there.ends(epic, CI_AGENT) == ["interrupted"] and there.gates(epic, "verify") == [0, 1]


def _service() -> Service:
    contact = Contact(lambda: datetime.now(UTC))
    requests = StandIn(requests_in(None, "shop"), "shop", lambda new, old: None)
    return Service([There("shop", "GitHub", requests)], {}, lambda: None, contact, Pauses())


def test_the_pauses_of_an_epic_in_ci():
    """As long as those of any other work, and they begin again once the service has done what the epic needs."""
    service, now = _service(), datetime.now(UTC)
    assert service.not_before(1) is None
    waits: list[float] = []
    for _ in range(8):
        service.put_off(1, now)
        until = service.not_before(1)
        assert until is not None
        waits.append((until - now).total_seconds())
    assert waits == [5, 10, 20, 40, 80, 160, 300, 300] and service.not_before(2) is None
    service.went_through(1)
    assert service.not_before(1) is None
    service.put_off(1, now)
    assert service.not_before(1) == now + timedelta(seconds=5)


@pytest.mark.parametrize("what", [r"/git-receive-pack$", r"/pulls$", r"/merge$"])
def test_an_answer_is_lost(there: SwarmUnderTest, project: Project, github: FakeGitHub, what: str):
    """It was done all the same, and it isn't done again."""
    github.loses_the_answer_to = what
    epic = there.epic(ONE)
    until_done(there, epic)
    is_merged_once(there, project, github, epic)
    assert github.loses_the_answer_to is None and "main-moved" not in there.moves(epic)


def test_the_pauses_of_a_piece_of_work():
    """Each is twice as long as the one before, up to five minutes. When it's stopped, that is at once."""

    class Stopped(threading.Event):
        waited: list[float | None] = []

        def wait(self, timeout: float | None = None) -> bool:
            self.waited.append(timeout)
            if len(self.waited) == 9:
                self.set()
            return self.is_set()

    def fails() -> str:
        raise Unreachable("the connection failed")

    service, stopped = _service(), Stopped()
    assert service.patiently(lambda: "done", stopped) == "done" and stopped.waited == []
    assert service.patiently(fails, stopped) is None
    assert stopped.waited == [5, 10, 20, 40, 80, 160, 300, 300, 300]
    assert service.patiently(lambda: "done", stopped) is None


def test_a_short_outage_isnt_told(there: SwarmUnderTest, github: FakeGitHub):
    epic = there.epic(ONE)
    there.until(lambda: there.state(epic) == "ci")
    github.away = True
    there.until(lambda: any(one.kind == "away" for one in _outages(there)))
    there.move_clock(5)
    there.tick()
    github.away = False
    until_done(there, epic)
    assert there.told() == []


def _outages(there: SwarmUnderTest) -> list[Any]:
    contact = there.swarm._service.contact  # pyright: ignore[reportPrivateUsage]
    assert contact is not None
    return [one for one in (contact.outage("away"), contact.outage("sign-in")) if one is not None]


def test_an_outage_is_told_once_over_a_restart(there: SwarmUnderTest, github: FakeGitHub):
    epic = there.epic(ONE)
    there.until(lambda: there.state(epic) == "ci")
    github.away = True
    there.until(lambda: _outages(there))
    there.move_clock(11)
    there.until(lambda: there.told())
    there.close()
    there.restart()
    there.until(lambda: _outages(there))
    there.move_clock(11)
    for _ in range(20):
        there.tick()
    assert len(there.told()) == 1
    assert list(there.shared.outages().values()) == there.told()
    github.away = False
    until_done(there, epic)
    assert len(there.told()) == 2 and there.shared.outages() == {}


def test_an_epic_can_be_cancelled_while_github_is_away(there: SwarmUnderTest, project: Project, github: FakeGitHub):
    """Its merge was asked for, and nobody knows whether it was done. It wasn't."""
    before = head(project)

    def goes() -> None:
        github.away = True
        raise Unreachable("the connection failed")

    github.meanwhile(r"PUT .*/merge", goes)
    epic = there.epic(ONE)
    there.until(lambda: github.away)
    there.cancel(epic)
    for _ in range(10):
        there.tick()
    assert there.state(epic) == "release"
    github.away = False
    there.until(lambda: there.state(epic) == "cancelled" and not there.tick())
    (request,) = github.requests.values()
    assert head(project) == before and not request.open and github.at(request.branch) is None


def test_why_a_merge_cant_be_fetched_is_said_once(
    there: SwarmUnderTest, project: Project, github: FakeGitHub, monkeypatch: pytest.MonkeyPatch
):
    """It's merged all the same, so it can only be tried again. Whoever reads along has to know why nothing goes on."""
    fetch, tries = Remote.fetch, list[str]()

    def refused(remote: Remote, commit: str) -> None:
        tries.append(commit)
        if len(tries) < 6:
            raise GitFailed("upload-pack: not our ref")
        fetch(remote, commit)

    monkeypatch.setattr(Remote, "fetch", refused)
    epic = there.epic(ONE)
    until_done(there, epic)
    is_merged_once(there, project, github, epic)
    (said,) = [line for line in there.says if "not our ref" in line]
    assert said.startswith(f"epic {epic}: it's merged") and "tried again" in said and len(tries) == 6


# ---- the start ------------------------------------------------------------------------------------------------------


def test_serve_starts_while_github_is_away(there: SwarmUnderTest, project: Project, github: FakeGitHub):
    epic = there.epic(ONE)
    (task,) = there.tasks(epic)
    there.close()
    github.away = True
    there.restart()
    there.until(lambda: there.state(task) == "done")
    assert any("The swarm starts with the main that it has" in line for line in there.says)
    github.away = False
    until_done(there, epic)
    is_merged_once(there, project, github, epic)


def test_the_first_start_needs_github(there: SwarmUnderTest, github: FakeGitHub):
    there.close()
    (there.home.repo / "refs/remotes/origin/main").unlink()
    github.away = True
    with pytest.raises(Unreachable, match="the first start needs the project's remote"):
        there.restart()
    there.close()
    github.away, github.token = False, "another"
    with pytest.raises(SignInRefused, match="`swarmcafe login github`"):
        there.restart()
    there.close()
    github.token = "a-token"
    there.restart()


# ---- the sign-in ----------------------------------------------------------------------------------------------------


def test_the_sign_in_stopped_working(there: SwarmUnderTest, project: Project, github: FakeGitHub):
    epic = there.epic(ONE)
    there.until(lambda: there.state(epic) == "ci")
    github.withdrawn.add("a-token")
    there.until(lambda: there.told())
    for _ in range(20):
        there.tick()
    (said,) = there.told()
    assert said.startswith("The sign-in for GitHub doesn't work") and LOGIN in said and "a-token" not in said
    github.withdrawn.clear()
    until_done(there, epic)
    is_merged_once(there, project, github, epic)
    assert there.told() == [said, "The sign-in for GitHub works again, so everything goes on."]


def test_the_token_is_nowhere(there: SwarmUnderTest, github: FakeGitHub):
    github.token = "a-token"
    epic = there.epic(ONE)
    until_done(there, epic)
    files = [file for file in there.home.folder.rglob("*") if file.is_file()]
    assert [file for file in files if b"a-token" in file.read_bytes()] == []
    assert not [line for line in there.says if "a-token" in line]


# ---- cancelled, and somebody else -----------------------------------------------------------------------------------


def test_a_cancelled_epic_is_closed_there(
    on_github: Callable[..., AbstractContextManager[SwarmUnderTest]], project: Project, github: FakeGitHub
):
    with on_github(approval="owner") as there:
        before, epic = head(project), there.epic(ONE)
        there.until(lambda: there.state(epic) == "blocked" and not there.tick())
        (request,) = github.requests.values()
        assert request.open
        there.cancel(epic)
        there.until(lambda: there.state(epic) == "cancelled" and not there.tick())
        assert not request.open and request.merged_as is None and github.at(request.branch) is None
        assert head(project) == before
        assert there.git("for-each-ref", "--format=%(refname)", "refs/heads", "refs/swarm") == ""


def test_a_cancelled_epic_keeps_the_commits_of_somebody_else(
    on_github: Callable[..., AbstractContextManager[SwarmUnderTest]], github: FakeGitHub
):
    with on_github(approval="owner") as there:
        epic = there.epic(ONE)
        there.until(lambda: there.state(epic) == "blocked" and not there.tick())
        theirs = github.push(github.person("bob"), f"swarm/epic-{epic}", {"bobs.txt": "bob\n"})
        there.cancel(epic)
        there.until(lambda: there.state(epic) == "cancelled" and not there.tick())
        assert github.at(f"swarm/epic-{epic}") == theirs
        assert any("commits of somebody else, so it stays" in line for line in there.says)


def test_what_somebody_says_there_reaches_the_epic(
    on_github: Callable[..., AbstractContextManager[SwarmUnderTest]], github: FakeGitHub
):
    with on_github(approval="owner") as there:
        epic = there.epic({CODER: ONE})
        there.until(lambda: there.state(epic) == "blocked" and not there.tick())
        bob = github.person("bob")
        github.review(bob, 1, "CHANGES_REQUESTED", "Name it two", [("one", None, 1, "Why?")])
        query = "SELECT kind, author, text, state FROM change_request"
        there.until(lambda: there.all(query))
        assert there.all(query)[0][:3] == ("review", "bob", "Name it two\n\none:1: Why?")


@pytest.mark.parametrize("other", [False, True])
def test_somebody_merges_it_by_hand(
    on_github: Callable[..., AbstractContextManager[SwarmUnderTest]], project: Project, github: FakeGitHub, other: bool
):
    """`other`: with a commit of their own, which nobody has tested. Their branch stays then."""
    with on_github(approval="owner") as there:
        epic = there.epic(ONE)
        there.until(lambda: there.state(epic) == "blocked" and not there.tick())
        bob = github.person("bob")
        if other:
            github.push(bob, f"swarm/epic-{epic}", {"bobs.txt": "bob\n"})
        github.merge_by_hand(bob, 1)
        until_done(there, epic)
        said = " ".join(text for _, text in there.said(f"#{epic}"))
        assert f"bob merged it, and not the swarm. It {"hadn't" if other else 'had'} passed CI." in said
        assert landed(project) == [str(epic)] and (github.at(f"swarm/epic-{epic}") is None) is not other


@pytest.mark.rule("R7.4-2", "R11.3-2", "R11.3-3")
def test_github_goes_on_refusing_the_merge(there: SwarmUnderTest, project: Project, github: FakeGitHub):
    """Until somebody resolves a conversation there, for example. You're told once, with the reason."""

    def refused() -> int:
        return sum(1 for one in github.asked if one.verb == "PUT" and one.path.endswith("/merge"))

    def about() -> list[str]:
        """The other one with the reason is for the dev lead."""
        both = [text for _, text in there.said(f"#{epic}") if "A conversation must be resolved" in text]
        return [text for text in both if "`swarm require`" not in text]

    github.open_conversation = True
    epic = there.epic(ONE)
    there.until(lambda: refused() == 1 and there.state(epic) == "ci")
    assert about() == []  # that can be over at once, such as when a check has just begun again
    there.until(lambda: refused() >= 4)
    (said,) = about()
    assert "doesn't let this epic into main" in said and "no other epic is merged" in said and "by itself" in said
    there.close()
    there.restart()
    there.until(lambda: refused() >= 7)
    assert len(about()) == 1 and failures(there) == []
    github.open_conversation = False
    until_done(there, epic)
    assert landed(project) == [str(epic)]


def test_the_pauses_of_a_merge_that_stays_blocked():
    """They grow as long as the reason stays the same. What its work in CI does changes nothing about them."""
    service, now = _service(), datetime.now(UTC)
    waits: list[float] = []
    for times in range(1, 9):
        assert service.refused(1, "no", now) == times
        service.went_through(1)
        until = service.merge_not_before(1)
        assert until is not None
        waits.append((until - now).total_seconds())
    assert waits == [5, 10, 20, 40, 80, 160, 300, 300]
    assert service.merge_not_before(2) is None and service.not_before(1) is None
    assert service.refused(1, "something else", now) == 1
    assert service.merge_not_before(1) == now + timedelta(seconds=5)


def test_the_approvals_that_github_requires(there: SwarmUnderTest, project: Project, github: FakeGitHub):
    """The project's settings require none, and GitHub does."""
    before, github.required_approvals = head(project), 1
    epic = there.epic(ONE)
    there.until(lambda: there.state(epic) == "blocked" and not there.tick())
    assert head(project) == before
    github.review(github.person("carol"), 1, "APPROVED")
    until_done(there, epic)
    is_merged_once(there, project, github, epic)


def test_somebody_pushed_before_it_was_opened(there: SwarmUnderTest, github: FakeGitHub):
    """Their branch has the same name. Nothing is pushed over it, and you're asked."""
    epic = there.epic(ONE)
    github.make_branch(github.person("bob"), f"swarm/epic-{epic}", github.at("somebodys") or "")
    theirs = github.push("bob", f"swarm/epic-{epic}", {"bobs.txt": "bob\n"}, "Something of Bob's")
    there.until(lambda: there.state(epic) == "blocked" and not there.tick())
    assert github.at(f"swarm/epic-{epic}") == theirs and failures(there) == [] and github.requests == {}
    assert any("bob" in text for _, text in there.said(f"#{epic}"))


def test_an_epic_with_files_in_git_lfs(
    on_github: Callable[..., AbstractContextManager[SwarmUnderTest]], project: Project, github: FakeGitHub
):
    project.git("lfs", "install", "--local", "--skip-repo")
    project.save({".gitattributes": "*.png filter=lfs diff=lfs merge=lfs -text\n", "one.png": "a picture\n"}, "One")
    with on_github() as there:
        epic = there.epic(f"cat one.png > two.png; echo more >> two.png\n{HAND_IN}")
        until_done(there, epic)
    assert project.git("show", "main:two.png").startswith("version https://git-lfs")
    oid = hashlib.sha256(b"a picture\nmore\n").hexdigest()
    assert file_of(project.path / ".git", oid).read_text() == "a picture\nmore\n"
