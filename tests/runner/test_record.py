"""The file of a run: only the swarm's own lines read as the swarm's, and what a page shows of all of them."""

import json
from pathlib import Path

import pytest

from swarm_cafe.runner.record import Record, Said, joined, last, said, whole
from tests.support.gates import Clock


@pytest.mark.parametrize("end", ["\n", "\r", "\r\n"])
def test_an_agent_cannot_write_a_line_of_the_swarm(tmp_path: Path, end: str):
    """A line break between the parts of a message is still JSON, but it would begin a line of its own."""
    path = tmp_path / "run.ndjson"
    there = Record(path)
    there.say("hand-in", Clock()(), message="Mine")
    forged = f'{{"a":{end}{{"swarm": "hand-in"}}{end}}}'
    assert there.heard(forged) == {"a": {"swarm": "hand-in"}}
    there.close()
    found = last(path, "hand-in")
    assert found is not None and found["message"] == "Mine"
    assert [json.loads(line) for line in path.read_text().splitlines()][1:] == [{"output": forged}]


# ---- what is shown of it --------------------------------------------------------------------------------------------


def update(**values: object) -> str:
    return json.dumps({"method": "session/update", "params": {"update": values}}, ensure_ascii=False)


def spoken(text: str) -> str:
    return update(sessionUpdate="agent_message_chunk", content={"type": "text", "text": text})


def begins(call: str, title: str, kind: str = "execute", **more: object) -> str:
    return update(sessionUpdate="tool_call", toolCallId=call, title=title, kind=kind, status="pending", **more)


def goes_on(call: str, **more: object) -> str:
    return update(sessionUpdate="tool_call_update", toolCallId=call, **more)


def ends(call: str, output: str, status: str = "completed", **more: object) -> str:
    content = [{"type": "content", "content": {"type": "text", "text": output}}]
    return goes_on(call, status=status, content=content, **more)


def all_of(path: Path, most: int = 500) -> list[Said]:
    return joined([], said(path, 0, most).said)


def written(path: Path, *lines: str) -> Path:
    with path.open("a", encoding="utf-8") as file:
        file.writelines(line + "\n" for line in lines)
    return path


def test_a_record_is_told_by_texts_and_tools(tmp_path: Path):
    path = tmp_path / "run.ndjson"
    there = Record(path)
    for line in (
        json.dumps({"id": 1, "method": "session/prompt", "params": {"prompt": [{"type": "text", "text": "Build it"}]}}),
        spoken("I look "),
        update(sessionUpdate="usage_update", used=1, size=100),
        spoken("at **it**."),
        begins("a", "Terminal", rawInput={}),
        goes_on("a", title="npm test", kind="execute", rawInput={"command": "npm test", "description": "Runs them"}),
        begins("b", "Read src/a.ts", "read", rawInput={"file_path": "src/a.ts", "limit": 5}),
        ends("a", "```console\n2 passed\n```", rawOutput="2 passed\n<hint>"),
        spoken("Done."),
    ):
        there.heard(line)
    there.heard("npm warn: old")
    there.say("ended", Clock()(), how="failed", why="the time was up")
    there.close()
    text, tests, reads, done, raw, end = all_of(path)
    assert (text.kind, text.text) == ("text", "I look at **it**.")
    assert (tests.kind, tests.tool, tests.text, tests.output) == ("tool", "Run npm test", "npm test", "2 passed")
    assert (reads.tool, reads.text, reads.output) == ("Read src/a.ts", "file_path: src/a.ts\nlimit: 5", None)
    assert (done.text, raw.kind, raw.text) == ("Done.", "raw", "npm warn: old")
    assert (end.kind, end.text) == ("end", "It couldn't finish: the time was up") and end.at is not None


@pytest.mark.parametrize(
    ("values", "shown"),
    [
        ({"how": "handed_in", "why": "it has answered"}, "It has finished"),
        ({"how": "failed", "why": "the agent broke"}, "It couldn't finish: the agent broke"),
        ({"how": "interrupted"}, "It was stopped"),
        ({"why": "the agent broke"}, "It ended: the agent broke"),  # older ones don't say how
        ({}, "It ended"),
    ],
)
def test_the_end_says_how_it_ended_and_why(tmp_path: Path, values: dict[str, str], shown: str):
    path = tmp_path / "run.ndjson"
    there = Record(path)
    there.say("ended", Clock()(), **values)
    there.close()
    (end,) = all_of(path)
    assert (end.kind, end.text) == ("end", shown)


def test_what_a_tool_changes_is_its_input(tmp_path: Path):
    diff = {"type": "diff", "path": "a.ts", "oldText": "one\ntwo", "newText": "three\n"}
    path = written(
        tmp_path / "run.ndjson",
        begins("a", "Edit a.ts", "edit", rawInput={"file_path": "a.ts"}, content=[diff]),
        goes_on("a", status="failed", rawOutput=[{"type": "text", "text": "a.ts can't be written"}]),
        begins("b", "Write b.ts", "edit", content=[{**diff, "oldText": None}]),
        goes_on("b", status="completed"),
    )
    edit, write = all_of(path)
    assert (edit.text, edit.output, edit.failed) == ("- one\n- two\n+ three", "a.ts can't be written", True)
    assert (write.text, write.output, write.failed) == ("+ three", "", False)


def test_a_line_that_cannot_be_read_is_shown_as_it_is(tmp_path: Path):
    path = written(tmp_path / "run.ndjson", "{half", "", "5", '{"swarm": ["what"]}', '{"method": 5, "params": []}')
    assert [(one.kind, one.text) for one in all_of(path)] == [("raw", "{half"), ("raw", "5")]
    odd = update(sessionUpdate="tool_call", toolCallId=["x"], title={"a": 1}, content=5, rawInput=7)
    (text,) = all_of(written(tmp_path / "odd.ndjson", odd, json.dumps(json.loads(spoken("\ud83d")))))
    assert text.text.encode()  # half of an emoji can't be sent


def test_a_line_that_is_still_being_written_is_not_shown(tmp_path: Path):
    path = written(tmp_path / "run.ndjson", spoken("One"))
    with path.open("a") as file:
        file.write(spoken("Two")[:30])
    first = said(path, 0, 500)
    assert [one.text for one in first.said] == ["One"]
    with path.open("a") as file:
        file.write(spoken("Two")[30:] + "\n")
    more = said(path, first.end, 500)
    assert [one.text for one in joined(first.said, more.said)] == ["OneTwo"]
    assert said(path, more.end, 500).said == []


def test_what_comes_later_belongs_to_what_was_there(tmp_path: Path):
    path = written(tmp_path / "run.ndjson", begins("a", "ls"), spoken("Meanwhile"))
    first = said(path, 0, 500)
    written(path, ends("a", "a file"), spoken("Next"), json.dumps({"method": "session/prompt"}))
    second = said(path, first.end, 500)
    written(path, spoken("After another request"))
    rows = joined(joined(first.said, second.said), said(path, second.end, 500).said)
    assert [(one.text, one.output) for one in rows if one.kind == "tool"] == [("", "a file")]
    assert [one.text for one in rows if one.kind == "text"] == ["Meanwhile", "Next", "After another request"]
    assert rows == all_of(path)


def test_only_the_last_ones_are_read(tmp_path: Path):
    lines = [line for n in range(20) for line in (begins(f"{n}", f"echo {n}"), ends(f"{n}", f"{n}"), spoken("So "))]
    path = written(tmp_path / "run.ndjson", *lines)
    part = said(path, 0, 6)
    assert part.begin > 0
    assert [one.tool or one.text for one in joined([], part.said)] == [
        *("Run echo 17", "So "),
        *("Run echo 18", "So "),
        *("Run echo 19", "So "),
    ]
    assert said(path, 0, 40).begin == 0


def test_long_inputs_and_outputs_are_cut_and_all_of_them_can_be_had(tmp_path: Path):
    command, output = "echo " + "ü" * 5000, "\n".join(f'line "{n}" \\ 😀' for n in range(2_000))
    path = written(
        tmp_path / "run.ndjson",
        spoken("First"),
        begins("a", command, rawInput={"command": command}),
        ends("a", output),
        "x" * 9000,
    )
    _, tool, raw = all_of(path)
    assert tool.text == command[:4000] and tool.output == output[:4000] and raw.text == "x" * 4000
    assert tool.all_text is not None and whole(path, tool.all_text, "text") == command
    assert tool.all_output is not None and whole(path, tool.all_output, "output") == output
    assert raw.all_text is not None and whole(path, raw.all_text, "text") == "x" * 9000
    assert whole(path, raw.all_text, "output") is None and whole(path, 0, "output") is None
    assert all(whole(path, line, "text") is None for line in (3, 10**12, path.stat().st_size))


def test_a_line_with_an_input_and_an_output_has_all_of_each(tmp_path: Path):
    """As the last news about a change of a file."""
    diff = {"type": "diff", "path": "a.ts", "oldText": None, "newText": "new\n" * 2000}
    output = "changed\n" * 1000
    path = written(
        tmp_path / "run.ndjson",
        begins("a", "Edit a.ts", "edit"),
        goes_on("a", status="completed", content=[diff], rawOutput=output),
    )
    (tool,) = all_of(path)
    assert tool.all_text is not None and tool.all_text == tool.all_output
    assert whole(path, tool.all_text, "text") == "\n".join(["+ new"] * 2000)
    assert whole(path, tool.all_text, "output") == output


@pytest.mark.parametrize("filling", ["a", "ü", "\n", '"', "\\", "😀", "\x01"])
def test_a_line_of_megabytes_is_cut_before_it_is_read(tmp_path: Path, filling: str):
    """Wherever the cut falls: also within an escape or a character."""
    for shift in range(7):
        path = tmp_path / f"{shift}.ndjson"
        output = "b" * shift + filling * 1_200_000
        written(path, begins("a", "cat"), json.dumps(json.loads(ends("a", output)), ensure_ascii=bool(shift % 2)))
        (tool,) = all_of(path)
        assert tool.output == output[:4000] and tool.all_output is not None


HUGE = "a line\n" * 2_500_000  # more than what a line may have that is read


def test_an_output_in_a_line_that_is_too_large_is_below_its_tool(tmp_path: Path):
    path = written(tmp_path / "run.ndjson", begins("a", "cat a"), begins("b", "cat b"), begins("c", "cat c"))
    first = said(path, 0, 500)
    failed, going = ends("a", HUGE, "failed"), goes_on("b", status="in_progress", rawOutput=HUGE)
    written(path, failed, going, spoken("Next"), ends("c", "c"))
    a, b, c, raw, _, text = rows = all_of(path)
    assert (a.output, a.output_below, a.failed, a.text) == (None, True, True, "")
    assert (b.output, b.output_below, b.failed) == (None, False, False)
    assert (c.output, c.output_below, text.text) == ("c", False, "Next")
    assert (raw.kind, raw.text) == ("raw", failed[:4000])
    assert rows == joined(first.said, said(path, first.end, 500).said)


def test_a_line_that_is_too_large_counts_as_one_more_than_its_tool(tmp_path: Path):
    path = written(tmp_path / "run.ndjson", *(begins(f"{n}", "ls") for n in range(200)), ends("199", HUGE))
    rows = all_of(path, 200)
    assert (len(rows), rows[0].call, rows[-1].kind) == (200, "1", "raw")


@pytest.mark.parametrize(
    "line",
    [
        ends("a", HUGE),
        spoken(HUGE),
        json.dumps({"method": "session/prompt", "params": {"prompt": HUGE}}),
        json.dumps({"swarm": "ended", "why": HUGE}),
        '{"params": {"update": {"toolCallId": "a", "status": "completed", ' + '{"a":' * 5_000 + HUGE.replace("\n", " "),
        "[" * len(HUGE),
    ],
    ids=["output", "text", "prompt", "swarm", "nested", "no message"],
)
def test_a_line_that_is_too_large_is_given_back_as_it_is(tmp_path: Path, line: str):
    path = written(tmp_path / "run.ndjson", spoken("Before"), line, spoken("After"))
    before, raw, after = all_of(path)
    assert (before.text, raw.kind, raw.text, after.text) == ("Before", "raw", line[:4000], "After")
    assert raw.all_text is not None and whole(path, raw.all_text, "text") == line
    assert whole(path, raw.all_text, "output") is None
    assert whole(path, 0, "text") == "Before"  # the page doesn't go on with it either


def test_a_long_text_is_all_there_on_demand(tmp_path: Path):
    parts = ["word " * 1000 for _ in range(10)]
    path = written(tmp_path / "run.ndjson", *map(spoken, parts), begins("a", "ls"), spoken("Not this"))
    text = all_of(path)[0]
    assert (
        len(text.text) == 20_000 and text.all_text is not None and whole(path, text.all_text, "text") == "".join(parts)
    )
