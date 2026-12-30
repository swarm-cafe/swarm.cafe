"""Claude, started by ACPX through @agentclientprotocol/claude-agent-acp.

How its errors read. No spike has seen a usage limit yet:
- https://code.claude.com/docs/en/errors, "Usage limits" and "Server errors", has the texts: "You've hit your session
  limit · resets 3:45pm". That time has no date and no time zone, so it isn't used.
- The adapter (0.119.2, dist/quota-status.js and dist/result-end.js) turns a used-up limit into the error -32003, with
  the time as `data.resetsAt` and what Claude Code said as `data.rateLimit`, where `resetsAt` is in seconds since 1970.
  Other failed requests are -32603, with their kind as `data.errorKind`.
- A sign-in that is refused is -32000 only when the text says to run /login. An expired or revoked token is -32603 with
  the kind `authentication_failed`, and an organization that doesn't allow subscriptions `oauth_org_not_allowed`. A 403
  can also come from a proxy or a firewall, so it only counts as a refused sign-in if it says "revoked".
"""

import re
from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from threading import Event
from typing import Any, cast

from swarm_cafe.providers import Trouble, claude_login
from swarm_cafe.settings import Model

_SIGN_IN = -32000
_USED_UP = -32003
_FAILED = -32603
_LIMIT = re.compile(r"\bYou've hit your\b")
_REFUSED = ("authentication_failed", "oauth_org_not_allowed")
_FORBIDDEN = re.compile(r"\b403\b")
_REVOKED = re.compile(r"\brevoked\b", re.IGNORECASE)
_BUSY = re.compile(r"\bAPI Error: .*(\b5\d\d\b|\boverloaded\b|\btemporarily limiting\b)", re.IGNORECASE)


class Claude:
    name = "claude"
    models = ("fable", "opus", "sonnet", "haiku")
    efforts = ("low", "medium", "high", "xhigh", "max")
    secret_variable = "CLAUDE_CODE_OAUTH_TOKEN"
    cheapest = Model("claude", "sonnet", "low")

    def login(self, show: Callable[[str], None], ask: Callable[[str], str], stop: Event) -> str:
        return claude_login.login(show, ask, stop)

    def ready_to_login(self) -> None:
        claude_login.program()

    def agent(self, model: Model) -> list[str]:
        return ["--model", model.name, "claude"]

    def trouble(self, line: Mapping[str, Any]) -> Trouble | None:
        error = _group(line.get("error"))
        code, text, data = error.get("code"), str(error.get("message") or ""), _group(error.get("data"))
        kind = data.get("errorKind")
        if code == _SIGN_IN:
            return Trouble("sign_in", text, None)
        if code == _USED_UP or code == _FAILED and _LIMIT.search(text):
            return Trouble("usage_limit", text, _reset(data))
        if code == _FAILED and kind in _REFUSED and (_REVOKED.search(text) or not _FORBIDDEN.search(text)):
            return Trouble("sign_in", text, None)
        if code == _FAILED and (kind in ("rate_limit", "overloaded", "server_error") or _BUSY.search(text)):
            return Trouble("passing", text, None)
        return None


def _reset(data: Mapping[str, Any]) -> datetime | None:
    try:
        until = datetime.fromisoformat(data["resetsAt"])
        if until.tzinfo is not None:
            return until
    except KeyError, TypeError, ValueError:
        pass
    try:
        return datetime.fromtimestamp(_group(data.get("rateLimit"))["resetsAt"], UTC)
    except KeyError, TypeError, ValueError, OverflowError, OSError:
        return None


def _group(value: object) -> dict[str, Any]:
    return cast(dict[str, Any], value) if isinstance(value, dict) else {}
