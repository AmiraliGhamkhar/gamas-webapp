"""The blocking pip-audit gate requires a justification for every exception."""

from __future__ import annotations

import unittest

from scripts.pip_audit_gate import DEFAULT_IGNORE_FILE, IgnoreFileError, parse_ignore_file


class PipAuditIgnoreFileTests(unittest.TestCase):
    def test_committed_ignore_file_parses_and_every_entry_is_justified(self) -> None:
        ids = parse_ignore_file(DEFAULT_IGNORE_FILE.read_text(encoding="utf-8"))
        self.assertEqual(len(ids), len(set(ids)), "duplicate advisory IDs")

    def test_bare_id_without_justification_is_rejected(self) -> None:
        with self.assertRaises(IgnoreFileError):
            parse_ignore_file("PYSEC-0000-1\n")
        with self.assertRaises(IgnoreFileError):
            parse_ignore_file("PYSEC-0000-1  #   \n")

    def test_comments_and_blank_lines_are_skipped(self) -> None:
        text = "# header\n\nGHSA-aaaa-bbbb-cccc  # pkg: reason (review by 2027-01-01)\n"
        self.assertEqual(parse_ignore_file(text), ["GHSA-aaaa-bbbb-cccc"])

    def test_multiple_ids_on_one_line_are_rejected(self) -> None:
        with self.assertRaises(IgnoreFileError):
            parse_ignore_file("ID-1 ID-2  # reason\n")


if __name__ == "__main__":
    unittest.main()
