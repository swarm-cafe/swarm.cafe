"""What the swarm has to know about a provider of models. Everything else about it is ACPX's job."""

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime
from threading import Event
from typing import Any, Literal, Protocol

from swarm_cafe.settings import Model


@dataclass(frozen=True)
class Trouble:
    """Why a provider doesn't work for us right now, which isn't the agent's fault."""

    kind: Literal["usage_limit", "sign_in", "passing"]
    text: str
    until: datetime | None  # when a usage limit is over, if the provider says it


class NoLogin(Exception):
    """Why nobody can sign in: what's wrong and what is possible."""

    def __init__(self, text: str, on_the_website: str | None = None):
        """`on_the_website`: the same for whoever signs in there, when `text` is only right at a terminal."""
        super().__init__(text)
        self.on_the_website = text if on_the_website is None else on_the_website


class Provider(Protocol):
    @property
    def name(self) -> str: ...

    @property
    def models(self) -> tuple[str, ...]: ...

    @property
    def efforts(self) -> tuple[str, ...]: ...

    @property
    def secret_variable(self) -> str:
        """The environment variable that gives an agent its sign-in."""
        ...

    def login(self, show: Callable[[str], None], ask: Callable[[str], str], stop: Event) -> str:
        """Does the whole sign-in with somebody at a terminal or on the website, and gives what it's signed in with.

        Raises `NoLogin` with what's wrong and what is possible, also soon after `stop` is set. `show` prints a line,
        which ends with a link if it has one. `ask` puts its question once and never waits: it gives the line that was
        typed since then, with its end, or nothing.
        """
        ...

    def ready_to_login(self) -> None:
        """Raises `NoLogin` when this machine lacks what `login` needs, so that nobody waits for anything before."""
        ...

    @property
    def cheapest(self) -> Model:
        """What a new sign-in is tried with."""
        ...

    def agent(self, model: Model) -> list[str]:
        """What goes between `acpx --approve-all --format json --json-strict` and the verb."""
        ...

    def trouble(self, line: Mapping[str, Any]) -> Trouble | None:
        """What a line of ACPX's output says about the provider, if it says something."""
        ...


from swarm_cafe.providers.claude import Claude  # noqa: E402  it needs `Trouble` and `NoLogin` from above

REAL: dict[str, Provider] = {"claude": Claude()}
