"""Makes the types of the website's pages from what its server sends and takes: `python -m checks.data_types`.

Also the workflow as the server sends it, for the tests and stories of its page. `check` fails when web/src/data.ts or
web/src/workflow/definition.ts isn't what comes out here.
"""

import json
from collections.abc import Mapping
from dataclasses import asdict, fields, is_dataclass
from types import ModuleType, NoneType, UnionType
from typing import Any, Literal, TypeAliasType, Union, get_args, get_origin, get_type_hints

from checks import stamp
from swarm_cafe.website import data
from swarm_cafe.website.pages.workflow import definition

FILE = stamp.ROOT / "web/src/data.ts"
WORKFLOW = stamp.ROOT / "web/src/workflow/definition.ts"
_SIMPLE: dict[object, str] = {str: "string", int: "number", bool: "boolean", None: "null", NoneType: "null"}


def types(module: ModuleType) -> str:
    """Each dataclass and each `type` of this module, by their names. Raises `TypeError` for what can't be sent."""
    there = {
        name: one
        for name, one in vars(module).items()
        if getattr(one, "__module__", None) == module.__name__ and (is_dataclass(one) or isinstance(one, TypeAliasType))
    }
    made = [f"// Made from {module.__name__} with `python -m checks.data_types`. Change that, not this file."]
    for name, one in sorted(there.items()):
        if isinstance(one, TypeAliasType):
            made.append(f"export type {name} = {_type(one.__value__, name, there)}")
        else:
            hints = get_type_hints(one)
            lines = [f"  {it.name}: {_type(hints[it.name], f'{name}.{it.name}', there)}" for it in fields(one)]
            made.append("\n".join([f"export interface {name} {{", *lines, "}"]))
    return "\n\n".join(made) + "\n"


def _type(kind: Any, where: str, there: dict[str, Any]) -> str:
    if kind in _SIMPLE:
        return _SIMPLE[kind]
    if there.get(getattr(kind, "__name__", "")) is kind:
        return kind.__name__
    origin, inner = get_origin(kind), get_args(kind)
    if origin is Literal:
        return " | ".join(json.dumps(one, ensure_ascii=False) for one in inner)
    if origin in (Union, UnionType):
        return " | ".join(_type(one, where, there) for one in inner)
    if origin is Mapping and inner[0] is str:
        return f"{{ [name: string]: {_type(inner[1], where, there)} }}"
    if origin is tuple and inner[1:] == (...,):
        one = _type(inner[0], where, there)
        return f"({one})[]" if "|" in one else f"{one}[]"
    raise TypeError(f"{where}: {kind} can't be sent to the website")


def workflow() -> str:
    """The states and transitions of each level."""
    made = [
        "// Made from swarm_cafe.workflow with `python -m checks.data_types`. Change that, not this file.",
        "import type { LevelName, WorkflowPage } from '../data'",
        "",
        "export const definition: Record<LevelName, Pick<WorkflowPage, 'states' | 'transitions'>> = {",
    ]
    for level in get_args(data.LevelName.__value__):
        made.append(f"  {level}: {{")
        for name, them in zip(("states", "transitions"), definition(level), strict=True):
            lines = (f"      {json.dumps(asdict(one), ensure_ascii=False)}," for one in them)
            made += [f"    {name}: [", *lines, "    ],"]
        made.append("  },")
    return "\n".join([*made, "}"]) + "\n"


def main() -> None:
    FILE.write_text(types(data))
    WORKFLOW.write_text(workflow())


if __name__ == "__main__":
    main()
