"""A bounded, declarative design sketch. No Python evaluation or file exporters."""

from __future__ import annotations

import ast
import math
import operator
import re
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter

from . import hanger

Scalar = float | Annotated[str, Field(min_length=1, max_length=112)]
Vector = Annotated[list[Scalar], Field(min_length=3, max_length=3)]
OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv}


class Placement(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False, strict=True)
    op: Literal["add", "cut"] = "add"
    center: Vector
    rotation: Vector = [0.0, 0.0, 0.0]
    enabled_by: str | None = Field(default=None, pattern=r"^[A-Za-z][A-Za-z0-9_]{0,47}$")


class Solid(Placement):
    kind: Literal["box", "cylinder", "ellipsoid", "cone"]
    size: Vector


Point = Annotated[list[Scalar], Field(min_length=2, max_length=2)]


class Prism(Placement):
    kind: Literal["prism"]
    outline: list[Point] = Field(min_length=3, max_length=32)
    height: Scalar


Primitive = Annotated[Solid | Prism, Field(discriminator="kind")]
primitive = TypeAdapter(Primitive)


def scalar(value: str | float, controls: dict, used: set[str]) -> float:
    """Read plain arithmetic over declared numeric controls. No calls or attributes."""

    def read(node: ast.AST) -> float:
        if isinstance(node, ast.Name):
            if type(controls.get(node.id)) not in (int, float):
                raise ValueError("草图引用了未声明的尺寸。")
            used.add(node.id)
            return float(controls[node.id])
        if isinstance(node, ast.Constant) and type(node.value) in (int, float):
            return float(node.value)
        if isinstance(node, ast.BinOp) and type(node.op) in OPS:
            return OPS[type(node.op)](read(node.left), read(node.right))
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
            return read(node.operand) * (-1 if isinstance(node.op, ast.USub) else 1)
        raise ValueError("草图公式仅允许尺寸名称和四则运算。")

    if not isinstance(value, str):
        return value
    if not re.fullmatch(r"[a-zA-Z0-9_()+*/. -]{1,112}", value):
        raise ValueError("草图尺寸公式含有无效字符。")
    try:
        node = ast.parse(value.strip(), mode="eval")
        if len(list(ast.walk(node))) > 60:
            raise ValueError("草图公式过长。")
        result = read(node.body)
    except (ArithmeticError, SyntaxError, RecursionError) as exc:
        raise ValueError("请检查草图公式中的尺寸或除数。") from exc
    if not math.isfinite(result):
        raise ValueError("草图尺寸不是有限值。")
    return result


def simple_outline(points: list[list[float]]) -> list[list[float]]:
    """Reject self-crossing edges instead of letting a polygon fill rule hide them."""
    if points[0] == points[-1]:
        points = points[:-1]
    if len(points) < 3 or len({tuple(p) for p in points}) != len(points):
        raise ValueError("轮廓缺少顶点或有重合的顶点。")
    if any(abs(coord) > 50000 for p in points for coord in p):
        raise ValueError("截面轮廓尺寸超出范围。")

    def cross(a, b, c):
        return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])

    edges = list(zip(points, points[1:] + points[:1], strict=True))
    for i, (a, b) in enumerate(edges):
        for j in range(i + 2, len(edges)):
            if i == 0 and j == len(edges) - 1:
                continue
            c, d = edges[j]
            if any(max(a[k], b[k]) < min(c[k], d[k]) or max(c[k], d[k]) < min(a[k], b[k]) for k in (0, 1)):
                continue
            if cross(a, b, c) * cross(a, b, d) <= 0 and cross(c, d, a) * cross(c, d, b) <= 0:
                raise ValueError("截面轮廓有交叉，请核对开槽位置和厚度。")
    area = sum(a[0] * b[1] - b[0] * a[1] for a, b in edges)
    if abs(area) < 1e-6:
        raise ValueError("截面轮廓没有有效面积。")
    return points if area > 0 else points[::-1]


def primitives(items: list[dict], params: dict, tolerance: float) -> tuple[list[dict], set[str]]:
    controls = {**params, "tolerance_mm": tolerance}
    used: set[str] = set()
    shapes = []
    if not 1 <= len(items) <= 48:
        raise ValueError("请用 1 至 48 个几何体表示主要轮廓。")
    for entry in items:
        p = primitive.validate_python(entry)
        if p.enabled_by:
            if type(params.get(p.enabled_by)) is not bool:
                raise ValueError("草图开关必须引用一个布尔参数。")
            used.add(p.enabled_by)
            if not params[p.enabled_by]:
                continue
        center, rotation = [[scalar(v, controls, used) for v in vec] for vec in (p.center, p.rotation)]
        other = {}
        if isinstance(p, Prism):
            outline = simple_outline([[scalar(v, controls, used) for v in point] for point in p.outline])
            other["outline"] = outline
            size = [max(axis) - min(axis) for axis in zip(*outline, strict=True)] + [
                scalar(p.height, controls, used)
            ]
        else:
            size = [scalar(v, controls, used) for v in p.size]
        if not all(abs(x) <= 50000 for x in center + rotation) or not all(
            0.001 <= x <= 50000 for x in size
        ):
            raise ValueError("草图尺寸超出范围，长宽高需为正数。")
        shapes.append(dict(kind=p.kind, op=p.op, center=center, size=size, rotation=rotation, **other))
    if not shapes or shapes[0]["op"] != "add":
        raise ValueError("草图应从实体外形开始，再切出孔和槽。")
    return shapes, used


def measured_profile(spec: dict, profile: str) -> list[dict]:
    """Project the same constraints as the existing analytical CAD checks."""
    p = spec["params"]
    entries = []

    def block(x, y, z, w, d, h, op="add"):
        entries.append(dict(kind="box", op=op, center=[x + w / 2, y + d / 2, z + h / 2], size=[w, d, h]))

    if profile == "washer":
        outer, inner, height = (p[x] for x in ("outer_diameter_mm", "inner_diameter_mm", "thickness_mm"))
        if not 0 < inner < outer or height <= 0:
            raise ValueError("请确认外径大于内径，内径和厚度都大于零。")
        for d, op, h in [(outer, "add", height), (inner, "cut", height + 2)]:
            entries.append(dict(kind="cylinder", op=op, center=[0, 0, height / 2], size=[d, d, h]))
    elif profile == "hook":
        t, w, g, h, rise = (
            p[x] for x in ("wall_thickness_mm", "width_mm", "opening_mm", "height_mm", "lip_rise_mm")
        )
        if min(t, w, g, rise) <= 0 or h <= t + rise:
            raise ValueError("挂钩尺寸须为正，背板高度要大于壁厚与上翘高度之和。")
        block(0, 0, 0, w, t, h)
        block(0, t, 0, w, g + t, t)
        block(0, g + t, t, w, t, rise)
    elif profile == "hanger":
        hanger.validate_controls(p)
        t, w, gap = p["wall_thickness_mm"], p["hook_width_mm"], p["hook_gap_mm"]
        n, length, depth = int(p["hook_count"]), p["hook_length_mm"], p["grip_depth_mm"]
        if not 1 <= n <= 20:
            raise ValueError("草图可展示 1 至 20 个独立挂臂。")
        total = n * w + (n - 1) * gap
        h = 2 * t + p["desk_thickness_mm"] + spec["tolerance_mm"]
        block(0, -t, 0, total, t, h)
        block(0, -depth - t, 0, total, depth, t)
        block(0, -depth - t, h - t, total, depth, t)
        for i in range(n):
            block(i * (w + gap), 0, 0, w, length, t)
            block(i * (w + gap), length - t, t, w, t, p["lip_rise_mm"])
        slot = p["slot_width_mm"]
        block((total - slot) / 2, -depth - t - 0.1, h - t - 0.1, slot, t + 0.1, t + 0.2, "cut")
    return entries
