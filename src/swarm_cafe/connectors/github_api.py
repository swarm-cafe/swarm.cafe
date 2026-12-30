"""All that the swarm asks GitHub, and what its answers mean. github.py decides what to do with them.

A list is always read to its last page. What was read before is asked for again with its ETag: when nothing is new,
that costs nothing of what GitHub allows in an hour. Only a last page that is full is asked for without it, since its
content stays the same when another page follows.
"""

import re
import threading
import time
from collections import OrderedDict
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime
from http.client import HTTPException
from typing import Any, Literal, cast, override
from urllib.error import HTTPError
from urllib.parse import quote, urlencode
from urllib.request import urlopen

from github import Auth, Github, GithubException

from swarm_cafe.connectors.merge_requests import Needs, Refused, SignInRefused, Unreachable

ADDRESS = "https://api.github.com"
SIGN_IN = "swarmcafe login github"
TIMEOUT = 15  # seconds that GitHub may take for one answer
PAGE = 100  # entries, the most that GitHub gives at once
_NEW = 10.0  # seconds in which GitHub may still not find a pull request that was opened just before
_REMEMBERED = 1000  # answers, the ones used last
_LOG_END = 200_000  # bytes of a job's log that are kept of its end
_NEXT = re.compile(r'<([^>]+)>;\s*rel="next"')
_DECISION = """query($owner: String!, $name: String!, $number: Int!) {
  repository(owner: $owner, name: $name) { pullRequest(number: $number) { reviewDecision headRefOid } }
}"""
# REST has no way to delete a branch only while it's at a certain commit
_REMOVE = """mutation($repository: ID!, $name: GitRefname!, $before: GitObjectID!, $after: GitObjectID!) {
  updateRefs(input: {repositoryId: $repository, refUpdates: [{name: $name, beforeOid: $before, afterOid: $after}]}) {
    clientMutationId
  }
}"""
_NOTHING = "0" * 40
type Method = Literal["merge", "rebase", "squash"]
_METHODS: dict[Method, str] = {
    "merge": "allow_merge_commit",
    "rebase": "allow_rebase_merge",
    "squash": "allow_squash_merge",
}


class Denied(Refused):
    """With the number of the answer: 403, 404, 405, 409, 410 or 422."""

    def __init__(self, status: int, said: str):
        super().__init__(f"GitHub says: {said}")
        self.status = status
        self.said = said


@dataclass(frozen=True)
class Person:
    login: str
    bot: bool


NOBODY = Person("", True)  # whose account is gone


@dataclass(frozen=True)
class Pull:
    number: int
    title: str
    text: str
    open: bool
    commit: str  # the head: once it's closed, what the branch was then
    merged_as: str | None
    merged_by: str | None


@dataclass(frozen=True)
class Said:
    """A comment on the pull request, or on lines of its files."""

    id: int
    author: Person
    text: str
    at: str  # GitHub's time, which sorts as it is
    lines: str = ""
    review: int | None = None
    answers: int | None = None  # the first comment under the same lines


@dataclass(frozen=True)
class Review:
    id: int
    author: Person
    state: str
    text: str
    at: str


@dataclass(frozen=True)
class Check:
    id: str
    name: str
    state: Literal["running", "passed", "failed"]
    suite: int | None = None  # None: it's no job of GitHub's own CI
    job: int | None = None
    says: str = ""


class _Token(Auth.Auth):
    """Asked for with every request, since it can end at any time."""

    def __init__(self, token: Callable[[], str], forget: Callable[[str], None]):
        self._ask = token
        self._forget = forget
        self._own = threading.local()  # the last one that this thread got

    @property
    @override
    def token_type(self) -> str:
        return "token"

    @property
    @override
    def token(self) -> str:
        self._own.last = None
        self._own.last = self._ask()
        return self._own.last

    def another(self) -> bool:
        """Whether there is another one than the last one, which was refused."""
        last: str | None = getattr(self._own, "last", None)
        if last is None:
            return False  # there was none to refuse
        self._forget(last)
        return self._ask() != last


class _Client:
    """How GitHub is asked. Every method raises `Unreachable`, `SignInRefused` or `Denied`."""

    def __init__(self, auth: Auth.Auth | None, address: str, timeout: int, apart: float, sign_in: str):
        self._auth = auth
        self._address = address
        self._timeout = timeout
        self._apart = apart
        self._sign_in = sign_in
        self._own = threading.local()  # PyGithub's connection can't be shared by threads

    def _github(self) -> Github:
        there: Github | None = getattr(self._own, "github", None)
        if there is None:
            # its own retries are off: the swarm has its own
            options: dict[str, Any] = {"retry": None, "seconds_between_requests": None}
            options |= {"timeout": self._timeout, "seconds_between_writes": self._apart or None}
            there = self._own.github = Github(auth=self._auth, base_url=self._address, **options)
        return there

    def _ask(self, verb: str, path: str, given: dict[str, Any] | None = None) -> Any:
        return self._call(verb, path, given)[1]

    def _call(
        self, verb: str, path: str, given: dict[str, Any] | None = None, tag: str | None = None
    ) -> tuple[dict[str, Any], Any]:
        headers = {"If-None-Match": tag} if tag else {}
        try:
            return self._github().requester.requestJsonAndCheck(verb, path, headers=headers, input=given)
        except GithubException as error:
            raise self._meaning(error) from None
        except OSError as error:  # every failed connection
            raise Unreachable(f"GitHub can't be reached: {_why(error, path)}") from None
        except ValueError:
            raise Unreachable("GitHub's answer was cut off") from None

    def _meaning(self, error: GithubException) -> Exception:
        said, headers = _said(error.data), error.headers or {}
        if error.status >= 500:
            return Unreachable(f"GitHub has a problem: {error.status} {said}")
        spent = "retry-after" in headers or headers.get("x-ratelimit-remaining") == "0" or "rate limit" in said.lower()
        if error.status == 429 or error.status == 403 and spent:
            return Unreachable(f"GitHub's limit is reached: {said}")
        if error.status == 401:
            wrong = "GitHub doesn't accept the sign-in any more"
            return SignInRefused(f"{wrong}. Sign in again with `{self._sign_in}`", self._sign_in, wrong)
        return Denied(error.status, said)


def _why(error: OSError, path: str) -> str:
    """Without the address that was asked, which can have a code in it."""
    failed: object = error.args[0] if error.args else None
    return str(getattr(failed, "reason", None) or error).replace(path, "…")


class Anybody(_Client):
    """Without a sign-in."""

    def __init__(self, address: str = ADDRESS):
        super().__init__(None, address, TIMEOUT, 0, SIGN_IN)

    def is_organization(self, owner: str) -> bool:
        return self._ask("GET", f"/users/{quote(owner)}")["type"] == "Organization"

    def app_from(self, code: str) -> dict[str, Any]:
        """The app that was just made from a manifest, with its key. GitHub gives it once."""
        return self._ask("POST", f"/app-manifests/{quote(code, safe='')}/conversions")


class AppApi(_Client):
    """As an app, with its own key. That only gives tokens and says something about the app."""

    def __init__(self, client_id: str, pem: str, address: str = ADDRESS, *, sign_in: str = SIGN_IN):
        """Raises `SignInRefused` when the key is none."""
        auth = Auth.AppAuth(client_id or "-", pem or "-")
        try:
            auth.create_jwt()
        except Exception:  # of the libraries below, each has its own
            wrong = "the key for GitHub is damaged"
            raise SignInRefused(f"{wrong}. Sign in again with `{sign_in}`", sign_in, wrong) from None
        super().__init__(auth, address, TIMEOUT, 0, sign_in)

    def owner(self) -> str:
        return self._ask("GET", "/app")["owner"]["login"]

    def token(self, repository: str) -> tuple[str, datetime] | None:
        """One for this repository only, and when it ends. None: the app isn't installed for it."""
        try:
            installation = self._ask("GET", f"/repos/{repository}/installation")["id"]
            given = {"repositories": [repository.split("/")[1]]}
            made = self._ask("POST", f"/app/installations/{installation}/access_tokens", given)
        except Denied as error:
            if error.status == 404 and error.said == "Integration not found":
                wrong = "the app isn't on GitHub any more"
                how = f"Make a new one with `{self._sign_in}`"
                raise SignInRefused(f"{wrong}. {how}", self._sign_in, wrong) from None
            if error.status in (404, 422):
                return None
            raise
        return made["token"], datetime.fromisoformat(made["expires_at"])


class AccountApi(_Client):
    """Your own account, without any repository."""

    def __init__(self, token: str, address: str = ADDRESS, *, sign_in: str = SIGN_IN):
        super().__init__(Auth.Token(token), address, TIMEOUT, 0, sign_in)

    def may_change_ci(self) -> bool | None:
        """As that of `Api`. It also says whether GitHub takes the token at all."""
        return _may_change_ci(self._call("GET", "/user")[0])


def _may_change_ci(headers: dict[str, Any]) -> bool | None:
    said: str = headers.get("x-oauth-scopes", "")
    return "workflow" in said.split(", ") if said else None


class Api(_Client):
    """One repository."""

    def __init__(
        self,
        repository: str,
        token: Callable[[], str],
        address: str = ADDRESS,
        *,
        timeout: int = TIMEOUT,
        apart: float = 1.0,
        page: int = PAGE,
        sign_in: str = SIGN_IN,
        forget: Callable[[str], None] = lambda _: None,
    ):
        """`apart`: the seconds between two writes, as GitHub wants it. `page`: the entries of a full page. `sign_in`:
        the command that signs in again. `forget` hears of a token that was refused, before `token` is asked for
        another one."""
        self._token = _Token(token, forget)
        super().__init__(self._token, address, timeout, apart, sign_in)
        self._owner, self._name = repository.split("/")
        self._at = f"/repos/{repository}"
        self._page = page
        self._lock = threading.Lock()
        self._known: OrderedDict[str, tuple[str, Any, str | None]] = (
            OrderedDict()
        )  # an answer's ETag, and the next page
        # not what is about a single comment, which somebody can have deleted
        self._about = re.compile(rf"{re.escape(self._at)}/(?:pulls|issues)/(\d+)(?!\d|/comments/)")
        self._first_asked: dict[int, float] = {}  # when each pull request was asked about first

    @override
    def _call(
        self, verb: str, path: str, given: dict[str, Any] | None = None, tag: str | None = None
    ) -> tuple[dict[str, Any], Any]:
        about = self._about.match(path)
        if about is None:
            return self._with_a_token(verb, path, given, tag)
        return self._found(int(about[1]), lambda: self._with_a_token(verb, path, given, tag))

    def _found[T](self, number: int, ask: Callable[[], T]) -> T:
        """Again for a short while when GitHub doesn't find a new pull request, since then nothing has been done there.

        After a restart nobody knows how new it is, so what counts is when it was asked about first."""
        first = self._first_asked.setdefault(number, time.monotonic())
        pause = 0.1
        while True:
            try:
                return ask()
            except Denied as error:
                if error.status != 404 or time.monotonic() - first >= _NEW:
                    raise
            time.sleep(pause)
            pause = min(2 * pause, 1.0)

    def _with_a_token(
        self, verb: str, path: str, given: dict[str, Any] | None, tag: str | None
    ) -> tuple[dict[str, Any], Any]:
        """Once more with another token when one is refused, since then nothing has been done there."""
        try:
            return super()._call(verb, path, given, tag)
        except SignInRefused:
            if not self._token.another():
                raise
        return super()._call(verb, path, given, tag)

    # ---- pull requests ----------------------------------------------------------------------------------------------

    def pull(self, number: int) -> Pull:
        return _pull(self._get(f"{self._at}/pulls/{number}")[0])

    def find(self, branch: str) -> int | None:
        """The pull request of this branch: the one that is open, or else the last one."""
        found = self._list(f"{self._at}/pulls", state="all", head=f"{self._owner}:{branch}")
        numbers = [(one["state"] == "open", one["number"]) for one in found if one["head"]["ref"] == branch]
        return max(numbers)[1] if numbers else None

    def create(self, branch: str, main: str, title: str, text: str, draft: bool) -> int:
        given = {"head": branch, "base": main, "title": title, "body": text, "draft": draft}
        return self._ask("POST", f"{self._at}/pulls", given)["number"]

    def edit(self, number: int, **values: str) -> Pull:
        """`title`, `body` or `state`. Gives back what it is then."""
        return _pull(self._ask("PATCH", f"{self._at}/pulls/{number}", values))

    def merge(self, number: int, commit: str, method: Method, message: str | None) -> str:
        """What main is afterwards. `commit` has to be the head still.

        When somebody has merged it already, GitHub answers the same, so `pull` has to say who and what it was."""
        given = {"sha": commit, "merge_method": method}
        if message is not None:
            title, _, text = message.partition("\n")
            given |= {"commit_title": title, "commit_message": text.strip()}
        return self._ask("PUT", f"{self._at}/pulls/{number}/merge", given)["sha"]

    def decision(self, number: int) -> tuple[str | None, str]:
        """What GitHub says about its approvals, and for which commit. None: it needs none."""
        variables = {"owner": self._owner, "name": self._name, "number": number}
        answer = self._found(number, lambda: self._graphql(_DECISION, variables))
        there = answer["repository"]["pullRequest"]
        return there["reviewDecision"], there["headRefOid"]

    # ---- what people say there --------------------------------------------------------------------------------------

    def comments(self, number: int) -> list[Said]:
        return [
            Said(one["id"], _person(one["user"]), one["body"] or "", one["created_at"])
            for one in self._list(f"{self._at}/issues/{number}/comments")
        ]

    def on_lines(self, number: int) -> list[Said]:
        return [
            Said(
                one["id"],
                _person(one["user"]),
                one["body"] or "",
                one["created_at"],
                _lines(one),
                one.get("pull_request_review_id"),
                one.get("in_reply_to_id"),
            )
            for one in self._list(f"{self._at}/pulls/{number}/comments")
        ]

    def reviews(self, number: int) -> list[Review]:
        """The oldest first, without those that somebody is still writing."""
        return [
            Review(one["id"], _person(one["user"]), one["state"], one["body"] or "", one["submitted_at"])
            for one in self._list(f"{self._at}/pulls/{number}/reviews")
            if one["state"] != "PENDING"
        ]

    def may_write(self, login: str) -> bool:
        try:
            there = self._ask("GET", f"{self._at}/collaborators/{quote(login)}/permission")
        except Denied as error:
            if error.status == 404:
                return False  # there is no such account any more
            raise
        return there["permission"] in ("admin", "write")  # GitHub says `write` for the role `maintain` too

    def comment(self, number: int, text: str) -> int:
        return self._ask("POST", f"{self._at}/issues/{number}/comments", {"body": text})["id"]

    def answer(self, number: int, first: int, text: str) -> int:
        """Under the lines that this first comment is about."""
        return self._ask("POST", f"{self._at}/pulls/{number}/comments/{first}/replies", {"body": text})["id"]

    def dismiss(self, number: int, review: int, why: str) -> None:
        given = {"message": why, "event": "DISMISS"}
        self._ask("PUT", f"{self._at}/pulls/{number}/reviews/{review}/dismissals", given)

    def ask_for_review(self, number: int, login: str) -> None:
        self._ask("POST", f"{self._at}/pulls/{number}/requested_reviewers", {"reviewers": [login]})

    # ---- branches and commits ---------------------------------------------------------------------------------------

    def branch(self, name: str) -> str | None:
        """The commit it's at."""
        try:
            return self._get(f"{self._at}/git/ref/heads/{quote(name)}")[0]["object"]["sha"]
        except Denied as error:
            if error.status == 404:
                return None
            raise

    def remove_branch(self, name: str, commit: str) -> None:
        """Only while it's at this commit, which GitHub checks itself. Else it's `Denied`. One that is gone is fine."""
        repository = self._get(self._at)[0]["node_id"]
        given = {"repository": repository, "name": f"refs/heads/{name}", "before": commit, "after": _NOTHING}
        try:
            self._graphql(_REMOVE, given)
        except Unreachable:  # GitHub refuses it with the same words as when something is wrong there
            now = self.branch(name)
            if now == commit:
                raise
            if now is not None:
                raise Denied(409, f"{name} isn't at {commit} any more") from None

    def message(self, commit: str) -> str:
        return self._ask("GET", f"{self._at}/git/commits/{commit}")["message"]

    def added(self, ours: str, theirs: str) -> list[tuple[str, str]]:
        """The commits that only `theirs` has, the oldest first: who made each, and its title."""
        found = self._list(f"{self._at}/compare/{ours}...{theirs}", "commits")
        return [
            (
                _part(one, "author").get("login") or one["commit"]["author"]["name"],
                _title(one["commit"]["message"]),
            )
            for one in found
        ]

    def who_pushed(self, branch: str, commit: str) -> str | None:
        """The one who made the branch be at this commit, as far as GitHub knows."""
        latest, _ = self._get(f"{self._at}/activity", ref=f"refs/heads/{branch}")
        return next((_person(one["actor"]).login or None for one in latest if one["after"] == commit), None)

    def who_did(self, number: int, event: str) -> str | None:
        """The last one who did this to the pull request since it was opened last, such as `closed` or
        `head_ref_deleted`. The latter comes a moment after the former."""
        for one in reversed(self._list(f"{self._at}/issues/{number}/events")):
            if one["event"] == event:
                return _person(one["actor"]).login or None
            if one["event"] == "reopened":
                break
        return None

    # ---- the project's CI -------------------------------------------------------------------------------------------

    def checks(self, commit: str) -> list[Check]:
        runs = self._list(f"{self._at}/commits/{commit}/check-runs", "check_runs", filter="latest")
        # of a status, the first one is the latest
        said = self._list(f"{self._at}/commits/{commit}/status", "statuses")
        return [_check(one) for one in runs] + [_status(one) for one in said]

    def goes_on(self, commit: str) -> bool:
        """Whether a run of GitHub's own CI hasn't ended. It doesn't always show all of its jobs before: one that begins
        again shows none for a moment, and a job can come after others."""
        try:
            runs = self._list(f"{self._at}/actions/runs", "workflow_runs", head_sha=commit)
        except Denied:  # it isn't used there
            return False
        return any(run["status"] != "completed" for run in runs)

    def log(self, job: int) -> str:
        """The end of it. Its text is kept somewhere else, where our sign-in has no business."""
        headers, _ = self._call("GET", f"{self._at}/actions/jobs/{job}/logs")
        try:
            with urlopen(headers["location"], timeout=self._timeout) as there:
                end = b""
                while part := there.read(1 << 16):
                    end = (end + part)[-_LOG_END:]
                if there.length:  # what is missing of it. In chunks, that's an `HTTPException`
                    raise HTTPException("it was cut off")
        except HTTPError as error:
            error.close()
            if error.code >= 500:
                raise Unreachable(f"GitHub can't give the log of a job now: {error}") from None
            raise Denied(error.code, "the log of this job can't be read") from None
        except (OSError, HTTPException) as error:
            raise Unreachable(f"GitHub can't give the log of a job now: {error}") from None
        return end.decode(errors="replace")

    def run_again(self, commit: str, failed: Sequence[Check]) -> set[str] | None:
        """The failed jobs, in every run that has ended with some. GitHub refuses it while a run goes on.

        Gives back which of the `failed` checks run again now, or None when nothing does. A run that goes on can have
        been started again before, and the answer was lost, or somebody else has done it. Then its failed checks are of
        an earlier attempt, or GitHub shows none of them any more. The latter can also be a run that has nothing to do
        with the failed ones, so it only counts when no other one is refused or has to end first. A run that GitHub
        refuses to start is only an error when no other one runs again."""
        again: set[str] = set()
        started = without_failed = has_to_end = False
        refused: Denied | None = None
        for run in self._list(f"{self._at}/actions/runs", "workflow_runs", head_sha=commit):
            there = [(one.id, one.job) for one in failed if one.job and one.suite == run["check_suite_id"]]
            denied: Denied | None = None
            if run["status"] == "completed":
                if _ended(run["conclusion"]) != "failed":
                    continue
                try:
                    self._ask("POST", f"{self._at}/actions/runs/{run['id']}/rerun-failed-jobs")
                    started = True
                    again |= {id for id, _ in there}
                    continue
                except Denied as error:
                    denied = error
                    run = self._ask("GET", f"{self._at}/actions/runs/{run['id']}")
            goes_on_again = run["status"] != "completed" and run["run_attempt"] > 1
            if goes_on_again and not there:
                without_failed = True
                continue
            earlier = (
                {id for id, job in there if self._attempt(job) < run["run_attempt"]} if goes_on_again else set[str]()
            )
            if earlier:
                started = True
                again |= earlier
            else:
                refused = denied or refused
                has_to_end |= bool(there)
        if started:
            return again
        if refused is not None:
            raise refused
        return again if without_failed and not has_to_end else None

    def _attempt(self, job: int) -> int:
        """In which attempt of its run this job ran."""
        return self._ask("GET", f"{self._at}/actions/jobs/{job}")["run_attempt"]

    def may_push(self) -> bool:
        """Whether this sign-in may."""
        return bool(_part(self._get(self._at)[0], "permissions").get("push"))

    def may_change_ci(self) -> bool | None:
        """Whether this sign-in may push changes of the project's workflows. None: GitHub doesn't say, as for a token
        with rights of its own for each repository."""
        return _may_change_ci(self._call("GET", self._at)[0])

    # ---- what main requires -----------------------------------------------------------------------------------------

    def rules(self, main: str) -> object:
        """Something that is another one when the rules may have changed. Again, it costs nothing."""
        try:
            rules: list[Any] | None = self._list(f"{self._at}/rules/branches/{quote(main)}")
        except Denied:
            rules = None
        there = self._get(f"{self._at}/branches/{quote(main)}")[0]
        older: dict[str, Any] | None = None
        if _part(there, "protection").get("enabled"):
            try:
                older = self._protection(main)  # what the branch says about it leaves out the approvals
            except Denied:
                pass  # `needs` says so
        return rules, there["protected"], there.get("protection"), older

    def needs(self, main: str) -> Needs:
        """Rulesets and the older branch protection, both together."""
        repository = self._get(self._at)[0]
        methods: set[Method] = {method for method, name in _METHODS.items() if repository.get(name, True)}
        approvals, checks, up_to_date, stale = 0, list[str](), False, False
        known = all(name in repository for name in _METHODS.values())
        protected = self._get(f"{self._at}/branches/{quote(main)}")[0]["protected"]
        try:
            rules = self._list(f"{self._at}/rules/branches/{quote(main)}")
        except Denied:  # such as for a private repository without a paid plan, where nothing can be protected
            rules, known = list[Any](), known and not protected
        for rule in rules:
            given = _part(rule, "parameters")
            match rule["type"]:
                case "pull_request":
                    approvals = max(approvals, given["required_approving_review_count"])
                    stale |= given["dismiss_stale_reviews_on_push"]
                    methods &= set(given.get("allowed_merge_methods") or _METHODS)
                case "required_status_checks":
                    checks += [one["context"] for one in given["required_status_checks"]]
                    up_to_date |= given["strict_required_status_checks_policy"]
                case "required_linear_history":
                    methods.discard("merge")
                case _:
                    pass
        try:
            older = self._protection(main) if protected else {}
        except Denied as error:
            older = {}
            known = known and error.said == "Branch not protected"  # else GitHub hides it, sometimes with a 404 too
        if tests := _part(older, "required_status_checks"):
            checks += tests["contexts"]
            up_to_date |= tests["strict"]
        if reviews := _part(older, "required_pull_request_reviews"):
            approvals = max(approvals, reviews.get("required_approving_review_count", 0))
            stale |= reviews["dismiss_stale_reviews"]
        if _part(older, "required_linear_history").get("enabled"):
            methods.discard("merge")
        return Needs(approvals, tuple(dict.fromkeys(checks)), up_to_date, stale, frozenset(methods), known)

    def _protection(self, main: str) -> dict[str, Any]:
        return self._get(f"{self._at}/branches/{quote(main)}/protection")[0]

    # ---- more than one answer ---------------------------------------------------------------------------------------

    def _list(self, path: str, key: str | None = None, **parameters: str) -> list[Any]:
        """All pages. `key`: where the entries are in each."""
        found: list[Any] = []
        url: str | None = f"{path}?{urlencode({'per_page': self._page, **parameters})}"
        while url is not None:
            data, following = self._get(url)
            entries = data[key] if key else data
            found += entries
            if following is None and len(entries) >= self._page:
                with self._lock:
                    self._known.pop(url, None)
            url = following
        return found

    def _get(self, path: str, **parameters: str) -> tuple[Any, str | None]:
        """The answer, and where its next page is."""
        url = f"{path}?{urlencode(parameters)}" if parameters else path
        with self._lock:
            known = self._known.get(url)
        headers, data = self._call("GET", url, tag=known[0] if known else None)
        if known is not None and data is None:  # 304
            answer = known
        else:
            following = _NEXT.search(headers.get("link", ""))
            answer = (headers.get("etag", ""), data, following[1] if following else None)
        with self._lock:
            self._known[url] = answer
            self._known.move_to_end(url)
            while len(self._known) > _REMEMBERED:
                self._known.popitem(last=False)
        return answer[1], answer[2]

    def _graphql(self, query: str, variables: dict[str, Any]) -> Any:
        given = {"query": query, "variables": variables}
        answer = self._ask("POST", self._github().requester.graphql_url, given)
        if errors := answer.get("errors"):
            said = "; ".join(str(one.get("message")) for one in errors)
            if any(_is_limit(one) for one in errors):
                raise Unreachable(f"GitHub's limit is reached: {said}")
            if any(not one.get("type") and not _part(one, "extensions").get("code") for one in errors):
                # a refusal has a type, and a mistake in the query a code
                raise Unreachable(f"GitHub has a problem: {said}")
            raise Denied(404 if any(one.get("type") == "NOT_FOUND" for one in errors) else 422, said)
        if "data" not in answer:  # neither what was asked for nor a reason why not
            raise Unreachable(f"GitHub has a problem: {_said(answer)}")
        return answer["data"]


# ---- what is in an answer -------------------------------------------------------------------------------------------


def _said(data: Any) -> str:
    """Also what is behind a mere `Validation Failed`."""
    there = cast(dict[str, Any], data) if isinstance(data, dict) else {}
    errors: list[Any] = there.get("errors") or []
    more = [cast(dict[str, Any], one) if isinstance(one, dict) else {"message": one} for one in errors]
    parts = [there.get("message"), "; ".join(str(one.get("message") or one.get("code")) for one in more)]
    return ": ".join(str(part) for part in parts if part) or "no reason"


def _is_limit(error: dict[str, Any]) -> bool:
    """GraphQL says it in several ways, all with a 200."""
    named = error.get("type") in ("RATE_LIMITED", "RATE_LIMIT") or error.get("code") == "graphql_rate_limit"
    return named or "rate limit" in str(error.get("message")).lower()


def _part(there: dict[str, Any], name: str) -> dict[str, Any]:
    """An object in it, which can be missing or null."""
    return there.get(name) or {}


def _person(user: dict[str, Any] | None) -> Person:
    if user is None:
        return NOBODY
    return Person(user["login"], user.get("type") == "Bot" or user["login"].endswith("[bot]"))


def _pull(there: dict[str, Any]) -> Pull:
    merged = there["merged"]
    return Pull(
        there["number"],
        there["title"],
        there["body"] or "",
        there["state"] == "open",
        there["head"]["sha"],
        there["merge_commit_sha"] if merged else None,
        (_person(there.get("merged_by")).login or "somebody") if merged else None,
    )


def _lines(comment: dict[str, Any]) -> str:
    """`original_line` is where it was when the file has changed since."""
    last = comment.get("line") or comment.get("original_line")
    first = comment.get("start_line") or comment.get("original_start_line")
    if last is None:
        return comment["path"]
    return f"{comment['path']}:{first}-{last}" if first and first != last else f"{comment['path']}:{last}"


def _title(message: str) -> str:
    return message.partition("\n")[0]


def _ended(conclusion: str | None) -> Literal["running", "passed", "failed"]:
    """GitHub itself treats skipped and neutral checks as passed."""
    if conclusion is None:
        return "running"
    return "passed" if conclusion in ("success", "neutral", "skipped") else "failed"


def _check(run: dict[str, Any]) -> Check:
    own = _part(run, "app").get("slug") == "github-actions"
    says = _part(run, "output")
    return Check(
        f"run-{run['id']}",
        run["name"],
        _ended(run["conclusion"]) if run["status"] == "completed" else "running",
        run["check_suite"]["id"] if own else None,
        run["id"] if own else None,
        "\n".join(part for part in (says.get("title"), says.get("summary"), run.get("details_url")) if part),
    )


def _status(there: dict[str, Any]) -> Check:
    state = {"success": "success", "pending": None}.get(there["state"], "failure")
    says = "\n".join(part for part in (there.get("description"), there.get("target_url")) if part)
    return Check(f"status-{there['id']}", there["context"], _ended(state), says=says)
