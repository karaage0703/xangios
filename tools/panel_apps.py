"""Build-time catalogue. A menu position never doubles as a program address."""

from dataclasses import dataclass

from tools import program_table


@dataclass(frozen=True)
class App:
    name: str
    title: str
    hint: str
    touch: str = "panel_input"
    view: str = "panel_view"
    version: int = 1
    requires: tuple[str, ...] = ("touch", "lcd")


# Stable ABI order. The ID is also the basename of the action in samples/apps/.
GAMES = (
    App("lights", "LIGHTS", "ALL OFF"),
    App("lines", "LINES", "3 IN A ROW"),
    App("rise", "RISE", "HIGH OR LOW"),
)

APPS = (
    *GAMES,
    App("calc", "CALC", "ADD OR SUB", "calc_input", "calc_view"),
)
ORDER = tuple(app.name for app in APPS)


def cards(order=ORDER, apps=APPS):
    """Yield geometry and stable dispatch number in display order."""
    if len(order) != len(apps) or set(order) != {app.name for app in apps}:
        raise ValueError("menu must contain each app exactly once")
    for i, name in enumerate(order):
        mode = ORDER.index(name) + 1
        yield 44 + 31 * i, 27 if i < 3 else 20, mode, APPS[mode - 1]


def routes(apps, slots):
    """Validate build-time metadata before resolving any program address."""
    if not 1 <= len(apps) <= 4 or len({a.name for a in apps}) != len(apps):
        raise ValueError("invalid number of apps or duplicate ID")
    pages = {
        s.removeprefix("samples/apps/") for s in slots if s.startswith("samples/apps/")
    }
    if len(set(slots)) != len(slots):
        raise ValueError("ambiguous slot")
    rows = [(None, "panel_input", "panel_view")]
    for app in apps:
        if app.version != 1 or not set(app.requires) <= {"lcd", "touch"}:
            raise ValueError("unsupported app format or I/O")
        if not app.name.isidentifier() or not app.title.strip():
            raise ValueError("invalid app ID or title")
        if app.name.endswith(("_input", "_view")):
            raise ValueError("reserved app ID")
        if (app.touch, app.view) not in (
            ("panel_input", "panel_view"),
            (app.name + "_input", app.name + "_view"),
        ):
            raise ValueError("invalid UI entry")
        rows.append((app.name, app.touch, app.view))
    if any(s not in pages for row in rows for s in row if s is not None):
        raise ValueError("missing app entry")
    return tuple(rows)


def check_page(page):
    """Only a complete, forward-only program may access the shared 24-cell frame."""
    return program_table.body(page)
