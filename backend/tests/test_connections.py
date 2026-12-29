"""Real session, persistence, model authorization boundary and CAD tests, with no inference stubs."""

import asyncio
import hashlib
import secrets
from contextlib import asynccontextmanager

import httpx
from pydantic import SecretStr

from app.config import Settings
from app.connections import ConnectionRequest
from app.main import COOKIE, create_app
from app.model_checks import verify_binary, verify_geometry, verify_washer
from tests.test_geometry import complete

HEADERS = {"Sec-Fetch-Site": "same-origin", "X-Factory-Action": "connection"}


def hub(cad, tmp_path, **kwargs):
    return Settings(
        _env_file=None,
        llm_routing="aihubmix",
        aihubmix_api_key=kwargs.pop("aihubmix_api_key", ""),
        planner_model="gpt-6.3-astra",
        worker_model="claude-opus-5-6",
        kernel_socket=cad,
        llm_concurrency=2,
        data_dir=tmp_path,
        secure_cookies=False,
        factory_password=kwargs.pop("factory_password", ""),
        **kwargs,
    )


@asynccontextmanager
async def browser(app, cookie=None):
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://factory", headers=HEADERS
    ) as client:
        if cookie:
            client.cookies.set(COOKIE, cookie)
        yield client


def identity(client):
    raw = client.cookies[COOKIE]
    return hashlib.sha256(raw.split(".")[0].encode()).hexdigest(), raw


async def test_key_access_requires_login_same_origin_and_safe_body(cad, tmp_path):
    app = create_app(hub(cad, tmp_path, factory_password="studio-secret"))
    async with app.router.lifespan_context(app), browser(app) as http:
        body = {"action": "local", "previous": None}
        assert (await http.get("/api/connection")).status_code == 401
        assert (await http.post("/api/connection", json=body)).status_code == 401
        assert (await http.post("/api/login", json={"password": "studio-secret"})).is_success
        for headers in (
            {"Sec-Fetch-Site": "cross-site"},
            {"Sec-Fetch-Site": "same-site"},
            {"X-Factory-Action": ""},
        ):
            assert (await http.post("/api/connection", json=body, headers=headers)).status_code == 403
        sentinel = secrets.token_urlsafe(36)
        for value in ("", "     ", "tiny", sentinel + " no space", sentinel + "\nInjected", "x" * 513):
            result = await http.post(
                "/api/connection", json={"action": "configure", "api_key": value, "previous": None}
            )
            assert result.status_code == 422 and sentinel not in result.text
        for extra in ({"base_url": "http://localhost"}, {"api_key": sentinel}, {"model": sentinel}):
            result = await http.post("/api/connection", json=body | extra)
            assert result.status_code == 422 and sentinel not in result.text
        assert (await http.post("/api/connection", json=body | {"action": "retest"})).status_code == 422
        assert (await http.post("/api/connection", json=body | {"action": "configure"})).status_code == 422
        assert not app.state.connections.tasks and not app.state.connections.runs


async def test_session_secret_reload_restart_removal_and_isolation(cad, tmp_path, caplog):
    # Check storage and service configuration with an ephemeral local secret. No provider call is made.
    cfg = hub(cad, tmp_path)
    secret = secrets.token_urlsafe(36)
    req = ConnectionRequest(action="configure", previous=None, api_key="  " + secret + " ")
    assert secret not in repr(req) and req.api_key.get_secret_value() == secret
    app = create_app(cfg)
    async with app.router.lifespan_context(app), browser(app) as a, browser(app) as b:
        for client in (a, b):
            await client.get("/api/bootstrap")
            assert (await client.get("/api/connection")).json()["source"] == "none"
        user, cookie = identity(a)
        keys = app.state.connections.keys
        keys.save(user, cookie, req.api_key)
        assert keys.load(user, cookie)[0].target("worker").key == req.api_key
        assert keys.load(user, identity(b)[1])[1] == "unavailable"
        assert not cfg.configured and not (await b.get("/api/health")).json()["llm_configured"]
        assert (await b.get("/api/connection")).json()["source"] == "none"
        assert (await a.get("/api/health")).json()["llm_configured"]
        for path in ("health", "bootstrap", "connection", "parts"):
            res = await a.get("/api/" + path)
            assert secret not in res.text and cookie not in res.text
        assert (await a.get("/api/connection")).json()["source"] == "session"
    for path in tmp_path.rglob("*"):
        if path.is_file():
            assert secret.encode() not in path.read_bytes() and cookie.encode() not in path.read_bytes()
    app = create_app(cfg)
    async with app.router.lifespan_context(app), browser(app, cookie) as a:
        keys = app.state.connections.keys
        prior, source = keys.load(user, cookie)
        assert source == "session" and prior.aihubmix_api_key == req.api_key
        next_key = SecretStr(secrets.token_urlsafe(36))
        keys.save(user, cookie, next_key)
        assert (
            keys.load(user, cookie)[0].aihubmix_api_key == next_key
            and prior.aihubmix_api_key == req.api_key
        )
        assert (await a.get("/api/bootstrap")).json()["model"] == prior.model_summary
        removed = await a.post("/api/connection", json={"action": "forget", "previous": None})
        assert removed.json()["source"] == "none" and removed.json()["model"] is None
        assert not (await a.get("/api/health")).json()["llm_configured"]
    assert secret not in caplog.text


async def test_session_key_precedence_expiry_and_retest_are_private(cad, tmp_path):
    server = SecretStr(secrets.token_urlsafe(36))
    personal = SecretStr(secrets.token_urlsafe(36))
    app = create_app(hub(cad, tmp_path, aihubmix_api_key=server))
    async with app.router.lifespan_context(app), browser(app) as a, browser(app) as b:
        for client in (a, b):
            await client.get("/api/bootstrap")
        keys = app.state.connections.keys
        user, cookie = identity(a)
        keys.save(user, cookie, personal)
        cfg, source = keys.load(user, cookie)
        assert source == "session" and cfg.target("planner").key == cfg.target("worker").key == personal
        assert keys.load(*identity(b))[0].target("planner").key == server
        # Retest must pick the saved credential. Stop in the queue, before any outbound request.
        async with app.state.ai, app.state.ai:
            start = await a.post("/api/connection", json={"action": "retest", "previous": None})
            assert start.status_code == 202 and start.json()["source"] == "session"
            task_id = start.json()["check"]["id"]
            assert (await b.get("/api/connection")).json()["check"] is None
            for client, previous in ((a, None), (b, task_id)):
                res = await client.post("/api/connection", json={"action": "cancel", "previous": previous})
                assert res.status_code == 409
            end = await a.post("/api/connection", json={"action": "cancel", "previous": task_id})
            assert end.json()["check"]["status"] == "cancelled" and end.json()["check"]["calls"] == 0
        with keys.store.database() as db:
            db.execute("UPDATE aihubmix_keys SET expires=0 WHERE owner=?", (user,))
        assert (await a.get("/api/connection")).json()["source"] == "environment"
        assert keys.load(user, cookie)[0].target("worker").key == server
        assert cfg.target("worker").key == personal


async def test_local_connection_uses_real_cad_downloads_without_design_changes(cad, tmp_path, coupon):
    app = create_app(hub(cad, tmp_path))
    async with app.router.lifespan_context(app), browser(app) as client, browser(app) as other:
        await client.get("/api/bootstrap")
        await other.get("/api/bootstrap")
        initial = await complete(client, mode="code", code=coupon)
        body = {"action": "local", "previous": None}
        requests = await asyncio.gather(*(client.post("/api/connection", json=body) for _ in range(3)))
        assert sorted(r.status_code for r in requests) == [202, 409, 409]
        run = next(r for r in requests if r.status_code == 202).json()["check"]
        assert run["status"] == "running"
        assert (await other.get("/api/connection")).json()["check"] is None
        async with asyncio.timeout(60):
            while True:
                response = await client.get("/api/connection")
                assert "no-store" in response.headers["cache-control"]
                info = response.json()
                if info["check"]["status"] != "running":
                    break
                await asyncio.sleep(0.05)
        record = info["check"]
        assert info["source"] == "none" and info["model"] is None
        assert record["id"] == run["id"] and record["status"] == "passed", record
        assert record["kind"] == "local" and record["calls"] == record["repairs"] == 0
        (sample,) = record["outputs"]
        assert sample["models"] == [] and sample["dimensions"] == [32, 32, 4]
        uid = sample["id"]
        part = app.state.store.get("check:" + identity(client)[0], uid)
        verify_geometry(part)
        verify_washer(part)
        for kind in ("step", "stl"):
            url = f"/api/connection/{uid}/file/{kind}"
            data = await client.get(url)
            verify_binary(part, kind, data.content)
            assert (await other.get(url)).status_code == 404
            assert (await client.get(f"/api/parts/{uid}/file/{kind}")).status_code == 404
        assert (await client.get("/api/bootstrap")).json()["part"]["id"] == initial["id"]
        assert (await client.post("/api/connection", json=body)).status_code == 409


async def test_cancelling_a_real_pending_reload_never_replaces_working_key(cad, tmp_path):
    app = create_app(hub(cad, tmp_path))
    async with app.router.lifespan_context(app), browser(app) as client:
        await client.get("/api/bootstrap")
        user, cookie = identity(client)
        old = SecretStr(secrets.token_urlsafe(30))
        app.state.connections.keys.save(user, cookie, old)
        new = secrets.token_urlsafe(30)
        # Hold both concurrency permits: no test credential can be transmitted.
        async with app.state.ai, app.state.ai:
            r = await client.post(
                "/api/connection", json={"action": "configure", "previous": None, "api_key": new}
            )
            assert r.status_code == 202 and new not in r.text
            async with asyncio.timeout(10):
                while True:
                    info = (await client.get("/api/connection")).json()["check"]
                    if info["stage"] == "planner":
                        break
                    assert info["status"] == "running"
                    await asyncio.sleep(0.01)
            cancelled = await client.post(
                "/api/connection", json={"action": "cancel", "previous": r.json()["check"]["id"]}
            )
            assert cancelled.json()["check"]["status"] == "cancelled" and new not in cancelled.text
            assert cancelled.json()["check"]["calls"] == 0
            assert app.state.connections.keys.load(user, cookie)[0].aihubmix_api_key == old
        assert not app.state.connections.tasks
        assert (await client.get("/api/parts")).json() == []


async def test_real_unavailable_kernel_does_not_store_incoming_key(tmp_path):
    app = create_app(hub(tmp_path / "missing.sock", tmp_path))
    async with app.router.lifespan_context(app), browser(app) as client:
        await client.get("/api/bootstrap")
        sentinel = secrets.token_urlsafe(30)
        r = await client.post(
            "/api/connection", json={"action": "configure", "api_key": sentinel, "previous": None}
        )
        assert r.status_code == 202
        async with asyncio.timeout(8):
            await asyncio.gather(*app.state.connections.tasks.values())
        status = await client.get("/api/connection")
        state = status.json()
        assert sentinel not in status.text and state["source"] == "none"
        assert state["check"]["status"] == "failed" and state["check"]["calls"] == 0
        assert "内核" in state["check"]["detail"]
