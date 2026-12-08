"""Passenger WSGI entry point for the standalone web frontend and private API.

The independent booklet worker is managed separately and is never launched by
Passenger request handling.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from web_wsgi import application  # noqa: E402,F401
