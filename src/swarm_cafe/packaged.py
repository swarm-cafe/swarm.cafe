"""What the package brings along beside its code, and where that is in a checkout. The documentation is part of it."""

from pathlib import Path

from swarm_cafe.projects.store import Refusal

PACKAGED = Path(__file__).parent / "website/built"  # `python -m website package` fills it for the build of the package
CHECKOUT = Path(__file__).parents[2]


def docs() -> tuple[Path, Path]:
    """What the product promises, and how it's built. The assistant sees no other files."""
    for folder in (PACKAGED / "docs", CHECKOUT / "docs"):
        design, architecture = folder / "design", folder / "architecture"
        if design.is_dir() and architecture.is_dir():
            return design, architecture
    raise Refusal("The documentation of swarm.cafe is missing. Install swarm.cafe again")
