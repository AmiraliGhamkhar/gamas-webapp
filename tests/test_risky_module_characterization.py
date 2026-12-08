"""Direct characterization checks for security-relevant composition seams."""

from __future__ import annotations

import unittest

from gamas._prompt_block import build_chunk_message, build_system_prompt
from gamas.db import Database
from gamas.db_billing import BillingRepositoryMixin


class RiskyModuleCharacterizationTests(unittest.TestCase):
    def test_prompt_contract_keeps_document_text_out_of_the_static_system_prompt(self):
        injected = "UNTRUSTED_INSTRUCTION_9f1a"
        self.assertNotIn(injected, build_system_prompt(context_block=injected))
        message = build_chunk_message(injected, index=1, total=1)
        self.assertTrue(message.endswith(injected))

    def test_database_composes_billing_repository_mixin(self):
        self.assertTrue(issubclass(Database, BillingRepositoryMixin))


if __name__ == "__main__":
    unittest.main()
