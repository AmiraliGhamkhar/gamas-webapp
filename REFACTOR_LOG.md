# Refactor log (moved)

The detailed phase-by-phase refactor log (baselines, radon metrics, commit
lists, risks) now lives in
[docs/archive/REFACTOR_LOG.md](docs/archive/REFACTOR_LOG.md). It is a historical
record, not an instruction source; current behavior is documented in the
[documentation index](docs/README.md).

Summary of completed phases:

1. Cleanup and dead code removal.
2. `gamas/webapp_api.py` monolith split into the `gamas/web/` routing package.
3. `gamas/llm.py` split into the `gamas/llm/` package.
4. `Settings.from_env` split into domain settings objects.
5. DB mixins replaced by repositories behind a compatibility facade.
6. Booklet pipeline complexity reduction.
7. Unified error hierarchy and explicit app context.
8. Tooling: blocking complexity gate, stricter mypy, pre-commit, CI matrix,
   wheel smoke test.
9. Frontend audit/baseline.
