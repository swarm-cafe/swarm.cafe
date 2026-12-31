from pathlib import Path

import pytest

from checks import document

PATH = Path(__file__).resolve().parents[2] / "docs/implementation/workflow.md"
SHARED = {"cancel", "ask", "clash"}


def changed(tmp_path: Path, old: str, new: str) -> Path:
    text = PATH.read_text()
    assert text.count(old) == 1, f"{text.count(old)} times in the document: {old}"
    path = tmp_path / "workflow.md"
    path.write_text(text.replace(old, new))
    return path


def names(machine: document.DocMachine, state: str) -> set[str]:
    return {name for source, name in machine.transitions if source == state}


def test_every_state_and_transition_is_read():
    machines = document.read(PATH).machines
    assert {level: len(machine.states) for level, machine in machines.items()} == {"epic": 11, "story": 7, "task": 9}
    epic, story, task = machines["epic"], machines["story"], machines["task"]
    others = {"merged-by-hand", "interfered"}  # what somebody else does, in a table of its own for many states
    half_way = {f"{name}-half-way" for name in ("ci-passed", "ci-failed", "mr-findings", "mr-approved")}
    half_way |= {"mr-changes-requested-half-way"}
    reviewed = {"mr-findings", "mr-changes-requested", "needs-explanation"}
    assert names(epic, "ci") == {"ci-passed", "ci-failed"} | reviewed | others | SHARED
    assert names(epic, "release") == {"main-moved", "merged", "needs-approval"} | half_way | others | SHARED - {"clash"}
    assert names(epic, "backlog") == {"agreed", "ready-at-once", "proposal-approved", "merged-by-hand"} | SHARED
    assert {"merged-by-hand", "interfered", "drop-wanted", "reopen-wanted"} <= names(epic, "blocked")
    assert names(epic, "done") == names(epic, "cancelled") == set()
    assert names(story, "blocked") == {"answered", "cancel"}
    assert (
        names(task, "qa_review") == {"qa-approved", "qa-approved-to-ci", "qa-findings", "qa-findings-to-lead"} | SHARED
    )
    passed = epic.transitions["ci", "ci-passed"]
    assert (passed.name, passed.source, passed.target, passed.kind) == ("ci-passed", "ci", "release", "code")
    assert passed.applies_when.startswith("it's the epic's turn")
    assert task.transitions["blocked", "answered"].target is None
    assert task.transitions["ready", "cancel"].target == "cancelled"
    assert epic.transitions["blocked", "drop-wanted"].target is None
    assert epic.transitions["release", "interfered"].target == "blocked"


def test_definitions_are_read_and_can_be_shared():
    epic = document.read(PATH).machines["epic"]
    agreed = epic.transitions["backlog", "agreed"].definition
    assert agreed is not None
    assert agreed.example_applies == '"Yes, build it like that."'
    assert agreed.applies_when.startswith("you clearly said yes")
    in_ci, waiting = epic.transitions["ci", "mr-findings"], epic.transitions["blocked", "mr-findings-while-waiting"]
    assert in_ci.definition is not None
    assert in_ci.definition == waiting.definition
    assert epic.transitions["blocked", "answered"].definition is not None
    assert epic.transitions["ci", "ci-passed"].definition is None


def test_priorities_are_read():
    machines = document.read(PATH).machines
    ci = machines["epic"].priorities["ci"]
    assert {("mr-findings", "ci-failed"), ("ci-failed", "ci-passed"), ("mr-findings", "ci-passed")} <= set(ci)
    assert {("cancel", "ask"), ("cancel", "ci-passed"), ("ask", "mr-findings")} <= set(ci)
    assert ("ci-passed", "ci-failed") not in ci
    assert {("merged-by-hand", "interfered"), ("interfered", "cancel"), ("merged-by-hand", "ci-passed")} <= set(ci)
    assert not {("cancel", "interfered"), ("cancel", "merged-by-hand"), ("ask", "interfered")} & set(ci)
    blocked = machines["epic"].priorities["blocked"]
    assert {("changes-wanted", "mr-findings-while-waiting"), ("mr-findings-while-waiting", "mr-approved")} <= set(
        blocked
    )
    assert ("answered", "findings-accepted") in blocked
    assert not {("approved", "mr-approved"), ("mr-approved", "approved")} & set(blocked)
    assert set(machines["task"].priorities["release"]) == {
        ("merged", "merge-failed"),
        ("cancel", "merged"),
        ("cancel", "merge-failed"),
    }


def test_assumptions_are_read():
    read = document.read(PATH)
    assert read.assumptions["OneAgentAtATime"] and read.assumptions["BranchIsFixedAfterBuilding"]
    assert not read.assumptions["EpicFinishes"] and not read.assumptions["WaitingHoldsUpNobody"]
    assert read.machines["epic"].states["product_review"].assumptions == [
        "NothingOpenInReview",
        "StoriesBuiltForReview",
    ]
    assert read.machines["task"].states["blocked"].assumptions == []


def test_what_a_state_is_for_is_its_first_paragraph():
    story = document.read(PATH).machines["story"].states
    assert story["ready"].meaning == "The story waits for its epic to start."
    assert story["in_progress"].meaning.startswith(
        "The dev lead creates the tasks, and the coders build and test them."
    )
    assert story["in_progress"].meaning.endswith("only the new tasks.")


def test_a_transition_without_a_definition_fails(tmp_path: Path):
    row = "| `code-approved` | qa_review | code | the dev lead has no findings |\n"
    with pytest.raises(document.DocumentError, match="code-approved"):
        document.read(changed(tmp_path, row, ""))
    with pytest.raises(document.DocumentError, match="code-approved"):
        document.read(changed(tmp_path, row, "| `code-approved` | qa_review | code | |\n"))


def test_a_state_without_a_definition_fails(tmp_path: Path):
    with pytest.raises(document.DocumentError, match="task: done is in the diagram, but has no section"):
        document.read(changed(tmp_path, "### Task: done\n", "### The end of a task\n"))
    with pytest.raises(document.DocumentError, match="task: nothing says what ready is for"):
        document.read(
            changed(
                tmp_path,
                next(
                    line for line in PATH.read_text().splitlines(True) if line.startswith("The task waits for a coder.")
                ),
                "",
            )
        )


@pytest.mark.parametrize(
    "line",
    [
        "- **Applies when** you clearly approved merging this epic.\n",
        "- **Doesn't apply when** you asked a question or set a condition that isn't met yet.\n",
        '- **Example, applies:** "Ok, merge it."\n',
        '- **Example, doesn\'t apply:** "What happens to the old settings?"\n',
    ],
)
def test_an_llm_transition_needs_when_when_not_and_an_example_of_each(tmp_path: Path, line: str):
    with pytest.raises(document.DocumentError, match="`approved`"):
        document.read(changed(tmp_path, line, ""))


def test_a_definition_of_nothing_fails(tmp_path: Path):
    with pytest.raises(document.DocumentError, match="agred"):
        document.read(changed(tmp_path, "#### Epic: `agreed`", "#### Epic: `agreed` and `agred`"))


@pytest.mark.parametrize(
    ("old", "new", "named"),
    [
        ("    qa_review --> ci : qa-approved\n", "", "qa-approved"),
        ("    qa_review --> ci : qa-approved\n", "    qa_review --> release : qa-approved\n", "qa-approved"),
        ("    ready --> in_progress : take\n", "    ready --> in_progress : take, grab\n", "grab"),
    ],
)
def test_tables_and_diagrams_agree(tmp_path: Path, old: str, new: str, named: str):
    with pytest.raises(document.DocumentError, match=named):
        document.read(changed(tmp_path, old, new))


def test_a_priority_of_an_unknown_transition_fails(tmp_path: Path):
    path = changed(tmp_path, "Priority: `merged` before `merge-failed`.", "Priority: `merged` before `merge-lost`.")
    with pytest.raises(document.DocumentError, match="merge-lost"):
        document.read(path)


def test_an_unknown_assumption_fails(tmp_path: Path):
    path = changed(tmp_path, "| engineering manager | `EpicNeverStuck`,", "| engineering manager | `EpicNeverStucc`,")
    with pytest.raises(document.DocumentError, match="EpicNeverStucc"):
        document.read(path)
