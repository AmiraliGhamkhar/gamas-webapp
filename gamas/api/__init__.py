"""HTTP layer of Gamas Web: a small table-driven router plus one module per domain.

``gamas.webapp_api.make_wsgi_app`` builds the per-app :class:`~.context.AppServices`,
wraps each request in a :class:`~.context.RequestContext` and hands it to
:data:`~.routes.ROUTER`. Shared request plumbing lives in :mod:`.http`
(cookies, CSRF, limiters, ranges, gzip), :mod:`.gates` (session/CSRF/budget
gates) and :mod:`.security` (response security headers).
"""
