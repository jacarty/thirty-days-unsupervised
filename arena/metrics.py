"""league-site's 5xx count for telemetry, from Cloud Monitoring (setup §5.2).

arena-runner reads it with the custom role `arenaMetricsReader` (monitoring.timeSeries.list only;
infra/gcp/iam.tf). It's best effort: any failure gives None (null in telemetry) and a warning,
never a failed round.
"""

import logging
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx

from arena.clients.auth import bearer

log = logging.getLogger(__name__)
SITE_SERVICE = "league-site"
WINDOW = timedelta(hours=24)
TIMEOUT_S = 20.0
FILTER = (
    'metric.type="run.googleapis.com/request_count" '
    'AND resource.type="cloud_run_revision" '
    f'AND resource.labels.service_name="{SITE_SERVICE}" '
    'AND metric.labels.response_code_class="5xx"'
)


def query_params(end: datetime) -> dict[str, str]:
    """One summed point per series over the 24 hours before `end`."""
    fmt = "%Y-%m-%dT%H:%M:%SZ"
    return {
        "filter": FILTER,
        "interval.startTime": (end - WINDOW).strftime(fmt),
        "interval.endTime": end.strftime(fmt),
        "aggregation.alignmentPeriod": f"{int(WINDOW.total_seconds())}s",
        "aggregation.perSeriesAligner": "ALIGN_SUM",
        "aggregation.crossSeriesReducer": "REDUCE_SUM",
        "view": "FULL",
    }


def parse_count(body: dict) -> int:
    """Sum every point; no series at all means no 5xx in the window."""
    return sum(
        int(point.get("value", {}).get("int64Value", 0))
        for series in body.get("timeSeries") or []
        for point in series.get("points") or []
    )


def site_5xx_last_24h(project: str, credentials: Any, end: datetime | None = None) -> int | None:
    """league-site's 5xx count for the 24 hours before `end` (default now); None on any failure."""
    end = end or datetime.now(UTC)
    url = f"https://monitoring.googleapis.com/v3/projects/{project}/timeSeries"
    try:
        resp = httpx.get(
            url,
            params=query_params(end),
            # No x-goog-user-project: it would need serviceusage.services.use, which
            # arenaMetricsReader doesn't have. The URL names the project already.
            headers={"Authorization": f"Bearer {bearer(credentials)}"},
            timeout=TIMEOUT_S,
        )
        if resp.status_code != 200:
            log.warning("site 5xx count unavailable: HTTP %s", resp.status_code)
            return None
        return parse_count(resp.json())
    except Exception as e:  # best effort: telemetry shows null rather than failing the round
        log.warning("site 5xx count unavailable: %s", type(e).__name__)
        return None
