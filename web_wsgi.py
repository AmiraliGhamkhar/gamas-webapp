"""WSGI entry point for the existing API without starting the Telegram bot.

This does not change authentication: private API routes still require signed
Telegram initData. It is not yet a standalone web authentication solution.
"""

from gamas_bot.webapp_api import make_wsgi_app

application = make_wsgi_app()
