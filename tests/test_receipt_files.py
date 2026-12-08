"""Receipt file validation remains transport-independent for web payment review."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from PIL import Image

from gamas_bot.receipt_files import (
    _is_safe_receipt_path,
    _normalize_receipt_image,
)


class ReceiptFileTests(unittest.TestCase):
    def test_only_single_link_files_inside_the_private_receipt_root_are_accepted(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            receipt = root / "receipt.png"
            receipt.write_bytes(b"private")
            self.assertTrue(_is_safe_receipt_path(root, receipt))
            self.assertFalse(_is_safe_receipt_path(root, root.parent / "outside.png"))
            self.assertFalse(_is_safe_receipt_path(root, root / ".." / "outside.png"))

    def test_supported_image_is_verified_and_canonically_reencoded(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "receipt.png"
            Image.new("RGBA", (8, 8), (20, 80, 160, 100)).save(path, format="PNG")
            self.assertTrue(_normalize_receipt_image(path, max_bytes=128_000))
            with Image.open(path) as normalized:
                self.assertEqual(normalized.format, "JPEG")
                self.assertEqual(normalized.mode, "RGB")
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)

    def test_non_image_and_oversize_files_are_refused(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            invalid = Path(directory) / "receipt.bin"
            invalid.write_bytes(b"not an image")
            self.assertFalse(_normalize_receipt_image(invalid, max_bytes=128_000))

            image = Path(directory) / "large.png"
            Image.new("RGB", (8, 8), "white").save(image, format="PNG")
            self.assertFalse(_normalize_receipt_image(image, max_bytes=8))


if __name__ == "__main__":
    unittest.main()
