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


def transcribe(wav_path: Path, model_dir: Path, language: str) -> list[dict[str, object]]:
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
    store = Store(engine)
    linker = Linker(engine)
    linker.define_func("env", "now", FuncType([], [ValType.f64()]), time.monotonic)
    exports = linker.instantiate(store, module).exports(store)
    memory = exports["memory"]
    assert isinstance(memory, Memory)

    def call(name: str, *args: int) -> int:
        return exports[name](store, *args)  # type: ignore[operator]

    def alloc(size: int) -> int:
        pointer = call("tinyasr_alloc", size) & 0xFFFFFFFF
        if not pointer:
            raise MemoryError("TinyASR allocation failed")
        return pointer

    def put(data: bytes) -> tuple[int, int]:
        pointer = alloc(len(data))
        memory.write(store, data, pointer)
        return pointer, len(data)

    def text_at(pointer: int) -> str:
        pointer &= 0xFFFFFFFF
        out = bytearray()
        while True:
            chunk = memory.read(store, pointer, min(pointer + 4096, memory.data_len(store)))
            end = chunk.find(0)
            if end >= 0:
                return (out + chunk[:end]).decode("utf-8", "replace")
            out += chunk
            pointer += len(chunk)

    model = put(gzip.decompress((model_dir / MODEL).read_bytes()))
    vad = put(gzip.decompress((model_dir / VAD).read_bytes()))
    error = alloc(512)
    handle = call("tinyasr_load", *model, *vad, error, 512)
    if not handle:
        raise RuntimeError(f"TinyASR model load failed: {text_at(error)}")
    call("tinyasr_dealloc", *model)
    call("tinyasr_dealloc", *vad)

    with wave.open(str(wav_path), "rb") as audio:
        if (audio.getframerate(), audio.getnchannels(), audio.getsampwidth()) != (16000, 1, 2):
            raise ValueError("expected 16 kHz mono 16-bit PCM")
        samples = audio.getnframes()
        pcm = alloc(samples * 4)
        offset = pcm
        while True:
            frames = audio.readframes(_BLOCK_FRAMES)
            if not frames:
                break
            block = array("f", (value / 32768.0 for value in array("h", frames))).tobytes()
            memory.write(store, block, offset)
            offset += len(block)

    languages, _ = put(language.encode("ascii") + b"\0")
    file_handle = call("tinyasr_file_new", handle, pcm, (offset - pcm) // 4, languages, _BEAM)
    if not file_handle:
        raise RuntimeError("TinyASR could not open the recording")
    words: list[dict[str, object]] = []
    while True:
        piece = call("tinyasr_file_next", file_handle)
        if not piece:
            return words
        for word in json.loads(text_at(piece)):
            text = str(word.get("text") or "").strip()
            if text:
                words.append({"text": text, "start": word.get("start"), "end": word.get("end")})


def main(argv: list[str]) -> int:
    wav_path, model_dir, language = argv
    print(json.dumps({"words": transcribe(Path(wav_path), Path(model_dir), language)}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
