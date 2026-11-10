from datetime import UTC, datetime

import httpx

from arena import metrics

END = datetime(2026, 11, 10, 2, 5, tzinfo=UTC)


class _Creds:
    valid, token = True, "t"


def test_query_covers_24h_of_league_site_5xx():
    q = metrics.query_params(END)
    assert q["interval.startTime"] == "2026-11-09T02:05:00Z"
    assert q["interval.endTime"] == "2026-11-10T02:05:00Z"
    assert 'service_name="league-site"' in q["filter"]
    assert 'response_code_class="5xx"' in q["filter"]
    assert q["aggregation.crossSeriesReducer"] == "REDUCE_SUM"


def test_parse_count_sums_points_and_handles_no_series():
    body = {
        "timeSeries": [
            {"points": [{"value": {"int64Value": "3"}}]},
            {"points": [{"value": {"int64Value": "2"}}]},
        ]
    }
    assert metrics.parse_count(body) == 5
    assert metrics.parse_count({}) == 0


def test_success(monkeypatch):
    def get(url, **kw):
        assert url.endswith("/projects/demo/timeSeries")
        body = {"timeSeries": [{"points": [{"value": {"int64Value": "4"}}]}]}
        return httpx.Response(200, json=body)

    monkeypatch.setattr(metrics.httpx, "get", get)
    assert metrics.site_5xx_last_24h("demo", _Creds(), END) == 4


def test_http_error_gives_none(monkeypatch, caplog):
    monkeypatch.setattr(metrics.httpx, "get", lambda url, **kw: httpx.Response(403))
    assert metrics.site_5xx_last_24h("demo", _Creds(), END) is None
    assert "HTTP 403" in caplog.text


def test_network_error_gives_none(monkeypatch):
    def boom(url, **kw):
        raise httpx.ConnectError("down")

    monkeypatch.setattr(metrics.httpx, "get", boom)
    assert metrics.site_5xx_last_24h("demo", _Creds(), END) is None


def test_request_sends_only_the_bearer_and_sums_by_day(monkeypatch):
    seen = {}

    def get(url, **kw):
        seen.update(kw)
        return httpx.Response(200, json={})

    monkeypatch.setattr(metrics.httpx, "get", get)
    assert metrics.site_5xx_last_24h("demo", _Creds(), END) == 0
    assert seen["headers"] == {"Authorization": "Bearer t"}
    assert seen["params"]["aggregation.perSeriesAligner"] == "ALIGN_SUM"
    assert seen["params"]["aggregation.alignmentPeriod"] == "86400s"
