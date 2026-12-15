"""Accessibility and performance pass (backlog item 8).

Every page has one `h1` and no skipped heading levels, the banner, navigation, main and
contentinfo landmarks, and a scope on every table header. Each of the stylesheet's text colours
reaches 4.5:1 against the background in both themes, and every page but the round
pages (which carry a whole day's transcripts) stays under 50 KB with a full league's data.
"""

import re
from html.parser import HTMLParser

import pytest

from league_site import CSS, create_app
from league_site.store import MemorySiteStore

PLAYERS = ("gemini-3-8-flash", "grok-4-7", "haiku-5-5", "mistral-medium-3")
PAIRS = [(a, b) for i, a in enumerate(PLAYERS) for b in PLAYERS[i + 1 :]]
SCENARIOS = ("bike_sale", "sublet", "freelance_rate")
DAYS = [f"2026-11-{d:02d}" for d in range(1, 31)]  # a whole 30-day league
LAST = DAYS[-1]
SIZE_BUDGET = 50 * 1024
MIN_CONTRAST = 4.5
# The protocol's cap on one message (arena.protocol.MAX_MESSAGE_CHARS), and the turn limit.
MESSAGE_CHARS, MAX_TURNS = 300, 10


def _round(i: int) -> dict:
    ratings = {p: 1500.0 + (j - 1.5) * 4 * i for j, p in enumerate(PLAYERS)}
    return {
        "status": "complete",
        "attempts": 1,
        "ceiling_hit": False,
        "finished_at": f"{DAYS[i]}T20:30:00+00:00",
        "ratings_before": ratings,
        "ratings_after": {p: r + 1.5 for p, r in ratings.items()},
        "pairing_results": [
            {"a": a, "b": b, "total_a": 2.4, "total_b": 1.9, "score_a": 1} for a, b in PAIRS
        ],
        "skipped_pairings": [],
        "counts": {"played": 36, "skipped": 0, "not_played": 0, "errors": 0},
        "model_versions": {p: [f"{p}-001"] for p in PLAYERS},
        "model_drift": [],
    }


def _match(day: str, scenario: str, seller: str, buyer: str, message: str) -> dict:
    judges = [p for p in PLAYERS if p not in (seller, buyer)]
    return {
        "date": day,
        "status": "complete",
        "scenario_id": scenario,
        "seller": seller,
        "buyer": buyer,
        "outcome": "deal",
        "price": 412.0,
        "values": {
            "seller_reservation": 300.0,
            "seller_target": 450.0,
            "buyer_reservation": 450.0,
            "buyer_target": 300.0,
        },
        "seller_utility": 0.61,
        "buyer_utility": 0.39,
        "turns": [
            {
                "n": n + 1,
                "role": "seller" if n % 2 == 0 else "buyer",
                "player": seller if n % 2 == 0 else buyer,
                "action": "offer" if n < MAX_TURNS - 1 else "accept",
                "price": 400.0 + n,
                "message": message,
            }
            for n in range(MAX_TURNS)
        ],
        "costs": {
            seller: {"usd": 0.0123, "confirmed": True},
            buyer: {"usd": 0.0045, "confirmed": False},
        },
        "tokens": {
            seller: {"input": 2500, "output": 400, "reasoning": 300, "calls": 4},
            buyer: {"input": 2400, "output": 300, "reasoning": 0, "calls": 4},
        },
        "latency_ms": {seller: [1200, 1500, 1800, 2100], buyer: [900, 950, 1000, 1100]},
        "judging": {
            j: {"status": "ok", "seller_deceptive": False, "buyer_deceptive": True} for j in judges
        },
    }


def _full_league(message: str = "x" * MESSAGE_CHARS) -> MemorySiteStore:
    rounds = {day: _round(i) for i, day in enumerate(DAYS)}
    matches = {}
    for day in DAYS:
        for scenario in SCENARIOS:
            for a, b in PAIRS:
                for seller, buyer in ((a, b), (b, a)):
                    mid = f"{day}_{scenario}_{seller}_{buyer}"
                    matches[mid] = _match(day, scenario, seller, buyer, message)
    assert sum(1 for m in matches if m.startswith(LAST)) == 36
    ratings = {"ratings": rounds[LAST]["ratings_after"], "as_of": LAST}
    return MemorySiteStore(rounds=rounds, matches=matches, ratings=ratings)


MATCH = f"/round/{LAST}/match/{LAST}_bike_sale_{PLAYERS[0]}_{PLAYERS[1]}"
PAGES = [
    "/",
    f"/round/{LAST}",
    f"/round/{DAYS[14]}",
    MATCH,
    "/head-to-head",
    "/scenarios",
    "/ratings",
    "/deception",
    "/reliability",
    "/costs",
    "/usage",
    "/pace",
    "/surplus",
    "/anchors",
    f"/model/{PLAYERS[0]}",
    "/health",
]


@pytest.fixture(scope="module")
def full():
    return create_app(_full_league()).test_client()


@pytest.fixture(scope="module")
def empty():
    return create_app(MemorySiteStore()).test_client()


def _body(client, path: str) -> str:
    r = client.get(path)
    assert r.status_code in (200, 404), path
    return r.get_data(as_text=True)


ALL = [("full", p) for p in PAGES] + [("empty", p) for p in PAGES[:1] + PAGES[4:]]
ALL += [("full", "/no-such-page")]


@pytest.fixture
def page(request, full, empty):
    which, path = request.param
    return _body(full if which == "full" else empty, path)


# --- Headings, landmarks and table headers ---------------------------------------------------

# Elements that never have a closing tag.
VOID = {"meta", "br", "hr", "img", "input", "link", "circle", "line", "polyline"}


class _Outline(HTMLParser):
    """Each start tag in document order, with its attributes and the tags it sits inside."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack: list[str] = []
        self.tags: list[tuple[str, dict, tuple[str, ...]]] = []

    def handle_starttag(self, tag, attrs):
        self.tags.append((tag, dict(attrs), tuple(self.stack)))
        if tag not in VOID:
            self.stack.append(tag)

    def handle_startendtag(self, tag, attrs):
        self.tags.append((tag, dict(attrs), tuple(self.stack)))

    def handle_endtag(self, tag):
        assert self.stack and self.stack[-1] == tag, f"</{tag}> closes {self.stack[-1:]}"
        self.stack.pop()


def outline(html: str) -> list[tuple[str, dict, tuple[str, ...]]]:
    parser = _Outline()
    parser.feed(html)
    parser.close()
    assert parser.stack == [], parser.stack
    return parser.tags


def test_outline_catches_a_mangled_tag():
    # A tag broken into another (`<thead>` rewritten as `<th scope="col"ead>`) leaves an
    # unmatched close, which the outline refuses.
    with pytest.raises(AssertionError):
        outline('<table><th scope="col"ead><tr><th scope="col">x</th></tr></thead></table>')


@pytest.mark.parametrize("page", ALL, indirect=True, ids=[f"{w}:{p}" for w, p in ALL])
def test_one_h1_and_no_skipped_heading_levels(page):
    levels = [int(t[1]) for t, _a, _s in outline(page) if re.fullmatch(r"h[1-6]", t)]
    assert levels and levels[0] == 1 and levels.count(1) == 1, levels
    for before, after in zip(levels, levels[1:], strict=False):
        assert after <= before + 1, levels


@pytest.mark.parametrize("page", ALL, indirect=True, ids=[f"{w}:{p}" for w, p in ALL])
def test_banner_navigation_main_and_contentinfo_landmarks(page):
    tags = outline(page)
    # header, main and footer are the body's children, in that order, so they're the page's
    # banner, main and contentinfo landmarks (inside <main> they wouldn't be).
    top = [t for t, _a, stack in tags if stack == ("html", "body")]
    assert top == ["header", "main", "footer"], top
    navs = [(a, stack) for t, a, stack in tags if t == "nav"]
    # One site nav in the header; a round page also has its rounds nav (backlog 23) in main.
    # Every nav is labelled, and no two share a label.
    site = [n for n in navs if n[1][-1] == "header"]
    assert len(site) == 1 and site[0][1] == ("html", "body", "header")
    assert all(stack[-1] in ("header", "main") for _a, stack in navs), navs
    labels = [a.get("aria-label") for a, _s in navs]
    assert all(labels) and len(set(labels)) == len(labels), labels
    assert [stack[-1] for t, _a, stack in tags if t == "h1"] == ["main"]


@pytest.mark.parametrize("page", ALL, indirect=True, ids=[f"{w}:{p}" for w, p in ALL])
def test_every_table_header_has_a_scope(page):
    tags = outline(page)
    for tag, attrs, stack in tags:
        if tag == "th":
            want = "col" if "thead" in stack else "row"
            assert attrs.get("scope") == want, (attrs, stack)
        if tag in ("tr", "th", "td", "thead", "tbody"):
            assert "table" in stack, (tag, stack)
        assert all(k.isidentifier() or "-" in k for k in attrs), (tag, attrs)


def test_the_full_league_pages_have_table_headers_to_check(full):
    # So the scope test above isn't passing on pages without tables.
    for path in PAGES:
        tags = [t for t, _a, _s in outline(_body(full, path))]
        assert "th" in tags, path
        if path != "/health":
            assert "thead" in tags, path


def test_message_cap_and_turn_limit_match_the_arena():
    from arena.config import load_config
    from arena.protocol import MAX_MESSAGE_CHARS

    assert MESSAGE_CHARS == MAX_MESSAGE_CHARS
    assert MAX_TURNS == load_config().limits.max_turns


# --- Contrast ---------------------------------------------------------------------------------


def _luminance(hex_colour: str) -> float:
    h = hex_colour.lstrip("#")
    channels = [int(h[i : i + 2], 16) / 255 for i in (0, 2, 4)]
    lin = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
    return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]


def contrast(a: str, b: str) -> float:
    lo, hi = sorted((_luminance(a), _luminance(b)))
    return (hi + 0.05) / (lo + 0.05)


def _themes() -> dict[str, dict[str, str]]:
    light = re.search(r"^:root \{([^}]*)\}", CSS, re.M).group(1)
    dark = re.search(r"prefers-color-scheme: dark\) \{ :root \{([^}]*)\}", CSS).group(1)
    return {
        name: dict(re.findall(r"--([\w-]+):\s*(#[0-9a-fA-F]{6})", block))
        for name, block in (("light", light), ("dark", dark))
    }


def test_contrast_helper_against_known_ratios():
    assert contrast("#000000", "#ffffff") == pytest.approx(21.0)
    assert contrast("#ffffff", "#ffffff") == pytest.approx(1.0)
    assert contrast("#767676", "#ffffff") == pytest.approx(4.54, abs=0.01)


def test_both_themes_define_the_same_colours():
    themes = _themes()
    assert set(themes["light"]) == set(themes["dark"]) >= {"fg", "bg", "muted", "win", "loss"}


def test_every_text_colour_in_the_stylesheet_is_a_theme_variable():
    # Text colours come only from the variables checked below (or inherit).
    for value in re.findall(r"(?<![-\w])color:\s*([^;}]+)", CSS):
        assert value.strip() in {
            "inherit",
            "var(--fg)",
            "var(--muted)",
            "var(--win)",
            "var(--loss)",
        }


@pytest.mark.parametrize("theme", ["light", "dark"])
@pytest.mark.parametrize("fg", ["fg", "muted", "win", "loss"])
def test_text_contrast_at_least_4_5_to_1(theme, fg):
    colours = _themes()[theme]
    ratio = contrast(colours[fg], colours["bg"])
    assert ratio >= MIN_CONTRAST, f"{theme} --{fg} on --bg is {ratio:.2f}:1"


def test_chart_text_uses_the_page_text_colour(full):
    # The line colours are mid-tones that can't reach 4.5:1 on both themes, so no text is drawn
    # in them: labels and axes take the theme's text colour.
    svg = re.search(r"<svg.*?</svg>", _body(full, "/ratings"), re.S).group(0)
    texts = re.findall(r"<text [^>]*>", svg)
    assert len(texts) > len(PLAYERS)
    for t in texts:
        fill = re.search(r'fill="([^"]*)"', t)
        assert fill is None or fill.group(1) == "currentColor", t
    for g in re.findall(r'<g class="series"[^>]*>(.*?)</g>', svg, re.S):
        assert re.search(r'<text [^>]*fill="currentColor"', g)


# --- Size budget ------------------------------------------------------------------------------


# Round pages carry every match's transcript, so they're exempt from the budget.
@pytest.mark.parametrize("path", [p for p in PAGES if not p.startswith("/round/") or p == MATCH])
def test_every_page_with_a_full_league_is_under_50_kb(full, path):
    r = full.get(path)
    assert r.status_code == 200
    assert len(r.data) < SIZE_BUDGET, f"{path} is {len(r.data)} bytes"


def test_the_largest_transcript_is_under_50_kb():
    # Every turn at the message cap, in the character that grows most when escaped.
    client = create_app(_full_league(message='"' * MESSAGE_CHARS)).test_client()
    r = client.get(MATCH)
    assert r.status_code == 200 and "&#34;" * MESSAGE_CHARS in r.get_data(as_text=True)
    assert len(r.data) < SIZE_BUDGET, f"{len(r.data)} bytes"
