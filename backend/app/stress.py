"""Optional static analysis on the actual STEP solid, in N / mm / MPa.

A first-order, homogeneous isotropic approximation. It cannot certify strength of
a printed part, including infill, inter-layer bonding or the user's real fixture.
"""

from __future__ import annotations

import tempfile
from pathlib import Path

import gmsh
import numpy as np
import trimesh
from scipy.spatial import cKDTree
from skfem import Basis, ElementTetP1, ElementVector, MeshTet, asm, condense
from skfem import solve as fem_solve
from skfem.models.elasticity import lame_parameters, linear_elasticity

from .geometry import read_mesh
from .materials import POISSON, young_mpa


def tetrahedra(step: bytes, target: float) -> MeshTet:
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "model.step"
        path.write_bytes(step)
        gmsh.initialize(readConfigFiles=False, interruptible=False)
        try:
            for key, value in {
                "General.Terminal": 0,
                "General.NumThreads": 1,
                "Mesh.MaxNumThreads3D": 1,
                "Mesh.MeshSizeFromCurvature": 0,
                "Mesh.MeshSizeMin": target * 0.45,
                "Mesh.MeshSizeMax": target,
                "Mesh.MeshSizeExtendFromBoundary": 0,
                "Mesh.ElementOrder": 1,
                "Mesh.Optimize": 1,
            }.items():
                gmsh.option.setNumber(key, value)
            gmsh.model.add("part")
            gmsh.model.occ.importShapes(str(path))
            gmsh.model.occ.synchronize()
            gmsh.model.mesh.generate(3)
            tags, coordinates, _ = gmsh.model.mesh.getNodes()
            _, node_ids = gmsh.model.mesh.getElementsByType(4)
        finally:
            gmsh.finalize()
    if len(node_ids) < 4 or len(tags) > 11000 or len(node_ids) > 240000:
        raise ValueError("当前零件无法生成适合交互求解的四面体网格，请简化小特征。")
    order = np.argsort(tags)
    node_id = order[np.searchsorted(tags[order], node_ids)]
    unique, index = np.unique(node_id, return_inverse=True)
    return MeshTet(coordinates.reshape(-1, 3)[unique].T.copy(), index.reshape(-1, 4).T.copy())


def boundary(p, nodes, axis, positive):
    points = p[axis, nodes]
    end = np.max(points) if positive else np.min(points)
    distances = np.abs(points - end)
    # Use the whole end plane when planar. Curved ends use the nearest narrow cap.
    for ratio in (1e-5, 0.01, 0.03, 0.06, 0.10):
        chosen = nodes[distances <= max(1e-5, np.ptp(points) * ratio)]
        if (
            len(chosen) >= 3
            and np.linalg.matrix_rank(p[:, chosen] - p[:, chosen].mean(axis=1, keepdims=True), tol=1e-7)
            >= 2
        ):
            return chosen, float(distances[distances <= max(1e-5, np.ptp(points) * ratio)].max())
    raise ValueError("在所选方向找不到可靠约束面，请切换固定方向。")


def stress_surface(mesh: MeshTet, nodes, nodal, volume: float) -> dict:
    """Expose only exterior P1 facets with outward winding and shared node values."""
    boundary_ids = mesh.boundary_facets()
    faces = mesh.facets[:, boundary_ids].T.copy()
    # scikit-fem sorts the facet indices. Recover the exterior normal from the
    # tetrahedron on the interior side, including the walls of holes and slots.
    owners = mesh.f2t[:, boundary_ids].max(axis=0)
    points = mesh.p.T
    tri = points[faces]
    inward = points[mesh.t[:, owners].T].mean(axis=1) - tri[:, 0]
    normals = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    flip = np.einsum("ij,ij->i", normals, inward) > 0
    faces[flip] = faces[flip][:, [0, 2, 1]]
    lookup = np.full(mesh.nvertices, -1, dtype=np.int32)
    lookup[nodes] = np.arange(len(nodes))
    indices = lookup[faces]
    vertices = points[nodes]
    values = nodal[nodes]
    if np.min(indices) < 0 or not np.isfinite(values).all() or np.min(values) < 0:
        raise ValueError("有限元表面节点或应力值异常，已停止绘制。")
    skin = trimesh.Trimesh(vertices=vertices, faces=indices, process=False)
    if not skin.is_volume or not np.isclose(skin.volume, volume, rtol=1e-7):
        raise ValueError("有限元表面与四面体网格不一致，已停止绘制。")
    return {
        "vertices_mm": vertices.ravel().tolist(),
        "indices": indices.ravel().tolist(),
        "node_mpa": values.tolist(),
    }


def solve(stl: bytes, step: bytes, settings: dict):
    surface = read_mesh(stl)
    length = max(surface.extents)
    mesh = tetrahedra(step, float(length / 14))
    # Guard against missing tetrahedral regions and very coarse approximations.
    a = mesh.p[:, mesh.t].transpose(2, 1, 0)
    volumes = np.abs(np.linalg.det(a[:, 1:] - a[:, :1])) / 6
    if not np.isclose(volumes.sum(), surface.volume, rtol=0.12) or np.min(volumes) <= 0:
        raise ValueError("四面体与原始实体体积偏差过大，已停止求解。")
    fixed = settings["fixed"]
    direction = settings["direction"]
    kg = float(settings["load_kg"])
    axis = "XYZ".index(fixed[1])
    nodes = mesh.boundary_nodes()
    anchor, anchor_depth = boundary(mesh.p, nodes, axis, fixed[0] == "+")
    loaded, load_depth = boundary(mesh.p, nodes, axis, fixed[0] != "+")
    basis = Basis(mesh, ElementVector(ElementTetP1()))
    modulus = young_mpa(settings.get("material"))
    lam, mu = lame_parameters(modulus, POISSON)
    K = asm(linear_elasticity(lam, mu), basis)
    F = np.zeros(basis.N)
    free_axis = "XYZ".index(direction[1])
    force = kg * 9.80665 * (1 if direction[0] == "+" else -1)
    F[basis.nodal_dofs[free_axis, loaded]] = force / len(loaded)
    D = basis.nodal_dofs[:, anchor].ravel()
    u = fem_solve(*condense(K, F, D=D))
    residual = K @ u - F
    residual[D] = 0
    if not np.isfinite(u).all() or np.linalg.norm(residual) > 1e-5 * abs(force):
        raise ValueError("有限元求解未收敛，请修改约束。")
    # Stress is constant per P1 tetrahedron. Use volume-weighted nodal recovery.
    grad = basis.interpolate(u).grad.mean(axis=-1)
    eps = (grad + grad.swapaxes(0, 1)) * 0.5
    sigma = 2 * mu * eps + lam * np.eye(3)[:, :, None] * np.trace(eps, axis1=0, axis2=1)
    dev = sigma - np.eye(3)[:, :, None] * np.trace(sigma, axis1=0, axis2=1) / 3
    vm = np.sqrt(1.5 * np.sum(dev * dev, axis=(0, 1)))
    nodal = np.bincount(mesh.t.ravel(), np.tile(vm * volumes, 4)) / np.bincount(
        mesh.t.ravel(), np.tile(volumes, 4)
    )
    # Retain a per-STL-face approximation for clients that consume the original
    # triangle indices. The viewer interpolates directly on the FEM boundary.
    distances, nearest = cKDTree(mesh.p[:, nodes].T).query(surface.triangles_center, k=3)
    weights = 1 / np.maximum(distances, 1e-6) ** 2
    values = (nodal[nodes[nearest]] * weights).sum(axis=1) / weights.sum(axis=1)
    disp = np.linalg.norm(u[basis.nodal_dofs], axis=0)
    return {
        "surface": stress_surface(mesh, nodes, nodal, float(volumes.sum())),
        "face_mpa": np.round(values, 8).tolist(),
        "peak_mpa": float(vm.max()),
        "scale_mpa": float(np.percentile(nodal[nodes], 99)),
        "displacement_mm": float(np.max(disp)),
        "nodes": int(mesh.nvertices),
        "elements": int(mesh.nelements),
        "fixed_nodes": len(anchor),
        "force_nodes": len(loaded),
        "fixed_depth_mm": anchor_depth,
        "loaded_depth_mm": load_depth,
        "young_mpa": modulus,
        "poisson": POISSON,
        "force_n": abs(force),
        **settings,
    }
