"""The types of the website's pages are made from the one description of the data."""

import sys
from collections.abc import Callable
from pathlib import Path
from types import ModuleType

import pytest

from checks import data_types
from swarm_cafe.website import data

GIVEN = """
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Literal

@dataclass(frozen=True)
class Second:
    page: Literal["second", "it's"]
    first: First | None
    many: tuple[First, ...]
    mixed: tuple[int | str, ...]
    named: Mapping[str, int]

type Both = First | Second

@dataclass(frozen=True)
class First:
    text: str
    number: int
    yes: bool
"""


@pytest.fixture
def module(monkeypatch: pytest.MonkeyPatch) -> Callable[[str], ModuleType]:
    def made(text: str) -> ModuleType:
        there = ModuleType("described")
        monkeypatch.setitem(sys.modules, "described", there)
        exec(text, there.__dict__)
        return there

    return made


def test_the_types_are_current():
    assert data_types.FILE.read_text() == data_types.types(data), "run: python -m checks.data_types"
    assert data_types.WORKFLOW.read_text() == data_types.workflow(), "run: python -m checks.data_types"


def test_every_kind_of_field_has_its_type(module: Callable[[str], ModuleType]):
    first, _, *lines = data_types.types(module(GIVEN)).splitlines()
    assert first.startswith("//") and "described" in first and "checks.data_types" in first
    assert "\n".join(lines) == (
        "export type Both = First | Second\n"
        "\n"
        "export interface First {\n"
        "  text: string\n"
        "  number: number\n"
        "  yes: boolean\n"
        "}\n"
        "\n"
        "export interface Second {\n"
        '  page: "second" | "it\'s"\n'
        "  first: First | null\n"
        "  many: First[]\n"
        "  mixed: (number | string)[]\n"
        "  named: { [name: string]: number }\n"
        "}"
    )


@pytest.mark.parametrize("kind", ["datetime", "list[str]", "dict[str, int]", "float", "tuple[int, str]", "bytes"])
def test_what_cannot_be_sent_is_named(module: Callable[[str], ModuleType], kind: str):
    with pytest.raises(TypeError, match=r"First\.number"):
        data_types.types(module(GIVEN.replace("number: int", f"number: {kind}")))


def test_it_writes_the_files(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(data_types, "FILE", tmp_path / "data.ts")
    monkeypatch.setattr(data_types, "WORKFLOW", tmp_path / "definition.ts")
    data_types.main()
    assert (tmp_path / "data.ts").read_text() == data_types.types(data)
    assert (tmp_path / "definition.ts").read_text() == data_types.workflow()
