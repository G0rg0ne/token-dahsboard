# sync/decode.py
from __future__ import annotations

import json
from typing import Any

import zstandard as zstd

_ZSTD_MAGIC = b"\x28\xb5\x2f\xfd"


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
    return data
