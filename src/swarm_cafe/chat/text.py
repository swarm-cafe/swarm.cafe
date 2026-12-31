"""Finds the tags and references in a message, where what is in code is neither, and makes an extract readable."""

import re
import unicodedata
from collections.abc import Callable

# a block that never ends goes on to the end of the text; code within a line never goes past an empty one.
# A line that begins with ``` and has another backtick after it starts no block: that's code within the line.
# In a list or a quote, a block begins behind their markers or further to the right, and so does its end
_FENCE = r"`{3,}(?=[^`\n]*$)|~{3,}"
_BLOCK = re.compile(
    rf"^ {{0,3}}({_FENCE}).*?(?:^ {{0,3}}\1[`~]*[ \t]*$|\Z)"
    rf"|^(?:[ \t>]|[-*+][ \t]|[0-9]{{1,9}}[.)][ \t])*({_FENCE}).*?(?:^[ \t>]*\2[`~]*[ \t]*$|\Z)",
    re.MULTILINE | re.DOTALL,
)
_INLINE = re.compile(r"(?<!`)(`+)(?!`)(?:(?!\n\s*\n).)+?(?<!`)\1(?!`)", re.DOTALL)
_TAG = re.compile(r"(?<![\w@/.+-])@(\w+(?:\.?-+\w+)*)")
_REFERENCE = re.compile(r"(?<![\w#/&])#([0-9]{1,18})(?!\w)")

# a limit on what is between two signs, since looking for the second one takes too long in a text with many of them
_AT_THE_START = re.compile(r"^[ \t]*(?:```.*|~~~.*|#{1,6} |> ?|[-*+] )", re.MULTILINE)
_AROUND = re.compile(r"(\*\*|`)(?=\S)(.{1,600}?)(?<=\S)\1")


def folded(name: str) -> str:
    """The same for every way to write a name: in upper or lower case, and with ö as one character or as two."""
    return unicodedata.normalize("NFC", unicodedata.normalize("NFC", name).casefold())


def without_signs(text: str) -> str:
    """Without the most common signs of its formatting, for an extract on one line."""
    plain = _AT_THE_START.sub("", text)
    return _AROUND.sub(r"\2", plain)


def tags(text: str) -> list[str]:
    """In order, each once. Whether somebody has that tag, only the team knows."""
    prose = _without_code(unicodedata.normalize("NFC", text))
    return list(dict.fromkeys(folded(tag) for tag in _TAG.findall(prose)))


def references(text: str) -> list[int]:
    """The numbers of tickets, in order, each once. Whether there is such a ticket, only the database knows."""
    return list(dict.fromkeys(int(number) for number in _REFERENCE.findall(_without_code(text))))


def with_names(text: str, name: Callable[[str], str]) -> str:
    """The same text with something else for each tag. What is in code stays as it is."""
    return _outside(_BLOCK, text, lambda prose: _outside(_INLINE, prose, lambda rest: _TAG.sub(_as(name), rest)))


def _as(name: Callable[[str], str]) -> Callable[[re.Match[str]], str]:
    return lambda found: name(folded(found[1]))


def _outside(code: re.Pattern[str], text: str, change: Callable[[str], str]) -> str:
    parts, end = list[str](), 0
    for found in code.finditer(text):
        parts += [change(text[end : found.start()]), found[0]]
        end = found.end()
    return "".join([*parts, change(text[end:])])


def _without_code(text: str) -> str:
    return _INLINE.sub("`", _BLOCK.sub("`", text))
