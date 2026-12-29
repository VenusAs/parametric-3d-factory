"""Verify the explicitly dimensioned ring against an independent analytic solid."""

import math

import cadquery as cq
import pytest

from app.geometry import GeometryFailure, export_checked, read_mesh
from app.inspection import criteria
from app.units import plain_annulus

PROMPT = "做一个同心平垫圈，外径 32 mm，内径 14 mm，厚度 4 mm。"


def test_recognition_requires_independent_unambiguous_measurements():
    assert plain_annulus(PROMPT) == {
        "outer_diameter_mm": 32,
        "inner_diameter_mm": 14,
        "thickness_mm": 4,
    }
    assert plain_annulus("请做一个圆环，外径 3.2 cm，内径 1.4cm，厚 4mm") == plain_annulus(PROMPT)
    assert plain_annulus(
        "Design a flat washer with outer diameter 32 mm, inner diameter 14 mm and thickness 4 mm"
    ) == plain_annulus(PROMPT)
    for text in (
        PROMPT + "倒角 0.5 mm",
        PROMPT + "另有四个螺栓孔",
        PROMPT.replace("同心", "偏心"),
        PROMPT.replace("14 mm", "14 至 16 mm"),
        "同心平垫圈，外径 32 mm，厚度 4 mm。",
        "圆柱体，外径 32 mm，内径 14 mm，厚度 4 mm。",
    ):
        assert plain_annulus(text) is None


def test_real_annular_step_and_mesh_detect_internal_material_loss():
    controls = plain_annulus(PROMPT)
    assert controls is not None
    plan = criteria({"prompt": PROMPT}, controls)
    ring = cq.Workplane("XY").circle(16).circle(7).extrude(4)
    dfm, stl, step = export_checked(ring.val(), plan)
    expected = math.pi * (16**2 - 7**2) * 4
    assert step.startswith(b"ISO-10303-21;")
    assert not dfm["step_self_interference"]
    assert dfm["step_volume_cm3"] * 1000 == pytest.approx(expected, abs=0.001)
    assert read_mesh(stl).volume == pytest.approx(expected, rel=0.001)
    assert dfm["inspection"]["center_bore_mm"] == pytest.approx(14, abs=0.02)
    # The bounding box and central bore alone would accept this extra hole.
    unwanted = ring.faces(">Z").workplane().pushPoints([(11, 0)]).hole(2)
    with pytest.raises(GeometryFailure, match="annular STEP volume"):
        export_checked(unwanted.val(), plan)
    with pytest.raises(GeometryFailure, match="outer diameter"):
        criteria({"prompt": PROMPT}, {**controls, "inner_diameter_mm": 32})


def test_recomputed_dimensions_follow_tuned_controls():
    controls = plain_annulus(PROMPT)
    assert controls is not None
    plan = criteria({"prompt": PROMPT}, {**controls, "thickness_mm": 6})
    assert plan["height_mm"] == 6
    assert plan["annular_volume_mm3"] == pytest.approx(math.pi * (16**2 - 7**2) * 6)
