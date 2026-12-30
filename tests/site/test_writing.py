"""What you write: into a project, into one that doesn't run, and into `#help`."""

import json
import time
import uuid
from typing import Any
from urllib.parse import urlencode

import pytest

from swarm_cafe import letters
from swarm_cafe.chat.chat import Place, Post, React, Seen
from swarm_cafe.chat.team import HUMAN, tag_of
from swarm_cafe.projects.store import Refusal
from swarm_cafe.website.pages import page
from swarm_cafe.website.pages.shell import only, shell
from tests.site.conftest import Answer, Live, Site, looking, until
from tests.site.test_writes import beside, message
from tests.support.projects import Together

GENERAL = "/p/shop/channels/general"
TOKEN = "sk-ant-oat01-" + "aB3dE5fG7h" * 5


def new_id() -> str:
    return uuid.uuid4().hex


def breaks(there: Together, how: str = "employees: 7\n") -> str:
    """Its settings are wrong from the next start on. Gives back what they were."""
    file = there.home.project("shop").settings / "project.yaml"
    before = file.read_text()
    there.close()
    file.write_text(before + how)
    there.open()
    return before


def mends(there: Together, settings: str) -> None:
    there.close()
    (there.home.project("shop").settings / "project.yaml").write_text(settings)
    there.open()


def waiting(there: Together) -> list[letters.Letter]:
    return letters.read(there.home.project("shop").chat)


def saved(there: Together) -> list[str]:
    """What you wrote, also once the loop has ended."""
    with looking(there) as read:
        con = read.project("shop")
        assert con is not None
        return [text for (text,) in con.execute("SELECT text FROM chat_message WHERE author = 'human' ORDER BY id")]


def of_threads(live: Live) -> dict[str, bool]:
    """Each first message on the page now, and whether it waits."""
    return {one["first"]["text"]: one["first"]["waits"] for one in live.sent[-1]["page"]["threads"]}


def reaction(number: int, emoji: str = "👍", project: str | None = "shop") -> dict[str, Any]:
    return {"project": project, "message": number, "emoji": emoji, "id": new_id()}


def answers(there: Together, site: Site, *asked: tuple[str, object]) -> list[Answer]:
    found: list[Answer] = []
    beside(there, lambda: found.extend(site.post(what, given) for what, given in asked))
    return found


# ---- a project that runs --------------------------------------------------------------------------------------------


def test_an_answer_a_correction_and_a_reaction(there: Together, its_site: Site):
    def does() -> None:
        first = its_site.post("post", message("Hello", "shop", "general")).json["message"]
        place = {"channel": "general", "thread": first, "ticket": None}
        second = its_site.post("post", message("Two years", "shop", place=place)).json["message"]
        third = its_site.post("post", message("Three years", "shop", place=place, replaces=second)).json["message"]
        assert its_site.post("react", reaction(first)).status == 200
        assert its_site.post("react", reaction(first)).status == 200  # as from two tabs
        with its_site.live(f"{GENERAL}/{first}") as live:
            opened = live.until(1)["page"]["thread"]
        assert opened["first"]["reactions"] == [{"emoji": "👍", "who": ["human"], "you": True}]
        assert [(one["id"], one["replaced_by"]) for one in opened["replies"]] == [(second, third), (third, None)]

    beside(there, does)


@pytest.mark.rule("R10.4-6")
def test_a_refusal_says_why_and_saves_nothing(there: Together, its_site: Site):
    tag, emoji, empty = answers(
        *(there, its_site),
        ("post", message("@codr go on", "shop", "general")),
        ("react", reaction(1, "nope")),
        ("post", message(" ", "shop", "general")),
    )
    assert [one.status for one in (tag, emoji, empty)] == [409, 409, 409]
    assert "nobody has the tag @codr" in tag.json["error"] and "message is empty" in empty.json["error"]
    assert saved(there) == [] and waiting(there) == []


ODD = ["mit \"Anführungszeichen\" und 'einem'", "Zwei\nZeilen\n\n  und mehr", "🙂", "$HOME `ls`", "-nope", "--replaces"]


def test_the_text_arrives_unchanged(there: Together, its_site: Site):
    found = answers(there, its_site, *(("post", message(text, "shop", "general")) for text in ODD))
    assert [one.status for one in found] == [200] * len(ODD) and saved(there) == ODD


def test_half_a_character_is_refused(there: Together, its_site: Site):
    """A database can't save it."""
    given = json.dumps(message("\udcff", "shop", "general")).encode()
    found: list[Answer] = []
    beside(there, lambda: found.append(its_site.ask("POST", "/api/post", given)))
    assert 400 <= found[0].status < 500 and saved(there) == []


def test_help_never_saves_a_token(there: Together, its_site: Site):
    (answer,) = answers(there, its_site, ("post", message(f"I have {TOKEN} for you")))
    assert answer.status == 200
    assert "I have ••• for you" in there.told()
    files = [file for file in there.home.shared.parent.rglob("*") if file.is_file()]
    assert files and not [file for file in files if TOKEN.encode() in file.read_bytes()]


# ---- one that doesn't run -------------------------------------------------------------------------------------------


@pytest.mark.rule("R10.1-4")
def test_a_project_that_does_not_run_gets_it_later(there: Together, its_site: Site):
    before = breaks(there)
    given = message("Is anybody there?", "shop", "general")
    first, again = answers(there, site_of(there, its_site), ("post", given), ("post", given))
    assert (first.status, first.json) == (200, {"message": None}) and again.status == 200
    assert len(waiting(there)) == 1
    mends(there, before)
    there.until(lambda: not waiting(there))
    assert saved(there) == ["Is anybody there?"]


def test_messages_that_wait_arrive_unchanged_and_in_their_order(there: Together, its_site: Site):
    before = breaks(there)
    given = [("post", message(text, "shop", "general")) for text in ODD]
    assert [one.status for one in answers(there, site_of(there, its_site), *given)] == [200] * len(ODD)
    mends(there, before)
    there.until(lambda: not waiting(there))
    assert saved(there) == ODD


@pytest.mark.rule("R4.2-1")
def test_a_wish_that_was_written_while_the_project_did_not_run_becomes_an_epic(there: Together, its_site: Site):
    before = breaks(there)
    wish = message("I'd like a cart", "shop", "product")
    (answer,) = answers(there, site_of(there, its_site), ("post", wish))
    assert answer.status == 200 and there.states() == {"shop": "wrong"}
    mends(there, before)
    epics = "SELECT title FROM version JOIN ticket ON ticket.id = version.ticket WHERE level = 'epic' AND number = 1"
    there.until(lambda: there["shop"].all(epics))
    assert there["shop"].all(epics) == [("I'd like a cart",)]


def site_of(there: Together, site: Site) -> Site:
    """After a restart, another outer loop answers."""
    site.website.projects = there.outer.asks
    return site


def test_an_open_page_shows_at_once_what_waits(there: Together, its_site: Site):
    breaks(there)
    site_of(there, its_site)

    def does() -> None:
        with its_site.live(GENERAL) as live:
            live.until(1)
            time.sleep(0.3)  # nothing else changes any more
            begun = time.monotonic()
            assert its_site.post("post", message("Is anybody there?", "shop", "general")).status == 200
            until(lambda: of_threads(live) == {"Is anybody there?": True}, 1)
            assert time.monotonic() - begun < 1

    beside(there, does)


def test_a_page_looks_again_after_a_message_is_in_the_mailbox(there: Together, monkeypatch: pytest.MonkeyPatch):
    """A mailbox is a folder, so no database says that something is new. The loop hides it when it's missing."""
    breaks(there)
    put, last = letters.put, list[int]()

    def puts(*given: Any) -> None:
        put(*given)
        last.append(there.changes.newer(-1, 0))

    monkeypatch.setattr(letters, "put", puts)
    there.outer.write("shop", Post(new_id(), HUMAN, Place("general"), "Hello"))
    assert there.changes.newer(-1, 0) > last[0]


def test_what_you_have_read_and_a_reaction_wait_too(there: Together, its_site: Site):
    shop = there["shop"].core.chat
    number = shop.hand_in(Post(new_id(), "Ada", Place("general"), "Hello"))
    before = breaks(there)
    seen = {"project": "shop", "place": {"channel": "general"}, "until": number, "id": new_id()}
    found = answers(there, site_of(there, its_site), ("seen", seen), ("react", reaction(number)))
    assert [one.status for one in found] == [200, 200] and len(waiting(there)) == 2
    with looking(there) as read:
        there_now: Any = page(read, GENERAL)
    assert there_now.unread_to is None and there_now.threads[0].first.reactions[0].you
    mends(there, before)
    there.until(lambda: not waiting(there))
    assert there["shop"].all("SELECT emoji FROM chat_reaction") == [("👍",)]
    assert there["shop"].all("SELECT until FROM chat_seen") == [(number,)]


def test_what_can_never_be_taken_is_refused_before_it_waits(there: Together, its_site: Site):
    breaks(there, "limits: 7\n")
    found = answers(
        *(there, site_of(there, its_site)),
        ("post", message("Hi", "shop", "nowhere")),
        ("post", message("@codr go on", "shop", "general")),
        ("react", reaction(999)),
        ("post", message("Hi", "shop", place={"ticket": 99})),
    )
    assert [one.status for one in found] == [409] * 4
    assert "there is no channel #nowhere" in found[0].json["error"]
    assert waiting(there) == []


def test_what_waits_comes_before_what_is_written_later(there: Together):
    """A project can start again between two messages."""
    shop, first = there["shop"], Post(new_id(), HUMAN, Place("general"), "First")
    letters.put(shop.home.chat, letters.packed(first), first.id)
    there.outer.write("shop", Post(new_id(), HUMAN, Place("general"), "Second"))
    assert saved(there) == ["First", "Second"]
    assert there.outer.write("shop", first) is not None and saved(there) == ["First", "Second"]


@pytest.mark.parametrize(
    ("state", "why"),
    [
        ("importing", "nobody works in shop, since it's still being imported"),
        ("import_failed", "nobody works in shop, since its import needs your answer in #help"),
        ("archived", "nobody works in shop, since it's archived"),
        ("deleting", "shop is being deleted"),
    ],
)
def test_where_nobody_works_nothing_can_be_written(there: Together, state: Any, why: str):
    breaks(there)
    there.shared.comes_to("shop", state, "The reason")
    place = Place("general")
    for given in (Post(new_id(), HUMAN, place, "Hi"), React(new_id(), HUMAN, 1, "👍"), Seen(new_id(), place, 1)):
        with pytest.raises(Refusal) as refused:
            there.outer.write("shop", given)
        assert str(refused.value) == why
    assert waiting(there) == []


@pytest.mark.rule("R10.1-4")
@pytest.mark.parametrize("how", ["employees: [\n", "channels: 7\n"])
def test_every_channel_can_be_written_in_while_the_settings_cannot_be_read(there: Together, its_site: Site, how: str):
    first = there["shop"].core.chat.hand_in(Post(new_id(), HUMAN, Place("product"), "Gift cards"))
    before = breaks(there, how)
    with looking(there) as read:
        found: Any = page(read, "/p/shop/channels/product")
    assert found.can_write and found.note == "What you write is read once shop runs."
    answer, wrong = answers(
        *(there, site_of(there, its_site)),
        ("post", message("For three years", "shop", place={"channel": "product", "thread": first})),
        ("post", message("In no thread", "shop", place={"channel": "product", "thread": 999})),
    )
    assert answer.status == 200, answer.json
    assert wrong.status == 409 and "there is no thread 999" in wrong.json["error"]
    mends(there, before)
    there.until(lambda: not waiting(there))
    assert saved(there) == ["Gift cards", "For three years"]


def test_a_tag_is_no_mistake_while_nobody_can_say_who_is_there(there: Together):
    breaks(there, "employees: 7\n")
    there.outer.write("shop", Post(new_id(), HUMAN, Place("general"), "@ada go on"))
    assert len(waiting(there)) == 1


def test_nothing_is_new_in_an_archived_project(there: Together):
    """So its page never says that you've read something, which couldn't be saved."""
    there["shop"].core.chat.hand_in(Post(new_id(), "Ada", Place("general"), "Hello"))
    there.shared.comes_to("shop", "archived")
    with looking(there) as read:
        found: Any = page(read, GENERAL)
    assert found.unread_to is None and found.threads[0].first.text == "Hello"


# ---- what is suggested ----------------------------------------------------------------------------------------------


@pytest.mark.rule("R10.4-3")
def test_the_tag_that_is_suggested_is_the_one_that_counts(there: Together, its_site: Site):
    file = there.home.project("shop").settings / "project.yaml"
    mends(there, file.read_text().replace("Quinn", "QA lead"))
    with looking(there) as read:
        around = shell(read, GENERAL, None, only("1", "default"))
    tags = {one.name: one.tag for one in around.employees}
    assert tags["QA lead"] == "qa-lead" == tag_of("QA lead")
    text = " ".join(f"@{tag}" for tag in tags.values())
    (answer,) = answers(there, site_of(there, its_site), ("post", message(text, "shop", "general")))
    assert answer.status == 200, answer.json
    assert saved(there) == [text] and waiting(there) == []


def suggested(site: Site, typed: str, project: str = "shop") -> list[tuple[int, str]]:
    answer = site.get(f"/api/suggestions?{urlencode({'project': project, 'typed': typed})}")
    assert answer.status == 200, answer.json
    return [(one["id"], one["title"]) for one in answer.json["tickets"]]


def test_tickets_are_suggested_by_their_number_and_their_title(there: Together, its_site: Site):
    shop = there["shop"]
    ids = [shop.written(title=title) for title in ("Gift cards", "Übersetzungen", "Cards by email")]
    assert suggested(its_site, "card") == [(ids[2], "Cards by email"), (ids[0], "Gift cards")]
    assert suggested(its_site, "über") == [(ids[1], "Übersetzungen")]
    assert suggested(its_site, str(ids[0]))[0] == (ids[0], "Gift cards")
    assert suggested(its_site, "nothing") == []


def test_nothing_is_suggested_where_there_is_nothing(there: Together, its_site: Site):
    there.shared.comes_to("blog", "importing")
    assert suggested(its_site, "1", "blog") == []
    assert its_site.get("/api/suggestions?project=other&typed=1").status == 409
    assert its_site.get("/api/suggestions?typed=1").status == 400
    foreign = {"Origin": "http://other.example"}
    assert its_site.get("/api/suggestions?project=shop&typed=1", foreign).status == 403


# ---- one that can't be taken after all ------------------------------------------------------------------------------


def test_a_channel_that_is_gone_meanwhile_is_told_with_the_text(there: Together):
    there.close()
    lost = Post(new_id(), HUMAN, Place("sales"), f"Any news?\nThe token is {TOKEN}")
    letters.put(there.home.project("shop").chat, letters.packed(lost), lost.id)
    there.open()
    there.until(lambda: not waiting(there))
    (told,) = [text for text in there.told() if "couldn't be taken" in text]
    assert told.startswith("Your message in #sales of shop couldn't be taken: there is no channel #sales")
    assert "It said: Any news?\nThe token is •••" in told
    # as after a crash, before its file was removed
    letters.put(there.home.project("shop").chat, letters.packed(lost), lost.id)
    there.until(lambda: not waiting(there))
    assert len([text for text in there.told() if "couldn't be taken" in text]) == 1
