"""Encrypted, session-bound active and pending AiHubMix credentials."""

from __future__ import annotations

import base64
import hmac
import json
import re
import secrets
import sqlite3
import time
from dataclasses import dataclass, field, replace

from cryptography.fernet import Fernet, InvalidToken
from pydantic import SecretStr

from . import model_checks as checks
from .config import Settings
from .store import Store

PENDING_TTL = 7 * 86400


class PendingChanged(Exception):
    """A stale tab must not start a paid job or change a different candidate."""


@dataclass(frozen=True)
class Candidate:
    token: str
    expires: int
    key: SecretStr = field(repr=False)
    verified: tuple[str, ...] = ()


class SessionKeys:
    """Store ciphertext only. Decryption needs both a signed browser session and the server secret."""

    def __init__(self, cfg: Settings, store: Store, signing: bytes):
        self.cfg = cfg
        self.store = store
        self.signing = signing
        self.max_age = max(30, cfg.retention_days) * 86400
        with store.database() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS aihubmix_keys (
                owner TEXT PRIMARY KEY, encrypted BLOB NOT NULL, expires INTEGER NOT NULL
            )""")
            db.execute("""CREATE TABLE IF NOT EXISTS aihubmix_pending (
                owner TEXT PRIMARY KEY, token TEXT NOT NULL, encrypted BLOB NOT NULL,
                expires INTEGER NOT NULL, verified INTEGER NOT NULL CHECK(verified BETWEEN 0 AND 2)
            )""")
            db.execute("DELETE FROM aihubmix_keys WHERE expires <= ?", (int(time.time()),))
            db.execute("DELETE FROM aihubmix_pending WHERE expires <= ?", (int(time.time()),))

    def cipher(self, cookie: str, candidate_id: str | None = None) -> Fernet:
        # The database only contains a hash of the session ID. Never save the cookie here.
        domain = b"factory/aihubmix/v1\0"
        if candidate_id is not None:
            domain = b"factory/aihubmix/pending/v1\0" + candidate_id.encode("ascii") + b"\0"
        material = hmac.digest(self.signing, domain + cookie.encode("ascii"), "sha256")
        return Fernet(base64.urlsafe_b64encode(material))

    def pending_info(self, owner: str) -> dict | None:
        """Status reads never decrypt the candidate or disclose a key prefix."""
        with self.store.database() as db:
            row = db.execute(
                "SELECT token AS id, expires, verified FROM aihubmix_pending WHERE owner=?", (owner,)
            ).fetchone()
            if row and row["expires"] <= int(time.time()):
                db.execute("DELETE FROM aihubmix_pending WHERE expires<=?", (int(time.time()),))
                return None
            return dict(row) if row else None

    def _read(self, db: sqlite3.Connection, owner: str, cookie: str, token: str) -> Candidate:
        row = db.execute(
            "SELECT encrypted, expires, verified FROM aihubmix_pending WHERE owner=? AND token=? AND expires>?",
            (owner, token, int(time.time())),
        ).fetchone()
        if row is None:
            raise PendingChanged
        try:
            data = json.loads(self.cipher(cookie, token).decrypt(bytes(row["encrypted"])))
            parts = data["parts"]
            if (
                data["expires"] != row["expires"]
                or not isinstance(parts, list)
                or len(parts) != row["verified"]
                or not all(re.fullmatch(r"[a-f0-9]{32}", part) for part in parts)
                or not re.fullmatch(r"[!-~]{12,512}", data["key"])
            ):
                raise PendingChanged
            return Candidate(token, row["expires"], SecretStr(data["key"]), tuple(parts))
        except (InvalidToken, ValueError, KeyError, TypeError) as exc:
            raise PendingChanged from exc

    def resume(self, owner: str, cookie: str, token: str) -> Candidate:
        with self.store.database() as db:
            return self._read(db, owner, cookie, token)

    def _write(self, db: sqlite3.Connection, owner: str, cookie: str, item: Candidate) -> Candidate:
        data = {"key": item.key.get_secret_value(), "parts": item.verified, "expires": item.expires}
        sealed = self.cipher(cookie, item.token).encrypt(json.dumps(data).encode("ascii"))
        db.execute(
            """INSERT OR REPLACE INTO aihubmix_pending(owner,token,encrypted,expires,verified)
               VALUES(?,?,?,?,?)""",
            (owner, item.token, sealed, item.expires, len(item.verified)),
        )
        if self._read(db, owner, cookie, item.token) != item:
            raise PendingChanged
        return item

    def stage(
        self, owner: str, cookie: str, key: SecretStr, previous: str | None, receipt: str | None = None
    ) -> Candidate:
        now = int(time.time())
        with self.store.database() as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("DELETE FROM aihubmix_pending WHERE expires<=?", (now,))
            row = db.execute("SELECT token FROM aihubmix_pending WHERE owner=?", (owner,)).fetchone()
            if (row["token"] if row else None) != previous:
                raise PendingChanged
            item = Candidate(receipt or secrets.token_hex(16), now + PENDING_TTL, key)
            return self._write(db, owner, cookie, item)

    def checkpoint(self, owner: str, cookie: str, item: Candidate, part_id: str) -> Candidate:
        with self.store.database() as db:
            db.execute("BEGIN IMMEDIATE")
            if len(item.verified) >= 2 or self._read(db, owner, cookie, item.token) != item:
                raise PendingChanged
            return self._write(db, owner, cookie, replace(item, verified=(*item.verified, part_id)))

    def discard(self, owner: str, token: str) -> None:
        with self.store.database() as db:
            result = db.execute("DELETE FROM aihubmix_pending WHERE owner=? AND token=?", (owner, token))
            if not result.rowcount:
                raise PendingChanged

    def load(self, owner: str, cookie: str) -> tuple[Settings, str]:
        if self.cfg.llm_routing != "aihubmix":
            return self.cfg, "environment" if self.cfg.configured else "none"
        with self.store.database() as db:
            row = db.execute(
                "SELECT encrypted FROM aihubmix_keys WHERE owner=? AND expires>?", (owner, int(time.time()))
            ).fetchone()
        if row is None:
            return self.cfg, "environment" if self.cfg.configured else "none"
        try:
            key = self.cipher(cookie).decrypt(bytes(row["encrypted"])).decode("ascii")
        except (InvalidToken, ValueError, TypeError):
            # Never bill an environment key when the selected personal key cannot be read.
            return self.cfg.model_copy(update={"aihubmix_api_key": SecretStr("")}), "unavailable"
        return self.cfg.model_copy(update={"aihubmix_api_key": SecretStr(key)}), "session"

    def save(self, owner: str, cookie: str, key: SecretStr, candidate: Candidate | None = None) -> None:
        cipher = self.cipher(cookie)
        plain = key.get_secret_value().encode("ascii")
        encrypted = cipher.encrypt(plain)
        now = int(time.time())
        with self.store.database() as db:
            db.execute("BEGIN IMMEDIATE")
            if candidate is not None:
                if (
                    len(candidate.verified) != 2
                    or candidate.key != key
                    or self._read(db, owner, cookie, candidate.token) != candidate
                ):
                    raise PendingChanged
                db.execute("DELETE FROM aihubmix_pending WHERE owner=?", (owner,))
            db.execute("DELETE FROM aihubmix_keys WHERE expires<=?", (now,))
            db.execute(
                "INSERT OR REPLACE INTO aihubmix_keys(owner,encrypted,expires) VALUES(?,?,?)",
                (owner, encrypted, now + self.max_age),
            )
            stored = db.execute("SELECT encrypted FROM aihubmix_keys WHERE owner=?", (owner,)).fetchone()
            if not stored or not hmac.compare_digest(plain, cipher.decrypt(stored["encrypted"])):
                raise checks.CheckFailed("密钥回读失败，未更改原配置。")

    def forget(self, owner: str):
        with self.store.database() as db:
            db.execute("DELETE FROM aihubmix_keys WHERE owner=?", (owner,))
            db.execute("DELETE FROM aihubmix_pending WHERE owner=?", (owner,))
