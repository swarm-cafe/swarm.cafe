"""`python -m website build|package|packed <wheel>|types|lint|tests|pictures check|pictures update|whole <file>`."""

import argparse
import os
import sys
from collections.abc import Sequence
from pathlib import Path

from website import browser, npm, pictures


def main(arguments: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m website")
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("build", "package", "types", "lint", "tests"):
        commands.add_parser(name)
    commands.add_parser("packed").add_argument("wheel", type=Path)
    drawing = commands.add_parser("pictures")
    drawing.add_argument("what", choices=["check", "update"])
    drawing.add_argument(
        "--workers", type=int, default=8, help="stories drawn side by side; no more than there are cores"
    )
    whole = commands.add_parser("whole", help="a file of web/whole/, on a swarm that tests/site/whole has started")
    whole.add_argument("file")
    options = parser.parse_args(arguments)
    try:
        if options.command == "build":
            print(f"The website is in {npm.site()}")
            print(f"The review page is in {npm.page()}")
            print(f"The Storybook is in {npm.storybook()}")
            return 0
        if options.command == "package":
            print(f"The website and the documents for the package are in {npm.package()}")
            return 0
        if options.command == "packed":
            npm.packed(options.wheel)
            print(f"The website is in {options.wheel}")
            return 0
        if options.command == "pictures":
            return _pictures(options.what, min(options.workers, os.process_cpu_count() or 1))
        if options.command == "whole":
            return browser.whole(options.file)
        return npm.run(options.command)
    except (npm.NpmFailed, browser.NoBrowser, pictures.PicturesFailed) as failed:
        print(failed, file=sys.stderr)
        return 1


def _pictures(what: str, workers: int) -> int:
    storybook = npm.storybook()
    if what == "update":
        result = pictures.update(storybook, pictures.PICTURES, workers=workers)
        print(f"{len(result.different)} changed, {len(result.missing)} new, {len(result.left_over)} deleted")
        return 0
    result = pictures.check(storybook, pictures.PICTURES, workers=workers)
    if result == pictures.Result([], [], []):
        print("Every story looks like its picture")
        return 0
    print(pictures.message(result))
    return 1


if __name__ == "__main__":
    sys.exit(main())
