"""What the website's server sends to whom, and what it refuses."""

import socket
import time
from pathlib import Path
from typing import Any, cast

import pytest

from swarm_cafe.home import Home
from swarm_cafe.projects.store import Refusal
from swarm_cafe.runner.desk import Desk
from swarm_cafe.website.changes import Changes
from swarm_cafe.website.server import Website
from tests.site.conftest import Site, threads, until
from tests.support.gates import Clock

POLICY = (
    "default-src 'none'; script-src 'self'; style-src 'self'; font-src 'self'; img-src 'self'; connect-src 'self'; "
    "frame-ancestors 'none'; base-uri 'none'; form-action 'self' https://github.com"
)
LINK = {"Sec-Fetch-Site": "cross-site", "Sec-Fetch-Mode": "navigate", "Sec-Fetch-Dest": "document"}


@pytest.mark.rule("R10.8-3")
def test_it_only_listens_on_this_machine(site: Site):
    assert site.server_address[0] == "127.0.0.1"
    with pytest.raises(OSError):
        socket.create_connection(("127.0.0.2", site.server_address[1]), timeout=5)


@pytest.mark.parametrize(
    "headers",
    [
        {"Host": "evil.example"},
        {"Host": "localhost"},
        {"Origin": "http://evil.example"},
        {"Origin": "null"},
        {"Sec-Fetch-Site": "cross-site"},
        {**LINK, "Sec-Fetch-Dest": "iframe"},
    ],
)
def test_another_website_is_refused(site: Site, headers: dict[str, str]):
    assert site.get("/live?page=/help", headers).status == 403
    assert site.get("/", headers).status == 403
    assert site.post("post", {}, headers).status == 403


def test_a_link_from_elsewhere_opens_a_page(site: Site):
    answer = site.get("/p/shop/channels/general", LINK)
    assert (answer.status, answer.body) == (200, b"the page")
    assert answer.headers["Content-Security-Policy"] == POLICY
    assert answer.headers["X-Content-Type-Options"] == "nosniff"


def test_every_answer_has_the_policy(site: Site):
    answers = [site.get("/", {"Host": "evil.example"}), site.post("nothing", {}), site.ask("DELETE", "/")]
    assert [one.status for one in answers] == [403, 400, 501]
    assert {one.headers["Content-Security-Policy"] for one in answers} == {POLICY}


def test_it_sends_the_files_of_the_website(site: Site):
    script = site.get("/assets/app.js?a=b")
    assert (script.status, script.body) == (200, b"1")
    assert script.headers["Content-Type"].startswith("text/javascript")
    for address in ("/", "/help", "/p/shop/employees/QA%20lead", "/p/shop/employees/J%C3%BCrgen", "/p/a%23b", "/["):
        page = site.get(address)
        assert (page.status, page.body) == (200, b"the page")
        assert page.headers["Content-Type"].startswith("text/html")


@pytest.mark.parametrize(
    "path",
    [
        "/../../shared.yaml",
        "/../home/shared.yaml",
        "/%2e%2e/home/shared.yaml",
        "/..%2fhome%2fshared.yaml",
        "/%2e%2e%2fhome%2fshared.yaml",
        "/assets/../../home/shared.yaml",
        "//home/shared.yaml",
        "/link",
        "/a%00b",
    ],
)
def test_a_file_outside_the_website_is_never_sent(site: Site, tmp_path: Path, files: Path, path: str):
    secret = tmp_path / "home" / "shared.yaml"
    assert secret.exists()
    (files / "link").symlink_to(secret)
    answer = site.get(path)
    assert answer.status == 404 or (answer.status, answer.body) == (200, b"the page")


def test_nothing_is_sent_while_the_website_is_not_built(site: Site, files: Path):
    (files / "index.html").unlink()
    answer = site.get("/help")
    assert answer.status == 404 and "isn't built" in answer.json["error"]


def test_a_request_that_is_too_large_is_refused(site: Site):
    assert site.ask("POST", "/api/post", b"", {"Content-Length": "1000001"}).status == 413
    assert site.ask("POST", "/api/post", b"", {"Content-Length": "many"}).status == 413
    assert site.ask("POST", "/somewhere", b"{}").status == 404


def test_a_port_that_is_taken_is_named(tmp_path: Path, files: Path):
    home = Home(tmp_path, "default")
    with socket.create_server(("127.0.0.1", 0)) as other:
        port = other.getsockname()[1]
        website = Website(home, Desk(cast(Any, None)), Changes(), port, files, Clock())
        with pytest.raises(Refusal) as refused:
            website.start()
        website.stop()  # which has nothing to do
    how = f'Set another one in {home.shared}, as "port: <number>"'
    assert str(refused.value) == f"port: {port} is in use by another program. {how}"


def test_stopping_ends_every_connection(site: Site):
    """Also of a browser that has connected and says nothing."""
    with socket.create_connection(site.server_address) as silent, site.live("/help") as live:
        live.until(1)
        until(lambda: len(threads()) == 2)
        begun = time.monotonic()
        site.website.stop()
        assert time.monotonic() - begun < 3
        assert live.ended.wait(1) and silent.recv(1) == b""
        until(lambda: not threads(), 1)
        site.website.stop()  # again, nothing happens
    with pytest.raises(OSError):
        site.get("/")
