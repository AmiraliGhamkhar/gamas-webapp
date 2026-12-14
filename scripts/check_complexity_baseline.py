"""Block only *new* C901 (cyclomatic-complexity) violations against the baseline.

The committed baseline ``docs/quality/complexity-baseline.txt`` records every
function that currently exceeds ``max-complexity`` (15). CI previously ran this
check as a non-blocking advisory so the refactor could land the backlog; this
script turns it into a hard gate that fails **only** when a function either:

* appears for the first time (a new violation), or
* increases its complexity above the baseline value (a regression).

Pre-existing over-budget functions are allowed to remain until they are
decomposed; they must not get any more complex, and nothing new may join them.

Usage::

    python -m scripts.check_complexity_baseline
    python -m scripts.check_complexity_baseline --baseline path/to/baseline.txt
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_BASELINE = REPO_ROOT / "docs" / "quality" / "complexity-baseline.txt"

# Matches both the live ruff output and the commented lines stored in the
# baseline file, e.g.:
#   gamas/foo.py:265:5: C901 `func_name` is too complex (21 > 15)
#   # gamas/foo.py:265:5: C901 `func_name` is too complex (21 > 15)
_LINE_RE = re.compile(
    r"^(?:#\s*)?"
    r"(?P<path>[^\s:]+\.py):(?P<line>\d+):(?P<col>\d+):\s*"
    r"C901\s+`(?P<func>[^`]+)`\s+is too complex \((?P<cc>\d+) > (?P<max>\d+)\)\s*$"
)


def parse_violations(text: str) -> dict[tuple[str, str], list[int]]:
    """Return ``{(path, func): [complexity, ...]}`` keyed by location only.

    Line/column numbers are intentionally ignored: they drift as code moves, but
    the function identity (path + name) and its complexity score are what matter.
    """
    found: dict[tuple[str, str], list[int]] = {}
    for line in text.splitlines():
        match = _LINE_RE.match(line.strip())
        if not match:
            continue
        key = (match.group("path"), match.group("func"))
        found.setdefault(key, []).append(int(match.group("cc")))
    return found


def run_ruff(root: Path) -> str:
    try:
        completed = subprocess.run(
            [sys.executable, "-m", "ruff", "check", ".", "--select", "C901",
             "--output-format", "concise"],
            cwd=root,
            capture_output=True,
            text=True,
            check=False,
        )
    except FileNotFoundError as exc:  # pragma: no cover - environment guard
        print("error: ruff is not installed or not on PATH", file=sys.stderr)
        raise SystemExit(2) from exc
    # ruff exits non-zero when it finds violations; that is expected here, so we
    # only inspect its stdout/stderr text, not the return code.
    return completed.stdout + completed.stderr


def classify_current(
    key: tuple[str, str],
    ccs: list[int],
    baseline: dict[tuple[str, str], list[int]],
    new: list[tuple[str, str, int]],
    regressions: list[tuple[str, str, int, int]],
) -> None:
    """Append new/regressed complexity issues for one current function key."""
    path, func = key
    baseline_ccs = baseline.get(key)
    if baseline_ccs is None:
        for cc in sorted(ccs):
            new.append((path, func, cc))
        return
    baseline_max = max(baseline_ccs)
    for cc in sorted(ccs):
        if cc > baseline_max:
            regressions.append((path, func, cc, baseline_max))


def compute_removed(
    baseline: dict[tuple[str, str], list[int]],
    current: dict[tuple[str, str], list[int]],
) -> list[tuple[str, str, int]]:
    """Return baseline functions absent from the current run (improvements)."""
    removed: list[tuple[str, str, int]] = []
    for key, ccs in baseline.items():
        if key not in current:
            for cc in sorted(ccs):
                removed.append((key[0], key[1], cc))
    return removed


def print_report(
    new: list[tuple[str, str, int]],
    regressions: list[tuple[str, str, int, int]],
    removed: list[tuple[str, str, int]],
    baseline_count: int,
    current_count: int,
) -> None:
    print(
        f"Complexity gate (max-complexity 15): baseline has {baseline_count} "
        f"recorded over-budget functions; current run found {current_count}."
    )
    if removed:
        print(f"\nImproved (no longer over budget, {len(removed)}):")
        for path, func, cc in removed:
            print(f"  - {path}:{func} (was {cc})")
    if new:
        print(f"\nNEW complexity violations ({len(new)}) — these block CI:")
        for path, func, cc in new:
            print(f"  + {path}:{func} is too complex ({cc} > 15)")
    if regressions:
        print(f"\nREGRESSED complexity ({len(regressions)}) — these block CI:")
        for path, func, cc, base in regressions:
            print(f"  ! {path}:{func} increased from {base} to {cc}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--baseline",
        type=Path,
        default=DEFAULT_BASELINE,
        help="path to the committed complexity baseline file",
    )
    parser.add_argument(
        "--root",
        type=Path,
        default=REPO_ROOT,
        help="repository root to run ruff against",
    )
    args = parser.parse_args(argv)

    if not args.baseline.is_file():
        print(f"error: baseline file not found: {args.baseline}", file=sys.stderr)
        return 2

    baseline = parse_violations(args.baseline.read_text(encoding="utf-8"))
    current = parse_violations(run_ruff(args.root))

    new: list[tuple[str, str, int]] = []
    regressions: list[tuple[str, str, int, int]] = []
    for key, ccs in current.items():
        classify_current(key, ccs, baseline, new, regressions)
    removed = compute_removed(baseline, current)

    baseline_count = sum(len(v) for v in baseline.values())
    current_count = sum(len(v) for v in current.values())
    print_report(new, regressions, removed, baseline_count, current_count)

    if not new and not regressions:
        print("\nOK: no new or regressed complexity violations.")
        return 0

    print(
        "\nFix: decompose the flagged function(s) below the 15 budget, or, if the "
        "increase is unavoidable, update docs/quality/complexity-baseline.txt with "
        "`python -m radon cc gamas -s -n D` and re-run this check.",
        file=sys.stderr,
    )
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
