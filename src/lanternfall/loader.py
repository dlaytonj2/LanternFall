"""Load and validate the world from YAML."""

from __future__ import annotations

from importlib import resources
from pathlib import Path

import yaml

from .models import World


def load_world(path: str | Path | None = None) -> World:
    """Load a world file; defaults to the bundled chapter one."""
    if path is None:
        text = resources.files("lanternfall.content").joinpath("world.yaml").read_text("utf-8")
    else:
        text = Path(path).read_text("utf-8")
    return World.model_validate(yaml.safe_load(text))
