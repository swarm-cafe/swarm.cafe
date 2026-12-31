"""The central copy of a project's repository: its branches and commits, and what they are compared by.

Everything that needs no worktree is here. worktrees.py and epics.py build on it.
"""

import contextlib
import os
import re
import tempfile
import threading
import time
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from itertools import count
from pathlib import Path, PurePosixPath
from typing import Protocol

from swarm_cafe.connectors.merge_requests import Blocked, SignInRefused, Unreachable
from swarm_cafe.repo import lfs
from swarm_cafe.repo.git import Git, GitFailed, Person, TookTooLong, remove_old_locks

NOTHING = "0" * 40  # as the old value of a branch: it must not exist yet
_LINES = ("Swarm-Ticket", "Swarm-Work", "Swarm-Unfinished", "Swarm-Employee")
_FIX = "Swarm-Fix"
ADOPTED = "swarm.yaml"  # a commit with this file at the top is of an adopted repository
_WAS_ADOPTED = "refs/was-adopted"  # the last main that was. Not among the swarm's own, which are about its epics
_KEPT = "refs/swarm/kept/"  # with an epic and a commit
_COMING = "refs/coming/main"  # what is fetched, until all of it is here
LINK = "160000"  # how a tree has a folder that is a repository of its own: only with the id of a commit
_ON_GITHUB = re.compile(
    r"(?:https://(?:www\.)?github\.com/|ssh://(?:[^@/]+@)?(?:ssh\.)?github\.com(?::\d+)?/|(?:[^@/:]+@)?github\.com:/?)"
    r"([\w.-]+/[\w.-]+?)(?:\.git)?/?",
    re.IGNORECASE | re.ASCII,
)
# what Git says about an answer of a web server, and about none at all
_ANSWERED = re.compile(r"(?:HTTP|returned error:) (\d{3})")
# Git LFS has words for some, and says what the service said instead of a number when that is JSON
_IN_WORDS = {
    "too many authentication attempts": 401,
    "Authorization error": 403,
    "not found: http": 404,
    "Rate limit exceeded: http": 429,
    "Server error: http": 500,
}
# over SSH
_NOT_LET_IN = re.compile(r"Permission denied \(|Host key verification failed|Too many authentication failures")
_LFS_ANSWER = "batch response: "
_LIMIT = re.compile(r"rate limit|too many requests|abuse detection", re.IGNORECASE)  # with a 403
_USELESS = re.compile(
    r"(?:fatal: )?Could not read from remote repository|Please make sure you have the correct access rights"
    r"|and the repository exists|To \S+$|error: failed to push some refs|hint:",
    re.IGNORECASE,
)
_NO_ANSWER = re.compile(
    r"could not resolve|no such host|(?:failed|couldn't|could not) (?:to )?connect"
    r"|connection (?:was )?(?:refused|reset|closed)|timed out|\btimeout\b|empty reply|too slow|: EOF\b"
    r"|(?:recv|send) failure|transfer closed|early eof|hung up|disconnect"
    r"|\bssl\b|\btls\b|gnutls|network is unreachable|no route to host|RPC failed; curl",
    re.IGNORECASE,
)
_WHOLE = re.compile(r"[0-9a-f]{40}(?:[0-9a-f]{24})?")  # the name of a commit, and not of a branch, which can move
_MOST_TEXTS = 500


@dataclass(frozen=True)
class Access:
    """How the swarm's own Git gets into a repository on GitHub. Any other is reached as your own Git would."""

    url: str  # over HTTPS, whatever kind of address the settings have
    service: str  # the only place that gets the token
    token: Callable[[], str]
    forget: Callable[[str], None]  # hears of a token that was refused
    sign_in: str  # the command that signs in again


@dataclass(frozen=True)
class Made:
    """What the swarm knows about a commit that it made."""

    ticket: int
    work: int | None = None
    employee: str | None = None  # None: the swarm itself
    unfinished: bool = False
    fixes: tuple[str, ...] = ()  # what CI put right with it, each in one line


class Facts(Protocol):
    """Keeps that outside of Git, since an imported repository shows nothing of the swarm."""

    def add(self, repository: str, commit: str, made: Made) -> bool:
        """Again, it changes nothing. False: something else is known about this commit already."""
        ...

    def of(self, repository: str, commits: Sequence[str]) -> Mapping[str, Made]:
        """It has none of those that the swarm didn't make, or made before facts were kept."""
        ...


@dataclass(frozen=True)
class Commit:
    id: str
    parents: tuple[str, ...]
    author: str  # who made it here, or whoever Git says for one that isn't the swarm's
    made: Made | None  # None: by somebody else

    @property
    def ticket(self) -> int | None:
        return None if self.made is None else self.made.ticket

    @property
    def work(self) -> int | None:
        return None if self.made is None else self.made.work

    @property
    def unfinished(self) -> bool:
        return self.made is not None and self.made.unfinished


class Central:
    def __init__(
        self,
        repo: Path,
        project: str,
        main_branch: str,
        prefix: str,
        access: Access | None = None,
        limit: float | None = None,
        person: Person | None = None,
        stop: threading.Event | None = None,
        until: float | None = None,
        silence: float | None = None,
    ):
        """`project`: its address. `access`: for one on GitHub. `limit`: the seconds that each of Git's commands may
        take. `person`: who the commits are from. `stop`, `until` and `silence`: end what waits for
        the remote (git.py)."""
        self._access = access
        self._texts: dict[tuple[str, str], str | None] = {}
        self._limit = limit
        self._stop = stop
        self.noted: Callable[[Exception | None], None] = lambda _: None  # hears whether the remote has answered
        if access is not None:
            self.project = access.url
            self.git = Git(
                *(repo, access.token, access.service, access.forget, lfs.settings(access.url), limit, person, stop),
                until=until,
                silence=silence,
            )
        else:
            self.project = project
            asks = lfs.settings(project)
            self.git = Git(repo, settings=asks, limit=limit, person=person, stop=stop, until=until, silence=silence)
        self._loud = silence is not None  # as long as Git says how far it is, something comes
        self.main_branch = main_branch
        self.main = f"refs/remotes/origin/{main_branch}"
        self.prefix = prefix
        self.name = ""  # in the project, by which the facts know it
        self.facts: Facts | None = None  # without them, all that is known is in the messages
        self.before = ""  # what the name of a file begins with for people and agents, such as `web/`
        self.lock = threading.RLock()  # for its branches, and for which worktree belongs to whom
        self.fetching = threading.Lock()  # one of its own, since a service can take long to answer
        self.taken_out = False  # main isn't adopted any more, and was when it was fetched before
        self._unlocked = False

    def sync(self) -> None:
        """Fetches main. It can raise `Unreachable` and `SignInRefused`, as everything that asks the remote."""
        self.make_ready()
        with self.fetching:
            said = "--progress" if self._loud else "--quiet"
            self.reach("fetch", said, "--", self.project, f"+refs/heads/{self.main_branch}:{_COMING}")
            lfs.fetch(self, _COMING)  # main only moves once everything of it is here
            self.git.run("update-ref", "--stdin", input=f"update {self.main} {_COMING}\ndelete {_COMING}\n".encode())
            # a tag named like one of the swarm's branches would be taken for it
            tags = self.git.run("for-each-ref", "--format=%(refname)", f"refs/tags/{self.prefix}*").decode().split()
            for tag in tags:
                self.git.run("update-ref", "-d", tag)
            now, before = self.is_adopted(self.main), self.commit(_WAS_ADOPTED)
            if now and before != self.commit(self.main):
                self.git.run("update-ref", _WAS_ADOPTED, self.main)
            self.taken_out = before is not None and not now

    def make_ready(self) -> None:
        """Creates the copy, or puts it in order after a crash. It asks nobody."""
        with self.lock:
            self.git.repo.mkdir(parents=True, exist_ok=True)
            self.git.run("init", "--quiet", "--bare", "--template=")
            if not self._unlocked:
                remove_old_locks(self.git.repo)
                self._unlocked = True
            self.git.run("symbolic-ref", "HEAD", self.main)

    def newest_only(self, repo: Path) -> Central:
        """Another copy of the same project, only with the files of main as it is now."""
        there = Central(repo, self.project, self.main_branch, self.prefix, self._access, self._limit, stop=self._stop)
        repo.mkdir(parents=True)
        there.git.run("init", "--quiet", "--bare", "--template=")
        branch = f"+refs/heads/{self.main_branch}:{self.main}"
        there.reach("fetch", "--quiet", "--depth=1", "--no-tags", "--", self.project, branch)
        return there

    def reach(self, *args: str, input: bytes | None = None) -> bytes:
        """Git on the remote. No answer is something else than a refusal."""
        try:
            answer = self.git.run(*args, input=input)
        except TookTooLong as slow:
            self.noted(wrong := Unreachable(str(slow)))
            raise wrong from None
        except GitFailed as failed:
            wrong = _meaning(str(failed), self._access, self.project)
            if wrong is None:
                if self._access is None or _answers(str(failed)):  # a no is an answer too
                    self.noted(None)
                raise
            self.noted(wrong)
            raise wrong from None
        except (Unreachable, SignInRefused) as error:  # there is no token
            self.noted(error)
            raise
        self.noted(None)
        return answer

    # ---- the branches there -----------------------------------------------------------------------------------------

    def there(self, branch: str) -> str | None:
        """The commit that it's at on the remote."""
        said = self.reach("ls-remote", "--", self.project, _ref(branch)).decode()
        found = [line.split("\t") for line in said.splitlines()]
        return next((commit for commit, name in found if name == _ref(branch)), None)

    def move(self, branch: str, to: str | None, expected: str | None) -> bool:
        """The remote itself compares the branch with `expected`, in the moment in which it moves. It can be done again.

        False: it's at another commit there, which stays. Raises `GitFailed` when it's refused for another reason."""
        lease = f"--force-with-lease={_ref(branch)}:{expected or ''}"
        try:
            self.reach("push", "--quiet", lease, "--", self.project, f"{to or ''}:{_ref(branch)}")
        except GitFailed:
            there = self.there(branch)
            if there == to:
                return True
            if there == expected:
                raise
            return False
        return True

    def land(self, commit: str, tested: str) -> Blocked | None:
        """Main becomes this commit on the remote, but only while it's still what the commit was tested with. It can be
        done again. What Git LFS keeps of it is there before main is."""
        try:
            lfs.push(self, commit)
            if self.move(self.main_branch, commit, tested):
                return None
        except GitFailed as failed:
            return Blocked(in_one_line(str(failed)), refused=True)
        self.sync()
        if self.has(self.main, commit):  # it's done, and somebody else's commits came right after it
            return None
        return Blocked(f"{self.main_branch} isn't at {tested} any more")

    def epic(self, epic: int) -> str:
        return f"refs/heads/{self.prefix}epic-{epic}"

    def task(self, task: int) -> str:
        return f"refs/heads/{self.prefix}task-{task}"

    def short(self, ref: str) -> str:
        """Conflict marks have the name that Git was given."""
        return ref.removeprefix("refs/heads/")

    def commit(self, ref: str) -> str | None:
        found = self.git.run("rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}", ok=(0, 1, 128))
        return found.decode().strip() or None

    def tree(self, commit: str) -> str:
        return self.git.run("rev-parse", "--verify", f"{commit}^{{tree}}").decode().strip()

    def contains(self, commit: str, older: str) -> bool:
        count = self.git.run("rev-list", "--count", "--max-count=1", older, f"^{commit}")
        return count.strip() == b"0"

    def has(self, commit: str, older: str) -> bool:
        """The same for a commit that can be gone: Git removes what no branch has."""
        return self.commit(older) is not None and self.contains(commit, older)

    def keep(self, epic: int, commit: str) -> None:
        """Until the epic ends, whatever happens to the branches. For what is saved outside of Git and used later."""
        self.git.run("update-ref", f"{_KEPT}{epic}/{commit}", commit)

    def kept(self, epic: int) -> list[str]:
        return self.git.run("for-each-ref", "--format=%(objectname)", f"{_KEPT}{epic}/").decode().split()

    def drop_kept(self, epic: int) -> None:
        for ref in self.git.run("for-each-ref", "--format=%(refname)", f"{_KEPT}{epic}/").decode().split():
            self.git.run("update-ref", "-d", ref)

    def parents(self, commit: str) -> tuple[str, ...]:
        return tuple(self.git.run("log", "-1", "--format=%P", commit).decode().split())

    def commits(self, since: str, until: str) -> list[Commit]:
        """The newest first, and of a merge only the side it was made on."""
        return self._logged("--first-parent", until, f"^{since}")

    def of_branches(self) -> list[Commit]:
        """All that main doesn't have of the swarm's branches, and of what it keeps beside them."""
        found = self.git.run("for-each-ref", "--format=%(refname)", f"refs/heads/{self.prefix}*", "refs/swarm/")
        main = [] if self.commit(self.main) is None else [f"^{self.main}"]
        return self._logged(*found.decode().split(), *main) if found.strip() else []

    def about(self, commit: str) -> Commit:
        return self._logged("--max-count=1", commit)[0]

    def _logged(self, *which: str) -> list[Commit]:
        """What the facts say counts. The lines in a message are all there is of commits from before."""
        lines = "%x00".join(f"%(trailers:key={key},valueonly,separator=%x20)" for key in _LINES)
        fixes = f"%(trailers:key={_FIX},valueonly,separator=%x01)"
        log = self.git.run("log", f"--format=%H%x00%P%x00%an%x00{lines}%x00{fixes}", *which, "--")
        rows = [line.split("\0") for line in log.decode(errors="replace").split("\n") if line]
        known = dict[str, Made]() if self.facts is None else dict(self.facts.of(self.name, [row[0] for row in rows]))
        found: list[Commit] = []
        for id, parents, name, ticket, work, unfinished, employee, said in rows:
            made, author = known.get(id), name or "somebody"
            if made is not None:
                author = made.employee or "swarm"
            elif ticket.isdecimal():
                its = tuple(fix for fix in said.split("\1") if fix)
                author = employee or author
                by = None if author == "swarm" else author
                made = Made(int(ticket), int(work) if work.isdecimal() else None, by, bool(unfinished), its)
            found.append(Commit(id, tuple(parents.split()), author, made))
        return found

    def fixes(self, since: str, until: str) -> list[str]:
        """What CI put right in these commits, the first one first."""
        found = reversed(self.commits(since, until))
        return [fix for one in found if one.made is not None for fix in one.made.fixes]

    def changed(self, before: str, after: str) -> list[str]:
        return names(self.git.run("diff-tree", "-r", "-z", "--no-renames", "--name-only", before, after))

    def common(self, one: str, other: str) -> str:
        """The newest commit that both have."""
        return self.git.run("merge-base", one, other).decode().strip()

    def diff(self, before: str, after: str, files: Sequence[str]) -> str:
        """How these files differ, for people and agents. `files`: their names as Git has them."""
        if not files:
            return ""
        paths = [f":(top,literal){name}" for name in files]
        options = ["--no-color", "--no-ext-diff", "--no-textconv", "--no-renames"]
        if self.before:
            options += [f"--src-prefix=a/{self.before}", f"--dst-prefix=b/{self.before}"]
        return self.git.run("diff", *options, before, after, "--", *paths).decode(errors="replace")

    def titles(self, since: str, until: str) -> tuple[str, ...]:
        """Of the commits in between, the oldest first."""
        log = self.git.run("log", "--reverse", "--no-merges", "--format=%s", until, f"^{since}", "--")
        return tuple(log.decode(errors="replace").splitlines())

    def author(self, commit: str) -> str:
        return self.about(commit).author

    def links(self, tree: str) -> set[str]:
        """The folders in it that are repositories of their own."""
        entries = (one.partition("\t") for one in names(self.git.run("ls-tree", "-r", "-z", "--full-tree", tree)))
        return {name for about, _, name in entries if about.startswith(LINK)}

    def merge_trees(self, ours: str, theirs: str, base: str | None = None) -> tuple[str, tuple[str, ...]]:
        """The merged tree and the files with conflicts, which have both sides in them.

        `base`: what both are compared with, when it isn't the newest commit that they share.
        """
        options = ["--write-tree", "-z", "--name-only", "--no-messages"]
        if base is not None:
            options.append(f"--merge-base={base}")
        attributes = ours if lfs.uses_lfs(self, ours) else None
        tree, *conflicts = names(self.git.run("merge-tree", *options, ours, theirs, ok=(0, 1), attributes=attributes))
        return tree, tuple(conflicts)

    def with_files(self, tree: str, solution: str, files: tuple[str, ...]) -> str:
        """The tree with these files as they are in the solution, which can also be that they are gone. Their names are
        those for people."""
        wanted = [name for name in self.changed(tree, solution) if self.shown(name) in files]
        if not wanted:
            return tree
        with tempfile.TemporaryDirectory(prefix="swarm-cafe-") as folder:
            index = Path(folder) / "index"
            self.git.run("read-tree", tree, index=index)
            for name in wanted:
                entry = self.git.run("ls-tree", "-z", "--full-tree", solution, "--", f":(top,literal){name}")
                gone = f"0 {NOTHING}\t{name}\0".encode(errors="surrogateescape")
                # an entry is `<mode> <type> <id>\t<name>`
                self.git.run("update-index", "-z", "--index-info", index=index, input=gone + entry)
            return self.git.run("write-tree", index=index).decode().strip()

    def shown(self, name: str) -> str:
        """The name of a file for people and agents, also of whose repository it is when there are several."""
        return shown(self.before + name)

    def message(self, commit: str) -> str:
        """With the lines at its end."""
        return self.git.run("log", "-1", "--format=%B", commit).decode(errors="replace").strip() + "\n"

    def text(self, commit: str, name: str) -> str | None:
        """A small file of a commit or a tree. None: it isn't there. In a commit it never changes, and the files
        with the gates are asked for again and again, so what was read is remembered."""
        with contextlib.suppress(KeyError):
            return self._texts[commit, name]
        found = self.git.run("rev-parse", "--verify", "--quiet", f"{commit}:{name}", ok=(0, 1, 128)).decode().strip()
        text = self.git.run("cat-file", "blob", found).decode(errors="replace") if found else None
        # one that is missing can be in a commit that isn't fetched yet
        if _WHOLE.fullmatch(commit) and (text is not None or self.commit(commit) is not None):
            if len(self._texts) >= _MOST_TEXTS:
                self._texts.clear()
            self._texts[commit, name] = text
        return text

    def is_adopted(self, tree: str) -> bool:
        """Whether this tree or commit says so itself. Any other repository shows nothing of the swarm."""
        found = self.git.run("rev-parse", "--verify", "--quiet", f"{tree}:{ADOPTED}", ok=(0, 1, 128))
        return bool(found.strip())

    def forget_adoption(self) -> None:
        """It's imported now."""
        self.git.run("update-ref", "-d", _WAS_ADOPTED)
        self.taken_out = False

    def message_of(self, tree: str, text: str, made: Made) -> str:
        """The one of a commit with this tree. Only an adopted repository has lines for people about it."""
        if self.facts is not None and not self.is_adopted(tree):
            return text.replace("\0", "").strip() + "\n"
        employee = None if self.git.person is None else made.employee
        return message_for(
            text, made.ticket, made.work, unfinished=made.unfinished, fixes=made.fixes, employee=employee
        )

    def save(self, tree: str, parents: Iterable[str], text: str, made: Made) -> str:
        """A commit of the swarm. What is known about it is saved before any branch can have it, so nothing is lost
        when a crash comes in between."""
        return self.save_as(tree, parents, self.message_of(tree, text, made), made)

    def save_as(self, tree: str, parents: Iterable[str], message: str, made: Made) -> str:
        """With exactly this message."""
        parents, now = tuple(parents), int(time.time())
        for later in count():  # in the same second, two tickets can make the same commit
            at = now + later if later else None
            commit = self.commit_tree(tree, parents, message, made.employee or "swarm", at)
            if self.facts is None or self.facts.add(self.name, commit, made):
                return commit
        raise AssertionError

    def commit_tree(
        self, tree: str, parents: Iterable[str], message: str, author: str = "swarm", at: int | None = None
    ) -> str:
        """One that nobody needs to know anything about."""
        options = [part for parent in parents for part in ("-p", parent)]
        text = message.encode(errors="replace")
        return self.git.run("commit-tree", tree, *options, input=text, author=author, at=at).decode().strip()


def _answers(said: str) -> set[int]:
    """The numbers of what a web server answered, as Git tells them."""
    return {int(number) for number in _ANSWERED.findall(said)} | {n for words, n in _IN_WORDS.items() if words in said}


def _meaning(said: str, access: Access | None, address: str) -> Unreachable | SignInRefused | None:
    """Of what Git said about a remote. None: it's a refusal, or something here is wrong."""
    answers = _answers(said)
    service = host(address) if access is None else access.service
    if _NOT_LET_IN.search(said):
        how = f"`git ls-remote {address}` has to work in a terminal of this machine, without asking you for anything"
        return SignInRefused(f"{service} doesn't let this machine in: {in_one_line(said)}. {how}")
    if 401 in answers or "Authentication failed" in said or "terminal prompts disabled" in said:
        if access is not None:
            wrong = f"{service} doesn't accept the sign-in any more"
            return SignInRefused(f"{wrong}. Sign in again with `{access.sign_in}`", access.sign_in, wrong)
        how = "Give the address for SSH, which this machine's own key is used for"
        return SignInRefused(f"{service} wants a password, which can't be asked for. {how}")
    away = any(number == 429 or number >= 500 for number in answers)
    refused = 403 in answers or not answers and _LFS_ANSWER in said
    ended = "Could not read from remote" in said and not _useful(said)  # the connection, and nobody said why
    if away or ended or refused and _LIMIT.search(said) or not answers and _NO_ANSWER.search(said):
        return Unreachable(f"{service} can't be reached: {said}")
    return None


def in_one_line(said: str) -> str:
    """What Git said, without the words that are always there."""
    return "; ".join(_useful(said)) or " ".join(said.split())


def _useful(said: str) -> list[str]:
    lines = [line.strip() for line in re.sub(r"^git \S+ failed: ", "", said).splitlines()]
    useful = [re.sub(r"^(?:fatal|error|remote): *", "", line) for line in lines if not _USELESS.match(line)]
    return list(dict.fromkeys(line.rstrip(".") for line in useful if line))


def host(address: str) -> str:
    """The machine, without a name or a password in front of it."""
    there = address.split("://", 1)[-1].split("/", 1)[0]
    return there.rsplit("@", 1)[-1].split(":", 1)[0] or address


def _ref(branch: str) -> str:
    return f"refs/heads/{branch}"


def is_address(project: str) -> bool:
    """As Git sees it: `host:path` is one too, unless a slash comes before the colon."""
    return "://" in project or ":" in project.split("/")[0]


def github_repository(project: str) -> str | None:
    """`owner/name`, when it's an address on GitHub, over HTTPS or SSH."""
    found = _ON_GITHUB.fullmatch(project)
    return found[1] if found else None


def message_for(
    text: str,
    ticket: int,
    work: int | None = None,
    *,
    unfinished: bool = False,
    fixes: Iterable[str] = (),
    employee: str | None = None,
) -> str:
    """The lines at the end are a paragraph of their own, so nothing in the text can pass for one of them.

    `fixes`: what CI put right with this commit, each in one line.
    """
    lines = [f"Swarm-Ticket: {ticket}"]
    if work is not None:
        lines.append(f"Swarm-Work: {work}")
    if unfinished:
        lines.append("Swarm-Unfinished: yes")
    if employee is not None:
        lines.append(f"Swarm-Employee: {employee}")
    lines += [f"{_FIX}: {fix}" for fix in fixes]
    return text.replace("\0", "").strip() + "\n\n" + "\n".join(lines) + "\n"


def names(out: bytes) -> list[str]:
    return [os.fsdecode(name) for name in out.split(b"\0") if name]


def matches(name: str, globs: tuple[str, ...]) -> bool:
    """A glob that names a folder means everything in it."""
    path = PurePosixPath(name)
    return any(one.full_match(glob.strip("/")) for glob in globs for one in (path, *path.parents[:-1]))


def shown(name: str) -> str:
    """For people and agents. A line break or bytes that are no text are written as in Python."""
    return name if name.isprintable() else repr(name)
