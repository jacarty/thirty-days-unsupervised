"""Render the league site from archive/data/ into static HTML under archive/site/.

    uv run python -m archive.render [--day YYYY-MM-DD]

It runs the site's own Flask app over the exported data (no GCP) and writes the overview pages
(the league table, ratings, head to head and the rest of the nav, and each model's page) plus
one day in full: its round page and every match on it. `--day` picks the day; the default is the
last round. Every other round and match stays in `data/` only, and links to them become plain
text, so no link in the copy is broken.

Each page is written as `<path>/index.html`, with relative links that spell out `index.html`, so
the copy works opened from disk and served from a subpath such as GitHub Pages. Each page gets a
one-line note that it's an archived copy and where the rest of the data is.
"""

import argparse
import json
import posixpath
import re
import shutil
import sys
from collections import deque
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "site"))

from league_site import create_app  # noqa: E402
from league_site.store import MemorySiteStore, _match_order  # noqa: E402

DATA_DIR = Path(__file__).parent / "data"
OUT_DIR = Path(__file__).parent / "site"
NOTE = (
    "Archived copy of the league site, rendered from its final data after the 30-day run. "
    "The live site no longer runs. Only {day} is shown in full; every round and match is in "
    "the archive's data folder."
)
_HREF = re.compile(r'href="(/[^"#?]*)"')
_ANCHOR = re.compile(r'<a href="(/[^"#?]*)"[^>]*>(.*?)</a>', re.DOTALL)
_ROUND = re.compile(r"^/round/([^/]+)(/|$)")


class ArchiveStore(MemorySiteStore):
    """MemorySiteStore, but listing a day's matches in Firestore's order, as the live site did."""

    def matches(self, date):
        return sorted(super().matches(date), key=_match_order)


def load_store(data_dir: Path) -> ArchiveStore:
    def read(name: str) -> dict:
        path = data_dir / f"{name}.json"
        return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}

    return ArchiveStore(
        rounds=read("rounds"),
        matches=read("matches"),
        ratings=read("ratings").get("current"),
    )


def file_for(url: str) -> str:
    """`/` -> `index.html`; `/round/2026-11-15` -> `round/2026-11-15/index.html`."""
    path = url.strip("/")
    return f"{path}/index.html" if path else "index.html"


def relativise(html: str, url: str) -> str:
    """Rewrite every internal `href="/..."` as a path relative to the page at `url`."""
    here = posixpath.dirname(file_for(url)) or "."

    def repl(m: re.Match[str]) -> str:
        return f'href="{posixpath.relpath(file_for(m.group(1)), here)}"'

    return _HREF.sub(repl, html)


def add_note(html: str, day: str) -> str:
    return html.replace("<main>", f"<main>\n<p><em>{NOTE.format(day=day)}</em></p>", 1)


def unlink_missing(html: str, rendered: set[str]) -> str:
    """Replace each internal link to a page that wasn't rendered with its text."""

    def repl(m: re.Match[str]) -> str:
        return m.group(0) if m.group(1) in rendered else m.group(2)

    return _ANCHOR.sub(repl, html)


def wanted(url: str, day: str) -> bool:
    """Every page except rounds and matches of other days."""
    m = _ROUND.match(url)
    return m is None or m.group(1) == day


def crawl(client, start: list[str], day: str) -> tuple[dict[str, str], dict[str, int]]:
    """Wanted pages reachable from `start`: ({url: html} for 200s, {url: status} for the rest)."""
    pages: dict[str, str] = {}
    failed: dict[str, int] = {}
    queue, seen = deque(start), set(start)
    while queue:
        url = queue.popleft()
        if not wanted(url, day):
            continue
        resp = client.get(url)
        if resp.status_code != 200:
            failed[url] = resp.status_code
            continue
        html = resp.get_data(as_text=True)
        pages[url] = html
        for link in _HREF.findall(html):
            if link not in seen:
                seen.add(link)
                queue.append(link)
    return pages, failed


def last_day(store: ArchiveStore) -> str:
    rounds = store.recent_rounds(1)
    if not rounds:
        raise SystemExit("no rounds in the data")
    return rounds[0][0]


def render(data_dir: Path, out_dir: Path, day: str | None = None) -> tuple[int, dict[str, int]]:
    store = load_store(data_dir)
    day = day or last_day(store)
    if store.round(day) is None:
        raise SystemExit(f"no round for {day} in the data")
    client = create_app(store).test_client()
    pages, failed = crawl(client, ["/", f"/round/{day}"], day)
    if out_dir.exists():
        shutil.rmtree(out_dir)
    rendered = set(pages)
    for url, html in pages.items():
        target = out_dir / file_for(url)
        target.parent.mkdir(parents=True, exist_ok=True)
        html = relativise(unlink_missing(html, rendered), url)
        target.write_text(add_note(html, day), encoding="utf-8")
    (out_dir / ".nojekyll").write_text("", encoding="utf-8")  # serve as-is on GitHub Pages
    return len(pages), failed


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--data", type=Path, default=DATA_DIR)
    ap.add_argument("--out", type=Path, default=OUT_DIR)
    ap.add_argument("--day", help="the day to render in full (default: the last round)")
    args = ap.parse_args(argv)
    count, failed = render(args.data, args.out, args.day)
    print(f"{count} pages written to {args.out}")
    for url, code in sorted(failed.items()):
        print(f"  linked but not rendered: {url} ({code})")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
