"""Session-owned, short-lived preflight plans. A plan cannot be downloaded as a part."""

from __future__ import annotations

import asyncio
import copy
import re
import time
import uuid
from contextlib import aclosing
from dataclasses import dataclass, replace
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from . import llm, provider, sketch, wire
from .config import Settings

HEX_ID = Annotated[str, Field(pattern=r"^[a-f0-9]{32}$")]
TTL_SECONDS = 3600


class Approval(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    plan_id: HEX_ID
    version: HEX_ID
    confirmed: Literal[True]

    @field_validator("confirmed", mode="before")
    @classmethod
    def explicit_confirmation(cls, value):
        if value is not True:
            raise ValueError("请先核对草图并明确确认。")
        return value


class Changes(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)
    version: HEX_ID
    params: dict[str, int | float | bool] = Field(min_length=1, max_length=32)
    tolerance_mm: float = Field(ge=0, le=10)


class StalePlan(ValueError):
    pass


def keep_parent_controls(spec: dict, parent: dict | None, profile: str) -> list[str]:
    """Reinforce the dimensions actually used, even after an earlier human edit."""
    locked = ["cable_slot"] if profile == "hanger" else []
    if not parent:
        return locked
    spec["tolerance_mm"] = parent["tolerance_mm"]
    for name, value in parent["params"].items():
        if type(value) is not bool and re.fullmatch(
            r"(?:(?:wall|base|bottom|arm|hook)_)?thickness_mm|wall_mm|(?:fillet|chamfer)(?:_radius)?_mm",
            name,
        ):
            continue
        if name not in spec["params"]:
            if parent.get("concept"):
                raise ValueError(f"加强方案需保留原装配参数 {name}。")
            continue
        locked.append(name)
        candidate = spec["params"][name]
        if type(candidate) is not type(value) or candidate != value:
            spec.setdefault("corrections", []).append(
                {"parameter": name, "from": candidate, "to": value, "source": "沿用已核对的原版参数"}
            )
            spec["params"][name] = value
        if name in parent.get("labels", {}):
            spec["labels"][name] = parent["labels"][name]
    return locked


async def draw(settings: Settings, slots: asyncio.Semaphore, spec: dict, recipe: list[dict]) -> dict:
    if "tolerance_mm" in spec["params"]:
        raise ValueError("请将装配间隙放在独立的 tolerance_mm 字段中。")
    concept = spec["concept"]
    profile = concept["profile"]
    items = sketch.measured_profile(spec, profile) if profile else recipe
    try:
        shapes, used = sketch.primitives(items, spec["params"], spec["tolerance_mm"])
    except ValidationError as exc:
        raise ValueError("草图几何体格式不正确。") from exc
    concept["unlinked"] = [] if profile else [k for k in spec["params"] if k not in used]
    if not profile:
        concept["layout"] = shapes
    async with (
        slots,
        aclosing(wire.request(settings.kernel_socket, {"op": "sketch", "shapes": shapes})) as events,
    ):
        try:
            event = await anext(events, None)
            if not event or "mesh" not in event:
                raise wire.KernelError("草图计算没有返回完整的顶点和面。")
            mesh = event["mesh"]
        except wire.KernelError as exc:
            if "app.sandbox.GeometryFailure" not in str(exc):
                raise
            raise ValueError("草图为空或过于复杂。请简化轮廓并检查开孔、壁厚和尺寸关系。") from exc
    concept["dimensions_mm"] = mesh["dimensions_mm"]
    missed = mesh.pop("missed_cuts", [])
    if missed:
        indices = "、".join(map(str, missed))
        raise ValueError(f"第 {indices} 个几何操作未切到材料。请核对开孔或槽的位置、方向和尺寸。")
    return mesh


@dataclass
class Plan:
    owner: str
    request: dict
    spec: dict
    recipe: list[dict]
    mesh: dict
    stage: dict
    calls: list[provider.Invocation]
    retries: list[dict]
    elapsed_ms: int
    id: str
    version: str
    expires: int
    baseline: dict | None

    def public(self) -> dict:
        return {
            "id": self.id,
            "version": self.version,
            "expires": self.expires,
            "request": self.request,
            "spec": self.spec,
            "mesh": self.mesh,
            "llm_calls": len(self.calls),
            "stage": self.stage,
        }

    async def revise(self, cfg: Settings, slots: asyncio.Semaphore, changes: Changes) -> Plan:
        if changes.version != self.version:
            raise StalePlan
        spec = copy.deepcopy(self.spec)
        values = changes.params
        old = spec["params"]
        if values.keys() != old.keys() or any(
            (type(v) is bool) != (type(old[k]) is bool) for k, v in values.items()
        ):
            raise ValueError("只能修改方案中已有的尺寸，不能改变参数名称或类型。")
        if self.request["mode"] == "reinforce" and changes.tolerance_mm != spec["tolerance_mm"]:
            raise ValueError("加强时请保留原装配间隙。")
        for k, v in values.items():
            if v != old[k] and k in spec["concept"].get("locked", []):
                raise ValueError("请保留锁定的装配尺寸与功能。")
            if (
                k.endswith("_mm")
                and v != old[k]
                and v <= 0
                and old[k] > 0
                and not any(w in k for w in ("offset", "position", "clearance", "gap"))
            ):
                raise ValueError("长度、直径或厚度需为正数。")
            if v != old[k]:
                spec["concept"]["sources"][k] = "edited"
        if changes.tolerance_mm != spec["tolerance_mm"]:
            spec["concept"]["sources"]["tolerance_mm"] = "edited"
        spec["params"] = values
        spec["tolerance_mm"] = changes.tolerance_mm
        try:
            spec["params"] = llm.EngineeringSpec.model_validate(spec).params
        except ValidationError as exc:
            raise ValueError("请核对尺寸范围和数量，计数必须为整数。") from exc
        mesh = await draw(cfg, slots, spec, self.recipe)
        return replace(self, spec=spec, mesh=mesh, version=uuid.uuid4().hex)


class PlanCache:
    """Single-process API. Compare versions and consume without intervening awaits."""

    def __init__(self):
        self.items: dict[str, Plan] = {}
        self.timers: dict[str, asyncio.TimerHandle] = {}

    def forget(self, key: str):
        self.items.pop(key, None)
        if handle := self.timers.pop(key, None):
            handle.cancel()

    def save(self, *, owner: str, **data) -> Plan:
        owned = [k for k, p in self.items.items() if p.owner == owner]
        if len(owned) >= 3:
            self.forget(owned[0])
        if len(self.items) >= 48:
            self.forget(next(iter(self.items)))
        key = uuid.uuid4().hex
        plan = Plan(
            owner=owner,
            id=key,
            version=uuid.uuid4().hex,
            expires=int((time.time() + TTL_SECONDS) * 1000),
            **data,
        )
        self.items[key] = plan
        self.timers[key] = asyncio.get_running_loop().call_later(TTL_SECONDS, self.forget, key)
        return plan

    def get(self, owner: str, key: str) -> Plan:
        value = self.items.get(key)
        if not value or value.owner != owner or value.expires <= time.time() * 1000:
            raise StalePlan
        return value

    def update(self, original: Plan, revised: Plan):
        if self.get(original.owner, original.id) is not original:
            raise StalePlan
        self.items[original.id] = revised

    def verify(self, owner: str, request: dict, check: Approval) -> Plan:
        plan = self.get(owner, check.plan_id)
        if plan.request != request or plan.version != check.version or check.confirmed is not True:
            raise StalePlan
        return plan

    def consume(self, owner: str, request: dict, check: Approval) -> Plan:
        plan = self.verify(owner, request, check)
        self.forget(check.plan_id)
        return plan
