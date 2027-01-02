"""Sample shell menu. A menu position never doubles as a program address."""

from dataclasses import dataclass


@dataclass(frozen=True)
class App:
    name: str
    title: str
    hint: str


# Stable ABI order. The ID is also the basename of the action in samples/apps/.
APPS = (
    App("lights", "LIGHTS", "ALL OFF"),
    App("lines", "LINES", "3 IN A ROW"),
    App("rise", "RISE", "HIGH OR LOW"),
    App("calc", "CALC", "ADD OR SUB"),
)
ORDER = tuple(app.name for app in APPS)


def cards(order=ORDER):
    """Yield geometry and stable dispatch number in display order."""
    if len(order) != len(ORDER) or set(order) != set(ORDER):
        raise ValueError("menu must contain each app exactly once")
    for i, name in enumerate(order):
        mode = ORDER.index(name) + 1
        yield 44 + 31 * i, 27 if i < 3 else 20, mode, APPS[mode - 1]
