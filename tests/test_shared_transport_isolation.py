"""Regression checks for transport-neutral business modules and web config."""

from __future__ import annotations

import ast
import os
from pathlib import Path
import unittest
from unittest import mock

from gamas.config import from_web_env

ROOT = Path(__file__).resolve().parents[1]
SHARED_MODULES = (
    "billing.py",
    "docx_export.py",
    "notes_pdf.py",
    "notes_typst.py",
    "notes.py",
    "doc_extract.py",
    "webapp_api.py",
    "web_auth.py",
    "web_admin.py",
    "job_worker.py",
    "fileio.py",
    "protocols.py",
    "textnorm.py",
    "bidi.py",
    "http_utils.py",
    *(f"api/{p.name}" for p in sorted((ROOT / "gamas" / "api").glob("*.py"))),
)


class SharedTransportIsolationTests(unittest.TestCase):
    def test_shared_modules_have_no_telegram_progress_or_chat_copy_imports(self) -> None:
        violations: list[str] = []
        for filename in SHARED_MODULES:
            path = ROOT / "gamas" / filename
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    names = [alias.name for alias in node.names]
                elif isinstance(node, ast.ImportFrom):
                    prefix = "." * node.level + (node.module or "")
                    names = [prefix, *(alias.name for alias in node.names)]
                else:
                    continue
                for name in names:
                    if name == "telethon" or name.startswith("telethon."):
                        violations.append(f"{filename}: imports {name}")
                    if name in {".progress", ".texts"}:
                        violations.append(f"{filename}: imports transport module {name}")
        self.assertEqual(violations, [])

    def test_web_settings_do_not_require_telegram_credentials(self) -> None:
        telegram_names = (
            "TELEGRAM_BOT_TOKEN",
            "TELEGRAM_API_ID",
            "TELEGRAM_API_HASH",
            "TELEGRAM_SESSION",
        )
        clean_env = {key: value for key, value in os.environ.items() if key not in telegram_names}
        with mock.patch.dict(os.environ, clean_env, clear=True):
            settings = from_web_env(env_file="/nonexistent")
        for attribute in ("bot_token", "api_id", "api_hash"):
            with self.subTest(attribute=attribute):
                self.assertFalse(hasattr(settings, attribute))
