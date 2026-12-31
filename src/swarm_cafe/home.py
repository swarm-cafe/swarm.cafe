"""The folders of a namespace and of its projects, with the settings, the sign-ins and everything else they keep."""

import json
import os
import re
import shutil
import tempfile
import threading
from collections.abc import Callable, Collection, Mapping
from pathlib import Path
from typing import cast

from swarm_cafe.settings import SHARED

_NAME = re.compile(r"[A-Za-z0-9_-][A-Za-z0-9._-]*")
_SLOTS = "slots"
_SAVING = threading.Lock()  # two sign-ins can end at the same time, and each saves the file with all of them


class BadName(Exception):
    pass


class Damaged(Exception):
    """The file with the sign-ins can't be read. What is in it is never said."""

    def __init__(self, text: str, on_the_website: str):
        """`on_the_website`: the same without a command, for whoever signs in there."""
        super().__init__(text)
        self.on_the_website = on_the_website


def remove_folder(there: Path) -> None:
    """With everything in it, but nothing behind a link."""
    there.chmod(0o700)
    for path, folders, _ in os.walk(there):
        for name in folders:
            folder = Path(path, name)
            if not folder.is_symlink():
                folder.chmod(0o700)  # some tools make their package folders read-only
    shutil.rmtree(there)


def write_whole(path: Path, content: str | bytes, mode: int) -> None:
    """All of it or nothing, and nobody who may not can read it at any moment."""
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}-")  # with mode 0600
    try:
        with os.fdopen(handle, "wb") as file:
            file.write(content.encode() if isinstance(content, str) else content)
            file.flush()
            os.fsync(file.fileno())
        os.chmod(name, mode)
        os.replace(name, path)
    except BaseException:
        os.unlink(name)
        raise


class Home:
    """What all projects of a namespace share."""

    def __init__(self, root: Path, namespace: str):
        if not _NAME.fullmatch(namespace):
            allowed = "Use letters, digits, -, _ and ., and no . at the start"
            raise BadName(f"{namespace!r} can't be the name of a namespace. {allowed}")
        if namespace == _SLOTS:
            raise BadName(f"{namespace!r} can't be the name of a namespace. That folder belongs to all namespaces")
        self.root = root
        self.namespace = namespace

    @property
    def folder(self) -> Path:
        return self.root / self.namespace

    @property
    def option(self) -> str:
        """What a command needs to be about this namespace."""
        return "" if self.namespace == "default" else f" --namespace {self.namespace}"

    @property
    def settings(self) -> Path:
        """What all projects share, and a folder for each of them."""
        return self.folder / "settings"

    @property
    def shared(self) -> Path:
        return self.settings / "shared.yaml"

    @property
    def shared_database(self) -> Path:
        return self.folder / "shared.db"

    @property
    def copies(self) -> Path:
        """Of the shared database, each from before a migration. Only you remove one."""
        return self.folder / "copies"

    @property
    def thinker(self) -> Path:
        """Of the container that answers questions for all projects."""
        return self.folder / "thinker"

    @property
    def help(self) -> Path:
        """What `#help` and its assistant have beside the shared database."""
        return self.folder / "help"

    @property
    def help_letters(self) -> Path:
        """What you wrote there, as long as the swarm hasn't taken it in."""
        return self.help / "chat"

    @property
    def help_halted(self) -> Path:
        """What the session of the assistant needs to go on, while it's halted."""
        return self.help / "halted"

    @property
    def orders(self) -> Path:
        """What you asked for, such as another project, as long as the swarm hasn't done it."""
        return self.folder / "orders"

    @property
    def trials(self) -> Path:
        """Where a new sign-in is tried, which belongs to no project."""
        return self.folder / "trials"

    @property
    def slots(self) -> Path:
        """The machine's, which all namespaces share. Containers see them, so nothing else may be there."""
        return self.root / _SLOTS

    @property
    def holders(self) -> Path:
        """Who holds each slot. All namespaces share it, no container sees it, and no namespace can have this name."""
        return self.root / ".holders"

    def project(self, name: str) -> ProjectHome:
        return ProjectHome(self, name)

    def projects(self) -> list[ProjectHome]:
        """Those that have settings, by their names."""
        return [self.project(file.parent.name) for file in sorted(self.settings.glob("*/project.yaml"))]

    @property
    def imports(self) -> Path:
        """A folder for each project that is being imported, which is gone afterwards."""
        return self.folder / "imports"

    def create(self) -> bool:
        """Whether the settings are new."""
        if self.shared.exists():
            return False
        write_whole(self.shared, SHARED, 0o644)
        return True

    def remove(self) -> None:
        remove_folder(self.folder)

    def sign_in(self, provider: str) -> str | None:
        """Raises `Damaged`, and so do the others."""
        return self.sign_ins().get(provider)

    def save_sign_in(self, provider: str, secret: str) -> None:
        with _SAVING:
            others = {name: there for name, there in self.sign_ins().items() if name != provider}
            self._save_sign_ins({**others, provider: secret})

    def change_sign_in(self, provider: str, how: Callable[[str], str]) -> bool:
        """It's the last one then. False: it was removed meanwhile, so nothing is saved."""
        with _SAVING:
            if (secret := (there := self.sign_ins()).pop(provider, None)) is None:
                return False
            self._save_sign_ins({**there, provider: how(secret)})
            return True

    def copy_sign_in(self, provider: str, secret: str, to: str) -> bool:
        """Saves it under that name too, as the last one. False: this isn't that of `provider` any more, so nothing is
        saved."""
        with _SAVING:
            if (there := self.sign_ins()).get(provider) != secret:
                return False
            there.pop(to, None)
            self._save_sign_ins({**there, to: secret})
            return True

    def remove_sign_ins(self, names: Collection[str]) -> None:
        with _SAVING:
            self._save_sign_ins({name: there for name, there in self.sign_ins().items() if name not in names})

    def _save_sign_ins(self, there: Mapping[str, str]) -> None:
        write_whole(self._secrets, json.dumps(there, indent=2) + "\n", 0o600)

    @property
    def _secrets(self) -> Path:
        return self.folder / "sign-ins.json"

    def sign_ins_saved(self) -> tuple[int, int] | None:
        """It's another one after each time that something was saved there. None: nothing ever was."""
        try:
            there = self._secrets.stat()
        except FileNotFoundError:
            return None
        return there.st_ino, there.st_mtime_ns

    def sign_ins(self) -> dict[str, str]:
        """The one that was saved last is the last one."""
        try:
            found: object = json.loads(self._secrets.read_text())
        except FileNotFoundError:
            return {}
        except ValueError:
            found = None
        if isinstance(found, dict):
            there = cast(dict[str, object], found)
            sign_ins = {name: secret for name, secret in there.items() if isinstance(secret, str)}
            if len(sign_ins) == len(there):
                return sign_ins
        again = f"{self._secrets} is damaged. Remove it, and sign in again with"
        raise Damaged(f"{again} `swarmcafe login <provider>{self.option}`", f"{again} each account")


class ProjectHome:
    """What one project has for itself."""

    def __init__(self, of: Home, name: str):
        self.of = of
        self.name = name

    @property
    def folder(self) -> Path:
        return self.of.folder / "projects" / self.name

    @property
    def settings(self) -> Path:
        return self.of.settings / self.name

    # of the namespace

    @property
    def namespace(self) -> str:
        return self.of.namespace

    @property
    def option(self) -> str:
        return self.of.option

    @property
    def slots(self) -> Path:
        return self.of.slots

    @property
    def holders(self) -> Path:
        return self.of.holders

    def sign_in(self, provider: str) -> str | None:
        return self.of.sign_in(provider)

    def save_sign_in(self, provider: str, secret: str) -> None:
        self.of.save_sign_in(provider, secret)

    # its own

    @property
    def database(self) -> Path:
        return self.folder / "swarm.db"

    @property
    def copies(self) -> Path:
        """Of the database, each from before a migration. Only you remove one."""
        return self.folder / "copies"

    @property
    def runs(self) -> Path:
        return self.folder / "runs"

    @property
    def agents(self) -> Path:
        """A folder for the container of each agent, with all that can be written in it beside the project's files."""
        return self.folder / "agents"

    @property
    def gates(self) -> Path:
        return self.folder / "gates"

    @property
    def repo(self) -> Path:
        """The central copy of its first repository."""
        return self.folder / "repo.git"

    def repository(self, name: str) -> Path:
        """The central copy of another one of them."""
        return self.folder / f"repo-{name}.git"

    @property
    def gates_copy(self) -> Path:
        """The one of the project's gates in the settings. It has more of them, so no container gets it."""
        return self.folder / "gates.git"

    @property
    def versions(self) -> Path:
        """Which commits of all its repositories belong together."""
        return self.folder / "versions.git"

    @property
    def worktrees(self) -> Path:
        return self.folder / "worktrees"

    @property
    def owners(self) -> Path:
        """Which epic has which worktree. No container sees it."""
        return self.folder / "worktree-owners"

    @property
    def caches(self) -> Path:
        return self.folder / "cache"

    @property
    def ci_worktree(self) -> Path:
        """The one that CI has for all epics and tasks. No coder builds in it."""
        return self.folder / "ci-worktree"

    @property
    def halted(self) -> Path:
        """A folder for each session that is halted, with what it needs to go on. No container sees it."""
        return self.folder / "halted"

    @property
    def ci_caches(self) -> Path:
        """CI's own package folders. No container but the CI agent's gets them."""
        return self.folder / "ci-cache"

    @property
    def chat(self) -> Path:
        """What you wrote in the chat, as long as the swarm hasn't taken it in."""
        return self.folder / "chat"

    @property
    def importing(self) -> ImportHome:
        return ImportHome(self.of, self.name)

    @property
    def requirements(self) -> Path:
        """What has to be observed when merging and releasing, in words."""
        return self.settings / "requirements.md"

    @property
    def merge_requests(self) -> Path:
        """What the stand-in for a service with merge requests keeps."""
        return self.folder / "merge-requests.db"

    @property
    def github(self) -> Path:
        """What was heard from GitHub, and what the swarm has done there."""
        return self.folder / "github.db"


class ImportHome(ProjectHome):
    """What the import of a project has for itself, since the project can work on meanwhile. What it says and what its
    gates print is kept with the project's own."""

    @property
    def folder(self) -> Path:
        return self.of.imports / self.name

    @property
    def runs(self) -> Path:
        return self.of.project(self.name).runs

    @property
    def gates(self) -> Path:
        return self.of.project(self.name).gates

    @property
    def wanted(self) -> Path:
        """The repositories that come into the project with it, when it's one that works already. It can be none."""
        return self.folder / "repositories.yaml"

    @property
    def failed(self) -> Path:
        """What you're told about an import that failed, after a line with the key of that. It waits for your answer."""
        return self.folder / "failed"

    @property
    def done(self) -> Path:
        """What the import found, once it has ended well. From then on it's only saved, also after a crash."""
        return self.folder / "done.json"

    @property
    def begun(self) -> Path:
        """The commit of the settings that the import began with, however often it began again since."""
        return self.folder / "begun"

    @property
    def last(self) -> Path:
        """What the import found when that couldn't be saved, since the settings were changed meanwhile."""
        return self.folder / "last.json"

    @property
    def reached(self) -> Path:
        """How far the import is, for its page."""
        return self.folder / "reached.json"

    @property
    def known(self) -> Path:
        """What its agent is shown of the settings, and of what was found last."""
        return self.folder / "known"

    @property
    def leftover(self) -> Path:
        """What the folder is called once nobody needs it, so that it's gone at once. No project has such a name."""
        return self.of.imports / f".{self.name}"

    def throw_away(self) -> None:
        """All of it at once, whenever it's killed. `remove_leftover` has to come before and after it, which can take
        long."""
        if self.folder.exists():
            os.replace(self.folder, self.leftover)

    def remove_leftover(self) -> None:
        if self.leftover.exists():
            remove_folder(self.leftover)
