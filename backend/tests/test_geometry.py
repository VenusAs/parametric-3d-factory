import hashlib
import json
import math
import struct
from pathlib import Path

import cadquery as cq
import numpy as np
import pytest
import trimesh

from app.geometry import GeometryFailure, measure, read_mesh, validate


async def build(client, **request):
    response = await client.post("/api/build", json=request)
    response.raise_for_status()
    assert response.headers["content-type"].startswith("text/event-stream")
    events = []
    for block in response.text.strip().split("\n\n"):
        if block.startswith(":"):
            continue
        event, line = block.splitlines()
        events.append((event.removeprefix("event: "), json.loads(line.removeprefix("data: "))))
    return events


async def complete(client, **request):
    events = await build(client, **request)
    assert events[-1][0] == "complete", events[-1]
    return events[-1][1]["part"]


# Offset seams on two extremely close cylindrical surfaces produce a valid
# B-Rep but intersecting coarse STL facets. This exercises OCCT and CGAL.
NARROW_GAP = """import cadquery as cq
PARAMS = {"radius_mm": 12, "gap_mm": 0.003}
radius = PARAMS["radius_mm"]
inner = radius - PARAMS["gap_mm"]
tool = cq.Workplane("XY", origin=(0, 0, 1)).circle(inner).extrude(3)
tool = tool.rotate((0, 0, 0), (0, 0, 1), 1.5)
result = cq.Workplane("XY").circle(radius).extrude(5).cut(tool)"""


async def test_refine_intersecting_stl_without_changing_the_solid(client):
    await client.get("/api/bootstrap")
    events = await build(client, mode="code", code=NARROW_GAP)
    assert any("细化网格" in msg["detail"] for kind, msg in events if kind == "progress")
    assert events[-1][0] == "complete", events[-1]
    part = events[-1][1]["part"]
    assert part["llm_calls"] == 0 and not part["repairs"]
    dfm = part["dfm"]
    assert dfm["stl_refined"] and not dfm["self_intersections"] and dfm["step_valid"]
    expected = math.pi * (12**2 * 5 - 11.997**2 * 3)
    assert dfm["step_volume_cm3"] * 1000 == pytest.approx(expected, abs=0.001)
    raw = (await client.get(f"/api/parts/{part['id']}/file/stl")).content
    validate(read_mesh(raw))
    assert hashlib.sha256(raw).hexdigest() == part["sha256"]["stl"]
    assert (await client.get("/api/failures")).json() == []


async def test_persistent_mesh_intersection_is_still_rejected(client):
    await client.get("/api/bootstrap")
    events = await build(client, mode="code", code=NARROW_GAP.replace("0.003", "0.0001"))
    assert sum("细化网格" in msg["detail"] for kind, msg in events if kind == "progress") == 1
    event, failure = events[-1]
    assert event == "failure" and failure["reason"] == "mesh_intersection"
    assert failure["index"] == 4 and failure["saved"] and "仍有自交" in failure["message"]
    assert (await client.get("/api/parts")).json() == []


async def test_physical_files_and_recompile(client, coupon, tmp_path: Path):
    status = await client.get("/api/health")
    assert status.is_success and status.json()["ready"]
    assert not status.json()["llm_configured"]
    assert not (await client.get("/api/bootstrap")).json()["part"]
    events = await build(client, mode="code", code=coupon)
    assert [e[1]["status"] for e in events if e[0] == "step"] == [
        "skipped",
        "skipped",
        "running",
        "done",
        "running",
        "done",
    ], events
    original = events[-1][1]["part"]
    data = original["dfm"]
    assert data["watertight"] and data["manifold"] and data["consistent_winding"]
    assert data["step_valid"] and not data["self_intersections"]
    assert data["dimensions_mm"] == [42, 12, 20] == data["step_dimensions_mm"]
    assert data["volume_cm3"] == 10.08
    assert data["bed_contact_mm2"] == 504 and data["fits_bed"]
    assert not data["overhang"]["faces"]
    assert data["wall"]["min_mm"] == 12 and data["wall"]["sample_count"] >= 1024
    assert data["print"]["layers"] == 100
    assert 10.08 * 0.2 * 1.24 < data["mass_g"] < 10.08 * 1.24
    assert data["seconds"] > 0
    assert original["llm_calls"] == 0
    where = f"/api/parts/{original['id']}/file/"
    blobs = {}
    for kind in ("stl", "step", "py", "json"):
        response = await client.get(where + kind)
        assert response.status_code == 200
        assert "attachment" in response.headers["content-disposition"]
        blobs[kind] = response.content
    assert blobs["py"].decode() == original["code"]
    assert json.loads(blobs["json"]) == original
    for kind in ("stl", "step"):
        assert hashlib.sha256(blobs[kind]).hexdigest() == original["sha256"][kind]
    assert len(blobs["stl"]) == 84 + 50 * struct.unpack_from("<I", blobs["stl"], 80)[0]
    mesh = read_mesh(blobs["stl"])
    assert np.allclose(mesh.bounds, [[-21, -6, 0], [21, 6, 20]])
    assert math.isclose(mesh.volume, 10080)
    step = tmp_path / "coupon.step"
    step.write_bytes(blobs["step"])
    brep = cq.importers.importStep(str(step)).val()
    assert brep.isValid() and math.isclose(brep.Volume(), mesh.volume)
    child = await complete(
        client, mode="tune", parent_id=original["id"], params={"length_mm": 50, "bore": True}
    )
    assert child["dfm"]["dimensions_mm"] == [50, 12, 20]
    assert math.isclose(child["dfm"]["step_volume_cm3"], 12 - math.pi * 1.5**2 * 0.02, abs_tol=1.0e-6)
    assert child["llm_calls"] == 0 and child["defaults"] == original["spec"]["params"]
    assert child["spec"]["params"]["bore"] is True
    assert child["sha256"]["stl"] != original["sha256"]["stl"]
    assert (await client.get(where + "stl")).content == blobs["stl"]
    assert (await client.get("/api/bootstrap")).json()["part"]["id"] == child["id"]


async def test_face_indices_match_binary_download(client):
    await client.get("/api/bootstrap")
    # A narrow post and an upper plate form a known, off-bed horizontal overhang.
    part = await complete(
        client,
        mode="code",
        code="""import cadquery as cq
PARAMS = {"wall_mm": 0.8, "width_mm": 36}
pillar = cq.Workplane('XY').box(8,8,12,centered=(True,True,False))
flange = cq.Workplane('XY',origin=(0,0,12)).box(PARAMS['width_mm'],24,PARAMS['wall_mm'])
result = pillar.union(flange)
""",
    )
    data = part["dfm"]
    mesh = read_mesh((await client.get(f"/api/parts/{part['id']}/file/stl")).content)
    overhang = data["overhang"]
    assert data["wall"]["thin"] and data["needs_attention"]
    assert math.isclose(data["wall"]["min_mm"], 0.8)
    assert overhang["severe"] and overhang["area_mm2"] == 36 * 24 - 8 * 8
    assert overhang["max_deg"] == 90
    selected = np.array(overhang["faces"])
    assert np.all(mesh.face_normals[selected, 2] < -0.999)
    assert np.allclose(mesh.triangles[selected, :, 2], 11.6)
    assert set(selected) == set(
        np.where((mesh.face_normals[:, 2] < -0.707107) & (mesh.triangles_center[:, 2] > 0.025))[0]
    )


def test_reject_bad_geometry():
    a = trimesh.creation.icosphere(subdivisions=2, radius=10)
    b = a.copy().apply_translation((7, 0, 0))
    with pytest.raises(GeometryFailure, match="self-intersecting"):
        validate(a + b)
    with pytest.raises(GeometryFailure, match="watertight"):
        validate(a.submesh([np.arange(len(a.faces) - 1)], append=True))
    a.invert()
    with pytest.raises(GeometryFailure, match="winding"):
        validate(a)
    with pytest.raises(GeometryFailure):
        read_mesh(b"not an STL")
    large = measure(trimesh.creation.box(extents=[310, 1, 2]))
    assert not large["fits_bed"] and large["needs_attention"]


async def test_stress_scales_with_applied_force(client, coupon):
    await client.get("/api/bootstrap")
    part = await complete(client, mode="code", code=coupon)
    measures = []
    surfaces = []
    for kg in (1, 2):
        response = await client.post(
            f"/api/parts/{part['id']}/stress", json={"load_kg": kg, "fixed": "-X", "direction": "-Z"}
        )
        assert response.is_success, response.text[:600]
        data = response.json()
        assert len(data["face_mpa"]) == part["dfm"]["triangles"]
        assert data["elements"] > 1 and data["nodes"] > 1
        assert data["displacement_mm"] > 0 and data["peak_mpa"] > 0
        assert data["force_n"] == kg * 9.80665
        surface = data["surface"]
        pts = np.asarray(surface["vertices_mm"]).reshape(-1, 3)
        triangles = np.asarray(surface["indices"]).reshape(-1, 3)
        values = np.asarray(surface["node_mpa"])
        assert 0 <= triangles.min() < triangles.max() < len(pts)
        assert len(triangles) > len(data["face_mpa"])
        assert len(pts) == len(values) <= data["nodes"]
        assert np.isfinite(values).all() and 0 <= values.min() < values.max() <= data["peak_mpa"]
        assert np.isclose(np.percentile(values, 99), data["scale_mpa"])
        boundary = trimesh.Trimesh(vertices=pts, faces=triangles, process=False)
        assert boundary.is_watertight and boundary.is_winding_consistent and boundary.is_volume
        assert np.allclose(boundary.extents, part["dfm"]["dimensions_mm"])
        assert np.isclose(boundary.volume, 42 * 12 * 20)
        # Compare like locations even if node ordering changes across meshing runs.
        surfaces.append(values[np.lexsort(pts.T)])
        measures.append([data["peak_mpa"], data["displacement_mm"]])
    assert np.allclose(measures[1], np.array(measures[0]) * 2, rtol=0.001)
    assert np.allclose(surfaces[1], surfaces[0] * 2, rtol=0.001)


async def test_filament_catalog_drives_real_fem_and_rejects_unknown_inputs(client, coupon):
    catalog = (await client.get("/api/bootstrap")).json()["stress_materials"]
    assert len(catalog) == len({m["name"] for m in catalog})
    assert {m["name"]: (m["reference_mpa"], m["young_mpa"]) for m in catalog} == {
        "拓竹 PLA Basic V3.0": (7.75, 2060),
        "拓竹 PLA Matte V3.0": (5.5, 1670),
        "拓竹 PETG Basic V3.0": (8.75, 2550),
        "拓竹 PETG HF V1.0": (5.75, 1540),
        "拓竹 ABS V3.0": (7, 1960),
        "拓竹 ASA V3.0": (7.75, 2120),
    }
    part = await complete(client, mode="code", code=coupon)
    url = f"/api/parts/{part['id']}/stress"
    for invalid in ({"material": "PLA"}, {"young_mpa": 5000}, {"reference_divisor": 2}):
        assert (await client.post(url, json=invalid)).status_code == 422
    case = {"fixed": "-X", "direction": "-Z", "load_kg": 1}
    base = (await client.post(url, json=case)).json()
    assert "material" not in base and base["young_mpa"] == 3000
    for m in catalog:
        assert m["reference_divisor"] == 4
        assert m["reference_mpa"] == min(m["tensile_xy_mpa"], m["tensile_z_mpa"]) / 4
        assert m["source"].startswith("https://store.bblcdn.com/")
        response = await client.post(url, json={**case, "material": m["name"]})
        assert response.is_success
        data = response.json()
        assert data["material"] == m["name"] and data["young_mpa"] == m["young_mpa"]
        # With fixed Poisson ratio and prescribed forces, displacement scales as 1/E.
        assert data["peak_mpa"] == pytest.approx(base["peak_mpa"], rel=0.001)
        assert data["displacement_mm"] == pytest.approx(
            base["displacement_mm"] * 3000 / m["young_mpa"], rel=0.001
        )


def test_touching_corner_is_not_a_manifold_vertex():
    cube = trimesh.creation.box(extents=[2, 2, 2])
    pinched = cube + cube.copy().apply_translation([2, 2, 2])
    pinched.merge_vertices()
    # Edge counts alone pass on this example.
    assert pinched.is_watertight and pinched.is_volume
    with pytest.raises(GeometryFailure, match="non-manifold vertex"):
        validate(pinched)
