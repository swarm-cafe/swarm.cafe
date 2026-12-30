"""The page of a run: what its agent said and did, also while it goes on."""

import json
import time
from collections.abc import Mapping
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

import pytest

from swarm_cafe.chat.chat import RunFacts
from swarm_cafe.chat.team import HUMAN
from swarm_cafe.core import inputs as i
from swarm_cafe.runner.record import CUT, Record
from swarm_cafe.website import server
from swarm_cafe.website.data import Missing, RunPage, TicketLine
from swarm_cafe.website.pages import page
from swarm_cafe.website.pages.run import MOST
from tests.runner.test_record import begins, ends, spoken, written
from tests.site.conftest import Site, looking
from tests.site.test_board import built
from tests.site.test_chat_pages import new_id, says
from tests.site.test_history import takes
from tests.site.test_writing import breaks
from tests.support.projects import OneOfThem, Together


def shown(there: Together, address: str) -> RunPage:
    with looking(there) as read:
        found = page(read, address)
    assert isinstance(found, RunPage), found
    return found


def file_in(shop: OneOfThem) -> Path:
    shop.home.runs.mkdir(parents=True, exist_ok=True)
    return shop.home.runs / f"{new_id()}.ndjson"


def works(shop: OneOfThem, ticket: int, role: str = "coder", employee: str = "Ada") -> tuple[int, Path]:
    """The run of somebody who begins to work on it, and its file."""
    work, file = takes(shop, ticket, role, employee), file_in(shop)
    given = {"provider": "claude", "model": "opus", "effort": "high", "file": str(file)}
    return shop._hand(i.RunStarted, ticket=ticket, work=work, **given), file  # pyright: ignore[reportPrivateUsage]


def output(site: Site, run: str, line: int, part: str = "output") -> Any:
    return site.get(f"/api/output?{urlencode({'run': run, 'line': line, 'part': part})}")


def test_a_run_says_who_works_on_what_and_what_was_done(there: Together):
    shop = there["shop"]
    _, _, (task, _) = built(shop)
    run, file = works(shop, task)
    record = Record(file)
    record.heard(spoken("I look at it."))
    record.heard(begins("a", "npm test"))
    record.heard("not JSON")
    found = shown(there, f"/p/shop/runs/{run}")
    assert (found.who, found.employee, found.model, found.effort) == ("Ada", True, "opus", "high")
    assert (found.its.what, found.its.ticket) == ("builds", TicketLine(task, "task", "Task 0", "in_progress", ()))
    assert found.goes_on and found.its.ended is None and found.its.how is None and found.note is None
    assert [(one.kind, one.tool or one.text) for one in found.said] == [
        ("text", "I look at it."),
        ("tool", "Run npm test"),
        ("raw", "not JSON"),
    ]

    record.say("ended", there.clock(), how="handed_in", why="handed in")
    record.close()
    shop._hand(i.RunEnded, ticket=task, run=run, how="handed_in")  # pyright: ignore[reportPrivateUsage]
    found = shown(there, f"/p/shop/runs/{run}")
    assert (found.its.what, found.its.how, found.goes_on) == ("worked on", "finished", False)
    assert found.its.ended is not None and found.said[-1].text == "It has finished"


@pytest.mark.rule("R10.10-2")
def test_a_run_is_followed_while_it_goes_on(there: Together, its_site: Site):
    """Nothing is saved in a database meanwhile, only its file grows."""
    shop = there["shop"]
    _, _, (task, _) = built(shop)
    run, file = works(shop, task)
    written(file, spoken("One"))
    with its_site.live(f"/p/shop/runs/{run}") as live:
        assert [one["text"] for one in live.until(1)["page"]["said"]] == ["One"]
        written(file, spoken(" and two"), begins("a", "ls"))
        said = live.until(2, 2)["page"]["said"]
        assert [(one["text"], one["output"]) for one in said] == [("One and two", None), ("", None)]
        written(file, ends("a", "a file"))
        assert live.until(3, 2)["page"]["said"][1]["output"] == "a file"
        time.sleep(3 * server.LOOKS)
        assert len(live.sent) == 3


def test_a_run_whose_file_comes_later_is_followed(there: Together, its_site: Site):
    shop = there["shop"]
    _, _, (task, _) = built(shop)
    run, file = works(shop, task)
    with its_site.live(f"/p/shop/runs/{run}") as live:
        first = live.until(1)["page"]
        assert first["said"] == [] and first["note"] is None
        written(file, spoken("One"))
        assert live.until(2, 2)["page"]["said"][0]["text"] == "One"


def test_a_run_whose_file_is_gone_says_so(there: Together):
    shop = there["shop"]
    _, _, (task, _) = built(shop)
    run, file = works(shop, task)
    shop._hand(i.RunEnded, ticket=task, run=run, how="handed_in")  # pyright: ignore[reportPrivateUsage]
    found = shown(there, f"/p/shop/runs/{run}")
    assert found.said == () and found.note is not None and str(file) in found.note and "gone" in found.note


def test_a_long_run_begins_with_its_end(there: Together):
    shop = there["shop"]
    _, _, (task, _) = built(shop)
    run, file = works(shop, task)
    written(file, *(begins(f"{n}", f"echo {n}") for n in range(MOST + 5)))
    found = shown(there, f"/p/shop/runs/{run}")
    assert (len(found.said), found.more, found.said[0].tool) == (MOST, True, "Run echo 5")
    found = shown(there, f"/p/shop/runs/{run}?lines={2 * MOST}")
    assert (len(found.said), found.more) == (MOST + 5, False)


def test_all_of_a_run_with_large_lines_can_be_reached(there: Together):
    """Fewer than were asked for are read of those, so the page can't tell from their number how many to ask for."""
    shop = there["shop"]
    _, _, (task, _) = built(shop)
    run, file = works(shop, task)
    written(file, *(line for n in range(30) for line in (begins(f"{n}", f"echo {n}"), ends(f"{n}", "x" * 1_000_000))))
    found = shown(there, f"/p/shop/runs/{run}")
    assert found.more and found.most == MOST and len(found.said) < 10
    clicks = 0
    while found.more:
        before, clicks = len(found.said), clicks + 1
        found = shown(there, f"/p/shop/runs/{run}?lines={found.most + MOST}")
        assert len(found.said) > before
    assert clicks > 1 and len(found.said) == 30


def test_all_of_a_long_output_is_a_file(there: Together, its_site: Site):
    shop = there["shop"]
    _, _, (task, _) = built(shop)
    run, file = works(shop, task)
    text = "<script>ü</script>\n" * 1000
    written(file, begins("a", "cat"), ends("a", text))
    address = f"/p/shop/runs/{run}"
    (tool,) = shown(there, address).said
    assert tool.output == text[:CUT] and tool.all_output is not None
    answer = output(its_site, address, tool.all_output)
    assert (answer.status, answer.body.decode()) == (200, text)
    assert answer.headers["Content-Type"] == "text/plain; charset=utf-8"
    assert answer.headers["Content-Disposition"] == f'attachment; filename="run-{run}.txt"'
    assert output(its_site, address, tool.all_output + 1).status == 404
    assert output(its_site, "/p/shop/runs/999", 0).status == 404
    assert output(its_site, "/p/shop/channels/general", 0).status == 404
    assert its_site.get("/api/output").status == its_site.get("/api/output?run=x&line=y&part=text").status == 400
    assert output(its_site, address, tool.all_output, "both").status == 400
    assert output(its_site, address, tool.all_output, "text").status == 404
    foreign = {"Sec-Fetch-Site": "cross-site"}
    assert its_site.get(f"/api/output?{urlencode({'run': address, 'line': 0, 'part': 'text'})}", foreign).status == 403


def test_all_of_a_line_that_is_too_large_is_a_file(there: Together, its_site: Site):
    shop = there["shop"]
    _, _, (task, _) = built(shop)
    run, file = works(shop, task)
    line = ends("a", "a line\n" * 2_500_000)
    written(file, begins("a", "cat"), line)
    address = f"/p/shop/runs/{run}"
    tool, raw = shown(there, address).said
    assert tool.output is None and tool.output_below
    assert raw.kind == "raw" and raw.all_text is not None
    answer = output(its_site, address, raw.all_text, "text")
    assert answer.status == 200 and answer.body.decode() == line


@pytest.mark.parametrize("run", ["999", "one", "import-1", "import-..", "..%2Fsecret", "import-..%2F..%2Fsecret"])
def test_an_address_of_no_run(there: Together, run: str):
    there["shop"].home.runs.mkdir(parents=True, exist_ok=True)
    for name in ("secret", "secret.jsonl"):
        (there["shop"].home.folder / name).write_text("{}\n")
    for address in (f"/p/shop/runs/{run}", f"/runs/{run}", f"/p/nothing/runs/{run}"):
        with looking(there) as read:
            assert isinstance(page(read, address), Missing)


# ---- other runs than those on a ticket ------------------------------------------------------------------------------


def session(chat: Any, file: Path) -> int:
    (wait,) = chat.sessions()
    facts = RunFacts(provider="scripted", model="one", effort=None, file=str(file))
    return chat.start_session(new_id(), facts, wait.employee, [one.id for one in wait.messages])


def test_a_run_of_the_chat_says_where_it_answers(there: Together):
    shop = there["shop"]
    first = says(there, HUMAN, "@quinn is it tested?")
    run = session(shop.core.chat, file_in(shop))
    found = shown(there, f"/p/shop/runs/{run}")
    assert (found.who, found.its.what, found.its.ticket) == ("Quinn", "answers in #general", None)
    says(there, "Quinn", "Yes", first, run=run)
    shop.core.chat.end_session(run, i.RunEnded(id=new_id(), run=run, how="handed_in"))
    assert shown(there, f"/p/shop/runs/{run}").its.what == "answered in #general"


def test_the_run_of_an_import(there: Together):
    runs = there["shop"].home.runs
    runs.mkdir(parents=True, exist_ok=True)
    end = {"swarm": "ended", "at": "2026-01-01T00:00:00+00:00", "how": "interrupted", "why": "an account"}
    for name in ("import-1.jsonl", "import-2.jsonl"):
        written(runs / name, spoken("I look for its tests."))
    found = shown(there, "/p/shop/runs/import-2")
    assert (found.who, found.employee, found.its.what, found.goes_on) == ("An agent", False, "imports shop", True)
    assert [one.text for one in found.said] == ["I look for its tests."]
    before = shown(there, "/p/shop/runs/import-1")
    assert not before.goes_on and before.its.what == "imported shop"  # another one came after it

    written(runs / "import-2.jsonl", json.dumps(end))
    found = shown(there, "/p/shop/runs/import-2")
    assert (found.its.what, found.goes_on) == ("imported shop", False)
    written(runs / "import-2.jsonl", json.dumps({"swarm": "goes on", "at": end["at"]}))
    found = shown(there, "/p/shop/runs/import-2")
    assert (found.its.what, found.goes_on) == ("imports shop", True)


def test_the_import_of_a_project_that_nobody_works_in_yet(there: Together):
    there.shared.comes_to("blog", "importing", None)
    runs = there.home.project("blog").runs
    runs.mkdir(parents=True)
    written(runs / "import-1.jsonl", spoken("I look for its tests."))
    assert shown(there, "/p/blog/runs/import-1").goes_on


def test_a_run_of_the_assistant(there: Together, tmp_path: Path):
    chat = there.outer.help.chat
    chat.hand_in(there.post("What is an epic?"))
    file = written(tmp_path / "run.jsonl", spoken("I read about it."))
    run = session(chat, file)
    found = shown(there, f"/runs/{run}")
    assert (found.project, found.who, found.employee) == (None, "assistant", False)
    assert (found.its.what, found.its.run, found.goes_on) == ("answers in #help", f"/runs/{run}", True)
    assert [one.text for one in found.said] == ["I read about it."]


def test_nothing_goes_on_in_a_project_that_does_not_run(there: Together):
    shop = there["shop"]
    _, _, (task, _) = built(shop)
    run, file = works(shop, task)
    written(file, spoken("One"))
    breaks(there)
    found = shown(there, f"/p/shop/runs/{run}")
    assert not found.goes_on and [one.text for one in found.said] == ["One"]


# ---- large records --------------------------------------------------------------------------------------------------


def memory(what: str) -> int:
    """Of this process, in bytes. `what`: VmRSS is now, VmHWM the most until now."""
    line = next(one for one in Path("/proc/self/status").read_text().splitlines() if one.startswith(what))
    return int(line.split()[1]) * 1024


def large(file: Path, what: str) -> None:
    with file.open("w") as there:
        if what == "100 MB":
            some = "".join(
                f"{one}\n" for n in range(50) for one in (begins(f"{n}", "ls"), ends(f"{n}", "a file\n" * 500))
            )
            while there.tell() < 100_000_000:
                there.write(some)
        else:
            signs: Mapping[str, str] = {"a line of 10 MB": "a line\n", "with emoji": 'ü "x" 😀\n'}
            text = signs[what] * (10_000_000 // len(signs[what].encode()))
            there.write(f"{begins('a', 'cat')}\n{ends('a', text)}\n")


@pytest.mark.slow
@pytest.mark.parametrize("what", ["100 MB", "a line of 10 MB", "with emoji"])
def test_a_large_record_opens_at_once(there: Together, its_site: Site, what: str):
    shop = there["shop"]
    _, _, (task, _) = built(shop)
    run, file = works(shop, task)
    with its_site.live("/p/shop/board/tasks") as live:
        live.until(1)
    large(file, what)
    Path("/proc/self/clear_refs").write_text("5")  # the most memory until now is that of now
    before, begun = memory("VmRSS"), time.monotonic()
    with its_site.live(f"/p/shop/runs/{run}") as live:
        found = live.until(1)["page"]
        took = time.monotonic() - begun
        assert found["said"][-1]["tool"] in ("Run cat", "Run ls") and found["said"][-1]["output"]
    assert took < 1
    assert memory("VmHWM") - before < 50_000_000
