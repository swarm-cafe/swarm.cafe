"""The lasting connection: an open page gets its whole content again when that has changed."""

import time

import pytest

from swarm_cafe.chat.chat import Place, Post
from swarm_cafe.chat.team import HUMAN
from swarm_cafe.website import server
from tests.site.conftest import Site, hang_up, threads, until
from tests.support.projects import Together


def test_the_content_comes_at_once(there: Together, its_site: Site):
    there.shared.tell("one", "Hello")
    with its_site.live("/help") as live:
        first = live.until(1)
        assert first["shell"]["swarm"] == "default" and first["shell"]["version"]
        page = first["page"]
        assert (page["page"], page["project"], page["channel"]) == ("channel", None, "help")
        assert (page["threads"][-1]["first"]["author"], live.texts()[-1]) == ("assistant", "Hello")


def test_a_saved_message_is_sent_once(there: Together, its_site: Site):
    with its_site.live("/help") as live:
        live.until(1)
        there.shared.tell("one", "What is new\nand <b>bold</b> \u2028")
        live.until(2, 1)
        assert live.texts()[-1] == "What is new\nand <b>bold</b> \u2028"
        time.sleep(0.5)
        assert len(live.sent) == 2


def test_a_message_of_a_project_is_sent(there: Together, its_site: Site):
    with its_site.live("/p/shop/channels/general") as live, its_site.live("/help") as other:
        live.until(1)
        other.until(1)
        there["shop"].core.chat.hand_in(Post("a" * 32, HUMAN, Place("general"), "Good morning"))
        assert live.until(2, 1)["page"]["project"] == "shop" and live.texts() == ["Good morning"]
        time.sleep(0.3)
        assert len(other.sent) == 1


def test_what_changes_nothing_on_the_page_is_not_sent(there: Together, its_site: Site):
    with its_site.live("/help") as live:
        live.until(1)
        for _ in range(5):
            with there.shared.store.transaction():
                pass
        there["shop"].core.chat.hand_in(Post("a" * 32, HUMAN, Place("general"), "Good morning"))
        time.sleep(0.5)
        assert len(live.sent) == 1


@pytest.mark.parametrize("busy", [False, True])
def test_a_reader_that_has_gone_is_noticed(
    there: Together, its_site: Site, monkeypatch: pytest.MonkeyPatch, busy: bool
):
    """After two of the lines that show that it's alive. Also when much is saved that isn't on the page."""
    assert 2 * server.ALIVE < 11
    monkeypatch.setattr(server, "ALIVE", 0.2)
    with its_site.live("/help") as live:
        until(lambda: live.comments >= 2)
        assert len(threads()) == 1
        hang_up(live)
        begun = time.monotonic()
        while threads():
            assert time.monotonic() - begun < 2
            if busy:
                there.changes.changed()
            time.sleep(0.005)


@pytest.mark.parametrize(
    "page", ["/nowhere", "/p/other/channels/general", "/p/..%252f/channels/general", "/p/%252e%252e/channels/general"]
)
def test_an_address_that_leads_nowhere(its_site: Site, page: str):
    with its_site.live(page) as live:
        found = live.until(1)["page"]
        assert found["page"] == "missing" and "There is nothing" in found["why"]


def test_without_an_address_there_is_nothing_to_send(its_site: Site):
    assert its_site.get("/live").status == 400


def test_a_database_that_cannot_be_read_is_said(there: Together, its_site: Site):
    there.close()
    there.home.project("shop").database.write_text("no database" * 100)
    try:
        with its_site.live("/p/shop/channels/general") as live:
            found = live.until(1)["page"]
            assert found["page"] == "missing" and "can't be read" in found["why"]
    finally:
        for file in there.home.project("shop").folder.glob("swarm.db*"):
            file.unlink()
        there.open()
