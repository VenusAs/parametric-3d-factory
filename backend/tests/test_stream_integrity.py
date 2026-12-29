"""Protocol-level checks, without generating model responses or part metadata."""

import pytest
from pydantic import ValidationError

from app.config import Settings
from app.sse import MAX_EVENT_BYTES, StreamLimitError, payloads


async def packets(raw, width):
    for i in range(0, len(raw), width):
        yield raw[i : i + width]


@pytest.mark.parametrize("width", [1, 2, 3, 7, 1024])
async def test_fragmented_utf8_and_multiline(width):
    raw = "\ufeff: 心跳\r\ndata: 甲\r\ndata: 乙\r\n\r\n: 忽略\rdata: 丙\r\rdata: [DONE]".encode()
    assert [p async for p in payloads(packets(raw, width))] == ["甲\n乙", "丙", "[DONE]"]


@pytest.mark.parametrize("raw", [b"x" * (MAX_EVENT_BYTES + 3), (b"data: " + b"x" * 1000 + b"\n") * 512])
async def test_stop_before_large_event_is_decoded(raw):
    with pytest.raises(StreamLimitError):
        async for _ in payloads(packets(raw, 128)):
            pytest.fail("A partial event was emitted")


async def test_reject_broken_utf8():
    with pytest.raises(UnicodeDecodeError):
        async for _ in payloads(packets(b"data: \xc2\n\n", 1)):
            pytest.fail("An invalid event was emitted")


@pytest.mark.parametrize(
    "url", ["ftp://localhost", "http://name@localhost", "https://host?a=1", "http://a:99999"]
)
def test_endpoint_validation(url):
    with pytest.raises(ValidationError):
        Settings(_env_file=None, llm_base_url=url)


def test_geometry_repair_rejects_half_span_and_tightens_on_recurrence():
    from app.llm import repair_hint

    failure = {"code": "edges.fillet(50)", "error": "StdFail_NotDone: BRep_API: command not done"}
    params = {"width_mm": 12, "length_mm": 32, "height_mm": 6, "bore": True, "count": 2}
    hint = repair_hint(failure, params)
    assert "0.75 mm" in hint and "strictly below" in hint
    next_hint = repair_hint(dict(failure, repeated=True), params)
    assert "0.3 mm" in next_hint and "same error" in next_hint
    assert "finishing radius" not in repair_hint(dict(failure, code="shape.union(rest)"), params)
