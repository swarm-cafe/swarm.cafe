"""The accounts of the providers. All projects of a swarm use the same ones, so one that is used up halts everybody who
works with it: docs/architecture/agents.md. It's told in `#help` once for all, and this also notices when it's over.
"""

import hashlib
import secrets
import threading
from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from datetime import datetime, timedelta

from swarm_cafe.connectors.merge_requests import ACCOUNTS, SIGN_IN_THERE
from swarm_cafe.core.shown import as_time
from swarm_cafe.home import Damaged, Home
from swarm_cafe.projects.store import AccountRefused, SharedStore
from swarm_cafe.providers import Provider, Trouble
from swarm_cafe.runner.ask_model import ask_model
from swarm_cafe.runner.containers import BuildFailed, ContainersFailed
from swarm_cafe.runner.crew import Thinker
from swarm_cafe.runner.talk import HALTED, SIGN_IN_REFUSED, Account, Ending
from swarm_cafe.runner.trial import REQUEST
from swarm_cafe.settings import Model

BETWEEN = timedelta(minutes=15)  # two small requests that try whether a used-up account was loaded up


@dataclass(frozen=True)
class Asks:
    """What the small requests need."""

    providers: Mapping[str, Provider]
    thinker: Thinker
    ended: Callable[[], None]  # one of them has


class Accounts:
    """What it's told in any thread is only saved in that of the loop, by `look`."""

    def __init__(
        self,
        home: Home,
        clock: Callable[[], datetime],
        say: Callable[[str], None],
        shared: SharedStore | None = None,
        asks: Asks | None = None,
    ):
        """`shared`: where it's saved, and with `#help`. Without it, it's only known here and said here. `asks`: without
        it, a used-up account is only used again when its limit resets, or with another sign-in."""
        self._home = home
        self._clock = clock
        self._say = say
        self._shared = shared
        self._asks = asks
        self._lock = threading.RLock()
        self._refused = {one.provider: one for one in (() if shared is None else shared.accounts())}
        self._saved = dict(self._refused)
        self._looked: dict[str, datetime] = {}  # when somebody last heard from each of them
        self._asking: dict[str, threading.Thread] = {}
        self._stop = threading.Event()
        self._said: set[str] = set()  # the keys of what was told, when nothing is saved

    # ---- in any thread ----------------------------------------------------------------------------------------------

    def sign_in(self, provider: str) -> str | None:
        """As it is now, so a new one counts at once. None: there is none, or the file with them is damaged."""
        try:
            return self._home.sign_in(provider)
        except Damaged:  # which `look` tells
            return None

    def usable(self, provider: str) -> bool:
        secret = self.sign_in(provider)
        return secret is not None and self.refuses(provider, secret) is None

    def refuses(self, provider: str, secret: str) -> Ending | None:
        """How whoever works with this sign-in has to end now. None: it goes on."""
        with self._lock:
            one = self._refused.get(provider)
        if one is None or one.sign_in != _name(secret):
            return None
        return HALTED if one.reason == "usage_limit" else SIGN_IN_REFUSED

    def refused(
        self, provider: str, trouble: Trouble, *, model: Model | None = None, secret: str | None = None
    ) -> None:
        """Halts everybody who works with it. `secret`: the sign-in that was refused. When another one is there by now,
        nothing happens."""
        now, there = self._clock(), self.sign_in(provider)
        if trouble.kind == "passing" or there is None or secret not in (None, there):
            return
        until = trouble.until if trouble.until is not None and trouble.until > now else None
        limit = trouble.kind == "usage_limit"
        new = AccountRefused(
            *(provider, "usage_limit" if limit else "sign_in", until if limit else None, now, _name(there)),
            *((None, None) if model is None else (model.name, model.effort)),
        )
        with self._lock:
            self._looked[provider] = now
            old = self._refused.get(provider)
            if old is None or old.sign_in != new.sign_in or old.reason != new.reason and not limit:
                self._refused[provider] = new
            elif limit and old.reason == new.reason and until is not None and (old.until is None or until > old.until):
                self._refused[provider] = replace(old, until=until)

    def troubles(self) -> dict[str, str]:
        """In words, by the provider: since when each can't be used, and until when."""
        with self._lock:
            there = [one for one in self._refused.values() if self._is_current(one)]
        return {one.provider: how_it_is(one, self._clock()) for one in there}

    def is_refused(self, provider: str) -> bool:
        """Its sign-in, and not only its limit."""
        with self._lock:
            one = self._refused.get(provider)
        return one is not None and one.reason == "sign_in" and self._is_current(one)

    def _is_current(self, one: AccountRefused) -> bool:
        secret = self.sign_in(one.provider)
        return secret is None or _name(secret) == one.sign_in

    # ---- in the thread of the loop ----------------------------------------------------------------------------------

    def look(self, now: datetime) -> None:
        """Whether one can be used again: its limit has reset, there is another sign-in, or a small request says it.
        Saves and tells what is new. It never waits."""
        self._look_at_the_file()
        with self._lock:
            there = list(self._refused.values())
        for one in there:
            if not self._is_current(one) or one.until is not None and one.until <= now:
                self._is_usable(one)
            elif one.reason == "usage_limit" and now >= self._looked.setdefault(one.provider, now) + BETWEEN:
                self._ask(one, now)
        self._save(now)

    def lacks(self, provider: str) -> None:
        """Somebody waits for it. When no sign-in is there, you're told, once until something is signed in."""
        try:
            there = self._home.sign_ins()
        except Damaged:
            return
        if provider in there or self._shared is not None and not there.keys() - {"github"}:
            return  # when there is none at all, whoever answers in `#help` says that
        how = f"{SIGN_IN_THERE}. Then it goes on by itself"
        text = f"No account is connected for {provider}, and there is work that waits for it. {how}."
        self._tell(f"no account for {provider} since {self._home.sign_ins_saved()}", text)

    def stop(self) -> None:
        """Nobody works with any of them any more."""
        self._stop.set()
        for thread in self._asking.values():
            thread.join()
        self._save(self._clock())

    def _look_at_the_file(self) -> None:
        try:
            self._home.sign_ins()
        except Damaged as damaged:
            self._tell(
                f"damaged sign-ins {self._home.sign_ins_saved()}",
                f"{damaged.on_the_website}. Nobody can work until then.",
            )

    def _is_usable(self, one: AccountRefused) -> None:
        with self._lock:
            if (now := self._refused.get(one.provider)) is not None and now.sign_in == one.sign_in:
                del self._refused[one.provider]

    def _ask(self, one: AccountRefused, now: datetime) -> None:
        """The model that was refused, and only once at a time."""
        secret, asks = self.sign_in(one.provider), self._asks
        if asks is None or secret is None or (last := self._asking.get(one.provider)) and last.is_alive():
            return
        provider = asks.providers[one.provider]
        model = provider.cheapest if one.model is None else Model(one.provider, one.model, one.effort)
        self._looked[one.provider] = now

        def ask() -> None:
            name = f"account-{secrets.token_hex(4)}"
            try:
                with asks.thinker.lent() as container:
                    how = (asks.thinker.caches, asks.thinker.tools, container, self._home.trials / f"{name}.ndjson")
                    said = ask_model(REQUEST, name, model, provider, secret, *how, self._clock, self._stop)
            except BuildFailed, ContainersFailed, OSError:
                return  # the next one says more
            if isinstance(said, str):
                self._is_usable(one)
            else:
                self.refused(one.provider, said, model=model, secret=secret)
            asks.ended()

        self._asking[one.provider] = thread = threading.Thread(target=ask, name=f"account {one.provider}", daemon=True)
        thread.start()

    def _save(self, now: datetime) -> None:
        with self._lock:
            there = dict(self._refused)
        for provider in self._saved.keys() - there.keys():
            if self._shared is not None:
                self._shared.forget_account(provider)
            self._say(f"{provider}: its account can be used again, and everything goes on")
        for provider, one in there.items():
            if not one.told:
                key = f"account {provider} {one.reason} since {one.since.isoformat()}"
                self._tell(key, cannot_be_used(one, now))
                one = there[provider] = replace(one, told=True)
                with self._lock:
                    if (its := self._refused.get(provider)) is not None and its.since == one.since:
                        self._refused[provider] = replace(its, told=True)
            if self._shared is not None and self._saved.get(provider) != one:
                self._shared.save_account(one)
        self._saved = there

    def _tell(self, key: str, text: str) -> None:
        if self._shared is None:
            is_new = key not in self._said
            self._said.add(key)
        else:
            is_new = self._shared.tell(key, text)
        if is_new:
            self._say(f"for you: {text}")


def how_it_is(one: AccountRefused, now: datetime) -> str:
    if one.reason == "sign_in":
        return f"refused since {as_time(one.since, now)}"
    until = "" if one.until is None else f", until {as_time(one.until, now)}"
    return f"used up since {as_time(one.since, now)}{until}"


def cannot_be_used(one: AccountRefused, now: datetime) -> str:
    """What you have to know about it, and what you can do."""
    halted = "Everybody who works with it is halted, in all projects"
    if one.reason == "sign_in":
        what = f"The sign-in for {one.provider} is refused since {as_time(one.since, now)}. {halted}"
        return f"{what}. Sign in again under {ACCOUNTS}. Then everything goes on where it was."
    end = "Nobody knows when its limit resets"
    if one.until is not None:
        end = f"It goes on by itself when the limit resets, at {as_time(one.until, now)}"
    how = (
        f"To go on sooner, load it up, which is noticed within 15 minutes, or sign in with another one under {ACCOUNTS}"
    )
    return f"The account for {one.provider} is used up since {as_time(one.since, now)}. {halted}. {end}. {how}."


def is_about(one: AccountRefused, secret: str) -> bool:
    """Whether this sign-in is the one that was refused."""
    return one.sign_in == _name(secret)


def _name(secret: str) -> str:
    """Tells one sign-in from another without saying it."""
    return hashlib.sha256(secret.encode()).hexdigest()


# ---- for one agent --------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Refusals:
    """What doesn't work now."""

    providers: Mapping[str, str]  # how it is with each of these
    services: Mapping[str, str]  # where repositories are, with what was said there


class OneAccount:
    """What an agent that is in no team works with."""

    def __init__(self, home: Home, accounts: Accounts, provider: Provider, model: Model, clock: Callable[[], datetime]):
        self.accounts = accounts
        self._home = home
        self._provider = provider
        self._model = model
        self._clock = clock

    def now(self) -> Account | str:
        """Or why it can't work now, and what you can do."""
        name = self._provider.name
        try:
            secret = self._home.sign_in(name)
        except Damaged as damaged:
            return damaged.on_the_website
        if secret is None:
            return f"no account is connected for {name}. {SIGN_IN_THERE}"
        if (how := self.accounts.troubles().get(name)) is None:
            return Account(self._provider, self._model, secret)
        if self.accounts.is_refused(name):
            return f"{name} doesn't accept the sign-in any more. Sign in again under {ACCOUNTS}"
        return f"the account for {name} is {how}. If you don't want to wait, sign in with another one under {ACCOUNTS}"
