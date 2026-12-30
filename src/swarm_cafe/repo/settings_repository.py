"""The settings are a Git repository of the swarm, with a folder for each project. It's on this machine.

The swarm commits every change of it, and what you change there by hand. An epic of an imported project can change the
project's gates, which are a part of it. So the gates are like one more repository of the project (`Gates`).
"""

import os
import re
import tempfile
import threading
from collections.abc import Callable, Generator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from swarm_cafe.connectors.merge_requests import Blocked, SignInRefused, Unreachable, for_the_website
from swarm_cafe.home import remove_folder, write_whole
from swarm_cafe.repo.central import Access, Central, in_one_line
from swarm_cafe.repo.git import Git, GitFailed, Person

MAIN = "main"  # its branch
_COMING = "refs/coming/settings"  # what is fetched, until the gates are taken out of it
_PUTTING = "refs/swarm/putting"  # in the settings: the commit whose files are being written there
_LANDED = "refs/swarm/landed"  # in the copy of the gates: what an epic made of them last
BY_HAND = "What was changed by hand"
SYMLINK = "120000"  # Git's mode of a symbolic link
_PUSHED = "refs/swarm/pushed"  # in the settings: what the remote got last
_LONGEST = 60.0  # seconds that the remote may take
_CHANGING = threading.RLock()  # the epics of several projects can change their gates at the same moment
_THEIRS = re.compile(r"\[rejected\]|\(fetch first\)|\(non-fast-forward\)")  # there are commits that this one lacks


@dataclass(frozen=True)
class File:
    mode: str  # as Git has it
    data: bytes


class SettingsRepository:
    def __init__(
        self, folder: Path, backup: str | None = None, access: Access | None = None, person: Person | None = None
    ):
        """`backup`: the address of its remote, which you name. `access`: for one on GitHub. `person`: who the commits
        are from."""
        self._folder = folder.absolute()
        self._repo = self._folder / ".git"
        self._git = Git(self._repo, person=person)
        self._remote = None if backup is None else Central(self._repo, backup, MAIN, "", access, _LONGEST)

    def commit(self, what: str) -> str | None:
        """Everything that is different now, also what was changed by hand. None: nothing is."""
        with _CHANGING:
            return self._commit(what)

    def _commit(self, what: str) -> str | None:
        if not self._repo.exists():
            self._here("init", "--quiet", "--template=", f"--initial-branch={MAIN}")
        self._finish()
        self._here("add", "--all")
        if not self._here("status", "--porcelain"):
            return None
        self._here("commit", "--quiet", "--no-verify", "--no-gpg-sign", "-m", what)
        return self._here("rev-parse", "HEAD")

    @property
    def now(self) -> str | None:
        """The last commit. None: there is none yet."""
        return self._at("HEAD") if self._repo.exists() else None

    @property
    def pushed(self) -> str | None:
        """The last commit that the remote got from here."""
        return self._at(_PUSHED) if self._repo.exists() else None

    def tree(self, part: str, at: str = "HEAD") -> str | None:
        """The content of this folder in that commit, the last one if nothing else is said. None: it isn't there."""
        found = self._git.run("rev-parse", "--verify", "--quiet", f"{at}:{part}", ok=(0, 1, 128))
        return found.decode().strip() or None

    def files(self, part: str, at: str = "HEAD") -> dict[str, File]:
        """What that commit has in this folder. Nothing, when the commit is gone."""
        tree = self.tree(part, at) if self._repo.exists() else None
        return {} if tree is None else files_of(self._git, tree)

    def add_line(self, part: str, name: str, line: str, what: str) -> None:
        """At the end of this file, which can be a new one, in a commit of its own."""

        def added(files: Mapping[str, File]) -> Mapping[str, File]:
            before = files[name].data.rstrip(b"\n") + b"\n" if name in files else b""
            return {**files, name: File("100644", before + line.encode() + b"\n")}

        self.change(part, added, what)

    def change(self, part: str, how: Callable[[Mapping[str, File]], Mapping[str, File]], what: str) -> None:
        """This folder gets the files that `how` makes of those that it has, in a commit of its own. The swarm changes
        no settings in between."""
        with _CHANGING:
            self._commit(BY_HAND)
            before = self.files(part)
            files = how(before)
            if files != before:
                self.put(part, files, what)

    def write(self, name: str, how: Callable[[bytes | None], bytes], what: str) -> None:
        """This file gets what `how` makes of it, in a commit of its own. When that can't be made, the file stays as it
        is. What was changed by hand is committed first, since that takes a while in which more can be changed."""
        path = self._folder / name
        with _CHANGING:
            self._commit(BY_HAND)
            before = path.read_bytes() if path.exists() else None
            after = how(before)
            if after == before:
                return
            mode = 0o644 if before is None else path.stat().st_mode & 0o777
            write_whole(path, after, mode)
            try:
                self._commit(what)
            except GitFailed:
                if before is None:
                    path.unlink()
                else:
                    write_whole(path, before, mode)
                raise

    def put(self, part: str, files: Mapping[str, File], what: str) -> None:
        """This folder has exactly these files afterwards, in a commit of its own. What isn't committed has to be before
        that. After a crash, the next `commit` finishes it, so nobody takes a half of it for a change by hand."""
        with _CHANGING:
            index = self._repo / "index-of-the-swarm"
            self._git.run("read-tree", "HEAD", index=index)
            self._git.run("rm", "-r", "--quiet", "--cached", "--ignore-unmatch", "--", part, index=index)
            lines: list[str] = []
            for name, file in files.items():
                blob = self._git.run("hash-object", "-w", "--stdin", input=file.data).decode().strip()
                lines.append(f"{file.mode} {blob}\t{part}/{name}\0")
            self._git.run("update-index", "-z", "--index-info", input="".join(lines).encode(), index=index)
            tree = self._git.run("write-tree", index=index).decode().strip()
            index.unlink()
            commit = self._git.run("commit-tree", tree, "-p", "HEAD", input=what.encode()).decode().strip()
            self._git.run("update-ref", _PUTTING, commit)
            self._finish()

    def remove(self, part: str, what: str) -> None:
        """This folder is gone afterwards, also what Git ignores there. Its history stays. It can be done again."""
        folder = self._folder / part
        assert folder.parent == self._folder and part not in ("", ".", ".."), part
        with _CHANGING:
            self._commit(BY_HAND)
            if self.tree(part) is not None:
                _make_writable(folder)  # else Git can't remove what is in a read-only folder
                # what Git ignores goes first: once the folder's .gitignore is gone, the next commit would have it
                self._here("clean", "--quiet", "-ffdx", "--", part)
                self.put(part, {}, what)
            if folder.is_symlink():
                folder.unlink()
            elif folder.exists():
                remove_folder(folder)

    def _finish(self) -> None:
        """Writes the files of the commit that `put` has made. What you've changed in one of them meanwhile stays."""
        commit = self._at(_PUTTING)
        if commit is None:
            return
        before = self._at(f"{_PUTTING}^")
        if self._at("HEAD") == before:
            old, new = self._files(before or ""), self._files(commit)
            for name in sorted(old.keys() - new.keys()):
                if _there(path := self._folder / name) == old[name]:
                    path.unlink()
                    _remove_empty(path.parent, self._folder)
            for name, file in new.items():
                path = self._folder / name
                if old.get(name) != file and _there(path) == old.get(name):
                    _write(path, file)
            self._git.run("update-ref", "HEAD", commit)
            self._here("reset", "--quiet")  # only what Git thinks is there
        self._git.run("update-ref", "-d", _PUTTING)

    def _at(self, ref: str) -> str | None:
        found = self._git.run("rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}", ok=(0, 1, 128))
        return found.decode().strip() or None

    def _files(self, commit: str) -> dict[str, File]:
        return files_of(self._git, commit)

    def push(self) -> str | None:
        """What went wrong, for people. It stops nothing, and can be done again. Without a remote, there is nothing to
        do. What others have pushed there is never overwritten."""
        if self._remote is None:
            return None
        there, now = self._remote.project, self.now
        try:
            self._remote.reach("push", "--quiet", "--", there, f"{now}:refs/heads/{MAIN}")
            self._git.run("update-ref", _PUSHED, now or "")
        except (Unreachable, SignInRefused) as error:
            return f"The settings couldn't be pushed. {for_the_website(error)}"
        except GitFailed as failed:
            if _THEIRS.search(str(failed)):
                how = f"`git pull --rebase {there} {MAIN}` in {self._folder} brings both together"
                return f"The settings' remote has other commits, so nothing was pushed or overwritten. {how}"
            return f"The settings couldn't be pushed to {there}: {in_one_line(str(failed))}"
        return None

    def _here(self, *args: str) -> str:
        """Git in the folder itself, which isn't one of the swarm's worktrees."""
        return self._git.run(*args, inside=self._folder).decode().strip()


def files_of(git: Git, version: str) -> dict[str, File]:
    """All files of a commit or a tree."""
    found: dict[str, File] = {}
    for line in git.run("ls-tree", "-r", "-z", "--full-tree", version).decode().split("\0"):
        if line:
            about, _, name = line.partition("\t")
            mode, _, blob = about.split()
            found[name] = File(mode, git.run("cat-file", "blob", blob))
    return found


def _there(path: Path) -> File | None:
    """As Git would see it. None: no file is there."""
    if path.is_symlink():
        return File(SYMLINK, os.readlink(path).encode())
    if not path.is_file():
        return None
    return File("100755" if path.stat().st_mode & 0o100 else "100644", path.read_bytes())


def _write(path: Path, file: File) -> None:
    """All of it or nothing."""
    if file.mode != SYMLINK:
        write_whole(path, file.data, 0o755 if file.mode == "100755" else 0o644)
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=path.parent, prefix=f".{path.name}-") as beside:
        link = Path(beside, "link")
        os.symlink(file.data.decode(), link)
        os.replace(link, path)


def _remove_empty(folder: Path, until: Path) -> None:
    while folder != until and not any(folder.iterdir()):
        folder.rmdir()
        folder = folder.parent


class Gates(Central):
    """The central copy of a project's gates, whose files are those of its folder `gates` in the settings.

    Its commits have nothing else of the settings, so neither has the worktree in an epic's folder, which agents see.
    The copy itself had to fetch all of them, with those of other projects. So no container may have it.
    """

    def __init__(self, repo: Path, settings: Path, project: str, prefix: str, person: Person | None = None):
        super().__init__(repo, str(settings.absolute()), MAIN, prefix, person=person)
        self._name = project
        self._part = f"{project}/gates"
        self._settings = SettingsRepository(settings, person=person)

    def land(self, commit: str, tested: str) -> Blocked | None:
        """The gates in the settings become those of this commit, but only while they are still what it was tested with.
        It can be done again. The rest of the settings stays as it is."""
        with self.fetching, _CHANGING, self._only_about_its_own():
            self._settings.commit(BY_HAND)
            now, wanted = self._settings.tree(self._part), self.tree(commit)
            if self.commit(_LANDED) != commit or now != wanted:
                if self.commit(self.main) == tested and now == self.tree(tested):
                    self.git.run("update-ref", _LANDED, commit)
                    self._settings.put(self._part, files_of(self.git, commit), self.message(commit))
                    now = wanted
                else:
                    now = None
            if now is not None:
                self._follow(now)
                return None
        self.sync()
        return Blocked(f"the gates in the settings aren't at {tested} any more")

    @contextmanager
    def _only_about_its_own(self) -> Generator[None]:
        """What goes wrong is written on the epic, where its agents read it. The settings have those of all projects,
        and an error about another one would name it."""
        try:
            yield
        except (GitFailed, OSError) as error:
            there = Path(self.project)
            others = {file.parent.name for file in there.glob("*/*")} - {self._name, ".git"}
            if not any(re.search(rf"(?<![\w-]){re.escape(other)}/", str(error)) for other in others):
                raise
            why = "Something there that isn't this project's is in the way, and `git status` in that folder names it"
            raise GitFailed(f"the settings in {there} can't be changed. {why}") from None

    def sync(self) -> None:
        """Main gets one more commit when the gates have changed in what is committed there."""
        self.make_ready()
        with self.fetching:
            self.git.run("fetch", "--quiet", "--no-tags", "--", self.project, f"+HEAD:{_COMING}")
            there = self.git.run("rev-parse", "--verify", "--quiet", f"{_COMING}:{self._part}", ok=(0, 1, 128))
            tree = there.decode().strip() or self.git.run("mktree").decode().strip()  # it can have none yet
            self._follow(tree)
            self.git.run("update-ref", "-d", _COMING)

    def _follow(self, tree: str) -> None:
        """Main has this content afterwards: that of an epic which was killed right after it was merged, or yours."""
        now, landed = self.commit(self.main), self.commit(_LANDED)
        if now is not None and self.tree(now) == tree and (landed is None or not self._comes_next(landed, now, tree)):
            return
        if landed is None or now is None or not self._comes_next(landed, now, tree):
            landed = self.commit_tree(tree, () if now is None else (now,), "The gates as the settings have them\n")
        self.git.run("update-ref", self.main, landed)

    def _comes_next(self, landed: str, now: str, tree: str) -> bool:
        return landed != now and self.tree(landed) == tree and self.contains(landed, now)


def _make_writable(there: Path) -> None:
    """Its folders, but nothing behind a link."""
    if there.is_symlink() or not there.is_dir():
        return
    there.chmod(there.stat().st_mode | 0o700)
    for path, folders, _ in os.walk(there):
        for name in folders:
            folder = Path(path, name)
            if not folder.is_symlink():
                folder.chmod(folder.stat().st_mode | 0o700)
