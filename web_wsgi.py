"""Root-mounted WSGI frontend and API without a bot or worker launcher.

Private API routes still require Telegram initData. This is not yet an
independent web authentication solution.
"""

from gamas_bot.webapp_api import make_wsgi_app

application = make_wsgi_app(root_spa=True)
