"""Threads, channels, the comments on tickets, and what is new for you."""

from pathlib import Path

import pytest

from swarm_cafe.chat import reading
from swarm_cafe.chat.chat import Place
from swarm_cafe.chat.team import HUMAN
from swarm_cafe.store import db
from tests.chat.conftest import ADA, LEAD, PM, QA, Talk


@pytest.mark.rule("R3.3-1")
def test_a_thread_in_order(talk: Talk):
    first = talk.you("#dev", "Is the cache in?")
    other = talk.you("#dev", "Something else")
    answers = [talk.says(ADA, first, "Yes"), talk.says(LEAD, first, "@ada, and tested?")]
    there = talk.messages(first)
    assert [message.id for message in there] == [first, *answers]
    assert [message.author for message in there] == [HUMAN, ADA, LEAD]
    assert {message.place for message in there} == {Place("dev", first)}
    assert [message.woken for message in there] == [(), (), (ADA,)]
    assert there[0].at < there[1].at < there[2].at
    assert [message.id for message in talk.messages(other)] == [other]
    assert [message.id for message in talk.messages("#dev")] == [first, other, *answers]


def test_where_a_message_is(talk: Talk):
    thread, on_ticket = talk.you("#dev", "Hello"), talk.you("ticket", "Hello")
    answer = talk.says(ADA, thread, "Hello")
    with talk.con() as con:
        assert reading.place_of(con, answer) == reading.place_of(con, thread) == Place("dev", thread)
        assert reading.place_of(con, on_ticket) == Place(ticket=talk.task)
        assert reading.place_of(con, 999) is None


def test_a_replaced_message_knows_its_latest_correction(talk: Talk):
    thread = talk.you("#dev", "Use Postgres")
    talk.you(thread, "Use MySQL", replaces=thread)
    last = talk.you(thread, "Use SQLite", replaces=thread)
    assert [message.replaced_by for message in talk.messages(thread)] == [last, None, None]


def test_of_a_corrected_instruction_only_the_latest_applies(talk: Talk):
    """Whichever version each correction names."""
    first = talk.you("#instructions", "Use Postgres")
    second = talk.you(first, "Use MySQL", replaces=first)
    talk.you("#instructions", "Write tests")
    third = talk.you(first, "Use MariaDB", replaces=second)
    assert talk.chat.instructions() == ["Write tests", "Use MariaDB"]
    talk.you(first, "Use SQLite", replaces=first)
    assert talk.chat.instructions() == ["Write tests", "Use SQLite"]
    talk.you(first, "Use DuckDB", replaces=third)
    assert talk.chat.instructions() == ["Write tests", "Use DuckDB"]


def test_what_is_new_for_you(talk: Talk):
    thread = talk.you("#dev", "Is the cache in?")
    first, second = talk.says(ADA, thread, "Yes"), talk.says(QA, thread, "It's tested too")
    other = talk.says(LEAD, "#dev", "I have a plan")
    assert talk.new() == [first, second, other]
    talk.seen(thread, first)
    assert talk.new() == [second, other]
    talk.seen(thread, second)
    talk.seen(thread, first)  # what was read stays read
    assert talk.new() == [other]
    third = talk.says(ADA, thread, "And merged")
    assert talk.new() == [other, third]


def test_a_comment_on_a_ticket_is_in_no_channel(talk: Talk):
    comment = talk.says(PM, "ticket", "@human, what about old orders?")
    assert [message.id for message in talk.messages("ticket")] == [comment] and talk.new() == []
    assert [talk.messages(f"#{channel}") for channel in talk.chat.team.channels] == [[], [], [], []]


def test_reading_works_beside_the_swarm(talk: Talk, database: Path):
    message = talk.says(ADA, "#dev", "Hello")
    with db.reading(database) as con:
        assert reading.unread(con) == [("dev", message, message)]


def test_the_core_looks_again_after_a_message(talk: Talk):
    """What is said can be what a ticket waits for."""
    talk.running.core.run_until_quiet()
    assert talk.running.core._quiet
    talk.you("ticket", "Go on")
    assert not talk.running.core._quiet
