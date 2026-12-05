"""Passenger WSGI entry point for the root-mounted web frontend and API.

This entry point never launches the Telegram bot or a background worker.
The current frontend and private API still require Telegram authentication;
root mounting does not by itself make them an independent web application.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from web_wsgi import application  # noqa: E402,F401
