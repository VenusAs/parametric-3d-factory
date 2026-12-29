"""Fit and independent metrology for an edge clamp with multiple hooks and one cable notch.

The model supplies unspecified sizes and writes the CadQuery source. This
module only describes the constraints and checks the measurements.
"""

import math
import re

from .units import explicit_fit, feature_counts, measures

PROFILE = "rectangular_desk_hooks"
FIT = "按直角桌夹理解，挂臂向外。启用时在上爪自由边正中留走线槽，槽深等于壁厚，贯穿整个壁厚。"
NOTICE = "未指定的尺寸为模型建议值，承重与装配仍需实测。"

# Shorthand hanging brackets with only a desk fit, hook count and optional load.
# Do not reinterpret custom dimensions, directions or additional features.
LABELS = {
    "desk_thickness_mm": "桌板厚度",
    "hook_count": "挂钩数量",
    "wall_thickness_mm": "壁厚",
    "grip_depth_mm": "夹持深度",
    "hook_width_mm": "单臂宽度",
    "hook_length_mm": "挂臂长度",
    "hook_gap_mm": "臂间净距",
    "lip_rise_mm": "挡唇升高",
    "cable_slot": "走线槽",
    "slot_width_mm": "槽宽",
}


def requested(prompt: str) -> bool:
    if not re.search(r"走线槽|理线槽", prompt):
        return False
    counts = feature_counts(prompt)
    if "hook" not in counts or "desk_thickness_mm" not in explicit_fit(prompt):
        return False
    quantities = measures(prompt)
    if sorted(m.unit for m in quantities) not in (["mm"], ["kg", "mm"]):
        return False
    text = prompt
    for m in quantities:
        text = text.replace(m.text, "", 1)
    text = text.replace(counts["hook"][1], "", 1)
    return not re.sub(
        r"我想要|我要|请|帮我|设计|做|生成|制作|一个|可以|能|夹在|夹住|夹持|桌沿|桌面|桌板|桌边|"
        r"带有|带|留|有|开|走线槽|理线槽|目标|至少|承重|负载|载荷|厚|的|上|[。，、；！,.!;：:\s]+",
        "",
        text,
    )


def applies(spec: dict) -> bool:
    return spec.get("fit_profile") == PROFILE and spec["params"].keys() == LABELS.keys()


def validate_controls(params: dict) -> None:
    if params.keys() != LABELS.keys() or params.get("cable_slot") is not True:
        raise ValueError(f"Use these exact keys, including cable_slot=true: {', '.join(LABELS)}")
    for key, value in params.items():
        if key != "cable_slot" and (type(value) is bool or value <= 0):
            raise ValueError(f"Positive dimension required: {key}")
    t = params["wall_thickness_mm"]
    if not (t < params["hook_length_mm"] and t < params["grip_depth_mm"]):
        raise ValueError("Both hook_length_mm and grip_depth_mm must exceed wall_thickness_mm.")
    n = params["hook_count"]
    width = n * params["hook_width_mm"] + (n - 1) * params["hook_gap_mm"]
    if params["slot_width_mm"] >= width:
        raise ValueError("Leave solid material on both sides of the cable notch.")


def mismatch(params: dict, clearance: float, dfm: dict) -> str | None:
    """Detect a shortened arm or a missing feature even on a valid watertight part."""
    n, t = params["hook_count"], params["wall_thickness_mm"]
    w, length = params["hook_width_mm"], params["hook_length_mm"]
    depth, rise = params["grip_depth_mm"], params["lip_rise_mm"]
    width = n * w + (n - 1) * params["hook_gap_mm"]
    height = 2 * t + params["desk_thickness_mm"] + clearance
    # The two jaws and spine meet at their boundaries, as do each shelf and lip.
    expected = (width, depth + t + length, max(height, t + rise))
    actual = dfm["step_dimensions_mm"]
    if any(abs(x - y) > 0.015 for x, y in zip(expected, actual, strict=True)):
        return f"Desk hanger size mismatch: expected XYZ {expected} mm, measured {actual} mm."
    volume = width * t * (height + 2 * depth) + n * w * t * (length + rise)
    if params["cable_slot"]:
        volume -= params["slot_width_mm"] * t * t
    measured = dfm["step_volume_cm3"] * 1000
    if not math.isclose(volume, measured, abs_tol=0.002, rel_tol=1e-7):
        return f"Desk hanger volume mismatch: expected {volume:g} mm³, measured {measured:g} mm³."
    return None
