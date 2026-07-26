# sync/decode.py
from __future__ import annotations

import json
from typing import Any

import zstandard as zstd

_ZSTD_MAGIC = b"\x28\xb5\x2f\xfd"
_REQUIRED_INT_FIELDS = (
    "input_tokens",
    "output_tokens",
    "cache_read_input_tokens",
    "total_tokens",
)


def _validate_usage_data(data: dict[str, Any]) -> None:
    for field in _REQUIRED_INT_FIELDS:
        if field not in data:
            raise ValueError(f"session_usage JSON missing required field: {field}")
        value = data[field]
        if not isinstance(value, int) or isinstance(value, bool):
            raise ValueError(f"session_usage field {field} must be an integer")
    if "total_cost_usd" in data and data["total_cost_usd"] is not None:
        cost = data["total_cost_usd"]
        if not isinstance(cost, (int, float)) or isinstance(cost, bool):
            raise ValueError("session_usage field total_cost_usd must be numeric")


def decode_session_usage(blob: bytes | None) -> dict[str, Any] | None:
    if blob is None or len(blob) == 0:
        return None
    idx = blob.find(_ZSTD_MAGIC)
    if idx < 0:
        raise ValueError("session_usage blob missing zstd magic")
    try:
        raw = zstd.ZstdDecompressor().decompress(blob[idx:])
        data = json.loads(raw)
    except Exception as exc:  # noqa: BLE001 — surface as ValueError
        raise ValueError(f"failed to decode session_usage: {exc}") from exc
    if not isinstance(data, dict):
        raise ValueError("session_usage JSON must be an object")
    _validate_usage_data(data)
    return data
