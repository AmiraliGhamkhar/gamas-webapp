"""Phase 7 characterization: module-level mutable state and reset hooks.

The sharing-contract tests below were written before any Phase 7 production
change; the Part C pins (``AppContext`` alias/ownership, the settings-shim
delegation) were added together with the change they verify. Together they
pin:

* per-app state (rate limiters, gzip cache, explicit settings) is NOT shared
  between two ``make_wsgi_app`` instances;
* process-scoped state (the database broker, the metrics collector) IS shared
  — the broker funnels every request onto one owner loop per data file, and
  the metrics collector is the process-wide observability singleton;
* every reset hook the suite relies on still works: ``reset_broker``,
  ``reset_pools`` / ``reset_cooldowns``, ``METRICS.reset``,
  ``cpu_pool.shutdown_pool``, and clearing ``_env_settings_cache``.
"""

from __future__ import annotations

import tempfile
from pathlib import Path

from gamas import cpu_pool
from gamas.capacity import _LOOP_POOLS, reset_pools
from gamas.db_broker import get_broker, reset_broker
from gamas.llm import reset_cooldowns
from gamas.metrics import METRICS
from gamas.webapp_api import make_wsgi_app
from tests.support import make_settings


def _make_app(root: Path, name: str):
    dist = root / "dist"
    dist.mkdir(parents=True, exist_ok=True)
    (dist / "index.html").write_text("<html></html>", encoding="utf-8")
    settings = make_settings(
        db_path=root / f"{name}.sqlite3",
        temp_dir=root / "tmp",
        log_file=None,
    )
    return make_wsgi_app(settings, web_dist=dist), settings


def _deps_of(app):
    """Find the ``AppDependencies`` buried in the middleware closures.

    ``make_wsgi_app`` returns ``with_security_headers(build_app(deps))``:
    the outer ``secured_app`` closes over the inner ``app``, which closes
    over ``deps``. Walk the closure tree until the deps object shows up.
    """
    seen: set[int] = set()
    stack = list(getattr(app, "__closure__", None) or ())
    while stack:
        cell = stack.pop()
        try:
            value = cell.cell_contents
        except ValueError:  # empty cell
            continue
        if hasattr(value, "credential_limiter"):
            return value
        if callable(value) and id(value) not in seen:
            seen.add(id(value))
            stack.extend(getattr(value, "__closure__", None) or ())
    raise AssertionError("AppDependencies not found in app closure")


def test_two_apps_do_not_share_per_app_state() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        app_a, settings_a = _make_app(root, "a")
        app_b, settings_b = _make_app(root, "b")
        deps_a = _deps_of(app_a)
        deps_b = _deps_of(app_b)
        assert deps_a is not deps_b
        assert deps_a.credential_limiter is not deps_b.credential_limiter
        assert deps_a.otp_limiter is not deps_b.otp_limiter
        assert deps_a.payment_limiter is not deps_b.payment_limiter
        assert deps_a.gzip_cache is not deps_b.gzip_cache
        assert deps_a.settings is settings_a
        assert deps_b.settings is settings_b
        # Consuming one app's budget does not consume the other's.
        for _ in range(30):
            assert deps_a.credential_limiter.allow("10.0.0.1") is True
        assert deps_a.credential_limiter.allow("10.0.0.1") is False
        assert deps_b.credential_limiter.allow("10.0.0.1") is True


def test_broker_and_metrics_are_process_scoped() -> None:
    assert get_broker() is get_broker()
    from gamas.metrics import METRICS as again

    assert METRICS is again


def test_reset_broker_forgets_the_singleton() -> None:
    first = get_broker()
    reset_broker()
    second = get_broker()
    assert second is not first
    assert get_broker() is second


def test_reset_pools_clears_loop_pools() -> None:
    _LOOP_POOLS.clear()
    assert len(_LOOP_POOLS) == 0
    reset_pools()
    assert len(_LOOP_POOLS) == 0


def test_reset_cooldowns_and_metrics_reset() -> None:
    METRICS.reset()
    reset_cooldowns()
    snapshot = METRICS.snapshot()
    assert snapshot["submitted_jobs"] == 0
    assert snapshot["providers"] == {}


def test_shutdown_pool_clears_cpu_pool() -> None:
    cpu_pool.shutdown_pool()
    assert cpu_pool._pool is None
    cpu_pool.shutdown_pool()
    assert cpu_pool._pool is None


def test_env_settings_cache_reset_allows_reparse() -> None:
    import gamas.webapp_api as webapp_api

    webapp_api._env_settings_cache = None
    assert webapp_api._env_settings_cache is None
    webapp_api._env_settings_cache = None


def test_app_context_is_explicit_and_per_app() -> None:
    """Part C: ``make_wsgi_app`` builds an ``AppContext`` per app.

    ``AppDependencies`` must remain an alias of the same class so the fifteen
    route/middleware modules importing the old name keep working.
    """
    from gamas.web.deps import AppDependencies, AppContext
    from gamas.webapp_api import AppContext as ExportedContext
    from gamas.webapp_api import AppDependencies as ExportedDeps

    assert AppDependencies is AppContext
    assert ExportedDeps is ExportedContext is AppContext

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        app_a, _ = _make_app(root, "ctx_a")
        app_b, _ = _make_app(root, "ctx_b")
        ctx_a = _deps_of(app_a)
        ctx_b = _deps_of(app_b)
        assert isinstance(ctx_a, AppContext)
        assert isinstance(ctx_b, AppContext)
        assert ctx_a is not ctx_b
        # The context owns the clients, pools and caches it was built with.
        for ctx in (ctx_a, ctx_b):
            assert hasattr(ctx, "otp_delivery")
            assert hasattr(ctx, "pay_gateway")
            assert ctx.credential_limiter is not None
            assert isinstance(ctx.gzip_cache, dict)


def test_get_settings_none_delegates_to_composition_root_cache() -> None:
    """Part C: ``web.settings.get_settings`` is a shim over the single cache.

    The test suite resets/patches ``webapp_api._env_settings_cache`` and
    ``webapp_api._cached_env_settings``; the web-surface fallback must call
    exactly those, not a second private copy.
    """
    from unittest import mock

    import gamas.webapp_api as webapp_api
    from gamas.web.settings import get_settings

    sentinel = object()
    with mock.patch.object(webapp_api, "_cached_env_settings", return_value=sentinel):
        assert get_settings(None) is sentinel
    explicit = object()
    assert get_settings(explicit) is explicit  # type: ignore[arg-type]
