"""Private, short-lived failed drafts, separate from exportable revisions."""

from __future__ import annotations

import base64
import hmac
import json
import time

from cryptography.fernet import Fernet, InvalidToken

from .store import Store

MAX_DRAFTS = 5
MAX_DAYS = 7
MAX_CIPHERTEXT = 512 * 1024


class FailureStore:
    def __init__(self, store: Store, owner: str, signing: bytes, cookie: str):
        self.store = store
        self.owner = owner
        # Domain separation from login signing and the connection vault.
        key = hmac.digest(signing, b"factory/failed-build/v1\0" + cookie.encode("ascii"), "sha256")
        self.cipher = Fernet(base64.urlsafe_b64encode(key))

    def save(self, draft: dict) -> None:
        now = time.time_ns() // 1_000_000
        expires = now + min(self.store.settings.retention_days, MAX_DAYS) * 86_400_000
        record = {**draft, "created": now, "expires": expires}
        data = json.dumps(record, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
        encrypted = self.cipher.encrypt(data.encode())
        if len(encrypted) > MAX_CIPHERTEXT:
            raise ValueError("Failure record too large")
        budget = min(32 << 20, (self.store.settings.storage_limit_mb << 20) // 10)
        with self.store.database() as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("DELETE FROM failed_builds WHERE expires <= ?", (now,))
            db.execute(
                "INSERT INTO failed_builds(owner,job,created,expires,encrypted) VALUES(?,?,?,?,?)",
                (self.owner, draft["job_id"], now, expires, encrypted),
            )
            db.execute(
                """DELETE FROM failed_builds WHERE rowid IN (
                    SELECT rowid FROM failed_builds WHERE owner=?
                    ORDER BY created DESC, rowid DESC LIMIT -1 OFFSET ?
                )""",
                (self.owner, MAX_DRAFTS),
            )
            # A burst of bad submissions must never evict validated models.
            db.execute(
                """DELETE FROM failed_builds WHERE rowid IN (
                    SELECT id FROM (
                        SELECT rowid AS id,
                               sum(length(encrypted)) OVER (ORDER BY rowid DESC) AS bytes
                        FROM failed_builds
                    ) WHERE bytes > ?
                )""",
                (budget,),
            )

    def read(self, job: str | None = None) -> list[dict]:
        with self.store.database() as db:
            rows = db.execute(
                """SELECT job,created,expires,encrypted FROM failed_builds
                WHERE owner=? AND expires>? AND (? IS NULL OR job=?) AND length(encrypted)<=?
                ORDER BY created DESC, rowid DESC LIMIT ?""",
                (self.owner, time.time_ns() // 1_000_000, job, job, MAX_CIPHERTEXT, MAX_DRAFTS),
            ).fetchall()
        result = []
        for row in rows:
            try:
                draft = json.loads(self.cipher.decrypt(bytes(row["encrypted"])))
                if (draft["job_id"], draft["created"], draft["expires"]) != (
                    row["job"],
                    row["created"],
                    row["expires"],
                ):
                    continue
                if job is None:
                    # List responses do not carry scripts, prompts or tracebacks.
                    draft = {
                        k: draft[k] for k in ("job_id", "created", "expires", "mode", "index", "reason")
                    }
                result.append(draft)
            except (InvalidToken, ValueError, KeyError, TypeError):
                continue
        return result

    def get(self, job: str) -> dict:
        matches = self.read(job)
        if not matches:
            raise FileNotFoundError
        return matches[0]

    def remove(self, job: str) -> None:
        with self.store.database() as db:
            deleted = db.execute(
                "DELETE FROM failed_builds WHERE owner=? AND job=?",
                (self.owner, job),
            )
            if not deleted.rowcount:
                raise FileNotFoundError
