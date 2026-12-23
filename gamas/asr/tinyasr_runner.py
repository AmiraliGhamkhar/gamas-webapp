"""One local TinyASR transcription in its own process.

``python -m gamas.asr.tinyasr_runner <wav-16k-mono> <model_dir> <language>``

Runs the pinned upstream WASM build under ``wasmtime`` (nothing to compile on the
host) and prints ``{"words": [{"text", "start", "end"}, ...]}``. A separate
process returns all model memory to the host when the job ends and can be killed
on timeout or cancellation.
"""

from __future__ import annotations

import gzip
import json
import sys
import time
import wave
from array import array
from pathlib import Path

RUNTIMES = ("wasm/tinyasr-relaxed.wasm", "wasm/tinyasr.wasm")
MODEL = "models/en-fa.tzf.gz"
VAD = "models/silero_vad.onnx.gz"
_BEAM = 4
_BLOCK_FRAMES = 1 << 18


class _Runtime:
    """The instantiated WASM module and the few memory operations it needs."""

    def __init__(self, model_dir: Path) -> None:
        from wasmtime import (
            Config,
            Engine,
            FuncType,
            Linker,
            Memory,
            Module,
            Store,
            ValType,
            WasmtimeError,
        )

        config = Config()
        # Shared hosting caps virtual memory; do not reserve 4 GiB up front.
        config.memory_reservation = 0
        config.memory_guard_size = 1 << 16
        config.memory_reservation_for_growth = 1 << 26
        engine = Engine(config)
        try:
            module = Module.from_file(engine, str(model_dir / RUNTIMES[0]))
        except WasmtimeError:  # CPU without the relaxed-SIMD prerequisites
            module = Module.from_file(engine, str(model_dir / RUNTIMES[1]))
        self.store = Store(engine)
        linker = Linker(engine)
        linker.define_func("env", "now", FuncType([], [ValType.f64()]), time.monotonic)
        self._exports = linker.instantiate(self.store, module).exports(self.store)
        memory = self._exports["memory"]
        assert isinstance(memory, Memory)
        self.memory = memory

    def call(self, name: str, *args: int) -> int:
        return self._exports[name](self.store, *args)  # type: ignore[operator]

    def alloc(self, size: int) -> int:
        pointer = self.call("tinyasr_alloc", size) & 0xFFFFFFFF
        if not pointer:
            raise MemoryError("TinyASR allocation failed")
        return pointer

    def put(self, data: bytes) -> tuple[int, int]:
        pointer = self.alloc(len(data))
        self.memory.write(self.store, data, pointer)
        return pointer, len(data)

    def text_at(self, pointer: int) -> str:
        pointer &= 0xFFFFFFFF
        out = bytearray()
        while True:
            end_of_page = min(pointer + 4096, self.memory.data_len(self.store))
            chunk = self.memory.read(self.store, pointer, end_of_page)
            end = chunk.find(0)
            if end >= 0:
                return (out + chunk[:end]).decode("utf-8", "replace")
            out += chunk
            pointer += len(chunk)


def _load_model(runtime: _Runtime, model_dir: Path) -> int:
    model = runtime.put(gzip.decompress((model_dir / MODEL).read_bytes()))
    vad = runtime.put(gzip.decompress((model_dir / VAD).read_bytes()))
    error = runtime.alloc(512)
    handle = runtime.call("tinyasr_load", *model, *vad, error, 512)
    if not handle:
        raise RuntimeError(f"TinyASR model load failed: {runtime.text_at(error)}")
    runtime.call("tinyasr_dealloc", *model)
    runtime.call("tinyasr_dealloc", *vad)
    return handle


def _load_pcm(runtime: _Runtime, wav_path: Path) -> tuple[int, int]:
    """Copy the recording into the module as floats: ``(pointer, samples)``."""
    with wave.open(str(wav_path), "rb") as audio:
        if (audio.getframerate(), audio.getnchannels(), audio.getsampwidth()) != (16000, 1, 2):
            raise ValueError("expected 16 kHz mono 16-bit PCM")
        pcm = runtime.alloc(audio.getnframes() * 4)
        offset = pcm
        while True:
            frames = audio.readframes(_BLOCK_FRAMES)
            if not frames:
                break
            block = array("f", (value / 32768.0 for value in array("h", frames))).tobytes()
            runtime.memory.write(runtime.store, block, offset)
            offset += len(block)
    return pcm, (offset - pcm) // 4


def _words(piece: str) -> list[dict[str, object]]:
    words: list[dict[str, object]] = []
    for word in json.loads(piece):
        text = str(word.get("text") or "").strip()
        if text:
            words.append({"text": text, "start": word.get("start"), "end": word.get("end")})
    return words


def transcribe(wav_path: Path, model_dir: Path, language: str) -> list[dict[str, object]]:
    runtime = _Runtime(model_dir)
    handle = _load_model(runtime, model_dir)
    pcm, samples = _load_pcm(runtime, wav_path)
    languages, _ = runtime.put(language.encode("ascii") + b"\0")
    file_handle = runtime.call("tinyasr_file_new", handle, pcm, samples, languages, _BEAM)
    if not file_handle:
        raise RuntimeError("TinyASR could not open the recording")
    words: list[dict[str, object]] = []
    while True:
        piece = runtime.call("tinyasr_file_next", file_handle)
        if not piece:
            return words
        words.extend(_words(runtime.text_at(piece)))


def main(argv: list[str]) -> int:
    wav_path, model_dir, language = argv
    print(json.dumps({"words": transcribe(Path(wav_path), Path(model_dir), language)}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
