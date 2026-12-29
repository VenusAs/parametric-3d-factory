"""Acceptance checks for the short desk-edge preset and measured STEP geometry."""

import json

import cadquery as cq
import pytest

from app import hanger, llm
from app.geometry import export_checked
from app.inspection import criteria
from app.pipeline import geometry_feedback

DIRECT = "我要一个能夹在 2.5 cm 桌沿上的双耳机挂钩，带走线槽，目标承重至少 1 kg。"
THREE = "做一个夹在 18 mm 桌板上的三个耳机挂钩，带走线槽，目标承重 0.5 kg。"


def test_shorthand_uses_requested_count_and_fit_and_leaves_custom_designs_alone():
    for prompt, count, desk in [(DIRECT, 2, 25), (THREE, 3, 18)]:
        assert hanger.requested(prompt)
        content = json.loads(llm.spec_messages(prompt)[1]["content"])
        assert content["required_params"] == {"hook_count": count}
        assert content["assembly_dimensions_and_options"]["desk_thickness_mm"] == desk
        assert all(key in content["construction"] for key in hanger.LABELS)
    for prompt in [
        DIRECT.replace("带走线槽", "无需走线槽"),
        DIRECT.replace("带走线槽", "不要走线槽"),
        DIRECT.replace("带走线槽", "上爪靠左开走线槽"),
        DIRECT.replace("带走线槽", "开三个走线槽"),
        DIRECT.replace("2.5 cm", "2 到 3 cm"),
        DIRECT + "带安装孔。",
        DIRECT + "每臂宽 18 mm。",
        DIRECT + "要求圆角并向内弯曲。",
        "做一个薄如蝉翼但能挂重物",
        "给 2.5 cm 桌沿设计耳机挂钩，带走线槽。",
    ]:
        assert not hanger.requested(prompt)


def dimensions():
    return {
        "desk_thickness_mm": 20,
        "wall_thickness_mm": 4,
        "grip_depth_mm": 14,
        "hook_count": 2,
        "hook_width_mm": 7,
        "hook_length_mm": 21,
        "hook_gap_mm": 6,
        "lip_rise_mm": 3,
        "cable_slot": True,
        "slot_width_mm": 5,
    }


def test_bad_arm_or_notch_controls_are_rejected_before_code_generation():
    params = dimensions()
    hanger.validate_controls(params)
    for delta in (
        {"hook_length_mm": 0},
        {"hook_length_mm": 4},
        {"grip_depth_mm": 1},
        {"wall_thickness_mm": False},
        {"slot_width_mm": 20},
        {"cable_slot": False},
        {"unused": 3},
    ):
        with pytest.raises(ValueError):
            hanger.validate_controls({**params, **delta})
    del params["hook_length_mm"]
    with pytest.raises(ValueError):
        hanger.validate_controls(params)


def test_repair_identifies_wrong_jaw_and_unused_controls():
    controls = dimensions()
    spec = {
        "fit_profile": hanger.PROFILE,
        "params": controls,
        "constraints": [hanger.FIT, hanger.NOTICE],
        "tolerance_mm": 0.3,
    }
    assert hanger.applies(spec)
    assert not hanger.applies({"params": controls})
    trace = "The requested upper edge notch must reach minimum Y and the top of the jaw."
    messages = llm.code_messages(DIRECT, spec, repair={"error": trace, "stage": 4})
    assert trace in messages[-1]["content"] and "UPPER jaw" in messages[-1]["content"]
    assert "上夹爪" in geometry_feedback(trace, 4)
    assert "尺寸无效" in geometry_feedback("in makeBox\nOCP.OCP.Standard.Standard_DomainError", 3)
    assert "hook_length_mm" in geometry_feedback("Unused PARAMS: hook_length_mm. Feed every control.", 3)


def test_measured_volume_detects_extra_material_loss_at_equal_extents():
    # Independent solid with centred boxes and a real boolean cut. A second
    # small through hole leaves the same external dimensions and a valid STEP.
    def block(x, y, z, a, b, c):
        return cq.Workplane("XY").box(a, b, c).translate((x, y, z))

    params = dimensions()
    assembly = block(0, -2, 14.15, 20, 4, 28.3)
    for z in [2, 26.3]:
        assembly = assembly.union(block(0, -11, z, 20, 14, 4))
    for x in [-6.5, 6.5]:
        assembly = assembly.union(block(x, 10.5, 2, 7, 21, 4))
        assembly = assembly.union(block(x, 19, 5.5, 7, 4, 3))
    uncut, _, _ = export_checked(assembly.val())
    assert hanger.mismatch({**params, "cable_slot": False}, 0.3, uncut) is None
    assert "volume mismatch" in hanger.mismatch(params, 0.3, uncut)
    cut = assembly.cut(block(0, -16.5, 26.3, 5, 5, 6))
    report, _, _ = export_checked(cut.val())
    assert hanger.mismatch(params, 0.3, report) is None
    assert "size mismatch" in hanger.mismatch({**params, "hook_length_mm": 20}, 0.3, report)
    altered = cut.cut(cq.Workplane("XY", origin=(0, -10, -1)).circle(1).extrude(6))
    damaged, _, _ = export_checked(altered.val())
    assert damaged["step_valid"] and damaged["step_dimensions_mm"] == report["step_dimensions_mm"]
    assert "volume mismatch" in hanger.mismatch(params, 0.3, damaged)
    plan = criteria({"prompt": DIRECT + "。" + hanger.FIT, "orthogonal_grip": True}, params)
    assert plan["edge_slot"] == {"centered": True, "width_mm": 5, "depth_mm": 4, "through_mm": 4}
