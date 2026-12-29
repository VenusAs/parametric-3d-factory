"""Real SQLite, browser sessions and CAD. No request in this suite can reach a provider."""

import asyncio
import secrets
import sqlite3

import pytest
from pydantic import SecretStr

from app import model_checks as checks
from app.connections import Run
from app.main import create_app
from app.session_keys import PendingChanged
from tests.test_connections import browser, hub, identity
from tests.test_geometry import complete


async def settings(client, action, previous=None, **values):
    return await client.post("/api/connection", json={"action": action, "previous": previous, **values})


async def state(client):
    response = await client.get("/api/connection")
    assert response.is_success and "no-store" in response.headers["cache-control"]
    return response.json()


async def test_failure_survives_restart_without_reentry_or_cross_session_exposure(tmp_path, caplog):
    # A missing Unix socket fails before any HTTP model request can be made.
    cfg = hub(tmp_path / "unavailable.sock", tmp_path)
    key = secrets.token_urlsafe(38)
    app = create_app(cfg)
    async with app.router.lifespan_context(app), browser(app) as a, browser(app) as b:
        for http in (a, b):
            await http.get("/api/bootstrap")
        user, cookie = identity(a)
        start = await settings(a, "configure", api_key=key, retain=True)
        assert start.status_code == 202 and key not in start.text
        pending = start.json()["candidate"]
        assert set(pending) == {"id", "expires", "verified"} and pending["verified"] == 0
        await asyncio.gather(*app.state.connections.tasks.values())
        failed = await state(a)
        assert failed["source"] == "none" and failed["model"] is None
        assert failed["candidate"] == pending and failed["check"]["status"] == "failed"
        assert failed["check"]["calls"] == 0
        assert (await state(b))["candidate"] is None
        assert (await settings(b, "resume", candidate_id=pending["id"])).status_code == 409
        assert (await settings(b, "discard", candidate_id=pending["id"])).status_code == 409
        keys = app.state.connections.keys
        with pytest.raises(PendingChanged):
            keys.resume(user, identity(b)[1], pending["id"])
        assert keys.resume(user, cookie, pending["id"]).key.get_secret_value() == key
        assert not keys.load(user, cookie)[0].configured
    app = create_app(cfg)
    async with app.router.lifespan_context(app), browser(app, cookie) as a:
        current = await state(a)
        assert current["check"] is None and current["candidate"] == pending
        assert not app.state.connections.tasks
        resumed = await settings(a, "resume", candidate_id=pending["id"])
        assert resumed.status_code == 202 and key not in resumed.text
        await asyncio.gather(*app.state.connections.tasks.values())
        failed = await state(a)
        assert failed["check"]["status"] == "failed" and failed["candidate"] == pending
        cleared = await settings(a, "discard", failed["check"]["id"], candidate_id=pending["id"])
        assert cleared.is_success and cleared.json()["candidate"] is None
        assert (await settings(a, "resume", candidate_id=pending["id"])).status_code == 409
    assert key not in caplog.text and cookie not in caplog.text
    for path in tmp_path.rglob("*"):
        if path.is_file():
            assert key.encode() not in path.read_bytes() and cookie.encode() not in path.read_bytes()


async def test_candidate_compare_and_swap_no_automatic_submission_and_no_fallback(cad, tmp_path):
    app = create_app(hub(cad, tmp_path))
    old, new, alternative = (secrets.token_urlsafe(32) for _ in range(3))
    async with app.router.lifespan_context(app), browser(app) as a:
        await a.get("/api/bootstrap")
        user, cookie = identity(a)
        keys = app.state.connections.keys
        keys.save(user, cookie, SecretStr(old))
        res = await asyncio.gather(*(settings(a, "stage", api_key=new) for _ in range(4)))
        assert sorted(r.status_code for r in res) == [200, 409, 409, 409]
        first = (await state(a))["candidate"]["id"]
        assert keys.resume(user, cookie, first).key == SecretStr(new)
        assert not app.state.connections.runs and not app.state.connections.tasks
        replacement = await settings(a, "stage", candidate_id=first, api_key=alternative)
        second = replacement.json()["candidate"]["id"]
        assert first != second and replacement.json()["source"] == "session"
        assert keys.resume(user, cookie, second).key == SecretStr(alternative)
        for action in ("resume", "discard", "restart", "forget"):
            assert (await settings(a, action, candidate_id=first)).status_code == 409
        assert (await settings(a, "retest")).status_code == 409
        assert (await settings(a, "resume", candidate_id=second, api_key=old)).status_code == 422
        async with app.state.ai, app.state.ai:
            attempts = await asyncio.gather(*(settings(a, "resume", candidate_id=second) for _ in range(3)))
            assert sorted(r.status_code for r in attempts) == [202, 409, 409]
            run = next(r for r in attempts if r.status_code == 202).json()["check"]
            end = await settings(a, "cancel", run["id"])
            assert end.json()["check"]["status"] == "cancelled" and end.json()["check"]["calls"] == 0
            assert end.json()["candidate"]["id"] == second
        assert keys.load(user, cookie)[0].aihubmix_api_key == SecretStr(old)
        removed = await settings(a, "forget", run["id"], candidate_id=second)
        assert removed.is_success and removed.json()["candidate"] is None
        assert keys.load(user, cookie)[1] == "none"


async def test_receipt_identifies_only_the_acknowledged_write(cad, tmp_path):
    app = create_app(hub(cad, tmp_path))
    first, second = secrets.token_hex(16), secrets.token_hex(16)
    key = secrets.token_urlsafe(32)
    async with app.router.lifespan_context(app), browser(app) as client, browser(app) as other:
        for session in (client, other):
            await session.get("/api/bootstrap")
        invalid = await settings(client, "stage", api_key=first, next_candidate_id=first)
        assert invalid.status_code == 422 and first not in invalid.text
        result = await settings(client, "stage", api_key=key, next_candidate_id=first)
        assert result.status_code == 200 and result.json()["candidate"]["id"] == first
        assert key not in result.text and (await state(client))["candidate"]["id"] == first
        assert (await state(other))["candidate"] is None
        assert (await settings(other, "resume", candidate_id=first)).status_code == 409
        assert (
            await settings(client, "resume", candidate_id=first, next_candidate_id=second)
        ).status_code == 422
        conflict = await settings(client, "stage", api_key=key, next_candidate_id=second)
        assert conflict.status_code == 409 and (await state(client))["candidate"]["id"] != second
        same = await settings(client, "stage", api_key=key, candidate_id=first, next_candidate_id=first)
        assert same.status_code == 422
        assert not app.state.connections.tasks and not app.state.connections.runs


async def test_expired_or_corrupt_pending_key_never_charges_an_active_key(cad, tmp_path):
    app = create_app(hub(cad, tmp_path, aihubmix_api_key=secrets.token_urlsafe(30)))
    async with app.router.lifespan_context(app), browser(app) as a:
        await a.get("/api/bootstrap")
        user, cookie = identity(a)
        keys = app.state.connections.keys
        saved = keys.stage(user, cookie, SecretStr(secrets.token_urlsafe(36)), None)
        with keys.store.database() as db:
            db.execute("UPDATE aihubmix_pending SET encrypted=randomblob(90) WHERE owner=?", (user,))
        assert (await settings(a, "resume", candidate_id=saved.token)).status_code == 409
        with keys.store.database() as db:
            db.execute("UPDATE aihubmix_pending SET expires=0 WHERE owner=?", (user,))
        assert (await state(a))["candidate"] is None
        assert (await settings(a, "resume", candidate_id=saved.token)).status_code == 409
        assert not app.state.connections.tasks and keys.load(user, cookie)[1] == "environment"


async def test_restoring_real_local_geometry_cannot_bypass_cloud_verification(cad, tmp_path):
    app = create_app(hub(cad, tmp_path))
    async with app.router.lifespan_context(app), browser(app) as http:
        await http.get("/api/bootstrap")
        user, cookie = identity(http)
        manager = app.state.connections
        local = await settings(http, "local")
        await asyncio.gather(*manager.tasks.values())
        result = (await state(http))["check"]
        assert result["status"] == "passed"
        uid = result["outputs"][0]["id"]
        keys = manager.keys
        pending = keys.stage(user, cookie, SecretStr(secrets.token_urlsafe(30)), None)
        # Try linking an actual local-only part. Every restored artifact must
        # still prove the expected model calls before it can count.
        linked = keys.checkpoint(user, cookie, pending, uid)
        with pytest.raises(PendingChanged):
            keys.checkpoint(user, cookie, pending, uid)
        with pytest.raises(PendingChanged):
            keys.save(user, cookie, linked.key, linked)
        run = Run("live")
        with pytest.raises(checks.CheckFailed, match="无法复核"):
            await manager.restore(user, run, uid, repair=False)
        assert not run.outputs and run.reused_calls == 0
        async with app.state.ai, app.state.ai:
            res = await settings(http, "resume", local.json()["check"]["id"], candidate_id=linked.token)
            assert res.status_code == 202
            async with asyncio.timeout(10):
                await asyncio.gather(*manager.tasks.values())
            final = await state(http)
            assert final["source"] == "none" and final["candidate"]["verified"] == 1
            assert final["check"]["status"] == "failed" and final["check"]["calls"] == 0
            restart = await settings(http, "restart", final["check"]["id"], candidate_id=linked.token)
            assert restart.json()["candidate"]["verified"] == 0
            assert restart.json()["candidate"]["id"] != linked.token
            assert (await settings(http, "cancel", restart.json()["check"]["id"])).is_success
        assert not keys.load(user, cookie)[0].configured


async def test_queued_key_is_saved_even_when_generation_quota_is_insufficient(cad, tmp_path):
    app = create_app(hub(cad, tmp_path, max_generations_per_hour=1))
    async with app.router.lifespan_context(app), browser(app) as client:
        await client.get("/api/bootstrap")
        key = secrets.token_urlsafe(32)
        result = await settings(client, "configure", api_key=key, retain=True)
        assert result.status_code == 429 and key not in result.text
        info = await state(client)
        assert info["candidate"] is not None and info["check"] is None and not info["model"]
        assert not app.state.connections.tasks
        # A manual design still runs independently of the unverified key.
        part = await complete(client, mode="code", code=checks.LOCAL_WASHER)
        assert part["llm_calls"] == 0


async def test_promotion_rolls_back_both_rows_on_sqlite_failure(cad, tmp_path):
    """Exercise the storage transaction in isolation, without claiming any cloud check passed."""
    cfg = hub(cad, tmp_path)
    app = create_app(cfg)
    old, new = (SecretStr(secrets.token_urlsafe(32)) for _ in range(2))
    async with app.router.lifespan_context(app), browser(app) as client:
        await client.get("/api/bootstrap")
        owner, cookie = identity(client)
        keys = app.state.connections.keys
        keys.save(owner, cookie, old)
        item = keys.stage(owner, cookie, new, None)
        for program in (checks.LOCAL_WASHER, checks.BAD_FILLET.replace("fillet(50)", "fillet(1)")):
            part = await complete(client, mode="code", code=program)
            assert not part["llm_calls"]
            checks.verify_geometry(part)
            item = keys.checkpoint(owner, cookie, item, part["id"])
        with pytest.raises(PendingChanged):
            keys.save(owner, cookie, old, item)
        with keys.store.database() as db:
            db.execute("""CREATE TRIGGER block_save BEFORE INSERT ON aihubmix_keys
                          BEGIN SELECT RAISE(ABORT, 'cannot insert'); END""")
        with pytest.raises(sqlite3.IntegrityError, match="cannot insert"):
            keys.save(owner, cookie, new, item)
        assert keys.load(owner, cookie)[0].aihubmix_api_key == old
        assert keys.resume(owner, cookie, item.token) == item
        assert (await state(client))["check"] is None
        with keys.store.database() as db:
            db.execute("DROP TRIGGER block_save")
    app = create_app(cfg)
    async with app.router.lifespan_context(app), browser(app, cookie) as client:
        keys = app.state.connections.keys
        restored = keys.resume(owner, cookie, item.token)
        assert restored == item and len(restored.verified) == 2
        keys.save(owner, cookie, new, restored)
        assert keys.load(owner, cookie)[0].aihubmix_api_key == new
        assert keys.pending_info(owner) is None
        assert (await state(client))["check"] is None
        with pytest.raises(PendingChanged):
            keys.save(owner, cookie, new, restored)
