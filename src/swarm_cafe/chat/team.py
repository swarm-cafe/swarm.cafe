"""Who is in the team, by which tag they are called, and in which channels they are."""

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Self

from swarm_cafe.chat.text import folded, tags, with_names

HUMAN = "human"  # your tag, and your name as an author
MANAGER = "engineering manager"  # who tells you about the swarm itself. Only one with that role can have this name
GENERAL, INSTRUCTIONS = "general", "instructions"  # these two are always there
PRODUCT = "product"  # where your wishes go, when the settings have it
HELP = "help"  # the channel that belongs to no project, so none can have one with this name
ASSISTANT = "assistant"  # the only employee there: its name and its role
THREAD_MESSAGES = 50


@dataclass(frozen=True)
class Member:
    name: str
    role: str
    tag: str


@dataclass(frozen=True)
class Team:
    """Use `of`, which adds the channels that are always there."""

    members: tuple[Member, ...]
    channels: Mapping[str, tuple[str, ...]]  # the names of the employees in each
    limit: int  # messages between employees in a thread without a word from you
    of_help: bool = False  # the one of `#help`, where every message of yours is answered, whomever it names
    unknown: bool = False  # the settings can't be read, so there can be more channels than these

    @classmethod
    def of(cls, roles: Mapping[str, str], channels: Mapping[str, Sequence[str]], limit: int = THREAD_MESSAGES) -> Self:
        """`roles`: that of each employee, by its name."""
        members = tuple(Member(name, role, tag_of(name)) for name, role in roles.items())
        own = {channel: tuple(names) for channel, names in channels.items()}
        return cls(members, {GENERAL: tuple(roles), **own, INSTRUCTIONS: ()}, limit)

    @classmethod
    def in_help(cls) -> Self:
        """The assistant alone, and no other channel."""
        only = Member(ASSISTANT, ASSISTANT, tag_of(ASSISTANT))
        return cls((only,), {HELP: (ASSISTANT,)}, THREAD_MESSAGES, of_help=True)

    def tagged(self, tag: str) -> Member | None:
        """None: no employee has this tag. Yours is no employee's."""
        return next((member for member in self.members if member.tag == folded(tag)), None)

    def named(self, name: str) -> Member | None:
        return next((member for member in self.members if member.name == name), None)


def tag_of(name: str) -> str:
    """The name in lower case, with a hyphen for each run of spaces."""
    return re.sub(r"\s+", "-", folded(name.strip()))


def can_be_tagged(name: str) -> bool:
    """Whether the tag is found in a text as a whole."""
    return tags(f"@{tag_of(name)}") == [tag_of(name)]


def without_tags(text: str, team: Team) -> str:
    """For people outside of the swarm, where somebody else can have a name like a tag here."""

    def name(tag: str) -> str:
        member = team.tagged(tag)
        return "the owner" if tag == HUMAN else tag if member is None else member.name

    return with_names(text, name)


def for_wishes(team: Team) -> str:
    """The channel to write in when you want something new."""
    return PRODUCT if PRODUCT in team.channels else GENERAL


NOBODY = replace(Team.of({}, {}), unknown=True)
