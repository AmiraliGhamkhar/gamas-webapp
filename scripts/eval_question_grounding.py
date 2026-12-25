"""Offline evaluation of the question generator's grounding gate.

Replays recorded model outputs against small booklet sections through the real
validator (:func:`gamas.question_gen.validate_items`) and reports how many
items are accepted and rejected per reason for the given thresholds. No model
or network is called.

A fixture is a JSON file::

    {"name": "...", "sections": [{"section_id", "heading", "text"}],
     "responses": [{"name", "wanted": {"mcq": 2}, "explanations": true,
                    "payload": {"questions": [{..., "label": "...",
                                               "expected": "accepted" | "<reason>"}]}}]}

``label`` and ``expected`` are ignored by the validator; ``expected`` records
the outcome at the shipped default thresholds. Responses of one fixture share
the duplicate-stem memory, like the rounds of one job.

Usage::

    python -m scripts.eval_question_grounding
    python -m scripts.eval_question_grounding --evidence-match 0.75 --answer-overlap 0.7
    python -m scripts.eval_question_grounding --json --check tests/fixtures/question_grounding/*.json

``--check`` exits 1 when an outcome differs from ``expected`` (meaningful at
the default thresholds).
"""

from __future__ import annotations

import argparse
from collections import Counter
from dataclasses import dataclass, field
import json
from pathlib import Path
import sys
from typing import Any

from gamas.question_gen import SourceSection, validate_items
from gamas.question_grounding import (
    DEFAULT_ANSWER_OVERLAP,
    DEFAULT_EVIDENCE_MATCH,
    GroundingThresholds,
    quality_report,
)

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_FIXTURE_DIR = REPO_ROOT / "tests" / "fixtures" / "question_grounding"


@dataclass(frozen=True)
class ItemResult:
    fixture: str
    response: str
    label: str
    outcome: str
    expected: str | None

    @property
    def matches(self) -> bool:
        return self.expected is None or self.expected == self.outcome


@dataclass
class EvalReport:
    thresholds: GroundingThresholds
    items: list[ItemResult] = field(default_factory=list)
    reasons: Counter[str] = field(default_factory=Counter)
    accepted: int = 0

    @property
    def mismatches(self) -> list[ItemResult]:
        return [item for item in self.items if not item.matches]

    def to_dict(self) -> dict[str, Any]:
        return {
            "thresholds": {
                "evidence_match": self.thresholds.evidence_match,
                "answer_overlap": self.thresholds.answer_overlap,
            },
            "quality": quality_report(self.accepted, dict(self.reasons)),
            "items": [
                {
                    "fixture": item.fixture, "response": item.response, "label": item.label,
                    "outcome": item.outcome, "expected": item.expected,
                }
                for item in self.items
            ],
            "mismatches": len(self.mismatches),
        }


def load_fixture(path: Path) -> dict[str, Any]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not isinstance(data.get("sections"), list):
        raise ValueError(f"{path}: not a question-grounding fixture")
    return data


def _sections(data: dict[str, Any]) -> dict[int, SourceSection]:
    return {
        int(row["section_id"]): SourceSection(int(row["section_id"]), str(row["heading"]), str(row["text"]))
        for row in data["sections"]
    }


def evaluate_fixture(data: dict[str, Any], thresholds: GroundingThresholds, report: EvalReport) -> None:
    sections = _sections(data)
    stems: set[str] = set()
    fixture_name = str(data.get("name") or "fixture")
    for response in data.get("responses") or []:
        trace: list[str] = []
        outcome = validate_items(
            response.get("payload"), sections=sections, wanted=dict(response.get("wanted") or {}),
            difficulty="medium", explanations=bool(response.get("explanations", True)),
            existing_stems=stems, thresholds=thresholds, trace=trace,
        )
        report.accepted += len(outcome.accepted)
        report.reasons.update(outcome.reasons)
        payload = response.get("payload")
        raw_items = payload.get("questions") if isinstance(payload, dict) else None
        for index, result in enumerate(trace):
            raw = raw_items[index] if isinstance(raw_items, list) else {}
            raw = raw if isinstance(raw, dict) else {}
            report.items.append(ItemResult(
                fixture=fixture_name, response=str(response.get("name") or ""),
                label=str(raw.get("label") or f"item {index + 1}"),
                outcome=result,
                expected=str(raw["expected"]) if "expected" in raw else None,
            ))


def evaluate(paths: list[Path], thresholds: GroundingThresholds) -> EvalReport:
    report = EvalReport(thresholds=thresholds)
    for path in paths:
        evaluate_fixture(load_fixture(path), thresholds, report)
    return report


def format_report(report: EvalReport) -> str:
    quality = quality_report(report.accepted, dict(report.reasons))
    lines = [
        f"thresholds: evidence_match={report.thresholds.evidence_match:g} "
        f"answer_overlap={report.thresholds.answer_overlap:g}",
        f"accepted: {quality['accepted']}  rejected: {quality['rejected']}  "
        f"invalid responses: {quality['invalid_responses']}",
    ]
    for reason, count in quality["rejected_by_reason"].items():
        lines.append(f"  rejected {reason}: {count}")
    lines.append("")
    for item in report.items:
        flag = "  " if item.matches else "!!"
        expected = "" if item.matches or item.expected is None else f" (expected {item.expected})"
        lines.append(f"{flag} [{item.fixture}/{item.response}] {item.outcome:<24} {item.label}{expected}")
    lines.append("")
    lines.append(f"mismatches against expected: {len(report.mismatches)}")
    return "\n".join(lines)


def _paths(raw: list[str]) -> list[Path]:
    if raw:
        return [Path(item) for item in raw]
    return sorted(DEFAULT_FIXTURE_DIR.glob("*.json"))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("fixtures", nargs="*", help="fixture files (default: tests/fixtures/question_grounding)")
    parser.add_argument("--evidence-match", type=float, default=DEFAULT_EVIDENCE_MATCH)
    parser.add_argument("--answer-overlap", type=float, default=DEFAULT_ANSWER_OVERLAP)
    parser.add_argument("--json", action="store_true", help="print a JSON report")
    parser.add_argument("--check", action="store_true", help="exit 1 on any mismatch with 'expected'")
    args = parser.parse_args(argv)
    try:
        thresholds = GroundingThresholds(args.evidence_match, args.answer_overlap)
    except ValueError as exc:
        parser.error(str(exc))
    paths = _paths(args.fixtures)
    if not paths:
        parser.error("no fixture files found")
    report = evaluate(paths, thresholds)
    if args.json:
        print(json.dumps(report.to_dict(), ensure_ascii=False, indent=2))
    else:
        print(format_report(report))
    return 1 if args.check and report.mismatches else 0


if __name__ == "__main__":
    sys.exit(main())
