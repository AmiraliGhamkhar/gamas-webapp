"""Small, pure helpers for turning an uploaded deck into booklet source text.

The worker (:mod:`gamas.asr.jobs`) owns the I/O; this module only shapes text
and does bounded filesystem chores, so it stays easy to test.
"""

from __future__ import annotations

import os
import shutil
import wave
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path

from ..presentations import SlideText

NARRATION_HEADING = "گفتار ارائه‌دهنده:"


def compose_presentation_source(
    slides: Sequence[SlideText],
    narration: Mapping[int, Sequence[str]],
) -> str:
    """Slide text, speaker notes and transcribed narration in slide order.

    Each slide keeps its own heading so the booklet writer sees which spoken
    explanation belongs to which slide. Nothing is reordered or dropped: a
    slide without text but with narration still gets its block.
    """
    blocks: list[str] = []
    seen: set[int] = set()
    for slide in slides:
        seen.add(slide.number)
        spoken = [text.strip() for text in narration.get(slide.number, ()) if text.strip()]
        if slide.is_empty and not spoken:
            continue
        block = slide.as_markdown(include_notes=True)
        if spoken:
            block += "\n\n" + NARRATION_HEADING + "\n" + "\n\n".join(spoken)
        blocks.append(block)
    # Narration bound to a slide number the text reader did not return (a
    # slide python-pptx and the XML fallback both found empty) is kept too.
    for number in sorted(set(narration) - seen):
        spoken = [text.strip() for text in narration[number] if text.strip()]
        if spoken:
            blocks.append(f"### اسلاید {number}\n\n{NARRATION_HEADING}\n" + "\n\n".join(spoken))
    return "\n\n".join(blocks).strip()


def wav_duration(path: Path) -> float:
    with wave.open(str(path), "rb") as audio:
        rate = audio.getframerate() or 1
        return audio.getnframes() / rate


def link_or_copy(source: Path, target: Path) -> Path:
    """Place ``source`` at ``target`` (hard link when possible, else copy)."""
    target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    try:
        os.link(source, target)
    except OSError:
        shutil.copyfile(source, target)
        os.chmod(target, 0o600)
    return target


def remove_tree(paths: Iterable[Path]) -> None:
    for path in paths:
        shutil.rmtree(path, ignore_errors=True)
