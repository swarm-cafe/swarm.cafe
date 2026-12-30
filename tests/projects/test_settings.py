"""How the files with the settings belong together, and what is refused when they are read."""

import re
from pathlib import Path
from typing import Any, get_args

import pytest
import yaml

from swarm_cafe.home import Home
from swarm_cafe.projects.changing import GROUPS, USUAL, FileName, InUse, WrongAt, changed, says, setting
from swarm_cafe.projects.editing import CannotBeEdited
from swarm_cafe.projects.settings import (
    Way,
    project_text,
    read_project,
    read_shared,
    repositories_of,
    repository_from,
    settings_of,
    usual_tools,
    with_value_at,
    without,
    write_project,
)
from swarm_cafe.providers import REAL
from swarm_cafe.settings import (
    EMPLOYEE,
    GATES_YAML,
    PROJECT,
    REPOSITORY,
    SHARED,
    Model,
    Person,
    Repository,
    Settings,
    Wrong,
    has_secret,
)
from swarm_cafe.website.data import SettingName
from swarm_cafe.workflow.types import CI_AGENT, CODER, DEV_LEAD, PRODUCT_MANAGER, QA_LEAD
from tests.support.settings import ONE, made

WEB = {"name": "web", "address": "https://github.com/acme/web"}
API = {"name": "api", "address": "ssh://git@example.com/acme/api"}


def wrong(project: str, gates: str | None = None, name: str = "shop", adopted: tuple[str, ...] = ()) -> tuple[str, ...]:
    with pytest.raises(Wrong) as found:
        read_project(name, project, gates, read_shared("", REAL), REAL, adopted=adopted)
    return found.value.problems


def project(*repositories: dict[str, Any], **others: object) -> str:
    return yaml.safe_dump({"repositories": list(repositories) or [ONE], **others})


# ---- one setting is changed -----------------------------------------------------------------------------------------

BOTH = f"""\
repositories:
- name: web  # the shop
  address: {WEB["address"]}
  branch: main
  merge: rebase
  needs: []  # nothing
- name: api
  address: {API["address"]}  # on our own server
"""
FILES: dict[FileName, str] = {
    "shared": SHARED,
    "project": PROJECT.replace("repositories: []                 #", f"{BOTH}#"),
    "gates": GATES_YAML,
}
CHANGES: dict[str, tuple[Way, Any]] = {
    **{f"limits.{name}": (("limits", name), 77) for name in USUAL["shared"]["limits"]},
    "slots.check": (("slots", "check"), 3),
    "slots.verify": (("slots", "verify"), 3),
    "assistant": (("assistant", "model"), "opus low"),
    "importer": (("importer", "model"), "opus low"),
    "backup": (("backup",), "git@example.com:you/settings"),
    "port": (("port",), 4848),
    "repositories[].name": (("repositories", 1, "name"), "server"),
    "repositories[].address": (("repositories", 1, "address"), "git@example.com:acme/server"),
    "repositories[].branch": (("repositories", 0, "branch"), "trunk"),
    "repositories[].merge": (("repositories", 0, "merge"), "commit"),
    "repositories[].needs": (("repositories", 0, "needs"), ["api"]),
    "author": (("author",), {"name": "Jörg: #1", "address": "joerg@example.com"}),
    "branch_prefix": (("branch_prefix",), "ai/"),
    "protected": (("protected",), ["web/docs/**", "api/*.md"]),
    "approval": (("approval",), "owner"),
    "where": (("where",), "project"),
    "transitions": (("transitions",), "opus low"),
    "default_provider": (("default_provider",), "other"),
    "providers": (("providers", "claude", "difficulties", "medium"), "opus max"),
    "employees[].name": (("employees", 2, "name"), "Jürgen"),
    "employees[].role": (("employees", 2, "role"), "qa_lead"),
    "employees[].difficulty": (("employees", 2, "difficulty"), "high"),
    "employees[].provider": (("employees", 2, "provider"), "claude"),
    "employees[].model": (("employees", 2, "model"), "opus high"),
    "employees[].personality": (("employees", 0, "personality"), 'She says "no".\nOften: # yes'),
    "channels": (("channels", "dev"), ["coder", "QA lead"]),
    "check.silence_minutes": (("check", "silence_minutes"), 7),
    "verify.silence_minutes": (("verify", "silence_minutes"), 7),
    "tools.base": (("tools", "base"), "ubuntu:26.04"),
    "tools.setup": (("tools", "setup"), ["apt-get install -y jq  # small", "echo 'a: b'"]),
    "tools.caches": (("tools", "caches"), {"CARGO_HOME": "cargo", "/nix": "nix"}),
}


def file_of(path: Way) -> FileName:
    return next(name for name, usual in USUAL.items() if path[0] in usual)


def at(text: str, path: Way) -> Any:
    there = yaml.safe_load(text)
    for part in path:
        there = there[part]
    return there


def comments(text: str) -> list[str]:
    return re.findall(r"(?:^| )# .*", text, re.MULTILINE)


@pytest.mark.rule("R10.12-1")
def test_each_setting_has_a_name_on_the_website():
    """Its pages need a field for each of these: web/src/settings/Settings.test.tsx."""
    names = set[str]()
    for usual in USUAL.values():
        for name, one in usual.items():
            its = {"repositories": REPOSITORY, "employees": EMPLOYEE}.get(name)
            names |= (
                {f"{name}[].{key}" for key in its}
                if its
                else {f"{name}.{key}" for key in one}
                if (name in GROUPS)
                else {name}
            )
    assert names == set(get_args(SettingName.__value__)) == set(CHANGES)


@pytest.mark.parametrize("name", CHANGES)
def test_a_changed_setting_leaves_everything_else_as_it_is(name: str):
    path, value = CHANGES[name]
    text = FILES[file_of(path)]
    new = with_value_at(text, path, value)
    assert at(new, path) == value and all(comment in new for comment in comments(text))
    assert len([line for line in text.splitlines() if line not in new.splitlines()]) <= 1
    if name not in ("employees[].name", "repositories[].name"):  # which others name too
        assert new == changed(file_of(path), text, path, value)
    assert with_value_at(new, path, value) == new
    gone = without(new, path)
    with pytest.raises(KeyError):
        at(gone, path)
    assert without(gone, path) == gone and not set(comments(gone)) - set(comments(text))


@pytest.mark.parametrize("name", CHANGES)
def test_a_setting_that_the_file_does_not_have(name: str):
    path, value = CHANGES[name]
    file = file_of(path)
    if path[0] == "repositories":
        text = f"# Mine\n{BOTH}".replace("  branch: main\n  merge: rebase\n  needs: []  # nothing\n", "")
    else:
        text = "# Mine\n"
    new = changed(file, text, path, value)
    there: Any = says(file, new)
    for part in path:
        there = there[part]
    assert there == value and new.startswith(text.splitlines()[0])
    usual = says(file, text)
    assert usual is not None and set(says(file, new) or {}) == set(usual)
    if name == "employees[].name":  # who is in a channel
        usual["channels"]["dev"][1] = value
    others = {key: one for key, one in usual.items() if key != path[0]}
    assert {key: one for key, one in (says(file, new) or {}).items() if key != path[0]} == others


@pytest.mark.parametrize(
    ("text", "path", "value", "wanted"),
    [
        ("a: 'x'  # y\nb: 1\n", ("a",), "it's", "a: it's # y\nb: 1\n"),
        ('a: "x"   # y\n', ("a",), "ä: #", "a: 'ä: #' # y\n"),
        ("a: [x, 'y, z']  # w\n", ("a", 1), "ü, v", "a: [x, 'ü, v']  # w\n"),
        ("a: [x, 'y, z']  # w\n", ("a",), ["x", "y, z", "new"], "a: [x, 'y, z', new]  # w\n"),
        ("a: [\n  x,  # one\n  y,  # two\n]\n", ("a",), ["y"], "a: [\n  y,  # two\n]\n"),
        ("a:\n  # why\n  - x  # one\n  - y  # two\n", ("a",), ["y"], "a:\n  # why\n  - y  # two\n"),
        ("a:\n  # why\n  - x  # one\n\nb: 1\n", ("a",), [], "a: []\n  # why  # one\n\nb: 1\n"),
        ("a:\n- x\n\n# about b\nb: 1\n", ("a", 1), "y", "a:\n- x\n- y\n\n# about b\nb: 1\n"),
        ("a:   # none\nb: 1", ("a",), 2, "a: 2 # none\nb: 1"),
        ("a: |\n  one\n  # two\n\nb: 1\n", ("a",), "x\ny", 'a: "x\\ny"\n\nb: 1\n'),
        ("a: 1\r\n# b\r\n", ("c",), "d", "a: 1\r\nc: d\r\n# b\r\n"),
        ("", ("a", "b"), 1, "a: {b: 1}\n"),
        ("{}\n", ("a",), None, "{a: null}\n"),
        ("a: null # x\n", ("a",), "https://example.com:80/x", "a: https://example.com:80/x # x\n"),
        ("a: [x]\n", ("a", 1), "git://x, y", "a: [x, 'git://x, y']\n"),
        ("a: 1\n", ("a",), "https://x #y", "a: 'https://x #y'\n"),
        ("a: yes\n", ("a",), "yes", "a: 'yes'\n"),
        ("a: 1\n", ("a",), True, "a: true\n"),
    ],
)
def test_however_you_write_it(text: str, path: Way, value: object, wanted: str):
    assert with_value_at(text, path, value) == wanted
    assert at(wanted, path) == value


def test_what_the_file_names_twice_is_not_guessed():
    text = "a: &x [1]\nb: *x\nc: 1\n"
    assert with_value_at(text, ("c",), 2) == text.replace("c: 1", "c: 2")
    for path in (("a",), ("b",)):
        with pytest.raises(CannotBeEdited):
            with_value_at(text, path, [2])
    with pytest.raises(WrongAt, match="Change it in the file"):
        changed("project", "protected: &x []\nchannels: {dev: *x}\n", ("channels", "dev"), ["coder"])


def test_a_model_in_place_of_a_difficulty():
    """Both together would be wrong, so it's one change. What isn't named in it stays."""
    given = {"difficulty": None, "provider": "claude", "model": "opus xhigh"}
    there = yaml.safe_load(changed("project", PROJECT, ("employees", 0), given))["employees"]
    assert there[0] == {
        **{"name": "product manager", "role": "product_manager", "personality": ""},
        **{"provider": "claude", "model": "opus xhigh"},
    }
    assert there[1:] == USUAL["project"]["employees"][1:]


def test_somebody_who_leaves_and_somebody_who_comes():
    text = changed("project", PROJECT, ("employees", 5), {"name": "Ada", "role": "coder", "difficulty": "high"})
    assert "  - name: Ada\n    role: coder\n    difficulty: high\n\nchannels:" in text
    assert changed("project", text, ("employees", 5), None) == PROJECT
    for path in (("employees", 7), ("employees", -1), ("employees", "x"), ("colour",), ("approval", "x"), ()):
        with pytest.raises(WrongAt, match="there is no such setting"):
            changed("project", PROJECT, path, "x")


def test_a_new_name_is_said_wherever_the_old_one_was(tmp_path: Path):
    """Or nobody could get another name here: both together are right, and neither alone."""
    there = yaml.safe_load(_set(tmp_path, PROJECT, ("employees", 1), {"name": "Lea"}))
    assert there["employees"][1]["name"] == "Lea"
    assert there["channels"] == {"product": ["product manager"], "dev": ["Lea", "coder", "QA lead", "CI agent"]}
    ada = _set(tmp_path, PROJECT, ("employees", 5), {"name": "Ada", "role": "coder", "difficulty": "high"})
    ada = _set(tmp_path, ada, ("channels", "dev"), ["Ada", "coder"])
    assert at(_set(tmp_path, ada, ("employees", 5), None), ("channels", "dev")) == ["coder"]
    text = project(WEB | {"needs": ["api"]}, API)
    assert at(_set(tmp_path, text, ("repositories", 1, "name"), "server"), ("repositories", 0, "needs")) == ["server"]
    assert at(_set(tmp_path, text, ("repositories", 1), None), ("repositories", 0)) == WEB | {"needs": []}


def test_the_protected_files_of_a_repository_with_a_new_name(tmp_path: Path):
    """They're still those of an adopted one. With one repository, they don't begin with its name."""
    name: Way = ("repositories", 0, "name")
    one = project(protected=["docs/**", "shop/x"])
    there = yaml.safe_load(_set(tmp_path, one, name, "store", adopted=("shop",)))
    assert (there["repositories"][0]["name"], there["protected"]) == ("store", ["docs/**", "shop/x"])
    several = project(WEB, API, protected=["web/docs/**", "api/web/*.md", "web/a.md"])
    there = yaml.safe_load(_set(tmp_path, several, name, "server", adopted=("web", "api")))
    assert there["protected"] == ["server/docs/**", "api/web/*.md", "server/a.md"]
    with pytest.raises(WrongAt, match="api is only imported"):
        _set(tmp_path, project(WEB, API), ("protected",), ["api/x"], adopted=("web",))


TOKEN = f"ghp_{'a1' * 18}"


def _set(
    tmp_path: Path, text: str, path: Way, value: object, file: FileName = "project", adopted: tuple[str, ...] = ()
) -> str:
    project = None if file == "shared" else "shop"
    return setting(Home(tmp_path, "default"), project, file, path, value, REAL, adopted)(text)


def test_not_said_yet_is_something_else_than_none(tmp_path: Path):
    needs: Way = ("repositories", 0, "needs")
    text = project(WEB, API)
    none = _set(tmp_path, text, needs, [])
    assert at(none, needs) == [] and "needs" not in at(_set(tmp_path, none, needs, None), needs[:2])


def test_a_circle_is_said_where_the_reader_finds_it(tmp_path: Path):
    text = project(WEB | {"needs": ["api"]}, API)
    with pytest.raises(WrongAt, match="That is a circle") as circle:
        _set(tmp_path, text, ("repositories", 1, "needs"), ["web"])
    assert circle.value.field == "repositories[0].needs"
    with pytest.raises(WrongAt, match="no other repository 'wbe'") as unknown:
        _set(tmp_path, text, ("repositories", 1, "needs"), ["wbe"])
    assert unknown.value.field == "repositories[1].needs"


def test_several_mistakes_are_put_right_one_after_the_other(tmp_path: Path):
    text = project(approval="boss", branch_prefix="..")
    better = _set(tmp_path, text, ("approval",), "owner")
    assert at(better, ("approval",)) == "owner"
    for value in ("chief", "boss"):
        with pytest.raises(WrongAt, match=f"there is no '{value}'") as still:
            _set(tmp_path, text, ("approval",), value)
        assert still.value.field == "approval"
    assert made(**yaml.safe_load(_set(tmp_path, better, ("branch_prefix",), "ai/"))).approval == "owner"


def test_what_no_setting_may_have(tmp_path: Path):
    with pytest.raises(WrongAt, match="Then there would be no coder any more") as gone:
        _set(tmp_path, project(), ("employees", 2), None)
    assert gone.value.field == "employees[2]"
    with pytest.raises(WrongAt, match="there is a password or a token in it"):
        _set(tmp_path, GATES_YAML, ("tools", "setup"), [f"export TOKEN=ghp_{'a1' * 18}"], "gates")
    with pytest.raises(Wrong, match="it can't be read"):
        _set(tmp_path, "a: [", ("approval",), "owner")


@pytest.mark.parametrize(
    ("file", "path", "value", "field"),
    [
        ("project", ("channels", TOKEN), [], "channels"),
        ("project", ("providers", "claude", "difficulties", TOKEN), "opus low", "providers.claude.difficulties"),
        ("project", ("providers", TOKEN, "difficulties", "low"), "opus low", "providers"),
        ("gates", ("tools", "caches", TOKEN), "npm", "tools.caches"),
        ("project", (TOKEN,), None, ""),
        ("project", ("providers", TOKEN, "difficulties", "low"), None, "providers"),
    ],
)
def test_no_name_may_be_a_token(tmp_path: Path, file: FileName, path: Way, value: object, field: str):
    """And what is said about it doesn't repeat it."""
    with pytest.raises(WrongAt) as wrong:
        _set(tmp_path, PROJECT if file == "project" else GATES_YAML, path, value, file)
    assert wrong.value.field == field and TOKEN not in str(wrong.value)
    assert value is None or "there is a password or a token in it" in str(wrong.value)


def test_what_only_applies_from_the_next_start(tmp_path: Path):
    home = Home(tmp_path, "default")
    home.create()
    write_project(home.project("shop"), PROJECT)
    in_use = InUse(REAL)
    in_use.reads(home, "shop")

    def later(path: Way, value: object) -> list[str]:
        there = says("project", changed("project", PROJECT, path, value))
        assert there is not None
        return in_use.later("shop", "project", there)

    assert later(("approval",), "none") == []
    assert later(("approval",), "owner") == ["approval"]
    assert later(("employees", 1, "model"), "opus") == ["employees[1].model"]
    assert later(("employees", 5), {"name": "Ada"}) == ["employees[5]"]
    assert later(("employees", 4), None) == ["channels.dev", "employees"]
    assert later(("channels", "new"), []) == ["channels.new"]
    assert in_use.later("blog", "project", {}) == []  # nobody has read it


@pytest.mark.rule("R8.1-2")
def test_defaults():
    shared = read_shared("", REAL)
    settings = read_project("shop", project(), None, shared, REAL)
    assert settings.name == "shop"
    assert settings.repositories == (Repository("shop", ONE["address"], "main", "rebase"),)
    assert [one.role for one in settings.employees] == [PRODUCT_MANAGER, DEV_LEAD, CODER, QA_LEAD, CI_AGENT]
    assert list(settings.team.channels) == ["general", "product", "dev", "instructions"]
    assert settings.limits == shared.limits and settings.limits.coders == 2
    assert (settings.branch_prefix, settings.author, settings.approval) == ("swarm/", None, "none")
    assert settings.tools == usual_tools()
    assert (shared.assistant, shared.importer) == (Model("claude", "sonnet", "medium"), Model("claude", "opus", "high"))
    assert (shared.slots, shared.backup) == ({"check": 1, "verify": 1}, None)


def test_the_default_files_say_the_same_as_none():
    shared = read_shared(SHARED, REAL)
    assert shared == read_shared("", REAL)
    text = PROJECT.replace("repositories: []", f"repositories: [{ONE}]")
    assert read_project("shop", text, GATES_YAML, shared, REAL) == read_project("shop", project(), None, shared, REAL)


@pytest.mark.rule("R8.5-1", "R8.5-3")
def test_the_rest_of_the_suite_needs_one_repository():
    (several,) = wrong(project(WEB, API, where="project"))
    assert "where: 'project' is for a project with one repository, since no repository's own CI has all" in several
    (elsewhere,) = wrong(project(API, where="project"))
    assert "where: 'project' is for a project on GitHub" in elsewhere
    assert made(where="project").gates["verify"].where == "project"


@pytest.mark.rule("R8.5-2")
def test_gates_yaml_says_no_where():
    (said,) = wrong(project(), "verify: {where: project}")
    assert said == "shop/gates/gates.yaml: verify.where: isn't allowed here, only you change that, in project.yaml"


@pytest.mark.rule("R9.2-1")
def test_protected_files_of_an_imported_repository():
    (said,) = wrong(project(protected=["docs/**"]))
    assert said == "shop/project.yaml: protected[0]: shop is only imported, so adopt it first"
    there = made(adopted=("shop",), protected=["docs/**"])
    assert there.protected == ("docs/**",)


def test_protected_files_of_several_repositories():
    """Each says in which one it is, and only an adopted one can have any."""
    (said,) = wrong(project(WEB, API, protected=["web/docs/**", "api/docs/**"]), adopted=("web",))
    assert "protected[1]: api is only imported, so adopt it first" in said
    (said,) = wrong(project(WEB, API, protected=["docs/**"]), adopted=("web", "api"))
    assert "protected[0]: 'docs/**' has to begin with the name of a repository, only web, api" in said


def test_name_servers_is_ignored():
    servers = "\nname_servers: ['192.168.1.1']\n"
    assert read_shared(servers, REAL) == read_shared("", REAL)
    assert read_project("shop", project() + servers, servers, read_shared("", REAL), REAL) == made(adopted=())


@pytest.mark.parametrize(
    "address", ["https://me:secret@example.com/x", "https://secret@example.com/x", "ssh://a:secret@b/x"]
)
def test_a_password_in_an_address_is_hidden(address: str):
    (said,) = wrong(project({"name": "shop", "address": address}))
    assert "repositories[0].address: there is a password in it" in said and "secret" not in said
    with pytest.raises(Wrong) as found:
        read_shared(yaml.safe_dump({"backup": address}), REAL)
    assert "backup: there is a password in it" in str(found.value) and "secret" not in str(found.value)


def test_a_password_without_a_scheme_is_one_too():
    assert has_secret("me:s3cret@example.com/x")
    assert not any(map(has_secret, ["git@example.com:acme/x", "example.com:acme/x", "example.com:a/b@c", "/srv/x"]))


@pytest.mark.parametrize("address", ["/srv/shop", "file:///srv/shop", "./shop", "../shop.git"])
def test_a_folder_is_no_project(address: str):
    (said,) = wrong(project({"name": "shop", "address": address}))
    assert "repositories[0].address: a local folder can't be a project. Push it to a remote" in said


@pytest.mark.parametrize("name", ["Shop", "a_b", "-a", "a-", "a--b", "", "gates", "é", "a\n"])
def test_names(name: str):
    (of_project,) = wrong(project(), name=name)
    assert f"{name!r} can't be the name of a project" in of_project
    assert "repositories[0].name: " in wrong(project(ONE | {"name": name}))[0]


def test_two_repositories_have_two_names():
    both = made(repositories=[WEB, API | {"branch": "develop", "merge": "commit"}]).repositories
    assert both == (
        Repository("web", WEB["address"], "main", "rebase"),
        Repository("api", API["address"], "develop", "commit"),
    )
    (said,) = wrong(project(WEB, API | {"name": "web"}))
    assert "repositories[1].name: 'web' is there twice" in said
    (said,) = wrong(project(WEB, WEB | {"name": "api"}))
    assert "repositories[1]: is the same repository and branch as one before it" in said
    made(repositories=[WEB, WEB | {"name": "old", "branch": "old"}])  # two branches of one are fine


def test_what_repositories_need_of_each_other():
    settings = made(
        repositories=[WEB | {"needs": ["api"]}, API | {"needs": []}, API | {"name": "old", "branch": "old"}]
    )
    assert settings.needs == {"web": ("api",), "api": ()}
    written = repositories_of(settings.repositories)
    assert "needs" not in written[2] and tuple(map(repository_from, written)) == settings.repositories
    assert made(repositories=written).repositories == settings.repositories
    (unknown,) = wrong(project(WEB, API | {"needs": ["wbe"]}))
    assert "repositories[1].needs: there is no other repository 'wbe', only web" in unknown
    (circle,) = wrong(project(WEB | {"needs": ["api"]}, API | {"needs": ["web"]}))
    assert "repositories[0].needs: web needs api, api needs web. That is a circle" in circle
    assert "repositories[0].needs: 'api' isn't a list" in wrong(project(WEB | {"needs": "api"}, API))[0]


def test_everything_wrong_is_told_together():
    found = wrong(project(colour="red", approval="boss"), "check: {silence_minutes: 0}")
    assert [re.split(": ", one)[:2] for one in found] == [
        ["shop/gates/gates.yaml", "check.silence_minutes"],
        ["shop/project.yaml", "colour"],
        ["shop/project.yaml", "approval"],
    ]
    broken = wrong("a: [", "check: {silence_minutes: 0}")
    assert len(broken) == 2 and "shop/project.yaml: the file isn't valid YAML" in broken[1]


# ---- the files ------------------------------------------------------------------------------------------------------


def test_what_is_written_is_read(tmp_path: Path):
    home = Home(tmp_path, "default").project("shop")
    repository, ada = Repository("shop", ONE["address"], "trunk", "commit"), Person("Jörg", "joerg@example.com")
    write_project(home, project_text([repository], ada), "check: {silence_minutes: 3}", verify="just verify")
    there: Settings = settings_of(home, REAL)
    assert (there.repositories, there.author) == ((repository,), ada)
    assert (there.gates["check"].command, there.gates["verify"].command) == ("just check", "just verify")
    assert there.gates["check"].silence.total_seconds() == 180
    assert (home.settings / "gates" / "verify").stat().st_mode & 0o777 == 0o755
    assert "# any text" in (home.settings / "project.yaml").read_text()


def test_a_file_that_is_no_text(tmp_path: Path):
    home = Home(tmp_path, "default").project("shop")
    write_project(home, project())
    (home.settings / "gates" / "check").write_bytes(b"\xff")
    with pytest.raises(Wrong, match="^shop/gates/check: the file isn't text in UTF-8$"):
        settings_of(home, REAL)
