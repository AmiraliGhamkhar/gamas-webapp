"""Run pip-audit as a blocking gate with a justified ignore list.

Every known vulnerability in ``requirements.txt`` fails the run unless its
advisory ID is listed in ``docs/quality/pip-audit-ignore.txt`` together with a
justification (``ID  # reason``). Bare IDs are rejected so an exception can
never be added silently.

Usage::

    python -m scripts.pip_audit_gate
    python -m scripts.pip_audit_gate --ignore-file path/to/ignore.txt -- -r requirements.txt
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_IGNORE_FILE = REPO_ROOT / "docs" / "quality" / "pip-audit-ignore.txt"


class IgnoreFileError(ValueError):
    """The ignore file has an entry without a justification."""


def parse_ignore_file(text: str) -> list[str]:
    """Return the advisory IDs in ``text``; every entry must be justified."""
    ids: list[str] = []
    for lineno, raw in enumerate(text.splitlines(), start=1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        advisory, sep, reason = line.partition("#")
        advisory = advisory.strip()
        if not sep or not reason.strip():
            raise IgnoreFileError(f"line {lineno}: {advisory!r} has no '# justification'")
        if len(advisory.split()) != 1:
            raise IgnoreFileError(f"line {lineno}: expected one advisory ID, got {advisory!r}")
        ids.append(advisory)
    return ids


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--ignore-file", type=Path, default=DEFAULT_IGNORE_FILE)
    parser.add_argument("pip_audit_args", nargs="*", help="arguments passed to pip-audit")
    args = parser.parse_args(argv)

    try:
        ids = parse_ignore_file(args.ignore_file.read_text(encoding="utf-8"))
    except IgnoreFileError as exc:
        print(f"{args.ignore_file}: {exc}", file=sys.stderr)
        return 2

    audit_args = args.pip_audit_args or ["-r", str(REPO_ROOT / "requirements.txt")]
    command = [sys.executable, "-m", "pip_audit", *audit_args]
    for advisory in ids:
        command += ["--ignore-vuln", advisory]
    print(f"pip-audit gate: {len(ids)} justified exception(s) from {args.ignore_file}")
    return subprocess.call(command)


if __name__ == "__main__":
    sys.exit(main())
