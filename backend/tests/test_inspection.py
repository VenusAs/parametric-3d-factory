"""Analytic test coupons for physical measurements. No generated response fixtures."""

import cadquery as cq
import pytest

from app import wire
from app.geometry import check_cut, export_checked, read_mesh
from app.inspection import criteria, probe
from app.sandbox import GeometryFailure


async def test_option_must_remove_real_material(cad):
    script = """
import cadquery as cq
PARAMS = {"side_mm": 10, "cable_slot": True}
result = cq.Workplane("XY").box(PARAMS["side_mm"], 12, 4)
if PARAMS["cable_slot"]:
    result = result.cut(cq.Workplane("XY", origin=(0, 6, 0)).box(2, 4, 6))
"""

    async def execute(code):
        payload = {"op": "compile", "code": code, "intent": {"orthogonal_grip": True}}
        return [e async for e in wire.request(cad, payload)]

    result = await execute(script)
    assert result[-1]["dfm"]["inspection"]["slot_removed_mm3"] == pytest.approx(16)
    with pytest.raises(wire.KernelError, match="removes no material"):
        await execute(script.replace("(0, 6, 0)", "(0, 16, 0)"))


def test_localized_through_slot_uses_real_boolean_difference():
    text = "夹在桌沿的两个挂钩，夹口朝 -Y。上爪自由边中间切一个贯穿壁厚的走线槽，槽宽 0.6 cm。"
    intent = {"prompt": text, "orthogonal_grip": True}
    params = {"desk_thickness_mm": 12, "wall_thickness_mm": 4, "cable_slot": True}
    plan = criteria(intent, params)
    assert plan["edge_slot"] == {"centered": True, "width_mm": 6, "through_mm": 4}
    assert criteria(intent, {**params, "cable_slot_width_mm": 9})["edge_slot"]["width_mm"] == 9
    assert criteria({**intent, "prompt": text + "槽深等于壁厚"}, params)["edge_slot"]["depth_mm"] == 4
    for alternate in ("上爪侧边留槽", "上爪自由边留两个走线槽"):
        assert "edge_slot" not in criteria({**intent, "prompt": "夹在桌沿，" + alternate}, params)
    assert "edge_slot" not in criteria(intent, {**params, "cable_slot": False})
    # Offset metrology coupon. A full-width trim removes real material too,
    # but does not produce a localized opening in the edge.
    blank = cq.Workplane("XY", origin=(51, 32, 5)).box(30, 11, 4).val()

    def subtract(cx=51, cy=26, cz=5, width=6):
        tool = cq.Workplane("XY", origin=(cx, cy, cz)).box(width, 6, 6).val()
        return check_cut(blank, blank.cut(tool), plan)

    assert subtract() == {
        "slot_removed_mm3": 60,
        "slot_width_mm": 6,
        "slot_depth_mm": 2.5,
        "slot_cut_height_mm": 4,
        "slot_offset_mm": 0,
    }
    with pytest.raises(GeometryFailure, match="entire jaw width"):
        subtract(width=40)
    with pytest.raises(GeometryFailure, match="offset"):
        subtract(cx=53)
    with pytest.raises(GeometryFailure, match="minimum Y"):
        subtract(cy=31)
    with pytest.raises(GeometryFailure, match="Required width"):
        subtract(width=3)
    plan["edge_slot"]["depth_mm"] = 4
    with pytest.raises(GeometryFailure, match="notch depth"):
        subtract()
    plan["edge_slot"]["depth_mm"] = 2.5
    with pytest.raises(GeometryFailure, match="full upper jaw thickness"):
        subtract(cz=8)


def test_bottom_height_and_bore_are_measured_after_export():
    params = {"height_mm": 30, "outer_diameter_mm": 25, "base_thickness_mm": 3, "wall_thickness_mm": 2}
    plan = criteria({"prompt": "圆柱内腔的笔筒，保留平底"}, params)
    shell = cq.Workplane("XY").circle(12.5).extrude(30)
    pocket = cq.Workplane("XY", origin=(0, 0, 3)).circle(10.5).extrude(31)
    report, data, _ = export_checked(shell.cut(pocket).val(), plan)
    readings = report["inspection"]
    assert readings["floor_mm"] == 3
    assert readings["floor_samples"] == 5
    assert readings["bore_mm"] == pytest.approx(21, abs=0.03)
    mesh = read_mesh(data)
    with pytest.raises(GeometryFailure, match="diameter"):
        probe(mesh, {**plan, "bore_mm": 19})
    with pytest.raises(GeometryFailure, match="height"):
        probe(mesh, {**plan, "height_mm": 42})
    # This solid is watertight and valid even when printed upside down.
    mesh.apply_transform([[1, 0, 0, 0], [0, -1, 0, 0], [0, 0, -1, 30], [0, 0, 0, 1]])
    assert mesh.is_volume
    with pytest.raises(GeometryFailure, match="Floor check"):
        probe(mesh, plan)
    assert not criteria({"prompt": "笔筒底部有排水通孔"}, params)


def test_open_gap_vs_internal_void():
    plan = criteria({"prompt": "夹在 2.5 cm 桌沿", "tolerance_mm": 0.3}, {"desk_thickness_mm": 25})
    assert plan == {"clear_gap_mm": 25.3}
    outer = cq.Workplane("XY").box(20, 32, 32, centered=(True, True, False))
    slot = cq.Workplane("XY", origin=(0, -4, 3)).box(25, 30, 25.3, centered=(True, True, False))
    report, data, _ = export_checked(outer.cut(slot).val(), plan)
    assert report["inspection"]["gap_mm"] == pytest.approx(25.3)
    assert report["inspection"]["gap_axis"] == "Z"
    assert probe(read_mesh(data), {**plan, "opens": "-Y"})["opens"] == "-Y"
    depth = criteria(
        {"prompt": "夹在桌沿，夹口朝 -Y", "tolerance_mm": 0.3, "orthogonal_grip": True},
        {"desk_thickness_mm": 25, "bite_depth_mm": 27},
    )
    assert depth["bite_depth_mm"] == 27
    assert probe(read_mesh(data), depth)["bite_depth_mm"] == pytest.approx(27)
    narrow = cq.Workplane("XY", origin=(0, -16, 31)).box(4, 8, 6)
    wide = cq.Workplane("XY", origin=(0, -16, 31)).box(30, 8, 6)
    check, _, _ = export_checked(outer.cut(slot).cut(narrow).val(), depth)
    assert check["inspection"]["bite_depth_mm"] == pytest.approx(27)
    with pytest.raises(GeometryFailure, match="Shared jaw depth is 23 mm"):
        export_checked(outer.cut(slot).cut(wide).val(), depth)
    with pytest.raises(GeometryFailure, match="accessible from"):
        probe(read_mesh(data), {**plan, "opens": "+Y"})
    with pytest.raises(GeometryFailure, match="jaw gap"):
        probe(read_mesh(data), {"clear_gap_mm": 25})
    internal = cq.Workplane("XY", origin=(0, 0, 3)).box(15, 26, 25.3, centered=(True, True, False))
    _, data, _ = export_checked(outer.cut(internal).val())
    with pytest.raises(GeometryFailure, match="jaw gap"):
        probe(read_mesh(data), plan)


def test_measures_distinct_arms_and_upturned_ends():
    # A comb-shaped metrology coupon to exercise the projection probe.
    params = {"desk_thickness_mm": 10, "hook_count": 3, "hook_width_mm": 4, "hook_length_mm": 20}
    plan = criteria({"prompt": "夹在桌沿，夹口朝 -Y，三个挂钩向 +Y 伸出，末端上翘"}, params)
    assert plan.pop("clear_gap_mm") == 10
    assert plan["opens"] == "-Y" and plan["arm_count"] == 3
    bar = cq.Workplane("XY").box(20, 22, 2, centered=False)
    comb = bar
    for x in (4, 12):
        comb = comb.cut(cq.Workplane("XY", origin=(x, 2, -1)).box(4, 21, 4, centered=False))
    _, data, _ = export_checked(comb.val())
    with pytest.raises(GeometryFailure, match="no raised lip"):
        probe(read_mesh(data), plan)
    for x in (0, 8, 16):
        comb = comb.union(cq.Workplane("XY", origin=(x, 20, 2)).box(4, 2, 3, centered=False))
    report, data, _ = export_checked(comb.val(), plan)
    assert report["inspection"]["arm_count"] == 3
    assert report["inspection"]["lip_rise_mm"] == 3
    assert report["inspection"]["arm_width_mm"] == pytest.approx(4, abs=0.1)
    assert report["inspection"]["arm_gap_mm"] == pytest.approx(4, abs=0.1)
    raised = criteria(
        {"prompt": "夹在桌沿，夹口朝 -Y，三个挂钩向 +Y 伸出，上表面加高 3 mm 形成上翘挡唇"},
        {**params, "arm_gap_mm": 4, "lip_height_mm": 3},
    )
    raised.pop("clear_gap_mm")
    assert raised["lip_rise_mm"] == 3
    assert probe(read_mesh(data), raised)["arm_gap_mm"] == pytest.approx(4, abs=0.1)
    with pytest.raises(GeometryFailure, match="lip rise"):
        probe(read_mesh(data), {**raised, "lip_rise_mm": 6})
    with pytest.raises(GeometryFailure, match="free space"):
        probe(read_mesh(data), {**raised, "arm_gap_mm": 9})
    for case in ({"arm_count": 2}, {"arm_width_mm": 6}):
        with pytest.raises(GeometryFailure, match="distinct arms"):
            probe(read_mesh(data), {**plan, **case})


def test_scoped_jaw_and_lip_names_only_when_unambiguous():
    controls = {
        "desk_thickness_mm": 12,
        "jaw_bite_depth_mm": 19,
        "hook_count": 3,
        "hook_width_mm": 4,
        "hook_length_mm": 20,
        "shelf_lip_height_mm": 3,
    }
    request = {"prompt": "Desk clamp. Tip rises above the shelf.", "orthogonal_grip": True}
    plan = criteria(request, controls)
    assert plan["bite_depth_mm"] == 19
    assert plan["lip_rise_mm"] == 3
    assert "lip_rise_mm" not in criteria({**request, "prompt": "Desk clamp"}, controls)
    # Two different named jaw dimensions require manual interpretation.
    assert "bite_depth_mm" not in criteria(request, {**controls, "grip_depth_mm": 22})

    by_caption = {
        "prompt": "桌夹，挡唇从承托面加高 3 mm",
        "orthogonal_grip": True,
        "labels": {"flange_height_mm": "挡唇高度", "stock_mm": "桌板厚度"},
    }
    variants = {k: v for k, v in controls.items() if k.startswith("hook_")}
    variants.update(stock_mm=12, flange_height_mm=3, hold_depth_mm=19, arm_net_spacing_mm=4)
    tagged = criteria(by_caption, variants)
    assert tagged["bite_depth_mm"] == 19 and tagged["clear_gap_mm"] == 12
    assert tagged["lip_rise_mm"] == 3 and tagged["arm_gap_mm"] == 4
    assert "lip_rise_mm" not in criteria({**by_caption, "labels": {"stock_mm": "桌板厚度"}}, variants)


def test_pitch_circle_requires_open_holes():
    plan = criteria({"prompt": "分度圆上 4 个通孔"}, {"bolt_hole_count": 4, "pcd_mm": 16})
    assert plan == criteria(
        {"prompt": "分度圆上 4 个通孔"}, {"hole_count": 4, "division_circle_diameter_mm": 16}
    )
    block = cq.Workplane("XY").box(24, 24, 4, centered=(True, True, False))
    holes = block.faces(">Z").workplane().polarArray(8, 23, 360, 4).hole(2)
    report, data, _ = export_checked(holes.val(), plan)
    assert report["inspection"] == {"through_holes": 4, "pitch_mm": 16}
    with pytest.raises(GeometryFailure, match="open arcs"):
        probe(read_mesh(data), {**plan, "pitch_mm": 10})


def test_bores_diameters_and_spacing_on_a_real_plate():
    plan = criteria(
        {"prompt": "圆形法兰，中心通孔，分度圆上均布三个安装通孔"},
        {
            "outer_diameter_mm": 45,
            "thickness_mm": 3,
            "center_hole_diameter_mm": 15,
            "bolt_circle_diameter_mm": 30,
            "bolt_hole_diameter_mm": 4,
            "bolt_hole_count": 3,
        },
    )
    plate = cq.Workplane("XY").circle(22.5).circle(7.5).extrude(3)
    for offset in (0, 17):
        drilled = plate.faces(">Z").workplane().polarArray(15, offset, 360, 3).hole(4)
        report, data, _ = export_checked(drilled.val(), plan)
        measured = report["inspection"]
        assert measured["spacing_error_deg"] < 0.1
        assert measured["fastener_mm"] == pytest.approx(4, abs=0.035)
        assert measured["center_bore_mm"] == pytest.approx(15, abs=0.035)
        assert measured["outside_mm"] == pytest.approx(45, abs=0.035)
    mesh = read_mesh(data)
    for key, wrong in [("fastener_mm", 2), ("center_bore_mm", 9), ("outside_mm", 20), ("pitch_mm", 31)]:
        with pytest.raises(GeometryFailure, match="diameter"):
            probe(mesh, {**plan, key: wrong})
    uneven = plate.faces(">Z").workplane().pushPoints([(0, -15), (15, 0), (0, 15)]).hole(4)
    with pytest.raises(GeometryFailure, match="Unequally spaced"):
        export_checked(uneven.val(), plan)
    with pytest.raises(GeometryFailure, match="Blocked"):
        export_checked(cq.Workplane("XY").circle(22.5).extrude(3).val(), plan)


def test_load_path_requires_shelf_back_and_opening_on_three_real_sections():
    intent = {"prompt": "做一个薄如蝉翼但能挂重物"}
    params = {"height_mm": 30, "width_mm": 16, "wall_thickness_mm": 4, "opening_mm": 17, "lip_rise_mm": 6}
    plan = criteria(intent, params)

    def block(y, z, dy, dz):
        return cq.Workplane("XY", origin=(1, y, z)).box(16, dy, dz, centered=False)

    back = block(0, 0, 4, 30)
    shelf = block(0, 0, 25, 4)
    lip = block(21, 0, 4, 10)
    expected = back.union(shelf).union(lip)
    report, stl, _ = export_checked(expected.val(), plan)
    assert report["inspection"] == {
        "hook_sections": 3,
        "height_mm": 30,
        "lip_rise_mm": 6,
        "shelf_thickness_mm": 4,
        "hook_opening_mm": 17,
    }
    with pytest.raises(GeometryFailure, match="dimensions"):
        probe(read_mesh(stl), criteria(intent, {**params, "opening_mm": 15}))
    for flawed in (back.union(shelf), block(0, 0, 25, 30), expected.union(block(18, 0, 6, 10))):
        with pytest.raises(GeometryFailure, match="hook|Hook"):
            export_checked(flawed.val(), plan)
    # A real failed generation used the opening as the width of the retaining
    # lip. Even with the right bounding box, this reduces 17 mm clearance to 4.
    blocked = back.union(shelf).union(block(8, 0, 17, 10))
    with pytest.raises(GeometryFailure, match="Measured opening: 4 mm, expected 17 mm") as failure:
        export_checked(blocked.val(), plan)
    assert "last wall starts at Y=21 mm" in str(failure.value)
    from app.pipeline import geometry_feedback

    assert "挂钩开口实测 4 mm，目标 17 mm" in geometry_feedback(str(failure.value), 4)
