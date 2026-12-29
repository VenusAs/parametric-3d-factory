"""Exercise the real API and encrypted store. No provider, DNS or cloud credential is needed."""

import asyncio
import json
import secrets
import sqlite3
from pathlib import Path

import httpx
import pytest
from pydantic import SecretStr, ValidationError

from app import gateway, provider
from app.config import (
    AIHUBMIX_URL,
    ANTHROPIC_URL,
    OPENAI_URL,
    OPENROUTER_URL,
    PLANNER,
    PRESETS,
    WORKER,
    SessionProviderConfig,
)
from app.main import create_app
from tests.test_connections import browser, identity

URL = "/api/connection"
CUSTOM = "http://127.0.0.1:4010/v1"


def token():
    return secrets.token_hex(24)


def draft(name: str):
    if name == "direct":
        return {"provider": name, "openai_api_key": token(), "anthropic_api_key": token()}
    values = {"provider": name, "api_key": token()}
    if name == "custom":
        values["base_url"] = CUSTOM
    return values


async def submit(client, config=None, *, action="save", revision=None, **kwargs):
    body = {"action": action, "previous": None, "revision": revision, **kwargs}
    if config is not None:
        body["config"] = config
    return await client.post(URL, json=body)


def ok(request):
    model = json.loads(request.content)["model"]
    if request.url.path.endswith("/messages"):
        return httpx.Response(
            200,
            json={"model": model, "content": [{"type": "text", "text": "OK"}], "stop_reason": "end_turn"},
        )
    return httpx.Response(
        200, json={"model": model, "choices": [{"message": {"content": "OK"}, "finish_reason": "stop"}]}
    )


@pytest.mark.parametrize(
    ("name", "routing", "planner", "worker", "address"),
    [
        ("aihubmix", "aihubmix", PLANNER, WORKER, AIHUBMIX_URL),
        ("openrouter", "gateway", "openai/gpt-6.3-astra", "anthropic/claude-opus-5.6", OPENROUTER_URL),
        ("direct", "direct", PLANNER, WORKER, OPENAI_URL),
        ("custom", "gateway", PLANNER, WORKER, CUSTOM),
    ],
)
async def test_direct_save_encrypted_reload_and_clear(
    configuration, monkeypatch, name, routing, planner, worker, address, caplog
):
    def no_upstream(*args, **kwargs):
        pytest.fail("Direct save must not contact a provider")

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", no_upstream)
    env_secret = token()
    cfg = configuration.model_copy(update={"llm_api_key": SecretStr(env_secret), "llm_model": "local-test"})
    app = create_app(cfg)
    secret_input = draft(name)
    keys = [v for k, v in secret_input.items() if k.endswith("_key")]
    async with app.router.lifespan_context(app), browser(app) as a, browser(app) as b:
        for client in (a, b):
            await client.get("/api/bootstrap")
        owner, cookie = identity(a)
        assert (await a.get(URL)).json()["source"] == "environment"
        response = await submit(a, secret_input)
        assert response.status_code == 200
        data = response.json()
        assert data["presets"] == PRESETS
        profile = data["config"]
        assert data["source"] == "session" and not profile["checked"]
        assert profile["provider"] == name and profile["routing"] == routing
        assert profile["base_url"] == address
        assert profile["worker_url"] == (ANTHROPIC_URL if name == "direct" else address)
        assert profile["planner_model"] == planner and profile["worker_model"] == worker
        assert profile["has_key"] and profile["has_openai_key"] == profile["has_anthropic_key"] == (
            name == "direct"
        )
        assert data["model"] == f"{planner} → {worker}"
        boot = await a.get("/api/bootstrap")
        assert boot.json()["routing"] == data["routing"] and boot.json()["model"] == data["model"]
        health = (await a.get("/api/health")).json()
        assert health["llm_configured"] and health["llm_routing"] == routing
        other = (await b.get(URL)).json()
        assert other["source"] == "environment" and other["model"] == "local-test"
        loaded, source = app.state.connections.keys.load(owner, cookie)
        assert source == "session" and loaded.target("planner").key.get_secret_value() == keys[0]
        assert loaded.target("worker").key.get_secret_value() == keys[-1]
        wrong, source = app.state.connections.keys.load(owner, identity(b)[1])
        assert source == "unavailable" and not wrong.configured
        dbfiles = await asyncio.to_thread(
            lambda: [p.read_bytes() for p in Path(cfg.data_dir).glob("factory.sqlite*") if p.is_file()]
        )
        assert dbfiles
        for value in [*keys, env_secret]:
            assert (
                value
                not in response.text + boot.text + (await a.get(URL)).text + repr(loaded) + caplog.text
            )
            assert all(value.encode() not in data for data in dbfiles)

    # Reopen the same SQLite file and signer with a new ASGI lifespan.
    restored = create_app(cfg)
    async with restored.router.lifespan_context(restored), browser(restored, cookie) as client:
        assert (await client.get(URL)).json()["config"] == profile
        update = {
            "provider": name,
            "planner_model": "planner-v2",
            "worker_model": "worker-v2",
            "json_mode": False,
            "max_tokens": 12345,
        }
        if name == "custom":
            update["base_url"] = CUSTOM + "/"
        edited = await submit(client, update, revision=profile["revision"])
        assert edited.status_code == 200
        current, source = restored.state.connections.keys.load(owner, cookie)
        assert source == "session" and not current.llm_json_mode
        assert current.claude_max_tokens == current.llm_max_tokens == 12345
        assert current.model_summary == "planner-v2 → worker-v2"
        assert current.target("planner").key.get_secret_value() == keys[0]
        assert current.target("worker").key.get_secret_value() == keys[-1]
        assert (await submit(client, update, revision=profile["revision"])).status_code == 409
        cleared = await submit(client, action="forget", revision=edited.json()["config"]["revision"])
        assert cleared.json()["source"] == "environment"
        assert (await client.get("/api/bootstrap")).json()["model"] == "local-test"
        assert (await client.get("/api/health")).json()["llm_routing"] == "single"


@pytest.mark.parametrize("name", list(PRESETS))
async def test_both_probe_roles_use_the_chosen_protocol_and_key(configuration, monkeypatch, name):
    calls = []

    async def send(_transport, request):
        calls.append(request)
        return ok(request)

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", send)
    values = draft(name)
    app = create_app(configuration)
    async with app.router.lifespan_context(app), browser(app) as a:
        await a.get("/api/bootstrap")
        receipt = secrets.token_hex(16)
        response = await submit(a, values, action="probe", next_revision=receipt)
        assert response.status_code == 200, response.text
        active = response.json()["config"]
        assert active["checked"] and active["revision"] == receipt
        assert (await a.get(URL)).json()["config"] == active
        assert len(calls) == 2
        assert {json.loads(call.content)["model"] for call in calls} == {
            active["planner_model"],
            active["worker_model"],
        }
        for call in calls:
            payload = json.loads(call.content)
            assert not payload["stream"] and "response_format" not in payload
            assert payload["messages"] == [{"role": "user", "content": "Reply OK."}]
            assert payload.get("max_tokens", payload.get("max_completion_tokens")) == 16
            assert max(call.extensions["timeout"].values()) <= 20
            if name == "direct" and payload["model"] == WORKER:
                assert str(call.url) == ANTHROPIC_URL + "/messages"
                assert call.headers["x-api-key"] == values["anthropic_api_key"]
                assert call.headers["anthropic-version"] == provider.ANTHROPIC_VERSION
                assert "authorization" not in call.headers and payload["max_tokens"] == 16
            else:
                assert str(call.url) == active["base_url"] + "/chat/completions"
                assert call.headers["authorization"] == "Bearer " + values.get(
                    "api_key", values.get("openai_api_key")
                )
                assert "x-api-key" not in call.headers


@pytest.mark.parametrize(
    ("failure", "role", "message"),
    [
        (401, "规划模型", "密钥无效"),
        (403, "编码模型", "无访问权限"),
        (404, "编码模型", "模型 ID 无效"),
        (429, "规划模型", "限流或额度不足"),
        (302, "编码模型", "重定向"),
        ("timeout", "编码模型", "超时"),
        ("network", "规划模型", "网络连接失败"),
        ("wrong", "编码模型", "模型标识"),
        ("fallback", "规划模型", "回退"),
        ("empty", "编码模型", "返回格式不匹配"),
        ("failed_choice", "规划模型", "返回格式不匹配"),
        ("html", "编码模型", "无法解析响应"),
        ("big", "规划模型", "响应过长"),
    ],
)
async def test_probe_failure_does_not_overwrite_or_echo(
    configuration, monkeypatch, failure, role, message, caplog
):
    previous = draft("direct")
    new = draft("aihubmix")
    secret = new["api_key"]
    calls = []

    async def send(_transport, request):
        calls.append(request.url)
        if (json.loads(request.content)["model"] == PLANNER) != (role == "规划模型"):
            return ok(request)
        if failure == "timeout":
            raise httpx.ReadTimeout(secret)
        if failure == "network":
            raise httpx.ConnectError(secret)
        if failure == "wrong":
            return httpx.Response(
                200, json={"model": "gpt-4.1", "choices": [{"message": {"content": secret}}]}
            )
        if failure == "fallback":
            return httpx.Response(200, headers={"X-Aihubmix-Fallback": "true"}, text=secret)
        if failure in {"empty", "failed_choice"}:
            choice = {"message": {}}
            if failure == "failed_choice":
                choice = {"message": {"content": secret}, "finish_reason": "error"}
            return httpx.Response(
                200, json={"model": json.loads(request.content)["model"], "choices": [choice]}
            )
        if failure in ("html", "big"):
            return httpx.Response(200, text=secret * (1 if failure == "html" else 1500))
        return httpx.Response(
            failure, headers={"location": "https://elsewhere.invalid"}, json={"error": secret}
        )

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", send)
    app = create_app(configuration)
    async with app.router.lifespan_context(app), browser(app) as a:
        await a.get("/api/bootstrap")
        old = (await submit(a, previous)).json()
        error = await submit(a, new, action="probe", revision=old["config"]["revision"])
        assert error.status_code == 422 and role in error.text and message in error.text
        assert len(calls) == 2 and secret not in error.text + caplog.text
        assert (await a.get(URL)).json() == old
        assert (await a.get("/api/bootstrap")).json()["model"] == old["model"]


@pytest.mark.parametrize("route", ["single", "gateway", "aihubmix", "direct"])
async def test_provider_change_never_reuses_environment_or_session_keys(configuration, route, monkeypatch):
    async def no_network(*args, **kwargs):
        pytest.fail("Input rejection must precede any upstream request")

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", no_network)
    env = SecretStr(token())
    cfg = configuration.model_copy(
        update={
            "llm_routing": route,
            "llm_api_key": env,
            "openai_api_key": env,
            "anthropic_api_key": env,
            "aihubmix_api_key": env,
        }
    )
    app = create_app(cfg)
    async with app.router.lifespan_context(app), browser(app) as client:
        await client.get("/api/bootstrap")
        assert (await submit(client, {"provider": "aihubmix"})).status_code == 422
        first = (await submit(client, draft("custom"))).json()
        revision = first["config"]["revision"]
        for new in (
            {"provider": "custom", "base_url": "https://new.example.com/v1"},
            {"provider": "custom", "base_url": "http://127.0.0.1:4011/v1"},
            {"provider": "custom", "base_url": "http://127.0.0.1:4010/other"},
            {"provider": "openrouter"},
            {"provider": "aihubmix"},
            {"provider": "direct", "openai_api_key": token()},
        ):
            attempt = await submit(client, new, action="probe", revision=revision)
            assert attempt.status_code == 422 and "重新输入" in attempt.text
            assert (await client.get(URL)).json() == first
        switched = await submit(client, draft("openrouter"), revision=revision)
        assert switched.json()["config"]["provider"] == "openrouter"
        assert (await submit(client, action="retest")).status_code == 409
        assert (
            await submit(client, action="forget", revision=switched.json()["config"]["revision"])
        ).json()["routing"]["mode"] == route


@pytest.mark.parametrize(
    "url",
    [
        "http://169.254.169.254",
        "http://169.254.0.1/v1",
        "http://metadata.google.internal/v1",
        "http://METADATA.Google.internal./v1",
        "http://[fe80::1234]",
        "http://0.0.0.0/",
        "http://[::]/v1",
        "https://[ff00::1]/v1",
        "https://224.0.0.1",
        "http://[::ffff:169.254.169.254]",
        "http://100.100.100.200",
        "http://168.63.129.16",
        "http://192.168.0.2",
        "http://10.0.0.1",
        "https://invalid user:pass@x.dev/v1",
        "https://test@example.com/v1",
        "https://x.dev?#",
        "https://x.dev/path?key=a",
        "http://x.dev/#k",
        "ftp://example.com",
        "https://x.dev:0/v1",
        "https://x.dev:65536/v1",
        "https://x.dev/\n",
        "https://x.dev/../v1",
        "https://x.dev/%23x",
        "https://169.254.1",
        "http://0xa9fea9fe",
        "http://2852039166",
        "https://[::1]junk/",
        "https://foo..example/v1",
        "https://-bad.example",
        "https://nohost",
        "https://",
        "http://example.com\\@localhost",
    ],
)
def test_gateway_rejects_unsafe_destinations(url):
    with pytest.raises(ValidationError):
        SessionProviderConfig(provider="custom", base_url=url)


@pytest.mark.parametrize(
    "url",
    [
        "http://localhost:1234/v1",
        "http://127.0.0.1:8080",
        "http://[::1]/v1",
        "http://host.docker.internal:4000/v1",
        "https://gateway.example.org/openai/v1",
        "https://task-gateway.example.org/v1",
        "https://8.8.8.8/v1",
    ],
)
def test_gateway_accepts_local_and_public_endpoints(url):
    assert gateway.validate_gateway(url) == url


async def test_unsafe_input_never_reaches_probe_or_storage(configuration, monkeypatch, caplog):
    async def deny(*args, **kwargs):
        pytest.fail("An invalid config must never reach DNS or a provider")

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", deny)
    key = token()
    app = create_app(configuration)
    async with app.router.lifespan_context(app), browser(app) as a:
        await a.get("/api/bootstrap")
        for values in [
            {"provider": "custom", "base_url": "http://169.254.169.254/v1"},
            {"provider": "custom", "base_url": "http://metadata.google.internal/v1"},
            {"provider": "custom", "base_url": "https://user:" + key + "@example.com/"},
            {"provider": "custom", "base_url": "https://example.com/" + key},
            {"provider": "aihubmix", "base_url": "https://arbitrary.example/v1"},
            {"provider": "openrouter", "planner_model": key},
            {"provider": "direct", "anthropic_api_key": key},
            {"provider": "aihubmix", "worker_model": PLANNER},
            {"provider": "aihubmix", "worker_model": "invalid model"},
            {"provider": "aihubmix", "max_tokens": 0},
            {"provider": "aihubmix", "api_key": "short"},
            {"provider": "aihubmix", "api_key": key + "\n"},
        ]:
            result = await submit(a, {"api_key": key, **values}, action="probe")
            assert result.status_code == 422 and key not in result.text + caplog.text
        assert (await a.get(URL)).json()["source"] == "none"


async def test_dns_is_pinned_and_checked_on_probe_and_generation(configuration, monkeypatch):
    addresses = ["93.184.216.34"]
    resolutions = []
    transports = []

    async def lookup(host, port, **kwargs):
        resolutions.append(host)
        return [(2, 1, 6, "", (ip, port)) for ip in addresses]

    async def send(_transport, request):
        assert request.url.host == "93.184.216.34"
        assert request.headers["host"] == "gateway.example.org"
        assert request.extensions["sni_hostname"] == "gateway.example.org"
        transports.append(request.url)
        return ok(request)

    monkeypatch.setattr(asyncio.get_running_loop(), "getaddrinfo", lookup)
    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", send)
    personal = {**draft("custom"), "base_url": "https://gateway.example.org/v1"}
    app = create_app(configuration)
    async with app.router.lifespan_context(app), browser(app) as a:
        await a.get("/api/bootstrap")
        saved = await submit(a, personal, action="probe")
        assert saved.status_code == 200
        assert len(transports) == len(resolutions) == 2
        addresses.append("169.254.169.254")
        cfg, _ = app.state.connections.keys.load(*identity(a))
        with pytest.raises(provider.TransientError, match="无法连接"):
            async for _ in provider.completion(
                app.state.client, cfg, provider.Invocation("planner", PLANNER), [], True
            ):
                pytest.fail("Newly blocked DNS record reached the model")
        assert len(transports) == 2 and len(resolutions) == 3
        failed = await submit(a, personal, action="probe", revision=saved.json()["config"]["revision"])
        assert failed.status_code == 422 and len(transports) == 2
        assert len(resolutions) == 5


async def test_probe_limits_are_per_session_and_concurrent_calls_cannot_overwrite(
    configuration, monkeypatch
):
    started = asyncio.Event()
    release = asyncio.Event()
    calls = []

    async def send(_transport, request):
        calls.append(request.url)
        started.set()
        await release.wait()
        return httpx.Response(401)

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", send)
    app = create_app(configuration)
    async with app.router.lifespan_context(app), browser(app) as a, browser(app) as b:
        for client in (a, b):
            await client.get("/api/bootstrap")
        values = draft("openrouter")
        task = asyncio.create_task(submit(a, values, action="probe"))
        try:
            await asyncio.wait_for(started.wait(), 2)
            assert (await submit(a, values)).status_code == 409
        finally:
            release.set()
        assert (await task).status_code == 422
        for _ in range(5):
            assert (await submit(a, values, action="probe")).status_code == 422
        limited = await submit(a, values, action="probe")
        assert limited.status_code == 429 and "retry-after" in limited.headers and len(calls) == 12
        assert (await submit(b, values, action="probe")).status_code == 422 and len(calls) == 14


async def test_legacy_upgrade_transaction_rollback_and_expiry(configuration):
    cfg = configuration.model_copy(update={"llm_api_key": SecretStr(token())})
    app = create_app(cfg)
    async with app.router.lifespan_context(app), browser(app) as a:
        await a.get("/api/bootstrap")
        keys = app.state.connections.keys
        owner, cookie = identity(a)
        legacy = SecretStr(token())
        keys.save(owner, cookie, legacy)
        old = (await a.get(URL)).json()
        assert old["config"]["provider"] == "aihubmix" and old["source"] == "session"
        updated = await submit(a, {"provider": "aihubmix", "worker_model": "worker-v2"})
        assert updated.status_code == 200 and keys.load(owner, cookie)[0].target("worker").key == legacy
        revision = updated.json()["config"]["revision"]
        with keys.store.database() as db:
            assert not db.execute("SELECT * FROM aihubmix_keys").fetchone()
            db.execute("""CREATE TRIGGER prevent_change BEFORE INSERT ON session_configs
                BEGIN SELECT RAISE(ABORT, 'read-only for test'); END""")
        result = await submit(a, draft("direct"), revision=revision)
        assert result.status_code == 503 and (await a.get(URL)).json() == updated.json()
        with keys.store.database() as db:
            db.execute("DROP TRIGGER prevent_change")
            db.execute("UPDATE session_configs SET encrypted=?", (sqlite3.Binary(b"broken"),))
        assert (await a.get(URL)).json()["source"] == "unavailable"
        assert (await a.get("/api/bootstrap")).json()["model"] is None
        with keys.store.database() as db:
            db.execute("UPDATE session_configs SET expires=1")
        assert (await a.get(URL)).json()["source"] == "environment"
