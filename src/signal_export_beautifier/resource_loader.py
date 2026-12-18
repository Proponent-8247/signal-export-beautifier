"""Load packaged static viewer resources when requested, never at import time."""
from importlib.resources import files

_RESOURCE_NAMES = frozenset(("root.html", "single.html", "style.css", "app.js"))
_VIEWER_PARTS = (
    "01-bootstrap.js",
    "02-pins.js",
    "03-media-library.js",
    "04-profiles.js",
    "05-folders-search.js",
    "06-settings.js",
    "07-navigation.js",
    "08-timeline.js",
    "09-message-actions.js",
    "10-events.js",
    "11-attachments.js",
)


def read_resource(name: str) -> str:
    if name not in _RESOURCE_NAMES:
        raise ValueError("Unknown viewer resource")
    root = files("signal_export_beautifier").joinpath("resources")
    if name == "app.js":
        # The classic script's original IIFE spans these ordered source files.
        # Concatenation is deterministic and needs neither Node nor a network.
        return "".join(root.joinpath("viewer", part).read_text(encoding="utf-8")
                       for part in _VIEWER_PARTS)
    return root.joinpath(name).read_text(encoding="utf-8")
