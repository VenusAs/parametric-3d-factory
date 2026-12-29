"""Atomic local artifact store. Every successful build is an immutable revision."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import sqlite3
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path
from threading import Event

from .config import Settings

ID = re.compile("[a-f0-9]{32}")


class ArtifactMismatch(Exception):
    """A revision manifest or file no longer matches the original build."""


class Store:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.root = settings.data_dir.resolve()
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.parts = self.root / "parts"
        self.parts.mkdir(mode=0o700, exist_ok=True)
        with self.database() as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript("""
                CREATE TABLE IF NOT EXISTS revisions (
                    id TEXT PRIMARY KEY,
                    owner TEXT NOT NULL,
                    title TEXT NOT NULL,
                    kind TEXT NOT NULL,
                    created INTEGER NOT NULL,
                    bytes INTEGER NOT NULL,
                    published INTEGER NOT NULL DEFAULT 0,
                    manifest_sha256 TEXT
                );
                CREATE INDEX IF NOT EXISTS by_owner ON revisions(owner, created DESC);
                CREATE TABLE IF NOT EXISTS failed_builds (
                    owner TEXT NOT NULL,
                    job TEXT NOT NULL,
                    created INTEGER NOT NULL,
                    expires INTEGER NOT NULL,
                    encrypted BLOB NOT NULL,
                    PRIMARY KEY (owner, job)
                );
                CREATE INDEX IF NOT EXISTS failures_by_owner ON failed_builds(owner, created DESC);
                CREATE INDEX IF NOT EXISTS failures_by_expiry ON failed_builds(expires);
            """)
            # Historical stores predate manifest hashing. Never sign old,
            # possibly damaged, bytes on first read.
            db.execute("BEGIN IMMEDIATE")
            db.execute("DELETE FROM failed_builds WHERE expires <= ?", (time.time_ns() // 1_000_000,))
            if "manifest_sha256" not in {row["name"] for row in db.execute("PRAGMA table_info(revisions)")}:
                db.execute("ALTER TABLE revisions ADD COLUMN manifest_sha256 TEXT")
        self.cleanup()

    @contextmanager
    def database(self):
        db = sqlite3.connect(self.root / "factory.sqlite", timeout=10)
        db.row_factory = sqlite3.Row
        try:
            with db:
                yield db
        finally:
            db.close()

    def history(self, owner: str) -> list:
        with self.database() as db:
            rows = db.execute(
                """SELECT id,title,kind,created,published FROM revisions
                WHERE published>0 OR id IN (
                    SELECT id FROM revisions WHERE owner=? AND published=0
                    ORDER BY created DESC, rowid DESC LIMIT ?
                )
                ORDER BY published ASC, created DESC, rowid DESC""",
                (owner, self.settings.max_revisions),
            ).fetchall()
        # The positive rank is an admin ordering detail. Public clients still
        # receive a 0/1 flag, and private work always precedes shared examples.
        return [dict(row) | {"published": int(row["published"] > 0)} for row in rows]

    def _lookup(self, owner: str, revision: str) -> sqlite3.Row:
        if not ID.fullmatch(revision):
            raise FileNotFoundError
        with self.database() as db:
            row = db.execute(
                "SELECT id,manifest_sha256 FROM revisions WHERE id=? AND (owner=? OR published>0)",
                (revision, owner),
            ).fetchone()
        if row is None:
            raise FileNotFoundError
        return row

    def location(self, owner: str, revision: str) -> Path:
        return self.parts / self._lookup(owner, revision)["id"]

    def get(self, owner: str, revision: str) -> dict:
        row = self._lookup(owner, revision)
        path = self.parts / revision / "metadata.json"
        try:
            if not 0 < path.stat().st_size <= 16 << 20:
                raise ArtifactMismatch
            raw = path.read_bytes()
            digest = row["manifest_sha256"]
            if digest and hashlib.sha256(raw).hexdigest() != digest:
                raise ArtifactMismatch
            meta = json.loads(raw)
            if meta["id"] != revision or not isinstance(meta["code"], str):
                raise ArtifactMismatch
            for kind in ("stl", "step"):
                if not re.fullmatch(r"[a-f0-9]{64}", meta["sha256"][kind]):
                    raise ArtifactMismatch
                size = meta["dfm"][f"{kind}_bytes"]
                if type(size) is not int or not 0 < size <= 48 << 20:
                    raise ArtifactMismatch
            return meta
        except (KeyError, TypeError, ValueError, RecursionError) as exc:
            raise ArtifactMismatch from exc

    def verified_bytes(self, owner: str, revision: str, kind: str) -> bytes:
        if kind not in {"stl", "step"}:
            raise ValueError("Unsupported binary format")
        meta = self.get(owner, revision)
        path = self.parts / revision / f"part.{kind}"
        size = meta["dfm"][f"{kind}_bytes"]
        if not 0 < size <= 48 * 1024 * 1024 or path.stat().st_size != size:
            raise ArtifactMismatch
        with path.open("rb") as stream:
            data = stream.read(size + 1)
        if len(data) != size or hashlib.sha256(data).hexdigest() != meta["sha256"][kind]:
            raise ArtifactMismatch
        return data

    def publish(self, revision: str, *additional: str):
        """Replace the ordered showcase as one transaction. Local admin CLI only."""
        choices = () if revision == "none" and not additional else (revision, *additional)
        if len(set(choices)) != len(choices):
            raise ValueError("Each published generation must have a unique id")
        with self.database() as db:
            db.execute("BEGIN IMMEDIATE")
            for item in choices:
                if (
                    not ID.fullmatch(item)
                    or not db.execute(
                        "SELECT 1 FROM revisions WHERE id=? AND kind='generate'", (item,)
                    ).fetchone()
                ):
                    raise ValueError("Select a successful LLM generation id")
            db.execute("UPDATE revisions SET published=0 WHERE published>0")
            db.executemany("UPDATE revisions SET published=? WHERE id=?", enumerate(choices, 1))

    def save(self, owner: str, meta: dict, stl: bytes, step: bytes, cancelled: Event | None = None) -> None:
        revision = meta["id"]
        if not ID.fullmatch(revision):
            raise ValueError("Invalid id")

        meta["sha256"] = {k: hashlib.sha256(raw).hexdigest() for k, raw in (("stl", stl), ("step", step))}
        encoded = json.dumps(meta, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode()
        manifest_hash = hashlib.sha256(encoded).hexdigest()
        total = len(encoded) + len(stl) + len(step)
        target = self.parts / revision
        with tempfile.TemporaryDirectory(dir=self.parts, prefix=".tmp-") as tmp:
            path = Path(tmp)
            for filename, value in (("metadata.json", encoded), ("part.stl", stl), ("part.step", step)):
                with (path / filename).open("xb") as stream:
                    stream.write(value)
                    stream.flush()
                    os.fsync(stream.fileno())
            moved = False
            try:
                with self.database() as db:
                    db.execute("BEGIN IMMEDIATE")
                    if cancelled and cancelled.is_set():
                        raise InterruptedError("Build cancelled before commit")
                    # Evict within the same database transaction. Rollback must keep
                    # the previous versions if space checks or rename fail.
                    expired = self.prune(db, owner, reserve=1)
                    used = db.execute("SELECT COALESCE(SUM(bytes),0) FROM revisions").fetchone()[0]
                    if used + total > self.settings.storage_limit_mb * 1024 * 1024:
                        raise OSError("模型存储空间已达上限，请清理旧版本或提高容量。")
                    db.execute(
                        """INSERT INTO revisions(id,owner,title,kind,created,bytes,manifest_sha256)
                        VALUES(?,?,?,?,?,?,?)""",
                        (
                            revision,
                            owner,
                            meta["spec"]["title"],
                            meta["kind"],
                            meta["created"],
                            total,
                            manifest_hash,
                        ),
                    )
                    path.rename(target)
                    moved = True
                    if cancelled and cancelled.is_set():
                        raise InterruptedError("Build cancelled before commit")
            except BaseException:
                if moved:
                    shutil.rmtree(target, ignore_errors=True)
                raise

        self.drop_files(expired)

    def remove(self, owner: str, revision: str):
        if not ID.fullmatch(revision):
            raise FileNotFoundError
        with self.database() as db:
            changed = db.execute(
                "DELETE FROM revisions WHERE id=? AND owner=? AND published=0", (revision, owner)
            ).rowcount
        if not changed:
            raise FileNotFoundError
        shutil.rmtree(self.parts / revision, ignore_errors=True)

    def prune(self, db: sqlite3.Connection, owner: str | None = None, reserve: int = 0) -> set[str]:
        cutoff = int((time.time() - self.settings.retention_days * 86400) * 1000)
        ids = {
            row[0]
            for row in db.execute("SELECT id FROM revisions WHERE published=0 AND created<?", (cutoff,))
        }
        if owner:
            ids.update(
                row[0]
                for row in db.execute(
                    """SELECT id FROM revisions
                WHERE owner=? AND published=0 ORDER BY created DESC,rowid DESC LIMIT -1 OFFSET ?""",
                    (owner, self.settings.max_revisions - reserve),
                )
            )
        db.executemany("DELETE FROM revisions WHERE id=?", ((i,) for i in ids))
        return ids

    def drop_files(self, ids: set[str]):
        for i in ids:
            if ID.fullmatch(i):
                shutil.rmtree(self.parts / i, ignore_errors=True)

    def cleanup(self):
        with self.database() as db:
            db.execute("BEGIN IMMEDIATE")
            ids = self.prune(db)
        self.drop_files(ids)


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(
        description="Publish verified LLM revisions in order, first ID opens by default. Use 'none' to unpublish."
    )
    parser.add_argument("ids", nargs="+")
    Store(Settings()).publish(*parser.parse_args().ids)
