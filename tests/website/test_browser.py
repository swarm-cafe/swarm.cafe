"""The pinned browser, without asking Nix for it."""

import re
from pathlib import Path

import pytest

from website import browser, npm


@pytest.fixture(autouse=True)
def cache(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    folder = tmp_path / ".cache/website"
    monkeypatch.setattr(npm, "CACHE", folder)
    return folder


def test_without_nix_it_says_what_is_missing(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    monkeypatch.setenv("PATH", str(tmp_path))
    with pytest.raises(browser.NoBrowser) as missing:
        browser.ready()
    assert str(missing.value) == "The pictures need Nix, which isn't installed."


def test_no_font_of_the_machine_is_used(cache: Path):
    fonts = [Path("/nix/store/a-dejavu"), Path("/nix/store/b-emoji")]
    settings = browser.font_settings(Path("/nix/store/c-fontconfig"), fonts, cache / "fonts")
    named = re.findall(r"<(dir|cachedir|include)[^>]*>([^<]*)<", settings)
    assert {kind for kind, _ in named} == {"dir", "cachedir", "include"}
    assert [path for kind, path in named if kind == "dir"] == [str(font) for font in fonts]
    assert all(path.startswith(("/nix/store/", str(cache))) for _, path in named)


def test_nix_is_only_asked_when_the_pin_or_a_file_changed(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, cache: Path):
    pin = tmp_path / "nixpkgs.json"
    pin.write_text('{"revision": "one"}')
    monkeypatch.setattr(browser, "PIN", pin)
    asked: list[str] = []

    def build(revision: str, link: Path) -> list[Path]:
        asked.append(revision)
        store = [tmp_path / f"store/{revision}-{i}" for i in range(len(browser.PACKAGES))]
        (store[0] / "bin").mkdir(parents=True)
        (store[0] / "bin/chromium").touch()
        for path in store:
            path.mkdir(exist_ok=True)
        return store

    monkeypatch.setattr(browser, "nix_build", build)
    first = browser.ready()
    assert first.chromium == tmp_path / "store/one-0/bin/chromium"
    assert first.fonts.read_text().count("<dir>") == 3
    assert browser.ready() == first
    assert asked == ["one"]
    pin.write_text('{"revision": "two"}')
    assert browser.ready() != first
    assert asked == ["one", "two"]
    (tmp_path / "store/two-0/bin/chromium").unlink()
    (tmp_path / "store/two-0/bin").rmdir()
    (tmp_path / "store/two-0").rmdir()  # as after Nix has cleaned up
    browser.ready()
    assert asked == ["one", "two", "two"]


def test_each_file_with_tests_of_a_whole_swarm_keeps_its_own_pictures(monkeypatch: pytest.MonkeyPatch, cache: Path):
    chosen = browser.Browser(Path("/nix/store/a/bin/chromium"), Path("/fonts.conf"))
    ran: list[tuple[object, ...]] = []

    def run(*command: str, settings: dict[str, str]) -> int:
        ran.append((*command, settings))
        return 1

    monkeypatch.setattr(browser, "ready", lambda: chosen)
    monkeypatch.setattr(npm, "run", run)
    assert browser.whole("epic.spec.ts") == 1
    settings = {"CHROMIUM": "/nix/store/a/bin/chromium", "FONTCONFIG_FILE": "/fonts.conf"}
    assert ran == [("whole", "epic.spec.ts", "--output", str(cache / "whole/epic"), settings)]
