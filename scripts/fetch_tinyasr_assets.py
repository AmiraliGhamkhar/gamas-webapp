#!/usr/bin/env python3
"""Fetch the pinned TinyASR runtime and model files into the miniapp's public dir.

TinyASR's library and model files are GPL-3.0-or-later. They are therefore
**never** committed to this repository: this script downloads exactly the
artifacts named in ``miniapp/src/tinyasr/manifest.ts`` (commit, byte size and
SHA-256 pinned there) at deploy/dev time and verifies every digest before
writing. The output directory is gitignored.

Usage:
    python3 scripts/fetch_tinyasr_assets.py [--commit <sha>] [--out <dir>]

The default output is ``miniapp/public/tinyasr`` so ``vite``/``vite build``
serve the files at ``/tinyasr/models/...`` and ``/tinyasr/wasm/...``, matching
the manifest's default base URLs. For production, copy that directory to the
static root (or set ``VITE_TINYASR_MODEL_BASE_URL`` / ``VITE_TINYASR_WASM_BASE_URL``
to a separate origin).
"""

from __future__ import annotations

import argparse
import hashlib
import io
import os
import sys
import tarfile
import tempfile
import urllib.request
from pathlib import Path

REPO = "dkaraush/tinyasr"
DEFAULT_COMMIT = "70dc7786290e6481693242ab9f296b6e446576e1"

# file name -> (sha256, size); keep in sync with miniapp/src/tinyasr/manifest.ts
FILES: dict[str, tuple[str, int]] = {
    "models/en-fa.tzf.gz": (
        "026ec5da9f9eede7619f2c18e1fe2766a389dd6368f998572d2edc7cb9e36411",
        30_111_631,
    ),
    "models/silero_vad.onnx.gz": (
        "4f4fd094f7d05a852d037c5c190c91fd2c0b87047f4f788da63ad7322e7fbc13",
        1_936_861,
    ),
    "models/tinypar.tpar.gz": (
        "e8b35212b43fd673de7fd86ced813fe44a2b126132a52b1c394d227e04917f4c",
        714_848,
    ),
    "web/tinyasr.wasm": (
        "ef3850040ecbe7a8bddca33b6329f5614d516246224b0dbefcd0df827918c3cf",
        753_167,
    ),
    "web/tinyasr-relaxed.wasm": (
        "1ba95803c4a957b3af683220f527506dcb4eb73cc696824ec12f636d325a68c7",
        752_804,
    ),
    "web/tinyasr-mt.wasm": (
        "0bbc879d1ae18945d96794e90379cb745122ee1c33574136558209068214bf3b",
        795_542,
    ),
    "web/tinyasr-mt-relaxed.wasm": (
        "7f2231623ab343ce1165753fbf19b2d1c8606830fa35adeec6b12ad63c1d283d",
        795_882,
    ),
}


def download_tarball(commit: str) -> bytes:
    url = f"https://codeload.github.com/{REPO}/tar.gz/{commit}"
    print(f"downloading {url}")
    with urllib.request.urlopen(url, timeout=120) as response:  # noqa: S310 - pinned host
        return response.read()


def extract(payload: bytes, wanted: dict[str, tuple[str, int]]) -> dict[str, bytes]:
    found: dict[str, bytes] = {}
    with tarfile.open(fileobj=io.BytesIO(payload), mode="r:gz") as archive:
        for member in archive.getmembers():
            if not member.isfile():
                continue
            name = member.name
            # codeload prefixes every path with "<repo>-<commit>/".
            for key in wanted:
                if name.endswith("/" + key) or name == key:
                    found[key] = archive.extractfile(member).read()  # type: ignore[union-attr]
                    break
    return found


def verify(name: str, data: bytes, expected_hash: str, expected_size: int) -> None:
    size = len(data)
    digest = hashlib.sha256(data).hexdigest()
    if size != expected_size or digest != expected_hash:
        raise SystemExit(
            f"{name}: integrity failure (size {size} != {expected_size}, "
            f"sha256 {digest} != {expected_hash})"
        )


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--commit", default=DEFAULT_COMMIT)
    parser.add_argument("--out", default="miniapp/public/tinyasr")
    args = parser.parse_args()

    out = Path(args.out)
    payload = download_tarball(args.commit)
    found = extract(payload, FILES)
    missing = sorted(set(FILES) - set(found))
    if missing:
        raise SystemExit(f"commit {args.commit} does not contain: {', '.join(missing)}")

    for key, (expected_hash, expected_size) in sorted(FILES.items()):
        data = found[key]
        verify(key, data, expected_hash, expected_size)
        # The upstream tree keeps the runtimes in web/; the app serves them
        # from /tinyasr/wasm/ (manifest default base URL).
        relative = key.replace("web/", "wasm/")
        destination = out / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(data)
        print(f"wrote {destination} ({len(data)} bytes)")

    print(f"all {len(FILES)} artifacts verified against the pinned manifest")
    return 0


if __name__ == "__main__":
    sys.exit(main())
