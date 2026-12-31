"""A GitHub on this machine: a web server that answers what `github_api.py` asks, with a real repository behind it.

What it says was seen on the real one, where that was tried. Its pages are short, so whoever reads only the first page
misses something.
"""

import hashlib
import json
import re
import socket
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Literal, Self
from urllib.parse import parse_qs, unquote, urlencode, urlsplit

import jwt
from cryptography.hazmat.primitives.asymmetric.rsa import RSAPrivateKey, generate_private_key
from cryptography.hazmat.primitives.serialization import Encoding, NoEncryption, PrivateFormat

from swarm_cafe.connectors.merge_requests import SomebodyPushed, Unreachable
from swarm_cafe.repo.git import Git, GitFailed
from tests.support import git_over_http

PAGE = 2
MOVED = "Base branch was modified. Review and try the merge again."
VIOLATED = "Repository rule violations found\n\n"
NOT_ALLOWED = {
    "merge": "Merge commits are not allowed on this repository.",
    "squash": "Squash merges are not allowed on this repository.",
    "rebase": "Rebase merges are not allowed on this repository.",
}
LIMIT = "API rate limit exceeded for installation ID 1."
HIDDEN = "Resource not accessible by integration"
BUSY = "This workflow is already running"
NOTHING_FAILED = "This workflow run cannot be retried"
WENT_WRONG = "Something went wrong while executing your query. Please include `AD0A:4A38` when reporting this issue."
DECISIVE = ("APPROVED", "CHANGES_REQUESTED")


def nowhere() -> str:
    """An address where no GitHub answers."""
    with socket.create_server(("127.0.0.1", 0)) as there:
        return f"http://127.0.0.1:{there.getsockname()[1]}"


class Answer(Exception):
    """What it says instead of doing what was asked."""

    def __init__(self, status: int, message: str, **more: Any):
        super().__init__(message)
        self.status = status
        self.body = {"message": message, **more, "documentation_url": "https://docs.github.com/rest"}


def invalid(message: str) -> Answer:
    return Answer(422, "Validation Failed", errors=[{"resource": "PullRequest", "code": "custom", "message": message}])


@dataclass
class Asked:
    verb: str
    path: str
    status: int


@dataclass
class Request:
    number: int
    branch: str
    title: str
    text: str
    draft: bool
    head: str
    by: str
    open: bool = True
    merged_as: str | None = None
    merged_by: str | None = None
    asked: list[str] = field(default_factory=list[str])  # who was asked for a review


@dataclass
class Page:
    """A list, or an object with one in it."""

    entries: list[Any]
    key: str | None = None
    newest_first: bool = False


class FakeGitHub:
    """With one repository, and with each that `also` adds. Every one of them has all of what is below for itself."""

    def __init__(
        self, git: Git, repository: str = "acme/shop", main: str = "main", *, beside: FakeGitHub | None = None
    ):
        """`beside`: the one whose web server this one shares."""
        self.git = git
        self._first = beside or self
        self._all: list[FakeGitHub] = [self] if beside is None else beside._all
        self.repository = repository
        self.main = main
        self._known: dict[tuple[str, str], bool] = {}
        self.token = "a-token"
        self.me = "swarm-cafe-trial[bot]"  # whose token that is
        self.scopes: str | None = None  # what it says that this token may do. None: it says nothing about it
        self.withdrawn: set[str] = set()  # tokens that it doesn't take any more, whenever they end
        # what goes wrong
        self.away = False
        self.limit_reached = False
        self.fails: Answer | None = None  # what it says to everything
        self.loses_the_answer_to: str | None = None  # it does what is asked at such an address, once, and says nothing
        self.cuts_off_logs: Literal["in a chunk", "before its length"] | None = None
        self.main_moves_at_merge = False
        self.may_withdraw_approvals = True
        self.starts_jobs = True  # else a run that begins again shows no job for a moment, until `start_jobs`
        self._slow = 0.0
        self._meanwhile: tuple[str, Callable[[], object]] | None = None
        # what main requires
        self.required_checks: tuple[str, ...] = ()
        self.required_approvals = 0
        self.code_owner: str | None = None  # who has to approve too
        self.strict = False
        self.protects: str | None = None  # what else its rules say to every merge
        self.open_conversation = False  # and all of them have to be resolved
        self.dismisses_stale = False
        self.classic_protection = False  # the older kind, not a ruleset
        self.may_read_protection = True
        self.methods = {"merge", "rebase", "squash"}
        # the app that signs in there. Only one is ever made
        self.organization = True  # whether the repository's owner is one
        self.code = "c0de"  # what GitHub gives the browser for the app's key
        self.app: dict[str, Any] | None = None
        self.app_owner = repository.split("/")[0]
        self.installed = False  # for the repository
        self.refuses_tokens: Answer | None = None
        self.clock: Callable[[], datetime] = lambda: datetime.now(UTC)
        self.tokens_for: list[Any] = []  # what each token was asked for with
        self._key: RSAPrivateKey | None = None
        # what is there
        self.asked: list[Asked] = []
        self.requests: dict[int, Request] = {}
        self.before = 0  # so many pull requests there were already, which a test isn't about
        self.ci: Callable[[str], object] = lambda commit: (
            None
        )  # with every push to a pull request, and when it's opened
        self.between: Callable[[], None] = lambda: None  # once a push of the swarm has arrived, before it hears so
        self._people = {self.me: "write"}
        self._bots = {self.me}
        self._comments: list[dict[str, Any]] = []
        self._on_lines: list[dict[str, Any]] = []
        self._reviews: list[dict[str, Any]] = []
        self._events: list[dict[str, Any]] = []
        self._activity: list[dict[str, Any]] = []
        self._too_new: set[int] = set()  # requests of the swarm that it doesn't find when asked first
        self._late: list[int] = []  # requests whose branch was deleted, which their events don't say yet
        self._checks: list[dict[str, Any]] = []
        self._statuses: list[dict[str, Any]] = []
        self._runs: list[dict[str, Any]] = []
        self._logs: dict[int, str] = {}
        self._attempts: dict[int, int] = {}  # of its run, in which a job ran
        self._begins: dict[int, list[dict[str, Any]]] = {}  # runs that begin again, with the jobs they had
        if beside is not None:
            self._count = 100 + 100_000 * len(self._all)  # no ID is there twice
            self._all.append(self)
            self._lock, self.url = beside._lock, beside.url
            return
        self._count = 100
        self._lock = threading.RLock()
        self._server = ThreadingHTTPServer(("127.0.0.1", 0), self._handler())
        self._server.daemon_threads = True
        self.url = f"http://127.0.0.1:{self._server.server_address[1]}"
        serve = threading.Thread(target=self._server.serve_forever, args=(0.01,), daemon=True)
        serve.start()

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_: object) -> None:
        self._server.shutdown()
        self._server.server_close()

    # ---- what tests do ----------------------------------------------------------------------------------------------

    def also(self, git: Git, repository: str, main: str = "main") -> FakeGitHub:
        """Another repository there, with the same sign-in."""
        return FakeGitHub(git, repository, main, beside=self)

    def slow(self, seconds: float) -> None:
        """Every answer takes so long."""
        self._slow = seconds

    def meanwhile(self, asked: str, do: Callable[[], object]) -> None:
        """Once, right before such a request is dealt with. It never arrives when `do` raises `Unreachable`, and is
        refused when that raises an `Answer`.

        `asked`: the end of its verb and address, such as `PUT .*/merge`."""
        self._meanwhile = asked, do

    def person(self, login: str, permission: str = "write") -> str:
        self._people[login] = permission
        return login

    def bot(self, login: str) -> str:
        self._bots.add(login)
        return self.person(login)

    def comment(self, login: str, number: int, text: str) -> int:
        return self._say(self._comments, login, number, text)["id"]

    def on_line(self, login: str, number: int, text: str, path: str, line: int, first: int | None = None) -> int:
        """A comment on lines outside of a review, which GitHub keeps in a review of its own."""
        return self.lines_of(self.review(login, number, "COMMENTED", "", [(path, first, line, text)]))[0]

    def answer_on_line(self, login: str, to: int, text: str) -> int:
        with self._lock:
            first = next(one for one in self._on_lines if one["id"] == to)
            review = self._add_review(login, first["pull"], "COMMENTED", "")
            return self._say_on(login, first, text, review)["id"]

    def review(
        self,
        login: str,
        number: int,
        state: str,
        text: str = "",
        lines: list[tuple[str, int | None, int, str]] | None = None,
    ) -> int:
        """`lines`: a file, the first line or None, the last line, and what is said about them."""
        with self._lock:
            review = self._add_review(login, number, state, text)
            for path, first, last, said in lines or []:
                where = {"path": path, "line": last, "start_line": first, "pull_request_review_id": review}
                self._say(self._on_lines, login, number, said, **where)
            self._reviews[-1]["submitted_at"] = self._now()  # what it says about lines was written before
            return review

    def withdraw(self, login: str, review: int) -> None:
        """Dismisses it."""
        with self._lock:
            next(one for one in self._reviews if one["id"] == review)["state"] = "DISMISSED"

    def edit(self, comment: int, text: str) -> None:
        with self._lock:
            for one in (*self._comments, *self._on_lines, *self._reviews):
                if one["id"] == comment:
                    one["body"] = text

    def delete(self, comment: int) -> None:
        with self._lock:
            for there in (self._comments, self._on_lines):
                there[:] = [one for one in there if one["id"] != comment]

    def push(self, login: str, branch: str, files: dict[str, str], message: str = "By hand") -> str:
        """One commit on top of the branch."""
        with self._lock:
            old = self.at(branch)
            assert old is not None
            commit = self._commit(files, old, message)
            self._move(login, branch, commit)
        return commit

    def swarm_pushes(self, commit: str, branch: str, expected: str | None) -> None:
        """As the swarm's Git does it, with its lease."""
        if self.away:
            raise Unreachable("the connection failed")
        with self._lock:
            there = self.at(branch)
            if there != commit:
                if there != expected:
                    raise SomebodyPushed(f"{branch} isn't at {expected}")
                self._move(self.me, branch, commit)
        self.between()

    def delete_branch(self, login: str, branch: str) -> None:
        with self._lock:
            self._move(login, branch, None)

    def make_branch(self, login: str, branch: str, commit: str) -> None:
        with self._lock:
            self._move(login, branch, commit)

    def close(self, login: str, number: int) -> None:
        with self._lock:
            self._request(number).open = False
            self._happened(number, "closed", login)

    def open_by_hand(self, login: str, branch: str) -> int:
        with self._lock:
            given = {"head": branch, "title": "By hand", "body": "", "draft": False}
            return self._add_request(login, given)["number"]

    def open_again(self, login: str, number: int) -> None:
        with self._lock:
            self._request(number).open = True
            self._happened(number, "reopened", login)

    def merge_by_hand(self, login: str, number: int, method: str = "rebase") -> str:
        with self._lock:
            return self._merge(self._request(number), method, login)

    def check(
        self,
        name: str,
        commit: str,
        conclusion: str | None,
        log: str = "",
        *,
        own: bool = True,
        beside: int | None = None,
    ) -> int:
        """None: it's running. `own`: of GitHub's own CI. Each one is a job of a run of its own, or of that of the
        check `beside`."""
        with self._lock:
            if beside is not None:
                suite = next(one["check_suite"]["id"] for one in self._checks if one["id"] == beside)
            else:
                run, suite = self._new(), self._new()
                self._runs.append({"id": run, "head_sha": commit, "check_suite_id": suite, "run_attempt": 1})
            return self._add_check(name, commit, conclusion, suite, log, own)

    def ends(self, check: int, conclusion: str) -> None:
        with self._lock:
            there = next(one for one in self._checks if one["id"] == check)
            there |= {"status": "completed", "conclusion": conclusion}

    def status(self, name: str, commit: str, state: str) -> None:
        """The older kind of a check."""
        with self._lock:
            there = {"id": self._new(), "context": name, "state": state, "sha": commit}
            self._statuses.insert(0, there | {"description": f"{name} says {state}", "target_url": None})

    def checks(self, commit: str) -> dict[str, str | None]:
        return {one["name"]: one["conclusion"] for one in self._latest_checks(commit)}

    def said(self, number: int) -> list[str]:
        """All comments on it, as they are there."""
        return [one["body"] for one in (*self._comments, *self._on_lines) if one["pull"] == number]

    def under(self, comment: int) -> list[str]:
        """The answers under the first comment on some lines."""
        return [one["body"] for one in self._on_lines if one["in_reply_to_id"] == comment]

    def lines_of(self, review: int) -> list[int]:
        return [one["id"] for one in self._on_lines if one["pull_request_review_id"] == review]

    def at(self, branch: str) -> str | None:
        found = self.git.run("rev-parse", "--verify", "--quiet", f"refs/heads/{branch}", ok=(0, 1))
        return found.decode().strip() or None

    # ---- how it works -----------------------------------------------------------------------------------------------

    def _new(self) -> int:
        self._count += 1
        return self._count

    def _now(self) -> str:
        """Every time is another one."""
        at = datetime(2026, 12, 27, tzinfo=UTC) + timedelta(seconds=self._new())
        return at.isoformat().replace("+00:00", "Z")

    def _user(self, login: str) -> dict[str, Any]:
        return {"login": login, "type": "Bot" if login in self._bots else "User"}

    def _say(self, where: list[dict[str, Any]], login: str, number: int, text: str, **more: Any) -> dict[str, Any]:
        with self._lock:
            self._request(number)
            there = {"id": self._new(), "pull": number, "user": self._user(login), "body": text}
            there |= {"created_at": self._now(), "in_reply_to_id": None, **more}
            where.append(there)
            return there

    def _say_on(self, login: str, first: dict[str, Any], text: str, review: int) -> dict[str, Any]:
        where = {name: first[name] for name in ("path", "line", "start_line")}
        more = {"in_reply_to_id": first["id"], "pull_request_review_id": review}
        return self._say(self._on_lines, login, first["pull"], text, **where, **more)

    def _add_review(self, login: str, number: int, state: str, text: str) -> int:
        there = {"id": self._new(), "pull": number, "user": self._user(login), "body": text, "state": state}
        self._reviews.append(there | {"submitted_at": self._now(), "commit_id": self._request(number).head})
        return there["id"]

    def _add_check(self, name: str, commit: str, conclusion: str | None, suite: int, log: str, own: bool) -> int:
        id = self._new()
        there = {"id": id, "name": name, "head_sha": commit, "check_suite": {"id": suite}, "conclusion": conclusion}
        there |= {
            "status": "completed" if conclusion else "in_progress",
            "app": {"slug": "github-actions" if own else "x"},
        }
        about = {"title": None, "summary": None} if own else {"title": f"{name} is unhappy", "summary": "See there"}
        self._checks.append(there | {"output": about, "details_url": f"https://ci.example.com/{id}"})
        self._logs[id] = log
        self._attempts[id] = next(one["run_attempt"] for one in self._runs if one["check_suite_id"] == suite)
        return id

    def _latest_checks(self, commit: str) -> list[dict[str, Any]]:
        latest = {(one["check_suite"]["id"], one["name"]): one for one in self._checks if one["head_sha"] == commit}
        return list(latest.values())

    def _happened(self, number: int, event: str, login: str) -> None:
        there = {"id": self._new(), "event": event, "actor": self._user(login), "created_at": self._now()}
        self._events.append(there | {"pull": number})

    def _request(self, number: int) -> Request:
        there = self.requests.get(number)
        if there is None:
            raise Answer(404, "Not Found")
        if there.open:
            refs = [f"refs/heads/{branch}" for branch in (there.branch, self.main)]
            found = self.git.run("for-each-ref", "--format=%(refname) %(objectname)", *refs).decode().split()
            at = dict(zip(found[::2], found[1::2], strict=True))  # both at once, since every list asks for them
            there.head = at.get(refs[0]) or there.head
            if there.merged_as is None and self._has(at[refs[1]], there.head):  # main got it by a push
                self._merged(there, there.head, self.me)
        return there

    def _move(self, login: str, branch: str, commit: str | None) -> None:
        old = self.at(branch)
        for one in self.requests.values():
            self._request(one.number)
        ref = f"refs/heads/{branch}"
        self.git.run("update-ref", *([ref, commit] if commit else ["-d", ref]))
        self._has_moved(login, branch, old, commit)

    def _has_moved(self, login: str, branch: str, old: str | None, commit: str | None) -> None:
        ref = f"refs/heads/{branch}"
        kind = "branch_deletion" if commit is None else "branch_creation" if old is None else "push"
        if kind == "push" and not self._contains(commit or "", old or ""):
            kind = "force_push"
        there = {"id": self._new(), "ref": ref, "before": old or "0" * 40, "after": commit or "0" * 40}
        self._activity.append(there | {"activity_type": kind, "actor": self._user(login), "timestamp": self._now()})
        for one in self.requests.values():
            if one.branch == branch and not one.open and commit is None:
                self._happened(one.number, "head_ref_deleted", login)
            if one.branch != branch or not one.open:
                continue
            if commit is not None:
                self._request(one.number)
                self._starts_ci(one)
            if commit is None:
                one.open = False
                self._happened(one.number, "closed", login)
                self._late.append(one.number)
            elif self.dismisses_stale:
                for review in self._reviews:
                    if review["pull"] == one.number and review["state"] == "APPROVED":
                        review["state"] = "DISMISSED"

    def _contains(self, commit: str, older: str) -> bool:
        return self.git.run("rev-list", "--count", "--max-count=1", older, f"^{commit}").strip() == b"0"

    def _has(self, commit: str, older: str) -> bool:
        """The same between the names of two commits, for which it never changes."""
        if (commit, older) not in self._known:
            self._known[commit, older] = self._contains(commit, older)
        return self._known[commit, older]

    def _commit(self, files: dict[str, str], parent: str, message: str) -> str:
        index = self.git.repo / "index-of-somebody"
        self.git.run("read-tree", parent, index=index)
        for name, text in files.items():
            blob = self._git("hash-object", "-w", "--stdin", input=text)
            self.git.run("update-index", "--add", "--cacheinfo", f"100644,{blob},{name}", index=index)
        tree = self.git.run("write-tree", index=index).decode().strip()
        return self._git("commit-tree", tree, "-p", parent, input=message)

    def _git(self, *args: str, input: str = "") -> str:
        return self.git.run(*args, input=input.encode(), author="somebody").decode().strip()

    def _starts_ci(self, there: Request) -> None:
        """Also for a commit that has passed before."""
        if there.open:
            self.ci(there.head)

    # ---- a merge ----------------------------------------------------------------------------------------------------

    def _merge(self, there: Request, method: str, login: str, sha: str | None = None, message: str = "") -> str:
        if there.merged_as is not None:
            return there.merged_as
        if self.main_moves_at_merge:
            self.main_moves_at_merge = False
            self._move("somebody", self.main, self._commit({"moved.txt": "moved\n"}, self.main, "Main moves"))
            if self.strict:
                raise Answer(405, MOVED)
        if not there.open:
            raise Answer(405, "Pull Request is not mergeable")
        if there.draft:
            raise Answer(405, "Pull Request is still a draft")
        if sha is not None and sha != there.head:
            raise Answer(409, "Head branch was modified. Review and try the merge again.")
        if method not in self.methods:
            raise Answer(405, NOT_ALLOWED[method])
        self._allows(there)
        landed = self._landing(there, method, message)
        self._move(login, self.main, landed)
        self._merged(there, landed, login)
        return landed

    def _allows(self, there: Request) -> None:
        """It names everything that is wrong at once. No check counts for a branch that is behind main."""
        wrong: list[str] = []
        if self._decision(there) not in (None, "APPROVED"):
            how = "approving review is required by reviewers with write access."
            wrong.append(f"At least {self.required_approvals} {how}")
        passed = {name for name, how in self.checks(there.head).items() if how in ("success", "neutral", "skipped")}
        if self.strict and not self._contains(there.head, self.main):
            passed.clear()
        missing = [name for name in self.required_checks if name not in passed]
        if len(missing) == 1:
            wrong.append(f'Required status check "{missing[0]}" is expected.')
        elif missing:
            wrong.append(f"{len(missing)} of {len(self.required_checks)} required status checks are expected.")
        if self.protects is not None:
            wrong.append(self.protects)
        if self.open_conversation:
            wrong.append("A conversation must be resolved before this pull request can be merged.")
        if wrong:
            raise Answer(405, VIOLATED + "".join(f"{one}\n\n" for one in wrong))

    def _landing(self, there: Request, method: str, message: str) -> str:
        """What main becomes. After a rebase, the commits are always other ones."""
        main, head = self._git("rev-parse", self.main), there.head
        if method != "rebase":
            parents = ["-p", main] if method == "squash" else ["-p", main, "-p", head]
            return self._git("commit-tree", self._both(main, head), *parents, input=message or there.title)
        listed = self._git("rev-list", "--reverse", "--parents", f"{main}..{head}").splitlines()
        for commit, *parents in map(str.split, listed):
            if len(parents) != 1:
                raise Answer(405, "This branch can't be rebased")
            text = self._git("log", "-1", "--format=%B", commit) + "\n\nLanded-By: GitHub"
            main = self._git("commit-tree", self._both(main, commit, parents[0]), "-p", main, input=text)
        return main

    def _both(self, main: str, theirs: str, base: str | None = None) -> str:
        options = [f"--merge-base={base}"] if base else []
        try:
            return self._git("merge-tree", "--write-tree", *options, main, theirs).splitlines()[0]
        except GitFailed:
            raise Answer(405, "Pull Request is not mergeable") from None

    def _merged(self, there: Request, commit: str, login: str) -> None:
        there.open, there.merged_as, there.merged_by = False, commit, login
        self._happened(there.number, "merged", login)
        self._happened(there.number, "closed", login)

    def _decision(self, there: Request) -> str | None:
        if not self.required_approvals:
            return None
        latest = {
            one["user"]["login"]: one["state"]
            for one in self._reviews
            if one["pull"] == there.number and one["state"] in DECISIVE and self._writes(one["user"]["login"])
        }
        if "CHANGES_REQUESTED" in latest.values():
            return "CHANGES_REQUESTED"
        enough = len(latest) >= self.required_approvals and (self.code_owner is None or self.code_owner in latest)
        return "APPROVED" if enough else "REVIEW_REQUIRED"

    def _writes(self, login: str) -> bool:
        return self._people.get(login) in ("admin", "write")

    # ---- what it's asked --------------------------------------------------------------------------------------------

    def _answer(self, verb: str, path: str, asked: dict[str, str], given: dict[str, Any]) -> Any:
        there = path.removeprefix(f"/repos/{self.repository}")
        if path == "/graphql":
            return (self._update_refs if "updateRefs" in given["query"] else self._graphql)(given["variables"])
        if there == path:
            raise Answer(404, "Not Found")
        for known, pattern, answer in _ANSWERS:
            if known == verb and (found := re.fullmatch(pattern, there)):
                self._finds(there)
                words = [int(one) if one.isdigit() and len(one) < 40 else unquote(one) for one in found.groups()]
                return answer(self, *words, **({"asked": asked} if verb == "GET" else {"given": given}))
        raise Answer(404, "Not Found")

    def _finds(self, there: str) -> None:
        """The real one was seen to say so right after it had opened a pull request."""
        about = re.match(r"/(?:pulls|issues)/(\d+)", there)
        if about and int(about[1]) in self._too_new:
            self._too_new.remove(int(about[1]))
            raise Answer(404, "Not Found")

    def _graphql(self, given: dict[str, Any]) -> Any:
        number = given["number"]
        if number not in self.requests:
            said = f"Could not resolve to a PullRequest with the number of {number}."
            raise Answer(200, "", errors=[{"type": "NOT_FOUND", "message": said}])
        there = self._request(number)
        found = {"reviewDecision": self._decision(there), "headRefOid": there.head}
        return {"data": {"repository": {"pullRequest": found}}}

    def _update_refs(self, given: dict[str, Any]) -> Any:
        """The real one gives no reason for a refusal, and it looks like a mistake of its own."""
        assert given["repository"] == f"id-of-{self.repository}" and given["after"] == "0" * 40
        branch = given["name"].removeprefix("refs/heads/")
        if self.at(branch) != given["before"]:
            raise Answer(200, "", errors=[{"message": WENT_WRONG}])
        self._move(self.me, branch, None)
        return {"data": {"updateRefs": {"clientMutationId": None}}}

    def _shown(self, there: Request, *, listed: bool = False) -> dict[str, Any]:
        shown: dict[str, Any] = {"number": there.number, "title": there.title, "body": there.text or None}
        shown |= {"state": "open" if there.open else "closed", "draft": there.draft}
        shown |= {"head": {"ref": there.branch, "sha": there.head}, "base": {"ref": self.main}}
        shown |= {"merge_commit_sha": there.merged_as, "user": self._user(there.by)}
        if not listed:  # a list leaves these out
            by = self._user(there.merged_by) if there.merged_by else None
            shown |= {"merged": there.merged_as is not None, "merged_by": by}
        return shown

    def _repository(self, asked: dict[str, str]) -> Any:
        names = {"merge": "allow_merge_commit", "rebase": "allow_rebase_merge", "squash": "allow_squash_merge"}
        about: dict[str, Any] = {"full_name": self.repository, "node_id": f"id-of-{self.repository}"}
        about["permissions"] = {"pull": True, "push": self._writes(self.me)}
        return {**about, **{name: how in self.methods for how, name in names.items()}}

    def _pulls(self, asked: dict[str, str]) -> Any:
        branch = asked["head"].partition(":")[2]
        found = [self._request(one.number) for one in self.requests.values() if one.branch == branch]
        return Page([self._shown(one, listed=True) for one in found if asked["state"] == "all" or one.open])

    def _pull(self, number: int, asked: dict[str, str]) -> Any:
        return self._shown(self._request(number))

    def _create(self, given: dict[str, Any]) -> Any:
        made = self._add_request(self.me, given)
        self._too_new.add(made["number"])
        return made

    def _add_request(self, by: str, given: dict[str, Any]) -> Any:
        head = self.at(given["head"])
        if head is None:
            raise Answer(
                422, "Validation Failed", errors=[{"resource": "PullRequest", "field": "head", "code": "invalid"}]
            )
        if any(one.open and one.branch == given["head"] for one in self.requests.values()):
            raise invalid(f"A pull request already exists for {self.repository.partition('/')[0]}:{given['head']}.")
        if self._contains(self.main, head):
            raise invalid(f"No commits between {self.main} and {given['head']}")
        number = max(self.requests, default=self.before) + 1
        self.requests[number] = Request(number, given["head"], given["title"], given["body"], given["draft"], head, by)
        self._starts_ci(self.requests[number])
        return self._shown(self.requests[number])

    def _edit(self, number: int, given: dict[str, Any]) -> Any:
        there = self._request(number)
        there.title, there.text = given.get("title", there.title), given.get("body", there.text)
        if given.get("state") == "closed" and there.open:
            there.open = False
            self._happened(number, "closed", self.me)
        if given.get("state") == "open" and not there.open:
            now = self.at(there.branch)
            if now is None:
                raise invalid(f"state cannot be changed. The {there.branch} branch has been deleted.")
            if now != there.head:
                raise invalid(f"state cannot be changed. The {there.branch} branch was force-pushed or recreated.")
            if any(one.open and one.branch == there.branch for one in self.requests.values()):
                raise invalid(f"state cannot be changed. There is already an open pull request from {there.branch}.")
            there.open = True
            self._happened(number, "reopened", self.me)
            self._starts_ci(there)
        return self._shown(there)

    def _put_merge(self, number: int, given: dict[str, Any]) -> Any:
        message = "\n\n".join(filter(None, (given.get("commit_title"), given.get("commit_message"))))
        landed = self._merge(self._request(number), given["merge_method"], self.me, given["sha"], message)
        return {"sha": landed, "merged": True, "message": "Pull Request successfully merged"}

    def _listed(self, where: list[dict[str, Any]], number: int) -> Any:
        self._request(number)
        return Page(
            [{name: value for name, value in one.items() if name != "pull"} for one in where if one["pull"] == number]
        )

    def _events_of(self, number: int, asked: dict[str, str]) -> Any:
        """That a branch was deleted comes a moment later than that this has closed the request."""
        found = self._listed(self._events, number)
        if number in self._late and int(asked.get("page", 1)) * PAGE >= len(found.entries):  # the last page
            self._late.remove(number)
            deleted = next(one for one in reversed(self._events) if one["pull"] == number and one["event"] == "closed")
            self._happened(number, "head_ref_deleted", deleted["actor"]["login"])
        return found

    def _post_comment(self, number: int, given: dict[str, Any]) -> Any:
        return self._say(self._comments, self.me, number, given["body"])

    def _post_answer(self, number: int, first: int, given: dict[str, Any]) -> Any:
        there = next((one for one in self._on_lines if one["id"] == first and one["pull"] == number), None)
        if there is None or there["in_reply_to_id"] is not None:
            raise Answer(404, "Not Found")
        return self._say_on(self.me, there, given["body"], self._add_review(self.me, number, "COMMENTED", ""))

    def _dismiss(self, number: int, review: int, given: dict[str, Any]) -> Any:
        if not self.may_withdraw_approvals:
            raise Answer(403, HIDDEN)
        there = next(one for one in self._reviews if one["id"] == review)
        if there["state"] not in DECISIVE:
            raise Answer(422, "Validation Failed", errors=["Can not dismiss a dismissed pull request review"])
        there["state"] = "DISMISSED"
        return there

    def _ask_for_review(self, number: int, given: dict[str, Any]) -> Any:
        for login in given["reviewers"]:
            if not self._writes(login):
                who = "One or more of the users or teams you specified is not a collaborator"
                about = f"Reviews may only be requested from collaborators. {who} of the {self.repository} repository."
                raise Answer(422, about)
        self._request(number).asked += given["reviewers"]
        return self._shown(self._request(number))

    def _permission(self, login: str, asked: dict[str, str]) -> Any:
        if login not in self._people:
            raise Answer(404, f"{login} is not a user")
        return {"permission": self._people[login], "user": self._user(login)}

    def _ref(self, branch: str, asked: dict[str, str]) -> Any:
        at = self.at(branch)
        if at is None:
            raise Answer(404, "Not Found")
        return {"ref": f"refs/heads/{branch}", "object": {"type": "commit", "sha": at}}

    def _git_commit(self, commit: str, asked: dict[str, str]) -> Any:
        return {"sha": commit, "message": self._git("log", "-1", "--format=%B", commit)}

    def _compare(self, ours: str, theirs: str, asked: dict[str, str]) -> Any:
        found: list[Any] = []
        for one in (ours, theirs):
            if self.git.run("rev-parse", "--verify", "--quiet", f"{one}^{{commit}}", ok=(0, 1, 128)).strip() == b"":
                raise Answer(404, "Not Found")
        for commit in self._git("rev-list", "--reverse", f"{ours}..{theirs}").split():
            name, _, message = self._git("log", "-1", "--format=%an%n%B", commit).partition("\n")
            found.append({"sha": commit, "author": None, "commit": {"message": message, "author": {"name": name}}})
        return Page(found, "commits")

    def _activities(self, asked: dict[str, str]) -> Any:
        return Page([one for one in reversed(self._activity) if one["ref"] == asked["ref"]])

    def _check_runs(self, commit: str, asked: dict[str, str]) -> Any:
        return Page(self._latest_checks(commit), "check_runs")

    def _status_of(self, commit: str, asked: dict[str, str]) -> Any:
        found: dict[str, Any] = {}
        for one in self._statuses:
            if one["sha"] == commit:
                found.setdefault(one["context"], one)
        return Page(list(found.values()), "statuses")

    def _workflow_runs(self, asked: dict[str, str]) -> Any:
        found = [self._shown_run(run) for run in self._runs if run["head_sha"] == asked["head_sha"]]
        return Page([run for run in found if run is not None], "workflow_runs")

    def _run(self, run: int, asked: dict[str, str]) -> Any:
        return self._shown_run(next(one for one in self._runs if one["id"] == run))

    def _shown_run(self, run: dict[str, Any]) -> dict[str, Any] | None:
        """None: no job of it is GitHub's own."""
        if run["id"] in self._begins:
            return {**run, "status": "queued", "conclusion": None}
        jobs = [
            one for one in self._latest_checks(run["head_sha"]) if one["check_suite"]["id"] == run["check_suite_id"]
        ]
        own = [one["conclusion"] for one in jobs if one["app"]["slug"] == "github-actions"]
        if not own:
            return None
        over = None not in own
        how = "failure" if "failure" in own else own[0]
        return {**run, "status": "completed" if over else "in_progress", "conclusion": how if over else None}

    def rerun(self, check: int) -> None:
        """Somebody runs the failed jobs of its run again."""
        with self._lock:
            suite = next(one["check_suite"]["id"] for one in self._checks if one["id"] == check)
            self._rerun(next(one["id"] for one in self._runs if one["check_suite_id"] == suite), {})

    def _rerun(self, run: int, given: dict[str, Any]) -> Any:
        there = next(one for one in self._runs if one["id"] == run)
        jobs = [
            one for one in self._latest_checks(there["head_sha"]) if one["check_suite"]["id"] == there["check_suite_id"]
        ]
        if any(job["conclusion"] is None for job in jobs) or run in self._begins:
            raise Answer(403, BUSY)
        if all(job["conclusion"] != "failure" for job in jobs):
            raise Answer(403, NOTHING_FAILED)
        self._begins[run] = jobs
        self._checks = [one for one in self._checks if one["check_suite"]["id"] != there["check_suite_id"]]
        if self.starts_jobs:
            self.start_jobs()
        return {}

    def start_jobs(self) -> None:
        """Those of the runs that begin again. What had passed is shown as a new job too, which has passed already."""
        with self._lock:
            for run, jobs in self._begins.items():
                there = next(one for one in self._runs if one["id"] == run)
                there["run_attempt"] += 1
                for job in jobs:
                    how = None if job["conclusion"] == "failure" else job["conclusion"]
                    log = "" if how is None else self._logs[job["id"]]
                    self._add_check(job["name"], there["head_sha"], how, there["check_suite_id"], log, True)
            self._begins = {}

    def _job(self, job: int, asked: dict[str, str]) -> Any:
        return {"id": job, "run_attempt": self._attempts[job]}

    def _rules(self, branch: str, asked: dict[str, str]) -> Any:
        if self.classic_protection:
            return Page([])
        rules: list[Any] = [{"type": "deletion"}, {"type": "non_fast_forward"}]
        if self.required_approvals or self.dismisses_stale:
            given = {"required_approving_review_count": self.required_approvals}
            given |= {"dismiss_stale_reviews_on_push": self.dismisses_stale}
            given |= {"require_code_owner_review": self.code_owner is not None}
            rules.append({"type": "pull_request", "parameters": given})
        if self.required_checks or self.strict:
            contexts = [{"context": name, "integration_id": 15368} for name in self.required_checks]
            tests = {"strict_required_status_checks_policy": self.strict, "required_status_checks": contexts}
            rules.append({"type": "required_status_checks", "parameters": tests})
        return Page(rules)

    def _branch(self, branch: str, asked: dict[str, str]) -> Any:
        there = {"name": branch, "commit": {"sha": self.at(branch)}, "protected": True}
        return there | {"protection": {"enabled": self.classic_protection}}

    def _protection(self, branch: str, asked: dict[str, str]) -> Any:
        if not self.may_read_protection:
            raise Answer(403, HIDDEN)
        if not self.classic_protection:
            raise Answer(404, "Branch not protected")
        there: dict[str, Any] = {"required_linear_history": {"enabled": False}}
        if self.required_checks or self.strict:
            there["required_status_checks"] = {"strict": self.strict, "contexts": list(self.required_checks)}
        if self.required_approvals or self.dismisses_stale:
            reviews = {"required_approving_review_count": self.required_approvals}
            reviews |= {"require_code_owner_reviews": self.code_owner is not None}
            there["required_pull_request_reviews"] = reviews | {"dismiss_stale_reviews": self.dismisses_stale}
        return there

    # ---- apps -------------------------------------------------------------------------------------------------------

    def make_app(self) -> dict[str, Any]:
        """What its maker gets, once."""
        self._key = generate_private_key(65537, 2048)
        pem = self._key.private_bytes(Encoding.PEM, PrivateFormat.TraditionalOpenSSL, NoEncryption()).decode()
        self.app = {"id": 77, "slug": "swarm-cafe-1a2b", "client_id": "Iv23app", "owner": {"login": self.app_owner}}
        return self.app | {"pem": pem, "webhook_secret": None, "client_secret": "not-needed"}

    def _about_apps(self, http: BaseHTTPRequestHandler, path: str, given: Any) -> Any:
        """None: it's about something else."""
        if self._first is not self and path == f"/repos/{self.repository}/installation":
            return self._first._about_apps(http, f"/repos/{self._first.repository}/installation", given)
        asked, owner = f"{http.command} {path}", self.repository.split("/")[0]
        if asked == f"GET /users/{owner}":
            return {"login": owner, "type": "Organization" if self.organization else "User"}
        if path.startswith("/users/"):
            raise Answer(404, "Not Found")
        if path.startswith("/app-manifests/"):
            if asked != f"POST /app-manifests/{self.code}/conversions" or self.app is not None:
                raise Answer(404, "Not Found")
            return self.make_app()
        installation = f"GET /repos/{self.repository}/installation"
        others = re.fullmatch(r"GET /repos/[^/]+/[^/]+/installation", asked) is not None and asked != installation
        if not others and asked not in ("GET /app", installation, "POST /app/installations/9/access_tokens"):
            return None
        self._let_the_app_in(http)
        if asked == "GET /app":
            return self.app
        if others or not self.installed:
            raise Answer(404, "Not Found")
        if asked == installation:
            return {"id": 9, "app_slug": (self.app or {})["slug"]}
        if self.refuses_tokens is not None:
            raise self.refuses_tokens
        self.tokens_for.append(given)
        until = (self.clock() + timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
        return {"token": f"app-token-{len(self.tokens_for)}", "expires_at": until}

    def _let_the_app_in(self, http: BaseHTTPRequestHandler) -> None:
        if self.app is None or self._key is None:
            raise Answer(404, "Integration not found")
        kind, _, token = http.headers.get("Authorization", "").partition(" ")
        try:
            assert kind == "Bearer"
            jwt.decode(token, self._key.public_key(), algorithms=["RS256"], issuer=self.app["client_id"])
        except AssertionError, jwt.PyJWTError:
            raise Answer(401, "A JSON web token could not be decoded") from None

    # ---- the web server ---------------------------------------------------------------------------------------------

    def _handler(self) -> type[BaseHTTPRequestHandler]:
        fake = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"
            wbufsize = -1  # an answer in one piece, else each takes 40 ms longer

            def handle_any(self) -> None:
                fake._handle(self)  # pyright: ignore[reportPrivateUsage]

            do_GET = do_POST = do_PATCH = do_PUT = do_DELETE = handle_any

            def log_message(self, format: str, *args: Any) -> None:
                pass

        return Handler

    def _handle(self, http: BaseHTTPRequestHandler) -> None:
        text = http.rfile.read(int(http.headers.get("Content-Length", 0)))
        self._which(urlsplit(http.path).path, text)._deal_with(http, text)

    def _which(self, path: str, text: bytes) -> FakeGitHub:
        """The repository that is asked about. What is about none, or about an unknown one, is for the first."""
        given: dict[str, Any] = json.loads(text)["variables"] if path == "/graphql" else {}
        for one in self._all:
            name = one.repository
            if path.startswith((f"/repos/{name}/", f"/{name}.git/")) or path == f"/repos/{name}":
                return one
            if path.startswith("/logs/") and int(path.rpartition("/")[2]) in one._logs:
                return one
            if given.get("repository") == f"id-of-{name}" or f"{given.get('owner')}/{given.get('name')}" == name:
                return one
        return self

    def _deal_with(self, http: BaseHTTPRequestHandler, text: bytes) -> None:
        there = urlsplit(http.path)
        asked = {name: values[0] for name, values in parse_qs(there.query).items()}
        time.sleep(self._slow)
        if self.away:
            http.close_connection = True  # without a word
            return
        if there.path.startswith(f"/{self.repository}.git/"):
            self._answer_git(http, text)
            return
        headers: dict[str, str] = {}
        with self._lock:
            try:
                if self._meanwhile and re.search(f"{self._meanwhile[0]}$", f"{http.command} {there.path}"):
                    (_, do), self._meanwhile = self._meanwhile, None
                    do()
                if there.path.startswith("/logs/"):
                    self._send_log(http, there.path)
                    return
                about_apps = self._about_apps(http, there.path, json.loads(text or b"{}"))
                if about_apps is None:
                    self._let_in(http, there.path)
                    if self.scopes is not None:
                        headers["X-OAuth-Scopes"] = self.scopes
                if about_apps is not None:
                    status, body = (201 if http.command == "POST" else 200), about_apps
                elif found := re.fullmatch(rf"/repos/{self.repository}/actions/jobs/(\d+)/logs", there.path):
                    status, body = 302, None
                    headers["Location"] = f"{self.url}/logs/{found[1]}"
                elif (http.command, there.path) == ("GET", "/user"):  # whose token that is
                    status, body = 200, self._user(self.me)
                else:
                    body = self._answer(http.command, there.path, asked, json.loads(text or b"{}"))
                    status = 201 if http.command == "POST" and there.path != "/graphql" else 200
                    if isinstance(body, Page):
                        body = self._page(body, there.path, asked, headers)
            except Unreachable:
                http.close_connection = True
                return
            except Answer as error:
                status, body = error.status, error.body
                if error.body["message"] == LIMIT:
                    headers["X-RateLimit-Remaining"] = "0"
            lost = self.loses_the_answer_to is not None and re.search(self.loses_the_answer_to, there.path)
            if lost and http.command != "GET":
                self.loses_the_answer_to = None
                http.close_connection = True
                self.asked.append(Asked(http.command, http.path, 0))
                return
            content = b"" if body is None else json.dumps(body).encode()
            if http.command == "GET" and status == 200:
                # without its `Link`, so with the tag of a full page nobody hears that there is another one now
                headers["ETag"] = f'W/"{hashlib.sha256(content).hexdigest()}"'
                if http.headers.get("If-None-Match") == headers["ETag"]:
                    status, content = 304, b""
            self.asked.append(Asked(http.command, http.path, status))
        self._send(http, status, content, headers)

    def _answer_git(self, http: BaseHTTPRequestHandler, text: bytes) -> None:
        """It notes what a push has moved, as for one that didn't come over HTTP."""
        given, address = dict(http.headers), http.path.removeprefix(f"/{self.repository}.git")
        with self._lock:
            path = http.path.partition("?")[0]
            if self._meanwhile and re.search(f"{self._meanwhile[0]}$", f"{http.command} {path}"):
                (_, do), self._meanwhile = self._meanwhile, None
                try:
                    do()
                except Unreachable:
                    http.close_connection = True
                    return
            if git_over_http.password_in(given) not in self._good_tokens():
                self._send(http, 401, b"", {"WWW-Authenticate": 'Basic realm="GitHub"'})
                return
            before = self._heads()
            for one in self.requests.values():
                self._request(one.number)
            repository = self.git.repo
            answered = git_over_http.answer(
                repository.parent, http.command, f"/{repository.name}{address}", given, text, http.path
            )
            after = self._heads()
            for branch in before.keys() | after.keys():
                if before.get(branch) != after.get(branch):
                    self._has_moved(self.me, branch, before.get(branch), after.get(branch))
            lost = self.loses_the_answer_to is not None and re.search(self.loses_the_answer_to, path)
            if lost and before != after:
                self.loses_the_answer_to = None
                http.close_connection = True
                return
            status, headers, body = answered
        self._send(http, status, body, headers)

    def _heads(self) -> dict[str, str]:
        found = self._git("for-each-ref", "--format=%(refname:lstrip=2) %(objectname)", "refs/heads")
        return dict(line.split(" ") for line in found.splitlines())

    def _good_tokens(self) -> list[str]:
        if self._first is not self:
            return self._first._good_tokens()
        given = [self.token, *(f"app-token-{number + 1}" for number in range(len(self.tokens_for)))]
        return [token for token in given if token not in self.withdrawn]

    def _let_in(self, http: BaseHTTPRequestHandler, path: str) -> None:
        if self.fails is not None:
            raise self.fails
        if self.limit_reached:
            if path == "/graphql":
                raise Answer(200, LIMIT, errors=[{"type": "RATE_LIMITED", "message": LIMIT}])
            raise Answer(403, LIMIT)
        if http.headers.get("Authorization") not in [f"token {token}" for token in self._good_tokens()]:
            raise Answer(401, "Bad credentials")

    def _page(self, whole: Page, path: str, asked: dict[str, str], headers: dict[str, str]) -> Any:
        number, size = int(asked.get("page", 1)), min(int(asked.get("per_page", 30)), PAGE)
        entries = whole.entries[(number - 1) * size : number * size]
        if number * size < len(whole.entries):
            following = urlencode({**asked, "page": number + 1})
            headers["Link"] = f'<{self.url}{path}?{following}>; rel="next", <{self.url}{path}?page=9>; rel="last"'
        return {"total_count": len(whole.entries), whole.key: entries} if whole.key else entries

    def _send_log(self, http: BaseHTTPRequestHandler, path: str) -> None:
        """The real one keeps them elsewhere, and refuses whoever comes with a sign-in for GitHub."""
        if http.headers.get("Authorization"):
            self._send(http, 400, b"", {})
            return
        log = self._logs[int(path.rpartition("/")[2])].encode()
        if self.cuts_off_logs is None:
            self._send(http, 200, log, {})
            return
        chunked, more = self.cuts_off_logs == "in a chunk", len(log) + 100
        http.send_response(200)
        http.send_header(*(("Transfer-Encoding", "chunked") if chunked else ("Content-Length", str(more))))
        http.end_headers()
        http.wfile.write((f"{more:x}\r\n".encode() if chunked else b"") + log)
        http.close_connection = True

    def _send(self, http: BaseHTTPRequestHandler, status: int, content: bytes, headers: dict[str, str]) -> None:
        http.send_response(status)
        for name, value in headers.items():
            http.send_header(name, value)
        http.send_header("Content-Length", str(len(content)))
        http.end_headers()
        http.wfile.write(content)


_N, _NAME, _SHA = r"(\d+)", r"(.+)", r"([0-9a-f]{40})"
_F = FakeGitHub
# pyright: reportPrivateUsage=false
_ANSWERS: list[tuple[str, str, Callable[..., Any]]] = [
    ("GET", "", _F._repository),
    ("GET", "/pulls", _F._pulls),
    ("POST", "/pulls", _F._create),
    ("GET", f"/pulls/{_N}", _F._pull),
    ("PATCH", f"/pulls/{_N}", _F._edit),
    ("PUT", f"/pulls/{_N}/merge", _F._put_merge),
    ("GET", f"/issues/{_N}/comments", lambda self, number, asked: self._listed(self._comments, number)),
    ("POST", f"/issues/{_N}/comments", _F._post_comment),
    ("GET", f"/issues/{_N}/events", _F._events_of),
    ("GET", f"/pulls/{_N}/comments", lambda self, number, asked: self._listed(self._on_lines, number)),
    ("POST", f"/pulls/{_N}/comments/{_N}/replies", _F._post_answer),
    ("GET", f"/pulls/{_N}/reviews", lambda self, number, asked: self._listed(self._reviews, number)),
    ("PUT", f"/pulls/{_N}/reviews/{_N}/dismissals", _F._dismiss),
    ("POST", f"/pulls/{_N}/requested_reviewers", _F._ask_for_review),
    ("GET", f"/collaborators/{_NAME}/permission", _F._permission),
    ("GET", f"/git/ref/heads/{_NAME}", _F._ref),
    ("GET", f"/git/commits/{_SHA}", _F._git_commit),
    ("GET", rf"/compare/{_NAME}\.\.\.{_NAME}", _F._compare),
    ("GET", "/activity", _F._activities),
    ("GET", f"/commits/{_SHA}/check-runs", _F._check_runs),
    ("GET", f"/commits/{_SHA}/status", _F._status_of),
    ("GET", "/actions/runs", _F._workflow_runs),
    ("GET", f"/actions/runs/{_N}", _F._run),
    ("POST", f"/actions/runs/{_N}/rerun-failed-jobs", _F._rerun),
    ("GET", f"/actions/jobs/{_N}", _F._job),
    ("GET", f"/rules/branches/{_NAME}", _F._rules),
    ("GET", f"/branches/{_NAME}/protection", _F._protection),
    ("GET", f"/branches/{_NAME}", _F._branch),
]
