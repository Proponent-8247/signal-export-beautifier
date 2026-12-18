"""Load packaged static viewer resources when requested, never at import time."""
from importlib.resources import files

_RESOURCE_NAMES = frozenset(("root.html", "single.html", "style.css", "app.js"))


def read_resource(name: str) -> str:
    if name not in _RESOURCE_NAMES:
        raise ValueError("Unknown viewer resource")
    return files("signal_export_beautifier").joinpath("resources", name).read_text(encoding="utf-8")
