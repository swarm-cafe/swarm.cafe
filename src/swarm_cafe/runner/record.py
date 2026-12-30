"""The file of a run: every line of the agent as it came, and between them what the swarm did, each a line of JSON.

Only the swarm's own lines have the key `swarm`. What the next run has to know about this one is read from here.
"""

import json
import os
import re
import threading
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path
from typing import Any, Literal, cast

HIDDEN = "•••"
TAIL = 1 << 20  # bytes at the end of a file in which its last part is looked for
CUT = 4_000  # characters of an input or an output that are shown
LONG_TEXT = 20_000  # and of a text
LONGEST_TITLE = 200  # and of what a tool does


class Record:
    def __init__(self, path: Path, secret: str | None = None):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        # also as it looks inside a text in JSON
        self._secrets = {secret, json.dumps(secret)[1:-1]} if secret else set[str]()
        self._lock = threading.Lock()
        self._file = path.open("a", encoding="utf-8", errors="replace")
        if self._file.tell() > 0:  # whoever wrote before may have been killed in the middle of a line
            self._file.write("\n")

    def clean(self, text: str) -> str:
        """Without the sign-in."""
        for secret in self._secrets:
            text = text.replace(secret, HIDDEN)
        return text

    def heard(self, line: str) -> dict[str, Any]:
        """What the agent said. Gives it back as it was, or {} when it's no message."""
        try:
            read = json.loads(line)
        except ValueError, RecursionError:
            read = None
        message = cast(dict[str, Any], read) if isinstance(read, dict) else {}
        # JSON may have a line break between its parts, and what follows it would read as a line of its own
        if not message or "swarm" in message or "\n" in line or "\r" in line:
            line = json.dumps({"output": line}, ensure_ascii=False)
        with self._lock:
            self._file.write(self.clean(line) + "\n")
            self._file.flush()
        return message

    def say(self, what: str, at: datetime, **values: object) -> None:
        line = json.dumps({"swarm": what, "at": at.isoformat(), **values}, ensure_ascii=False)
        with self._lock:
            self._file.write(self.clean(line) + "\n")
            self._file.flush()
            os.fsync(self._file.fileno())

    def close(self) -> None:
        with self._lock:
            self._file.close()


def last(path: Path, what: str) -> Mapping[str, Any] | None:
    """The last line of this kind that the swarm wrote."""
    found: Mapping[str, Any] | None = None
    try:
        with path.open(encoding="utf-8", errors="replace") as file:
            for line in file:
                if '"swarm"' not in line:
                    continue
                try:
                    said = json.loads(line)
                except ValueError:
                    continue  # it was killed while it wrote this
                if isinstance(said, dict) and said.get("swarm") == what:  # pyright: ignore[reportUnknownMemberType]
                    found = cast(dict[str, Any], said)
    except FileNotFoundError:
        return None
    return found


def cost_of(message: Mapping[str, Any]) -> float | None:
    """What the session has cost until now, in US dollars, if a message of the agent says it."""
    try:
        cost = message["params"]["update"]["cost"]
        return float(cost["amount"]) if cost["currency"] == "USD" else None
    except KeyError, TypeError, ValueError:
        return None


def cost(path: Path) -> float | None:
    """What a session has cost, from its file."""
    found: float | None = None
    with path.open(encoding="utf-8", errors="replace") as file:
        for line in file:
            if '"cost"' in line:
                try:
                    found = cost_of(json.loads(line)) or found
                except ValueError:
                    continue
    return found


def end(path: Path, most: int) -> str:
    """What the agent said and did last, in at most so many characters. The run can still be going on."""
    try:
        with path.open("rb") as file:
            size = file.seek(0, os.SEEK_END)
            file.seek(max(size - TAIL, 0))
            lines = file.read().decode(errors="replace").split("\n")
    except FileNotFoundError:
        return ""
    parts: list[str] = []
    speaking = False
    for line in lines:
        try:
            read = json.loads(line)
        except ValueError, RecursionError:
            continue  # the first one can be cut, and the last one is perhaps still being written
        what, said = _happened(cast(dict[str, Any], read)) if isinstance(read, dict) else ("", "")
        if not said:
            continue
        if what == "said" and speaking:
            parts[-1] += said
        elif what == "said" or not parts or parts[-1] != said:  # a command is there again with each news about it
            parts.append(said)
        speaking = what == "said"
    text = "\n".join(part.strip("\n") for part in parts)
    return text if len(text) <= most else f"…{text[-most:]}"


def _happened(line: dict[str, Any]) -> tuple[str, str]:
    """`said` or `did`, and that in words. Nothing of what is only between the swarm and the agent."""
    if "swarm" in line:
        return "did", f"({line['swarm']} {'passed' if line['ok'] else 'failed'})" if "ok" in line else ""
    try:
        update = line["params"]["update"]
        if update["sessionUpdate"] == "agent_message_chunk":
            return "said", str(update["content"]["text"])
        if update["sessionUpdate"] in ("tool_call", "tool_call_update"):
            return "did", f"({' '.join(str(update['title']).split())})" if update.get("title") else ""
    except KeyError, TypeError:
        pass
    return "", ""


# ---- what is shown of it --------------------------------------------------------------------------------------------

_BLOCK = 1 << 18  # bytes that are looked through at once
_FOR_EACH = 1 << 14  # bytes that are read at most for each thing that is asked for
_LARGE = 1 << 20  # bytes of a line whose long texts are cut before it's read
_TOO_LARGE = 1 << 24  # bytes of a line that is only shown as it is
_KEPT = 12 * LONG_TEXT  # bytes of a text in such a line. A character has at most 12, as two escapes
_REST_OF_TEXT = re.compile(rb'[^"\\]*+(?:\\.[^"\\]*+)*+"', re.DOTALL)  # up to its end
_WHOLE_SIGNS = re.compile(rb'[^"\\]*+(?:\\(?:u[0-9a-fA-F]{4}|[^u])[^"\\]*+)*+', re.DOTALL)
_BETWEEN = re.compile(r"[\s,:]*")  # the parts of an object in JSON
_FENCE = re.compile(r"\s*(`{3,})[^`\n]*\n")
_HOW = {"asked": "It ended with a question", "failed": "It couldn't finish", "interrupted": "It was stopped"}


@dataclass(frozen=True)
class Said:
    """Something that the agent said or did. A tool has an input and an output, and news about it can come later."""

    kind: Literal[
        "text", "tool", "raw", "end", "again"
    ]  # raw: a line that can't be read. again: it went on after an end
    line: int  # the byte at which its first line begins
    text: str  # of a tool: its input
    at: str | None = None  # only the swarm's own lines say it
    all_text: int | None = None  # when it's cut: the line that has all of it
    tool: str | None = None  # what it does, in a few words
    output: str | None = None  # None: it hasn't ended
    all_output: int | None = None
    failed: bool = False
    call: str | None = None  # the tool's id. Of a raw line: that of the tool that ended with it
    output_below: bool = False  # it has ended, and its output is in a raw line of its own
    goes_on: bool = False  # with the text right before it


type Cut = Literal["text", "output"]  # which part of a `Said`


@dataclass(frozen=True)
class Part:
    said: list[Said]  # each line for itself. `joined` puts together what belongs together
    begin: int  # what is before this byte wasn't read
    end: int  # from where the next look goes on


def said(file: Path, after: int, most: int) -> Part:
    """What has come since this byte, but only the last so many texts and tools. It reads from the end, so a long file
    takes no longer than a short one."""
    found: list[Said] = []
    asks: list[int] = []  # the lines after which something new begins
    with file.open("rb") as there:
        there_is = os.fstat(there.fileno()).st_size
        end = begin = _end_of_lines(there.fileno(), after, there_is)
        calls = set[str]()
        count, looked, text_follows, end_of_last = 0, 0, False, after
        for first, stop in _lines_from_the_end(there.fileno(), after, end):
            looked += min(
                stop - first, _LARGE
            )  # with a single huge line it goes on, or nothing would say what that was
            if found and looked > most * _FOR_EACH:
                break
            one = _in_line(_line(there.fileno(), first, stop), first, CUT)
            if one is None:
                pass
            elif one == "asked":
                text_follows = False
                asks.append(first)
            else:
                is_known = text_follows if one.kind == "text" else one.kind == "tool" and one.call in calls
                if not is_known and count == most:
                    break
                count += not is_known
                text_follows = one.kind == "text"
                if one.kind == "tool" and one.call is not None:
                    calls.add(one.call)
                end_of_last = max(end_of_last, stop)
                found.append(one)
            begin = first
    found.reverse()
    ordered: list[Said] = []
    before = after
    is_text = True  # what the last look ended with can go on
    for one in found:
        if one.kind == "text":
            one = replace(one, goes_on=is_text and not any(before <= ask < one.line for ask in asks))
        ordered.append(one)
        is_text, before = one.kind == "text", one.line
    # a request behind it is read once more, or the next text would go on with this one
    return Part(ordered, begin, end_of_last if asks and asks[0] >= end_of_last else end)


def joined(before: Sequence[Said], new: Sequence[Said]) -> list[Said]:
    """With what has come since: a text can go on, and a tool can have ended."""
    rows = list(before)
    tools = {one.call: at for at, one in enumerate(rows) if one.kind == "tool"}
    for one in new:
        if one.kind == "text" and one.goes_on and rows and rows[-1].kind == "text":
            last = rows[-1]
            if last.all_text is None:
                text = last.text + one.text
                is_long = len(text) > LONG_TEXT or one.all_text is not None
                rows[-1] = replace(last, text=text[:LONG_TEXT], all_text=last.line if is_long else None)
        elif one.kind == "raw":
            if one.call in tools:
                at = tools[one.call]
                rows[at] = replace(rows[at], output_below=True, failed=one.failed)
            rows.append(one)
        elif one.kind == "tool" and one.call in tools:
            at = tools[one.call]
            rows[at] = _with_news(rows[at], one)
        elif one.kind != "tool" or one.tool is not None:  # else it began before all that is read
            if one.kind == "tool":
                tools[one.call] = len(rows)
            rows.append(one)
    return rows


def whole(file: Path, line: int, part: Cut) -> str | None:
    """All of what was cut: the output that is in this line, or the input or the text that begins there. One line can
    have both an input and an output. None: no line begins there, or it has no such part."""
    with file.open("rb") as there:
        if line > 0:
            there.seek(line - 1)
            if there.read(1) != b"\n":
                return None
        raw = there.readline()
        if not raw.endswith(b"\n"):
            return None
        one = _in_line(raw, line, None)
        if one is None or one == "asked":
            return None
        if part == "output":
            return one.output
        if one.kind != "text":
            return one.text or None
        parts = [one.text]
        for raw in there:
            more = _in_line(raw, line, None) if raw.endswith(b"\n") else None
            if more == "asked" or more is not None and more.kind != "text":
                break
            if more is not None:
                parts.append(more.text)
        return "".join(parts)


def _with_news(one: Said, news: Said) -> Said:
    if news.text:
        one = replace(one, text=news.text, all_text=news.all_text)
    if news.output is not None:
        one = replace(one, output=news.output, all_output=news.all_output, failed=news.failed)
    return replace(one, tool=news.tool or one.tool)


def _end_of_lines(file: int, after: int, size: int) -> int:
    """Where the last line ends that is written to its end."""
    while size > after:
        low = max(after, size - _BLOCK)
        found = os.pread(file, size - low, low).rfind(b"\n")
        if found >= 0:
            return low + found + 1
        size = low
    return after


def _lines_from_the_end(file: int, after: int, end: int) -> Iterator[tuple[int, int]]:
    """Where each line begins and ends, the last one first."""
    block, low = b"", end
    while end > after:
        before = end - 1  # where its own line break is
        while (found := block.rfind(b"\n", 0, max(before - low, 0))) < 0 and low > after:
            size = min(_BLOCK, low - after)
            low -= size
            block = os.pread(file, size, low)
        begin = after if found < 0 else low + found + 1
        yield begin, end
        end = begin


def _line(file: int, begin: int, end: int) -> bytes:
    """At most a little more than what a line may have that is read."""
    size, parts = min(end - begin, _TOO_LARGE + 1), list[bytes]()
    while size > 0 and (part := os.pread(file, size, begin)):
        parts.append(part)
        begin, size = begin + len(part), size - len(part)
    return parts[0] if len(parts) == 1 else b"".join(parts)


def _in_line(raw: bytes, line: int, most: int | None) -> Said | Literal["asked"] | None:
    """`most`: characters of an input or an output. None: all of it. `asked`: what comes next answers something else."""
    if not raw.strip():
        return None
    if len(raw) > _TOO_LARGE:
        if most is None:
            return _raw(raw.decode(errors="replace").rstrip("\r\n"), line, None)
        begins = raw[: 4 * most + 4].decode(errors="replace")
        update = _group(_group(_beginning(begins).get("params")).get("update"))
        call, status = update.get("toolCallId"), update.get("status")
        ended = isinstance(call, str) and status in ("completed", "failed")
        return replace(_raw(begins, line, most), call=call if ended else None, failed=ended and status == "failed")
    try:
        there = json.loads(
            (_shortened(raw) if most is not None and len(raw) > _LARGE else raw).decode(errors="replace")
        )
    except ValueError, RecursionError:
        there = None
    if not isinstance(there, dict):
        return _raw(raw.decode(errors="replace").rstrip("\r\n"), line, most)
    message = cast(dict[str, Any], there)
    if "swarm" in message:
        return _of_the_swarm(message, line)
    if message.keys() == {"output"}:
        return _raw(str(message["output"]), line, most)
    if message.get("method") == "session/prompt":
        return "asked"
    update = _group(_group(message.get("params")).get("update"))
    match update.get("sessionUpdate"):
        case "agent_message_chunk":
            text = _clean(_text_in(update.get("content")))
            is_long = most is not None and len(text) > LONG_TEXT
            return (
                Said("text", line, text[:LONG_TEXT] if is_long else text, all_text=line if is_long else None)
                if text
                else None
            )
        case "tool_call" | "tool_call_update":
            return _of_a_tool(update, line, most)
        case _:
            return None


def _beginning(text: str) -> dict[str, Any]:
    """What can be read of an object in JSON of which only the beginning is there. The agent's programs write what a
    tool's news is about before its output."""
    decoder = json.JSONDecoder()
    there = inner = dict[str, Any]()
    at = 0
    try:
        while text[at] == "{":  # each time around, the value that isn't there to its end
            at += 1
            while True:
                name, at = decoder.raw_decode(text, _after(text, at))
                at = _after(text, at)
                try:
                    inner[name], at = decoder.raw_decode(text, at)
                except ValueError:
                    inner[name] = inner = dict[str, Any]()
                    break
    except ValueError, IndexError, TypeError, RecursionError:
        pass
    return there


def _after(text: str, at: int) -> int:
    """Where the next part of an object begins."""
    found = _BETWEEN.match(text, at)
    return at if found is None else found.end()


def _raw(text: str, line: int, most: int | None) -> Said:
    text, all_text = _cut(text, line, most)
    return Said("raw", line, text, all_text=all_text)


def _of_the_swarm(message: Mapping[str, Any], line: int) -> Said | Literal["asked"]:
    at = message.get("at")
    at = at if isinstance(at, str) else None
    if message["swarm"] == "goes on":
        return Said("again", line, "It goes on", at)
    if message["swarm"] != "ended":
        return "asked"
    if message.get("how") == "handed_in":
        return Said("end", line, "It has finished", at)
    how, why = _HOW.get(str(message.get("how")), "It ended"), message.get("why")  # older ones of a model don't say how
    return Said("end", line, f"{how}: {_clean(str(why))}" if why else how, at)


def _of_a_tool(update: Mapping[str, Any], line: int, most: int | None) -> Said | None:
    call = update.get("toolCallId")
    if not isinstance(call, str):
        return None
    given, title = update.get("rawInput"), update.get("title")
    command = _group(given).get("command")
    title = " ".join(title.split()) if isinstance(title, str) else ""
    if update.get("kind") == "execute":
        title = f"Run {' '.join(command.split()) if isinstance(command, str) and command else title}"
    text, all_text = _cut(_input(update.get("content"), given, most), line, most)
    output = all_output = None
    failed = update.get("status") == "failed"
    if failed or update.get("status") == "completed":
        said = _text_in(update.get("content")) or _text_in(update.get("rawOutput"))
        output, all_output = _cut(_without_fence(said), line, most)
    return Said(
        "tool",
        line,
        text,
        all_text=all_text,
        tool=_clean(title[:LONGEST_TITLE]) or None,
        output=output,
        all_output=all_output,
        failed=failed,
        call=call,
    )


def _input(content: object, given: object, most: int | None) -> str:
    """What a tool changes in files, or else what it was given."""
    each = most if most is None else most + 1
    changes: list[str] = []
    for one in _list(content):
        if _group(one).get("type") == "diff":
            sides = (("-", _group(one).get("oldText")), ("+", _group(one).get("newText")))
            lines = [f"{sign} {it}" for sign, text in sides if isinstance(text, str) for it in _lines(text[:each])]
            changes.append("\n".join(lines))
    if changes:
        return "\n\n".join(changes)
    there = _group(given)
    if isinstance(command := there.get("command"), str):
        return command
    if isinstance(given, dict):
        return "\n".join(f"{name}: {_as_text(value)}" for name, value in there.items())
    return "" if given is None else _as_text(given)


def _lines(text: str) -> list[str]:
    return text.removesuffix("\n").split("\n") if text else []


def _as_text(value: object) -> str:
    return value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)


def _text_in(content: object) -> str:
    """Of a text, a block with one, or a list of those. A block can have another one in it."""
    if isinstance(content, str):
        return content
    if several := _list(content):
        return "\n".join(filter(None, map(_text_in, several)))
    there = _group(content)
    match there.get("type"):
        case "text":
            return str(there.get("text") or "")
        case "image":
            return "[image]"
        case "content":
            return _text_in(_group(there.get("content")))
        case _:
            return ""


def _without_fence(text: str) -> str:
    """The agent's program puts some outputs into a block of code. The end of that is missing when it was cut."""
    if (begins := _FENCE.match(text)) is None:
        return text
    inner = text[begins.end() :]
    end = f"\n{inner}".find(f"\n{begins[1]}")
    if end < 0:
        return inner
    return inner[: max(end - 1, 0)] if inner[end:].strip() == begins[1] else text


def _cut(text: str, line: int, most: int | None) -> tuple[str, int | None]:
    is_long = most is not None and len(text) > most
    return _clean(text[:most] if is_long else text), line if is_long else None


def _clean(text: str) -> str:
    """JSON can have half of an emoji, which can't be sent."""
    return text.encode(errors="replace").decode()


def _shortened(raw: bytes) -> bytes:
    """The same JSON, but with the beginning of each long text. It takes little time and no copy of the whole."""
    parts: list[bytes] = []
    kept = at = 0
    while (quote := raw.find(b'"', at)) >= 0 and (rest := _REST_OF_TEXT.match(raw, quote + 1)) is not None:
        at = rest.end()
        if at - quote > _KEPT:
            signs = _WHOLE_SIGNS.match(raw, quote + 1, quote + 1 + _KEPT)
            assert signs is not None  # it also matches nothing
            parts.append(raw[kept : signs.end()])
            kept = at - 1
    return b"".join([*parts, raw[kept:]])


def _group(value: object) -> dict[str, Any]:
    return cast(dict[str, Any], value) if isinstance(value, dict) else {}


def _list(value: object) -> list[object]:
    return cast(list[object], value) if isinstance(value, list) else []
