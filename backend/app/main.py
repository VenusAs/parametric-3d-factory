"""Parametric 3D Factory API. CAD evaluation is never imported into this process."""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import re
import secrets
import sqlite3
import time
from collections import defaultdict, deque
from contextlib import aclosing, asynccontextmanager
from typing import Literal

import httpx
from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, SecretStr

from . import loads, materials, plans, references, wire
from .config import Settings
from .connections import ConnectionRequest, Connections, check_owner
from .failure_store import FailureStore
from .pipeline import Build, Pipeline, PlanInput
from .probe import ProbeFailed, probe_models
from .session_keys import ConfigChanged, PendingChanged, SessionKeys
from .store import ArtifactMismatch, Store

COOKIE = "factory_session"


class Login(BaseModel):
    password: SecretStr


class Guard:
    """No CORS and require JSON for writes. Refuse oversized/unknown lengths."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http" and scope["method"] in {"POST", "DELETE", "PUT", "PATCH"}:
            headers = dict(scope["headers"])
            length = headers.get(b"content-length", b"0" if scope["method"] == "DELETE" else b"")
            size_limit = references.MAX_REQUEST if scope["path"].rstrip("/") == "/api/plan" else 150000
            if not length.isdigit() or len(length) > 7 or int(length) > size_limit:
                return await JSONResponse({"detail": "请求过大或缺少 Content-Length"}, 413)(
                    scope, receive, send
                )
            if scope["path"].rstrip("/") == "/api/connection":
                if (
                    int(length) > 4096
                    or headers.get(b"x-factory-action") != b"connection"
                    or headers.get(b"sec-fetch-site") != b"same-origin"
                ):
                    return await JSONResponse({"detail": "请从当前工作台提交连接设置。"}, 403)(
                        scope, receive, send
                    )
            if headers.get(b"sec-fetch-site") == b"cross-site" or (
                scope["method"] == "POST"
                and headers.get(b"content-type", b"").split(b";")[0] != b"application/json"
            ):
                return await JSONResponse({"detail": "请通过同源 JSON 接口提交"}, 403)(scope, receive, send)
        await self.app(scope, receive, send)


def create_app(settings: Settings | None = None):
    cfg = settings or Settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.store = Store(cfg)
        # This signing secret and the signed session cookie are both required to unlock personal keys.
        keyfile = app.state.store.root / ".session-key"
        if not keyfile.exists():
            with keyfile.open("xb") as stream:
                keyfile.chmod(0o600)
                stream.write(secrets.token_bytes(32))
        app.state.signing = hmac.digest(
            keyfile.read_bytes(), cfg.factory_password.get_secret_value().encode(), "sha256"
        )
        app.state.ai = asyncio.Semaphore(cfg.llm_concurrency)
        app.state.cad = asyncio.Semaphore(2)
        app.state.plans = plans.PlanCache()
        app.state.active = 0
        app.state.limits = defaultdict(deque)
        async with httpx.AsyncClient(trust_env=False, follow_redirects=False) as client:
            app.state.client = client
            keys = SessionKeys(cfg, app.state.store, app.state.signing)
            app.state.connections = Connections(keys, client, app.state.ai, app.state.cad)
            try:
                yield
            finally:
                await app.state.connections.close()
                for key in list(app.state.plans.items):
                    app.state.plans.forget(key)

    app = FastAPI(
        title="Parametric 3D Factory", version="1.0", lifespan=lifespan, docs_url=None, redoc_url=None
    )
    app.add_middleware(Guard)

    def limit(key: str, capacity: int, seconds: int, cost: int = 1):
        now = time.monotonic()
        limits = app.state.limits
        if len(limits) > 4000:
            for k in list(limits):
                if not limits[k] or limits[k][-1] < now - 3600:
                    del limits[k]
        counter = limits[key]
        while counter and counter[0] < now - seconds:
            counter.popleft()
        if cost > capacity:
            raise HTTPException(429, "当前限额不足以完成两项联测。")
        if len(counter) + cost > capacity:
            raise HTTPException(
                429,
                "请求过于频繁，请稍后重试。",
                headers={
                    "Retry-After": str(
                        max(1, int(seconds - now + counter[len(counter) + cost - capacity - 1]))
                    )
                },
            )
        counter.extend([now] * cost)

    def sign(token: str) -> str:
        return hmac.digest(app.state.signing, token.encode(), "sha256").hex()

    def session(req: Request) -> str | None:
        value = req.cookies.get(COOKIE, "")
        if not re.fullmatch("[a-f0-9]{64}\\.[a-f0-9]{64}", value):
            return None
        token, sig = value.split(".")
        if not hmac.compare_digest(sig, sign(token)):
            return None
        return hashlib.sha256(token.encode()).hexdigest()

    def new_session(res: Response):
        token = secrets.token_hex(32)
        res.set_cookie(
            COOKIE,
            token + "." + sign(token),
            httponly=True,
            secure=cfg.secure_cookies,
            samesite="strict",
            path="/",
            max_age=86400 * max(30, cfg.retention_days),
        )
        return hashlib.sha256(token.encode()).hexdigest()

    async def owner(req: Request) -> str:
        user = session(req)
        if not user:
            raise HTTPException(401, "会话失效，请刷新工作台。")
        return user

    @app.exception_handler(RequestValidationError)
    async def invalid(_request: Request, exc: RequestValidationError):
        # Pydantic's original input can include a complete script, a password,
        # or NaN/Infinity which JSONResponse cannot serialize.
        issue = exc.errors()[0]
        field = next((item for item in issue.get("loc", ()) if item not in ("body", "path")), "")
        labels = {
            "approval": "请重新核对草图版本，再确认生成。",
            "images": "每次最多 3 张参考图，请检查图片类型或重新选择。",
            "code": "代码应为 1 到 32,768 个字符的 CadQuery 脚本。",
            "mode": "请选择可用的构建方式。",
            "prompt": "请输入 1 到 2,000 个字符的设计需求。",
            "params": "参数仅支持有限数值和布尔值，最多 32 项。",
            "password": "请输入工作台访问密码。",
            "api_key": "请填写完整的 AiHubMix API Key，密钥中不能含有空格或换行。",
            "config": "请检查接入方式、模型 ID 和密钥。最大输出上限应为 1 到 65536 的整数。",
            "load_kg": "载荷应大于 0 且不超过 5,000 kg。",
            "parent_id": "请选择一个已校验的历史版本。",
        }
        detail = labels.get(field, "请求字段或格式无效，请检查输入。")
        if issue.get("type") == "value_error" and field in ("", "config"):
            detail = issue["msg"].removeprefix("Value error, ")[:160]
        return JSONResponse({"detail": detail}, 422)

    @app.exception_handler(ArtifactMismatch)
    async def corrupted(_request: Request, _exc: ArtifactMismatch):
        return JSONResponse({"detail": "文件与已校验的版本不符，已阻止读取。请重新编译。"}, 409)

    @app.exception_handler(FileNotFoundError)
    async def missing(_request: Request, _exc: FileNotFoundError):
        return JSONResponse({"detail": "该版本不存在、已过期或不属于当前会话。"}, 404)

    async def active_settings(req: Request, user: str) -> tuple[Settings, str]:
        if not req.cookies.get(COOKIE):
            return cfg, "environment" if cfg.configured else "none"
        try:
            return await asyncio.to_thread(app.state.connections.keys.load, user, req.cookies[COOKIE])
        except (sqlite3.Error, OSError) as exc:
            raise HTTPException(503, "无法读取本会话的模型配置，请稍后重试。") from exc

    async def status():
        try:
            kernel = await wire.ping(cfg.kernel_socket)
            return {"ready": True, "cadquery": kernel["cadquery"], "trimesh": kernel["trimesh"]}
        except (OSError, TimeoutError, wire.KernelError):
            return {"ready": False, "cadquery": None, "trimesh": None}

    @app.get("/api/health")
    async def health(req: Request, res: Response):
        info = await status()
        if not info["ready"]:
            res.status_code = 503
        user = session(req)
        current = (await active_settings(req, user))[0] if user else cfg
        res.headers["Cache-Control"] = "private, no-store"
        return {**info, "llm_configured": current.configured, "llm_routing": current.llm_routing}

    @app.post("/api/login")
    async def login(req: Request, res: Response, body: Login):
        limit("login:" + (req.client.host if req.client else "client"), 12, 60)
        if cfg.protected and not secrets.compare_digest(
            body.password.get_secret_value().encode(), cfg.factory_password.get_secret_value().encode()
        ):
            raise HTTPException(401, "访问密码不正确")
        if not session(req):
            new_session(res)
        return {"ok": True}

    @app.get("/api/bootstrap")
    async def bootstrap(req: Request, res: Response):
        user = session(req)
        current = cfg
        if user:
            current, _ = await active_settings(req, user)
        else:
            if cfg.protected:
                raise HTTPException(401, "请输入工作台访问密码。")
            user = new_session(res)
        res.headers["Cache-Control"] = "private, no-store"
        history = await asyncio.to_thread(app.state.store.history, user)
        latest = None
        skipped = 0
        for item in history:
            try:
                latest = await asyncio.to_thread(app.state.store.get, user, item["id"])
                break
            except (ArtifactMismatch, FileNotFoundError):
                skipped += 1
        return {
            "skipped_revisions": skipped,
            "stress_materials": materials.catalog(),
            "kernel": await status(),
            "model": current.model_summary,
            "routing": current.routing_info(),
            "history": history,
            "part": latest,
            "retention_days": cfg.retention_days,
            "max_revisions": cfg.max_revisions,
        }

    def connections() -> Connections:
        return app.state.connections

    async def pending_info(manager: Connections, user: str):
        try:
            return await asyncio.to_thread(manager.keys.pending_info, user)
        except (sqlite3.Error, OSError) as exc:
            raise HTTPException(503, "无法读取暂存状态，请稍后重新查询。") from exc

    @app.get("/api/connection")
    async def connection(req: Request, res: Response, user: str = Depends(owner)):
        manager = connections()
        res.headers["Cache-Control"] = "private, no-store"
        run = manager.runs.get(user)
        was_running = run is not None and run.status == "running"
        candidate = await pending_info(manager, user)
        current, source = await active_settings(req, user)
        # Saving the validated candidate can commit while this status read is in flight.
        if was_running and run.status == "passed" and run.kind == "live":
            candidate = await pending_info(manager, user)
            current, source = await active_settings(req, user)
        if (
            run
            and run is manager.runs.get(user)
            and run.kind == "live"
            and run.status == "passed"
            and not current.configured
        ):
            manager.runs.pop(user, None)
        return manager.snapshot(user, current, source, candidate)

    @app.post("/api/connection")
    async def update_connection(
        req: Request, res: Response, body: ConnectionRequest, user: str = Depends(owner)
    ):
        manager = connections()
        res.headers["Cache-Control"] = "private, no-store"
        if user in manager.changing:
            raise HTTPException(409, "正在更新连接，请稍后查看。")
        manager.changing.add(user)
        try:
            previous = manager.runs.get(user)
            if body.previous != (previous.id if previous else None):
                raise HTTPException(409, "另一个标签页已更新联测，请查看最新状态。")
            task = manager.tasks.get(user)
            if body.action == "cancel":
                if task and previous and previous.stage == "save":
                    raise HTTPException(409, "正在保存已验证的配置，请等待完成。")
                if task:
                    task.cancel()
                    await asyncio.gather(task, return_exceptions=True)
                return await connection(req, res, user)
            if task:
                raise HTTPException(409, "本会话已有联测在运行。")
            limit("settings:" + user, 12, 60)
            current, source = await active_settings(req, user)
            cookie = req.cookies[COOKIE]
            candidate = await pending_info(manager, user)
            if body.action in {
                "save",
                "probe",
                "forget",
                "configure",
                "stage",
                "resume",
                "restart",
                "discard",
            }:
                if body.candidate_id != (candidate["id"] if candidate else None):
                    raise PendingChanged
            if body.action in {"save", "probe", "forget"} and body.revision != current.session_revision:
                raise ConfigChanged
            if body.config is not None:
                revision = body.next_revision or secrets.token_hex(16)
                checked = body.action == "probe"
                try:
                    complete = body.config.complete(current, source)
                    selected = complete.settings(cfg, revision, checked)
                except ValueError as exc:
                    raise HTTPException(422, str(exc)) from exc
                if checked:
                    limit("probe:" + user, 6, 60)
                    if len(manager.probing) >= 4:
                        raise HTTPException(429, "连接测试队列已满，请稍后重试。")
                    manager.probing.add(user)
                    try:
                        await probe_models(selected)
                    except ProbeFailed as exc:
                        raise HTTPException(422, str(exc)) from exc
                    finally:
                        manager.probing.discard(user)
                await asyncio.to_thread(
                    manager.keys.save_config, user, cookie, complete, body.revision, revision, checked
                )
                manager.runs.pop(user, None)
                return manager.snapshot(user, selected, "session", None)
            if body.action == "discard":
                await asyncio.to_thread(manager.keys.discard, user, body.candidate_id)
                manager.runs.pop(user, None)
                return await connection(req, res, user)
            if body.action == "forget":
                if source not in ("session", "unavailable"):
                    raise HTTPException(409, "没有可移除的会话密钥。")
                try:
                    await asyncio.to_thread(manager.keys.forget, user, body.revision)
                except sqlite3.Error as exc:
                    raise HTTPException(503, "移除失败，请稍后重试。") from exc
                manager.runs.pop(user, None)
                return await connection(req, res, user)
            # Legacy paid sample checks are tied to AiHubMix. Never pass
            # a gateway or direct credential to a different provider.
            if body.action != "local" and current.llm_routing != "aihubmix":
                raise HTTPException(409, "标准样件联测仅适用于 AiHubMix，请使用测试连接并保存。")
            pending = None
            if body.action == "stage" or body.retain:
                # Commit before any model request. Even a busy queue or a
                # restarted API must leave this session a non-billable retry path.
                pending = await asyncio.to_thread(
                    manager.keys.stage,
                    user,
                    cookie,
                    body.api_key,
                    body.candidate_id,
                    body.next_candidate_id,
                )
                manager.runs.pop(user, None)
                candidate = await pending_info(manager, user)
                if body.action == "stage":
                    return manager.snapshot(user, current, source, candidate)
            elif body.action in {"resume", "restart"}:
                pending = await asyncio.to_thread(manager.keys.resume, user, cookie, body.candidate_id)
            elif candidate and body.action in {"configure", "retest"}:
                raise HTTPException(409, "已有暂存密钥，请先继续联测或清除暂存。")
            if body.action == "retest" and not current.configured:
                raise HTTPException(422, "请先填写 AiHubMix API Key。")
            if len(manager.tasks) >= 4 or app.state.active + len(manager.tasks) >= 12:
                raise HTTPException(429, "联测队列已满，请稍后再试。")
            if body.action == "local":
                limit("cad:" + user, cfg.max_compilations_per_minute, 60, cost=2)
            else:
                cost = 2 - len(pending.verified) if pending and body.action == "resume" else 2
                if cost:
                    limit("llm:" + user, cfg.max_generations_per_hour, 3600, cost=cost)
            if body.action == "restart" and pending:
                pending = await asyncio.to_thread(
                    manager.keys.stage, user, cookie, pending.key, pending.token
                )
                candidate = await pending_info(manager, user)
            manager.start(user, cookie, current, body.action, body.api_key, pending)
            res.status_code = 202
            return manager.snapshot(user, current, source, candidate)
        except ConfigChanged as exc:
            raise HTTPException(409, "个人配置已更新，请核对最新设置后再操作。") from exc
        except PendingChanged as exc:
            raise HTTPException(409, "暂存密钥已更换、过期或不可读取，请查看最新状态。") from exc
        except (sqlite3.Error, OSError) as exc:
            raise HTTPException(503, "密钥存储暂时不可用，未开始新的联测。") from exc
        finally:
            manager.changing.discard(user)

    @app.get("/api/connection/{part_id}/file/{kind}")
    async def sample_file(part_id: str, kind: Literal["stl", "step"], user: str = Depends(owner)):
        run = connections().runs.get(user)
        if not run or not any(item["id"] == part_id for item in run.outputs):
            raise FileNotFoundError
        return await artifact(part_id, kind, check_owner(user))

    @app.get("/api/parts")
    async def parts(user: str = Depends(owner)):
        return await asyncio.to_thread(app.state.store.history, user)

    async def failure_store(req: Request, user: str = Depends(owner)) -> FailureStore:
        return FailureStore(app.state.store, user, app.state.signing, req.cookies[COOKIE])

    @app.get("/api/failures")
    async def failed_builds(res: Response, drafts: FailureStore = Depends(failure_store)):
        res.headers["Cache-Control"] = "private, no-store"
        return await asyncio.to_thread(drafts.read)

    @app.get("/api/failures/{job_id}")
    async def failed_build(job_id: str, res: Response, drafts: FailureStore = Depends(failure_store)):
        res.headers["Cache-Control"] = "private, no-store"
        try:
            return await asyncio.to_thread(drafts.get, job_id)
        except FileNotFoundError as exc:
            raise HTTPException(404, "失败记录已过期、已删除或不属于当前会话。") from exc

    @app.delete("/api/failures/{job_id}")
    async def remove_failed_build(job_id: str, drafts: FailureStore = Depends(failure_store)):
        try:
            await asyncio.to_thread(drafts.remove, job_id)
        except FileNotFoundError as exc:
            raise HTTPException(404, "失败记录已过期、已删除或不属于当前会话。") from exc
        return {"ok": True}

    @app.get("/api/parts/{part_id}")
    async def part(part_id: str, user: str = Depends(owner)):
        return await asyncio.to_thread(app.state.store.get, user, part_id)

    @app.delete("/api/parts/{part_id}")
    async def delete(part_id: str, user: str = Depends(owner)):
        await asyncio.to_thread(app.state.store.remove, user, part_id)
        return {"ok": True}

    @app.get("/api/parts/{part_id}/file/{kind}")
    async def artifact(
        part_id: str, kind: Literal["stl", "step", "py", "json"], user: str = Depends(owner)
    ):
        name = f"part-{part_id[:8]}.{kind}"
        headers = {
            "Cache-Control": "private,no-store",
            "X-Content-Type-Options": "nosniff",
            "Content-Disposition": f'attachment; filename="{name}"',
        }
        if kind in ("stl", "step"):
            data = await asyncio.to_thread(app.state.store.verified_bytes, user, part_id, kind)
            return Response(
                data,
                media_type="model/stl" if kind == "stl" else "model/step",
                headers=headers,
            )
        meta = await asyncio.to_thread(app.state.store.get, user, part_id)
        if kind == "json":
            return JSONResponse(meta, headers=headers)
        return Response(meta["code"], media_type="text/plain", headers=headers)

    class BuildStream(StreamingResponse):
        async def __call__(self, scope, receive, send):
            # Reserve before the first await. Release even if the client drops
            # during response headers, before the first iterator item.
            if app.state.active + len(app.state.connections.tasks) >= 12:
                return await JSONResponse(
                    {"detail": "编译队列已满，请稍后重试。"}, 503, headers={"Retry-After": "5"}
                )(scope, receive, send)
            app.state.active += 1
            try:
                await super().__call__(scope, receive, send)
            finally:
                app.state.active -= 1
                await self.body_iterator.aclose()

    @app.exception_handler(plans.StalePlan)
    async def expired(_req: Request, _exc: plans.StalePlan):
        return JSONResponse({"detail": "草图已更新、已使用或已过期。请重新核对方案。"}, 409)

    @app.get("/api/plans/{key}")
    async def get_plan(key: str, res: Response, user: str = Depends(owner)):
        res.headers["Cache-Control"] = "private, no-store"
        return app.state.plans.get(user, key).public()

    @app.delete("/api/plans/{key}")
    async def forget_plan(key: str, user: str = Depends(owner)):
        app.state.plans.get(user, key)
        app.state.plans.forget(key)
        return {"ok": True}

    @app.post("/api/plans/{key}/preview")
    async def preview(key: str, body: plans.Changes, res: Response, user: str = Depends(owner)):
        limit("preview:" + user, cfg.max_compilations_per_minute, 60)
        original = app.state.plans.get(user, key)
        if app.state.cad.locked():
            raise HTTPException(429, "草图计算正忙，请稍后重试。")
        try:
            updated = await original.revise(cfg, app.state.cad, body)
        except plans.StalePlan:
            raise
        except ValueError as exc:
            raise HTTPException(422, str(exc)[:180]) from exc
        except (wire.KernelError, OSError) as exc:
            raise HTTPException(503, "草图更新失败，请检查几何服务。") from exc
        app.state.plans.update(original, updated)
        res.headers["Cache-Control"] = "private, no-store"
        return updated.public()

    async def submit(req: Request, body: Build, user: str, drafts: FailureStore, images=None):
        if body.approval:
            # One planning request already reserved the generation quota.
            app.state.plans.verify(user, body.design(), body.approval)
        elif body.mode in {"generate", "reinforce"} or body.auto_repair:
            limit("llm:" + user, cfg.max_generations_per_hour, 3600)
        else:
            limit("cad:" + user, cfg.max_compilations_per_minute, 60)
        current = cfg
        if body.mode in {"generate", "reinforce"} or body.auto_repair:
            current, _ = await active_settings(req, user)
        job = Pipeline(
            current,
            app.state.store,
            app.state.client,
            user,
            body,
            app.state.ai,
            app.state.cad,
            failures=drafts,
            plan_cache=app.state.plans,
            images=images,
        )

        async def stream():
            async with aclosing(job.events()) as events:
                async for event in events:
                    yield event

        return BuildStream(
            stream(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache, no-transform", "X-Accel-Buffering": "no"},
        )

    @app.post("/api/plan")
    async def propose(
        req: Request,
        body: PlanInput,
        user: str = Depends(owner),
        drafts: FailureStore = Depends(failure_store),
    ):
        return await submit(
            req, Build.model_validate(body.model_dump(exclude={"images"})), user, drafts, body.images
        )

    @app.post("/api/build")
    async def build(
        req: Request, body: Build, user: str = Depends(owner), drafts: FailureStore = Depends(failure_store)
    ):
        # Legacy browser bundles cannot display a plan event. Avoid charging
        # their session for a preview they have no way to review.
        if (
            body.mode in ("generate", "reinforce")
            and not body.approval
            and req.headers.get("sec-fetch-site")
        ):
            raise HTTPException(
                428, "工作台已升级。请保留需求文字，刷新后点「预览形状与尺寸」。本次未调用模型。"
            )
        return await submit(req, body, user, drafts)

    @app.post("/api/parts/{part_id}/stress")
    async def stress(part_id: str, body: loads.StressSettings, user: str = Depends(owner)):
        limit("stress:" + user, 12, 60)
        if app.state.cad.locked():
            raise HTTPException(429, "CAD 正忙，请稍后重试")
        async with app.state.cad:
            files = await asyncio.gather(
                *(
                    asyncio.to_thread(app.state.store.verified_bytes, user, part_id, kind)
                    for kind in ("stl", "step")
                )
            )
            try:
                return await loads.evaluate(cfg.kernel_socket, body, (files[0], files[1]))
            except wire.KernelError as exc:
                raise HTTPException(422, "应力分析未完成 · " + str(exc).splitlines()[-1][:240]) from exc
            except (OSError, TimeoutError) as exc:
                raise HTTPException(503, "几何内核暂时不可用，请稍后重试。") from exc

    return app


app = create_app()
