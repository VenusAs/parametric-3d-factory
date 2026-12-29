"""Short, non-streaming dual-target check. No design, samples or provider bodies are retained."""

from __future__ import annotations

import asyncio
import json

import httpx

from . import provider
from .config import MODEL_ROLES, ModelRole, Settings

LIMIT = 16
MAX_RESPONSE = 65536
TIMEOUT = 20
REASONS = {
    400: "请检查模型 ID 和接口参数",
    401: "密钥无效，请检查密钥是否正确或已过期",
    402: "余额或额度不足",
    403: "无访问权限，请确认密钥可使用该模型",
    404: "接口地址或模型 ID 无效",
    429: "限流或额度不足，请稍后重试",
    529: "模型服务当前过载",
}


class ProbeFailed(Exception):
    """Contains only role names and allowlisted, non-sensitive diagnostics."""


async def check_target(cfg: Settings, role: ModelRole) -> str | None:
    target = cfg.target(role)
    url, headers, body = provider.request_args(
        target, cfg, [{"role": "user", "content": "Reply OK."}], False
    )
    body["stream"] = False
    # OpenAI reasoning models use the completion limit, Claude Messages and
    # compatible gateways accept max_tokens. No retry and no production prompt.
    field = "max_completion_tokens" if cfg.llm_routing == "direct" and role == "planner" else "max_tokens"
    body[field] = LIMIT
    call = provider.Invocation(role, target.model)
    try:
        async with (
            asyncio.timeout(TIMEOUT),
            provider.personal_client(cfg) as client,
            client.stream(
                "POST",
                url,
                headers=headers,
                json=body,
                timeout=httpx.Timeout(16, connect=6),
                follow_redirects=False,
            ) as response,
        ):
            if not response.is_success:
                status = response.status_code
                hint = "不允许接口重定向" if response.is_redirect else REASONS.get(status, "服务暂不可用")
                return f"HTTP {status} · {hint}"
            if cfg.llm_routing == "aihubmix":
                call.observe_gateway(response.headers)
            if response.headers.get("content-encoding", "identity").lower() != "identity":
                return "接口未返回可核对的响应"
            data = bytearray()
            async for chunk in response.aiter_bytes():
                if len(chunk) + len(data) > MAX_RESPONSE:
                    return "响应过长，请检查模型接口"
                data.extend(chunk)
            payload = json.loads(data)
            if not isinstance(payload, dict) or payload.get("error"):
                return "模型服务未返回有效结果"
            call.observe(payload.get("model"))
            call.finish(strict=True)
            # A tiny diagnostic budget may terminate at the token limit, in
            # particular for reasoning models. Never treat this as CAD output.
            if target.protocol == "messages":
                content = payload.get("content")
                valid = isinstance(content, list) and (
                    payload.get("stop_reason") == "max_tokens"
                    or any(isinstance(block, dict) and block.get("type") == "text" for block in content)
                )
            else:
                choice = payload["choices"][0]
                message = choice.get("message")
                valid = (
                    isinstance(message, dict)
                    and not choice.get("error")
                    and choice.get("finish_reason") not in ("error", "content_filter")
                    and (choice.get("finish_reason") == "length" or isinstance(message.get("content"), str))
                )
            if not valid:
                return "返回格式不匹配，请核对网关协议"
    except provider.ModelIdentityError:
        return "模型标识缺失、与请求不符或发生回退，请核对实际路由"
    except (TimeoutError, httpx.TimeoutException):
        return "连接超时，请稍后重试"
    except (httpx.HTTPError, OSError):
        return "网络连接失败，请检查地址、证书和网关访问权限"
    except (ValueError, KeyError, IndexError, AttributeError, TypeError, RecursionError):
        return "无法解析响应，请核对接口地址和协议"
    return None


async def probe_models(cfg: Settings) -> None:
    results = await asyncio.gather(*(check_target(cfg, role) for role in MODEL_ROLES))
    failures = [
        f"{role} · {error}" for role, error in zip(("规划模型", "编码模型"), results, strict=True) if error
    ]
    if failures:
        raise ProbeFailed("。".join(failures) + "。原配置未更改。")
