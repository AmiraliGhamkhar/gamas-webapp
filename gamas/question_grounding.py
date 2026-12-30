"""Grounding and language checks for generated review questions (pure, no I/O).

:mod:`gamas.question_gen` accepts a model-written question only when it is
grounded in the cited booklet section. This module holds the text analysis
behind that decision, separated so it can be tuned and evaluated offline
(``scripts/eval_question_grounding.py``):

* :func:`grounding_form` folds the spelling differences that must never make a
  correct item look ungrounded: Arabic/Persian letter variants (``ي``/``ی``,
  ``ك``/``ک``, presentation forms), ZWNJ/ZWJ, tatweel, Arabic diacritics and
  hamza marks, bidi controls, Persian/Arabic/Latin digits and the Persian
  decimal/thousands separators. It is a lossy *comparison* form only and never
  produces user-visible text.
* :class:`GroundingThresholds` are the operator-tunable shares
  (``QUESTION_EVIDENCE_MATCH``, ``QUESTION_ANSWER_OVERLAP``).
* :func:`is_persian_text` / :func:`is_acceptable_language` implement the
  Persian-only rule while letting technical Latin tokens through: formulas,
  units, code, numbers and abbreviations (``O(n log n)``, ``DNA``,
  ``pH 7.4``, ``x^2``) never count as "another language"; text that is wholly
  a foreign natural-language phrase still does.
* :func:`quality_report` turns per-reason rejection counters into the job
  result's ``quality`` object with a short Persian summary.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
import math
import re
import unicodedata
from typing import Any

from .textnorm import normalize_persian, to_persian_digits

#: Shipped defaults; ``QUESTION_EVIDENCE_MATCH`` / ``QUESTION_ANSWER_OVERLAP``
#: override them.
DEFAULT_EVIDENCE_MATCH = 0.85
DEFAULT_ANSWER_OVERLAP = 0.6
#: Fixed support shares for the long essay sample answer and the correct MCQ
#: option (a paraphrase is expected there).
ESSAY_ANSWER_OVERLAP = 0.4
MCQ_ANSWER_OVERLAP = 0.5
#: Evidence shorter than this (compact characters) is never accepted.
MIN_EVIDENCE_CHARS = 8
#: A claim at least this long (compact characters) that occurs verbatim in the
#: section is supported without token overlap.
MIN_COMPACT_MATCH_CHARS = 3
#: Evidence needs this many tokens before the fuzzy (non-verbatim) path applies.
MIN_FUZZY_EVIDENCE_TOKENS = 4
#: Minimum share of natural-language letters that must be Persian script.
MIN_PERSIAN_LETTER_SHARE = 0.5
#: A Latin/foreign letter run shorter than this is treated as an abbreviation,
#: symbol or variable (``n``, ``log``, ``pH``, ``x``), never as a word.
MIN_NATURAL_WORD_CHARS = 4

_PERSIAN_SCRIPT_RE = re.compile(r"[\u0600-\u06FF\u0750-\u077F\uFB50-\uFDFF\uFE70-\uFEFF]")
#: Arabic harakat, hamza above/below, superscript alef, Quranic marks, tatweel.
_DIACRITICS_RE = re.compile(r"[\u0610-\u061A\u064B-\u065F\u0670\u06D6-\u06ED\u0640]")
_BIDI_RE = re.compile(r"[\u200E\u200F\u202A-\u202E\u2066-\u2069\uFEFF]")
_EXTRA_FOLD = str.maketrans({
    "أ": "ا", "إ": "ا", "ٱ": "ا", "ۀ": "ه", "ؤ": "و",
    "٫": ".", "٬": ",", "،": ",", "؛": ";", "؟": "?",
    "\u200c": " ", "\u200d": "",
})
_TOKEN_SPLIT_RE = re.compile(r"[^\w]+", re.UNICODE)
_NON_WORD_RE = re.compile(r"[\W_]+", re.UNICODE)
_WHITESPACE_RE = re.compile(r"\s+")
_LETTER_RUN_RE = re.compile(r"[^\W\d_]+", re.UNICODE)
#: Characters that mark a token as a formula, code or unit expression.
_TECHNICAL_CHARS = frozenset("()[]{}^_=+*/\\<>|`~%°√∑∏∫≈≠≤≥±×÷·$#@&")


@dataclass(frozen=True)
class GroundingThresholds:
    """Shares of a claim that must be found in the cited section."""

    evidence_match: float = DEFAULT_EVIDENCE_MATCH
    answer_overlap: float = DEFAULT_ANSWER_OVERLAP

    def __post_init__(self) -> None:
        for name in ("evidence_match", "answer_overlap"):
            problem = threshold_problem(name, getattr(self, name))
            if problem:
                raise ValueError(problem)

    @classmethod
    def from_settings(cls, settings: Any) -> GroundingThresholds:
        return cls(
            evidence_match=float(getattr(settings, "question_evidence_match", DEFAULT_EVIDENCE_MATCH)),
            answer_overlap=float(getattr(settings, "question_answer_overlap", DEFAULT_ANSWER_OVERLAP)),
        )


def threshold_problem(name: str, value: float) -> str:
    """A message when ``value`` is not a share in ``(0, 1]``; ``""`` when valid."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return f"{name} must be a number in (0, 1]"
    if not math.isfinite(value) or not 0.0 < float(value) <= 1.0:
        return f"{name}={value!r} must be a share in (0, 1], e.g. 0.85 for 85%"
    return ""


# ------------------------------------------------------------ normalization


def grounding_form(text: str) -> str:
    """Lossy comparison form (see the module docstring). Idempotent."""
    if not text:
        return ""
    folded = unicodedata.normalize("NFKC", text)
    folded = normalize_persian(folded, digits=True).translate(_EXTRA_FOLD)
    folded = _BIDI_RE.sub("", _DIACRITICS_RE.sub("", folded))
    return _WHITESPACE_RE.sub(" ", folded.casefold()).strip()


def compact_form(text: str) -> str:
    """:func:`grounding_form` without spaces or punctuation (spacing-insensitive)."""
    return _NON_WORD_RE.sub("", grounding_form(text))


def _keep_token(token: str) -> bool:
    if len(token) > 1:
        return True
    return token.isascii() and token.isalnum()


def grounding_tokens(text: str) -> frozenset[str]:
    """Content tokens; single Persian letters are dropped, ``x``/``2`` are kept."""
    return frozenset(t for t in _TOKEN_SPLIT_RE.split(grounding_form(text)) if t and _keep_token(t))


@lru_cache(maxsize=128)
def _section_forms(section_text: str) -> tuple[str, frozenset[str]]:
    return compact_form(section_text), grounding_tokens(section_text)


def supported(claim: str, section_text: str, *, share: float) -> bool:
    """``claim`` occurs in the section, verbatim (spacing-insensitive) or by token share."""
    section_compact, section_tokens = _section_forms(section_text)
    claim_compact = compact_form(claim)
    if len(claim_compact) >= MIN_COMPACT_MATCH_CHARS and claim_compact in section_compact:
        return True
    words = grounding_tokens(claim)
    if not words:
        return False
    return len(words & section_tokens) / len(words) >= share


def evidence_in_section(
    evidence: str, section_text: str, *, match: float = DEFAULT_EVIDENCE_MATCH
) -> bool:
    """Evidence is a (near-)verbatim quote of the cited section."""
    quote = compact_form(evidence)
    if len(quote) < MIN_EVIDENCE_CHARS:
        return False
    if quote in _section_forms(section_text)[0]:
        return True
    return len(grounding_tokens(evidence)) >= MIN_FUZZY_EVIDENCE_TOKENS and supported(
        evidence, section_text, share=match
    )


# ----------------------------------------------------------------- language


@dataclass(frozen=True)
class LanguageProfile:
    persian_letters: int
    foreign_letters: int
    foreign_words: int
    has_content: bool


def _is_technical_token(token: str) -> bool:
    return any(ch.isdigit() or ch in _TECHNICAL_CHARS for ch in token)


def language_profile(text: str) -> LanguageProfile:
    """Count Persian letters against *natural-language* foreign words.

    A whitespace token that contains Persian script counts as Persian. A token
    carrying digits or formula/code characters is technical. In the rest, a
    letter run of at least :data:`MIN_NATURAL_WORD_CHARS` letters that is not
    all upper case (an acronym such as ``DNA``) is foreign; each whitespace
    token holding such runs counts as one foreign word.
    """
    persian = foreign = words = 0
    for token in text.split():
        script = sum(1 for ch in token if ch.isalpha() and _PERSIAN_SCRIPT_RE.match(ch))
        if script:
            persian += script
            continue
        if _is_technical_token(token):
            continue
        natural = [
            run for run in _LETTER_RUN_RE.findall(token)
            if len(run) >= MIN_NATURAL_WORD_CHARS and not run.isupper()
        ]
        if natural:
            # A hyphenated name (``Bellman-Ford``) is one term, not two words.
            foreign += sum(len(run) for run in natural)
            words += 1
    return LanguageProfile(persian, foreign, words, any(ch.isalnum() for ch in text))


def is_persian_text(text: str) -> bool:
    """Persian prose: Persian letters dominate the natural-language letters."""
    profile = language_profile(text)
    if profile.persian_letters == 0:
        return False
    share = profile.persian_letters / (profile.persian_letters + profile.foreign_letters)
    return share >= MIN_PERSIAN_LETTER_SHARE


def is_acceptable_language(text: str, *, persian_source: bool = True) -> bool:
    """Options/short answers: Persian, or a technical/term token sequence.

    ``O(n log n)``, ``DNA``, ``pH 7.4``, ``x^2``, ``42`` and one foreign term
    (``Dijkstra``) pass; a phrase of two or more foreign words with no Persian
    (``binary search tree``, ``The cell membrane``) is another natural
    language and is rejected when the booklet is Persian.
    """
    profile = language_profile(text)
    if not profile.has_content:
        return False
    if not persian_source:
        return True
    if profile.persian_letters:
        return is_persian_text(text)
    return profile.foreign_words <= 1


@lru_cache(maxsize=128)
def section_is_persian(section_text: str) -> bool:
    """Whether a booklet section is Persian (drives the option language rule)."""
    return is_persian_text(section_text)


# -------------------------------------------------------------- reporting

#: Round-level reasons that describe a model response, not one question.
RESPONSE_REASONS = frozenset({"no_questions_array"})

#: Persian label for each rejection reason (grouped for the user summary).
REASON_LABELS_FA: dict[str, str] = {
    "evidence_not_in_source": "نبود شاهد در متن",
    "answer_not_in_source": "ناسازگاری پاسخ با متن",
    "answer_not_grounded": "ناسازگاری پاسخ با متن",
    "polarity_contradiction": "تناقض معنایی با متن",
    "not_persian": "زبان غیرفارسی",
    "stem_invalid": "صورت سؤال نامعتبر",
    "explanation_invalid": "توضیح نامعتبر",
    "duplicate_stem": "تکراری بودن",
    "unknown_section": "ارجاع به بخش نامعتبر",
    "mcq_option_count": "گزینه‌های نامعتبر",
    "mcq_option_shape": "گزینه‌های نامعتبر",
    "mcq_option_text": "گزینه‌های نامعتبر",
    "mcq_duplicate_options": "گزینه‌های نامعتبر",
    "mcq_correct_count": "گزینه‌های نامعتبر",
    "true_false_missing": "پاسخ ناقص",
    "answer_missing": "پاسخ ناقص",
    "blank_missing": "نبود جای خالی",
    "not_object": "قالب نامعتبر",
    "unknown_type": "قالب نامعتبر",
    "unrequested_type": "نوع درخواست‌نشده",
}
_OTHER_LABEL = "دلایل دیگر"
_MAX_SUMMARY_GROUPS = 3


def merge_reasons(total: dict[str, int], more: dict[str, int]) -> None:
    for reason, count in more.items():
        total[reason] = total.get(reason, 0) + int(count)


def rejection_summary_fa(accepted: int, reasons: dict[str, int]) -> str:
    """e.g. «۸ سؤال پذیرفته شد، ۲ سؤال به دلیل نبود شاهد در متن رد شد»."""
    groups: dict[str, int] = {}
    for reason, count in reasons.items():
        if reason in RESPONSE_REASONS or count <= 0:
            continue
        label = REASON_LABELS_FA.get(reason, _OTHER_LABEL)
        groups[label] = groups.get(label, 0) + count
    head = (
        f"{to_persian_digits(accepted)} سؤال پذیرفته شد" if accepted > 0 else "هیچ سؤالی پذیرفته نشد"
    )
    if not groups:
        return head
    ordered = sorted(groups.items(), key=lambda item: (-item[1], item[0]))
    if len(ordered) > _MAX_SUMMARY_GROUPS:
        kept = ordered[: _MAX_SUMMARY_GROUPS - 1]
        ordered = [*kept, (_OTHER_LABEL, sum(count for _label, count in ordered[len(kept):]))]
    parts = [
        f"{to_persian_digits(count)} سؤال به "
        + ("دلایل دیگر" if label == _OTHER_LABEL else f"دلیل {label}")
        for label, count in ordered
    ]
    joined = parts[0] if len(parts) == 1 else "، ".join(parts[:-1]) + " و " + parts[-1]
    return f"{head}، {joined} رد شد"


def quality_report(accepted: int, reasons: dict[str, int]) -> dict[str, Any]:
    """The job result's ``quality`` object (counts only, never text)."""
    items = {k: int(v) for k, v in sorted(reasons.items()) if k not in RESPONSE_REASONS and v > 0}
    return {
        "accepted": int(accepted),
        "rejected": sum(items.values()),
        "rejected_by_reason": items,
        "invalid_responses": int(sum(v for k, v in reasons.items() if k in RESPONSE_REASONS)),
        "summary": rejection_summary_fa(accepted, reasons),
    }
