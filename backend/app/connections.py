"""Session-scoped model settings and real, cancellable CAD acceptance runs."""

from __future__ import annotations

import asyncio
import logging
import re
import secrets
import sqlite3
from collections import OrderedDict
from contextlib import aclosing
from dataclasses import asdict, dataclass, field
from typing import Literal

import httpx
from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator, model_validator

from . import model_checks as checks
from . import wire
from .config import MODEL_ROLES, PRESETS, SessionProviderConfig, Settings
from .pipeline import Build, Pipeline
from .provider import IDENTITY_ERRORS
from .session_keys import Candidate, PendingChanged, SessionKeys
from .store import ArtifactMismatch, Store

logger = logging.getLogger("uvicorn.error.factory")
CHECK_TIMEOUT = 1800
MAX_HISTORY = 256


class ConnectionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)
    action: Literal[
        "save",
        "probe",
        "configure",
        "stage",
        "resume",
        "restart",
        "discard",
        "retest",
        "local",
        "cancel",
        "forget",
    ]
    previous: str | None = Field(pattern="^[a-f0-9]{32}$")
    config: SessionProviderConfig | None = None
    revision: str | None = Field(default=None, pattern="^[a-f0-9]{32}$")
    next_revision: str | None = Field(default=None, pattern="^[a-f0-9]{32}$")
    api_key: SecretStr | None = None
    # Old clients promised one-shot testing without storage on failure.
    retain: bool = False
    candidate_id: str | None = Field(default=None, pattern="^[a-f0-9]{32}$")
    # A random receipt lets the originating tab identify its own committed
    # write after an interrupted response. It grants no access to a key.
    next_candidate_id: str | None = Field(default=None, pattern="^[a-f0-9]{32}$")

    @field_validator("api_key")
    @classmethod
    def validate_key(cls, value: SecretStr | None) -> SecretStr | None:
        if value is None:
            return value
        cleaned = value.get_secret_value().strip()
        if not re.fullmatch(r"[!-~]{12,512}", cleaned):
            raise ValueError("请输入完整的 AiHubMix API Key，不要包含空格或换行。")
        return SecretStr(cleaned)

    @model_validator(mode="after")
    def check_fields(self):
        updating = self.action in {"save", "probe"}
        if updating != (self.config is not None) or (
            self.next_revision is not None and (not updating or self.next_revision == self.revision)
        ):
            raise ValueError("模型配置或提交标识无效，请重新打开面板。")
        if (self.action in {"configure", "stage"}) != (self.api_key is not None):
            raise ValueError("仅在确认更换密钥时提交 AiHubMix API Key。")
        if self.retain and self.action != "configure":
            raise ValueError("暂存选项仅适用于新密钥联测。")
        if self.next_candidate_id is not None and (
            not (self.retain or self.action == "stage")
            or self.next_candidate_id == self.candidate_id
            or self.api_key is None
            or self.next_candidate_id == self.api_key.get_secret_value()
        ):
            raise ValueError("暂存请求标识无效，请刷新连接状态。")
        if self.action in {"resume", "restart", "discard"} and not self.candidate_id:
            raise ValueError("缺少暂存密钥的版本，请刷新连接状态。")
        return self


@dataclass
class Run:
    kind: Literal["local", "live"]
    id: str = field(default_factory=lambda: secrets.token_hex(16))
    status: Literal["running", "passed", "failed", "cancelled"] = "running"
    stage: str = "reload"
    detail: str = "正在加载配置并连接几何内核"
    calls: int = 0
    repairs: int = 0
    reused_calls: int = 0
    reused_repairs: int = 0
    outputs: list[dict] = field(default_factory=list)
    identity: dict[str, str | None] | None = None

    def public(self) -> dict:
        return asdict(self)


def failure_message(reason: str) -> str:
    # Project only known error classes. Do not send provider bodies, headers or traces to this panel.
    if match := re.search(r"LLM HTTP (\d{3})", reason):
        code = match[1]
        hint = {
            "400": "请检查模型权限和请求参数。",
            "401": "密钥无效或已过期，请重新填写。",
            "402": "请检查账户余额。",
            "403": "请检查密钥是否允许两款模型。",
            "404": "指定型号不可用，请核对模型权限。",
            "429": "请求受限，请检查额度或稍后再试。",
            "529": "服务过载，请稍后再试。",
        }.get(code, "模型服务暂时不可用，请稍后重试。")
        return f"AiHubMix · HTTP {code} · {hint}"
    if "未能读取模型响应流" in reason:
        return "工作台未能读取模型响应流，已停止本次调用，未自动重发。"
    if "构建异常" in reason:
        return "工作台内部处理异常，本次结果未发布。请检查 API 服务日志。"
    if "超时" in reason or "无法连接" in reason:
        return "连接上游超时或中断，请检查网络后重试。"
    if "工程参数 JSON" in reason:
        return "规划结果未通过工程参数校验。请核对规划模型是否支持 JSON 输出。"
    if "模型响应格式" in reason or "完成状态" in reason or "结束标记" in reason:
        return "模型响应不完整或格式异常，已丢弃本次结果。请稍后检查网关记录再试。"
    if "几何" in reason or "圆角" in reason or "实体" in reason:
        return "几何或修复结果未通过校验，请重新联测。"
    return "本阶段未通过校验，已停止联测。请按调用时间核对工作台与网关日志。"


def check_owner(owner: str) -> str:
    # A separate namespace gives acceptance artifacts their own retention and revision budget.
    return "check:" + owner


def verify_files(store: Store, owner: str, part: dict):
    checks.verify_geometry(part)
    for ext in ("stl", "step"):
        raw = store.verified_bytes(check_owner(owner), part["id"], ext)
        checks.verify_binary(part, ext, raw)


class Connections:
    def __init__(
        self,
        keys: SessionKeys,
        client: httpx.AsyncClient,
        ai: asyncio.Semaphore,
        cad: asyncio.Semaphore,
    ):
        self.keys = keys
        self.client = client
        self.ai = ai
        self.cad = cad
        self.runs: OrderedDict[str, Run] = OrderedDict()
        self.tasks: dict[str, asyncio.Task] = {}
        self.changing: set[str] = set()
        self.probing: set[str] = set()

    def snapshot(self, owner: str, cfg: Settings, source: str, candidate: dict | None) -> dict:
        run = self.runs.get(owner)
        return {
            "source": source,
            "routing": cfg.routing_info(),
            "config": cfg.public_config(),
            "presets": PRESETS,
            "model": cfg.model_summary,
            "candidate": candidate,
            "check": run.public() if run else None,
        }

    def start(
        self,
        owner: str,
        cookie: str,
        cfg: Settings,
        action: str,
        key: SecretStr | None,
        pending: Candidate | None,
    ) -> None:
        if len(self.runs) >= MAX_HISTORY:
            oldest = next((name for name in self.runs if name not in self.tasks), None)
            if oldest:
                del self.runs[oldest]
        run = Run("local" if action == "local" else "live")
        self.runs[owner] = run
        self.runs.move_to_end(owner)
        if pending:
            key = pending.key
        active = cfg.model_copy(update={"aihubmix_api_key": key}) if key else cfg
        task = asyncio.create_task(self.execute(owner, cookie, active, run, key is not None, pending))
        self.tasks[owner] = task

        def finished(done: asyncio.Task):
            if self.tasks.get(owner) is done:
                self.tasks.pop(owner)
            if done.cancelled() and run.status == "running":
                run.status, run.detail = "cancelled", "联测已取消，原配置保持不变。"

        task.add_done_callback(finished)

    async def close(self):
        running = list(self.tasks.values())
        for owner, task in list(self.tasks.items()):
            if self.runs[owner].stage != "save":
                task.cancel()
        await asyncio.gather(*running, return_exceptions=True)

    async def execute(
        self, owner: str, cookie: str, cfg: Settings, run: Run, replace: bool, pending: Candidate | None
    ):
        try:
            async with asyncio.timeout(CHECK_TIMEOUT):
                await wire.ping(cfg.kernel_socket)
                if run.kind == "live":
                    checks.require(cfg.configured, "请先填写 AiHubMix API Key。")
                    checks.require(
                        {role: cfg.target(role).model for role in MODEL_ROLES} == checks.EXPECTED,
                        "当前工作台的型号与 Astra 和 Opus 联测要求不符。",
                    )
                for index, repair in enumerate((False, True)):
                    if pending and index < len(pending.verified):
                        await self.restore(owner, run, pending.verified[index], repair=repair)
                    else:
                        await self.sample(owner, cfg, run, repair=repair)
                        if pending:
                            pending = await asyncio.to_thread(
                                self.keys.checkpoint, owner, cookie, pending, run.outputs[index]["id"]
                            )
            if replace:
                run.stage, run.detail = "save", "正在保存并热重载本会话的模型服务"
                await asyncio.to_thread(self.keys.save, owner, cookie, cfg.aihubmix_api_key, pending)
            run.status, run.stage = "passed", "done"
            run.detail = (
                "本地垫圈导出和圆角错误拦截通过，未调用云模型。"
                if run.kind == "local"
                else "双模型联测通过，配置已生效。"
            )
        except asyncio.CancelledError:
            run.status, run.detail = "cancelled", "已停止联测，原配置保持不变。"
            raise
        except checks.CheckFailed as exc:
            run.status, run.detail = "failed", str(exc)
        except PendingChanged:
            run.status, run.detail = "failed", "暂存密钥已变更或失效，未启用新配置。"
        except TimeoutError:
            run.status, run.detail = "failed", "联测超时，已停止等待。"
        except (OSError, sqlite3.Error, wire.KernelError):
            run.status, run.detail = "failed", "无法连接几何内核或写入本地存储。"
        except Exception as exc:
            logger.error("Connection check failed at %s (%s)", run.stage, type(exc).__name__)
            run.status, run.detail = "failed", "联测结果不完整，已停止。"
        finally:
            # Run.detail contains fixed text only. Log explicit counters and
            # a safe error class even when a check fails after the CAD job.
            logger.info(
                "connection kind=%s status=%s stage=%s calls=%d repairs=%d reused=%d issue=%s detail=%s",
                run.kind,
                run.status,
                run.stage,
                run.calls,
                run.repairs,
                run.reused_calls,
                (run.identity or {}).get("issue") or ("verification" if run.status == "failed" else "-"),
                run.detail if run.status == "failed" else "-",
            )

    async def restore(self, owner: str, run: Run, part_id: str, *, repair: bool):
        run.stage, run.detail = "geometry", "正在复核已通过样件的型号、尺寸及 STL / STEP 文件"
        try:
            part = await asyncio.to_thread(self.keys.store.get, check_owner(owner), part_id)
            await self.accept(owner, run, part, repair=repair, reused=True)
        except (ArtifactMismatch, FileNotFoundError, checks.CheckFailed, KeyError, TypeError) as exc:
            raise checks.CheckFailed("已通过的样件无法复核，未自动重做。可使用暂存密钥从头联测。") from exc
        run.reused_calls += part["llm_calls"]
        run.reused_repairs += len(part["repairs"])

    async def sample(self, owner: str, cfg: Settings, run: Run, *, repair: bool):
        live = run.kind == "live"
        if repair:
            req = Build(mode="code", code=checks.BAD_FILLET, auto_repair=live)
            run.stage, run.detail = "repair", "正在用超大圆角触发真实的 CadQuery 错误"
        elif live:
            req = Build(mode="generate", prompt=checks.WASHER)
            run.stage, run.detail = "planner", "正在请求 Astra 规划垫圈尺寸"
        else:
            req = Build(mode="code", code=checks.LOCAL_WASHER)
            run.stage, run.detail = "geometry", "正在本地编译垫圈"

        job = Pipeline(cfg, self.keys.store, self.client, check_owner(owner), req, self.ai, self.cad)
        previous_calls = run.calls
        part = None
        async with aclosing(job.packets()) as packets:
            async for packet in packets:
                run.calls = previous_calls + job.invocations
                if packet is None:
                    continue
                event, data = packet
                if event == "failure":
                    if identity := data.get("identity"):
                        run.identity = identity
                        raise checks.CheckFailed(IDENTITY_ERRORS[identity["issue"]])
                    if repair and not live:
                        checks.require(
                            data["index"] == 3 and "fillet" in data.get("trace", ""),
                            "未捕获预期的圆角编译错误。",
                        )
                        return
                    raise checks.CheckFailed(failure_message(data["message"]))
                if event == "complete":
                    part = data["part"]
                    break
                if event == "repair":
                    run.repairs += 1
                    run.detail = f"已捕获报错，正在由 Opus 执行第 {data['round']} 轮修复"
                if event == "retry":
                    run.detail = f"当前步骤未完成，正在等待第 {data['attempt']} 次重试"
                if event == "step" and data["status"] == "running":
                    if job.retries and data["detail"] == job.retries[-1]["message"]:
                        continue
                    i = data["index"]
                    if not repair and not job.repairs:
                        run.stage = {1: "planner", 2: "worker", 3: "geometry", 4: "geometry"}[i]
                    if data["detail"] == "等待模型服务空闲":
                        run.detail = data["detail"]
                    elif i == 2 and job.repairs:
                        run.stage = "repair"
                        run.detail = f"Opus 正在根据报错修复脚本 · 第 {len(job.repairs)} 轮"
                    elif i == 3 and repair and not job.repairs:
                        run.detail = "正在验证 50 mm 圆角会触发几何错误"
                    else:
                        run.detail = {
                            1: "Astra 正在规划尺寸与公差",
                            2: "Opus 正在编写 CadQuery 脚本",
                            3: "正在用 CadQuery 构造实体",
                            4: "正在回读 STEP 并检查 STL 拓扑",
                        }[i]

        checks.require(part is not None, "服务未返回完整样件。")
        checks.require(live or not repair, "超大圆角错误被意外接受。")
        await self.accept(owner, run, part, repair=repair, reused=False)

    async def accept(self, owner: str, run: Run, part: dict, *, repair: bool, reused: bool):
        live = run.kind == "live"
        if repair:
            checks.verify_repair(part)
        else:
            checks.verify_washer(part)
        models = checks.verify_calls(part, repair=repair) if live else []
        gateway_only = list(
            dict.fromkeys(
                call["gateway_model"]
                for call in part["model_calls"]
                if call["status"] == "received" and call.get("gateway_model") and not call["reported_model"]
            )
        )
        checks.require(live or part["llm_calls"] == 0, "本地验证意外触发模型请求。")
        await asyncio.to_thread(verify_files, self.keys.store, owner, part)
        run.outputs.append(
            {
                "id": part["id"],
                "name": "fillet" if repair else "washer",
                "models": models,
                "gateway_only": gateway_only,
                "reused": reused,
                "dimensions": part["dfm"]["step_dimensions_mm"],
            }
        )
