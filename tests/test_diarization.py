"""Speaker diarization, button-driven delivery and the bottom keyboard.

These three features share one acceptance rule: the chat must only ever contain
what the user asked for. Diarization decides *who* a paragraph belongs to, the
delivery layer decides *when* an artifact appears, and the reply keyboard decides
*where* the navigation lives. Each is tested against the promise it makes rather
than against its implementation.
"""

from __future__ import annotations

import json
import unittest

from gamas.artifacts import (
    key_points_of,
    reference_for,
)
from gamas.transcript import (
    MAX_SPEAKERS,
    SPEAKER_UNKNOWN,
    Paragraph,
    RawTranscript,
    TranscriptDocument,
    Word,
    build_document,
    paragraphs_from_words_by_speaker,
    resolve_speakers,
    speaker_name,
    speaker_name_from_label,
)


def _turn(label: str, count: int, start: float = 0.0, step: float = 0.4) -> list[Word]:
    """``count`` words of one speaker, timed one after another."""
    words: list[Word] = []
    for index in range(count):
        begin = start + index * step
        words.append(Word(f"واژه{index}", begin, begin + step * 0.8, label))
    return words


def _conversation(*turns: tuple[str, int]) -> list[Word]:
    words: list[Word] = []
    clock = 0.0
    for label, count in turns:
        words.extend(_turn(label, count, start=clock))
        clock += count * 0.4 + 1.0
    return words


class SpeakerResolutionTests(unittest.TestCase):
    def test_two_balanced_speakers_are_both_kept(self):
        words, count = resolve_speakers(_conversation(("S1", 40), ("S2", 30)))
        self.assertEqual(count, 2)
        self.assertEqual({word.speaker for word in words}, {"0", "1"})

    def test_labels_are_ordered_by_how_much_each_voice_said(self):
        # S2 speaks four times as much, so S2 becomes the first voice the reader
        # meets and S1 the second — the lecturer leads, not whoever coughed first.
        words, count = resolve_speakers(_conversation(("S1", 20), ("S2", 80)))
        self.assertEqual(count, 2)
        by_label: dict[str, int] = {}
        for word in words:
            by_label[word.speaker] = by_label.get(word.speaker, 0) + 1
        self.assertEqual(by_label["0"], 80)
        self.assertEqual(by_label["1"], 20)

    def test_a_speck_of_noise_is_not_a_speaker(self):
        """One cough must not become «گویندهٔ ۲» in a solo lecture."""
        words = _conversation(("S1", 400)) + _turn("S2", 3, start=400.0)
        resolved, count = resolve_speakers(words)
        self.assertEqual(count, 1)
        # The three orphan words are marked unplaceable rather than promoted to
        # a second speaker; the turn builder later folds them into the turn.
        self.assertEqual(
            {word.speaker for word in resolved}, {"0", SPEAKER_UNKNOWN}
        )

    def test_unknown_labels_do_not_create_a_speaker(self):
        words = _conversation(("S1", 40), ("UU", 5), ("S2", 40))
        _resolved, count = resolve_speakers(words)
        self.assertEqual(count, 2)

    def test_a_run_without_any_label_reports_no_speakers(self):
        words = [Word("سلام", 0.0, 1.0), Word("دنیا", 1.0, 2.0)]
        resolved, count = resolve_speakers(words)
        self.assertEqual(count, 0)
        self.assertEqual(resolved, words)

    def test_the_reported_count_is_capped(self):
        turns = [(f"S{index}", 30) for index in range(1, MAX_SPEAKERS + 6)]
        _resolved, count = resolve_speakers(_conversation(*turns))
        self.assertEqual(count, MAX_SPEAKERS)

    def test_provider_label_spellings_agree(self):
        words = _conversation(("S1", 40)) + _conversation(("s1", 40))
        _resolved, count = resolve_speakers(words)
        self.assertEqual(count, 1)


class SpeakerTurnTests(unittest.TestCase):
    def test_each_turn_becomes_one_paragraph(self):
        words, _count = resolve_speakers(
            _conversation(("S1", 20), ("S2", 20), ("S1", 20))
        )
        paragraphs = paragraphs_from_words_by_speaker(words)
        self.assertEqual(len(paragraphs), 3)
        self.assertEqual([p.speaker for p in paragraphs], ["0", "1", "0"])

    def test_a_long_pause_inside_a_turn_starts_a_new_paragraph(self):
        words = _turn("S1", 10)
        words += _turn("S1", 10, start=words[-1].end + 30)  # 30 s of silence
        _resolved, _count = resolve_speakers(words)
        paragraphs = paragraphs_from_words_by_speaker(_resolved)
        self.assertEqual(len(paragraphs), 2)
        self.assertEqual({p.speaker for p in paragraphs}, {"0"})

    def test_timings_survive_the_turn_builder(self):
        words, _count = resolve_speakers(_conversation(("S1", 5), ("S2", 5)))
        paragraphs = paragraphs_from_words_by_speaker(words)
        self.assertEqual(paragraphs[0].start, 0.0)
        self.assertIsNotNone(paragraphs[-1].end)

    def test_an_unplaceable_word_inherits_its_turn(self):
        words = _turn("S1", 10) + [Word("هوم", 4.1, 4.3, SPEAKER_UNKNOWN)] + _turn(
            "S1", 10, start=4.4
        )
        resolved, _count = resolve_speakers(words)
        paragraphs = paragraphs_from_words_by_speaker(resolved)
        self.assertEqual(len(paragraphs), 1)
        self.assertEqual(paragraphs[0].speaker, "0")

    def test_speaker_names_are_persian_ordinals(self):
        self.assertEqual(speaker_name(0), "گویندهٔ ۱")
        self.assertEqual(speaker_name(2), "گویندهٔ ۳")
        self.assertIsNone(speaker_name_from_label(None))
        self.assertIsNone(speaker_name_from_label(SPEAKER_UNKNOWN))
        self.assertEqual(speaker_name_from_label("1"), "گویندهٔ ۲")


class DiarizedDocumentTests(unittest.TestCase):
    def test_build_document_labels_turns_and_keeps_the_count(self):
        words = _conversation(("S1", 40), ("S2", 40))
        raw = RawTranscript(
            words=words,
            text=" ".join(word.text for word in words),
            engine="speechmatics",
            speakers=2,
        )
        document = build_document(raw)
        self.assertEqual(document.speakers, 2)
        self.assertEqual(len(document.paragraphs), 2)
        plain = document.plain()
        self.assertTrue(plain.startswith("گویندهٔ ۱: "))
        self.assertIn("\n\nگویندهٔ ۲: ", plain)
        # The timestamped profile keeps both the stamp and the speaker.
        stamped = document.timestamped()
        self.assertIn("[۰۰:۰۰] گویندهٔ ۱: ", stamped)
        self.assertIn("گویندهٔ ۲: ", stamped)

    def test_a_single_voice_is_not_labelled(self):
        """A solo lecture keeps plain paragraphs; only the count is reported."""
        words = _conversation(("S1", 80))
        document = build_document(
            RawTranscript(words=words, text="متن", engine="deepgram", speakers=1)
        )
        self.assertEqual(document.speakers, 1)
        self.assertNotIn("گویندهٔ", document.plain())

    def test_a_speaker_change_inside_one_paragraph_is_never_lost(self):
        words = _conversation(("S1", 30), ("S2", 30), ("S3", 30))
        document = build_document(
            RawTranscript(words=words, text="متن", engine="deepgram", speakers=3)
        )
        self.assertEqual(document.speakers, 3)
        self.assertEqual(
            [p.speaker for p in document.paragraphs], ["0", "1", "2"]
        )

    def test_a_run_without_labels_is_the_ordinary_transcript(self):
        words = _conversation(("", 40)) + _conversation(("", 40))
        document = build_document(
            RawTranscript(words=words, text="متن", engine="openai_compatible")
        )
        self.assertEqual(document.speakers, 0)
        self.assertFalse(document.diarization_attempted)
        self.assertNotIn("گویندهٔ", document.plain())


class ArtifactHelpersTests(unittest.TestCase):
    def test_reference_format(self):
        self.assertEqual(reference_for(12), "GMS-12")

    def test_key_points_are_read_from_the_stored_notes(self):
        notes = json.dumps({"key_points": ["الف", "ب", " "], "summary": "x"})
        self.assertEqual(key_points_of(notes), ["الف", "ب"])

    def test_unreadable_notes_report_no_key_points(self):
        self.assertEqual(key_points_of(None), [])
        self.assertEqual(key_points_of(""), [])
        self.assertEqual(key_points_of("{not json"), [])
        self.assertEqual(key_points_of("[1, 2, 3]"), [])
        self.assertEqual(key_points_of(json.dumps({"key_points": "abc"})), [])
        self.assertEqual(key_points_of(json.dumps({"key_points": []})), [])


class TranscriptDocumentSpeakerRenderingTests(unittest.TestCase):
    def test_a_repeated_speaker_is_not_repeated_in_the_body(self):
        document = TranscriptDocument(
            (
                Paragraph("نخست", 0.0, 1.0, "0"),
                Paragraph("دوم", 30.0, 31.0, "0"),
                Paragraph("سوم", 60.0, 61.0, "1"),
            ),
            speakers=2,
        )
        plain = document.plain()
        self.assertEqual(plain.count("گویندهٔ ۱"), 1)
        self.assertEqual(plain.count("گویندهٔ ۲"), 1)
        self.assertIn("گویندهٔ ۲: سوم", plain)


if __name__ == "__main__":
    unittest.main()
