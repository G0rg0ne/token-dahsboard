import json
import zstandard as zstd

from sync.decode import decode_session_usage


def _frame(payload: dict) -> bytes:
    raw = json.dumps(payload).encode()
    compressed = zstd.ZstdCompressor().compress(raw)
    # Omnigent stores a 2-byte prefix before the zstd frame
    return b"\x00\x01" + compressed


def test_decode_none_returns_none():
    assert decode_session_usage(None) is None


def test_decode_empty_returns_none():
    assert decode_session_usage(b"") is None


def test_decode_valid_usage():
    blob = _frame(
        {
            "cache_read_input_tokens": 10,
            "input_tokens": 20,
            "output_tokens": 3,
            "total_tokens": 33,
            "by_model": {"default": {"input_tokens": 20}},
        }
    )
    out = decode_session_usage(blob)
    assert out["input_tokens"] == 20
    assert out["output_tokens"] == 3
    assert out["cache_read_input_tokens"] == 10
    assert out["total_tokens"] == 33
    assert "total_cost_usd" not in out or out.get("total_cost_usd") is None


def test_decode_with_cost():
    blob = _frame(
        {
            "input_tokens": 1,
            "output_tokens": 1,
            "cache_read_input_tokens": 0,
            "total_tokens": 2,
            "total_cost_usd": 0.05,
        }
    )
    out = decode_session_usage(blob)
    assert out["total_cost_usd"] == 0.05


def test_decode_missing_required_field_raises():
    blob = _frame({})
    try:
        decode_session_usage(blob)
        assert False, "expected ValueError"
    except ValueError as exc:
        assert "missing required field" in str(exc)


def test_decode_non_numeric_cost_raises():
    blob = _frame(
        {
            "input_tokens": 1,
            "output_tokens": 1,
            "cache_read_input_tokens": 0,
            "total_tokens": 2,
            "total_cost_usd": "unknown",
        }
    )
    try:
        decode_session_usage(blob)
        assert False, "expected ValueError"
    except ValueError as exc:
        assert "total_cost_usd" in str(exc)


def test_decode_invalid_raises():
    try:
        decode_session_usage(b"not-zstd-at-all")
        assert False, "expected ValueError"
    except ValueError:
        pass
