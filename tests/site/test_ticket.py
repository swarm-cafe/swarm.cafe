"""An opened ticket: what it says, what belongs to it, its reviews, its history and its comments."""

from pathlib import Path
from urllib.parse import urlencode

import pytest

from swarm_cafe.chat.chat import Place, Post, Seen
from swarm_cafe.chat.team import HUMAN
from swarm_cafe.core import inputs as i
from swarm_cafe.runner.record import CUT
from swarm_cafe.website.data import FindingShown, RuleShown, TicketShown
from swarm_cafe.website.pages.ticket import failed_last, reviews
from tests.site.conftest import Site
from tests.site.test_board import board, built
from tests.site.test_chat_pages import leaves, new_id
from tests.site.test_history import runs, takes
from tests.site.test_writes import message
from tests.site.test_writing import answers, breaks
from tests.support.played import run
from tests.support.projects import OneOfThem, Together
from tests.support.scripts import DETOURS
from tests.support.team import open_core
from tests.support.world import MAIN, SHA, World


def ticket(there: Together, number: int) -> TicketShown:
    found = board(there, f"/p/shop/tickets/{number}").ticket
    assert found is not None
    return found


def hands(shop: OneOfThem, given: i.Input) -> None:
    shop.core.hand_in(given)
    shop.core.run_until_quiet()


def reviewed(shop: OneOfThem, task: int) -> tuple[int, int]:
    """Ada builds it, and Dan has a finding. Gives back their runs."""
    building = runs(shop, task, takes(shop, task, "coder", "Ada"))
    hands(shop, i.RunEnded(id=new_id(), ticket=task, run=building, how="handed_in"))
    hands(shop, i.Commit(id=new_id(), ticket=task, sha="c1", branch="swarm/task", tests={1: ("a test",)}))
    hands(shop, i.CheckResult(id=new_id(), ticket=task, role="coder", sha="c1", ok=True))
    reviewing = runs(shop, task, takes(shop, task, "dev_lead", "Dan"))
    hands(shop, i.RunEnded(id=new_id(), ticket=task, run=reviewing, how="handed_in"))
    finding = i.Problem("It breaks for empty carts", "cart.py:12", "Return early")
    given = {"ticket": task, "role": "dev_lead", "sha": "c1", "findings": (finding,)}
    hands(shop, i.Review(id=new_id(), **given, text="Nearly there"))
    return building, reviewing


@pytest.mark.rule("R10.6-1")
def test_a_ticket_says_everything_about_itself(there: Together):
    shop = there["shop"]
    epic, story, (first, second) = built(shop)
    found = ticket(there, epic)
    assert (found.level, found.title, found.state, found.text) == ("epic", "An epic", "in_progress", "What it's for")
    assert found.parents == () and [(one.id, one.level) for one in found.children] == [(story, "story")]

    found = ticket(there, story)
    assert found.rules == (RuleShown(1, "It works"),)
    assert [one.id for one in found.parents] == [epic] and [one.id for one in found.children] == [first, second]
    assert [(one.title, one.state) for one in found.children] == [("Task 0", "ready"), ("Task 1", "ready")]

    takes(shop, first, "coder", "Ada")
    found = ticket(there, first)
    assert [(one.id, one.level) for one in found.parents] == [(epic, "epic"), (story, "story")]
    assert (found.who, found.waits_for, found.children) == (("Ada",), None, ())
    assert [(one.who, one.text) for one in found.history][-1] == ("Ada", "began to build it")
    assert found.comments == () and found.can_write and found.note is None


def test_a_ticket_opens_the_board_of_its_level(there: Together):
    epic, story, (task, _) = built(there["shop"])
    for number, level in ((epic, "epics"), (story, "stories"), (task, "tasks")):
        found = board(there, f"/p/shop/tickets/{number}")
        assert found.level == level and found.ticket is not None and found.ticket.id == number
        assert board(there, f"/p/shop/board/{level}/{number}") == found


@pytest.mark.rule("R10.6-3")
def test_a_review_shows_its_result_and_its_findings(there: Together):
    shop = there["shop"]
    _, _, (task, _) = built(shop)
    _, reviewing = reviewed(shop, task)
    (review,) = ticket(there, task).reviews
    assert (review.who, review.approved, review.text) == ("Dan", False, "Nearly there")
    assert review.findings == (FindingShown("It breaks for empty carts", "cart.py:12", "Return early", None, False),)
    assert review.run == f"/p/shop/runs/{reviewing}"


@pytest.mark.rule("R7.3-2")
def test_an_epic_lists_what_ci_fixed(there: Together):
    shop, world = there["shop"], World()
    epic, fixes = world.epic("ci", turn=True), ("An import was missing", "A name was misspelled")
    world.save(shop.store)
    assert ticket(there, epic).small_fixes == ()
    for fix in fixes:
        shop.core.hand_in(i.CiResult(id=new_id(), ticket=epic, ok=True, sha=SHA, base=MAIN, small_fixes=(fix,)))
    assert ticket(there, epic).small_fixes == fixes


@pytest.mark.rule("R10.6-4", "R4.7-2", "R10.10-1")
def test_the_history_leads_to_every_run_that_worked_on_it(there: Together):
    shop = there["shop"]
    _, _, (task, _) = built(shop)
    building, reviewing = reviewed(shop, task)
    again = runs(shop, task, takes(shop, task, "coder", "Bo"))
    found = [(one.who, one.text, one.run) for one in ticket(there, task).history]
    assert ("Ada", "finished building it", f"/p/shop/runs/{building}") in found
    assert ("Dan", "asked for changes", f"/p/shop/runs/{reviewing}") in found
    assert ("Bo", "is working on it", f"/p/shop/runs/{again}") in found
    everything = {f"/p/shop/runs/{id}" for (id,) in shop.all("SELECT id FROM run WHERE ticket = ?", task)}
    assert {run for _, _, run in found if run} == everything


@pytest.mark.rule("R10.6-2")
@pytest.mark.parametrize("finished", [False, True])
def test_you_can_always_write_a_comment(there: Together, its_site: Site, finished: bool):
    shop = there["shop"]
    epic = shop.written()
    if finished:
        shop.cancel(epic)
        shop.core.run_until_quiet()
    place = {"channel": None, "thread": None, "ticket": epic}
    (answer,) = answers(there, its_site, ("post", message("Look at this", "shop", place=place)))
    assert answer.status == 200, answer.json
    found = ticket(there, epic)
    assert found.can_write and found.note is None
    assert [(one.id, one.text, one.you) for one in found.comments] == [(answer.json["message"], "Look at this", True)]


def test_a_comment_waits_until_its_project_runs(there: Together):
    epic = there["shop"].written()
    breaks(there)
    leaves(there, Post(new_id(), HUMAN, Place(ticket=epic), "Later"))
    leaves(there, Post(new_id(), HUMAN, Place(ticket=epic + 1), "On another one"))
    found = ticket(there, epic)
    (comment,) = found.comments
    assert (comment.text, comment.waits, comment.id < 0) == ("Later", True, True)
    assert found.can_write and found.note == "What you write is read once shop runs."


def test_comments_are_read_once_you_saw_them(there: Together):
    shop = there["shop"]
    epic = shop.written()
    assert ticket(there, epic).unread_to is None
    chat = shop.core.chat
    chat.hand_in(Post(new_id(), "Ada", Place(ticket=epic), "One"))
    last = chat.hand_in(Post(new_id(), "Ada", Place(ticket=epic), "Two"))
    chat.hand_in(Post(new_id(), HUMAN, Place(ticket=epic), "Mine"))
    assert ticket(there, epic).unread_to == last
    chat.hand_in(Seen(new_id(), Place(ticket=epic), last))
    assert ticket(there, epic).unread_to is None


def test_nobody_works_in_a_project_that_does_not_run(there: Together):
    shop = there["shop"]
    _, _, (task, _) = built(shop)
    takes(shop, task, "coder", "Ada")
    breaks(there)
    assert ticket(there, task).who == ()


# ---- what CI found, and what failed last ----------------------------------------------------------------------------

PROBLEMS = (i.Problem("A test fails", "test_cart.py", "Sort them"), i.Problem("It's slow", "cart.py", "Ask once"))


def ci_failed(shop: OneOfThem) -> int:
    """An epic that CI found something in. Gives it back."""
    world = World()
    epic = world.epic("ci", turn=True)
    world.save(shop.store)
    given = {"ticket": epic, "sha": SHA, "base": MAIN, "output": "2 failed"}
    hands(shop, i.CiResult(id=new_id(), ok=False, findings=PROBLEMS, **given))
    return epic


def test_an_epic_shows_what_ci_found_and_what_fixes_it(there: Together):
    shop = there["shop"]
    epic = ci_failed(shop)
    (found,) = (one for one in ticket(there, epic).reviews if one.from_ci)
    assert (found.who, found.approved, found.from_ci) == ("CI agent", False, True)
    assert [(one.what, one.place, one.fix) for one in found.findings] == [
        (one.what, one.place, one.fix) for one in PROBLEMS
    ]
    assert [(one.how, one.is_open) for one in found.findings] == [("Still open. No task fixes it yet", True)] * 2

    first, second = (id for (id,) in shop.all("SELECT id FROM finding ORDER BY id"))
    plans = (i.TaskPlan("Sort", "Sort them", fixes=(first,)), i.TaskPlan("Ask once", "Cache it", fixes=(second,)))
    shop.core.hand_in(i.Plan(id=new_id(), ticket=epic, tasks=plans))
    tasks = [id for (id,) in shop.all("SELECT id FROM ticket WHERE level = 'task' ORDER BY id")]
    (found,) = (one for one in ticket(there, epic).reviews if one.from_ci)
    assert [(one.how, one.is_open) for one in found.findings] == [
        (f"Still open. #{task} fixes it", True) for task in tasks[-2:]
    ]


def test_a_follow_up_says_what_it_fixes(there: Together):
    shop = there["shop"]
    epic = ci_failed(shop)
    first, second = (id for (id,) in shop.all("SELECT id FROM finding ORDER BY id"))
    shop.core.hand_in(i.Plan(id=new_id(), ticket=epic, tasks=(i.TaskPlan("Both", "Do it", fixes=(first, second)),)))
    ((task,),) = shop.all("SELECT max(id) FROM ticket WHERE level = 'task'")
    assert ticket(there, task).fixes == tuple(
        FindingShown(one.what, one.place, one.fix, None, False) for one in PROBLEMS
    )
    assert ticket(there, epic).fixes == ()


def test_an_epic_shows_what_is_open_and_came_from_no_review_and_not_from_ci(there: Together):
    shop, world = there["shop"], World()
    epic = world.epic("in_progress")
    world.task(world.story(epic, "done"), "done")
    world.save(shop.store)
    given = {"ticket": epic, "base": MAIN, "text": "cart.py doesn't fit", "conflicts": ("cart.py",)}
    hands(shop, i.MainBroughtIn(id=new_id(), ok=False, **given))
    found = ticket(there, epic)
    (conflict,) = found.findings
    assert (conflict.what, conflict.how, conflict.is_open) == (
        "cart.py doesn't fit",
        "Still open. No task fixes it yet",
        True,
    )
    assert found.reviews == ()

    ((finding,),) = shop.all("SELECT id FROM finding")
    shop.core.hand_in(i.Plan(id=new_id(), ticket=epic, tasks=(i.TaskPlan("Fit it", "Do it", fixes=(finding,)),)))
    ((task,),) = shop.all("SELECT max(id) FROM ticket WHERE level = 'task'")
    assert [one.how for one in ticket(there, epic).findings] == [f"Still open. #{task} fixes it"]


def test_what_ci_found_is_not_shown_twice(there: Together):
    assert ticket(there, ci_failed(there["shop"])).findings == ()


@pytest.mark.parametrize("name", DETOURS)
def test_everything_that_ci_found_in_a_played_epic_is_shown(tmp_path: Path, name: str):
    script = DETOURS[name]
    with open_core(tmp_path / "swarm.db", script) as core:
        played = run(core, script)
        query = """SELECT r.ticket, f.what FROM finding f JOIN result r ON r.id = f.event
          WHERE r.kind = 'ci' AND r.late = 0 ORDER BY f.id"""
        saved = played.all(query)
        with played.store.transaction() as con:
            shown_ = [
                (id, finding.what)
                for (id,) in con.execute("SELECT id FROM ticket ORDER BY id").fetchall()
                for one in reviews(con, "shop", id)
                for finding in one.findings
                if one.from_ci
            ]
            every = [
                finding
                for (id,) in con.execute("SELECT id FROM ticket").fetchall()
                for one in reviews(con, "shop", id)
                for finding in one.findings
            ]
            assert all(failed_last(con, "shop", id) is None for (id,) in con.execute("SELECT id FROM ticket"))
        assert sorted(shown_) == sorted(saved)
        assert not any(one.is_open for one in every), "everything is finished"
        if name == "main moves half way, and then CI fails":
            assert saved and any((one.how or "").startswith("Fixed in #") for one in every)


def test_a_ticket_says_what_failed_last_as_long_as_it_is_about_that(there: Together):
    shop = there["shop"]
    _, _, (task, _) = built(shop)
    assert ticket(there, task).failed is None
    building = runs(shop, task, takes(shop, task, "coder", "Ada"))
    hands(shop, i.RunEnded(id=new_id(), ticket=task, run=building, how="handed_in"))
    hands(shop, i.Commit(id=new_id(), ticket=task, sha="c1", branch="swarm/task", tests={1: ("a test",)}))
    hands(shop, i.CheckResult(id=new_id(), ticket=task, sha="c1", ok=False, output="test_cart failed"))
    failed = ticket(there, task).failed
    assert failed is not None
    assert (failed.kind, failed.output, failed.all_output) == ("check", "test_cart failed", None)
    assert failed.run == f"/p/shop/runs/{building}"

    hands(shop, i.Commit(id=new_id(), ticket=task, sha="c2", branch="swarm/task", tests={1: ("a test",)}))
    assert ticket(there, task).failed is None
    hands(shop, i.CheckResult(id=new_id(), ticket=task, sha="c2", ok=True))
    assert ticket(there, task).failed is None


def test_what_ci_said_is_there_until_the_epic_goes_on_without_it(there: Together):
    shop = there["shop"]
    epic = ci_failed(shop)
    failed = ticket(there, epic).failed
    assert failed is not None and (failed.kind, failed.output, failed.run) == ("ci", "2 failed", None)
    shop.cancel(epic)
    shop.core.run_until_quiet()
    assert ticket(there, epic).failed is None


def test_a_merge_that_failed_says_why(there: Together):
    shop, world = there["shop"], World()
    task = world.task(world.story(world.epic()), "release")
    world.save(shop.store)
    takes(shop, task, "swarm", "swarm")
    hands(shop, i.MergeResult(id=new_id(), ticket=task, role="swarm", ok=False, text="A conflict in cart.py"))
    failed = ticket(there, task).failed
    assert failed is not None and (failed.kind, failed.output, failed.run) == ("merge", "A conflict in cart.py", None)


def test_long_notes_and_outputs_are_cut_and_can_be_had_whole(there: Together, its_site: Site):
    shop = there["shop"]
    _, _, (task, other) = built(shop)
    output, note = "\n".join(f"line {n}" for n in range(CUT)), "wide " * CUT
    takes(shop, task, "coder", "Ada")
    hands(shop, i.Commit(id=new_id(), ticket=task, sha="c1", branch="swarm/task", tests={1: ("a test",)}))
    hands(shop, i.CheckResult(id=new_id(), ticket=task, sha="c1", ok=False, output=output))
    hands(shop, i.Note(id=new_id(), ticket=task, role="coder", employee="Ada", text=note))
    found = ticket(there, task)
    failed, (noted,) = found.failed, [one for one in found.history if one.note is not None]
    assert failed is not None and failed.all_output is not None and noted.all_note is not None
    # what went wrong is said at the end
    assert len(failed.output) <= CUT + 2 and failed.output.startswith("…\nline ") and output.endswith(failed.output[2:])
    assert noted.note == note[:CUT]

    def whole(number: int, line: int, part: str) -> tuple[int, str]:
        asked = urlencode({"run": f"/p/shop/tickets/{number}", "line": line, "part": part})
        answer = its_site.get(f"/api/output?{asked}")
        return answer.status, answer.body.decode()

    assert whole(task, failed.all_output, "output") == (200, output)
    assert whole(task, noted.all_note, "text") == (200, note)
    assert whole(other, noted.all_note, "text")[0] == whole(task, noted.all_note, "output")[0] == 404
    assert whole(999, noted.all_note, "text")[0] == 404
