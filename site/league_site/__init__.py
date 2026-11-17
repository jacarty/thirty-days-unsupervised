"""league-site: the league's read-only, server-rendered site (setup §5.1).

Five GET routes and nothing else: `/`, `/round/<date>`, `/round/<date>/match/<id>` (a match's
sanitised transcript), `/head-to-head` (each pairing's record across all days) and `/health`.
There are no forms, no query parameters that do anything, no client-side JavaScript and no
static route: the one stylesheet is inlined and allowed by its hash in the
Content-Security-Policy. Every response carries the security headers below, including error
pages.

Run under gunicorn (see the Dockerfile's `site` target): `gunicorn league_site.wsgi:app`.
"""

import base64
import hashlib
import logging
import re
from datetime import UTC, datetime
from datetime import date as Date
from importlib import resources

from flask import Flask, abort, render_template, request
from werkzeug.exceptions import HTTPException

from league_site.store import SiteStore

log = logging.getLogger(__name__)
ALLOWED_METHODS = frozenset({"GET", "HEAD"})
RECENT_ROUNDS = 14
# Every round, for the head-to-head page: a 30-day league has about 30, so this is ample.
ALL_ROUNDS = 1000
# arena.elo.START: a player with no rating yet starts here (the site image has no arena package;
# a test keeps the two equal).
ELO_START = 1500.0
# A match ID as arena.round.match_id writes it: "<date>_<scenario>_<seller>_<buyer>". Anything
# else is a 404 before the store is asked, so no odd ID (".", "__x__") reaches Firestore.
MATCH_ID = re.compile(r"[A-Za-z0-9._-]{1,200}")

CSS = resources.files(__package__).joinpath("style.css").read_text()
CSS_HASH = base64.b64encode(hashlib.sha256(CSS.encode()).digest()).decode()
CSP = "; ".join(
    [
        "default-src 'none'",
        f"style-src 'sha256-{CSS_HASH}'",
        "img-src 'none'",
        "base-uri 'none'",
        "form-action 'none'",
        "frame-ancestors 'none'",
    ]
)
SECURITY_HEADERS = {
    "Content-Security-Policy": CSP,
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "X-Frame-Options": "DENY",
    "Cross-Origin-Opener-Policy": "same-origin",
    "Cross-Origin-Resource-Policy": "same-origin",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
    "Strict-Transport-Security": "max-age=31536000",
    "Cache-Control": "private, max-age=300",
}


def parse_date(value: str) -> str | None:
    """A real YYYY-MM-DD date in canonical form, or None."""
    if len(value) != 10:
        return None
    try:
        return Date.fromisoformat(value).isoformat()
    except ValueError:
        return None


def finished_utc(value) -> str | None:
    """A round's `finished_at` as "YYYY-MM-DD HH:MM UTC", or None if it isn't a valid timestamp.

    A timestamp without an offset is taken as UTC, as arena.store.now_iso writes UTC.
    """
    if not isinstance(value, str):
        return None
    try:
        when = datetime.fromisoformat(value)
    except ValueError:
        return None
    if when.tzinfo is None:
        when = when.replace(tzinfo=UTC)
    return when.astimezone(UTC).strftime("%Y-%m-%d %H:%M UTC")


def last_finished(rounds: list[tuple[str, dict]]) -> tuple[str, str] | None:
    """(date, finished time) of the newest round in `rounds` (newest first) that has finished."""
    for date, rnd in rounds:
        when = finished_utc((rnd or {}).get("finished_at"))
        if when is not None:
            return date, when
    return None


def offer_text(value) -> str | None:
    """A turn's price for display: whole numbers without decimals, others to two places."""
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    if float(value).is_integer():
        return f"{value:,.0f}"
    return f"{value:,.2f}"


def _number(value) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool)


def head_to_head(rounds: list[tuple[str, dict]], players=()) -> list[dict]:
    """Each pairing's record across `rounds`, from their stored `pairing_results`.

    One row per unordered pairing, `a` < `b` by id: days with a result, `a`'s wins, draws and
    `b`'s wins, and the mean of each side's daily utility (summed over that day's matches, as
    arena.scoring.pairing_results stores it), or None with no days yet. Every pairing of
    `players` gets a row even before it has a result. Entries that aren't well-formed results
    are skipped, so one odd document can't break the page.
    """
    names = {p for p in players if isinstance(p, str)}
    rows: dict[tuple[str, str], dict] = {}

    def row(a: str, b: str) -> dict:
        return rows.setdefault(
            (a, b),
            {
                "a": a,
                "b": b,
                "days": 0,
                "a_wins": 0,
                "draws": 0,
                "b_wins": 0,
                "sum_a": 0.0,
                "sum_b": 0.0,
            },
        )

    for _date, rnd in rounds:
        results = (rnd or {}).get("pairing_results")
        if not isinstance(results, list):
            continue
        for r in results:
            if not isinstance(r, dict):
                continue
            a, b, ta, tb, score = (r.get(k) for k in ("a", "b", "total_a", "total_b", "score_a"))
            if not (isinstance(a, str) and isinstance(b, str) and a != b):
                continue
            if not (_number(ta) and _number(tb) and _number(score) and score in (0, 0.5, 1)):
                continue
            if a > b:
                a, b, ta, tb, score = b, a, tb, ta, 1 - score
            names.update((a, b))
            entry = row(a, b)
            entry["days"] += 1
            entry["sum_a"] += ta
            entry["sum_b"] += tb
            if score == 1:
                entry["a_wins"] += 1
            elif score == 0:
                entry["b_wins"] += 1
            else:
                entry["draws"] += 1
    ordered = sorted(names)
    for i, a in enumerate(ordered):
        for b in ordered[i + 1 :]:
            row(a, b)
    out = []
    for key in sorted(rows):
        entry = rows[key]
        days = entry.pop("days")
        sum_a, sum_b = entry.pop("sum_a"), entry.pop("sum_b")
        entry["days"] = days
        entry["mean_a"] = sum_a / days if days else None
        entry["mean_b"] = sum_b / days if days else None
        out.append(entry)
    return out


def create_app(store: SiteStore) -> Flask:
    """Build the site over `store`. GET and HEAD only; every response gets the security headers."""
    # static_folder=None: no /static route. Werkzeug answers OPTIONS itself unless told not to.
    app = Flask(__name__, static_folder=None)
    app.jinja_env.autoescape = True

    @app.before_request
    def only_get():
        if request.method not in ALLOWED_METHODS:
            abort(405)

    @app.after_request
    def headers(resp):
        resp.headers.update(SECURITY_HEADERS)
        if resp.status_code >= 400:
            resp.headers["Cache-Control"] = "no-store"
        return resp

    @app.errorhandler(HTTPException)
    def http_error(e):
        resp = app.make_response((render_template("error.html", code=e.code, css=CSS), e.code))
        if e.code == 405:
            resp.headers["Allow"] = "GET, HEAD"
        return resp

    @app.errorhandler(Exception)
    def server_error(e):
        # Log the class only: Firestore errors can name the project. No trace reaches the page.
        log.error("unhandled %s", type(e).__name__)
        return render_template("error.html", code=500, css=CSS), 500

    def page(name: str, **ctx):
        # Error pages don't use this, so a failing store can't also break the error page.
        footer_last = last_finished(store.recent_rounds(RECENT_ROUNDS))
        return render_template(name, css=CSS, footer_last=footer_last, **ctx)

    @app.get("/", provide_automatic_options=False)
    def index():
        ratings = store.ratings() or {}
        table = sorted((ratings.get("ratings") or {}).items(), key=lambda kv: (-kv[1], kv[0]))
        recent = store.recent_rounds(RECENT_ROUNDS)
        latest = recent[0] if recent else None
        return page(
            "index.html", table=table, as_of=ratings.get("as_of"), latest=latest, recent=recent
        )

    @app.get("/round/<day>", provide_automatic_options=False)
    def round_page(day: str):
        date = parse_date(day)
        if date is None or date != day:
            abort(404)
        rnd = store.round(date)
        if rnd is None:
            abort(404)
        before, after = rnd.get("ratings_before") or {}, rnd.get("ratings_after") or {}
        # A player missing from `ratings_before` (every player on the first league day) started
        # at ELO_START, as arena.elo.apply_day assumes.
        changes = sorted(
            (
                (p, before.get(p, ELO_START), r, r - before.get(p, ELO_START))
                for p, r in after.items()
            ),
            key=lambda row: (-row[2], row[0]),
        )
        return page("round.html", date=date, rnd=rnd, matches=store.matches(date), changes=changes)

    @app.get("/round/<day>/match/<mid>", provide_automatic_options=False)
    def match_page(day: str, mid: str):
        date = parse_date(day)
        if date is None or date != day:
            abort(404)
        if not MATCH_ID.fullmatch(mid) or not mid.startswith(f"{date}_"):
            abort(404)
        m = store.match(mid)
        if m is None or m.get("date") != date:
            abort(404)
        turns = [t for t in (m.get("turns") or []) if isinstance(t, dict)]
        return page(
            "match.html",
            date=date,
            mid=mid,
            m=m,
            turns=turns,
            offer_text=offer_text,
            outcome=_outcome(m),
        )

    @app.get("/head-to-head", provide_automatic_options=False)
    def head_to_head_page():
        players = ((store.ratings() or {}).get("ratings") or {}).keys()
        rows = head_to_head(store.recent_rounds(ALL_ROUNDS), players)
        return page("head_to_head.html", rows=rows)

    @app.get("/health", provide_automatic_options=False)
    def health():
        recent = store.recent_rounds(1)
        return page("health.html", last=recent[0] if recent else None)

    return app


def _outcome(m: dict) -> str:
    """A match's outcome as the round page words it."""
    status = m.get("status")
    if status == "complete":
        return str(m.get("outcome") or "complete").replace("_", " ")
    if status == "not_played":
        return "not played"
    cls = m.get("error_class")
    return f"error ({str(cls).replace('_', ' ')})" if cls else "error"
