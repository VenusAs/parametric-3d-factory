"""Local Unix socket protocol. Length-delimited JSON and binary, never pickle."""

from __future__ import annotations

import asyncio
import json
import struct
from contextlib import aclosing
from pathlib import Path

MAX_METADATA = 10 << 20
MAX_BLOB = 48 << 20


def encode(data: dict) -> bytes:
    body = json.dumps(data, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode()
    if not 0 < len(body) <= MAX_METADATA:
        raise ValueError("CAD metadata size limit exceeded")
    return struct.pack("!I", len(body)) + body


def size(header: bytes, limit: int = MAX_METADATA) -> int:
    n = struct.unpack("!I", header)[0]
    if not 0 < n <= limit:
        raise ValueError("Frame out of range")
    return n


class KernelError(Exception):
    def __init__(self, message: str, params: dict | None = None, source: str | None = None):
        super().__init__(message)
        self.params = params
        self.source = source


async def request(path: Path, payload: dict, files: tuple[bytes, ...] = ()):
    writer = None
    try:
        async with asyncio.timeout(100):
            reader, writer = await asyncio.open_unix_connection(str(path))
            writer.write(encode(payload))
            for f in files:
                if len(f) > MAX_BLOB:
                    raise ValueError("File too large")
                writer.write(struct.pack("!I", len(f)) + f)
            await writer.drain()
            while True:
                length = size(await reader.readexactly(4))
                msg = json.loads(await reader.readexactly(length))
                event = msg.get("event")
                if event == "error":
                    raise KernelError(msg["detail"], msg.get("params"), msg.get("source"))
                if event == "result":
                    for kind in msg.pop("files", []):
                        length = size(await reader.readexactly(4), MAX_BLOB)
                        msg[kind] = await reader.readexactly(length)
                    yield msg
                    return
                if event in ("compiled", "progress"):
                    yield msg
                    continue
                raise KernelError("Unexpected CAD engine message")
    except (TimeoutError, asyncio.IncompleteReadError, ConnectionResetError, BrokenPipeError) as exc:
        raise KernelError(
            "CAD worker timed out or exited. Reduce geometry complexity and check memory limits."
        ) from exc
    finally:
        if writer:
            writer.close()


async def ping(path: Path) -> dict:
    async with asyncio.timeout(3), aclosing(request(path, {"op": "ping"})) as events:
        return await anext(events)
