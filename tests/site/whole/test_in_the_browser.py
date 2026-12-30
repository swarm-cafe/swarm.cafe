"""The website in the pinned browser, on a real swarm with scripted agents. What each test does there is in the file of
web/whole/ that it names."""

from pathlib import Path

import pytest
import yaml

from tests.repo.conftest import Project
from tests.site.whole.conftest import WithBrowser, hold
from tests.support.swarms import CHECK, VERIFY, team

pytestmark = pytest.mark.slow


def test_pages(shop: WithBrowser):
    shop.browse("pages")


@pytest.mark.rule("R10.1-2")
def test_epic(swarm: WithBrowser, project: Project):
    swarm.configure(project, approval="owner")
    swarm.script("coder", 3, f"{hold('build')}\necho 'It was held'\nas usual")
    swarm.start()
    swarm.browse("epic")


def test_answers(shop: WithBrowser):
    shop.browse("answers")


def test_restart(shop: WithBrowser):
    shop.script("coder", 3, f"{hold('build')}\nas usual")
    shop.browse("restart")


def test_tabs(shop: WithBrowser):
    shop.browse("tabs")


@pytest.mark.rule("R10.8-2")
def test_hostile(shop: WithBrowser):
    def rename(to: str) -> None:
        file = shop.home.project("shop").settings / "project.yaml"
        there = yaml.safe_load(file.read_text())
        there["employees"][0]["name"] = to
        file.write_text(yaml.safe_dump(there))

    shop.does["rename"] = rename
    hostile = '<img src="http://bad.example/p.png" onerror="window.hit=1"><script>window.hit=1</script>'
    shop.script("coder", 3, f"echo '{hostile}'\nas usual")
    shop.browse("hostile")


@pytest.mark.rule("R10.3-1", "R10.4-1", "R10.4-2", "R10.4-4")
def test_writing(swarm: WithBrowser, project: Project, tmp_path: Path):
    swarm.configure(project)
    bea = {"name": "Bea", "role": "coder", "provider": "scripted", "model": "one"}
    swarm.configure(Project(tmp_path / "bakery"), name="bakery", employees=[bea, *team()])
    swarm.start()
    swarm.browse("writing")


def test_empty(empty: WithBrowser, project: Project):
    project.save({"check.sh": CHECK, "verify.sh": VERIFY}, "a check")
    empty.browse("empty", PROJECT=project.address)
