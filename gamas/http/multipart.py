"""Bounded ``multipart/form-data`` parsing for small browser uploads.

The standard library's ``cgi`` module is gone in Python 3.13, so the request
body is parsed with :mod:`email` (the same MIME grammar). Callers bound the
body size *before* reading it; this module never reads ``wsgi.input`` itself.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from email import policy
from email.parser import BytesParser

MAX_PARTS = 16
MAX_FIELD_BYTES = 4096


class MultipartError(ValueError):
    """The body is not a well-formed, bounded multipart form."""


@dataclass
class MultipartForm:
    """Text fields and file parts (raw bytes) by form-field name."""

    fields: dict[str, str] = field(default_factory=dict)
    files: dict[str, tuple[str, str, bytes]] = field(default_factory=dict)


def _boundary_ok(content_type: str) -> bool:
    lowered = content_type.lower()
    return lowered.startswith("multipart/form-data") and "boundary=" in lowered


def parse_multipart(content_type: str, body: bytes) -> MultipartForm:
    """Parse one ``multipart/form-data`` body into fields and file parts.

    Each name may appear once; a repeated field, too many parts, an oversize
    text field or a non-form part raises :class:`MultipartError`.
    """
    if not _boundary_ok(content_type):
        raise MultipartError("not_multipart")
    header = f"Content-Type: {content_type}\r\nMIME-Version: 1.0\r\n\r\n".encode("latin-1", "replace")
    message = BytesParser(policy=policy.HTTP).parsebytes(header + body)
    if not message.is_multipart():
        raise MultipartError("not_multipart")
    form = MultipartForm()
    parts = list(message.iter_parts())
    if len(parts) > MAX_PARTS:
        raise MultipartError("too_many_parts")
    for part in parts:
        if part.get_content_disposition() != "form-data":
            raise MultipartError("invalid_part")
        name = part.get_param("name", header="content-disposition")
        if not isinstance(name, str) or not name or name in form.fields or name in form.files:
            raise MultipartError("invalid_part")
        payload = part.get_payload(decode=True)
        raw = payload if isinstance(payload, bytes) else b""
        filename = part.get_filename()
        if filename is not None:
            form.files[name] = (str(filename), part.get_content_type(), raw)
            continue
        if len(raw) > MAX_FIELD_BYTES:
            raise MultipartError("field_too_large")
        try:
            form.fields[name] = raw.decode("utf-8")
        except UnicodeDecodeError:
            raise MultipartError("invalid_field_encoding") from None
    return form
