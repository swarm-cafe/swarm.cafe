"""What your message settles for a ticket, that whoever answers it waits for that, and what you're told."""

import re
from collections.abc import Mapping
from datetime import timedelta
from typing import Any

import pytest

from swarm_cafe.chat import reading, settling, waking
from swarm_cafe.chat.chat import Place, Post
from swarm_cafe.chat.team import HUMAN
from swarm_cafe.core.inputs import (
    Ask,
    Cancel,
    FailedTry,
    LlmAnswer,
    MergeResult,
    MrApprovals,
    MrComment,
    NotAllowed,
    PassOn,
    RunEnded,
    RunStarted,
    StoryText,
    WriteEpic,
)
from swarm_cafe.core.told import Told
from swarm_cafe.store.db import Refused
from tests.chat.conftest import FACTS, LEAD, PM, THE_CODER, Timed
from tests.support.running import Running
from tests.support.swarms import PAGES
from tests.support.world import DEV, SHA, World, contents
from tests.support.world import PM as MANAGER

STORY = StoryText("An empty cart", "What it does", {1: "A cart can be empty"})
MODEL: dict[str, Any] = {"provider": "claude", "model": "sonnet", "effort": "low", "file": "f"}


def an_epic(chat: Timed, wished_in: int | None = None, **values: Any) -> int:
    given = {"title": "Carts", "text": "What it's for", "stories": (STORY,), "wished_in": wished_in}
    event = chat.running.hand(WriteEpic, **given | values)
    chat.running.core.run_until_quiet()
    return chat.running.core.created(event)[0]


def asks_you(world: World, epic: int) -> int:
    """A task that is blocked by a question for you."""
    return world.task(world.story(epic), "blocked", came_from="in_progress", asked="owner")


def used(chat: Timed, *messages: int) -> list[tuple[str | None, int | None]]:
    """As what each message was used, and for which ticket."""
    with chat.con() as con:
        there = reading.by_number(con, [*messages])
    return [(there[number].used_as, there[number].used_for) for number in messages]


A_PLACE = re.compile(rf"in (#\d+|{PAGES}/channels/\w+/\d+)(?!\w)")


def told(chat: Timed) -> dict[str, str]:
    """What wants something of you names the ticket or the thread where you answer."""
    found = {one.key: one.text for one in chat.running.core.told(PAGES)}
    assert [text for key, text in found.items() if not key.startswith("merged") and not A_PLACE.search(text)] == []
    return found


def fails(chat: Timed, ticket: int) -> None:
    """A model can't say what your message means."""
    (question,) = chat.running.core.questions()
    run = chat.running.hand(RunStarted, ticket, question=question.id, **MODEL)
    chat.running.hand(RunEnded, ticket, run=run, how="failed", why="It said maybe")


def says_of(chat: Timed, message: int) -> str | None:
    """What whoever answers it is told about what it settled."""
    with chat.con() as con:
        return settling.outcome(con, reading.by_number(con, [message])[message])


# ---- what a message counts as ---------------------------------------------------------------------------------------


@pytest.mark.rule("R4.2-3", "R4.7-1")
def test_a_yes_on_the_epic_counts_and_is_answered(chat: Timed):
    epic = an_epic(chat)
    number = chat.you(f"#{epic}", "Yes. Next I'd like a dark theme.")
    assert used(chat, number) == [("agreement", epic)]
    chat.running.core.run_until_quiet()
    assert chat.awake() == []  # whoever answers waits until a model has decided
    assert chat.running.names()[0] == (epic, "agreed")
    there = chat.waits(PM)
    assert there is not None and there.must == {number} and there.by_you
    assert "settles that" in (says_of(chat, number) or "") and "ready" in (says_of(chat, number) or "")


def test_an_approval_and_an_answer_count(running: Running):
    world = World()
    epic = world.epic("blocked", came_from="release", approval="owner")
    task = asks_you(world, world.epic())
    chat = Timed(running, world=world)
    there = chat.you(f"#{epic}", "Ok, merge it."), chat.you(f"#{task}", "Blue")
    assert used(chat, *there) == [("approval", epic), ("answer", task)]
    replies = "SELECT ticket, role, text FROM result WHERE kind = 'reply' ORDER BY id"
    assert running.all(replies) == [(epic, "owner", "Ok, merge it."), (task, "owner", "Blue")]


@pytest.mark.parametrize(
    ("true", "said", "state"),
    [
        ({"approved"}, "This counts as an approval of {epic}. A model decided that it settles that.", "ci"),
        (
            {"changes-wanted"},
            "This is no approval of {epic}: a model decided that it asks for a change before the merge.",
            "in progress",
        ),
        (
            {"changes-wanted", "approved"},
            "This is no approval of {epic}: a model decided that it asks for a change before the merge.",
            "in progress",
        ),
        (set[str](), "This counts as an approval of {epic}. A model decided that it doesn't settle that.", "blocked"),
    ],
)
@pytest.mark.parametrize("comment", [False, True])
def test_what_is_told_about_an_approval(running: Running, true: set[str], said: str, state: str, comment: bool):
    """A change that somebody else asks for on the merge request is never put down to your message."""
    world = World()
    epic = world.epic("blocked", came_from="release", approval="owner")
    chat = Timed(running, world=world)
    names = ("approved", "changes-wanted", "mr-findings-while-waiting")
    running.script.says = {name: name in true or name == names[2] for name in names}
    if comment:
        running.hand(MrComment, epic, author="Eve", text="Please handle empty carts")
        said += " Somebody else asks for a change on the merge request, so it isn't merged yet."
        state = "in progress"
    number = chat.you(f"#{epic}", "What I think of it")
    running.core.run_until_quiet()
    (question,) = running.core.questions()
    running.answer(question)
    running.core.step_once(epic)
    assert says_of(chat, number) == f"{said.format(epic=f'epic {epic}')} Its state is now: {state}."


def test_an_approval_no_longer_counts_once_github_needs_its_own(running: Running):
    world = World()
    epic = world.epic("blocked", came_from="release", approval="owner")
    chat = Timed(running, world=world)
    number = chat.you(f"#{epic}", "Ok, merge it.")
    running.core.run_until_quiet()
    assert chat.awake() == []  # whoever answers waits until a model has decided
    running.hand(MrApprovals, epic, sha=SHA, ok=False)
    running.core.run_until_quiet()
    why = "it needs approvals on its merge request now, and only those count"
    assert says_of(chat, number) == (
        f"This was taken as an approval of epic {epic}, but it no longer counts: {why}. Its state is now: blocked."
    )
    assert chat.awake() == [PM]
    assert used(chat, chat.you(f"#{epic}", "And now?")) == [(None, None)]


@pytest.mark.parametrize(("yes", "said"), [(True, "it settles that"), (False, "it doesn't settle that")])
def test_what_is_told_about_an_answer(running: Running, yes: bool, said: str):
    world = World()
    task = asks_you(world, world.epic())
    chat = Timed(running, world=world)
    running.script.says["answered"] = yes
    number = chat.you(f"#{task}", "Blue")
    running.run()
    state = running.state(task).replace("_", " ")
    counts = f"This counts as an answer to the question of task {task}."
    assert says_of(chat, number) == f"{counts} A model decided that {said}. Its state is now: {state}."


def test_what_nobody_waits_for_counts_for_nothing(running: Running):
    world = World()
    epic = world.epic("in_progress")
    task = world.task(world.story(epic), "blocked", came_from="in_progress", asked=DEV)
    done = world.epic("done")
    chat = Timed(running, world=world)
    there = [chat.you(where, "How is it going?") for where in ("#product", f"#{epic}", f"#{task}", f"#{done}")]
    assert used(chat, *there) == [(None, None)] * 4
    assert running.all("SELECT 1 FROM result WHERE text = 'How is it going?'") == []
    assert [says_of(chat, message) for message in there] == [None] * 4


def test_what_an_employee_writes_never_counts(chat: Timed):
    epic = an_epic(chat)
    assert used(chat, chat.says(PM, f"#{epic}", "Yes, build it")) == [(None, None)]
    chat.running.core.run_until_quiet()
    assert chat.running.core.questions() == []


def test_a_changed_epic_that_is_ready_waits_for_what_the_product_manager_judges(chat: Timed):
    """There a yes counts at once, so no model would look at it."""
    epic = an_epic(chat)
    chat.you(f"#{epic}", "Yes")
    chat.running.run()
    chat.running.hand(WriteEpic, ticket=epic, title="Carts", text="Something else")
    assert used(chat, chat.you(f"#{epic}", "Yes, but what about the price?")) == [(None, None)]
    assert chat.running.core.not_agreed(epic) is not None


def test_on_an_epic_it_answers_the_one_question_below(running: Running):
    world = World()
    epic = world.epic()
    task = asks_you(world, epic)
    chat = Timed(running, world=world)
    first = chat.you(f"#{epic}", "Blue")
    assert used(chat, first) == [("answer", task)]
    running.core.run_until_quiet()
    assert chat.awake() == []
    assert running.names()[0] == (task, "answered")
    assert f"task {task}" in (says_of(chat, first) or "")
    # now nobody asks anything there
    assert used(chat, chat.you(f"#{epic}", "Or rather green")) == [(None, None)]


def test_with_two_questions_below_an_epic_nobody_guesses(running: Running):
    world = World()
    epic = world.epic()
    task = asks_you(world, epic)
    story = world.story(epic, "in_progress")
    chat = Timed(running, world=world)
    running.hand(Ask, story, role=DEV, asked="owner", text="Which one first?")
    running.run()
    number = chat.you(f"#{epic}", "Blue")
    assert used(chat, number) == [(None, None)]
    assert chat.awake() == [PM]
    said = says_of(chat, number) or ""
    assert f"task {task}: How?" in said and f"story {story}: Which one first?" in said and "none of them" in said


@pytest.mark.parametrize("epics", [1, 2])
def test_in_the_thread_of_a_wish_it_counts_when_one_epic_waits(chat: Timed, epics: int):
    thread = chat.you("#product", "I'd like carts")
    there = [an_epic(chat, thread) for _ in range(epics)]
    an_epic(chat)  # from nowhere
    assert chat.chat.linked_epics(chat.place(thread)) == there
    assert chat.chat.linked_epics(chat.place("#product")) == []
    number = chat.you(thread, "Yes")
    if epics == 1:
        assert used(chat, number) == [("agreement", there[0])]
        chat.running.core.run_until_quiet()
        assert chat.awake() == []
        assert chat.running.names()[0] == (there[0], "agreed")
        assert chat.awake() == [PM]
        return
    assert used(chat, number) == [(None, None)] and chat.awake() == [PM]
    said = says_of(chat, number) or ""
    assert all(f"epic {epic}" in said for epic in there) and "none of them" in said
    chat.you(f"#{there[0]}", "Yes")
    chat.running.run()
    assert used(chat, chat.you(thread, "And yes to the other one")) == [("agreement", there[1])]


def test_an_epic_can_come_from_a_ticket(chat: Timed):
    wish = chat.you(f"#{chat.epic}", "And carts, please")
    epic = an_epic(chat, wish)
    assert chat.chat.linked_epics(Place(ticket=chat.epic)) == [epic]
    # what you say there is about that ticket
    assert used(chat, chat.you(f"#{chat.epic}", "Yes")) == [(None, None)]


def test_an_epic_comes_from_a_message_that_is_there(chat: Timed):
    before = contents(chat.running.store)
    with pytest.raises(NotAllowed, match="no message 999"):
        an_epic(chat, 999)
    epic = chat.epic
    with pytest.raises(NotAllowed, match="only a new epic"):
        an_epic(chat, 1, ticket=epic)
    assert contents(chat.running.store) == before


def test_two_messages_in_a_row(chat: Timed):
    """The model has read the first one when the second one comes."""
    running, epic = chat.running, an_epic(chat)
    there = [chat.you(f"#{epic}", "Yes")]
    running.core.run_until_quiet()
    (first,) = running.core.questions()
    there.append(chat.you(f"#{epic}", "No, wait"))
    running.core.run_until_quiet()
    (second,) = running.core.questions()
    assert second.id != first.id and second.given["said"] == ["Yes", "No, wait"]
    running.hand(LlmAnswer, epic, question=first.id, answers={"agreed": True})
    assert running.core.run_until_quiet() == [] and running.state(epic) == "backlog"
    assert chat.awake() == []
    running.hand(LlmAnswer, epic, question=second.id, answers={"agreed": False})
    assert running.core.run_until_quiet() == [] and running.state(epic) == "backlog"
    waits = chat.waits(PM)
    assert waits is not None and [message.id for message in waits.messages] == there
    assert all("doesn't settle" in (says_of(chat, number) or "") for number in there)


def test_the_same_letter_twice_is_one_message(chat: Timed):
    epic = an_epic(chat)
    letter = Post("letter-1", HUMAN, Place(ticket=epic), "Yes")
    number = chat.chat.hand_in(letter)
    before = contents(chat.running.store)
    assert chat.chat.hand_in(letter) == number
    assert contents(chat.running.store) == before


def test_what_isnt_taken(chat: Timed):
    before = contents(chat.running.store)
    for reason, (where, text) in {"empty": (f"#{chat.epic}", " \n"), "no ticket 999": ("#999", "Yes")}.items():
        with pytest.raises(NotAllowed, match=reason):
            chat.you(where, text)
    assert contents(chat.running.store) == before


@pytest.mark.refusals
def test_where_an_epic_comes_from_never_changes(chat: Timed):
    an_epic(chat, chat.you("#product", "I'd like carts"))
    for change in ("DELETE FROM chat_epic", "UPDATE chat_epic SET message = 1"):
        with pytest.raises(Refused, match="what-was-handed-in-stays"):
            chat.running.change(change)


def refusals(chat: Timed) -> list[tuple[int, str, str]]:
    return chat.running.all("SELECT ticket, assumption, transition FROM refusal ORDER BY id")


@pytest.mark.refusals
def test_what_the_database_refuses_of_your_yes_is_recorded_with_its_epic(chat: Timed):
    thread = chat.you("#product", "I'd like carts")
    epic = an_epic(chat, thread)
    chat.running.change(
        """CREATE TRIGGER no_yes BEFORE INSERT ON result WHEN NEW.kind = 'agreement'
          BEGIN SELECT RAISE (ABORT, 'no-yes'); END"""
    )
    for where in (thread, f"#{epic}"):
        with pytest.raises(Refused, match="no-yes"):
            chat.you(where, "Yes, like that")
    assert refusals(chat) == [(epic, "no-yes", "Post")] * 2
    assert "Yes, like that" in chat.running.one("SELECT facts FROM refusal")
    assert chat.running.all("SELECT text FROM chat_message WHERE text LIKE 'Yes%'") == []


@pytest.mark.refusals
def test_what_the_database_refuses_is_recorded_when_its_on_a_ticket(chat: Timed):
    thread, comment = chat.you("#dev", "Hello"), chat.you("ticket", "Hello")
    for table in ("chat_message", "chat_reaction", "chat_seen"):
        chat.running.change(
            f"CREATE TRIGGER no_{table} BEFORE INSERT ON {table} BEGIN SELECT RAISE (ABORT, 'no-{table}'); END"
        )

    def all_refused(where: str | int, message: int) -> None:
        told = Told(f"key-{where}", "It's merged", place=chat.place(where))
        for change in (
            lambda: chat.says(LEAD, where, "Hello"),
            lambda: chat.react(LEAD, message, "👍"),
            lambda: chat.seen(where, message),
            lambda: chat.chat.tell(told),
        ):
            with pytest.raises(Refused, match="no-chat_"):
                change()

    all_refused(thread, thread)
    assert refusals(chat) == []  # it's about no ticket
    all_refused("ticket", comment)
    assert refusals(chat) == [
        (chat.task, "no-chat_message", "Post"),
        (chat.task, "no-chat_reaction", "React"),
        (chat.task, "no-chat_seen", "Seen"),
        (chat.task, "no-chat_message", "Told"),
    ]


# ---- who answers waits for it ---------------------------------------------------------------------------------------


def test_after_three_tries_it_is_answered_all_the_same(chat: Timed):
    epic = an_epic(chat)
    number = chat.you(f"#{epic}", "Yes")
    chat.running.core.run_until_quiet()
    for _ in range(3):
        assert chat.awake() == []
        fails(chat, epic)
    assert chat.awake() == [PM]
    said = says_of(chat, number) or ""
    assert "couldn't" in said and "still waits" in said
    chat.team(*chat._team)  # pyright: ignore[reportPrivateUsage]
    assert chat.awake() == []  # the next start tries it again


def test_whether_a_message_is_settled(chat: Timed):
    epic = an_epic(chat)
    general, number = chat.you("#general", "Hello"), chat.you(f"#{epic}", "Yes")
    chat.running.core.run_until_quiet()

    def settled(message: int) -> bool:
        questions = chat.running.core.questions()
        with chat.con() as con:
            return waking.settled(con, message, questions)

    assert settled(general) and not settled(number)
    chat.running.run()
    assert settled(number)


def test_a_tagged_employee_waits_for_it_too(chat: Timed):
    epic = an_epic(chat)
    chat.you(f"#{epic}", "@dev-lead, yes, build it")
    chat.you("#dev", "@coder, and you?")
    chat.running.core.run_until_quiet()
    assert chat.awake() == [THE_CODER]
    chat.running.run()
    assert chat.awake() == [LEAD, THE_CODER]


def test_a_running_session_isnt_shown_what_is_still_undecided(chat: Timed):
    """Else it would count as handled, and nobody would ever be told what it settled."""
    running, epic = chat.running, an_epic(chat)
    running.script.says["agreed"] = False
    first = chat.you(f"#{epic}", "@product-manager, what is it for?")
    running.run()
    running.script.says["agreed"] = True
    run, place = chat.session(PM), Place(ticket=epic)
    number = chat.you(f"#{epic}", "Yes")
    running.core.run_until_quiet()
    assert chat.chat.newer(run, place) == []
    assert [message.id for message in chat.chat.read(run, place)] == [first]
    said = chat.says(PM, f"#{epic}", "For shops", run=run)  # nothing holds it up
    running.run()
    # it wrote that without knowing the message, so that is no answer to it, and another session gets it
    assert chat.chat.newer(run, place) == []
    assert [message.id for message in chat.chat.read(run, place)] == [first, said]
    chat.ends(run)
    there = chat.waits(PM)
    assert there is not None and there.must == {number} and [one.id for one in there.messages] == [number]
    later = chat.session(PM)
    assert [message.id for message in chat.chat.unanswered(later)] == [number]
    assert "settles that" in (says_of(chat, number) or "")


def test_a_running_session_is_shown_it_once_it_is_decided(chat: Timed):
    running, epic = chat.running, an_epic(chat)
    running.script.says["agreed"] = False
    chat.you(f"#{epic}", "@product-manager, what is it for?")
    running.run()
    run = chat.session(PM)
    number = chat.you(f"#{epic}", "Yes")
    running.core.run_until_quiet()
    other = chat.says(LEAD, f"#{epic}", "It's for shops")
    assert [message.id for message in chat.chat.newer(run, Place(ticket=epic))] == [other]
    running.run()
    assert [message.id for message in chat.chat.newer(run, Place(ticket=epic))] == [number]
    chat.awake()
    assert number in [message.id for message in chat.chat.unanswered(run)]


def test_what_was_handled_stays_readable_while_it_is_decided_again(chat: Timed):
    """A second message on the same question asks a model about both."""
    running, epic = chat.running, an_epic(chat)
    running.script.says["agreed"] = False
    first = chat.you(f"#{epic}", "What about tips?")
    running.run()
    chat.ends(chat.session(PM))
    chat.you("#product", "Hello")
    run = chat.session(PM)
    chat.you(f"#{epic}", "And prices?")
    running.core.run_until_quiet()
    assert [message.id for message in chat.chat.read(run, Place(ticket=epic))] == [first]


def test_a_ticket_that_has_moved_on_before_it_was_decided(chat: Timed):
    running, epic = chat.running, an_epic(chat)
    number = chat.you(f"#{epic}", "Yes")
    running.core.run_until_quiet()
    running.hand(Cancel, epic, role=MANAGER, text="Nobody needs it")
    running.core.run_until_quiet()
    assert chat.awake() == [PM]
    said = f"This was taken as an agreement to epic {epic}, but it no longer counts: the epic has moved on before"
    assert says_of(chat, number) == f"{said} a model decided whether it settles that. Its state is now: cancelled."


# ---- runs without a ticket's work -----------------------------------------------------------------------------------


def test_a_run_is_about_exactly_one_thing(chat: Timed):
    running, epic = chat.running, an_epic(chat)
    chat.you(f"#{epic}", "Yes")
    running.core.run_until_quiet()
    (question,) = running.core.questions()
    before = contents(running.store)
    wrong: list[Mapping[str, Any]] = [{}, {"question": question.id, "work": 1}]
    for values in wrong:
        with pytest.raises(NotAllowed, match="exactly one"):
            running.hand(RunStarted, epic, **values, **MODEL)
    with pytest.raises(NotAllowed, match="no question 999"):
        running.hand(RunStarted, epic, question=999, **MODEL)
    assert contents(running.store) == before
    run = running.hand(RunStarted, epic, question=question.id, **MODEL)
    assert [(one.id, one.work, one.question, one.ticket) for one in running.core.open_runs()] == [
        (run, None, question.id, epic)
    ]
    with pytest.raises(NotAllowed, match="still going on"):
        running.hand(RunStarted, epic, question=question.id, **MODEL)
    running.hand(RunEnded, epic, run=run, how="handed_in", cost=0.01)
    assert running.one("SELECT cost FROM run WHERE id = ?", run) == 0.01


@pytest.mark.refusals
def test_the_database_refuses_two_runs_about_the_same(chat: Timed):
    running, epic = chat.running, an_epic(chat)
    chat.you(f"#{epic}", "Yes")
    running.core.run_until_quiet()
    running.hand(RunStarted, epic, question=running.core.questions()[0].id, **MODEL)
    chat.you("#general", "Hello")  # an event that is no run
    columns = "work, question, ticket, employee, role, provider, model, file, started"
    again = f"INSERT INTO run (id, {columns}) SELECT (SELECT max(id) FROM event), {columns} FROM run"
    with pytest.raises(Refused, match="one-open-run-of-a-question"):
        running.change(again)


def test_a_halted_session_goes_on_with_what_it_was_shown(chat: Timed):
    """Nobody else is woken up there meanwhile, and what came since then is for the next one."""
    chat.you("#product", "Hello")
    first = chat.session(PM)
    chat.chat.end_session(first, RunEnded(id=chat.id(), run=first, how="interrupted", halted="halted/1"))
    (there,) = chat.running.core.halted()
    assert (there.run, there.work, there.ticket, there.employee) == (first, None, None, PM)
    assert chat.waits(PM) is None
    shown = [number for (number,) in chat.running.all("SELECT message FROM chat_shown WHERE run = ?", first)]
    again = chat.chat.start_session(chat.id(), FACTS, PM, shown, continues=first)
    assert chat.running.core.halted() == []
    chat.ends(again, "handed_in")
    assert chat.waits(PM) is None  # the message is handled


@pytest.mark.rule("R11.3-2")
def test_a_question_that_no_model_answers_is_told(chat: Timed):
    running, epic = chat.running, an_epic(chat)
    chat.you(f"#{epic}", "Yes")
    running.core.run_until_quiet()
    (question,) = running.core.questions()
    assert told(chat) == {}  # it's being decided, so you have nothing to do
    for minutes in (1, 5):
        fails(chat, epic)
        there = running.core.next_try(question=question.id)
        assert not there.given_up and there.not_before == chat.now + timedelta(minutes=minutes)
        assert told(chat) == {}
    fails(chat, epic)
    assert running.core.next_try(question=question.id).given_up
    ((key, text),) = told(chat).items()
    assert str(question.id) in key
    assert "It said maybe" in text and f"epic #{epic}" in text and "waits" in text
    assert f"say it in other words in #{epic}" in text
    chat.team(*chat._team)  # pyright: ignore[reportPrivateUsage]
    assert not chat.running.core.next_try(question=question.id).given_up  # but you still know about it
    assert list(told(chat)) == [key]


# ---- what was begun before a session broke off ----------------------------------------------------------------------


def test_the_next_session_knows_what_the_last_one_has_done(chat: Timed):
    wish = chat.you("#product", "I'd like carts")
    run = chat.session(PM)
    given = {"title": "Carts", "text": "What it's for", "stories": (STORY,), "wished_in": wish}
    event = chat.running.core.hand_in(WriteEpic(id=f"chat-{run}-epic-1", **given))
    (epic, _) = chat.running.core.created(event)
    chat.chat.hand_in(Post(f"chat-{run}-message-2", PM, chat.place(wish), "It's written", run=run))
    chat.ends(run, "failed")
    chat.running.hand(WriteEpic, title="Another", text="By somebody else", stories=(STORY,))
    chat.later(minutes=1)
    done = chat.chat.begun(chat.session(PM))
    assert len(done) == 2 and f"epic {epic}" in done[0] and "It's written" in done[1]


# ---- what you're told -----------------------------------------------------------------------------------------------


@pytest.fixture
def alone(running: Running) -> Timed:
    """Without any ticket."""
    return Timed(running, world=World())


@pytest.mark.rule("R11.3-3")
def test_you_are_told_once_and_for_as_long_as_it_holds(alone: Timed):
    chat, running = alone, alone.running
    epic = an_epic(chat)
    ((first, text),) = told(chat).items()
    assert f"epic #{epic}" in text and "Carts" in text
    assert text.endswith(f"Yes, or what should be different: answer in #{epic}.")
    assert list(told(chat)) == [first]
    chat.team(*chat._team)  # pyright: ignore[reportPrivateUsage]
    running = chat.running
    assert list(told(chat)) == [first]
    running.hand(WriteEpic, ticket=epic, title="Carts", text="Something else")
    ((second, _),) = told(chat).items()
    assert second != first  # it's another version, so you're asked again
    chat.you(f"#{epic}", "Yes")
    running.run()
    assert told(chat) == {}


@pytest.mark.rule("R7.4-4")
def test_you_are_told_what_you_are_asked(running: Running):
    world = World()
    epic = world.epic("blocked", came_from="release", approval="owner")
    task = asks_you(world, world.epic())
    chat = Timed(running, world=world)
    approval, question = told(chat).values()
    assert f"epic #{epic}" in approval and "merge" in approval
    assert f"Yes, or what should be different first: answer in #{epic}." in approval
    assert f"task #{task}" in question and "How?" in question and f"Answer in #{task}." in question


@pytest.mark.rule("R5.5-4")
def test_you_are_told_why_a_colleague_couldnt_answer(running: Running):
    world = World()
    task = world.task(world.story(world.epic()), "blocked", came_from="in_progress", asked=DEV)
    chat = Timed(running, world=world)
    assert told(chat) == {}
    running.hand(PassOn, task, role=DEV, to=MANAGER, text="It changes the product")
    for _ in range(3):
        running.hand(FailedTry, task, role=MANAGER, text="Lost the connection")
    ((_, text),) = told(chat).items()
    assert "How?" in text and "Lost the connection" in text


def test_the_last_merged_epics_are_told(running: Running):
    world = World()
    done = [world.epic("done") for _ in range(6)]
    epic = world.epic("release")
    chat = Timed(running, world=world)
    assert [key.split("-")[-1] for key in told(chat)] == [str(one) for one in done[1:]]
    passed = running.core.release(epic)
    assert passed is not None
    running.hand(MergeResult, epic, role="swarm", ok=True, sha=passed.sha, base=passed.base)
    running.run()
    assert running.state(epic) == "done"
    assert [key.split("-")[-1] for key in told(chat)] == [str(one) for one in [*done[2:], epic]]
    last = list(told(chat).values())[-1]
    assert f"epic #{epic}" in last and "write it in #product" in last
