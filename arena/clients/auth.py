"""Google credentials for Vertex calls (ADC: the job's service account, or a local login)."""

from typing import Any

import google.auth
from google.auth.transport.requests import Request

SCOPES = ["https://www.googleapis.com/auth/cloud-platform"]


def default_credentials(project: str) -> Any:
    """ADC with the league project as quota project, so local runs bill and check quota there."""
    creds, _ = google.auth.default(scopes=SCOPES, quota_project_id=project)
    return creds


def bearer(creds: Any) -> str:
    """A current access token, refreshed when expired."""
    if not creds.valid:
        creds.refresh(Request())
    return creds.token
