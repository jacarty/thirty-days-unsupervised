"""The gate scripts live in .github/scripts/ and import each other by bare name (as they do on
the runner), so that directory goes on sys.path here."""

import sys
from pathlib import Path

SCRIPTS = Path(__file__).parents[2] / ".github" / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))
