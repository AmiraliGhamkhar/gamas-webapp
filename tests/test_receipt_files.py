"""Receipt file validation remains transport-independent for web payment review."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path

from PIL import Image

from gamas.receipt_files import (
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

    def test_receipt_path_rejects_hardlinks_and_symlinks(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            receipts = root / "receipts"
            receipts.mkdir()
            regular = receipts / "receipt.jpg"
            regular.write_bytes(b"receipt")
            self.assertTrue(_is_safe_receipt_path(receipts, regular))

            outside = root / "outside.jpg"
            outside.write_bytes(b"secret")
            hard_link = receipts / "hardlink.jpg"
            os.link(outside, hard_link)
            self.assertFalse(_is_safe_receipt_path(receipts, hard_link))

            symbolic_link = receipts / "symlink.jpg"
            symbolic_link.symlink_to(outside)
            self.assertFalse(_is_safe_receipt_path(receipts, symbolic_link))

    def test_receipt_image_is_decoded_and_reencoded_without_trailing_payload(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "receipt.jpg"
            Image.new("RGB", (16, 12), "white").save(path, format="JPEG")
            with path.open("ab") as output:
                output.write(b"<?php echo 'polyglot'; ?>")

            self.assertTrue(_normalize_receipt_image(path, max_bytes=1024 * 1024))
            self.assertNotIn(b"<?php", path.read_bytes())
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            with Image.open(path) as image:
                self.assertEqual(image.format, "JPEG")
                self.assertEqual(image.size, (16, 12))
                image.verify()

    def test_truncated_jpeg_header_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "invalid.jpg"
            path.write_bytes(b"\xff\xd8\xffnot-an-image")
            self.assertFalse(_normalize_receipt_image(path, max_bytes=1024))


if __name__ == "__main__":
    unittest.main()
