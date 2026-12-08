"""Root-mounted WSGI frontend and standalone private API.

Private API routes authenticate exclusively with web session cookies. One-time
code delivery for web verification/recovery comes from the provider configured
through ``GAMAS_OTP_PROVIDER`` (production: smtp or http; the
``GAMAS_OTP_OUTBOX_DIR`` outbox is development-only and refused when
``GAMAS_ENV=production``). With no provider configured the dependent flows
answer ``503 delivery_unavailable`` honestly. See docs/CONFIGURATION.md.
"""

from gamas_bot.webapp_api import make_wsgi_app

application = make_wsgi_app(root_spa=True)
