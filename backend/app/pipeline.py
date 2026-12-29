"""Event-driven build state. Only measured, completed work is marked successful."""

from __future__ import annotations

import asyncio
import logging
import math
import re
import time
import uuid
from contextlib import aclosing
from dataclasses import asdict
from threading import Event
from typing import Literal

import httpx
from pydantic import BaseModel, ConfigDict, Field, model_validator

from . import hanger, llm, loads, plans, provider, references, strength, units, wire
from .backoff import MAX_SERVER_WAIT, retry_delay
from .config import MODEL_ROLES, ModelRole, Settings
from .diagnostics import category, diagnostic, failing_statements, script_lines, service_frames
from .failure_store import FailureStore
from .store import ArtifactMismatch, Store

logger = logging.getLogger("uvicorn.error.factory")


def geometry_feedback(trace: str, stage: int) -> str:
    """Keep the trace in the private record and show the measured cause."""
    number = r"\d{1,12}(?:\.\d{1,12})?(?:[eE][+-]?\d{1,3})?"
    if opening := re.search(rf"Measured opening: ({number} mm|not open), expected ({number}) mm", trace):
        goal = opening[2]
        if opening[1] == "not open":
            return f"未测得完整的挂钩开口，请保留 {goal} mm 净距。"
        if not math.isclose(float(opening[1].split()[0]), float(goal), abs_tol=0.08):
            return f"挂钩开口实测 {opening[1]}，目标 {goal} mm。请检查挡边的位置和厚度。"
        return "挂钩截面不符，请检查背板、托板和挡边的高度。"
    if count := re.search(r"Expected one fused solid\. Found (\d+) solids", trace):
        if count[1] == "0":
            return "未得到实体，请检查轮廓是否封闭、切除量是否过大。"
        return f"检测到 {count[1]} 个实体，请检查相接面的位置并合并为一个实体。"
    if "Hook dimensions" in trace or "hook shelf" in trace:
        return "挂钩尺寸或托板不符，请检查开口、壁厚和背板高度。"
    if "upper edge notch must reach" in trace:
        return "走线槽位置不符，请将槽口开在上夹爪的外缘并切至顶面。"
    if "The cable_slot switch removes no material" in trace:
        return "走线槽开关未改变实体，请检查切槽范围与夹爪是否相交。"
    if "entire jaw width" in trace:
        return "走线槽切掉了整段夹爪，请减小槽宽并保留两侧材料。"
    if "No accessible jaw gap" in trace:
        return "夹口方向或净距不符，请核对桌板厚度与装配间隙。"
    if "Desk hanger size mismatch" in trace or "Desk hanger volume mismatch" in trace:
        return "桌夹尺寸或体积与设计不符，请检查挂臂、挡唇和走线槽。"
    if "Standard_DomainError" in trace and "in makeBox" in trace:
        return "长方体尺寸无效，请检查长、宽、高及起止坐标是否相同。"
    if unused := re.search(r"Unused PARAMS: ([a-zA-Z0-9_, ]{1,160})", trace):
        return f"参数 {unused[1].strip()} 未影响最终实体，请检查尺寸与构件的关联。"
    if "Wrong annular STEP volume" in trace:
        return "平垫圈的体积与设计不符，请核对内外径、厚度及额外切孔。"
    if re.search(r"in (fillet|chamfer)\b", trace):
        return "圆角或倒角失败，请减小加工尺寸并检查所选边。"
    if "STL contains self-intersecting faces" in trace:
        return "STL 网格细化后仍有自交，请检查近重合曲面、极窄间隙和相切连接。"
    if "unsupported syntax Lambda" in trace:
        return "脚本使用了沙盒不支持的 lambda 表达式，请改用普通函数、循环或字符串选择器。"
    if re.search(r"self-interference|self-intersect|non-manifold|short edge", trace, re.I):
        return "实体未通过拓扑检查，请检查自交、短边和相切连接。"
    if "STEP round trip" in trace:
        return "STEP 回读结果与原始实体不符，请检查细小特征和相交面。"
    reason = category(trace, stage)
    if reason == "syntax":
        return "脚本语法错误，请核对缩进、括号和引号。"
    if reason == "unsupported_operation":
        return "脚本使用了沙盒不支持的操作，请改用可用的 CadQuery 方法。"
    if reason == "parameters":
        return "脚本参数与工程规格不符，请检查 PARAMS 的名称、格式和取值。"
    if reason == "NameError":
        return "脚本使用了尚未定义的变量，请检查拼写和赋值顺序。"
    if reason == "AttributeError":
        return "当前 CAD 对象不支持这个方法，请检查工作平面与实体类型。"
    if reason == "kernel_exit":
        return "几何计算进程提前退出，请核对运算复杂度与资源限制。"
    if lines := script_lines(trace):
        return f"CadQuery 脚本第 {lines[-1]} 行运行失败，请查看诊断详情。"
    if "\n" not in trace and len(trace) <= 140 and re.match(r"[\u4e00-\u9fff]", trace):
        return trace.rstrip("。") + "。"
    return "几何编译失败，请查看脚本诊断。" if stage == 3 else "几何校验失败，请查看体检详情。"


class Build(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False, strict=True)
    mode: Literal["generate", "reinforce", "tune", "code"] = "generate"
    prompt: str = Field(default="", max_length=2000)
    parent_id: str | None = Field(default=None, pattern="^[a-f0-9]{32}$")
    params: dict[str, bool | float | int] = Field(default_factory=dict, max_length=32)
    code: str = Field(default="", max_length=32768)
    strengthen: bool = False
    auto_repair: bool = False
    load_check: loads.LoadCheck | None = None
    approval: plans.Approval | None = None

    def design(self) -> dict:
        if self.mode == "generate":
            return {"mode": self.mode, "prompt": self.prompt.strip(), "strengthen": self.strengthen}
        result = {"mode": self.mode, "parent_id": self.parent_id}
        if self.load_check:
            result["load_check"] = self.load_check.model_dump()
        return result

    @model_validator(mode="after")
    def check(self):
        if self.approval and self.mode not in ("generate", "reinforce"):
            raise ValueError("仅 AI 生成和加强可以确认草图。")
        if self.mode in ("generate", "reinforce") and (self.code or self.params):
            raise ValueError("请在草图中调整尺寸，再确认生成。")
        if self.load_check and self.mode != "reinforce":
            raise ValueError("只有基于历史版本加强时才能进行同工况复算")
        if self.strengthen and self.mode != "generate":
            raise ValueError("仅新建零件可预先选择物理加强")
        if self.auto_repair and self.mode not in {"code", "tune"}:
            raise ValueError("生成任务已启用自动修复")
        if self.mode == "generate" and not self.prompt.strip():
            raise ValueError("请输入零件需求")
        if self.mode in ("tune", "reinforce") and not self.parent_id:
            raise ValueError("请选择一个已校验的零件")
        if self.mode == "tune" and not self.params:
            raise ValueError("缺少参数")
        if self.mode == "code" and not self.code.strip():
            raise ValueError("缺少 CadQuery 源码")
        return self


class PlanInput(Build):
    images: list[references.Reference] = Field(default_factory=list, max_length=3, repr=False)

    @model_validator(mode="after")
    def concept_only(self):
        if self.approval or self.mode not in ("generate", "reinforce"):
            raise ValueError("请使用设计需求或已有零件创建草图。")
        if self.images and self.mode != "generate":
            raise ValueError("参考图仅用于新设计。")
        return self


class Pipeline:
    def __init__(
        self,
        settings: Settings,
        store: Store,
        client: httpx.AsyncClient,
        owner: str,
        req: Build,
        llm_slots: asyncio.Semaphore,
        cad_slots: asyncio.Semaphore,
        *,
        failures: FailureStore | None = None,
        plan_cache: plans.PlanCache | None = None,
        images: list[references.Reference] | None = None,
    ):
        self.settings = settings
        self.store = store
        self.client = client
        self.owner = owner
        self.req = req
        self.job_id = uuid.uuid4().hex[:12]
        self.llm_slots = llm_slots
        self.cad_slots = cad_slots
        self.queue: asyncio.Queue = asyncio.Queue()
        self.stages = {}
        self.starts = {}
        self.repairs = []
        self.current = 1
        self.model_calls: list[provider.Invocation] = []
        self.retries = []
        self.manual_parameters: dict | None = None
        self.manual_source = req.code
        self.is_ai = req.mode in ("generate", "reinforce")
        self.failures = failures
        self.plan_cache = plan_cache
        self.images = images or []
        self.plan_mesh: dict = {}
        self.recipe: list[dict] = []
        self.last_code = req.code if req.mode == "code" else ""
        self.last_params: dict = {}

    @property
    def invocations(self) -> int:
        return len(self.model_calls)

    def emit(self, event: str, **data):
        # Raw traces can contain private designs. Only log fixed categories
        # and numeric locations from diagnostics.py, never the error text.
        if event == "step":
            logger.info(
                "job=%s mode=%s step=%d status=%s elapsed_ms=%d calls=%d",
                self.job_id,
                self.req.mode,
                data["index"],
                data["status"],
                data["elapsed_ms"],
                self.invocations,
            )
        elif event in ("failure", "repair"):
            logger.info(
                "job=%s event=%s repairs=%d calls=%d stage=%d reason=%s line=%s saved=%s",
                self.job_id,
                event,
                len(self.repairs),
                self.invocations,
                self.current,
                data["reason"],
                data["line"] or "-",
                data.get("saved", "-"),
            )
        elif event in ("complete", "plan"):
            logger.info(
                "job=%s event=%s repairs=%d calls=%d",
                self.job_id,
                event,
                len(self.repairs),
                self.invocations,
            )
        self.queue.put_nowait((event, data))

    async def fail(self, message: str, *, trace: str = "", reason: str = "", **extra):
        """Commit before sending the terminal SSE so an immediate reload is safe."""
        info = diagnostic(trace, self.current)
        if reason:
            info["reason"] = reason
        data = {
            "job_id": self.job_id,
            "index": self.current,
            "message": message,
            **info,
            **extra,
        }
        if trace:
            data["trace"] = trace
        saved = False
        if self.failures:
            # Do not serialize the Settings, request headers, provider responses
            # or any partial generation. Keep the last *submitted* script.
            draft = {
                **data,
                "mode": self.req.mode,
                "prompt": self.req.prompt if self.req.mode == "generate" else "",
                "code": self.last_code,
                "params": self.last_params,
                "llm_calls": self.invocations,
                "stages": list(self.stages.values()),
                "repairs": self.repairs,
                "retries": self.retries,
            }
            try:
                await asyncio.to_thread(self.failures.save, draft)
                saved = True
            except Exception:
                # A full disk or a locked DB cannot mask the actual CAD error.
                logger.warning("job=%s event=diagnostic_save_failed", self.job_id)
        self.emit("failure", **data, saved=saved)

    def step(self, i: int, status: str, detail: str):
        now = time.perf_counter()
        self.current = i
        if status == "running" and self.stages.get(i, {}).get("status") != "running":
            self.starts[i] = now
        previous = self.stages.get(i, {}).get("elapsed_ms", 0)
        duration = (now - self.starts.pop(i, now)) * 1000 if status in ("done", "error") else 0
        current = {"index": i, "status": status, "detail": detail, "elapsed_ms": round(previous + duration)}
        if i in (1, 2) and status != "skipped":
            role: ModelRole = "planner" if i == 1 else "worker"
            current["model"] = self.settings.target(role).model
        self.stages[i] = current
        self.emit("step", **current)

    def retry_notice(self, attempt: int, message: str):
        retry = {"stage": self.current, "attempt": attempt, "message": message}
        self.retries.append(retry)
        self.emit("retry", **retry)
        self.step(self.current, "running", message)

    async def call_model(self, role: ModelRole, messages: list[dict], json_mode: bool = False) -> str:
        # Keep each attempt's text separate. No partial Python survives a retry.
        detail = self.stages[self.current]["detail"]
        target = self.settings.target(role)
        if not target.configured:
            raise llm.LLMError(f"{target.model} 尚未配置。请检查 {target.key_name} 和模型地址。")
        for attempt in range(self.settings.llm_max_retries + 1):
            try:
                if attempt:
                    self.step(self.current, "running", detail)
                return await self.model_attempt(role, messages, json_mode)
            except llm.TransientError as exc:
                if attempt >= self.settings.llm_max_retries:
                    raise llm.LLMError(f"{target.model} · {exc} · 已耗尽 {attempt} 次网络重试") from exc
                wait = retry_delay(exc.retry_after, attempt)
                if wait > MAX_SERVER_WAIT:
                    raise llm.LLMError(f"{target.model} · {exc} · 服务要求长时间等待，请稍后重试") from exc
                notice = f"{target.model} · {exc} · {wait:.1f} 秒后重试 {attempt + 1}/{self.settings.llm_max_retries}"
                self.retry_notice(attempt + 1, notice)
                # Sleep outside the semaphore so unrelated builds can continue.
                await asyncio.sleep(wait)
            except (llm.IncompleteProgram, provider.ModelIdentityError):
                raise
            except llm.LLMError as exc:
                raise llm.LLMError(f"{target.model} · {exc}") from exc
        raise AssertionError("Unreachable retry state")

    async def model_attempt(self, role: ModelRole, messages: list[dict], json_mode: bool) -> str:
        chunks = []
        length = 0
        last = 0
        sent = 0
        waiting = self.llm_slots.locked()
        if waiting:
            active_detail = self.stages[self.current]["detail"]
            self.step(self.current, "running", "等待模型服务空闲")
        async with self.llm_slots:
            if waiting:
                self.step(self.current, "running", active_detail)
            call = provider.Invocation(role, self.settings.target(role).model, len(self.repairs))
            self.model_calls.append(call)
            async with aclosing(
                provider.completion(self.client, self.settings, call, messages, json_mode)
            ) as stream:
                async for delta in stream:
                    chunks.append(delta)
                    length += len(delta)
                    if (now := time.monotonic()) - last >= 0.12:
                        text = "".join(chunks)
                        if not json_mode and llm.repeating_tail(text):
                            raise llm.IncompleteProgram(
                                "检测到重复代码循环，已中止本轮推理。", reason="repetition"
                            )
                        self.emit("tokens", index=self.current, chars=length, call=self.invocations)
                        # Stream only Python once a declaration arrives, never any
                        # reasoning blocks. The full parsed script follows in source.
                        if self.current == 2 and self.settings.llm_stream and not json_mode:
                            text = re.sub(r"<think>[\s\S]*?(?:</think>|$)", "", text, flags=re.I)
                            start = re.search(r"(?m)^(?:import (?:cadquery|math)\b|PARAMS\s*=)", text)
                            if start:
                                available = text[start.start() :].split("```", 1)[0].rstrip("`")
                                if len(available) > sent:
                                    self.emit("code_delta", text=available[sent:])
                                    sent = len(available)
                        last = now
        return "".join(chunks)

    async def extract(self, prompt, previous):
        views = [ref.view for ref in self.images]
        prior = previous["spec"].get("concept", {}) if previous else {}
        visual = bool(views or prior.get("views") or prior.get("image_guided"))
        self.step(
            1, "running", f"检查 {len(views)} 张参考图与标注" if views else "提取尺寸、单位与装配公差"
        )
        # Images define the silhouette. A word like "hook" must not replace
        # the pictured object with the default J cross-section.
        profile = ""
        if not visual:
            if units.plain_annulus(prompt):
                profile = "washer"
            elif not previous and hanger.requested(prompt):
                profile = "hanger"
            elif strength.plain_hook(prompt):
                profile = "hook"
        strengthen = (
            self.req.strengthen
            or self.req.load_check is not None
            or bool(
                previous and (previous["issues"]["thin_walls"] or previous["issues"]["thin_load_conflict"])
            )
        )
        messages = llm.spec_messages(prompt, previous, strengthen=strengthen, visual=visual)
        if self.plan_cache is not None:
            try:
                messages = await asyncio.to_thread(
                    references.planning_messages, messages, self.images, profile
                )
            except ValueError as exc:
                raise llm.LLMError(str(exc)) from exc
            self.images = []
            self.emit(
                "progress",
                index=1,
                detail=f"结合 {len(views)} 张参考图识别轮廓、孔槽和尺寸"
                if views
                else "正在规划外形、主要特征和尺寸",
            )
        for correction in range(2):
            raw = ""
            try:
                raw = await self.call_model("planner", messages, True)
                if self.plan_cache is not None:
                    proposed, self.recipe = references.read_plan(raw, views, profile)
                else:
                    proposed = llm.read_spec(raw).model_dump()
                result = units.reconcile(proposed, prompt, reinforce=bool(previous) or strengthen)
                strength.preserve_fit(result, previous, thicken=strengthen)
                if self.plan_cache is not None:
                    locked = plans.keep_parent_controls(
                        result, previous["spec"] if previous else None, profile
                    )
                if profile == "washer":
                    dimensions = units.plain_annulus(prompt)
                    params = result["params"]
                    if set(dimensions) != set(params) or any(type(v) is bool for v in params.values()):
                        raise ValueError(f"Use exactly these independent dimensions in mm: {dimensions}")
                    if not 0 < params["inner_diameter_mm"] < params["outer_diameter_mm"]:
                        raise ValueError("内径必须大于零且小于外径，请核对垫圈尺寸。")
                    if not previous and not strengthen and params != dimensions:
                        raise ValueError(f"Preserve all requested values exactly: {dimensions}")
                if profile == "hanger":
                    hanger.validate_controls(result["params"])
                    result["fit_profile"] = hanger.PROFILE
                    result["labels"] = hanger.LABELS.copy()
                    result["constraints"] = [hanger.FIT, hanger.NOTICE]
                if profile == "hook":
                    strength.check_hook_controls(result["params"])
                    result["labels"] = strength.HOOK_LABELS.copy()
                    result["constraints"] = [
                        "按单个开口挂钩理解，未指定安装方式。",
                        *result["constraints"],
                    ][:30]
                if self.plan_cache is not None:
                    concept = result["concept"]
                    concept["image_guided"] = visual
                    concept["profile"] = profile
                    concept["sources"] = references.sources(result, prompt)
                    concept["locked"] = locked
                    self.emit("progress", index=1, detail="正在合并草图几何体，核对孔槽与外形尺寸")
                    self.plan_mesh = await plans.draw(self.settings, self.cad_slots, result, self.recipe)
                break
            except (llm.LLMError, ValueError) as exc:
                # Provider/auth errors and exhausted network retries are terminal.
                # Only incomplete text or a faulty spec merits a correction.
                if not raw and not isinstance(exc, llm.IncompleteProgram):
                    raise
                if correction:
                    raise llm.LLMError(f"工程参数校正后仍不可用 · {exc}") from exc
                detail = f"正在重新提取参数 · {str(exc)[:180]}"
                self.retry_notice(1, detail)
                if raw and self.plan_cache is None:
                    messages.append({"role": "assistant", "content": raw[:4000]})
                messages.append(
                    {
                        "role": "user",
                        "content": f"Correct this validation error: {exc}. Return the entire specification with every required JSON field.",
                    }
                )
        result["load_kg"] = strength.declared_load(prompt)
        if strengthen:
            result["strengthen"] = True
        if previous:
            result["load_kg"] = previous["spec"].get("load_kg")
            result["tolerance_mm"] = previous["spec"]["tolerance_mm"]
        if self.req.load_check:
            result["load_kg"] = self.req.load_check.load_kg
        note = f"已解析 {len(result['params'])} 个可调参数"
        if self.plan_cache is not None:
            note += " · 草图待确认"
        if result.get("corrections"):
            note += f" · 校正 {len(result['corrections'])} 项"
        self.step(1, "done", note)
        if self.plan_cache is None:
            self.emit("spec", spec=result)
        return result

    async def write_source(
        self, prompt: str, spec: dict, previous: dict | None, repair: dict | None, attempt: int
    ) -> str:
        self.step(2, "running", f"第 {attempt} / 3 轮自动修复" if attempt else "编写 CadQuery 脚本")
        try:
            edit = None
            if self.req.mode in ("code", "tune") and repair:
                edit = llm.literal_blend(
                    self.manual_source, self.repairs[0]["trace"], self.manual_parameters, attempt
                ) or llm.literal_alignment(self.manual_source, self.repairs[0]["trace"])
            if edit:
                self.step(2, "running", f"第 {attempt} / 3 轮 · 仅修正 {edit.method} 尺寸")
                messages = edit.messages(repair["error"])
            elif self.is_ai:
                messages = llm.code_messages(prompt, spec, previous, repair)
            else:
                # Explicit editor consent. Never send the unrelated open part.
                repair_context = (
                    "Fix this failure. Preserve function and the literal PARAMS."
                    f"\nStage {repair['stage']}: {repair['error'][-3400:]}"
                )
                repair_context += "\n" + "\n".join(failing_statements(repair["code"], repair["error"]))
                if self.manual_parameters:
                    repair_context += f"\nUse exactly PARAMS = {self.manual_parameters}"
                repair_context += "\n" + llm.repair_hint(
                    repair, self.manual_parameters or spec.get("params")
                )
                if self.req.mode == "tune":
                    target = {**spec["params"], **self.req.params}
                    repair_context += f"\nApply these exact parameters: {target}"
                messages = [
                    {"role": "system", "content": llm.CODE_PROMPT},
                    {"role": "user", "content": "Repair this CadQuery script using the diagnostic below."},
                    {"role": "assistant", "content": repair["code"][:16000]},
                    {"role": "user", "content": repair_context},
                ]
            raw = await self.call_model("worker", messages, json_mode=bool(edit))
            code = edit.apply(raw) if edit else llm.strip_fences(raw)
            if not code:
                raise llm.IncompleteProgram("模型没有返回可用脚本。", reason="empty_source")
            if len(code) > 32768:
                raise llm.IncompleteProgram("脚本超过 32,768 字符，请精简。", reason="source_length")
        except llm.LLMError:
            raise
        except (KeyError, ValueError, TypeError) as exc:
            raise llm.LLMError("代码生成上下文无效，请核对工程参数。") from exc
        self.emit("source", code=code)
        self.step(
            2, "done", f"{len(code.splitlines())} 行 Python" + (f" · 修复 {attempt} 次" if attempt else "")
        )
        return code

    def geometry_request(
        self, code: str, prompt: str, spec: dict, prev: dict | None, repairing: bool
    ) -> dict:
        req = self.req
        payload = {
            "op": "compile",
            "code": code,
            "params": req.params if req.mode == "tune" else {},
        }
        if self.is_ai:
            payload["expected"] = spec["params"]
        elif repairing and req.mode == "code" and self.manual_parameters:
            payload["expected"] = self.manual_parameters
        elif repairing and req.mode == "tune":
            payload["expected"] = {**spec["params"], **req.params}
        if self.is_ai or (req.mode == "tune" and prev.get("intent_checks")):
            concept = spec.get("concept", {})
            visual = bool(concept.get("views") or concept.get("image_guided"))
            payload["intent"] = {
                "visual": visual,
                "prompt": prompt,
                "labels": spec["labels"],
                "tolerance_mm": spec["tolerance_mm"],
                "orthogonal_grip": (
                    not visual
                    and llm.orthogonal_fit(prompt)
                    and not any(key.endswith("_deg") for key in spec["params"])
                    if req.mode == "generate"
                    else bool(prev and prev.get("orthogonal_grip"))
                ),
            }
            # The kernel already understands explicit feature constraints. Send
            # the disclosed design assumption separately from saved user text.
            # Do not impose it on unrelated edits or previous open-ended designs.
            if hanger.applies(spec):
                payload["intent"]["prompt"] += "。" + hanger.FIT
        return payload

    async def checked_geometry(self, payload: dict, spec: dict, previous: dict | None) -> tuple[dict, dict]:
        task = "在隔离进程中构建 B-Rep 并检查自干涉"
        self.step(3, "running", "排队等待几何内核" if self.cad_slots.locked() else task)
        async with self.cad_slots, aclosing(wire.request(self.settings.kernel_socket, payload)) as events:
            try:
                if self.stages[3]["detail"] == "排队等待几何内核":
                    self.emit("progress", index=3, detail=task)
                info = await anext(events, None)
                if not info or info["event"] != "compiled":
                    raise wire.KernelError("CAD 服务未返回已编译实体")
            except (IndexError, KeyError, ValueError) as exc:
                raise wire.KernelError("无法解析建模结果，请检查参数与源码。") from exc
            if self.req.mode == "code" and self.manual_parameters is None:
                self.manual_parameters = info["params"]
            self.last_params = info["params"]
            if self.req.mode == "tune":
                self.last_code = info["code"]
            self.step(3, "done", "OCCT · 单一有效实体")
            self.step(4, "running", "导出并回读 STL / STEP，检测流形与壁厚")
            try:
                async for event in events:
                    if event["event"] == "progress":
                        self.emit("progress", index=4, detail=event["detail"])
                    elif event["event"] == "result":
                        if not event.get("stl") or not event.get("step"):
                            raise wire.KernelError("几何文件缺失，请重新导出。")
                        dfm = event["dfm"]
                        if (
                            not all(
                                dfm.get(k)
                                for k in ("watertight", "manifold", "consistent_winding", "step_valid")
                            )
                            or dfm.get("self_intersections") is not False
                            or dfm.get("step_self_interference") is not False
                            or dfm.get("solid_count") != 1
                        ):
                            raise wire.KernelError("未通过单实体、水密性或拓扑校验。")
                        if "intent" in payload and hanger.applies(spec):
                            if issue := hanger.mismatch(info["params"], spec["tolerance_mm"], dfm):
                                raise wire.KernelError(issue)
                        if self.is_ai and spec.get("strengthen"):
                            if issue := strength.reinforcement_issue(dfm["wall"], previous):
                                raise wire.KernelError(issue)
                        elif self.is_ai and previous:
                            if issue := strength.overhang_issue(dfm, previous):
                                raise wire.KernelError(issue)
                        return info, event
            except (IndexError, KeyError, ValueError) as exc:
                raise wire.KernelError("几何校验报告无效，无法发布文件。") from exc
            raise wire.KernelError("CAD 服务未返回完整结果")

    async def reference_stress(self, revision: str, case: loads.LoadCheck) -> dict:
        self.step(1, "running", "按指定支点和载荷复算原版应力")
        try:
            async with self.cad_slots:
                files = await asyncio.gather(
                    *(
                        asyncio.to_thread(self.store.verified_bytes, self.owner, revision, ext)
                        for ext in ("stl", "step")
                    )
                )
                baseline = loads.summary(
                    await loads.evaluate(self.settings.kernel_socket, case, (files[0], files[1]))
                )
        except wire.KernelError as exc:
            self.step(1, "error", "原版静力复算失败")
            raise llm.LLMError(f"原版静力复算失败 · {str(exc).splitlines()[-1][:220]}") from exc
        if baseline["peak_mpa"] <= case.allowable_mpa:
            raise llm.LLMError("原版复算峰值未超出当前应力阈值，已停止本次加强。请核对工况。")
        return baseline

    async def build(self):
        start = time.perf_counter()
        req = self.req
        accepted = None
        if req.approval:
            if self.plan_cache is None or not self.settings.configured:
                raise llm.LLMError("模型连接不可用，请检查配置，原方案未提交。")
            accepted = self.plan_cache.consume(self.owner, req.design(), req.approval)
        prev = None
        if req.parent_id and req.mode != "generate":
            prev = await asyncio.to_thread(self.store.get, self.owner, req.parent_id)
        prompt = req.prompt.strip() if not prev else prev["prompt"]
        previous = None
        baseline = None
        case = req.load_check
        if req.mode == "reinforce":
            dfm = prev["dfm"]
            previous = {
                "spec": prev["spec"],
                "code": prev["code"],
                "issues": {
                    "min_wall_mm": dfm["wall"]["min_mm"],
                    "wall_limit_mm": dfm["wall"]["threshold_mm"],
                    "overhang_area_pct": dfm["overhang"]["area_pct"],
                    "overhang_area_mm2": dfm["overhang"]["area_mm2"],
                    "severe_overhang": dfm["overhang"]["severe"],
                    "thin_walls": dfm["wall"]["thin"],
                    "thin_load_conflict": all(strength.request_risk(prompt)),
                    "dimensions_mm": dfm["dimensions_mm"],
                },
            }
            if case:
                baseline = accepted.baseline if accepted else await self.reference_stress(prev["id"], case)
                previous["issues"]["load_check"] = {**case.model_dump(), "before": baseline}
        # Do not transmit a private prompt or charge the planner if another
        # required stage lacks its credential. Local compilation stays usable.
        if self.is_ai and not self.settings.configured:
            missing = dict.fromkeys(
                t.key_name for role in MODEL_ROLES if not (t := self.settings.target(role)).configured
            )
            raise llm.LLMError(
                "尚未配置模型。请在服务端 .env 设置 "
                + "、".join(missing)
                + " 并检查模型地址。未发起模型请求。"
            )
        if self.is_ai:
            if accepted:
                spec = accepted.spec
                spec["concept"].update(plan_id=accepted.id, version=accepted.version)
                self.model_calls = accepted.calls
                self.retries = accepted.retries
                self.stages[1] = {**accepted.stage, "detail": f"已确认草图与 {len(spec['params'])} 个参数"}
                self.emit("step", **self.stages[1])
                self.emit("spec", spec=spec)
            else:
                spec = await self.extract(prompt, previous)
                if self.plan_cache is not None:
                    plan = self.plan_cache.save(
                        owner=self.owner,
                        request=req.design(),
                        spec=spec,
                        recipe=self.recipe,
                        mesh=self.plan_mesh,
                        stage=self.stages[1],
                        calls=self.model_calls,
                        retries=self.retries,
                        baseline=baseline,
                        elapsed_ms=round((time.perf_counter() - start) * 1000),
                    )
                    self.emit("plan", plan=plan.public())
                    return
            code = ""
        else:
            spec = (
                prev["spec"]
                if prev
                else {
                    "title": "自定义零件",
                    "params": {},
                    "labels": {},
                    "tolerance_mm": 0.3,
                    "constraints": [],
                    "load_kg": None,
                }
            )
            self.step(1, "skipped", "沿用工程参数" if prev else "直接编译代码")
            code = prev["code"] if req.mode == "tune" else req.code
            if req.mode == "tune" and req.auto_repair:
                self.manual_source = code
                self.manual_parameters = {**spec["params"], **req.params}
            self.step(2, "skipped", "更新 PARAMS" if req.mode == "tune" else "使用编辑器中的源码")
        repair = None
        max_repairs = (
            3 if self.is_ai or (req.auto_repair and self.settings.target("worker").configured) else 0
        )
        for attempt in range(max_repairs + 1):
            try:
                if self.is_ai or repair:
                    code = await self.write_source(prompt, spec, previous, repair, attempt)
                self.last_code = code
                payload = self.geometry_request(code, prompt, spec, prev, bool(repair))
                self.last_params = payload.get("expected") or (
                    {**spec["params"], **req.params} if req.mode == "tune" else {}
                )
                info, output = await self.checked_geometry(payload, spec, previous)
                if case and baseline:
                    self.emit("progress", index=4, detail="对加强版施加相同载荷，比较两版峰值应力")
                    async with self.cad_slots:
                        after = await loads.evaluate(
                            self.settings.kernel_socket, case, (output["stl"], output["step"])
                        )
                    output["dfm"]["load_check"] = loads.compare(case, baseline, after)
                break
            except (wire.KernelError, llm.IncompleteProgram) as exc:
                if isinstance(exc, wire.KernelError):
                    if exc.params:
                        self.last_params = exc.params
                    if req.mode == "tune" and exc.source:
                        self.last_code = exc.source
                if (
                    req.mode == "code"
                    and isinstance(exc, wire.KernelError)
                    and self.manual_parameters is None
                ):
                    self.manual_parameters = exc.params
                detail = (
                    geometry_feedback(str(exc), self.current)
                    if isinstance(exc, wire.KernelError)
                    else str(exc).splitlines()[-1][:180]
                )
                self.step(self.current, "error", detail)
                if attempt >= max_repairs:
                    raise
                info = (
                    {"reason": exc.reason, "line": None}
                    if isinstance(exc, llm.IncompleteProgram)
                    else diagnostic(str(exc), self.current)
                )
                repair = {
                    **info,
                    "stage": self.current,
                    "incomplete": isinstance(exc, llm.IncompleteProgram),
                    "code": code,
                    "error": str(exc),
                    "repeated": any(
                        r["trace"].splitlines()[-1] == str(exc).splitlines()[-1] for r in self.repairs
                    ),
                }
                failure = {
                    "round": attempt + 1,
                    "stage": self.current,
                    "trace": str(exc),
                    **info,
                }
                self.repairs.append(failure)
                self.emit("repair", **failure)
        params = info["params"]
        if req.mode == "code" and set(params) != set(spec["params"]):
            # A pasted standalone program must not inherit the unrelated
            # load constraints or labels of a previously opened part.
            spec = {
                "title": "自定义零件",
                "labels": {},
                "tolerance_mm": 0.3,
                "constraints": [],
                "load_kg": None,
            }
            prompt = req.prompt.strip()
        spec = {
            **spec,
            "params": params,
            "labels": {k: str(v)[:36] for k, v in spec["labels"].items() if k in params},
        }
        dfm = output["dfm"]
        screened = bool(spec.get("strengthen")) and self.is_ai
        dfm["strength"] = strength.assess(prompt, spec, dfm["wall"], screened)
        dfm["needs_attention"] |= dfm["strength"]["level"] != "none"
        self.emit("progress", index=4, detail="正在保存已回读的 STL 和 STEP")
        # The terminal stage is not sent until the atomic save succeeds.
        duration = round((time.perf_counter() - self.starts[4]) * 1000)
        terminal = {
            **self.stages[4],
            "status": "done",
            "detail": f"水密 · {dfm['triangles']:,} 个三角面",
            "elapsed_ms": self.stages[4]["elapsed_ms"] + duration,
        }
        meta = {
            "id": uuid.uuid4().hex,
            "created": round(time.time() * 1000),
            "kind": req.mode,
            "parent_id": prev["id"] if prev else None,
            "prompt": prompt,
            "spec": spec,
            "defaults": prev["defaults"] if req.mode == "tune" else params,
            "code": info["code"],
            "dfm": dfm,
            "model": " → ".join(dict.fromkeys(c.model for c in self.model_calls)) or None,
            "llm_routing": self.settings.llm_routing if self.model_calls else None,
            "model_calls": [asdict(c) for c in self.model_calls],
            "llm_calls": self.invocations,
            "intent_checks": "intent" in payload,
            "orthogonal_grip": payload.get("intent", {}).get("orthogonal_grip", False),
            "repairs": self.repairs,
            "retries": self.retries,
            "stages": [self.stages[1], self.stages[2], self.stages[3], terminal],
            "elapsed_ms": round((time.perf_counter() - start) * 1000)
            + (accepted.elapsed_ms if accepted else 0),
        }
        cancelled = Event()
        try:
            await asyncio.to_thread(
                self.store.save, self.owner, meta, output["stl"], output["step"], cancelled
            )
        except asyncio.CancelledError:
            cancelled.set()
            raise
        except (OSError, ValueError) as exc:
            self.step(4, "error", "保存失败，保留上一版本")
            detail = (
                "存储容量已满，请清理旧版本或提高容量。"
                if "存储空间" in str(exc)
                else "保存失败，请检查磁盘容量和权限。"
            )
            await self.fail(detail, reason="storage")
            return
        self.stages[4] = terminal
        self.emit("step", **terminal)
        self.emit("complete", part=meta)

    async def produce(self):
        try:
            await self.build()
        except asyncio.CancelledError:
            logger.info(
                "job=%s event=cancelled stage=%d repairs=%d calls=%d",
                self.job_id,
                self.current,
                len(self.repairs),
                self.invocations,
            )
            raise
        except provider.ModelIdentityError as exc:
            logger.warning(
                "job=%s stage=%s rejected model identity %s", self.job_id, self.current, exc.diagnostic
            )
            self.step(self.current, "error", str(exc))
            await self.fail(str(exc), reason="model_identity", identity=exc.diagnostic)
        except plans.StalePlan:
            self.step(1, "error", "草图已更新、已使用或已过期")
            self.emit(
                "failure",
                job_id=self.job_id,
                index=1,
                reason="expired_plan",
                line=None,
                message="草图已更新、已使用或已过期。请重新核对方案，未发起模型请求。",
            )
        except llm.LLMError as exc:
            final = "已用完 3 轮自动修复。" if len(self.repairs) == 3 else ""
            if self.stages.get(self.current, {}).get("status") != "error":
                self.step(self.current, "error", str(exc))
            reason = exc.reason if isinstance(exc, llm.IncompleteProgram) else ""
            await self.fail(final + str(exc), reason=reason)
        except wire.KernelError as exc:
            final = "已用完 3 轮自动修复。" if len(self.repairs) == 3 else ""
            await self.fail(
                final + geometry_feedback(str(exc), self.current) + "未发布文件。",
                trace=str(exc),
            )
        except ArtifactMismatch:
            self.step(self.current, "error", "历史版本完整性校验失败")
            await self.fail("历史版本文件已损坏，请选择其他版本或重新编译原始代码。", reason="artifact")
        except FileNotFoundError:
            self.step(self.current, "error", "版本或内核不可用")
            await self.fail("找不到该版本或 CAD 内核未就绪，请刷新并检查服务状态。", reason="unavailable")
        except (OSError, ConnectionError) as exc:
            self.step(self.current, "error", "无法保存或连接几何内核")
            msg = "模型存储空间已满" if "存储空间" in str(exc) else "无法访问 CAD 内核或文件存储"
            await self.fail(msg, reason="io")
        except Exception as exc:
            logger.error("job=%s event=internal frames=%s", self.job_id, service_frames(exc.__traceback__))
            self.step(self.current, "error", "构建异常")
            await self.fail("构建异常，未发布文件。请检查 API 日志。", reason="internal")
        finally:
            self.queue.put_nowait(None)

    async def events(self):
        async with aclosing(self.packets()) as packets:
            async for packet in packets:
                if packet is None:
                    yield ": keep-alive\n\n"
                else:
                    event, data = packet
                    yield f"event: {event}\ndata: {llm.compact(data)}\n\n"

    async def packets(self):
        """One producer for HTTP streaming and isolated server-side acceptance runs."""
        producer = asyncio.create_task(self.produce())
        try:
            while True:
                try:
                    item = await asyncio.wait_for(self.queue.get(), timeout=10)
                except TimeoutError:
                    yield None
                    continue
                if item is None:
                    break
                yield item
        finally:
            producer.cancel()
            await asyncio.gather(producer, return_exceptions=True)
