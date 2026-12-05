"""Root-mounted WSGI frontend and API without a bot or worker launcher.

Private API routes authenticate with an independent web session cookie
(``/api/v1/auth/*``) or, for the bot's Mini App, Telegram ``initData``.
One-time-code delivery for web verification/recovery comes from the
``GAMAS_OTP_OUTBOX_DIR`` development outbox when configured; production must
integrate a real provider (see docs/CONFIGURATION.md).
"""

from gamas_bot.webapp_api import make_wsgi_app

application = make_wsgi_app(root_spa=True)
