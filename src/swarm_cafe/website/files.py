"""Where the built website is: in the package, or in a checkout."""

from pathlib import Path

from swarm_cafe import packaged
from swarm_cafe.projects.store import Refusal


def files() -> Path:
    """The folder with the built website."""
    for folder in (packaged.PACKAGED / "site", packaged.CHECKOUT / ".cache/website/site"):
        if (folder / "index.html").is_file():
            return folder
    raise Refusal("The website isn't built. Run `just build` first")
