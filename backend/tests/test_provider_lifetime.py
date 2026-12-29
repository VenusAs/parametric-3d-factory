"""Exercise the real HTTPX stream lifetime without a provider account.

Health JSON and a CadQuery build's SSE are genuine, incompatible responses.
Both must be read while open, rejected by the decoder, and closed on error.
No provider output is synthesized and no request leaves the ASGI application.
"""

import asyncio
import secrets

import httpx
import pytest
from pydantic import SecretStr

from app import llm, provider
from app.connections import failure_message
from app.pipeline import Build, Pipeline
from app.store import Store


class ProjectTransport(httpx.AsyncBaseTransport):
    def __init__(self, client: httpx.AsyncClient, request: httpx.Request):
        self.client = client
        self.request = request
        self.responses: list[httpx.Response] = []

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        # Only the project's own request is dispatched, never provider headers.
        response = await self.client.send(self.request, stream=True)
        assert response.status_code == 200 and not response.is_stream_consumed and not response.is_closed
        self.responses.append(response)
        return response


def settings(configuration, route):
    key = SecretStr(secrets.token_urlsafe(24))
    return configuration.model_copy(
        update={
            "llm_routing": route,
            "llm_stream": True,
            "llm_max_retries": 2,
            "llm_api_key": key,
            "aihubmix_api_key": key,
            "anthropic_api_key": key,
            "openai_api_key": key,
        }
    )


@pytest.mark.parametrize(
    ("route", "role", "stream", "reason"),
    [
        ("aihubmix", "planner", False, "格式无法解析"),
        ("aihubmix", "worker", False, "格式无法解析"),
        ("aihubmix", "worker", True, "缺少结束标记"),
        ("gateway", "worker", True, "缺少结束标记"),
        ("single", "planner", False, "格式无法解析"),
        ("direct", "worker", True, "格式无法解析"),
    ],
)
async def test_consume_before_close(client, configuration, coupon, route, role, stream, reason):
    cfg = settings(configuration, route)
    call = provider.Invocation(role, cfg.target(role).model)
    if stream:
        (await client.get("/api/bootstrap")).raise_for_status()
        request = client.build_request("POST", "/api/build", json={"mode": "code", "code": coupon})
    else:
        request = client.build_request("GET", "/api/health")
    transport = ProjectTransport(client, request)
    async with httpx.AsyncClient(transport=transport, trust_env=False) as http:
        with pytest.raises(llm.TransientError, match=reason):
            async for _ in provider.completion(http, cfg, call, [], json_mode=not stream):
                pytest.fail("Unrelated project data must never become model text")
    (response,) = transport.responses
    assert response.is_stream_consumed and response.is_closed
    assert call.status == "error"


async def test_premature_close_is_not_authorization_or_a_billable_retry(client, configuration):
    async def close_before_read(response):
        await response.aclose()

    cfg = settings(configuration, "aihubmix")
    transport = ProjectTransport(client, client.build_request("GET", "/api/health"))
    async with httpx.AsyncClient(
        transport=transport, trust_env=False, event_hooks={"response": [close_before_read]}
    ) as http:
        job = Pipeline(
            cfg, Store(cfg), http, "local", Build(prompt="垫圈"), asyncio.Semaphore(1), asyncio.Semaphore(1)
        )
        job.step(1, "running", "规划")
        with pytest.raises(llm.LLMError, match="未能读取模型响应流") as caught:
            await job.call_model("planner", [], json_mode=True)
    assert len(transport.responses) == job.invocations == 1 and not job.retries
    assert isinstance(caught.value.__cause__.__cause__, httpx.StreamClosed)
    message = failure_message(str(caught.value))
    assert "未自动重发" in message and "授权" not in message
