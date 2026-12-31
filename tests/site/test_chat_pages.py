"""What the page of a channel gets: its threads, the opened one, and what you can do there."""

import uuid
from typing import Any

import pytest

from swarm_cafe import letters
from swarm_cafe.chat.chat import Place, Post, React, RunFacts, Seen
from swarm_cafe.chat.team import HELP, HUMAN
from swarm_cafe.core.inputs import RunEnded
from swarm_cafe.website.data import ChannelPage, Missing, ThreadShown
from swarm_cafe.website.pages import page
from swarm_cafe.website.pages.chat import MOST
from swarm_cafe.website.pages.shell import only, shell
from tests.site.conftest import Site, looking
from tests.site.test_writing import breaks
from tests.support.projects import Together

GENERAL = "/p/shop/channels/general"


def new_id() -> str:
    return uuid.uuid4().hex


def says(there: Together, author: str, text: str, thread: int | None = None, channel: str = "general", **more: Any):
    return there["shop"].core.chat.hand_in(Post(new_id(), author, Place(channel, thread), text, **more))


def seen(there: Together, until: int, thread: int | None = None, channel: str = "general") -> None:
    there["shop"].core.chat.hand_in(Seen(new_id(), Place(channel, thread), until))


def leaves(there: Together, given: Post | React | Seen) -> None:
    """In the mailbox of the project, as long as that doesn't run."""
    letters.put(there.home.project("shop").chat, letters.packed(given), given.id)


def channel(there: Together, address: str = GENERAL) -> ChannelPage:
    with looking(there) as read:
        found = page(read, address)
    assert isinstance(found, ChannelPage), found
    return found


def thread(there: Together, number: int) -> ThreadShown:
    found = channel(there, f"{GENERAL}/{number}").thread
    assert found is not None
    return found


def unread(there: Together, name: str = "general") -> int:
    with looking(there) as read:
        around = shell(read, GENERAL, None, only("1", "default"))
    return next(one.unread for one in around.channels if one.name == name)


# ---- the channel ----------------------------------------------------------------------------------------------------


def test_a_channel_has_its_latest_threads_and_older_ones_on_demand(there: Together):
    begun = [says(there, HUMAN, f"Thread {n}") for n in range(2 * MOST + 5)]
    says(there, "Ada", "An answer", begun[0])  # which doesn't move its thread
    latest = channel(there)
    assert [one.first.id for one in latest.threads] == begun[-MOST:] and latest.more
    older = channel(there, f"{GENERAL}?before={begun[-MOST]}")
    assert [one.first.id for one in older.threads] == begun[-2 * MOST :] and older.more
    everything = channel(there, f"{GENERAL}?before={begun[5]}")
    assert [one.first.id for one in everything.threads] == begun and not everything.more
    assert not channel(there, f"{GENERAL}?before={begun[0]}").more


def test_exactly_as_many_threads_as_are_sent_have_no_older_ones(there: Together):
    begun = [says(there, HUMAN, f"Thread {n}") for n in range(MOST)]
    found = channel(there)
    assert len(found.threads) == MOST and not found.more
    assert [one.first.id for one in channel(there, f"{GENERAL}?before={begun[0]}").threads] == begun


def test_a_channel_without_a_message(there: Together):
    found = channel(there)
    assert (found.project, found.channel, found.threads, found.more) == ("shop", "general", (), False)
    assert found.can_write and found.note is None and found.unread_to is None


def test_a_thread_in_its_channel_says_who_replied(there: Together):
    first = says(there, HUMAN, "Hello")
    says(there, "Ada", "One", first)
    says(there, "Quinn", "Two", first)
    says(there, "Ada", "Three", first)
    (line,) = channel(there).threads
    assert (line.first.text, line.first.you, line.replies, line.who) == ("Hello", True, 3, ("Ada", "Quinn"))
    assert line.last == thread(there, first).replies[-1].at


@pytest.mark.rule("R10.3-2")
def test_a_channel_counts_its_own_messages_and_a_thread_its_replies(there: Together):
    first = says(there, "Ada", "Hello")
    second = says(there, "Quinn", "Good morning")
    mine = says(there, HUMAN, "Hi")
    reply = says(there, "Ada", "And how are you?", first)
    last = says(there, "Ada", "Are you there?", first)
    says(there, "Ada", "Hi to you", mine)
    assert unread(there) == 2
    assert [one.unread for one in channel(there).threads] == [2, 0, 1]
    assert channel(there).unread_to == second

    seen(there, second)  # you've opened the channel
    assert unread(there) == 0 and channel(there).unread_to is None
    assert [one.unread for one in channel(there).threads] == [2, 0, 1]
    opened = thread(there, first)
    assert (opened.unread_from, opened.unread_to) == (reply, last)

    seen(there, last, first)  # and the thread
    assert [one.unread for one in channel(there).threads] == [0, 0, 1]
    opened = thread(there, first)
    assert (opened.unread_from, opened.unread_to) == (None, None)


def test_reading_a_channel_goes_only_up_to_what_you_saw(there: Together):
    first = says(there, "Ada", "Hello")
    says(there, "Ada", "Something new")
    seen(there, first)
    assert unread(there) == 1


def test_what_was_read_in_one_tab_is_read_in_the_others(there: Together, its_site: Site):
    first = says(there, "Ada", "Hello")

    def counts(sent: Any) -> int:
        return next(one["unread"] for one in sent["shell"]["channels"] if one["name"] == "general")

    with its_site.live(GENERAL) as one, its_site.live("/p/shop/channels/dev") as other:
        assert counts(one.until(1)) == counts(other.until(1)) == 1
        seen(there, first)
        assert counts(one.until(2, 1)) == counts(other.until(2, 1)) == 0


# ---- a thread -------------------------------------------------------------------------------------------------------


def test_a_corrected_message_leads_to_the_new_one(there: Together):
    first = says(there, HUMAN, "Helo")
    says(there, HUMAN, "Hallo", first, replaces=first)
    last = says(there, HUMAN, "Hello", first, replaces=first)
    opened = thread(there, first)
    assert opened.first.replaced_by == last and opened.replies[-1].replaces == first
    assert channel(there).threads[0].first.replaced_by == last


def test_a_message_has_its_reactions_and_says_whether_it_is_for_you(there: Together):
    first = says(there, "Ada", "@human look at this")
    chat = there["shop"].core.chat
    for author, emoji in (("Quinn", "👍"), (HUMAN, "👍"), ("Quinn", "🎉")):
        chat.hand_in(React(new_id(), author, first, emoji))
    shown = channel(there).threads[0].first
    assert shown.tags_you and not shown.you
    found = {one.emoji: (set(one.who), one.you) for one in shown.reactions}
    assert found == {"👍": ({"Quinn", HUMAN}, True), "🎉": ({"Quinn"}, False)}
    says(there, "Ada", "Write `@human` for that")
    assert not channel(there).threads[1].first.tags_you


@pytest.mark.rule("R10.4-5")
def test_who_works_on_an_answer_is_under_the_thread(there: Together):
    chat = there["shop"].core.chat
    first = says(there, HUMAN, "@quinn is it tested?")
    (wait,) = chat.sessions()
    facts = RunFacts(provider="scripted", model="one", effort=None, file="run.jsonl")
    run = chat.start_session(new_id(), facts, wait.employee, [one.id for one in wait.messages])
    (works,) = thread(there, first).working
    assert (works.employee, works.run) == ("Quinn", f"/p/shop/runs/{run}")
    assert thread(there, says(there, HUMAN, "Something else")).working == ()

    says(there, "Quinn", "Yes", first, run=run)
    assert thread(there, first).replies[-1].run == f"/p/shop/runs/{run}"
    chat.end_session(run, RunEnded(id=new_id(), ticket=None, run=run, how="handed_in"))
    assert thread(there, first).working == ()


@pytest.mark.parametrize(
    "address",
    [
        "/p/shop/channels/nowhere",
        "/p/shop/channels/general/999",
        "/p/shop/channels/general/one",
        "/p/shop/channels/general/99999999999999999999",
        "/p/shop/channels/dev/{first}",
        "/p/shop/channels/general/{reply}",
        "/help/{first}",
    ],
)
def test_an_address_of_no_thread(there: Together, address: str):
    first = says(there, HUMAN, "Hello")
    reply = says(there, "Ada", "Hi", first)
    with looking(there) as read:
        assert isinstance(page(read, address.format(first=first, reply=reply)), Missing)


# ---- a project that doesn't run -------------------------------------------------------------------------------------


def test_a_project_that_does_not_run_has_its_messages_and_a_note(there: Together):
    says(there, HUMAN, "Hello")
    there.shared.comes_to("shop", "wrong", "Its settings are wrong")
    found = channel(there)
    assert [one.first.text for one in found.threads] == ["Hello"]
    assert found.can_write and found.note == "What you write is read once shop runs."


@pytest.mark.parametrize("state", ["importing", "import_failed"])
@pytest.mark.parametrize("where", ["channels/general", "channels/general/1", "workflow/epic", "employees/Ada"])
def test_a_project_in_its_first_import_has_only_the_line_at_the_top(there: Together, state: Any, where: str):
    there.shared.comes_to("blog", state, "Its tests fail")
    with looking(there) as read:
        assert page(read, f"/p/blog/{where}") == Missing("missing", None, None)


def test_an_archived_project_can_only_be_read(there: Together):
    says(there, HUMAN, "Hello")
    there.shared.comes_to("shop", "archived")
    found = channel(there)
    assert len(found.threads) == 1 and not found.can_write and found.note is not None


def test_a_channel_that_is_gone_can_only_be_read(there: Together):
    says(there, HUMAN, "Hello", channel="dev")
    file = there.home.project("shop").settings / "project.yaml"
    file.write_text(file.read_text() + "\nchannels:\n  product: []\n")
    found = channel(there, "/p/shop/channels/dev")
    assert len(found.threads) == 1 and not found.can_write
    assert found.note == "#dev isn't in the settings any more, so it can only be read."


def test_what_waits_in_the_mailbox_is_shown(there: Together):
    first = says(there, "Ada", "Hello")
    reply = says(there, "Ada", "Are you there?", first)
    there.shared.comes_to("shop", "wrong", "Its settings are wrong")
    leaves(there, Post(new_id(), HUMAN, Place("general", first), "Yes"))
    leaves(there, Post(new_id(), HUMAN, Place("general"), "Something new"))
    leaves(there, React(new_id(), HUMAN, first, "👍"))
    found = channel(there)
    line, new = found.threads
    assert (line.replies, line.who, line.first.reactions[0].you) == (2, (HUMAN, "Ada"), True)
    assert (new.first.text, new.first.you, new.first.waits) == ("Something new", True, True)
    answers = thread(there, first).replies
    assert [(one.text, one.waits) for one in answers] == [("Are you there?", False), ("Yes", True)]
    assert len({new.first.id, answers[1].id}) == 2 and answers[1].id < 0
    assert line.last == answers[1].at

    assert unread(there) == 1
    leaves(there, Seen(new_id(), Place("general"), first))
    leaves(there, Seen(new_id(), Place("general", first), reply))
    assert unread(there) == 0 and channel(there).threads[0].unread == 0


def test_what_was_taken_in_does_not_wait_any_more(there: Together):
    """Its file is only removed after it was saved."""
    given = Post(new_id(), HUMAN, Place("general"), "Hello")
    there["shop"].core.chat.hand_in(given)
    leaves(there, given)
    (line,) = channel(there).threads
    assert not line.first.waits


# ---- #help ----------------------------------------------------------------------------------------------------------


def test_help_is_a_channel_without_a_project(there: Together):
    there.shared.tell("one", "Hello")
    found = channel(there, "/help")
    assert (found.project, found.channel, found.can_write) == (None, HELP, True)
    first = found.threads[-1].first
    opened = channel(there, f"/help/{first.id}").thread
    assert opened is not None and opened.first.text == "Hello"


def test_what_you_write_in_instructions_holds_for_everybody(there: Together):
    instructions = "/p/shop/channels/instructions"
    runs = channel(there, instructions)
    assert (runs.can_write, runs.note) == (True, "What you write here holds for every employee.")
    breaks(there)
    found = channel(there, instructions)
    note = "What you write here holds for every employee. It is read once shop runs."
    assert (found.can_write, found.note) == (True, note)
