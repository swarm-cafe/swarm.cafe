"""The settings on the website: what they show, and each change, which is saved at once in a commit of its own."""

import json
import subprocess
import time
from collections.abc import Generator, Mapping
from pathlib import Path
from typing import Any

import pytest
import yaml

from swarm_cafe.projects import changing
from swarm_cafe.projects.changing import FileName, ScriptName, path_of
from swarm_cafe.projects.commands import orders
from swarm_cafe.repo.settings_repository import BY_HAND
from swarm_cafe.website.data import (
    ArchivedShown,
    BackupShown,
    ChannelsShown,
    ChecksShown,
    GeneralShown,
    LimitsShown,
    ModelsShown,
    RepositoriesShown,
    RepositorySet,
    ScriptShown,
    SettingsPage,
    TeamShown,
)
from swarm_cafe.website.pages import page
from swarm_cafe.website.pages.shell import only, shell
from tests.projects.test_importing import BOTH, tries
from tests.projects.test_importing import project as a_project
from tests.repo.conftest import Project
from tests.site.conftest import Answer, Site, asks, looking, website
from tests.support.git_daemon import serve
from tests.support.projects import Together, running
from tests.support.swarms import own_gates

LATER = "The file was changed meanwhile. This is how it is now"


@pytest.fixture
def two(tmp_path: Path) -> Generator[Together]:
    """`shop` has its own gates, and `blog` came with an import, so it has none."""
    there = Together(tmp_path)
    there.add("shop")
    with running(there):
        blog = Project(tmp_path / "blog")
        blog.save({"check.sh": "true\n", "verify.sh": "true\n"}, "a check")
        there.imports(blog, name="blog")
        there.until(lambda: there.is_open("blog"))
        yield there


@pytest.fixture
def their_site(two: Together, files: Path) -> Generator[Site]:
    with website(two.home, two.outer.asks, two.changes, files, two.clock, two.outer.in_use) as site:
        yield site


def shown(there: Together, name: str, project: str | None = "shop") -> SettingsPage:
    with looking(there) as read:
        found = page(read, f"/settings/{name}" if project is None else f"/settings/p/{project}/{name}")
    assert isinstance(found, SettingsPage), found
    return found


def says[T](kind: type[T], one: SettingsPage) -> T:
    assert isinstance(one.shown, kind), one
    return one.shown


def seen(there: Together, file: FileName | ScriptName, project: str | None = "shop") -> str:
    return changing.seen(changing.content(path_of(there.home, project, file)))


def sets(
    there: Together, site: Site, path: list[str | int], value: object, *, project: str | None = "shop",
    file: FileName = "project", was: str | None = None,
) -> Answer:  # fmt: skip
    was = was or seen(there, file, project)
    return asks(there, site, "set", {"file": file, "project": project, "path": path, "value": value, "seen": was})


def file_of(there: Together, project: str = "shop") -> Path:
    return path_of(there.home, project, "project")


def refused(answer: Answer) -> tuple[int, str, str]:
    return answer.status, answer.json.get("field") or "", answer.json["error"]


def commits(there: Together) -> list[str]:
    git = ["git", "log", "--format=%s"]
    return subprocess.run(git, cwd=there.home.settings, check=True, capture_output=True, text=True).stdout.splitlines()


# ---- what the pages show --------------------------------------------------------------------------------------------


def test_the_settings_of_the_swarm(there: Together):
    limits = shown(there, "limits", None)
    assert (limits.title, limits.fixed) == ("Limits", None) and limits.file is not None
    assert limits.file.path == str(there.home.shared) and (limits.file.wrong, limits.file.later) == ((), ())
    its = says(LimitsShown, limits)
    assert (its.coder_minutes, its.check, its.port) == (60, 1, 4747)  # none of which the file says
    models = says(ModelsShown, shown(there, "models", None))
    assert models.importer.provider == "claude" and [one.name for one in models.offered] == ["scripted", "other"]
    assert says(BackupShown, shown(there, "backup", None)).address is None
    assert says(ArchivedShown, shown(there, "archived", None)).projects == ()


def test_the_settings_of_a_project(there: Together):
    general = says(GeneralShown, shown(there, "general"))
    assert (general.approval, general.protected, general.has_adopted) == ("none", ("docs/design/**",), True)
    team = says(TeamShown, shown(there, "team"))
    assert (team.employees[0].name, team.employees[0].model, team.employees[0].difficulty) == ("Ada", "one high", None)
    assert {one.role for one in team.employees} <= {one.role for one in team.roles}
    channels = says(ChannelsShown, shown(there, "channels"))
    assert channels.employees == tuple(one.name for one in team.employees)
    (its,) = says(RepositoriesShown, shown(there, "repositories")).repositories
    assert (its.name, its.needs, its.adopted, its.adopting) == ("shop", None, True, None)


@pytest.mark.parametrize("address", ["/settings/nothing", "/settings/general", "/settings/p/shop/limits",
                                     "/settings/p/velvet/general", "/settings/p/../general",
                                     "/settings/p/%2e%2e/general"])  # fmt: skip
def test_there_is_no_such_page(there: Together, address: str):
    with looking(there) as read:
        assert not isinstance(page(read, address), SettingsPage)


# ---- a change -------------------------------------------------------------------------------------------------------


@pytest.mark.rule("R9.4-2")
def test_each_change_is_a_commit_of_its_own(there: Together, its_site: Site):
    file, before = file_of(there), len(commits(there))
    file.write_text(f"# Mine\n{file.read_text()}")
    assert sets(there, its_site, ["approval"], "owner").status == 200
    answer = sets(there, its_site, ["employees", 0, "personality"], 'Says "ü: #"')
    assert (answer.status, answer.json) == (200, {"seen": seen(there, "project")})
    assert sets(there, its_site, ["limits", "coders"], 5, project=None, file="shared").status == 200
    new = commits(there)[: len(commits(there)) - before]
    assert new[:3] == [
        "shared.yaml: limits.coders was changed on the website",
        "shop/project.yaml: employees[0].personality was changed on the website",
        "shop/project.yaml: approval was changed on the website",
    ]
    assert new[3:] == [BY_HAND]  # what you had changed yourself isn't mixed into one of them
    assert file.read_text().startswith("# Mine\n") and yaml.safe_load(file.read_text())["approval"] == "owner"
    assert says(TeamShown, shown(there, "team")).employees[0].personality == 'Says "ü: #"'
    assert says(LimitsShown, shown(there, "limits", None)).coders == 5


def test_an_open_page_gets_it_within_a_second(there: Together, its_site: Site):
    with its_site.live("/settings/p/shop/general") as live:
        live.until(1)
        assert sets(there, its_site, ["branch_prefix"], "ai/").status == 200
        assert live.until(2, 1)["page"]["shown"]["branch_prefix"] == "ai/"
        text = "Look at the drawer\n"
        assert asks(there, its_site, "script", _script(there, "requirements", text)).status == 200
    with its_site.live("/settings/p/shop/checks") as live:
        assert live.until(1)["page"]["shown"]["requirements"]["text"] == text


def test_a_file_that_somebody_changed_meanwhile_is_not_overwritten(there: Together, its_site: Site):
    file = file_of(there)
    with its_site.live("/settings/p/shop/general") as live:
        was = live.until(1)["page"]["file"]["seen"]
        by_hand = file.read_text().replace("docs/design/**", "docs/rules/**")
        file.write_text(by_hand)
        assert refused(sets(there, its_site, ["approval"], "owner", was=was)) == (409, "", LATER)
        assert file.read_text() == by_hand
        now = live.until(2, 1)["page"]
        assert now["shown"]["protected"] == ["docs/rules/**"]
        assert sets(there, its_site, ["approval"], "owner", was=now["file"]["seen"]).status == 200
    assert "docs/rules/**" in file.read_text() and "approval: owner" in file.read_text()


@pytest.mark.parametrize(("data", "why"), [(b"approval: [", "isn't valid YAML"), (b"a: \xff", "isn't text in UTF-8"),
                                           (b"- a list\n", "")])  # fmt: skip
def test_a_file_that_cannot_be_read(there: Together, its_site: Site, data: bytes, why: str):
    file = file_of(there)
    file.write_bytes(data)
    for name in ("general", "team", "channels", "repositories"):
        now = shown(there, name)
        assert now.shown is None and now.file is not None and now.file.path == str(file)
        (wrong,) = now.file.wrong
        assert wrong.at == "" and why in wrong.why and wrong.why
    answer = sets(there, its_site, ["approval"], "owner")
    assert answer.status in (400, 409) and answer.json["error"]
    assert file.read_bytes() == data
    assert shown(there, "checks").shown is not None  # which is another file


def test_what_is_wrong_in_the_file_is_said_at_its_place(there: Together, its_site: Site):
    file = file_of(there)
    text = file.read_text() + "approval: boss\nbranch_prefix: [1]\n"
    file.write_text(text)
    now = shown(there, "general")
    assert now.file is not None and {one.at for one in now.file.wrong} == {"approval", "branch_prefix"}
    assert says(GeneralShown, now).branch_prefix is None
    assert sets(there, its_site, ["approval"], "owner").status == 200  # one after the other
    now = shown(there, "general")
    assert now.file is not None and [one.at for one in now.file.wrong] == ["branch_prefix"]


@pytest.mark.parametrize(
    ("path", "value", "field", "why"),
    [
        (["approval"], "boss", "approval", "there is no 'boss'"),
        (["employees", 0, "model"], "two high", "employees[0].model", "two"),
        (["employees", 0, "name"], "Pam", "employees", ""),
        (["branch_prefix"], "..", "branch_prefix", ""),
        (["channels", "dev"], ["Nobody"], "channels.dev", "Nobody"),
        (["colour"], "red", "colour", "there is no such setting"),
        (["employees", 2**70], None, "path", "this can't be there"),
        (["approval"], {"a": {"b": {"c": {"d": {"e": {"f": {"g": 1}}}}}}}, "value", "this can't be there"),
        (["author"], {"name": "\ud800"}, "value", "this can't be there"),
    ],
)
def test_a_wrong_value_is_said_at_its_field(
    there: Together, its_site: Site, path: list[str | int], value: object, field: str, why: str
):
    text, before = file_of(there).read_text(), commits(there)
    status, its, error = refused(sets(there, its_site, path, value))
    assert status == 400 and its.startswith(field) and why in error, (its, error)
    assert file_of(there).read_text() == text and commits(there) == before


def test_what_is_asked_wrongly(there: Together, its_site: Site):
    assert refused(sets(there, its_site, ["approval"], "owner", project=None))[:2] == (400, "project")
    assert refused(sets(there, its_site, ["port"], 1, file="shared"))[:2] == (400, "project")
    assert refused(sets(there, its_site, ["backup"], "x", project=None, file="shared"))[:2] == (400, "path")
    for project in ("velvet", "..", "../default", "agents"):
        assert sets(there, its_site, ["approval"], "owner", project=project, was="0").status == 409


def test_a_change_that_cannot_be_committed_is_not_saved(there: Together, its_site: Site):
    text = file_of(there).read_text()
    (there.home.settings / ".git" / "index.lock").touch()
    status, _, error = refused(sets(there, its_site, ["approval"], "owner"))
    assert status == 409 and "couldn't be committed, so it isn't saved" in error
    assert file_of(there).read_text() == text


def test_it_applies_from_the_next_start(there: Together, its_site: Site):
    def later() -> tuple[str, ...]:
        now = shown(there, "general").file
        assert now is not None
        return now.later

    assert later() == ()
    sets(there, its_site, ["approval"], "owner")
    sets(there, its_site, ["limits", "coders"], 5, project=None, file="shared")
    limits = shown(there, "limits", None).file
    assert later() == ("approval",) and limits is not None and limits.later == ("limits.coders",)
    sets(there, its_site, ["approval"], "none")
    assert later() == ()
    sets(there, its_site, ["approval"], "owner")
    there.restart()
    assert later() == () and says(GeneralShown, shown(there, "general")).approval == "owner"


def test_no_password_gets_to_the_page_or_into_a_file(there: Together, its_site: Site):
    token = f"ghp_{'a1' * 18}"
    paths: list[list[str | int]] = [["employees", 0, "personality"], ["author", "name"]]
    for path in paths:
        answer = sets(there, its_site, path, f"Uses {token}")
        assert answer.status == 400 and token.encode() not in answer.body
    answer = sets(there, its_site, ["repositories", 0, "address"], "https://me:s3cret@example.com/x")
    assert answer.json["field"] == "repositories[0].address" and b"s3cret" not in answer.body
    file, shared = file_of(there), there.home.shared
    file.write_text(file.read_text().replace("git://", "https://me:s3cret@"))
    shared.write_text(f"{shared.read_text()}backup: https://me:s3cret@example.com/x\n")
    for address in ("/settings/backup", "/settings/p/shop/repositories", "/settings/p/shop/general"):
        with its_site.live(address) as live:
            assert live.until(1)["page"]["page"] == "settings" and "s3cret" not in json.dumps(live.sent)


def test_a_token_as_a_name_is_in_no_commit(there: Together, its_site: Site):
    token = f"ghp_{'a1' * 18}"
    text, before = file_of(there).read_text(), commits(there)
    answer = sets(there, its_site, ["channels", token], [])
    assert refused(answer)[:2] == (400, "channels") and token.encode() not in answer.body
    assert file_of(there).read_text() == text and commits(there) == before
    # one that you've written into the file yourself can be taken out, and the message doesn't name it
    file_of(there).write_text(text.replace("channels:\n", f"channels:\n  {token}: []\n"))
    assert sets(there, its_site, ["channels", token], None).status == 200
    assert token not in file_of(there).read_text()
    assert commits(there)[0] == "shop/project.yaml: channels was changed on the website"


# ---- several repositories -------------------------------------------------------------------------------------------


def test_what_a_repository_needs(there: Together, its_site: Site):
    """Nobody has said it, and it needs none: these are two things."""
    file = file_of(there)
    others = "".join(f"- {{name: {one}, address: 'git@example.com:acme/{one}'}}\n" for one in ("api", "docs"))
    file.write_text(file.read_text().replace("repositories:\n", f"repositories:\n{others}"))

    def needs() -> list[tuple[str, ...] | None]:
        return [one.needs for one in says(RepositoriesShown, shown(there, "repositories")).repositories]

    assert needs() == [None, None, None]
    assert sets(there, its_site, ["repositories", 0, "needs"], []).status == 200
    assert sets(there, its_site, ["repositories", 1, "needs"], ["api"]).status == 200
    assert needs() == [(), ("api",), None]
    assert sets(there, its_site, ["repositories", 0, "needs"], None).status == 200
    assert needs() == [None, ("api",), None]
    status, field, why = refused(sets(there, its_site, ["repositories", 2, "needs"], ["velvet"]))
    assert (status, field) == (400, "repositories[2].needs") and "velvet" in why
    status, field, why = refused(sets(there, its_site, ["repositories", 0, "needs"], ["docs"]))
    assert (status, field) == (400, "repositories[0].needs") and "circle" in why


def test_an_adopted_repository_gets_another_name(there: Together, its_site: Site):
    """Also twice, and its files stay protected, although the running swarm still has the first name."""
    for name in ("store", "market"):
        answer = sets(there, its_site, ["repositories", 0, "name"], name)
        assert answer.status == 200, answer.json
    assert sets(there, its_site, ["protected"], ["docs/**"]).status == 200
    general = shown(there, "general")
    assert general.file is not None and general.file.wrong == ()
    assert says(GeneralShown, general).protected == ("docs/**",)


def test_another_adopted_repository_gets_another_name(tmp_path: Path, files: Path):
    """Its clone has the first name until the next start."""
    there = Together(tmp_path)
    with running(there):
        there.sign_in()
        both = a_project(there, **own_gates()), a_project(there, "api", **own_gates())
        there.imports(*both, script=tries(check="", verify="", needs=BOTH))
        there.until(lambda: there.is_open("shop"))
        with website(there.home, there.outer.asks, there.changes, files, there.clock, there.outer.in_use) as site:
            assert sets(there, site, ["protected"], ["api/docs/**"]).status == 200
            assert sets(there, site, ["repositories", 1, "name"], "server").status == 200
            assert sets(there, site, ["protected"], ["server/docs/**"]).status == 200
            now = shown(there, "repositories")
            assert now.file is not None and now.file.wrong == ()
            its = [(one.name, one.adopted) for one in says(RepositoriesShown, now).repositories]
            assert its == [("shop", True), ("server", True)]
            checks = says(ChecksShown, shown(there, "checks"))
            assert (checks.scripts, checks.adopted) == ((), ("shop", "server"))


def test_adding_a_repository_and_adopting_it(two: Together, their_site: Site):
    (blog,) = says(RepositoriesShown, shown(two, "repositories", "blog")).repositories
    assert (blog.adopted, blog.adopting) == (False, None)
    assert asks(two, their_site, "adopt", {"project": "blog", "repository": "velvet"}).status == 409
    assert asks(two, their_site, "adopt", {"project": "blog", "repository": "blog"}).status == 200
    two.until(lambda: says(RepositoriesShown, shown(two, "repositories", "blog")).repositories[0].adopting)
    (blog,) = says(RepositoriesShown, shown(two, "repositories", "blog")).repositories
    assert blog.adopting is not None and "adopt-blog" not in blog.adopting.title
    epic = blog.adopting.id
    two["blog"].cancel(epic)
    two.until(lambda: two["blog"].state(epic) == "cancelled")
    assert says(RepositoriesShown, shown(two, "repositories", "blog")).repositories[0].adopting is None

    docs = Project(two.root / "docs")
    docs.save({"check.sh": "true\n", "verify.sh": "true\n"}, "a check")
    given: dict[str, Any] = {"project": "blog", "repositories": []}
    assert asks(two, their_site, "add_repository", given).json["field"] == "repositories"
    given["repositories"] = [{"address": "/srv/x", "branch": "main"}]
    assert asks(two, their_site, "add_repository", given).json["field"] == "address"
    given["repositories"] = [{"address": docs.address, "branch": "main"}]
    answer = asks(two, their_site, "add_repository", given)
    assert (answer.status, answer.json) == (200, {"project": "blog"})
    two.until(lambda: says(RepositoriesShown, shown(two, "repositories", "blog")).adds)


def _adopts(there: Together, name: str) -> RepositorySet:
    return next(
        one for one in says(RepositoriesShown, shown(there, "repositories", "blog")).repositories if one.name == name
    )


def test_what_you_have_asked_for_waits_until_the_swarm_has_done_or_refused_it(two: Together, their_site: Site):
    """The file of the order says so, and nobody works it off here before `until`."""
    yours = two.yours()
    assert not _adopts(two, "blog").waits
    yours.adopt("blog", "blog")
    assert _adopts(two, "blog").waits and not says(GeneralShown, shown(two, "general", "blog")).archives
    two.until(lambda: not orders(two.home))
    assert not _adopts(two, "blog").waits and _adopts(two, "blog").adopting is not None

    for does, archives in ((yours.archive, True), (yours.unarchive, False), (yours.archive, True)):
        does("blog")
        assert says(GeneralShown, shown(two, "general", "blog")).archives == archives
        assert not says(GeneralShown, shown(two, "general")).archives


def test_an_order_that_is_refused_later_does_not_wait_any_more(two: Together, their_site: Site):
    """The running swarm knows the repository only by its first name."""
    assert sets(two, their_site, ["repositories", 0, "name"], "site", project="blog").status == 200
    two.yours().adopt("blog", "site")
    assert _adopts(two, "site").waits
    two.until(lambda: not orders(two.home))
    now = _adopts(two, "site")
    assert (now.waits, now.adopting) == (False, None)


def test_a_repository_that_gets_another_name_keeps_the_link_to_its_epic(two: Together, their_site: Site):
    two.yours().adopt("blog", "blog")
    two.until(lambda: _adopts(two, "blog").adopting)
    epic = _adopts(two, "blog").adopting
    assert sets(two, their_site, ["repositories", 0, "name"], "site", project="blog").status == 200
    assert _adopts(two, "site").adopting == epic


# ---- its checks -----------------------------------------------------------------------------------------------------


def _script(there: Together, name: ScriptName, text: str, project: str = "shop", was: str = "") -> Mapping[str, Any]:
    return {"project": project, "name": name, "text": text, "seen": was or seen(there, name, project)}


def test_an_adopted_repository_has_no_scripts_to_edit(there: Together, its_site: Site):
    checks = says(ChecksShown, shown(there, "checks"))
    assert (checks.scripts, checks.adopted, checks.requirements.text) == ((), ("shop",), "")
    status, _, why = refused(asks(there, its_site, "script", _script(there, "check", "true\n")))
    assert status == 409 and "says in its own repository how it's checked" in why
    assert not path_of(there.home, "shop", "check").exists()


def test_the_scripts_of_an_imported_one(two: Together, their_site: Site):
    def of(name: str) -> ScriptShown:
        return next(one for one in says(ChecksShown, shown(two, "checks", "blog")).scripts if one.name == name)

    assert [one.name for one in says(ChecksShown, shown(two, "checks", "blog")).scripts] == ["check", "verify"]
    file, was = path_of(two.home, "blog", "check"), of("check")
    assert was.text == file.read_text() and not was.later
    new = f"{was.text}echo 'ü'"
    assert asks(two, their_site, "script", _script(two, "check", new, "blog", was.seen)).status == 200
    assert file.read_text() == f"{new}\n"
    assert commits(two)[0] == "blog/gates/check: check was changed on the website"
    assert of("check").later and not of("verify").later
    assert refused(asks(two, their_site, "script", _script(two, "check", "true", "blog", was.seen)))[2] == LATER
    status, field, why = refused(asks(two, their_site, "script", _script(two, "check", " \n", "blog")))
    assert (status, field) == (400, "check") and "let everything pass" in why
    minutes = sets(two, their_site, ["check", "silence_minutes"], 7, project="blog", file="gates")
    assert minutes.status == 200 and says(ChecksShown, shown(two, "checks", "blog")).check_minutes == 7
    two.restart()
    two.until(lambda: two.is_open("blog"))
    assert not of("check").later
    now = shown(two, "checks", "blog").file
    assert now is not None and now.later == ()


# ---- archived projects ----------------------------------------------------------------------------------------------


@pytest.mark.rule("R9.5-1", "R9.5-2")
def test_archived_and_unarchived_and_deleted(there: Together, its_site: Site):
    def archived() -> list[tuple[str, str]]:
        return [(one.name, one.state) for one in says(ArchivedShown, shown(there, "archived", None)).projects]

    assert asks(there, its_site, "delete", {"project": "shop", "typed": "shop"}).status == 409
    assert asks(there, its_site, "archive", {"project": "shop"}).status == 200
    there.until(lambda: there.states() == {"shop": "archived"} and not there.is_open("shop"))
    assert archived() == [("shop", "archived")]
    fixed = shown(there, "general").fixed
    assert fixed is not None and "Unarchive it first" in fixed
    assert refused(sets(there, its_site, ["approval"], "owner")) == (409, "", fixed)
    with looking(there) as read:
        assert shell(read, "/help", None, only("1", "default")).projects == ()

    assert asks(there, its_site, "unarchive", {"project": "shop"}).status == 200
    there.until(lambda: there.is_open("shop"))
    assert archived() == [] and shown(there, "general").fixed is None

    asks(there, its_site, "archive", {"project": "shop"})
    there.until(lambda: there.states() == {"shop": "archived"} and not there.is_open("shop"))
    for typed in ("", "Shop", "shop2"):
        assert asks(there, its_site, "delete", {"project": "shop", "typed": typed}).status == 409
    assert orders(there.home) == [] and archived() == [("shop", "archived")]
    assert asks(there, its_site, "delete", {"project": "shop", "typed": "shop"}).status == 200
    there.until(lambda: not there.states())
    assert archived() == [] and not (there.home.settings / "shop").exists()


# ---- the backup -----------------------------------------------------------------------------------------------------


def test_a_backup_that_cannot_be_ended_says_why(there: Together, its_site: Site):
    shared = there.home.shared
    text = shared.read_text()
    lock = there.home.settings / ".git" / "index.lock"
    shared.write_text(f"{text}backup: git@example.com:you/settings\n")
    lock.touch()
    status, _, why = refused(asks(there, its_site, "backup", {"address": None}))
    assert status == 409 and "couldn't be committed, so it isn't saved" in why
    lock.unlink()
    by_hand = f"{text}importer: {{provider: scripted, model: &x one}}\nbackup: *x\n"
    shared.write_text(by_hand)
    status, _, why = refused(asks(there, its_site, "backup", {"address": None}))
    assert status == 409 and "Change it in the file" in why
    assert shared.read_text() == by_hand


def test_the_backup_counts_at_once(there: Together, its_site: Site):
    remote = there.root / "backup.git"
    subprocess.run(["git", "init", "--quiet", "--bare", "--initial-branch=main", str(remote)], check=True)

    def pushed() -> str:
        git = ["git", "log", "--format=%s", "main"]
        return subprocess.run(git, cwd=remote, check=False, capture_output=True, text=True).stdout

    def address() -> str | None:
        return says(BackupShown, shown(there, "backup", None)).address

    secret = asks(there, its_site, "backup", {"address": "me:s3cret@example.com/x"})
    assert secret.status in (400, 409) and b"s3cret" not in secret.body
    assert asks(there, its_site, "backup", {"address": "git://127.0.0.1:9/x"}).status == 409
    assert asks(there, its_site, "backup", {"address": serve(remote)}).status == 200
    there.until(lambda: "The settings are backed up" in pushed())
    file = shown(there, "backup", None).file
    assert address() == serve(remote) and file is not None and file.later == ()
    sets(there, its_site, ["approval"], "owner")
    there.until(lambda: "approval was changed on the website" in pushed())

    assert asks(there, its_site, "backup", {"address": None}).status == 200
    assert address() is None and yaml.safe_load(there.home.shared.read_text())["backup"] is None
    sets(there, its_site, ["approval"], "none")
    end = time.monotonic() + 0.5
    there.until(lambda: time.monotonic() > end)
    assert pushed().count("approval was changed") == 1
