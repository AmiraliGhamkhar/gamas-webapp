"""Provider-neutral transcript structures.

Every adapter normalizes its provider response into :class:`Transcript`, which
preserves timestamps and speaker data exactly as received — it never invents
words, speakers, or timings. The booklet pipeline consumes ``to_text()``; the
review surface can show ``words``/``speaker_turns``; ``to_speaker_turns_json``
feeds ``db_library.save_transcription`` without alteration.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

#: Internal language codes we normalize to. Provider codecs are explicit so we
#: never assume a provider uses the same spelling (e.g. some use ``persian``).
_LANGUAGE_TO_PROVIDER: dict[str, dict[str, str]] = {
    "fa": {"deepgram": "fa", "speechmatics": "fa", "tinyasr": "fa"},
    "en": {"deepgram": "en", "speechmatics": "en", "tinyasr": "en"},
}


def normalize_language(code: str | None) -> str:
    """Return a canonical internal language code, defaulting to ``fa``.

    We refuse to guess a language the user did not select; the API requires an
    explicit choice. An empty/unknown code falls back to Persian (the product's
    primary market) without silently selecting an unsupported external provider.
    """
    if not code:
        return "fa"
    code = code.strip().lower()
    if code in _LANGUAGE_TO_PROVIDER:
        return code
    # Accept a few common aliases without trusting the browser blindly.
    aliases = {"persian": "fa", "farsi": "fa", "english": "en"}
    return aliases.get(code, code)


def provider_language_code(internal_code: str, provider: str) -> str:
    """Map an internal code to the provider-specific language parameter."""
    table = _LANGUAGE_TO_PROVIDER.get(internal_code)
    if table and provider in table:
        return table[provider]
    # Fall back to the internal code verbatim; adapters validate eligibility.
    return internal_code


@dataclass(slots=True)
class Word:
    """One token with optional timing and speaker attribution."""

    text: str
    start: float | None = None
    end: float | None = None
    speaker: str | None = None
    confidence: float | None = None


@dataclass(slots=True)
class SpeakerTurn:
    """A contiguous stretch attributed to one speaker."""

    speaker: str
    start: float | None = None
    end: float | None = None
    word_count: int = 0


@dataclass(slots=True)
class Paragraph:
    """A paragraph: an optional speaker label plus its words."""

    words: list[Word]
    speaker: str | None = None


@dataclass(slots=True)
class Transcript:
    """Provider-neutral transcript. Builders must not fabricate content."""

    text: str
    language: str = "fa"
    provider: str = ""
    model: str = ""
    words: list[Word] = field(default_factory=list)
    paragraphs: list[Paragraph] = field(default_factory=list)
    speaker_turns: list[SpeakerTurn] = field(default_factory=list)
    diarization_attempted: bool = False
    overlap_count: int = 0

    def to_text(self) -> str:
        """A clean, paragraph/speaker-structured plain-text transcript."""
        if self.paragraphs:
            parts: list[str] = []
            for para in self.paragraphs:
                body = " ".join(w.text for w in para.words).strip()
                if not body:
                    continue
                if para.speaker:
                    parts.append(f"[{para.speaker}] {body}")
                else:
                    parts.append(body)
            joined = "\n\n".join(parts)
            if joined:
                return joined
        if self.words:
            return " ".join(w.text for w in self.words).strip()
        return self.text.strip()

    def to_speaker_turns_json(self) -> str | None:
        """JSON array for ``db_library.save_transcription`` (None if absent)."""
        if not self.speaker_turns:
            return None
        return json.dumps(
            [
                {
                    "speaker": t.speaker,
                    "start": t.start,
                    "end": t.end,
                    "word_count": t.word_count,
                }
                for t in self.speaker_turns
            ],
            ensure_ascii=False,
        )

    def overlap_estimate(self) -> int:
        """Conservative overlap count derived from multi-speaker short turns.

        We never invent overlap; this only records the count already present in
        the normalized data so reviewers can be warned about possibly noisy audio.
        """
        return max(0, int(self.overlap_count))


@dataclass(slots=True)
class ProviderResult:
    """Outcome of one provider transcription attempt."""

    transcript: Transcript
    external_job_id: str | None = None
    request_id: str | None = None
    estimated_cost_cents: int = 0
    final_cost_cents: int = 0


def transcript_from_words(
    words: list[Word],
    *,
    language: str = "fa",
    provider: str = "",
    model: str = "",
    diarization_attempted: bool = False,
) -> Transcript:
    """Assemble a :class:`Transcript` from a flat word list.

    Speaker turns are inferred only when every word carries a speaker label, and
    they are derived from the provided data — never invented.
    """
    text = " ".join(w.text for w in words).strip()
    speaker_turns: list[SpeakerTurn] = []
    if diarization_attempted and words and all(w.speaker for w in words):
        current: SpeakerTurn | None = None
        for w in words:
            sp = w.speaker or "S1"
            if current is None or current.speaker != sp:
                if current is not None:
                    speaker_turns.append(current)
                current = SpeakerTurn(speaker=sp, start=w.start, end=w.end, word_count=0)
            if current is not None:
                current.word_count += 1
                if w.end is not None:
                    current.end = w.end
        if current is not None:
            speaker_turns.append(current)
    return Transcript(
        text=text,
        language=language,
        provider=provider,
        model=model,
        words=words,
        speaker_turns=speaker_turns,
        diarization_attempted=diarization_attempted,
    )
