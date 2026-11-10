"""gunicorn entry point: `gunicorn league_site.wsgi:app` (the Dockerfile's `site` target).

The project comes from the runtime (Cloud Run's metadata server), so no ID is configured here.
"""

import logging

from google.cloud import firestore

from league_site import create_app
from league_site.store import FirestoreSiteStore

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s %(message)s")
app = create_app(FirestoreSiteStore(firestore.Client(database="(default)")))
