"""Two projects of one swarm in real containers, from adding each to an epic in its main."""

from collections.abc import Generator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, override

import pytest

from swarm_cafe.home import Home
from swarm_cafe.projects.adding import Asked
from swarm_cafe.runner.containers import Image, Mount
from swarm_cafe.runner.docker import Docker, DockerContainer
from tests.docker.conftest import own_namespace
from tests.docker.image import TOOLS, USER, Sharing
from tests.repo.conftest import Project
from tests.support.projects import Together
from tests.support.swarms import CHECK, HAND_IN, VERIFY, gives

pytestmark = [pytest.mark.docker, pytest.mark.long]

MOST = 300  # seconds, since images are built and the machine is busy


class _Real(Sharing):
    """All its containers see the scripted agents, as the image has the real ones."""

    def __init__(self, namespace: str, project: str | None, agents: Path):
        super().__init__(namespace, project, USER)
        self._agents = agents

    @override
    def begin(self, name: str, folder: Path, mounts: tuple[Mount, ...], image: Image) -> DockerContainer:
        return super().begin(name, folder, (*mounts, Mount(self._agents, writable=True)), image)


@dataclass
class _Together(Together):
    namespace: str = field(kw_only=True)

    @property
    @override
    def home(self) -> Home:
        return Home(self.root / "home", self.namespace)

    @override
    def machine(self, project: str | None) -> Any:
        return _Real(self.namespace, project, self.agents)

    @property
    def agents(self) -> Path:
        """What all containers see."""
        return self._scripted

    def adds(self, name: str, *repositories: Project) -> None:
        """You do, while the swarm runs. The agent that imports it finds out how it's tested."""
        self.projects.update({one.path.name: one for one in repositories})
        folders = [one.path.name for one in repositories]
        given = {
            **{
                gate: "\n".join(["set -e", *(f"(cd {folder} && sh {gate}.sh)" for folder in folders)])
                for gate in ("check", "verify")
            },
            "requirements": f"Only {name} knows this. Found in README.md",
            "needs": {folder: [] for folder in folders},
            # a folder of its own for its agents, since tickets of both have the same numbers
            "tools": {"base": TOOLS.base, "setup": list(TOOLS.setup), "caches": {"SCRIPTED": "scripted"}},
        }
        self.script(name, f'{gives("import.json", given)}\nswarm try "$HOME/import.json"')
        self.yours().add([Asked(one.address, "main") for one in repositories], name)


@pytest.fixture
def there(tmp_path: Path) -> Generator[_Together]:
    with own_namespace() as (_, namespace):
        swarm = _Together(tmp_path, namespace=namespace)
        swarm.sign_in()
        swarm.open()
        try:
            yield swarm
        finally:
            swarm.close()
            everything = Docker(namespace, None, USER)
            left = everything.clean()
            everything.remove_images()
        assert left == []
        assert not [line for line in swarm.says if "bug" in line], swarm.says


def repository(root: Path, name: str) -> Project:
    made = Project(root / name)
    made.save({"check.sh": CHECK, "verify.sh": VERIFY}, "a check")
    return made


@pytest.mark.rule("R1.2-1", "R4.3-1", "R8.1-1", "R9.3-1", "R9.3-5")
def test_two_projects_are_added_and_each_gets_an_epic(there: _Together, tmp_path: Path):
    """One of them has two repositories. Nothing of one is in the other, or of the swarm in any repository."""
    assert there.states() == {}
    hello = there.asks("Hello")
    there.until(lambda: ("assistant", "Fine") in there.thread(hello), MOST)
    shop, api, web = (repository(tmp_path, name) for name in ("shop", "api", "web"))
    before = {one.path.name: one.git("rev-parse", "main") for one in (shop, api, web)}
    there.adds("velvet", shop)
    there.adds("pair", api, web)
    there.until(lambda: there.is_open("velvet") and there.is_open("pair"), MOST)
    assert there.states() == {"velvet": "ready", "pair": "ready"}
    assert {name: there.projects[name].git("rev-parse", "main") for name in before} == before

    def meets(other: str, me: str) -> str:
        """Both have to be there at the same time."""
        return f"touch {there.agents}/{me}; while [ ! -e {there.agents}/{other} ]; do sleep 0.1; done"

    velvet, pair = there["velvet"], there["pair"]
    one = velvet.epic(f"{meets('pair', 'velvet')}\nls -R /home . | grep web\necho velvet > one\n{HAND_IN}")
    two = pair.epic(
        f"{meets('velvet', 'pair')}\nls -R /home . | grep shop\necho pair > api/one\n{HAND_IN}",
        f"echo pair > web/one\n{HAND_IN}",
        chained=True,
        repositories=["api", "web"],
        text="It changes both",
    )
    there.until(lambda: velvet.state(one) == pair.state(two) == "done" and not there.tick(), MOST)

    assert shop.git("show", "main:one") == "velvet"
    assert api.git("show", "main:one") == web.git("show", "main:one") == "pair"
    for project in (shop, api, web):
        assert project.git("rev-list", "--count", f"{before[project.path.name]}..main") == "1"
        said = project.git("log", "--format=%B%an%ae%cn%ce", "main").lower()
        assert "swarm" not in said and not any("swarm" in name for name in project.git("ls-files").splitlines())
    for swarm, others in ((velvet, "Only pair knows"), (pair, "Only velvet knows")):
        for (run,) in swarm.all("SELECT id FROM run WHERE work IS NOT NULL"):
            assert others not in "".join(swarm.told_in(run)), run
    (task,), (first, *_) = velvet.tasks(one), pair.tasks(two)
    assert "web" not in velvet.heard(task).partition("grep web")[2]
    assert "shop" not in pair.heard(first).partition("grep shop")[2]
    assert velvet.all("SELECT text FROM result WHERE kind = 'failure'") == []
    assert pair.all("SELECT text FROM result WHERE kind = 'failure'") == []
