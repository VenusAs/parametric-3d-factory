"""Fixed public CAD acceptance cases shared by the CLI and the in-app connection check."""

import hashlib
import math
import re

from . import model_identity

EXPECTED = {"planner": "gpt-6.3-astra", "worker": "claude-opus-5-6"}
WASHER = "做一个同心平垫圈，外径 32 mm，内径 14 mm，厚度 4 mm。"
LOCAL_WASHER = """import cadquery as cq
PARAMS = {"outer_diameter_mm": 32, "inner_diameter_mm": 14, "thickness_mm": 4}
result = (cq.Workplane("XY").circle(PARAMS["outer_diameter_mm"] / 2)
          .circle(PARAMS["inner_diameter_mm"] / 2).extrude(PARAMS["thickness_mm"]))
"""
BAD_FILLET = """import cadquery as cq
PARAMS = {"length_mm": 32, "width_mm": 12, "height_mm": 6}
result = cq.Workplane("XY").box(PARAMS["length_mm"], PARAMS["width_mm"], PARAMS["height_mm"]).edges().fillet(50)
"""


class CheckFailed(Exception):
    """Only fixed, safe diagnostic text may reach the connection panel."""


def require(condition: bool, reason: str) -> None:
    if not condition:
        raise CheckFailed(reason)


def verify_geometry(part: dict) -> None:
    dfm = part["dfm"]
    require(
        dfm["step_valid"]
        and dfm["solid_count"] == 1
        and dfm["step_self_interference"] is False
        and dfm["watertight"]
        and dfm["manifold"]
        and dfm["consistent_winding"]
        and dfm["self_intersections"] is False,
        "STL 或 STEP 拓扑校验未通过。",
    )
    require(bool(re.fullmatch("[a-f0-9]{32}", part["id"])), "版本 ID 无效。")


def verify_binary(part: dict, ext: str, content: bytes) -> None:
    require(
        hashlib.sha256(content).hexdigest() == part["sha256"][ext]
        and len(content) == part["dfm"][ext + "_bytes"],
        "导出文件的摘要或大小不符。",
    )
    if ext == "step":
        require(
            content.startswith(b"ISO-10303-21;") and content.rstrip().endswith(b"END-ISO-10303-21;"),
            "STEP 文件不完整。",
        )
    else:
        require(
            len(content) == 84 + int.from_bytes(content[80:84], "little") * 50 > 84,
            "STL 长度错误。",
        )


def verify_washer(part: dict) -> None:
    dfm = part["dfm"]
    require(
        all(abs(x - y) < 0.015 for x, y in zip(dfm["step_dimensions_mm"], (32, 32, 4), strict=True))
        and abs(dfm["step_volume_cm3"] * 1000 - math.pi * (16**2 - 7**2) * 4) < 0.1,
        "垫圈尺寸或体积不符。",
    )


def verify_repair(part: dict) -> None:
    require(
        part["repairs"] and "fillet" in part["repairs"][0]["trace"] and part["repairs"][0]["stage"] == 3,
        "缺少真实的圆角失败现场。",
    )
    require(
        part["dfm"]["step_dimensions_mm"] == [32, 12, 6]
        and ".fillet(" in part["code"]
        and 0 < part["dfm"]["step_volume_cm3"] * 1000 < 32 * 12 * 6,
        "修复改变了基本尺寸或丢失了圆角。",
    )


def verify_calls(part: dict, *, repair: bool) -> list[str]:
    require(part["llm_routing"] == "aihubmix", "版本未通过 AiHubMix 调用模型。")
    calls = part["model_calls"]
    require(len(calls) == part["llm_calls"] > 0, "缺少调用记录。")
    roles = list(dict.fromkeys(call["role"] for call in calls))
    require(roles == (["worker"] if repair else list(EXPECTED)), "模型分工不符。")
    received: dict[str, str] = {}
    worker_started = False
    for call in calls:
        role = call["role"]
        number = call["repair_round"]
        require(not (worker_started and role == "planner"), "写码后意外调用了规划模型。")
        worker_started |= role == "worker"
        require(call["model"] == EXPECTED[role], "请求模型不符。")
        require(not number or role == "worker", "修复模型不符。")
        require(not repair or number > 0, "缺少修复轮次。")
        if call["status"] == "received":
            gateway = call.get("gateway_model")
            body = call["reported_model"]
            fallback = call.get("gateway_fallback", False)
            opaque = call.get("opaque_body", False)
            require(
                fallback is False
                and isinstance(opaque, bool)
                and not model_identity.issue(EXPECTED[role], gateway, body, fallback, opaque_body=opaque),
                "上游模型身份未通过。",
            )
            received[role] = gateway or body
    require(list(received) == roles and calls[-1]["status"] == "received", "上游未完成。")
    require(calls[-1]["repair_round"] == len(part["repairs"]), "修复记录不一致。")
    return list(received.values())
