"""Retry policy for all model calls. No model text is cached."""

import math
import random
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime

RETRYABLE = frozenset({408, 409, 425, 429, 500, 502, 503, 504, 507, 508, 520, 521, 522, 523, 524, 529})
MAX_SERVER_WAIT = 300


def retry_delay(header: str | None, attempt: int) -> float:
    """Return delay in seconds. Callers stop if the requested wait exceeds their budget."""
    delay = 0.0
    if header:
        try:
            delay = float(header)
        except ValueError:
            try:
                timestamp = parsedate_to_datetime(header)
                if timestamp.tzinfo is None:
                    timestamp = timestamp.replace(tzinfo=UTC)
                delay = (timestamp - datetime.now(UTC)).total_seconds()
            except (TypeError, ValueError, OverflowError, IndexError):
                pass
    base = min(30.0, 1.2 * (2**attempt))
    return max(min(30.0, base + random.uniform(0, 0.6)), delay if math.isfinite(delay) else 0)
