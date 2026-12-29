"""User-specified load cases with optional, reproducible screening references."""

from __future__ import annotations

import math
from contextlib import aclosing
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from . import materials, wire

Axis = Literal["-X", "+X", "-Y", "+Y", "-Z", "+Z"]


class StressSettings(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)
    load_kg: float = Field(default=1, gt=0, le=5000)
    fixed: Axis = "-Z"
    direction: Axis = "-Z"
    material: str | None = Field(default=None, exclude_if=lambda v: v is None)

    @field_validator("material")
    @classmethod
    def known_material(cls, value: str | None) -> str | None:
        if value is not None and value not in materials.FILAMENTS:
            raise ValueError("请选择列表中的打印材料，或留空使用默认参数。")
        return value


class LoadCheck(StressSettings):
    """A reinforcement case always needs explicit, reproducible inputs."""

    load_kg: float = Field(gt=0, le=5000)
    fixed: Axis
    direction: Axis
    allowable_mpa: float = Field(gt=0, le=1_000_000)
    reference_divisor: int | None = Field(default=None, exclude_if=lambda v: v is None)

    @model_validator(mode="after")
    def verify_reference(self):
        if self.reference_divisor is not None and (
            self.material is None
            or self.reference_divisor != materials.REFERENCE_DIVISOR
            or self.allowable_mpa != materials.FILAMENTS[self.material].reference_mpa
        ):
            raise ValueError("自动参考值与材料数据不一致，请重新选择材料并求解。")
        return self


async def evaluate(path: Path, case: StressSettings, files: tuple[bytes, bytes]) -> dict:
    inputs = case.model_dump(include=set(StressSettings.model_fields))
    payload = {"op": "stress", "settings": inputs}
    async with aclosing(wire.request(path, payload, files)) as results:
        result = await anext(results, None)
    if (
        not result
        or result.get("event") != "result"
        or not all(result.get(k) == v for k, v in inputs.items())
        or result.get("material") != case.material
        or result.get("young_mpa") != materials.young_mpa(case.material)
        or result.get("poisson") != materials.POISSON
    ):
        raise wire.KernelError("静力结果与材料或载荷工况不一致。")
    for key in ("peak_mpa", "displacement_mm", "scale_mpa", "force_n", "elements", "nodes"):
        n = result.get(key)
        if type(n) not in (float, int) or not math.isfinite(n) or n <= 0:
            raise wire.KernelError("静力结果无效，请核对模型和边界条件。")
    return result


def summary(result: dict) -> dict:
    """Only scalar observations reach the provider or the revision manifest."""
    return {key: result[key] for key in ("peak_mpa", "displacement_mm", "elements", "nodes")}


def compare(case: LoadCheck, before: dict, after: dict) -> dict:
    previous, current = before["peak_mpa"], after["peak_mpa"]
    if current >= previous or current > case.allowable_mpa:
        raise wire.KernelError(
            f"Same load case, peak stress {previous:.5g} → {current:.5g} MPa. "
            f"Reduce below the previous peak and to at most {case.allowable_mpa:g} MPa. "
            "Strengthen the load path, keep all fit dimensions and boundary conditions."
        )
    return {
        **case.model_dump(),
        "before": summary(before),
        "after": summary(after),
        "reduction_pct": round(100 * (1 - current / previous), 3),
    }
