"""gh_api's pagination and error handling, against a fake transport (no network)."""

import gh_api
import pytest


class Transport:
    """Replaces GitHub._request: serves canned pages keyed by URL and records each call."""

    def __init__(self, pages):
        self.pages, self.calls = pages, []

    def __call__(self, method, url, body=None):
        self.calls.append(url)
        return self.pages[url]


def client(pages):
    gh = gh_api.GitHub("t0ken", "o/r")
    gh._request = Transport(pages)
    return gh


NEXT = '<https://api.github.com/repositories/1/pulls/5/files?per_page=100&page=2>; rel="next"'


def test_paginate_follows_link_headers():
    page2 = "https://api.github.com/repositories/1/pulls/5/files?per_page=100&page=2"
    gh = client({"pulls/5/files?per_page=100": ([1, 2], {"Link": NEXT}), page2: ([3], {})})
    assert gh.paginate("pulls/5/files") == [1, 2, 3]


def test_paginate_unwraps_a_named_key():
    gh = client({"commits/x/check-runs?per_page=100": ({"total_count": 1, "check_runs": [7]}, {})})
    assert gh.paginate("commits/x/check-runs", key="check_runs") == [7]


@pytest.mark.parametrize("payload", [None, {"oops": 1}])
def test_paginate_raises_rather_than_returning_a_partial_or_empty_list(payload):
    gh = client({"pulls/5/files?per_page=100": (payload, {})})
    with pytest.raises(gh_api.GitHubError):
        gh.paginate("pulls/5/files")


def test_paginate_refuses_endless_pages():
    url = "pulls/5/files?per_page=100"
    loop = '<https://api.github.com/repos/o/r/pulls/5/files?per_page=100>; rel="next"'
    gh = client(
        {
            url: ([1], {"Link": loop}),
            f"https://api.github.com/repos/o/r/{url}": ([1], {"Link": loop}),
        }
    )
    with pytest.raises(gh_api.GitHubError, match="more than 3 pages"):
        gh.paginate("pulls/5/files", max_pages=3)


def test_errors_name_the_path_not_the_token_or_body():
    e = gh_api.GitHubError(404, "pulls/5")
    assert str(e) == "GitHub API 404 on pulls/5" and "t0ken" not in str(e)


def test_a_foreign_url_is_only_ever_a_path_under_the_repo(monkeypatch):
    # Anything not starting with the API base is treated as a path inside this repo's API, so
    # no input can send the token to another host.
    seen = []

    class Resp:
        headers = {}

        def read(self):
            return b"[]"

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    monkeypatch.setattr(gh_api._OPENER, "open", lambda req, timeout: seen.append(req) or Resp())
    gh_api.GitHub("t0ken", "o/r").get("https://evil.example/x")
    assert seen[0].full_url == "https://api.github.com/repos/o/r/https://evil.example/x"


def test_redirects_are_refused():
    import urllib.request

    handler = gh_api._NoRedirect()
    req = urllib.request.Request("https://api.github.com/x")
    with pytest.raises(Exception, match="redirect refused"):
        handler.redirect_request(req, None, 302, "Found", {}, "https://evil.example/x")


# --- extra coverage: set_status and the real _request, over a fake opener ----------------------


class PostGH:
    def __init__(self):
        self.posted = []

    def post(self, path, body):
        self.posted.append((path, body))


def test_set_status_truncates_description_to_140(monkeypatch):
    monkeypatch.delenv("GITHUB_RUN_ID", raising=False)
    gh = PostGH()
    gh_api.set_status(gh, "abc", "ctx", "failure", "x" * 141)
    path, body = gh.posted[0]
    assert path == "statuses/abc" and body["description"] == "x" * 140
    gh_api.set_status(gh, "abc", "ctx", "success", "y" * 140)
    assert gh.posted[1][1]["description"] == "y" * 140


def test_set_status_without_a_run_has_no_target_url(monkeypatch):
    monkeypatch.delenv("GITHUB_RUN_ID", raising=False)
    gh = PostGH()
    gh_api.set_status(gh, "abc", "ctx", "success", "ok")
    assert gh.posted[0][1] == {"state": "success", "context": "ctx", "description": "ok"}


def test_set_status_links_to_the_run(monkeypatch):
    monkeypatch.setenv("GITHUB_RUN_ID", "123")
    monkeypatch.setenv("GITHUB_REPOSITORY", "o/r")
    monkeypatch.delenv("GITHUB_SERVER_URL", raising=False)
    gh = PostGH()
    gh_api.set_status(gh, "abc", "ctx", "success", "ok")
    assert gh.posted[0][1]["target_url"] == "https://github.com/o/r/actions/runs/123"
    monkeypatch.setenv("GITHUB_SERVER_URL", "https://ghe.example")
    gh_api.set_status(gh, "abc", "ctx", "success", "ok")
    assert gh.posted[1][1]["target_url"] == "https://ghe.example/o/r/actions/runs/123"


class Resp:
    def __init__(self, raw=b"[]", headers=None):
        self._raw, self.headers = raw, headers or {}

    def read(self):
        return self._raw

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def _opener(monkeypatch, result):
    seen = []

    def open_(req, timeout):
        seen.append((req, timeout))
        if isinstance(result, Exception):
            raise result
        return result

    monkeypatch.setattr(gh_api._OPENER, "open", open_)
    return seen


def test_request_sends_auth_and_json_body(monkeypatch):
    seen = _opener(monkeypatch, Resp(b'{"ok": true}'))
    out = gh_api.GitHub("t0ken", "o/r").post("statuses/abc", {"state": "success"})
    req, timeout = seen[0]
    assert out == {"ok": True} and timeout == 30
    assert req.full_url == "https://api.github.com/repos/o/r/statuses/abc"
    assert req.get_method() == "POST" and req.data == b'{"state": "success"}'
    assert req.get_header("Authorization") == "Bearer t0ken"
    assert req.get_header("Content-type") == "application/json"


def test_get_has_no_body_and_empty_response_is_none(monkeypatch):
    seen = _opener(monkeypatch, Resp(b""))
    assert gh_api.GitHub("t", "o/r").get("pulls/1") is None
    assert seen[0][0].data is None and seen[0][0].get_method() == "GET"


def test_http_error_becomes_github_error_without_the_body(monkeypatch):
    import io
    import urllib.error

    err = urllib.error.HTTPError(
        "https://api.github.com/repos/o/r/pulls/1?x=1", 403, "no", {}, io.BytesIO(b"SECRETBODY")
    )
    _opener(monkeypatch, err)
    with pytest.raises(gh_api.GitHubError) as ei:
        gh_api.GitHub("t0ken", "o/r").get("pulls/1?x=1")
    assert ei.value.status == 403 and str(ei.value) == "GitHub API 403 on pulls/1"
    assert "SECRETBODY" not in str(ei.value) and "t0ken" not in str(ei.value)


@pytest.mark.parametrize("exc", [TimeoutError(), __import__("urllib.error").error.URLError("boom")])
def test_network_errors_become_status_zero(monkeypatch, exc):
    _opener(monkeypatch, exc)
    with pytest.raises(gh_api.GitHubError) as ei:
        gh_api.GitHub("t", "o/r").get("pulls/1")
    assert ei.value.status == 0


def test_non_https_api_base_is_refused(monkeypatch):
    seen = _opener(monkeypatch, Resp())
    with pytest.raises(gh_api.GitHubError, match="non-https"):
        gh_api.GitHub("t", "o/r", api="http://api.example").get("pulls/1")
    assert seen == []


def test_paginate_reads_link_header_through_real_request(monkeypatch):
    seen = []
    pages = iter(
        [
            Resp(
                b"[1]",
                {"Link": '<https://api.github.com/repos/o/r/x?per_page=100&page=2>; rel="next"'},
            ),
            Resp(b"[2]", {"Link": '<https://api.github.com/repos/o/r/x?page=1>; rel="prev"'}),
        ]
    )
    monkeypatch.setattr(
        gh_api._OPENER, "open", lambda req, timeout: seen.append(req.full_url) or next(pages)
    )
    assert gh_api.GitHub("t", "o/r").paginate("x") == [1, 2]
    assert seen == [
        "https://api.github.com/repos/o/r/x?per_page=100",
        "https://api.github.com/repos/o/r/x?per_page=100&page=2",
    ]


def test_paginate_appends_per_page_with_ampersand_when_query_present():
    gh = client({"pulls?state=open&base=main&per_page=100": ([1], {})})
    assert gh.paginate("pulls?state=open&base=main") == [1]


def test_from_env_reads_token_repo_and_event(monkeypatch, tmp_path):
    ev = tmp_path / "event.json"
    ev.write_text('{"pull_request": {"number": 7}}')
    monkeypatch.setenv("GITHUB_TOKEN", "t")
    monkeypatch.setenv("GITHUB_REPOSITORY", "o/r")
    monkeypatch.setenv("GITHUB_EVENT_PATH", str(ev))
    gh, event = gh_api.from_env()
    assert event["pull_request"]["number"] == 7 and gh._repo == "o/r"


@pytest.mark.parametrize("payload", ["{not json", "[1, 2]"])
def test_a_malformed_event_payload_raises_cleanly(tmp_path, monkeypatch, payload):
    event = tmp_path / "event.json"
    event.write_text(payload)
    monkeypatch.setenv("GITHUB_TOKEN", "t0ken")
    monkeypatch.setenv("GITHUB_REPOSITORY", "o/r")
    monkeypatch.setenv("GITHUB_EVENT_PATH", str(event))
    with pytest.raises(gh_api.GitHubError, match="event payload"):
        gh_api.from_env()


def test_a_malformed_api_response_raises_cleanly(monkeypatch):
    class Resp:
        headers = {}

        def read(self):
            return b"{not json"

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    monkeypatch.setattr(gh_api._OPENER, "open", lambda req, timeout: Resp())
    with pytest.raises(gh_api.GitHubError, match="invalid JSON"):
        gh_api.GitHub("t0ken", "o/r").get("pulls/1")


def test_set_status_replaces_emoji_github_rejects():
    sent = []

    class GH:
        def post(self, path, body):
            sent.append(body)

    gh_api.set_status(GH(), "a" * 40, "ctx", "success", "Codex clean (👍), Wiz passed")
    assert sent[0]["description"] == "Codex clean (?), Wiz passed"


def test_set_status_replaces_every_non_bmp_character_and_keeps_bmp_text():
    gh = PostGH()
    # BMP symbols and accents stay; astral characters (emoji, rare CJK) become "?".
    gh_api.set_status(
        gh, "abc", "ctx", "success", "caf\u00e9 \u2713 \U0001f44d\U0001f600 \U00020000 ok"
    )
    assert gh.posted[0][1]["description"] == "caf\u00e9 \u2713 ?? ? ok"


def test_set_status_truncates_after_replacing_characters():
    gh = PostGH()
    # Replacement keeps the length, so the cut still lands at 140.
    gh_api.set_status(gh, "abc", "ctx", "success", "".join("x\U0001f44d" for _ in range(200)))
    assert gh.posted[0][1]["description"] == "x?" * 70


def test_set_status_with_an_empty_or_all_emoji_description():
    gh = PostGH()
    gh_api.set_status(gh, "abc", "ctx", "success", "\U0001f44d")
    gh_api.set_status(gh, "abc", "ctx", "success", "")
    assert [b["description"] for _, b in gh.posted] == ["?", ""]


@pytest.mark.parametrize(
    "raw, safe",
    [
        ("a\n::error::x", "a?::error::x"),  # a newline can't start a workflow command line
        ("tab\there", "tab?here"),
        ("lone \ud83d surrogate", "lone ? surrogate"),
        ("caf\u00e9 \u2713", "caf\u00e9 \u2713"),
    ],
)
def test_safe_text(raw, safe):
    assert gh_api.safe_text(raw) == safe
