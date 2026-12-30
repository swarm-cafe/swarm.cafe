"""The browser and the fonts that draw the pictures, from one version of nixpkgs.

The tests in a real browser use them too.
"""

import json
import shutil
import subprocess
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from checks import stamp
from website import npm

PIN = stamp.ROOT / "website/nixpkgs.json"
# the browser, the settings for drawing text, and the fonts for what the website's own fonts don't have
PACKAGES = ["chromium", "fontconfig.out", "dejavu_fonts", "dejavu_fonts.minimal", "noto-fonts-color-emoji"]
# how text is drawn. None of them reads the machine's own settings or adds a folder with fonts
RULES = [
    "10-hinting-slight",
    "10-scale-bitmap-fonts",
    "10-sub-pixel-none",
    "10-yes-antialias",
    "11-lcdfilter-default",
    "30-metric-aliases",
    "45-generic",
    "45-latin",
    "48-spacing",
    "49-sansserif",
    "60-generic",
    "60-latin",
    "90-synthetic",
]


class NoBrowser(Exception):
    pass


@dataclass(frozen=True)
class Browser:
    chromium: Path
    fonts: Path  # the settings for fontconfig, which FONTCONFIG_FILE names


def ready() -> Browser:
    """Downloads the browser and the fonts, unless they are there already."""
    revision = json.loads(PIN.read_text())["revision"]
    record = npm.CACHE / "browser.json"
    settings = npm.CACHE / "fonts.conf"
    with npm.locked("browser"):
        there: dict[str, Any] = json.loads(record.read_text()) if record.exists() else {}
        store = [Path(path) for path in there.get("store", [])]
        if [there.get("revision"), there.get("packages")] != [revision, PACKAGES] or not all(p.exists() for p in store):
            store = nix_build(revision, npm.CACHE / "browser")
            record.write_text(
                json.dumps({"revision": revision, "packages": PACKAGES, "store": [str(path) for path in store]})
            )
        chromium, fontconfig, *fonts = store
        content = font_settings(fontconfig, fonts, npm.CACHE / "fonts")
        if not settings.exists() or settings.read_text() != content:  # another run may be reading it
            settings.write_text(content)
    return Browser(chromium / "bin/chromium", settings)


def whole(file: str) -> int:
    """Runs the tests of a file in web/whole/, and returns the exit code. tests/site/whole says where their swarm is.

    What the pages showed when a test failed is in .cache/website/whole/ afterwards."""
    pinned = ready()
    settings = {"CHROMIUM": str(pinned.chromium), "FONTCONFIG_FILE": str(pinned.fonts)}
    shown = (
        npm.CACHE / "whole" / file.partition(".")[0]
    )  # Playwright empties this folder first, so each file has its own
    return npm.run("whole", file, "--output", str(shown), settings=settings)


def nix_build(revision: str, link: Path) -> list[Path]:
    """The folders of all packages in the Nix store. The links keep Nix from cleaning them up."""
    if shutil.which("nix") is None:
        raise NoBrowser("The pictures need Nix, which isn't installed.")
    print("Getting the browser and the fonts from Nix", flush=True)
    features = ["--extra-experimental-features", "nix-command flakes"]
    packages = [f"github:NixOS/nixpkgs/{revision}#{package}" for package in PACKAGES]
    done = subprocess.run(
        ["nix", "build", *features, "--json", "--out-link", str(link), *packages], stdout=subprocess.PIPE, text=True
    )
    if done.returncode != 0:
        raise NoBrowser("Nix couldn't get the browser, see above")
    return [Path(next(iter(built["outputs"].values()))) for built in json.loads(done.stdout)]


def font_settings(fontconfig: Path, fonts: Sequence[Path], cache: Path) -> str:
    """Settings for fontconfig that name these fonts and none of the machine's."""
    lines = [
        '<?xml version="1.0"?>',
        '<!DOCTYPE fontconfig SYSTEM "urn:fontconfig:fonts.dtd">',
        "<fontconfig>",
        *(f"<dir>{font}</dir>" for font in fonts),
        f"<cachedir>{cache}</cachedir>",
        *(f"<include>{fontconfig}/share/fontconfig/conf.avail/{rule}.conf</include>" for rule in RULES),
        "</fontconfig>",
    ]
    return "\n".join(lines) + "\n"
