"""Inspect outgoing requests and real failures. No simulated inference or model output."""

import asyncio
import json
import secrets

import httpx
import pytest

from app import llm, provider
from app.backoff import RETRYABLE
from app.config import MODEL_ROLES, Settings
from app.main import create_app
from app.pipeline import Build, Pipeline
from app.store import Store
from tests.test_geometry import build, complete
from tests.test_stream_integrity import packets


def direct(**config) -> Settings:
    return Settings(
        _env_file=None,
        llm_routing="direct",
        planner_model="gpt-6.3-astra",
        worker_model="claude-opus-5-6",
        openai_api_key=config.pop("openai_api_key", ""),
        anthropic_api_key=config.pop("anthropic_api_key", ""),
        **config,
    )


def aihubmix(**config) -> Settings:
    return Settings(
        _env_file=None,
        llm_routing="aihubmix",
        planner_model="gpt-6.3-astra",
        worker_model="claude-opus-5-6",
        aihubmix_api_key=config.pop("aihubmix_api_key", ""),
        **config,
    )


def test_aihubmix_shares_one_key_but_separates_planning_coding_and_edits():
    # Inspect the built requests in memory. No synthetic inference responses.
    hub, openai, anthropic, local = (secrets.token_urlsafe(24) for _ in range(4))
    settings = aihubmix(
        aihubmix_api_key=hub,
        openai_api_key=openai,
        anthropic_api_key=anthropic,
        llm_api_key=local,
        llm_base_url="http://127.0.0.1:11434/v1",
        llm_temperature=0.25,
        llm_max_tokens=1600,
        claude_max_tokens=16384,
        llm_json_mode=True,
        llm_stream=True,
    )
    assert settings.configured and settings.routing_info()["mode"] == "aihubmix"
    assert settings.model_summary == "gpt-6.3-astra → claude-opus-5-6"
    assert not any(
        k in json.dumps(settings.routing_info()) + repr(settings) for k in (hub, openai, anthropic, local)
    )
    for role, json_mode in (("planner", True), ("worker", False), ("worker", True)):
        prompt = llm.SPEC_PROMPT if role == "planner" else llm.CODE_PROMPT
        messages = [{"role": "system", "content": prompt}, {"role": "user", "content": "同心平垫圈"}]
        target = settings.target(role)
        assert target.key_name == "AIHUBMIX_API_KEY"
        url, headers, body = provider.request_args(target, settings, messages, json_mode)
        assert url == "https://aihubmix.com/v1/chat/completions"
        assert body["stream"] is (not json_mode)
        assert headers["Authorization"] == "Bearer " + hub and "x-api-key" not in headers
        assert not any(key in repr(headers) for key in (openai, anthropic, local))
        assert body["messages"] == messages and "temperature" not in body
        assert not any(key in json.dumps(body) for key in (hub, openai, anthropic, local))
        if role == "planner":
            assert body["model"] == "gpt-6.3-astra" and "max_tokens" not in body
            assert body["response_format"] == {"type": "json_object"}
        else:
            assert body["model"] == "claude-opus-5-6" and body["max_tokens"] == 16384
            assert "response_format" not in body


async def test_aihubmix_cannot_use_direct_or_local_keys(cad, tmp_path, coupon):
    other_key = secrets.token_urlsafe(24)
    cfg = aihubmix(
        kernel_socket=cad,
        data_dir=tmp_path,
        openai_api_key=other_key,
        anthropic_api_key=other_key,
        llm_api_key=other_key,
        factory_password="",
        secure_cookies=False,
    )
    assert not cfg.configured and cfg.model_summary is None
    assert all(not cfg.target(role).configured for role in MODEL_ROLES)
    app = create_app(cfg)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://factory") as client,
    ):
        boot = await client.get("/api/bootstrap")
        assert boot.json()["routing"] == cfg.routing_info() and other_key not in boot.text
        original = await complete(client, mode="code", code=coupon)
        assert original["llm_routing"] is None and not original["model_calls"]
        for req in (
            {"mode": "generate", "prompt": "垫圈"},
            {"mode": "reinforce", "parent_id": original["id"]},
        ):
            events = await build(client, **req)
            assert [event for event, _ in events] == ["step", "failure"]
            error = events[-1][1]["message"]
            assert error.count("AIHUBMIX_API_KEY") == 1 and "未发起模型请求" in error
            assert (
                "OPENAI_API_KEY" not in error
                and "ANTHROPIC_API_KEY" not in error
                and other_key not in error
            )
        assert (await client.get("/api/bootstrap")).json()["part"]["id"] == original["id"]


def test_request_formats_separate_keys_and_do_not_inherit_local_options():
    # Ephemeral, non-provider secrets exist solely to verify header isolation.
    a, b, old = (secrets.token_urlsafe(24) for _ in range(3))
    cfg = direct(
        openai_api_key=a,
        anthropic_api_key=b,
        llm_api_key=old,
        llm_base_url="http://127.0.0.1:11434/v1",
        llm_temperature=0.25,
        llm_max_tokens=1600,
        llm_json_mode=True,
        claude_max_tokens=16384,
    )
    assert cfg.configured and cfg.model_summary == "gpt-6.3-astra → claude-opus-5-6"
    assert len(MODEL_ROLES) == 2
    assert not any(key in json.dumps(cfg.routing_info()) + repr(cfg) for key in (a, b, old))
    messages = llm.spec_messages("夹在 25 mm 桌沿上的双挂钩")
    url, headers, body = provider.request_args(cfg.target("planner"), cfg, messages, True)
    assert url == "https://api.openai.com/v1/chat/completions"
    assert headers["Authorization"] == "Bearer " + a and "x-api-key" not in headers
    assert body["model"] == "gpt-6.3-astra" and body["response_format"]["type"] == "json_object"
    assert "temperature" not in body and "max_tokens" not in body
    assert body["messages"] == messages
    for json_mode in (True, False):
        messages = [{"role": "system", "content": llm.CODE_PROMPT}, {"role": "user", "content": "CadQuery"}]
        url, headers, body = provider.request_args(cfg.target("worker"), cfg, messages, json_mode)
        assert url == "https://api.anthropic.com/v1/messages"
        assert headers["x-api-key"] == b and "Authorization" not in headers
        assert headers["anthropic-version"] == provider.ANTHROPIC_VERSION
        assert body["system"] == llm.CODE_PROMPT and body["messages"] == messages[1:]
        assert body["model"] == "claude-opus-5-6" and body["max_tokens"] == 16384
        assert "response_format" not in body and "temperature" not in body
        assert not any(key in json.dumps(body) for key in (a, b, old))


@pytest.mark.parametrize("missing", ["both", "planner", "worker"])
async def test_missing_credentials_do_not_charge_other_stage_or_break_cad(cad, tmp_path, coupon, missing):
    sentinel = secrets.token_urlsafe(20)
    cfg = direct(
        kernel_socket=cad,
        data_dir=tmp_path,
        factory_password="",
        secure_cookies=False,
        openai_api_key=sentinel if missing == "worker" else "",
        anthropic_api_key=sentinel if missing == "planner" else "",
        llm_api_key=sentinel,
    )
    assert not cfg.configured and cfg.model_summary is None
    app = create_app(cfg)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://factory") as client,
    ):
        status = await client.get("/api/health")
        assert status.json()["llm_configured"] is False and status.json()["llm_routing"] == "direct"
        boot = await client.get("/api/bootstrap")
        assert boot.json()["model"] is None and sentinel not in boot.text + status.text
        targets = boot.json()["routing"]["targets"]
        assert [r["configured"] for r in targets] == [missing == "worker", missing == "planner"]
        original = await complete(client, mode="code", code=coupon)
        assert not original["model_calls"] and original["llm_calls"] == 0 and original["model"] is None
        events = await build(client, mode="generate", prompt="直径 32 毫米的垫圈")
        assert [e for e, _ in events] == ["step", "failure"]
        reason = events[-1][1]["message"]
        assert ("OPENAI_API_KEY" in reason) == (missing != "worker")
        assert ("ANTHROPIC_API_KEY" in reason) == (missing != "planner")
        assert sentinel not in reason and "未发起模型请求" in reason
        assert (await client.get("/api/bootstrap")).json()["part"]["id"] == original["id"]
        assert (
            await client.post("/api/build", json={"mode": "generate", "prompt": "垫圈", "model": "other"})
        ).status_code == 422


@pytest.mark.parametrize(("setup", "key"), [(direct, "ANTHROPIC_API_KEY"), (aihubmix, "AIHUBMIX_API_KEY")])
async def test_all_three_repairs_use_worker_including_numeric_edits(cad, tmp_path, coupon, setup, key):
    # Get a real OCCT traceback first. Verify each repair route before the
    # credential boundary. Nothing leaves this test process for a provider.
    cfg = setup(kernel_socket=cad, data_dir=tmp_path, factory_password="", secure_cookies=False)
    app = create_app(cfg)
    code = coupon + "\nresult=result.edges().fillet(50)"
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://factory") as client,
    ):
        await client.get("/api/bootstrap")
        failing = await build(client, mode="code", code=code)
        assert failing[-1][0] == "failure"
        trace = failing[-1][1]["trace"]
        assert "fillet" in trace
        job = Pipeline(
            cfg,
            Store(cfg),
            client,
            "local",
            Build(mode="code", code=code, auto_repair=True),
            asyncio.Semaphore(1),
            asyncio.Semaphore(1),
        )
        job.manual_parameters = {"length_mm": 42, "width_mm": 12, "height_mm": 20, "bore": False}
        for attempt in range(1, 4):
            job.repairs.append({"stage": 3, "round": attempt, "trace": trace})
            edit = llm.literal_blend(code, trace, job.manual_parameters, attempt)
            assert edit and "diagnostic" in edit.messages(trace)[1]["content"]
            with pytest.raises(llm.LLMError, match="claude-opus-5-6.*" + key):
                await job.write_source("", {}, None, {"stage": 3, "error": trace, "code": code}, attempt)
            assert job.stages[2]["model"] == "claude-opus-5-6" and job.invocations == 0


def test_model_identity_substitution_or_missing_is_not_a_success():
    assert 529 in RETRYABLE
    job = provider.Invocation("worker", "claude-opus-5-6")
    with pytest.raises(llm.LLMError, match="缺少"):
        job.finish(strict=True)
    job.observe("parametric-qwen3:4b")
    with pytest.raises(llm.LLMError, match="不匹配"):
        job.finish(strict=True)
    with pytest.raises(llm.LLMError, match="变化"):
        job.observe("claude-opus-5-6")
    assert job.status == "error"


async def test_unterminated_or_failed_stream_cannot_be_accepted():
    # These deliberately incomplete frames contain no generated text.
    truncated = b'data: {"type":"message_delta","delta":{"stop_reason":"end_turn"}}\n\n'
    call = provider.Invocation("worker", "claude-opus-5-6")
    with pytest.raises(llm.TransientError):
        async for _ in provider.messages_text(packets(truncated, 2), call):
            pytest.fail("Partial Claude response")
    with pytest.raises(llm.TransientError):
        async for _ in provider.chat_text(packets(b"data: [DONE]\n\n", 1), call, strict=True):
            pytest.fail("Partial planner response")
    assert call.status == "error"
