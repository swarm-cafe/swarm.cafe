"""The accounts, and how each of them is as far as the swarm knows. Nobody is asked only to find that out, and no
sign-in is in what is shown."""

import json
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import replace
from datetime import datetime
from typing import Any, cast

from swarm_cafe.connectors.github_token import GITHUB, NO_SIGN_IN, SINCE, is_github
from swarm_cafe.connectors.merge_requests import SIGN_IN_THERE
from swarm_cafe.home import Damaged
from swarm_cafe.projects import looking
from swarm_cafe.projects.accounts import is_about
from swarm_cafe.projects.changing import content, path_of, says
from swarm_cafe.projects.commands import CLOSED
from swarm_cafe.projects.store import OUTAGE, AccountRefused, accounts, outages, projects
from swarm_cafe.repo.central import github_repository
from swarm_cafe.website.data import AccountShown, AccountsShown
from swarm_cafe.website.pages.read import Read

_SIGN_IN_AGAIN = 'Choose "Sign in again" under Manage'  # for your own account, and it asks for every right
_ADD = 'Choose "Add account"'
_GITHUB_REFUSED = f"{OUTAGE}sign-in of {looking.GITHUB} since "


def accounts_shown(read: Read) -> AccountsShown:
    wrong, there = None, dict[str, str]()
    try:
        there = read.home.sign_ins()
    except Damaged as damaged:
        wrong = damaged.on_the_website
    con = read.shared()
    refused = {} if con is None else {one.provider: one for one in accounts(con)}
    told = {} if con is None else outages(con)
    told = [
        (datetime.fromisoformat(key.removeprefix(_GITHUB_REFUSED)), text)
        for key, text in told.items()
        if key.startswith(_GITHUB_REFUSED)
    ]
    employees, repository = _used(read)
    on_github = {name: secret for name, secret in there.items() if is_github(name)}
    now = [(one.at, one.text) for one in read.in_use.refused if one.where == looking.GITHUB]
    github, github_wrong = _all_on_github(on_github, [*now, *told[-1:]])
    return AccountsShown(
        name="accounts",
        wrong=wrong,
        providers=tuple(
            _of_provider(read, name, there.get(name), refused.get(name), employees[name])
            for name in read.in_use.providers
        ),
        github=github,
        github_wrong=github_wrong,
        signing_in=read.signing_in.get(GITHUB),
        repository=repository,
    )


def _of_provider(
    read: Read, name: str, secret: str | None, refused: AccountRefused | None, employees: int
) -> AccountShown:
    its = AccountShown(name, "provider", "connected", None, None, employees, None, read.signing_in.get(name))
    if secret is None:
        return replace(its, state="none")
    if refused is None or not is_about(refused, secret) or refused.until is not None and refused.until <= read.now:
        return its
    until = None if refused.until is None else refused.until.isoformat()
    state = "used_up" if refused.reason == "usage_limit" else "refused"
    return replace(its, state=state, since=refused.since.isoformat(), until=until)


def _all_on_github(
    there: Mapping[str, str], troubles: Sequence[tuple[datetime, str]]
) -> tuple[tuple[AccountShown, ...], str | None]:
    """Each of them, and the first of the troubles with GitHub that isn't over. `troubles`: when each was seen, and what
    it is."""
    given = {name: _read(secret) for name, secret in there.items()}
    found = {name: _on_github(name, one) for name, one in given.items()}
    for at, told in troubles if found else ():
        shown, wrong = _with_trouble(given, found, at, told)
        if wrong is not None:
            return shown, wrong
    return tuple(found.values()), None


def _with_trouble(
    given: Mapping[str, Mapping[str, Any]], found: Mapping[str, AccountShown], since: datetime, told: str
) -> tuple[tuple[AccountShown, ...], str | None]:
    """An account that you've signed in with after that has nothing to do with it any more. When no account is named, it
    can be any, so none is shown as if it worked."""
    older = {name for name, one in given.items() if (at := _signed_in(one)) is None or at <= since}
    if NO_SIGN_IN in told:  # it's about none of them, unless there is one for it by now
        newer = {name.partition(":")[2] for name in found.keys() - older}
        names_owner = f"{NO_SIGN_IN} what " in told  # else there was none at all
        is_over = any(not names_owner or owner == "" or f"what {owner} has" in told.lower() for owner in newer)
        return tuple(found.values()), None if is_over else told.replace(SIGN_IN_THERE, _ADD)
    named = {name for name, one in found.items() if len(found) == 1 or _names(told, one)}
    named = named or {name for name, one in found.items() if one.state == "refused"}
    means = (named or found.keys()) & older
    if not means:
        return tuple(found.values()), None
    again = _SIGN_IN_AGAIN if any(found[name].kind == "account" for name in means) else _ADD
    all = tuple(replace(one, state="refused") if name in means else one for name, one in found.items())
    return all, told.replace(SIGN_IN_THERE, again)


def _names(told: str, one: AccountShown) -> bool:
    return one.app in told if one.app is not None else "`gh`" in told


def _read(secret: str) -> dict[str, Any]:
    try:
        found: object = json.loads(secret)
    except ValueError:
        found = None
    return cast(dict[str, Any], found) if isinstance(found, dict) else {}


def _signed_in(given: Mapping[str, Any]) -> datetime | None:
    """When it was found to work. None: nobody has saved that."""
    try:
        return datetime.fromisoformat(given[SINCE])
    except KeyError, TypeError, ValueError:
        return None


def _on_github(name: str, given: Mapping[str, Any]) -> AccountShown:
    """As far as what is saved says it."""
    slug = given.get("slug")
    app = slug if given.get("way") == "app" and isinstance(slug, str) else None
    kind = "app" if name != GITHUB or app is not None else "account"
    is_damaged = app is None and given.get("way") != "account"
    return AccountShown(name, kind, "refused" if is_damaged else "connected", None, None, 0, app, None)


def _used(read: Read) -> tuple[Counter[str], str | None]:
    """How many employees work with each provider, and the first repository that is on GitHub."""
    employees, repository, con = Counter[str](), None, read.shared()
    for one in () if con is None else projects(con).values():
        if one.state in CLOSED:
            continue
        given = says("project", content(path_of(read.home, one.name, "project")).decode(errors="replace")) or {}
        for employee in _groups(given.get("employees")):
            provider = employee.get("provider") or given.get("default_provider")
            if isinstance(provider, str):
                employees[provider] += 1
        for its in _groups(given.get("repositories")):
            address = its.get("address")
            repository = repository or (github_repository(address) if isinstance(address, str) else None)
    return employees, repository


def _groups(value: object) -> list[dict[str, Any]]:
    """A file can say anything."""
    there = cast(list[object], value) if isinstance(value, list) else []
    return [cast(dict[str, Any], one) for one in there if isinstance(one, dict)]
