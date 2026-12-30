"""Changes what a YAML file says, and leaves all other lines as they are, with your comments and your way to write it.

The parser only says where each value is. The text is changed there, a little at a time, and read again after that.
"""

import re
import sys
from collections.abc import Mapping, Sequence
from typing import Any, cast, override

import yaml

_MOST = 2000  # little changes of one file. Only what can't be reached needs more


class CannotBeEdited(Exception):
    """The file says it in a way that is only understood here, but not written, such as with `&` and `*`."""


def edited(text: str, wanted: Mapping[str, Any]) -> str:
    """The same file, but this is what it says. `text`: is valid, and a group of settings or empty."""
    try:
        for _ in range(_MOST):
            now: Any = yaml.safe_load(text)
            if _same({} if now is None else now, wanted):
                return text
            node = yaml.compose(text, Loader=yaml.SafeLoader)
            if node is None or now is None:
                key, value = next(iter(wanted.items()))
                text = _with_lines(text, len(text), _entry(key, value, ""))
            else:
                text = _Nearer(text).to(node, now, wanted)
    except yaml.YAMLError, ValueError, LookupError, RecursionError:
        pass
    raise CannotBeEdited


def _same(one: Any, other: Any) -> bool:
    """Python takes 1 and True for the same."""
    if type(one) is not type(other):
        return False
    if isinstance(one, dict):
        its, others = cast(dict[Any, Any], one), cast(dict[Any, Any], other)
        return its.keys() == others.keys() and all(_same(value, others[key]) for key, value in its.items())
    if isinstance(one, list):
        items, them = cast(list[Any], one), cast(list[Any], other)
        return len(items) == len(them) and all(map(_same, items, them, strict=True))
    return repr(one) == repr(other)


class _Nearer:
    """One change that brings a text nearer to what it has to say."""

    def __init__(self, text: str):
        self._text = text

    def to(self, node: yaml.Node, now: Any, wanted: Any) -> str:
        """`now`: what this node says, which is something else."""
        if isinstance(node, yaml.MappingNode):
            return self._group(node, now, wanted)
        assert isinstance(node, yaml.SequenceNode)
        return self._list(node, now, wanted)

    def _group(self, node: yaml.MappingNode, now: dict[Any, Any], wanted: dict[Any, Any]) -> str:
        """What is new comes first, so the group is never empty in between."""
        there = {yaml.safe_load(self._text[slice(*self._where(key))]): (key, value) for key, value in node.value}
        for key, value in wanted.items():
            if key not in there:
                return self._insert(node, len(node.value), key, value)
            if not _same(now[key], value):
                return self._change(*there[key], now[key], value)
        gone = next(key for key in now if key not in wanted)
        return self._remove(node, node.value.index(there[gone]))

    def _list(self, node: yaml.SequenceNode, now: list[Any], wanted: list[Any]) -> str:
        """What is the same at the beginning and at the end stays."""
        most = min(len(now), len(wanted))
        before = next((at for at in range(most) if not _same(now[at], wanted[at])), most)
        most -= before
        after = next((at for at in range(most) if not _same(now[-1 - at], wanted[-1 - at])), most)
        if before + after == len(now):
            return self._insert(node, before, None, wanted[before])
        if before + after == len(wanted):
            return self._remove(node, before)
        return self._change(None, node.value[before], now[before], wanted[before])

    # ---- the text ---------------------------------------------------------------------------------------------------

    def _change(self, key: yaml.Node | None, value: yaml.Node, now: Any, wanted: Any) -> str:
        """`key`: none in a list."""
        text, (start, end) = self._text, self._where(value)
        if key is not None and start < self._where(key)[1]:
            raise CannotBeEdited  # it's somewhere else, and only named here
        if now and wanted and type(now) is type(wanted) and isinstance(now, dict | list):
            return self.to(value, now, wanted)
        said = _inline(wanted)
        begins = start if key is None else text.index(":", self._where(key)[1]) + 1
        between, rest = text[begins:start], text[end:]
        if "\n" in between:  # a group or a list below its name goes up beside it
            return f"{text[:begins]} {said}{between[: between.rindex('\n')].rstrip('\r')}{rest}"
        if start and text[start - 1] in ":-":
            said = f" {said}"
        if comment := re.match(r"( +)#", rest):  # which stays where it is, if there is room
            rest = " " * max(1, len(comment[1]) - len(said) + end - start) + rest[len(comment[1]) :]
        return text[:start] + said + rest

    def _insert(self, node: yaml.CollectionNode, at: int, key: Any, value: Any) -> str:
        """`key`: None in a list."""
        text, them = self._text, self._children(node)
        if node.flow_style:
            said = _inline(value) if key is None else f"{_inline(key)}: {_inline(value)}"
            if at:
                end = them[at - 1][1]
                return f"{text[:end]}, {said}{text[end:]}"
            start = them[0][0] if them else node.start_mark.index + 1
            return f"{text[:start]}{said}{', ' if them else ''}{text[start:]}"
        pad = " " * node.start_mark.column
        lines = _item(value, pad) if key is None else _entry(key, value, pad)
        place = self._after(them[at - 1][1]) if at else self._line_of(self._dash(them[0][0]))
        return _with_lines(text, place, lines)

    def _remove(self, node: yaml.CollectionNode, at: int) -> str:
        """There are others, except in a file that is one group in `{}`."""
        text, them = self._text, self._children(node)
        start, end = them[at]
        if node.flow_style:
            if at + 1 < len(them):
                return text[:start] + text[them[at + 1][0] :]
            return text[: them[at - 1][1] if at else start] + text[end:]
        begins = self._dash(start) if isinstance(node, yaml.SequenceNode) else start
        line = self._line_of(begins)
        if text[line:begins].strip():  # the first one of a group in a list, behind the `-`
            return text[:start] + text[them[at + 1][0] :]
        return text[:line] + text[self._after(end) :]

    # ---- where something is -----------------------------------------------------------------------------------------

    def _where(self, node: yaml.Node) -> tuple[int, int]:
        """Without what the parser counts to it although it comes after it, such as empty lines and comments."""
        start, end = node.start_mark.index, node.end_mark.index
        if isinstance(node, yaml.CollectionNode) and not node.flow_style:
            return start, self._children(node)[-1][1]
        return start, start + len(self._text[start:end].rstrip())

    def _children(self, node: yaml.CollectionNode) -> list[tuple[int, int]]:
        """From where to where each goes, with its name in a group."""
        found: list[tuple[int, int]] = []
        for one in node.value:
            first, last = one if isinstance(node, yaml.MappingNode) else (one, one)
            its = self._where(first)[0], self._where(last)[1]
            if its[0] < (found[-1][1] if found else node.start_mark.index) or its[1] < its[0]:
                raise CannotBeEdited  # it's somewhere else, and only named here
            found.append(its)
        return found

    def _dash(self, before: int) -> int:
        return self._text.rindex("-", 0, before)

    def _line_of(self, at: int) -> int:
        return self._text.rfind("\n", 0, at) + 1

    def _after(self, at: int) -> int:
        """Where the next line begins."""
        return self._text.find("\n", at) + 1 or len(self._text)


# ---- how something new is written -----------------------------------------------------------------------------------


class _Dumper(yaml.SafeDumper):
    @override
    def ignore_aliases(self, data: Any) -> bool:
        return True


def _text(dumper: yaml.SafeDumper, text: str) -> yaml.Node:
    """Several lines are one line of the file, so that it can be anywhere."""
    odd = not text.isprintable()
    return yaml.ScalarNode("tag:yaml.org,2002:str", text, style='"' if odd else None)


_Dumper.add_representer(str, _text)


def _inline(value: Any) -> str:
    """On one line, and right in every place."""
    if isinstance(value, str) and "://" in value and _is_plain(value):  # an address, which the next lines would quote
        return value
    said = yaml.dump(
        [value], Dumper=_Dumper, default_flow_style=True, sort_keys=False, allow_unicode=True, width=sys.maxsize
    )
    return said.strip().removeprefix("[").removesuffix("]")


def _is_plain(text: str) -> bool:
    try:
        return yaml.safe_load(f"[{text}, {{a: {text}}}, {{{text}: 1}}]") == [text, {"a": text}, {text: 1}]
    except yaml.YAMLError, ValueError:
        return False


def _entry(name: Any, value: Any, pad: str) -> list[str]:
    """The lines of a setting. Only a group or a list with others in it needs more than one."""
    said = f"{pad}{_inline(name)}:"
    if isinstance(value, dict) and any(isinstance(one, dict | list) for one in cast(dict[Any, Any], value).values()):
        its = cast(dict[Any, Any], value).items()
        return [said, *(line for key, one in its for line in _entry(key, one, f"{pad}  "))]
    if isinstance(value, list) and any(isinstance(one, dict) for one in cast(list[Any], value)):
        return [said, *(line for one in cast(list[Any], value) for line in _item(one, f"{pad}  "))]
    return [f"{said} {_inline(value)}"]


def _item(value: Any, pad: str) -> list[str]:
    if not isinstance(value, dict) or not value:
        return [f"{pad}- {_inline(value)}"]
    group = cast(dict[Any, Any], value)
    lines = [line for key, one in group.items() for line in _entry(key, one, f"{pad}  ")]
    return [f"{pad}- {lines[0].lstrip()}", *lines[1:]]


def _with_lines(text: str, at: int, lines: Sequence[str]) -> str:
    end = "\r\n" if "\r\n" in text else "\n"
    before = text[:at] if not text[:at] or text[:at].endswith("\n") else text[:at] + end
    return before + "".join(f"{line}{end}" for line in lines) + text[at:]
