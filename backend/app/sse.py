"""Incremental SSE framing with byte bounds before line allocation."""

import codecs
import re
from collections.abc import AsyncIterable, AsyncIterator

MAX_STREAM_BYTES = 12_000_000
MAX_EVENT_BYTES = 512_000
LINE_END = re.compile(rb"\r\n|\r|\n")


class StreamLimitError(ValueError):
    pass


async def payloads(chunks: AsyncIterable[bytes]) -> AsyncIterator[str]:
    # Some gateways split a UTF-8 character, a CR/LF pair or a multi-line data
    # field between packets. Split on bytes, then decode complete fields strictly.
    body = bytearray()
    received = 0
    tail = bytearray()
    previous_cr = False
    first_line = True

    def line(raw: bytes) -> str | None:
        nonlocal first_line
        if first_line:
            raw = raw.removeprefix(codecs.BOM_UTF8)
            first_line = False
        if not raw:
            if not body:
                return None
            value = body.decode("utf-8").strip()
            body.clear()
            return value or None
        if raw.startswith(b"data:"):
            value = raw[5:].removeprefix(b" ")
            if len(body) + len(value) + 1 > MAX_EVENT_BYTES:
                raise StreamLimitError("模型返回的单个事件过长")
            body.extend(value)
            body.append(10)
        return None

    async for chunk in chunks:
        if not chunk:
            continue
        received += len(chunk)
        if received > MAX_STREAM_BYTES:
            raise StreamLimitError("模型返回的数据流过长")
        start = 1 if previous_cr and chunk.startswith(b"\n") else 0
        previous_cr = chunk.endswith(b"\r")
        for mark in LINE_END.finditer(chunk, start):
            if len(tail) + mark.start() - start > MAX_EVENT_BYTES:
                raise StreamLimitError("模型返回的数据行过长")
            tail.extend(chunk[start : mark.start()])
            value = line(bytes(tail))
            if value is not None:
                yield value
            tail.clear()
            start = mark.end()
        if len(tail) + len(chunk) - start > MAX_EVENT_BYTES:
            raise StreamLimitError("模型返回的数据行过长")
        tail.extend(chunk[start:])
    if tail:
        line(bytes(tail))
    if (value := line(b"")) is not None:
        yield value
