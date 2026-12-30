"""Whether repositories can become a project, tried with real remotes on this machine and a fake GitHub."""

import json
import os
import shutil
import socket
import tempfile
import time
from collections.abc import Generator
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

import pytest

from swarm_cafe.connectors.github_token import name_for
from swarm_cafe.connectors.merge_requests import Needs
from swarm_cafe.home import Home
from swarm_cafe.projects.adding import Asked, CanBeAdded, CanNot, Known, Network, try_out
from swarm_cafe.repo.git import Git
from swarm_cafe.settings import Repository
from tests.repo.conftest import Project
from tests.support.fake_github import FakeGitHub
from tests.support.git_daemon import daemon, serve
from tests.support.git_over_http import git_over_http
from tests.support.ssh import Ssh

SHOP = "https://github.com/acme/shop"
LINK = "https://github.com/apps/swarm-cafe-1a2b/installations/new"
POINTER = "version https://git-lfs.github.com/spec/v1\noid sha256:{}\nsize 5\n".format("ab" * 32)


@dataclass
class There:
    folder: Path
    github: str = "http://127.0.0.1:9"  # nobody is there
    limit: float = 30
    known: list[Known] = field(default_factory=list[Known])

    def __post_init__(self) -> None:
        self.home = Home(self.folder / "home", "default")
        self.home.create()

    def project(self, name: str) -> Project:
        return Project(self.folder / name)

    def add(self, *asked: str | tuple[str, str]) -> CanBeAdded | CanNot:
        """Addresses, or each with its branch. Whatever comes out, nothing is left here."""
        network = Network(self.home, lambda: datetime.now(UTC), self.github, run=lambda _: "a-token", limit=self.limit)
        given = [Asked(one, None) if isinstance(one, str) else Asked(*one) for one in asked]
        before = self._files()
        answer = try_out(given, self.known, network, self.limit)
        assert self._files() == before and list(Path(tempfile.gettempdir()).iterdir()) == []
        return answer

    def refused(self, *asked: str | tuple[str, str]) -> str:
        answer = self.add(*asked)
        assert isinstance(answer, CanNot), answer
        assert "\n" not in str(answer)
        return str(answer)

    def _files(self) -> dict[Path, bytes]:
        return {path: path.read_bytes() for path in self.home.folder.rglob("*") if path.is_file()}


@pytest.fixture
def there(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> There:
    (tmp_path / "temporary").mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path / "temporary"))
    return There(tmp_path)


@pytest.fixture
def project(there: There) -> Project:
    return there.project("project")


@pytest.fixture
def ssh(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Ssh:
    ssh = Ssh(tmp_path)
    monkeypatch.setenv("PATH", f"{ssh.programs}{os.pathsep}{os.environ['PATH']}")
    return ssh


@pytest.fixture
def github(there: There, project: Project) -> Generator[FakeGitHub]:
    """With a repository that your own account may write to."""
    with FakeGitHub(Git(project.path / ".git")) as fake:
        there.github = fake.url
        there.home.save_sign_in("github", '{"way": "account"}')
        yield fake


def as_app(there: There, fake: FakeGitHub) -> None:
    made = fake.make_app()
    secret = {"way": "app"} | {name: made[name] for name in ("id", "slug", "client_id", "pem")}
    there.home.save_sign_in(name_for("acme"), json.dumps(secret))


# ---- what can be added ----------------------------------------------------------------------------------------------


@pytest.mark.rule("R9.3-5")
def test_repositories_on_their_remotes(there: There):
    """Without a branch, it's the one that the remote has as its default."""
    shop, library = there.project("Web Shop"), there.project("library")
    library.git("branch", "stable")
    shop.git("checkout", "--quiet", "-b", "develop")
    before = [one.git("for-each-ref") for one in (shop, library)]
    assert there.add(shop.address, (library.address, "stable")) == CanBeAdded(
        (
            Repository("web-shop", shop.address, "develop", "rebase"),
            Repository("library", library.address, "stable", "rebase"),
        ),
        (None, None),
    )
    assert [one.git("for-each-ref") for one in (shop, library)] == before  # pushing was only tried


def test_one_on_github(there: There, github: FakeGitHub):
    """It's reached with the sign-in, also when the address is one for SSH, and what main requires is told."""
    github.required_approvals = 2
    answer = there.add("git@github.com:acme/shop.git")
    assert isinstance(answer, CanBeAdded)
    assert answer.repositories == (Repository("shop", "git@github.com:acme/shop.git", "main", "rebase"),)
    (needs,) = answer.required
    assert needs is not None and needs.approvals == 2
    assert github.at("main") and b"swarm" not in github.git.run("branch")


@pytest.mark.parametrize(
    ("approvals", "checks", "up_to_date", "known", "said"),
    [
        (0, (), False, True, "Before a merge, main of {} requires neither approvals nor checks."),
        (1, ("lint",), False, True, "Before a merge, main of {} requires 1 approval and the check lint."),
        (0, (), True, True, "Before a merge, main of {} requires that it's up to date with the branch."),
        (0, (), False, False, "This sign-in can't see all that main of {} requires before a merge."),
        (2, (), False, False, "can't see all that main of {} requires before a merge. It sees: 2 approvals."),
    ],
)
def test_what_is_required_in_words(approvals: int, checks: tuple[str, ...], up_to_date: bool, known: bool, said: str):
    needs = Needs(approvals, checks, up_to_date, False, frozenset({"rebase"}), known)
    shop, other = (Repository(name, f"git@example.com:{name}.git", "main", "rebase") for name in ("shop", "other"))
    assert CanBeAdded((shop, other), (needs, None)).requirements().endswith(said.format(shop.address))


def test_two_repositories_with_the_same_name(there: There):
    """And `gates` is what an epic's folder has beside them."""
    (there.folder / "other").mkdir()
    one, other, gates = there.project("shop"), there.project("other/shop"), there.project("gates")
    answer = there.add(one.address.removesuffix("/.git"), other.address.removesuffix("/.git"), gates.address)
    assert isinstance(answer, CanBeAdded)
    assert [repository.name for repository in answer.repositories] == ["shop", "shop-2", "gates-2"]


# ---- what is refused ------------------------------------------------------------------------------------------------


@pytest.mark.rule("R9.3-5")
@pytest.mark.parametrize("address", ["/srv/shop", "./shop", "../shop.git", "~/shop", "shop"])
def test_a_folder(there: There, address: str):
    assert f"{address}: a local folder can't be a project. Push it to a remote" in there.refused(address)


@pytest.mark.parametrize("address", ["file:///srv/shop", "FILE:///srv/shop"])
def test_a_file_address(there: There, address: str):
    assert "a local folder can't be a project. Push it to a remote" in there.refused(address)


@pytest.mark.parametrize(
    "address",
    ["https://me:s3cret@example.com/shop", "https://s3cret@example.com/shop", "ssh://me:s3cret@example.com/x"],
)
def test_a_password(there: There, address: str):
    """It's never repeated."""
    said = there.refused(address)
    assert "leave the password out" in said and "s3cret" not in said and "example.com" in said


def test_the_same_repositories_twice(there: There):
    """The order doesn't matter, and neither does how an address is written."""
    others = [(SHOP, "main"), ("ssh://git@example.com/library.git", "stable")]
    there.known = [Known("shop", False, frozenset(others))]
    again = [("ssh://git@example.com/library", "stable"), ("git@github.com:Acme/Shop.git", "main")]
    assert "it's there already as shop" in there.refused(*again)


def test_the_same_one_with_the_branch_that_it_has_by_itself(there: There, project: Project):
    there.known = [Known("shop", False, frozenset({(project.address, "main")}))]
    assert "it's there already as shop" in there.refused(project.address)


def test_an_archived_one(there: There):
    there.known = [Known("shop", True, frozenset({(SHOP, "main")}))]
    assert "shop is archived, unarchive it" in there.refused((SHOP, "main"))


def test_one_repository_in_two_projects_is_fine(there: There, project: Project):
    """Such as a shared library, or the same one with another branch."""
    library = there.project("library")
    library.git("branch", "stable")
    there.known = [Known("shop", False, frozenset({(project.address, "main"), (library.address, "main")}))]
    for asked in ([library.address], [(library.address, "stable"), (project.address, "main")]):
        assert isinstance(there.add(*asked), CanBeAdded)


def test_one_repository_twice_in_a_project(there: There, project: Project):
    assert "the branch main of it was given twice" in there.refused(project.address, (project.address, "main"))


def test_not_reachable(there: There, project: Project, ssh: Ssh):
    """What Git said, in one line."""
    nowhere = "git://127.0.0.1:9/shop.git"
    assert f"{nowhere}: 127.0.0.1 can't be reached: " in there.refused(nowhere)
    assert "Connection refused" in there.refused(nowhere)
    assert "no such repository" in there.refused(daemon().address(there.folder / "nothing"))
    ssh.refuses("git@example.com: Permission denied (publickey).")
    said = there.refused("git@example.com:shop.git")
    assert "example.com doesn't let this machine in: git@example.com: Permission denied (publickey)" in said
    assert "`git ls-remote git@example.com:shop.git` has to work in a terminal of this machine" in said


def test_no_such_branch(there: There, project: Project):
    assert "there is no branch develop. Give one that is there" in there.refused((project.address, "develop"))


def test_no_commit_yet(there: There):
    empty = there.folder / "empty.git"
    Git(empty).run("init", "--quiet", "--bare", "--initial-branch=main")
    address = serve(empty)
    for asked in (address, (address, "main")):
        assert "it has no commit yet. Push one first" in there.refused(asked)


def test_files_in_lfs_are_no_reason(there: There, project: Project, monkeypatch: pytest.MonkeyPatch):
    """Whether they can be had is known once the project is fetched, and this check fetches nothing of it."""
    program = shutil.which
    monkeypatch.setattr("shutil.which", lambda name: None if name == "git-lfs" else program(name))
    project.save({".gitattributes": "*.png filter=lfs\n", "one.png": POINTER}, "Pictures")
    before = len(daemon().asked)
    assert isinstance(there.add(project.address), CanBeAdded)
    assert len(daemon().asked) == before + 2  # its branches, and whether it can be pushed to


def test_nothing_outlives_the_limit(there: There, project: Project, monkeypatch: pytest.MonkeyPatch):
    """All commands of a check have it together, so none begins after the answer."""
    begun, git, programs = there.folder / "begun", shutil.which("git"), there.folder / "programs"
    programs.mkdir()
    slow = f'case "$*" in *mktree*|*commit-tree*|*push*) echo "$$" >> {begun}; sleep 0.8;; esac'
    (programs / "git").write_text(f'#!/bin/sh\n{slow}\nexec {git} "$@"\n')
    (programs / "git").chmod(0o755)
    monkeypatch.setenv("PATH", f"{programs}{os.pathsep}{os.environ['PATH']}")
    there.limit = 1.5
    assert "it didn't answer within 1.5 seconds" in there.refused(project.address)
    before = begun.read_text()
    time.sleep(1.5)
    assert begun.read_text() == before and len(before.split()) == 2


def test_may_read_but_not_push(there: There, project: Project):
    said = there.refused(serve(project.path / ".git", pushing=False))
    assert "you can read it, but not push" in said and "service not enabled" in said


def test_may_read_but_not_push_on_github(there: There, github: FakeGitHub):
    github.person(github.me, "read")
    assert "your account on GitHub may not write to acme/shop" in there.refused(SHOP)


def test_the_way_to_merge_is_not_allowed(there: There, github: FakeGitHub):
    github.methods = {"merge"}
    said = there.refused(SHOP)
    assert "GitHub allows neither rebase nor squash merging for main" in said
    assert 'Turn on "Allow rebase merging" at https://github.com/acme/shop/settings' in said


@pytest.mark.rule("R9.1-9")
def test_no_sign_in_for_this_owner(there: There, github: FakeGitHub):
    (there.home.folder / "sign-ins.json").unlink()
    assert "Sign in under Settings, Accounts" in there.refused(SHOP)
    as_app(there, github)
    said = there.refused("https://github.com/globex/library")
    assert "there is no sign-in for what globex has on GitHub" in said
    assert "Sign in under Settings, Accounts" in said


def test_the_app_is_not_installed(there: There, github: FakeGitHub):
    (there.home.folder / "sign-ins.json").unlink()
    as_app(there, github)
    said = there.add(SHOP)
    assert isinstance(said, CanNot) and said.how == LINK
    assert "isn't installed for acme/shop" in str(said) and str(said).count(LINK) == 1


def test_one_refused_repository_refuses_all(there: There, project: Project):
    said = there.add(project.address, (there.project("library").address, "develop"))
    assert isinstance(said, CanNot) and said.address.endswith("library/.git") and "develop" in said.why


def test_it_never_asks_for_input(there: There, project: Project, ssh: Ssh, monkeypatch: pytest.MonkeyPatch):
    """Neither Git nor SSH does, and nobody waits for a server that doesn't answer."""
    asks = there.folder / "asks"
    asks.write_text(f"#!/bin/sh\ntouch {there.folder / 'asked'}\n")
    asks.chmod(0o755)
    for name in ("GIT_ASKPASS", "SSH_ASKPASS"):
        monkeypatch.setenv(name, str(asks))
    with git_over_http(there.folder, "a-token") as server:
        said = there.refused(f"{server.url}/project/.git")
    assert (
        "wants a password, which can't be asked for. Give the address for SSH" in said
        and not (there.folder / "asked").exists()
    )

    there.add(f"git@example.com:{project.path / '.git'}")
    assert ssh.asked and all("BatchMode=yes" in words for words in ssh.asked)

    there.limit = 1
    with socket.create_server(("127.0.0.1", 0)) as silent:
        address = f"git://127.0.0.1:{silent.getsockname()[1]}/shop.git"
        begun = datetime.now(UTC)
        said = there.refused(address)
    assert "within 1 second" in said and (datetime.now(UTC) - begun).total_seconds() < 5
