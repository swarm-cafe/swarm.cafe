"""What the website says about every state and transition is what docs/implementation/workflow.md says."""

import re
import tomllib
from typing import Any

import pytest

from checks import document
from swarm_cafe.website.pages.workflow import MEANINGS
from swarm_cafe.workflow import MACHINES
from swarm_cafe.workflow.types import Level
from tests.support.world import WORKFLOW

DOCUMENT = document.read(WORKFLOW)
SAID: dict[str, Any] = tomllib.loads(MEANINGS.read_text())
LEVELS = [pytest.param(level, id=level.value) for level in Level]
_NAMES = {state.value for machine in MACHINES.values() for state in machine.states}
_NAMES |= {one.name for machine in MACHINES.values() for one in machine.transitions}


_ANSWERED = "the ticket was blocked by `ask`, `clash` or `qa-findings-to-lead`, and the reply settles it"
# What the document says where the website says it in other words: it names states, transitions or sections as only the
# document does, or it has two texts for what is one on the website. Whoever changes it there looks at the other one too
REWORDED: dict[tuple[str, str], set[str]] = {
    ("epic", "code_review"): {
        "The dev lead reviews the epic as one change. After follow-ups, only what changed. Before the review ends, the "
        'dev lead plans what has to happen between the merges, if anything does (see "Release tasks").'
    },
    ("epic", "ci"): {
        'The epic waits for its turn (see "Several epics"). Plain code then rebases it on `main` if needed, opens the '
        "merge request and runs the whole suite. Only when the suite fails does the CI agent start. It fixes minor "
        "issues itself, and the suite runs again."
    },
    ("epic", "built"): {
        "all its stories are in `product_review`, done or cancelled, every finding is fixed by a finished task, solved "
        "by the product manager or accepted by you, and the latest `main` is in"
    },
    ("epic", "mr-approved-half-way"): {
        "the epic is half way, waits for approval on the merge request, and all that are needed are there",
        "the epic is half way and waited for your approval, approvals are required on the merge request since then, "
        "and all that are needed are there",
    },
    ("epic", "answered"): {_ANSWERED},
    ("story", "answered"): {_ANSWERED},
    ("task", "answered"): {_ANSWERED},
}


def only_for_the_document(text: str) -> bool:
    """Whether it names a state or a transition as the code does, or a section."""
    return "(see " in text or any(name in _NAMES for name in re.findall(r"`([^`]+)`", text))


def same(level: Level, name: str, said: str, documented: set[str]) -> bool:
    """Word for word, or what the document says is still what the other words were written for."""
    if (level.value, name) in REWORDED:
        return documented == REWORDED[level.value, name] and not only_for_the_document(said)
    return {said} == documented


def test_there_are_texts_for_the_three_levels_and_nothing_else():
    assert set(SAID) == {level.value for level in Level}
    assert all(set(texts) == {"states", "transitions"} for texts in SAID.values())


@pytest.mark.rule("R10.9-3")
@pytest.mark.parametrize("level", LEVELS)
def test_every_state_has_a_meaning_and_none_is_left_over(level: Level):
    states = SAID[level]["states"]
    assert set(states) == {state.value for state in MACHINES[level].states}
    for name, texts in states.items():
        assert set(texts) == {"meaning"}
        assert same(level, name, texts["meaning"], {DOCUMENT.machines[level.value].states[name].meaning}), name


@pytest.mark.rule("R10.9-3")
@pytest.mark.parametrize("level", LEVELS)
def test_every_transition_says_when_it_applies_and_none_is_left_over(level: Level):
    transitions = SAID[level]["transitions"]
    assert set(transitions) == {one.name for one in MACHINES[level].transitions}
    for name, texts in transitions.items():
        assert set(texts) == {"title", "applies"} and texts["title"]
        documented = {
            one.applies_when for one in DOCUMENT.machines[level.value].transitions.values() if one.name == name
        }
        assert same(level, name, texts["applies"], documented), name


@pytest.mark.parametrize("level", LEVELS)
def test_no_two_ways_from_one_state_to_another_have_the_same_title(level: Level):
    titles = [
        (one.source, one.target, SAID[level]["transitions"][one.name]["title"]) for one in MACHINES[level].transitions
    ]
    assert len(titles) == len(set(titles))
