"""Model transports. Only a fully terminated public text response may reach CAD."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterable, AsyncIterator
from contextlib import aclosing, nullcontext
from dataclasses import dataclass
from typing import Literal

import httpx

from . import model_identity as identity
from .backoff import RETRYABLE
from .config import ModelRole, Settings, Target
from .gateway import GatewayTransport
from .llm import LLMError, TransientError, check_finish
from .sse import StreamLimitError, payloads

ANTHROPIC_VERSION = "2026-10-21"


def personal_client(settings: Settings) -> httpx.AsyncClient:
    # A private gateway must not share cookies, TLS sessions or IP-keyed
    # connection pools with other tenants or a different gateway hostname.
    transport = GatewayTransport(trust_env=False) if settings.personal_gateway else None
    return httpx.AsyncClient(transport=transport, trust_env=False, follow_redirects=False)


IDENTITY_ERRORS = {
    "fallback": "AiHubMix 已回退到备用模型，本次结果已拒绝。请关闭该 Key 的错误回退后再试。",
    "gateway_mismatch": "网关响应模型与请求不匹配。请检查此 Key 的模型映射与可用模型范围。",
    "body_mismatch": "响应正文中的模型不匹配，未收到可核对的网关型号。请检查模型映射和调用日志。",
    "conflict": "正文中发现与网关不一致的模型或版本，已停止。请核对 AiHubMix 的最终响应模型。",
    "changed": "同一响应中的模型标识发生变化，已停止使用本次结果。",
    "missing": "响应头和正文都缺少模型标识，无法验证本次调用。请检查网关响应记录。",
    "invalid_gateway": "网关返回了无效的模型标识或回退标记，已停止使用本次结果。",
    "invalid_body": "响应正文包含无效的模型标识，已停止使用本次结果。",
}


class ModelIdentityError(LLMError):
    """Only allowlisted model identifiers may be displayed or recorded on failure."""

    def __init__(self, code: str, call: Invocation, changed: object = None):
        self.diagnostic = {
            "issue": code,
            "requested": identity.diagnostic_id(call.model),
            "gateway": identity.diagnostic_id(call.gateway_model),
            "body": identity.conflict_hint(call.reported_model, call.model)
            if code == "conflict"
            else identity.diagnostic_id(call.reported_model),
            "changed": identity.diagnostic_id(changed),
        }
        names = self.diagnostic
        detail = (
            f"请求 {names['requested']}，网关 {names['gateway'] or '未提供'}，"
            f"正文 {names['body'] or '未提供'}。"
        )
        super().__init__(IDENTITY_ERRORS[code] + detail)


@dataclass
class Invocation:
    # Stored on the part, so this object may contain public model identifiers
    # only. Secrets, request headers, responses and endpoints stay server-side.
    role: ModelRole
    model: str
    repair_round: int = 0
    reported_model: str | None = None
    status: Literal["error", "received"] = "error"
    gateway_model: str | None = None
    gateway_fallback: bool = False
    opaque_body: bool = False

    def __post_init__(self) -> None:
        # Transient comparison only. Never make the raw label a dataclass field:
        # the pipeline serializes these fields to revision history and downloads.
        self._opaque_name: str | None = None

    def observe_gateway(self, headers: httpx.Headers) -> None:
        # Only the fixed AiHubMix endpoint may attest to a gateway model.
        # https://docs.aihubmix.com/cn/api/Model-Mapping-Fallback
        marker = headers.get("X-Aihubmix-Fallback", "").strip().lower()
        model = headers.get("X-Aihubmix-Model")
        if model is not None:
            model = model.strip()
            if not identity.valid_id(model):
                raise ModelIdentityError("invalid_gateway", self)
            self.gateway_model = model
        if marker not in ("", "0", "false", "1", "true"):
            raise ModelIdentityError("invalid_gateway", self)
        self.gateway_fallback = marker in ("1", "true")
        if self.gateway_fallback or self.gateway_model:
            self.verify()

    def observe(self, name: object) -> None:
        if name is None or name == "":
            return
        if not isinstance(name, str) or not identity.valid_id(name):
            raise ModelIdentityError("invalid_body", self)
        if self.opaque_body:
            if self._opaque_name != name:
                raise ModelIdentityError("changed", self)
            return
        if not self.reported_model and identity.opaque_reference(self.model, self.gateway_model, name):
            self.opaque_body = True
            self._opaque_name = name
            self.verify()
            return
        if self.reported_model:
            if name == self.reported_model:
                return
            if not identity.compatible(
                self.model, self.reported_model, name, corroborated=self.gateway_model is not None
            ):
                raise ModelIdentityError("changed", self, name)
            # Retain the most specific evidence, even if a final chunk only has the alias.
            if not identity.has_snapshot(name):
                return
        self.reported_model = name
        if self.gateway_model:
            self.verify()

    def verify(self) -> None:
        reason = identity.issue(
            self.model,
            self.gateway_model,
            self.reported_model,
            self.gateway_fallback,
            opaque_body=self.opaque_body,
        )
        if reason:
            raise ModelIdentityError(reason, self)

    def finish(self, *, strict: bool) -> None:
        if strict:
            self.verify()
        self.status = "received"
        self._opaque_name = None


def request_args(
    target: Target, settings: Settings, messages: list[dict], json_mode: bool
) -> tuple[str, dict[str, str], dict]:
    if not target.configured:
        raise LLMError(f"尚未配置模型。请检查 {target.key_name} 及模型地址。")
    key = target.key.get_secret_value().strip()
    headers = {"Accept-Encoding": "identity"}
    # The planner and constrained edits consume one JSON object. Read it atomically
    # instead of trying to establish model identity from intermediate SSE chunks.
    stream = settings.llm_stream and not (settings.llm_routing == "aihubmix" and json_mode)
    body = {"model": target.model, "stream": stream}
    if target.protocol == "messages":
        headers.update({"x-api-key": key, "anthropic-version": ANTHROPIC_VERSION})
        # Claude receives system instructions separately. Only public messages
        # from this build are forwarded, never private reasoning from other calls.
        system = [m["content"] for m in messages if m["role"] == "system"]
        if system:
            body["system"] = "\n\n".join(system)
        body["messages"] = [m for m in messages if m["role"] != "system"]
        body["max_tokens"] = settings.claude_max_tokens
        return target.base_url + "/messages", headers, body

    headers["Authorization"] = "Bearer " + key
    body["messages"] = messages
    if settings.llm_routing == "aihubmix":
        if target.role == "worker":
            body["max_tokens"] = settings.claude_max_tokens
    elif settings.llm_routing != "direct":
        if settings.llm_temperature >= 0:
            body["temperature"] = settings.llm_temperature
        if settings.llm_max_tokens and settings.llm_token_field in {"max_tokens", "max_completion_tokens"}:
            body[settings.llm_token_field] = settings.llm_max_tokens
    # Claude's constrained edits are parsed and validated as JSON in the
    # pipeline. Do not force the OpenAI JSON-mode option on Claude.
    if (
        json_mode
        and settings.llm_json_mode
        and not (settings.llm_routing == "aihubmix" and target.role == "worker")
    ):
        body["response_format"] = {"type": "json_object"}
    return target.base_url + "/chat/completions", headers, body


def check_status(response: httpx.Response) -> None:
    status = response.status_code
    if 200 <= status < 300:
        return
    # An upstream body can echo private prompts or credentials.
    reason = {
        400: "参数或模型能力不兼容，请核对 JSON 模式和 token 设置",
        401: "API Key 无效",
        403: "无访问权限",
        404: "接口地址或模型名称无效",
        429: "模型服务限流或额度不足",
        529: "模型服务当前过载",
    }.get(status, "模型服务未能完成请求")
    message = f"LLM HTTP {status} · {reason}"
    if status in RETRYABLE:
        raise TransientError(message, response.headers.get("Retry-After"))
    raise LLMError(message)


def require_stop(reason: str | None) -> None:
    if not check_finish(reason):
        raise TransientError("模型响应缺少完成状态，已拒绝不完整的输出。")


async def plain_text(res: httpx.Response, target: Target, call: Invocation) -> AsyncIterator[str]:
    data = bytearray()
    async for block in res.aiter_bytes():
        if len(data) + len(block) > 2_000_000:
            raise LLMError("模型响应过长")
        data.extend(block)
    obj = json.loads(data)
    call.observe(obj.get("model"))
    if target.protocol == "messages":
        require_stop(obj.get("stop_reason"))
        for block in obj["content"]:
            if block["type"] == "text":
                yield block["text"]
    else:
        choice = obj["choices"][0]
        require_stop(choice.get("finish_reason"))
        yield choice["message"]["content"]


async def chat_text(stream: AsyncIterable[bytes], call: Invocation, *, strict: bool) -> AsyncIterator[str]:
    stopped = False
    async for token in payloads(stream):
        if token == "[DONE]":
            if strict and not stopped:
                raise TransientError("模型流缺少完成状态，已丢弃本轮输出。")
            return
        obj = json.loads(token)
        if "error" in obj:
            raise TransientError("上游中断生成，已丢弃本轮未完成的脚本。")
        if not obj.get("choices"):
            # Usage-only trailers carry no inference text or authoritative model evidence.
            continue
        call.observe(obj.get("model"))
        choice = obj["choices"][0]
        delta = choice.get("delta", {}).get("content")
        if delta:
            if stopped:
                raise TransientError("模型在结束后继续返回内容，已丢弃本轮输出。")
            yield delta
        stopped = check_finish(choice.get("finish_reason")) or stopped
    if strict or not stopped:
        raise TransientError("模型流缺少结束标记，已拒绝不完整的输出。")


async def messages_text(stream: AsyncIterable[bytes], call: Invocation) -> AsyncIterator[str]:
    started = stopped = False
    open_blocks: dict[int, str] = {}
    async for raw in payloads(stream):
        event = json.loads(raw)
        kind = event["type"]
        if kind == "error":
            if event["error"].get("type") in {
                "overloaded_error",
                "rate_limit_error",
                "api_error",
                "timeout_error",
            }:
                raise TransientError("Claude 暂时中断了响应，已丢弃本轮输出。")
            raise LLMError("Claude 服务拒绝了本轮生成，请检查权限与模型配置。")
        if kind == "message_start":
            if started:
                raise TransientError("重复的 Claude 消息起点。")
            call.observe(event["message"].get("model"))
            started = True
        elif kind == "content_block_start":
            idx, block = event["index"], event["content_block"]
            if not started or stopped or idx in open_blocks:
                raise TransientError("Claude 内容块顺序错误。")
            open_blocks[idx] = block["type"]
            if block["type"] == "text" and block.get("text"):
                yield block["text"]
        elif kind == "content_block_delta":
            idx, delta = event["index"], event["delta"]
            if idx not in open_blocks or stopped:
                raise TransientError("Claude 内容块序列中断。")
            if open_blocks[idx] == "text" and delta["type"] == "text_delta":
                yield delta["text"]
        elif kind == "content_block_stop":
            if open_blocks.pop(event["index"], None) is None:
                raise TransientError("Claude 内容块缺少起点。")
        elif kind == "message_delta":
            stopped = check_finish(event["delta"].get("stop_reason")) or stopped
        elif kind == "message_stop":
            if started and stopped and not open_blocks:
                return
            break
        # Pings and future informational events carry no public model text.
    raise TransientError("Claude 消息未完整结束，已丢弃本轮输出。")


def response_text(
    res: httpx.Response, target: Target, call: Invocation, *, aihubmix: bool, strict: bool
) -> AsyncIterator[str]:
    """Choose a decoder inside the open HTTP context, without consuming the body twice."""
    check_status(res)
    if aihubmix:
        call.observe_gateway(res.headers)
    if "text/event-stream" not in res.headers.get("content-type", "").lower():
        return plain_text(res, target, call)
    if target.protocol == "messages":
        return messages_text(res.aiter_bytes(), call)
    return chat_text(res.aiter_bytes(), call, strict=strict)


async def completion(
    client: httpx.AsyncClient, settings: Settings, call: Invocation, messages: list[dict], json_mode: bool
) -> AsyncIterator[str]:
    target = settings.target(call.role)
    url, headers, opts = request_args(target, settings, messages, json_mode)
    strict = settings.llm_routing != "single"
    total = 0
    try:
        # Unwind in reverse order: decoder first, then HTTP response, then deadline.
        # Gateway validation must never own the response loop or change its lifetime.
        async with (
            asyncio.timeout(settings.llm_timeout),
            personal_client(settings) if settings.personal_gateway else nullcontext(client) as active,
            active.stream(
                "POST",
                url,
                headers=headers,
                json=opts,
                follow_redirects=False,
                timeout=httpx.Timeout(settings.llm_timeout, connect=20),
            ) as res,
            aclosing(
                response_text(res, target, call, aihubmix=settings.llm_routing == "aihubmix", strict=strict)
            ) as stream,
        ):
            async for text in stream:
                if not isinstance(text, str):
                    raise LLMError("模型响应不是可用的文本")
                total += len(text)
                if total > 65536:
                    raise LLMError("模型响应过长")
                if text:
                    yield text
        if not total:
            raise TransientError("模型未返回可用内容。")
        call.finish(strict=strict)
    except StreamLimitError as e:
        raise LLMError(str(e)) from e
    except httpx.StreamError as e:
        # An already closed/consumed local stream is a client fault. Retrying
        # the billable request cannot recover its response.
        raise LLMError("工作台未能读取模型响应流，已停止本次调用，未自动重发。") from e
    except (httpx.TimeoutException, TimeoutError) as e:
        raise TransientError("模型响应超时。可调大 LLM_TIMEOUT 或换用更快的推理服务。") from e
    except httpx.HTTPError as e:
        raise TransientError("无法连接到配置的模型服务，请检查地址和网络。") from e
    except (IndexError, KeyError, ValueError, TypeError, AttributeError, RecursionError) as e:
        raise TransientError("模型响应格式无法解析，请检查接口协议。") from e
    finally:
        call._opaque_name = None
