"""Trusted half of the CAD kernel, separate from the Python evaluator.

The final binary STL is the source of truth for all per-face arrays. Never run a
mesh-reordering operation between the final read and any face-indexed measurement.
"""

from __future__ import annotations

import io
import math
import struct
import tempfile
from collections.abc import Callable
from pathlib import Path

import cadquery as cq
import manifold3d as manifold
import numpy as np
import trimesh
from igl.copyleft.cgal import remesh_self_intersections
from OCP.Bnd import Bnd_Box
from OCP.BRepAlgoAPI import BRepAlgoAPI_Check
from OCP.BRepBndLib import BRepBndLib
from scipy.sparse import csr_matrix
from scipy.sparse.csgraph import connected_components

from .inspection import probe
from .sandbox import GeometryFailure
from .strength import WALL_LIMIT

MAX_TRIANGLES = 350_000
MAX_FILE = 48 * 1024 * 1024
BED_MM = 256.0
STL_DEFLECTION = 0.025
ANGLE_DEFLECTION = 0.115
BED_CONTACT = 0.025


class MeshIntersection(GeometryFailure):
    """A valid B-Rep can have intersecting triangles on a coarse STL mesh."""


def sketch_mesh(shapes: list[dict]) -> dict:
    """Bounded, low-resolution preview only. No B-Rep evaluation or artifact writes."""
    if not 1 <= len(shapes) <= 48:
        raise GeometryFailure("Invalid preview complexity")
    solid = None
    missed = []
    for index, row in enumerate(shapes, 1):
        center, size, angles = (row[k] for k in ("center", "size", "rotation"))
        if any(len(v) != 3 or not all(abs(x) <= 50000 for x in v) for v in (center, size, angles)):
            raise GeometryFailure("Invalid preview vector")
        if min(size) < 0.001:
            raise GeometryFailure("Invalid preview size")
        kind = row["kind"]
        if kind == "box":
            primitive = manifold.Manifold.cube(size, center=True)
        elif kind in {"cylinder", "cone"}:
            upper = 0.5 if kind == "cylinder" else 0.0
            primitive = manifold.Manifold.cylinder(1, 0.5, upper, 48, True).scale(size)
        elif kind == "prism":
            points = np.asarray(row["outline"], dtype=np.float64)
            if (
                not 3 <= len(points) <= 32
                or points.shape != (len(points), 2)
                or not np.all(np.abs(points) <= 50000)
            ):
                raise GeometryFailure("Invalid preview outline")
            section = manifold.CrossSection(points)
            if section.is_empty():
                raise GeometryFailure("Empty preview outline")
            primitive = section.extrude(size[2]).translate((0, 0, -size[2] / 2))
        elif kind == "ellipsoid":
            primitive = manifold.Manifold.sphere(0.5, 24).scale(size)
        else:
            raise GeometryFailure("Invalid preview primitive")
        primitive = primitive.rotate(angles).translate(center)
        if row["op"] == "cut" and solid is not None:
            before = solid.volume()
            solid = solid - primitive
            if solid.volume() >= before - max(1e-9, before * 1e-12):
                missed.append(index)
        elif row["op"] == "add":
            solid = primitive if solid is None else solid + primitive
        else:
            raise GeometryFailure("Invalid preview operation")
        if solid.num_tri() > 24000:
            raise GeometryFailure("Preview is too detailed")
    if solid is None or solid.is_empty() or not solid.volume() > 0:
        raise GeometryFailure("Empty preview")
    mesh = solid.to_mesh()
    points = mesh.vert_properties[:, :3].astype(np.float64)
    extents = np.ptp(points, axis=0)
    if not np.isfinite(points).all() or min(extents) < 0.0001:
        raise GeometryFailure("Invalid preview bounds")
    return {
        "vertices": np.round(points - (points.max(axis=0) + points.min(axis=0)) / 2, 6).ravel().tolist(),
        "indices": mesh.tri_verts.ravel().tolist(),
        "dimensions_mm": np.round(extents, 5).tolist(),
        "missed_cuts": missed,
    }


def bounds(shape: cq.Shape) -> np.ndarray:
    b = Bnd_Box()
    BRepBndLib.AddOptimal_s(shape.wrapped, b, False, False)
    return np.array(b.Get()).reshape(2, 3)


def get_solid(data: bytes, *, on_bed: bool = True) -> cq.Shape:
    s = cq.Shape.importBin(io.BytesIO(data))
    if len(s.Solids()) != 1 or not s.isValid() or not BRepAlgoAPI_Check(s.wrapped, True, True).IsValid():
        raise GeometryFailure("OCCT found a non-solid, short edge, self-interference or invalid B-Rep")
    bb = bounds(s)
    size = bb[1] - bb[0]
    if np.any(size < 0.05) or np.any(size > 2000) or not np.isfinite(bb).all():
        raise GeometryFailure("Invalid dimensions. Model a physical part in millimetres.")
    return place_on_bed(s) if on_bed else s


def place_on_bed(s: cq.Shape) -> cq.Shape:
    # Center in XY and rest the lowest point on the bed. Never rescale.
    bb = bounds(s)
    cx, cy = bb.mean(axis=0)[:2]
    return s.translate((-float(cx), -float(cy), -float(bb[0, 2])))


def check_cut(plain: cq.Shape, part: cq.Shape, plan: dict) -> dict:
    """Measure the change caused by a cut switch, in the original script frame."""
    removed = plain.Volume() - part.Volume()
    if removed <= 0.01:
        raise GeometryFailure(
            "The cable_slot switch removes no material. Its cutter must cross the free "
            "edge and the entire thickness of the upper jaw, not the empty gap."
        )
    report = {"slot_removed_mm3": round(removed, 4)}
    if not (slot := plan.get("edge_slot")):
        return report
    change = plain.cut(part)
    pieces = change.Solids()
    if len(pieces) != 1 or not math.isclose(change.Volume(), removed, abs_tol=1e-3, rel_tol=1e-5):
        raise GeometryFailure("The slot switch should remove one continuous notch and change nothing else.")
    source, cut = bounds(plain), bounds(pieces[0])
    width, depth, height = cut[1] - cut[0]
    span = source[1, 0] - source[0, 0]
    offset = float(cut[:, 0].mean() - source[:, 0].mean())
    if width >= span - 0.01:
        raise GeometryFailure(
            f"The notch is {width:g} mm wide, the entire jaw width. You shortened the jaw. "
            "Cut a local notch, leaving material beside it. Centre it about half the width."
        )
    top = max((v.Z for v in plain.Vertices() if abs(v.Y - source[0, 1]) < 0.01), default=source[1, 2])
    if abs(cut[0, 1] - source[0, 1]) > 0.05 or abs(cut[1, 2] - top) > 0.05:
        raise GeometryFailure("The requested upper edge notch must reach minimum Y and the top of the jaw.")
    if slot.get("centered") and abs(offset) > 0.05:
        raise GeometryFailure(
            f"The cable notch is offset by {offset:g} mm. Place its X midpoint at the jaw centre."
        )
    if (expected := slot.get("width_mm")) and abs(expected - width) > 0.05:
        raise GeometryFailure(f"Cable notch width is {width:g} mm. Required width is {expected:g} mm.")
    if (expected := slot.get("depth_mm")) and abs(expected - depth) > 0.05:
        raise GeometryFailure(
            f"Cable notch depth is {depth:g} mm. Cut only {expected:g} mm inward from the free edge along Y."
        )
    if (expected := slot.get("through_mm")) and abs(expected - height) > 0.05:
        raise GeometryFailure(
            f"Notch cuts {height:g} mm vertically. It must cross the full upper jaw thickness {expected:g} mm."
        )
    report.update(
        slot_width_mm=round(float(width), 4),
        slot_depth_mm=round(float(depth), 4),
        slot_cut_height_mm=round(float(height), 4),
        slot_offset_mm=round(offset, 4),
    )
    return report


def read_mesh(stl: bytes) -> trimesh.Trimesh:
    if len(stl) < 134:
        raise GeometryFailure("Missing binary STL data")
    count = struct.unpack_from("<I", stl, 80)[0]
    if count > MAX_TRIANGLES or len(stl) != 84 + count * 50:
        raise GeometryFailure(f"STL has invalid length or exceeds {MAX_TRIANGLES} triangles")
    mesh = trimesh.load_mesh(io.BytesIO(stl), file_type="stl", process=False)
    if len(mesh.faces) != count or not np.isfinite(mesh.vertices).all():
        raise GeometryFailure("Non-finite or missing triangle coordinates")
    # STL stores three separate vertices per triangle. Merge identical positions
    # but keep every face in file order, including its winding.
    mesh.merge_vertices(merge_tex=True, merge_norm=True, digits_vertex=8)
    return mesh


def check_vertex_links(mesh: trimesh.Trimesh) -> int:
    """After watertightness and winding checks, every oriented halfedge has a twin.

    Twin then next walks corners about the *same* vertex. Each closed vertex
    neighbourhood has exactly one such cycle. A bow-tie vertex would yield two.
    """
    order = np.argsort(mesh.edges_unique_inverse, kind="stable").astype(np.int32)
    twin = np.empty_like(order)
    twin[order[0::2]] = order[1::2]
    twin[order[1::2]] = order[0::2]
    successor = twin + 1 - 3 * (twin % 3 == 2).astype(np.int32)
    n = len(order)
    adjacency = csr_matrix(
        (np.ones(n, dtype=np.int8), successor, np.arange(n + 1, dtype=np.int32)), shape=(n, n)
    )
    fans = connected_components(adjacency, directed=False, return_labels=False)
    if fans != np.count_nonzero(mesh.referenced_vertices):
        raise GeometryFailure("STL contains a non-manifold vertex with disconnected face fans")
    return int(fans)


def validate(mesh: trimesh.Trimesh) -> dict:
    if not mesh.is_watertight:
        raise GeometryFailure("STL is not watertight: open boundaries or edges with other than two faces")
    if not mesh.is_winding_consistent or not mesh.is_volume or mesh.volume <= 0:
        raise GeometryFailure("STL winding / signed volume failed")
    if not mesh.unique_faces().all() or not mesh.nondegenerate_faces(height=1e-8).all():
        raise GeometryFailure("STL contains duplicate or zero-area triangles")
    fans = check_vertex_links(mesh)
    # Self-intersections can survive edge-valence checks. Test the actual
    # triangles using CGAL predicates. Do not remesh or reorder the user's STL.
    _, _, pairs, _, _ = remesh_self_intersections(
        np.asarray(mesh.vertices, dtype=np.float64),
        np.asarray(mesh.faces, dtype=np.int64),
        detect_only=True,
        first_only=True,
    )
    if pairs.size:
        raise MeshIntersection(f"STL contains self-intersecting faces {pairs[0].tolist()}")
    check = manifold.Manifold(
        manifold.Mesh(
            vert_properties=np.ascontiguousarray(mesh.vertices, dtype=np.float32),
            tri_verts=np.ascontiguousarray(mesh.faces, dtype=np.uint32),
        )
    )
    if (
        check.status() != manifold.Error.NoError
        or check.is_empty()
        or not math.isclose(check.volume(), mesh.volume, rel_tol=1e-5)
    ):
        raise GeometryFailure(f"Manifold 3D verification failed: {check.status()}")
    return {
        "manifold": check.status() == manifold.Error.NoError,
        "vertex_links": fans,
        "self_intersections": bool(pairs.size),
    }


def thickness(mesh: trimesh.Trimesh) -> dict:
    # Sample by area (low-discrepancy CDF) + face centres so that even small
    # isolated features have a chance to be measured. Ignore shallow edge hits.
    area = mesh.area_faces
    cdf = np.cumsum(area)
    n = min(6000, max(1024, len(area)))
    chosen = np.searchsorted(cdf, (np.arange(n) + 0.5) * cdf[-1] / n)
    indices = np.r_[chosen, np.linspace(0, len(area) - 1, min(3000, len(area)), dtype=int)]
    origins = mesh.triangles_center[indices].copy()
    # Fixed sampling design keeps repeated CAD revisions comparable.
    rng = np.random.default_rng(4181)
    uv = rng.random((n, 2))
    uv[uv.sum(axis=1) > 1] = 1 - uv[uv.sum(axis=1) > 1]
    tri = mesh.triangles[chosen]
    origins[:n] = (
        tri[:, 0] + (tri[:, 1] - tri[:, 0]) * uv[:, 0, None] + (tri[:, 2] - tri[:, 0]) * uv[:, 1, None]
    )
    directions = -mesh.face_normals[indices]
    hits = mesh.ray.intersects_first(origins + directions * 0.002, directions)
    outward = mesh.face_normals[hits]
    dot = np.einsum("ij,ij->i", outward, directions)
    # An opposing, roughly parallel surface makes a meaningful wall measurement.
    valid = (hits >= 0) & (dot > 0.80)
    length = np.einsum("ij,ij->i", outward, mesh.triangles_center[hits] - origins) / np.maximum(dot, 1e-8)
    valid &= length > 0.002
    valid &= np.isfinite(length)
    samples = length[valid]
    thin = valid & (length < WALL_LIMIT - 1e-4)
    thin_faces = np.unique(indices[thin])
    return {
        "threshold_mm": WALL_LIMIT,
        "sample_count": len(samples),
        "min_mm": round(float(np.min(samples)), 3) if len(samples) else None,
        "p05_mm": round(float(np.percentile(samples, 5)), 3) if len(samples) else None,
        "thin_faces": thin_faces.tolist(),
        "thin": bool(thin.any()),
    }


def measure(mesh: trimesh.Trimesh, progress: Callable[[str], None] | None = None) -> dict:
    checks = validate(mesh)
    if progress:
        progress("正在计算面法线与悬垂面积")
    z = mesh.face_normals[:, 2]
    # Slicer convention: 0° = vertical wall, 90° = downward ceiling. Exclude bed.
    on_bed = mesh.triangles[:, :, 2].max(axis=1) <= mesh.bounds[0, 2] + BED_CONTACT
    angles = np.degrees(np.arcsin(np.clip(-z, 0, 1)))
    risky = (angles > 45.0001) & ~on_bed
    area = float(mesh.area)
    ratio = float(mesh.area_faces[risky].sum()) / area
    volume = float(mesh.volume)
    size = mesh.bounding_box.extents
    # First-order shell model, two 0.42 mm perimeters and 4 x 0.2 mm skins.
    density = 1.24
    infill = 0.2
    shell = min(volume, float(np.sum(mesh.area_faces * (0.84 * (1 - np.abs(z)) + 0.8 * np.abs(z)))))
    extruded = shell + infill * (volume - shell)
    layers = math.ceil(round(float(size[2]), 5) / 0.2)
    seconds = extruded / 5.5 * 1.2 + layers * 2.5
    if progress:
        progress("正在沿法线采样壁厚")
    wall = thickness(mesh)
    fits = bool(np.max(size[:2]) <= BED_MM + 1e-4)
    ratio_pct = round(ratio * 100, 3)
    return {
        "watertight": bool(mesh.is_watertight),
        **checks,
        "consistent_winding": bool(mesh.is_winding_consistent),
        "triangles": len(mesh.faces),
        "vertices": len(mesh.vertices),
        "dimensions_mm": np.round(size, 4).tolist(),
        "bounds_mm": np.round(mesh.bounds, 6).tolist(),
        "surface_mm2": round(area, 3),
        "volume_cm3": round(volume / 1000, 5),
        "mass_g": round(extruded / 1000 * density, 2),
        "seconds": round(seconds),
        "print": {
            "density_g_cm3": density,
            "infill": infill,
            "layer_mm": 0.2,
            "layers": layers,
            "flow_mm3_s": 5.5,
            "wall_mm": 0.84,
            "skin_mm": 0.8,
        },
        "overhang": {
            "threshold_deg": 45,
            "faces": np.flatnonzero(risky).tolist(),
            "area_mm2": round(area * ratio, 3),
            "area_pct": ratio_pct,
            "max_deg": round(float(angles[~on_bed].max(initial=0)), 2),
            "severe": ratio >= 0.05,
        },
        "wall": wall,
        "fits_bed": fits,
        "bed_contact_mm2": round(float(mesh.area_faces[on_bed].sum()), 3),
        "needs_attention": bool(
            not fits or ratio >= 0.05 or wall["thin"] or not on_bed.any() or not wall["sample_count"]
        ),
    }


def tessellate(solid: cq.Shape, path: Path, precision: int) -> tuple[trimesh.Trimesh, bytes, int]:
    if not solid.exportStl(
        str(path),
        tolerance=STL_DEFLECTION / precision,
        angularTolerance=ANGLE_DEFLECTION / precision,
        ascii=False,
        relative=False,
        parallel=False,
    ):
        raise GeometryFailure("OCCT could not tessellate this solid")
    if path.stat().st_size > 84 + MAX_TRIANGLES * 50:
        raise GeometryFailure("Reduce the part complexity or face count")
    raw = path.read_bytes()
    mesh = read_mesh(raw)
    # OCCT may emit a collapsed triangle at periodic poles. Remove only
    # zero-area facets, then re-read and validate the exact final bytes.
    valid = mesh.nondegenerate_faces(height=1e-8)
    removed = int((~valid).sum())
    if removed:
        mesh.update_faces(valid)
        raw = trimesh.exchange.stl.export_stl(mesh)
        mesh = read_mesh(raw)
    return mesh, raw, removed


def export_checked(
    solid: cq.Shape, plan: dict | None = None, *, progress: Callable[[str], None] | None = None
) -> tuple[dict, bytes, bytes]:
    original = bounds(solid)
    exact_volume = solid.Volume()
    with tempfile.TemporaryDirectory(prefix="factory-") as d:
        stl_path = Path(d) / "part.stl"
        step_path = Path(d) / "part.step"
        solid.exportStep(str(step_path), unit="MM", outputUnit="MM")
        if not 100 < step_path.stat().st_size < MAX_FILE:
            raise GeometryFailure("STEP is missing or too large")
        if progress:
            progress("正在回读 STEP，检查自干涉、尺寸与体积")
        step_shape = cq.importers.importStep(str(step_path))
        solids = step_shape.solids().vals()
        if (
            len(solids) != 1
            or not solids[0].isValid()
            or not BRepAlgoAPI_Check(solids[0].wrapped, True, True).IsValid()
            or not math.isfinite(exact_volume)
            or exact_volume <= 0
        ):
            raise GeometryFailure("STEP round trip did not produce one valid solid")
        step_volume = solids[0].Volume()
        step_bounds = bounds(solids[0])
        if not math.isclose(step_volume, exact_volume, rel_tol=2e-4, abs_tol=1e-4) or not np.allclose(
            step_bounds, original, atol=0.015, rtol=0
        ):
            raise GeometryFailure("STEP round trip changed volume or bounds")
        if plan and (expected_volume := plan.get("annular_volume_mm3")):
            if not math.isclose(step_volume, expected_volume, rel_tol=1e-6, abs_tol=0.001):
                raise GeometryFailure(
                    f"Wrong annular STEP volume: expected {expected_volume:.5f} mm³, got "
                    f"{step_volume:.5f} mm³. Extrude the two concentric profiles together."
                )
        if progress:
            progress("正在离散化实体并导出二进制 STL")
        mesh, raw, removed = tessellate(solid, stl_path, 1)
        if progress:
            progress("正在检查 STL 水密性、顶点邻域与三角面自交")
        try:
            report = measure(mesh, progress)
        except MeshIntersection:
            # Retry once from the same solid, without cached facets. Never edit
            # the B-Rep, remove intersecting faces or relax the validators.
            if progress:
                progress("STL 三角面自交，正在从同一实体细化网格并重新校验")
            mesh, raw, removed = tessellate(solid.copy(mesh=False), stl_path, 2)
            report = measure(mesh, progress)
            report["stl_refined"] = True
        step = step_path.read_bytes()
    if progress and plan:
        progress("正在核对 STL 功能截面与装配尺寸")
    report["inspection"] = probe(mesh, plan or {})
    if not np.allclose(mesh.bounds, original, atol=0.06, rtol=0) or not math.isclose(
        mesh.volume, exact_volume, rel_tol=0.012, abs_tol=0.001
    ):
        raise GeometryFailure("Tessellation does not preserve OCCT dimensions or volume within tolerance")
    report.update(
        {
            "step_valid": True,
            "step_self_interference": False,
            "step_dimensions_mm": np.round(step_bounds[1] - step_bounds[0], 5).tolist(),
            "step_max_bound_error_mm": round(float(np.max(np.abs(step_bounds - original))), 8),
            "step_volume_error_mm3": round(abs(step_volume - exact_volume), 8),
            "stl_max_bound_error_mm": round(float(np.max(np.abs(mesh.bounds - original))), 8),
            "stl_volume_error_mm3": round(abs(float(mesh.volume) - exact_volume), 8),
            "step_volume_cm3": round(step_volume / 1000, 6),
            "solid_count": len(solids),
            "stl_bytes": len(raw),
            "step_bytes": len(step),
            "collapsed_removed": removed,
        }
    )
    return report, raw, step
