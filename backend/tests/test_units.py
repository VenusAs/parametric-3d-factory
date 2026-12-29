import json

import pytest

from app import llm
from app.units import feature_counts, measures, reconcile


def test_metric_conversion_and_source_corrections():
    raw = {
        "params": {"desk_thickness_mm": 2.5, "width_mm": 18, "twist_angle_deg": 60},
        "labels": {"desk_thickness_mm": "桌板厚度"},
        "load_kg": None,
        "tolerance_mm": 0.3,
    }
    result = reconcile(raw, "夹在 2.5 cm 桌沿，目标承重至少 1 kg。宽度 2 厘米，向上扭转 65°。")
    assert result["params"] == {"desk_thickness_mm": 25, "width_mm": 20, "twist_angle_deg": 65}
    assert result["load_kg"] == 1 and len(result["corrections"]) == 4
    assert raw["params"]["desk_thickness_mm"] == 2.5
    assert measures("高 1.5 英寸")[0].value == 38.1


def test_ambiguous_quantities_are_not_overwritten():
    raw = {"params": {"width_mm": 42, "wall_thickness_mm": 2.2, "angle_deg": 30}, "labels": {}}
    result = reconcile(raw, "宽度30mm到55mm，角度20° 或 45°，壁厚1.3mm", reinforce=True)
    assert result == raw
    assert reconcile(raw, "宽度30mm，高度50mm")["params"]["width_mm"] == 30
    assert reconcile(raw, "宽度30mm 到 55mm")["params"]["width_mm"] == 42
    assert reconcile(raw, "扭转20°到45°")["params"]["angle_deg"] == 30


def test_assembly_quantities_and_count_aliases():
    request = "我要一个能夹在 2.5 cm 桌沿上的双耳机挂钩，带走线槽，承重至少 1 kg"
    messages = llm.spec_messages(request)
    assert json.loads(messages[1]["content"])["required_params"] == {"hook_count": 2}
    raw = {"params": {"desk_thickness_mm": 2.5, "cable_slot": True}, "labels": {}}
    result = reconcile(raw, request)
    assert result["params"] == {"desk_thickness_mm": 25, "cable_slot": True, "hook_count": 2}
    assert result["load_kg"] == 1
    assert result["labels"]["hook_count"] == "挂钩数量"
    assert result["corrections"][0]["source"] == "双耳机挂钩"
    raw["params"].update(num_hooks=3, bolt_hole_count=4, flute_count=18)
    result = reconcile(raw, "two hooks, 6 个直径 6 mm 的螺栓通孔，二十四道棱纹")
    assert result["params"]["num_hooks"] == 2
    assert result["params"]["bolt_hole_count"] == 6
    assert result["params"]["flute_count"] == 24
    assert len(result["params"]) == len(raw["params"])
    for text in ["三到五个孔", "3个孔或5个孔", "2.5个槽", "2 mm孔", "6个孔，另有2个孔", "至少2只挂钩"]:
        assert feature_counts(text) == {}


def test_optional_labels_never_assume_parameter_order():
    spec = llm.read_spec('{"title":"夹具","params":{"size_mm":15},"labels":["宽度"]}')
    assert spec.labels == {}


def test_explicit_fit_controls_are_preserved_if_omitted():
    raw = {"params": {"arm_width_mm": 14}, "labels": {}}
    prompt = "夹在 2.5 cm 桌沿的夹具，带可关闭的走线槽"
    corrected = reconcile(raw, prompt)
    assert corrected["params"] == {"arm_width_mm": 14, "desk_thickness_mm": 25, "cable_slot": True}
    assert corrected["corrections"][0] == {
        "parameter": "desk_thickness_mm",
        "from": None,
        "to": 25,
        "source": "2.5 cm",
    }
    message = json.loads(llm.spec_messages(prompt)[1]["content"])
    assert message["assembly_dimensions_and_options"] == {"desk_thickness_mm": 25, "cable_slot": True}
    assert reconcile(raw, "Desk clamp for a 19 mm desk")["params"]["desk_thickness_mm"] == 19
    assert reconcile(raw, "桌夹，桌板厚度 1.1 cm")["params"]["desk_thickness_mm"] == 11
    assert reconcile(raw, "夹在 12 mm 或 18 mm 桌沿的夹具") == raw
    assert reconcile(raw, "夹在 12 mm 到 18 mm 桌沿的夹具") == raw
    assert reconcile(raw, "挂孔离桌沿 12 mm 的夹具") == raw
    assert reconcile(raw, "桌夹，不需要可关闭的走线槽") == raw
    assert reconcile(raw, "夹在 15 mm 桌板，另一个夹在 20 mm 桌板") == raw
    existing = {"params": {"board_thickness_mm": 25, "enable_slot": True}, "labels": {}}
    assert reconcile(existing, prompt) == existing


def test_inferred_unit_suffix_preserves_control_and_label():
    raw = {
        "params": {"hook_length": 32, "hook_width": 12, "enable_slot": True, "angle": 90, "scale": 2.1},
        "labels": {"hook_length": "钩长", "angle": "夹角"},
    }
    value = reconcile(raw, "挂钩")
    assert value["params"] == {
        "hook_length_mm": 32,
        "hook_width_mm": 12,
        "enable_slot": True,
        "angle_deg": 90,
        "scale": 2.1,
    }
    assert value["labels"] == {"hook_length_mm": "钩长", "angle_deg": "夹角"}
    assert feature_counts("18 道星形棱纹深 5 mm")["ridge"][0] == 18


def test_detect_long_output_loops_only():
    block = "result = result.union(\n    cq.Workplane('XY').rect(width, depth).extrude(height)\n)\n"
    assert not llm.repeating_tail(block * 2)
    assert not llm.repeating_tail("a" * 100)
    assert not llm.repeating_tail("".join(block.replace("width", f"width{i}") for i in range(20)))
    assert llm.repeating_tail("prefix" + block * 4)
    assert llm.repeating_tail(block * 9 + "result = res")
    assert llm.repeating_tail("\n" * 512)


def test_two_references_to_the_same_feature_and_guidance_scope():
    text = "给 2.5 cm 桌沿做一个双耳机挂钩，两个挂钩宽 18 mm"
    assert feature_counts(text)["hook"][0] == 2
    assert "hook" not in feature_counts("双耳机挂钩，另加两个挂钩")
    assert llm.orthogonal_fit(text)
    assert not llm.orthogonal_fit(text + "，有圆角")
    assert "radius" not in llm.correction_hint("Unused PARAMS: wall_thickness_mm", text)
    assert "Z limits" in llm.correction_hint("Unused PARAMS: shelf_lip_height_mm", text)
    assert "Z limits" in llm.correction_hint("A load-bearing arm has no raised lip", text)
    assert "conditional cut" in llm.correction_hint("Unused PARAMS: cable_slot", text)
    assert "block" in llm.correction_hint("invalid arguments in move", text)
    assert "block" not in llm.correction_hint("invalid arguments in move", "圆柱体")
    assert "def block" in llm.correction_hint("calling block is not supported", text)
    for problem in (
        ".export is not available",
        ".show is not available",
        "calling show_object is not supported",
    ):
        assert "Delete every display" in llm.correction_hint(problem, text)


def test_completion_requires_normal_termination():
    assert not llm.check_finish(None)
    assert llm.check_finish("stop")
    assert llm.check_finish("end_turn")
    with pytest.raises(llm.IncompleteProgram):
        llm.check_finish("length")
    with pytest.raises(llm.LLMError):
        llm.check_finish("content_filter")
