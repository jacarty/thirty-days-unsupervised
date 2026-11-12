"""A minimal GitHub REST client for the gate workflows (setup §6).

Standard library only: path-policy.yml and claude-review.yml run on the runner's own Python with
nothing installed, so no dependency can change what a gate does. They never check out PR code.

  GitHub(token, repo).get("pulls/5")                          -> parsed JSON
  GitHub(token, repo).paginate("pulls/5/files")               -> every item across pages
  GitHub(token, repo).paginate("commits/x/check-runs", key="check_runs")
  GitHub(token, repo).post("statuses/<sha>", {...})

It refuses redirects (so the token is never sent anywhere but api.github.com) and puts only the
status code and path in errors, never a response body.

`safe_text()` makes text fit for commit-status descriptions and log lines: anything unprintable or
outside the BMP becomes "?". Use it on anything a PR controls, such as file names.
"""

import json
import os
import re
import urllib.error
import urllib.request

API = "https://api.github.com"
PER_PAGE = 100
NEXT = re.compile(r'<([^>]+)>;\s*rel="next"')


class GitHubError(Exception):
    """An API call failed. Carries the status code; the message names the path, not the body."""

    def __init__(self, status: int, path: str) -> None:
        super().__init__(f"GitHub API {status} on {path}")
        self.status = status


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise urllib.error.HTTPError(req.full_url, code, "redirect refused", headers, fp)


_OPENER = urllib.request.build_opener(_NoRedirect)


class GitHub:
    def __init__(self, token: str, repo: str, api: str = API) -> None:
        self._token, self._repo, self._api = token, repo, api

    def _request(self, method: str, path: str, body: dict | None = None):
        base = f"{self._api}/repos/{self._repo}/"
        url = path if path.startswith(self._api + "/") else base + path
        if not url.startswith("https://"):
            raise GitHubError(0, "non-https URL")
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(url, data=data, method=method)  # noqa: S310 (https only)
        req.add_header("Authorization", f"Bearer {self._token}")
        req.add_header("Accept", "application/vnd.github+json")
        req.add_header("X-GitHub-Api-Version", "2022-11-28")
        req.add_header("User-Agent", "thirty-days-unsupervised-gates")
        if data is not None:
            req.add_header("Content-Type", "application/json")
        shown = url.removeprefix(base).split("?")[0]
        try:
            with _OPENER.open(req, timeout=30) as resp:
                raw = resp.read()
                headers = resp.headers
        except urllib.error.HTTPError as e:
            raise GitHubError(e.code, shown) from None
        except (urllib.error.URLError, TimeoutError) as e:
            raise GitHubError(0, f"{shown} ({type(e).__name__})") from None
        try:
            return (json.loads(raw) if raw else None), headers
        except ValueError:  # malformed JSON from the API: fail like any other bad response
            raise GitHubError(0, f"{shown} (invalid JSON)") from None

    def get(self, path: str):
        return self._request("GET", path)[0]

    def post(self, path: str, body: dict):
        return self._request("POST", path, body)[0]

    def paginate(self, path: str, key: str | None = None, max_pages: int = 50) -> list:
        """Every item of a list endpoint, following `Link: rel="next"`.

        `key` names the list inside a wrapped response (check-runs: "check_runs"). Raises if
        there are more than max_pages pages, so a caller never mistakes a partial list for all.
        """
        sep = "&" if "?" in path else "?"
        url = f"{path}{sep}per_page={PER_PAGE}"
        items: list = []
        for _ in range(max_pages):
            batch, headers = self._request("GET", url)
            if key is not None:
                batch = (batch or {}).get(key)
            if not isinstance(batch, list):
                raise GitHubError(0, f"{path} returned no list")
            items.extend(batch)
            m = NEXT.search((headers.get("Link") or "") if headers else "")
            if not m:
                return items
            url = m.group(1)
        raise GitHubError(0, f"{path} has more than {max_pages} pages")


def from_env() -> tuple[GitHub, dict]:
    """The client for this run, and the event payload that triggered it."""
    gh = GitHub(os.environ["GITHUB_TOKEN"], os.environ["GITHUB_REPOSITORY"])
    with open(os.environ["GITHUB_EVENT_PATH"]) as f:
        try:
            event = json.load(f)
        except ValueError:
            raise GitHubError(0, "the event payload isn't valid JSON") from None
    if not isinstance(event, dict):
        raise GitHubError(0, "the event payload isn't a JSON object")
    return gh, event


def safe_text(text: str) -> str:
    """`text` with anything unprintable or outside the BMP replaced by "?" (for statuses, logs)."""
    return "".join(ch if ch.isprintable() and ord(ch) <= 0xFFFF else "?" for ch in text)


def set_status(gh: GitHub, sha: str, context: str, state: str, description: str) -> None:
    """Set a commit status. GitHub caps the description at 140 characters.

    Characters that aren't printable or are outside the Basic Multilingual Plane (emoji such as
    👍, control characters, lone surrogates) become "?". GitHub rejected a description
    containing 👍 (PR #7, 2026-11-12), which left the old status standing; the cause is assumed
    to be 4-byte characters, since the rejection's status code wasn't logged then. Descriptions
    can carry PR file names (path-policy), so this also keeps PR-controlled text tame.
    """
    run = os.environ.get("GITHUB_RUN_ID")
    server = os.environ.get("GITHUB_SERVER_URL", "https://github.com")
    plain = safe_text(description)
    body = {"state": state, "context": context, "description": plain[:140]}
    if run:
        body["target_url"] = f"{server}/{os.environ['GITHUB_REPOSITORY']}/actions/runs/{run}"
    gh.post(f"statuses/{sha}", body)
