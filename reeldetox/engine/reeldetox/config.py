import tomllib
from pathlib import Path

DEFAULT_PATH = Path(__file__).resolve().parent.parent / "config.toml"
LEVELS = ("low", "medium", "high")


def load(path=None):
    with open(path or DEFAULT_PATH, "rb") as f:
        return tomllib.load(f)
