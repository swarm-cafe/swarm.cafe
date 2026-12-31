"""The swarm is killed after everything that it saves while it does what you asked it to do with a project."""

from collections.abc import Callable, Generator
from pathlib import Path

import pytest

from swarm_cafe.projects.adding import Asked
from swarm_cafe.projects.commands import orders
from tests.repo.conftest import Project
from tests.support.killed import the_same_after_each_kill
from tests.support.projects import Together, together

pytestmark = pytest.mark.crash


@pytest.fixture
def there(tmp_path: Path) -> Generator[Together]:
    with together(tmp_path, "shop", "api") as there:
        yield there


def imported(there: Together, name: str) -> Project:
    found = Project(there.root / name)
    found.save({"check.sh": "true\n", "verify.sh": "true\n"}, "a check")
    return found


def has_come(name: str, state: str | None, repositories: int = 1) -> Callable[[Together], object]:
    """To this, and nothing that you asked for waits. `state`: None when it's gone."""

    def over(there: Together) -> bool:
        if orders(there.home) or list(there.home.imports.glob("*")) or there.states().get(name) != state:
            return False
        if state is None:
            return not there.home.project(name).folder.exists()
        return there.is_open(name) == (state == "ready") and len(there.shown(name).repositories) == repositories

    return over


def everywhere(point: str) -> bool:
    return True


@pytest.mark.long
@pytest.mark.slow
@pytest.mark.rule("R9.3-1")
def test_a_project_is_added(there: Together):
    there.yours().add([Asked(imported(there, "web").address, None)], None)
    the_same_after_each_kill(there, everywhere, has_come("web", "ready"), "web is importing", "file done.json")


@pytest.mark.long
@pytest.mark.slow
@pytest.mark.rule("R9.3-5")
def test_a_repository_comes_into_a_project(there: Together):
    there.yours().add_repository("shop", [Asked(imported(there, "web").address, None)])
    the_same_after_each_kill(
        there, everywhere, has_come("shop", "ready", 2), "file repositories.yaml", "file done.json"
    )


def test_a_project_is_archived_continued_and_deleted(there: Together):
    there.yours().archive("shop")
    the_same_after_each_kill(there, everywhere, has_come("shop", "archived"), "shop is archived")
    there.yours().unarchive("shop")
    the_same_after_each_kill(there, everywhere, has_come("shop", "ready"), "shop is ready")
    there.yours().archive("shop")
    there.until(lambda: has_come("shop", "archived")(there))
    there.yours().delete("shop", "shop")
    the_same_after_each_kill(there, everywhere, has_come("shop", None), "shop is deleting", "shop is forgotten")
