"""JSON decoding shared by the LLM client (orjson when installed, stdlib otherwise).
"""

from __future__ import annotations

import json
from typing import Any, Callable

_loads: Callable[[bytes], Any]

try:
    import orjson as _orjson

    _loads = _orjson.loads
except ModuleNotFoundError:  # stdlib fallback: identical parsing contract
    _orjson = None  # type: ignore[assignment]

    def _loads(body: bytes) -> Any:
        return json.loads(body.decode("utf-8", "replace"))
