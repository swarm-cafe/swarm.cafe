"""The search of the website: where it looks, and where a result opens."""

from pathlib import Path
from typing import Any
from urllib.parse import urlencode

import pytest

from swarm_cafe.chat.chat import Place, Post
from swarm_cafe.chat.team import HELP, HUMAN
from swarm_cafe.website.data import BoardPage, ChannelPage, Hit
from swarm_cafe.website.pages import page
from swarm_cafe.website.pages.search import MOST, search
from tests.site.conftest import Site, looking
from tests.site.test_chat_pages import new_id
from tests.support.projects import Together, together


def says(there: Together, text: str, project: str = "shop", author: str = HUMAN, **place: Any) -> int:
    return there[project].core.chat.hand_in(Post(new_id(), author, Place(**place), text))


def found(there: Together, words: str, project: str | None = "shop") -> list[Hit]:
    with looking(there) as read:
        there_is = search(read, words, project)
    assert there_is.left_out == ()
    return list(there_is.found)


@pytest.mark.rule("R10.3-3")
def test_it_finds_messages_in_every_channel_and_thread_and_tickets(there: Together):
    first = says(there, "The catalogue is long", channel="product")
    reply = says(there, "Which catalogue?", author="Ada", channel="product", thread=first)
    epic = there["shop"].written(title="A better catalogue")
    comment = says(there, "This catalogue", ticket=epic)
    says(there, "Something else", channel="dev")
    assert [(one.kind, one.title, one.who, one.opens) for one in found(there, "catalogue")] == [
        ("message", f"Comment on #{epic}", HUMAN, f"/p/shop/tickets/{epic}?message={comment}"),
        ("ticket", f"#{epic} A better catalogue", None, f"/p/shop/tickets/{epic}"),
        ("message", "Thread in #product", "Ada", f"/p/shop/channels/product/{first}?message={reply}"),
        ("message", "#product", HUMAN, f"/p/shop/channels/product/{first}?message={first}"),
    ]


@pytest.mark.rule("R10.3-3", "R10.3-4")
def test_a_result_opens_where_it_was_written(there: Together):
    """The page highlights the message of the address (web/src/app/App.test.tsx)."""
    first = says(there, "The catalogue", channel="product")
    reply = says(there, "Which catalogue?", author="Ada", channel="product", thread=first)
    epic = there["shop"].written()
    comment = says(there, "This catalogue", ticket=epic)
    there.outer.help.write(Post(new_id(), HUMAN, Place(HELP), "A catalogue for #help"))
    for hit in found(there, "catalogue"):
        with looking(there) as read:
            opened = page(read, hit.opens)
        number = int(hit.opens.partition("?message=")[2])
        if number == comment and hit.project == "shop":
            assert isinstance(opened, BoardPage) and opened.ticket is not None
            assert number in [one.id for one in opened.ticket.comments]
        else:
            assert isinstance(opened, ChannelPage) and opened.thread is not None and opened.project == hit.project
            assert number in [opened.thread.first.id, *(one.id for one in opened.thread.replies)]
            assert hit.project is None or number in (first, reply)


@pytest.mark.rule("R10.3-3")
def test_it_looks_in_one_project_and_in_help_or_everywhere(tmp_path: Path):
    with together(tmp_path, "blog", "shop") as there:
        says(there, "A gift in the shop", channel="general")
        says(there, "A gift in the blog", "blog", channel="general")
        there.shared.tell("one", "A gift for you")
        assert [one.project for one in found(there, "gift")] == [None, "shop"]
        everywhere = found(there, "gift", None)
        assert [one.project for one in everywhere] == [None, "blog", "shop"]  # the newest first
        assert everywhere[1].opens.startswith("/p/blog/channels/general/")
        there.shared.comes_to("blog", "archived")
        assert [one.project for one in found(there, "gift", None)] == [None, "shop"]
        assert [one.project for one in found(there, "gift", "blog")] == [None]


def test_what_is_typed_is_never_the_syntax_of_a_search(there: Together):
    message = says(there, 'It says "sold out" for a*b', channel="general")
    for words in ('"sold', '"sold out"', "a*b", "sold* out"):
        (one,) = found(there, words)
        assert one.opens == f"/p/shop/channels/general/{message}?message={message}"
    for words in ('"', "*", "NOT", "", " ", "nothing like this"):
        assert found(there, words) == []


def test_a_long_message_shows_the_part_with_the_words(there: Together):
    says(there, "word " * 200 + "here is the needle in it " + "word " * 200, channel="general")
    (one,) = found(there, "NEEDLE")
    assert one.text.startswith("…") and one.text.endswith("…") and len(one.text) < 260
    assert "the needle in it" in one.text


def test_the_part_with_the_words_is_found_after_letters_that_grow_when_they_are_folded(there: Together):
    """`ß` counts as `ss` in a search, and `İ` as two characters."""
    says(there, "ß" * 150 + "İ" * 150 + " here is the needle in it " + "word " * 200, channel="general")
    (one,) = found(there, "NEEDLE")
    assert "the needle in it" in one.text


def test_the_part_with_the_words_has_no_signs_of_its_formatting(there: Together):
    says(there, "He said:\n\n> The **needle** is in `hay.py`\n\n- so 2 * 3 * 4", channel="general")
    (one,) = found(there, "needle")
    assert one.text == "He said: The needle is in hay.py so 2 * 3 * 4"


def test_only_the_newest_are_sent(there: Together):
    for at in range(MOST + 5):
        says(there, f"Needle {at}", channel="general")
    hits = found(there, "needle")
    assert len(hits) == MOST and hits[0].text == f"Needle {MOST + 4}"


def test_a_project_that_cannot_be_read_is_named(there: Together, its_site: Site):
    there.shared.tell("one", "A gift for you")
    there.close()
    there.home.project("shop").database.write_text("no database" * 100)
    try:
        answer = its_site.get(f"/api/search?{urlencode({'words': 'gift', 'project': 'shop'})}")
        assert answer.status == 200 and answer.json["left_out"] == ["shop"]
        assert [one["title"] for one in answer.json["found"]] == ["#help"]
        with its_site.live("/activity") as live:
            sent = live.until(1)
            assert sent["page"]["page"] == "activity" and sent["shell"]["projects"][0]["new"] == 0
    finally:
        for file in there.home.project("shop").folder.glob("swarm.db*"):
            file.unlink()
        there.open()


def test_a_search_without_words_is_refused(site: Site):
    assert site.get("/api/search").status == 400
    assert site.get("/api/search?words=x").json == {"found": [], "left_out": []}
    assert site.get("/api/search?words=x", {"Origin": "http://evil.example"}).status == 403
