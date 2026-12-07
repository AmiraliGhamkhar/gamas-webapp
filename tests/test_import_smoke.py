"""Ensure web and standalone-worker entry points do not load Telegram at import."""

from __future__ import annotations

import subprocess
import sys


def test_web_wsgi_and_worker_import_without_loading_telethon() -> None:
    code = """
import importlib
import pkgutil
import sys
import threading
before_threads = {thread.ident for thread in threading.enumerate()}
import web_wsgi
for name in (
    'gamas_bot.webapp_api', 'gamas_bot.web_auth', 'gamas_bot.web_admin',
    'gamas_bot.job_worker', 'gamas_bot.billing', 'gamas_bot.docx_export',
    'gamas_bot.notes_pdf', 'gamas_bot.notes_typst', 'gamas_bot.notes',
    'gamas_bot.doc_extract', 'gamas_bot.fileio', 'gamas_bot.protocols',
    'gamas_bot.textnorm', 'gamas_bot.bidi', 'gamas_bot.http_utils',
):
    importlib.import_module(name)
import gamas_bot.booklet
for module in pkgutil.walk_packages(gamas_bot.booklet.__path__, 'gamas_bot.booklet.'):
    importlib.import_module(module.name)
loaded = [name for name in sys.modules if name == 'telethon' or name.startswith('telethon.')]
assert not loaded, f'Telethon was loaded: {loaded}'
after_threads = {thread.ident for thread in threading.enumerate()}
assert after_threads == before_threads, f'background thread started during WSGI import: {after_threads - before_threads}'
"""
    subprocess.run([sys.executable, "-c", code], check=True)
