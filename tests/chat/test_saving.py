"""What the chat takes, what it refuses and why, and that nothing is saved twice."""

from typing import Any

import pytest

from swarm_cafe.chat.chat import Place, Post, React, Seen
from swarm_cafe.chat.team import HUMAN
from swarm_cafe.core.inputs import NotAllowed
from tests.chat.conftest import ADA, CHANNELS, LEAD, PM, QA, ROLES, Talk
from tests.support.world import contents


def refused(talk: Talk, given: Post | React | Seen) -> str:
    """Why. Nothing of it is saved."""
    before = contents(talk.running.store)
    with pytest.raises(NotAllowed) as error:
        talk.chat.hand_in(given)
    assert contents(talk.running.store) == before
    return str(error.value)


def post(author: str, place: Place, text: str = "Hello", **more: Any) -> Post:
    return Post("refused", author, place, text, **more)


@pytest.mark.rule("R3.1-3")
def test_you_can_write_in_every_channel(talk: Talk):
    for channel in ("general", "product", "dev", "instructions"):
        thread = talk.you(f"#{channel}", "Hello")
        assert talk.messages(thread)[0].place == Place(channel, thread)


def test_an_empty_message(talk: Talk):
    assert refused(talk, post(HUMAN, Place("dev"), " \n")) == "the message is empty. It needs a text"


def test_an_unknown_channel(talk: Talk):
    said = "there is no channel #sales, only #general, #product, #dev, #instructions"
    assert refused(talk, post(HUMAN, Place("sales"))) == said
    said = "there is no channel #sales, and Ada starts threads only in #general, #dev"
    assert refused(talk, post(ADA, Place("sales"))) == said


def test_a_channel_that_is_no_longer_declared(talk: Talk):
    thread = talk.you("#product", "A wish")
    talk.team(ROLES, {"dev": CHANNELS["dev"]})
    for place in (Place("product"), Place("product", thread)):
        said = refused(talk, post(HUMAN, place))
        assert said.startswith("#product isn't in the settings any more, so it can only be read and searched")
        assert "#general, #dev, #instructions" in said
    assert [message.text for message in talk.messages(thread)] == ["A wish"]


def test_an_unknown_thread(talk: Talk):
    thread = talk.you("#dev", "Hello")
    answer = talk.you(thread, "Is anyone there?")
    assert refused(talk, post(HUMAN, Place("dev", 999))) == "there is no thread 999. A new one starts in a channel"
    assert refused(talk, post(HUMAN, Place("dev", answer))) == f"message {answer} is in thread {thread} of #dev"
    assert refused(talk, post(HUMAN, Place("product", thread))) == f"message {thread} is in thread {thread} of #dev"
    on_ticket = talk.you("ticket", "Hello")
    assert refused(talk, post(HUMAN, Place("dev", on_ticket))) == f"message {on_ticket} is on ticket {talk.task}"


def test_an_unknown_ticket(talk: Talk):
    assert refused(talk, post(HUMAN, Place(ticket=99))) == f"there is no ticket 99, the last one is {talk.task}"


def test_an_unknown_tag(talk: Talk):
    said = "nobody has the tag @cook, only @human, @product-manager, @dev-lead, @ada, @qa-lead"
    assert refused(talk, post(HUMAN, Place("dev"), "@ada and @cook")).startswith(said)
    assert refused(talk, post(HUMAN, Place("dev"), "@engineering-manager")).startswith("nobody has the tag")
    assert "`@cook`" in refused(talk, post(HUMAN, Place("dev"), "@cook"))  # how to write it when it's no tag


@pytest.mark.rule("R3.2-4")
def test_an_employee_starts_threads_in_its_own_channels(talk: Talk):
    said = "Ada isn't in #product, and starts threads only in #general, #dev. It can answer in any thread"
    assert refused(talk, post(ADA, Place("product"))) == said
    talk.says(ADA, "#dev", "Hello")
    talk.says(ADA, "#general", "Hello")
    talk.says(PM, "#general", "Hello")


def test_an_employee_answers_in_any_thread_and_writes_on_any_ticket(talk: Talk):
    thread = talk.you("#product", "A wish")
    talk.says(ADA, thread, "That's quick to build")
    talk.says(PM, "ticket", "How is it going?")
    assert [message.author for message in talk.messages(thread)] == [HUMAN, ADA]
    assert [message.author for message in talk.messages("ticket")] == [PM]


def test_only_you_write_in_instructions(talk: Talk):
    thread = talk.you("#instructions", "Use British English")
    for place in (Place("instructions"), Place("instructions", thread)):
        assert refused(talk, post(ADA, place)) == (
            "only the human writes in #instructions. Ada starts threads only in #general, #dev"
        )


def test_somebody_who_isnt_in_the_team(talk: Talk):
    assert refused(talk, post("Bob", Place("dev"))).startswith("there is no employee Bob, only product manager,")
    assert refused(talk, React("refused", "Bob", 1, "👍")).startswith("there is no employee Bob")


@pytest.mark.parametrize("place", [Place(), Place("dev", ticket=1), Place(thread=1), Place(thread=1, ticket=1)])
def test_a_message_is_in_one_place(talk: Talk, place: Place):
    assert refused(talk, post(HUMAN, place)) == "a message is in a channel, in a thread of one, or on a ticket"


@pytest.mark.rule("R3.3-3")
def test_a_correction_replaces_your_own_message_in_its_thread(talk: Talk):
    thread = talk.you("#dev", "Use Postgres")
    other = talk.you("#dev", "Something else")
    wrong = talk.says(ADA, thread, "Done")
    said = refused(talk, post(HUMAN, Place("dev", thread), replaces=wrong))
    assert said == f"message {wrong} is from Ada, and only Ada can correct it"
    for place in (Place("dev", other), Place("dev"), Place(ticket=talk.task)):
        said = refused(talk, post(HUMAN, place, replaces=thread))
        assert said == f"message {thread} is in thread {thread} of #dev, and is only corrected there"
    said = refused(talk, post(HUMAN, Place("dev"), replaces=999))
    assert said == "there is no message 999 to correct. Without it, this is a new message"
    right = talk.you(thread, "Use SQLite", replaces=thread)
    first, _, last = talk.messages(thread)
    assert (first.text, first.replaced_by, last.id, last.replaces) == ("Use Postgres", right, right, thread)


def test_the_same_message_twice_is_one(talk: Talk):
    given = Post("once", HUMAN, Place("dev"), "@ada, look")
    first = talk.chat.hand_in(given)
    before = contents(talk.running.store)
    assert talk.chat.hand_in(given) == first
    assert contents(talk.running.store) == before
    assert len(talk.messages(first)) == 1


@pytest.mark.rule("R3.5-1")
def test_reactions(talk: Talk):
    message = talk.says(ADA, "#dev", "Done")
    for author, emoji in ((HUMAN, "👍"), (HUMAN, "👍"), (HUMAN, "🎉"), (LEAD, "👍")):
        talk.react(author, message, emoji)
    assert talk.running.one("SELECT count(*) FROM chat_reaction") == 3
    assert set(talk.messages(message)[0].reactions) == {(HUMAN, "👍"), (HUMAN, "🎉"), (LEAD, "👍")}
    assert refused(talk, React("refused", HUMAN, 999, "👍")) == "there is no message 999 to react to"
    for text in ("", "ok", "👍 👍", "é", "привет", "👍ok"):
        assert refused(talk, React("refused", HUMAN, message, text)) == f"{text!r} isn't an emoji, such as 👍"
    for emoji in ("ℹ️", "1️⃣", "❤️", "👩‍💻", "🇪🇸"):
        talk.react(HUMAN, message, emoji)


def test_tags_are_saved_with_whom_they_wake(talk: Talk):
    """Not you, and nobody with their own message."""
    talk.says(ADA, "#dev", "@human, @QA-lead and @ada: `@cook` is done")
    there = talk.running.all("SELECT employee, wakes FROM chat_tag ORDER BY employee")
    assert there == [(ADA, 0), (QA, 1), (HUMAN, 0)]


def test_what_is_read_is_a_message_that_is_there(talk: Talk):
    thread, other = talk.says(ADA, "#dev", "Hello"), talk.says(ADA, "#dev", "Hello")
    for until in (other, 999):
        said = refused(talk, Seen("refused", Place("dev", thread), until))
        assert said == f"message {until} isn't in thread {thread} of #dev"
    assert (
        refused(talk, Seen("refused", Place(), thread))
        == "only a channel, a thread or a ticket is read up to a message"
    )


def test_reading_a_channel_counts_for_what_begins_its_threads(talk: Talk):
    """Not for the replies in them, and never backwards."""
    first, second = talk.says(ADA, "#dev", "One"), talk.says(ADA, "#dev", "Two")
    reply, other = talk.says(ADA, first, "A reply"), talk.says(ADA, "#general", "Elsewhere")
    talk.seen("#dev", first)
    assert talk.new() == [second, reply, other]
    talk.seen("#dev", second)
    assert talk.new() == [reply, other]
    talk.seen(first, reply)
    talk.seen("#dev", second)
    assert talk.new() == [other]
