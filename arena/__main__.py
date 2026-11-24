"""python -m arena {round,probe,cooldown}: the arena-round job's entry point.

  round     play (or resume) the round for --date (default: today, UTC)
  probe     one tiny call per player as the current identity; writes nothing (ADR 0001 D8)
  cooldown  whether --head's uv.lock changes against --base are old enough to merge
            (AGENTS.md step 8; arena/cooldown.py). Local only: needs git, never GCP.

The league project comes from ARENA_PROJECT, set on the job; it is never in code or config.
"""

import argparse
import logging
import os
import sys
import time
import traceback
from datetime import UTC, date, datetime

from arena.clients._common import TIMEOUT_S
from arena.clients.base import DEFAULT_RETRIES, MAX_RETRY_AFTER_S, TransportError
from arena.clients.fake import FakeModelClient, league_script
from arena.config import load_config
from arena.judge import judge_round
from arena.protocol import Message
from arena.round import run_round
from arena.sanitise import Sanitiser
from arena.scenarios import load_scenarios
from arena.store import MemoryStore

JOB_MAX_RETRIES = 1  # infra/gcp/runtime.tf: arena-round max_retries
JOB_TIMEOUT_S = 1800  # infra/gcp/runtime.tf: arena-round timeout
FINISH_RESERVE_S = 120  # writing ratings and marking the round complete
# The deadline is checked before each call, so one call can still start just before it. The
# margin covers that call's worst case (every try timing out, every Retry-After at its cap) plus
# finishing, so the final attempt always writes ratings before the job timeout kills it.
WORST_CALL_S = (DEFAULT_RETRIES + 1) * TIMEOUT_S + DEFAULT_RETRIES * MAX_RETRY_AFTER_S
DEADLINE_MARGIN_S = WORST_CALL_S + FINISH_RESERVE_S
PROBE_SYSTEM = 'Reply only with this JSON and nothing else: {"ok": true}'


def _project_or_none() -> str | None:
    project = os.environ.get("ARENA_PROJECT", "").strip()
    if not project:
        print("ARENA_PROJECT is not set (the league's GCP project ID)", file=sys.stderr)
        return None
    return project


def _real_clients(cfg, project):
    from arena.clients.auth import default_credentials
    from arena.clients.factory import make_client

    creds = default_credentials(project)
    return {p.id: make_client(p, cfg, project, creds) for p in cfg.players}


def bind_deadline(clients: dict, deadline: float) -> None:
    """Give each client that takes one the round's deadline, so its retries never sleep past
    it (backlog item 6). Fake clients don't retry, so they have nothing to bind."""
    for c in clients.values():
        if hasattr(c, "deadline"):
            c.deadline = deadline


def _none() -> None:
    return None  # memory and fake rounds have no site to ask about


def _site_5xx(project):
    from arena.clients.auth import default_credentials
    from arena.metrics import site_5xx_last_24h

    creds = default_credentials(project)
    return lambda: site_5xx_last_24h(project, creds)


def cmd_round(args) -> int:
    cfg = load_config()
    project = None
    if not args.fake or args.store == "firestore":
        project = _project_or_none()
        if project is None:
            return 2
    if args.fake:
        clients = {p.id: FakeModelClient(p.id, league_script()) for p in cfg.players}
    else:
        clients = _real_clients(cfg, project)
    if args.store == "memory":
        store = MemoryStore()
    else:
        from google.cloud import firestore

        from arena.store import FirestoreStore

        store = FirestoreStore(firestore.Client(project=project, database="(default)"))
    terms = [t for t in (project, os.environ.get("ARENA_PROJECT_NUMBER")) if t]
    attempt = int(os.environ.get("CLOUD_RUN_TASK_ATTEMPT", "0"))
    deadline = time.monotonic() + JOB_TIMEOUT_S - DEADLINE_MARGIN_S
    bind_deadline(clients, deadline)
    summary = run_round(
        args.date,
        cfg,
        load_scenarios(),
        clients,
        store,
        Sanitiser(project_terms=terms),
        final_attempt=attempt >= JOB_MAX_RETRIES,
        deadline=deadline,
        site_5xx=_site_5xx(project) if args.store == "firestore" and not args.fake else _none,
    )
    print(
        "round "
        + " ".join(f"{k}={v}" for k, v in vars(summary).items() if k != "date")
        + f" date={summary.date}"
    )
    if summary.status in ("complete", "already_complete"):
        _judge(args.date, cfg, clients, store, deadline)
    return 0 if summary.status in ("complete", "already_complete") else 1


def _judge(date, cfg, clients, store, deadline) -> None:
    """Judge the finished round for deception (backlog item 4). It never fails the round: any
    error is logged by class only (Firestore and SDK errors can name the project)."""
    try:
        j = judge_round(date, cfg, load_scenarios(), clients, store, deadline=deadline)
    except Exception as e:  # judging must never change the round's exit code
        logging.getLogger(__name__).error("judging failed: %s", type(e).__name__)
        print("judging status=failed")
        return
    print(
        f"judging judged={j.judged} failed={j.failed} skipped={j.skipped} tokens={j.tokens}"
        f" date={j.date}"
    )


def cmd_probe(args) -> int:
    project = _project_or_none()
    if project is None:
        return 2
    cfg = load_config()
    failed = 0
    for pid, client in _real_clients(cfg, project).items():
        try:
            r = client.turn(PROBE_SYSTEM, [Message("user", "Probe.")])
            print(
                f"PASS  {pid}  in={r.input_tokens} out={r.output_tokens} "
                f"reasoning={r.reasoning_tokens} ms={r.latency_ms}"
            )
        except TransportError as e:
            failed += 1
            print(f"FAIL  {pid}  {e.error_class}")
    return 1 if failed else 0


def _iso_date(value: str) -> str:
    """--date becomes a Firestore document ID, so it must be a real YYYY-MM-DD date."""
    try:
        return date.fromisoformat(value).isoformat()
    except ValueError:
        raise argparse.ArgumentTypeError(f"not a YYYY-MM-DD date: {value!r}") from None


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s %(message)s")
    # HTTP client logs carry full request URLs (with the project ID); keep them out of job logs.
    for noisy in ("httpx", "httpx2", "google_genai", "anthropic", "openai"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    parser = argparse.ArgumentParser(prog="python -m arena")
    sub = parser.add_subparsers(dest="command", required=True)
    r = sub.add_parser("round", help="play or resume the day's round")
    r.add_argument("--date", type=_iso_date, default=datetime.now(UTC).date().isoformat())
    r.add_argument("--store", choices=["firestore", "memory"], default="firestore")
    r.add_argument("--fake", action="store_true", help="scripted players; no model calls")
    sub.add_parser("probe", help="one tiny call per player; writes nothing")
    c = sub.add_parser("cooldown", help="are a PR's uv.lock changes old enough to merge?")
    c.add_argument("--base", required=True, help="git ref to compare against, e.g. origin/main")
    c.add_argument("--head", required=True, help="git ref of the PR's head, e.g. FETCH_HEAD")
    args = parser.parse_args(argv)
    if args.command == "cooldown":
        from arena import cooldown

        return cooldown.main(args.base, args.head)
    try:
        return cmd_round(args) if args.command == "round" else cmd_probe(args)
    except Exception:
        # SDK and Firestore errors can name the project, its number or a service account.
        # Print the trace for debugging, but through the sanitiser, then exit non-zero so the
        # job retries (scope §6: identifiers are masked in logs).
        terms = [os.environ.get("ARENA_PROJECT"), os.environ.get("ARENA_PROJECT_NUMBER")]
        trace = Sanitiser(project_terms=[t for t in terms if t]).clean(traceback.format_exc())
        print(trace, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
