"""Presentation-slide ingestion and the prepared-audio container policy.

Parsed once from the environment by :meth:`PresentationSettings.from_env` and composed
into :class:`gamas.config.Settings`."""

from __future__ import annotations

from dataclasses import dataclass

from .constants import (
    DEFAULT_MAX_FILE_SIZE_BYTES,
    DEFAULT_PRESENTATION_MAX_CLIPS,
    DEFAULT_PRESENTATION_MAX_DURATION_SECONDS,
    DEFAULT_PRESENTATION_MAX_TEMP_BYTES,
    DEFAULT_PRESENTATION_MAX_UNPACKED_BYTES,
)
from .primitives import EnvMode, Primitives
from .views import DomainFieldsMixin
from .resolvers import resolve_audio_format_policy


@dataclass(frozen=True, slots=True)
class PresentationSettings(DomainFieldsMixin):
    """Presentation-slide ingestion and the prepared-audio container policy."""

    presentation_max_clips: int
    presentation_max_total_duration: float
    presentation_max_unpacked_bytes: int
    presentation_max_temp_bytes: int
    presentation_min_clip_seconds: float
    presentation_silence_seconds: float
    presentation_wav_limit_bytes: int
    presentation_include_slide_text: bool
    presentation_include_video_audio: bool
    presentation_include_unreferenced_media: bool
    audio_format_policy: str
    audio_preprocess: bool = True
    audio_stereo: bool = False

    @classmethod
    def from_env(cls, primitives: Primitives, mode: EnvMode) -> PresentationSettings:
        """Parse the presentation settings from the environment."""
        presentation_max_clips = (
            primitives.env_int(
                "PRESENTATION_MAX_CLIPS", DEFAULT_PRESENTATION_MAX_CLIPS, minimum=1
            )
        )
        presentation_max_total_duration = (
            primitives.env_float(
                "PRESENTATION_MAX_TOTAL_DURATION",
                DEFAULT_PRESENTATION_MAX_DURATION_SECONDS,
                minimum=1.0,
            )
        )
        presentation_max_unpacked_bytes = (
            primitives.env_int(
                "PRESENTATION_MAX_UNPACKED_BYTES",
                DEFAULT_PRESENTATION_MAX_UNPACKED_BYTES,
                minimum=1024,
            )
        )
        presentation_max_temp_bytes = (
            primitives.env_int(
                "PRESENTATION_MAX_TEMP_BYTES",
                DEFAULT_PRESENTATION_MAX_TEMP_BYTES,
                minimum=1024,
            )
        )
        presentation_min_clip_seconds = (
            primitives.env_float(
                "PRESENTATION_MIN_CLIP_SECONDS", 0.5, minimum=0.0
            )
        )
        presentation_silence_seconds = (
            primitives.env_float(
                "PRESENTATION_SILENCE_SECONDS", 0.25, minimum=0.0, maximum=60.0
            )
        )
        presentation_wav_limit_bytes = (
            primitives.env_int(
                "PRESENTATION_WAV_LIMIT_BYTES", DEFAULT_MAX_FILE_SIZE_BYTES, minimum=1024
            )
        )
        presentation_include_slide_text = primitives.env_bool("PRESENTATION_INCLUDE_SLIDE_TEXT", True)
        presentation_include_video_audio = primitives.env_bool("PRESENTATION_INCLUDE_VIDEO_AUDIO", True)
        presentation_include_unreferenced_media = (
            primitives.env_bool(
                "PRESENTATION_INCLUDE_UNREFERENCED_MEDIA", False
            )
        )
        audio_format_policy = resolve_audio_format_policy(primitives.env("AUDIO_FORMAT_POLICY"))
        audio_preprocess = primitives.env_bool("AUDIO_PREPROCESS", True)
        audio_stereo = primitives.env_bool("AUDIO_STEREO", False)
        return cls(
            presentation_max_clips=presentation_max_clips,
            presentation_max_total_duration=presentation_max_total_duration,
            presentation_max_unpacked_bytes=presentation_max_unpacked_bytes,
            presentation_max_temp_bytes=presentation_max_temp_bytes,
            presentation_min_clip_seconds=presentation_min_clip_seconds,
            presentation_silence_seconds=presentation_silence_seconds,
            presentation_wav_limit_bytes=presentation_wav_limit_bytes,
            presentation_include_slide_text=presentation_include_slide_text,
            presentation_include_video_audio=presentation_include_video_audio,
            presentation_include_unreferenced_media=presentation_include_unreferenced_media,
            audio_format_policy=audio_format_policy,
            audio_preprocess=audio_preprocess,
            audio_stereo=audio_stereo,
        )
