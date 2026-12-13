"""The booklet package is the single canonical implementation.

Before consolidation the same generation pipeline lived in two places: the
``gamas/booklet/`` package and four top-level ``booklet_*`` modules (plus
``note_planning.py``). Those shims have been removed; these tests lock the
resulting architecture:

* the legacy top-level modules are gone and the package is the only home;
* the actionable repair policy is canonical and the call budget has one owner;
* the package stays import-light (no ``gamas.notes`` / ``gamas.llm``).
"""

from __future__ import annotations

import importlib
import subprocess
import sys

import pytest

CANONICAL_MODULES = (
    "gamas.booklet.outline",
    "gamas.booklet.synthesis",
    "gamas.booklet.verification",
    "gamas.booklet.telemetry",
    "gamas.booklet.planning",
)


def test_canonical_modules_import_without_the_legacy_shims() -> None:
    for module_name in CANONICAL_MODULES:
        module = importlib.import_module(module_name)
        assert module is not None


def test_legacy_shim_modules_are_gone() -> None:
    for legacy in (
        "gamas.booklet_outline",
        "gamas.booklet_synthesis",
        "gamas.booklet_verification",
        "gamas.booklet_telemetry",
        "gamas.note_planning",
    ):
        with pytest.raises(ModuleNotFoundError):
            importlib.import_module(legacy)


def test_repair_policy_has_one_authoritative_budget() -> None:
    from gamas.booklet import repair, verification
    from gamas.config import DEFAULT_NOTE_REPAIR_BUDGET, MAX_NOTE_REPAIR_BUDGET

    assert verification.REPAIRABLE_ISSUE_CODES is repair.REPAIRABLE_ISSUE_CODES
    assert verification._REPAIRABLE is repair.REPAIRABLE_ISSUE_CODES
    assert 0 < DEFAULT_NOTE_REPAIR_BUDGET <= MAX_NOTE_REPAIR_BUDGET == 8
    assert verification.repair_budget_for_booklet(4, 1, 1) == 1
    assert verification.repair_budget_for_booklet(4, 6, 3) == 3
    assert verification.repair_budget_for_booklet(4, 1000, 1000) == 4
    assert verification.repair_budget_for_booklet(0, 1000, 1000) == 0


def test_the_pipeline_entry_point_is_the_only_orchestration_boundary() -> None:
    from gamas.booklet.pipeline import FinalizedBooklet, finalize, generate

    assert callable(generate)
    assert callable(finalize)
    assert FinalizedBooklet.__name__ == "FinalizedBooklet"
    # Everything resolves inside the package; nothing outside re-implements it.
    from gamas.booklet.outline import generate_global_outline
    from gamas.booklet.synthesis import synthesize_booklet
    from gamas.booklet.verification import verify_and_repair, verify_booklet

    assert callable(generate_global_outline)
    assert callable(synthesize_booklet)
    assert callable(verify_booklet)
    assert callable(verify_and_repair)


def test_the_job_layer_delegates_finalization_to_the_pipeline() -> None:
    import gamas.booklet_service as booklet_service
    from gamas.booklet import pipeline

    assert booklet_service.finalize is pipeline.finalize
    # Generation/verification decisions must not be re-implemented in the job
    # layer: these names now live behind the pipeline's finalization boundary.
    for name in (
        "enforce_final_acceptance",
        "gate_notes",
        "structurally_valid_booklet",
        "ensure_structured_booklet",
    ):
        assert not hasattr(booklet_service, name), f"booklet_service still imports {name}"


def test_importing_the_package_does_not_import_notes_or_the_llm_client() -> None:
    code = (
        "import sys; import gamas.booklet; "
        "assert 'gamas.notes' not in sys.modules, 'notes was imported eagerly'; "
        "assert 'gamas.llm' not in sys.modules, 'llm was imported eagerly'"
    )
    result = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr


def test_patch_seams_on_canonical_modules_reach_the_caller() -> None:
    """Patching the canonical path must change what the caller calls."""
    from unittest.mock import patch

    from gamas.booklet import outline, telemetry

    with patch("gamas.booklet.outline.complete_json", return_value="patched") as patched:
        assert outline.complete_json is patched
    with patch("gamas.booklet.telemetry.current_telemetry", return_value="patched"):
        assert telemetry.current_telemetry() == "patched"
