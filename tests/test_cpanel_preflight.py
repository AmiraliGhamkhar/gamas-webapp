"""Regression coverage for the standalone web/worker preflight."""

from __future__ import annotations

import unittest
from unittest import mock

from scripts import cpanel_preflight
from scripts.cpanel_preflight import Result
from tests.support import make_settings


class BookletQueuePreflightTests(unittest.TestCase):
    def test_large_durable_booklet_backlog_warns(self) -> None:
        result = cpanel_preflight.check_booklet_queue(
            make_settings(max_queued_jobs=20, max_active_jobs=2)
        )
        self.assertEqual(result[0].level, "WARN")
        self.assertEqual(result[0].name, "MAX_QUEUED_JOBS")
        self.assertIn("booklet jobs", result[0].detail)

    def test_no_telegram_network_probe_is_part_of_preflight(self) -> None:
        settings = make_settings(
            note_providers=("avalai",),
            avalai_api_key="synthetic-key",
            avalai_base_url="https://notes.example.test/v1",
        )
        with mock.patch.object(
            cpanel_preflight, "tcp_reachable", return_value=None
        ) as probe:
            results = cpanel_preflight.check_network(settings)
        probe.assert_called_once_with("notes.example.test", 443)
        self.assertTrue(all("Telegram" not in result.name for result in results))

    def test_run_all_includes_worker_lock_and_private_receipt_checks(self) -> None:
        settings = make_settings()
        checks = [
            Result("PASS", "Python"),
            Result("PASS", "Platform"),
            Result("PASS", "Location"),
            Result("PASS", "Lock"),
            Result("PASS", "Receipts"),
        ]
        with (
            mock.patch.object(cpanel_preflight, "check_python", return_value=checks[0]),
            mock.patch.object(cpanel_preflight, "check_platform", return_value=checks[1]),
            mock.patch.object(cpanel_preflight, "check_location", return_value=checks[2]),
            mock.patch.object(cpanel_preflight, "check_packages", return_value=[]),
            mock.patch.object(cpanel_preflight, "check_settings", return_value=([], settings)),
            mock.patch.object(cpanel_preflight, "check_directory", return_value=Result("PASS", "Directory")),
            mock.patch.object(cpanel_preflight, "check_private_receipt_directory", return_value=checks[4]),
            mock.patch.object(cpanel_preflight, "check_lock_support", return_value=checks[3]),
            mock.patch.object(cpanel_preflight, "check_media_worker", return_value=Result("PASS", "Worker")),
        ):
            results = cpanel_preflight.run_all(network=False)
        self.assertIn(checks[3], results)
        self.assertIn(checks[4], results)


if __name__ == "__main__":
    unittest.main()
