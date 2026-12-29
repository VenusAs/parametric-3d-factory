#!/usr/bin/env python3
"""Independent STL metrology for circular profiles, bore patterns and orthogonal parts.

Takes the original report + its sibling STL, checks the digest, then measures
the printed surface without executing the source or using its parameter values.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

import numpy as np
import trimesh
from scipy.signal import find_peaks


def loops(mesh: trimesh.Trimesh, z: float) -> list[np.ndarray]:
    section = mesh.section(plane_normal=[0, 0, 1], plane_origin=[0, 0, z])
    if section is None:
        raise ValueError(f"Empty section at {z} mm")
    paths = section.discrete
    if not paths or not all(np.allclose(p[0], p[-1], atol=1e-5) for p in paths):
        raise ValueError(f"Non-closed contours at {z} mm")
    return [p[:-1, :2] for p in paths]


def orthogonal(mesh: trimesh.Trimesh):
    """Tabulate solid Z intervals within each distinct XY cell.

    For an axis-aligned polyhedron the only places where a vertical section
    can change are projected face boundaries. Deduplicate coplanar triangles,
    sample each open rectangular cell once, then integrate over all cells.
    Report positions measured from the minimum corner of the actual mesh.
    """
    normals = np.abs(mesh.face_normals)
    if np.any(np.max(normals, axis=1) < 1 - 1e-12):
        raise ValueError("Use an axis-aligned orthogonal mesh without fillets or inclined faces.")
    lower = mesh.bounds[0]
    edges = []
    for axis in (0, 1):
        planes = mesh.triangles[normals[:, axis] > 0.999999, 0, axis]
        edges.append(np.unique(planes))
    x, y = edges
    nx, ny = len(x) - 1, len(y) - 1
    if nx < 1 or ny < 1 or nx * ny > 20000:
        raise ValueError("Inconsistent or too many rectangular regions")
    centers = np.meshgrid((x[:-1] + x[1:]) / 2, (y[:-1] + y[1:]) / 2)
    origins = np.column_stack(
        [centers[0].ravel(), centers[1].ravel(), np.full(nx * ny, mesh.bounds[1, 2] + 1)]
    )
    heights = [[] for _ in range(nx * ny)]
    for offset in range(0, len(origins), 256):
        rays = origins[offset : offset + 256]
        hits, ids, _ = mesh.ray.intersects_location(
            rays, np.tile([0, 0, -1], (len(rays), 1)), multiple_hits=True
        )
        if not len(ids):
            continue
        for index, z in zip(ids, hits[:, 2], strict=True):
            heights[offset + index].append(float(z - lower[2]))

    def span(a, b):
        return [round(float(a), 5), round(float(b), 5)]

    integral = 0.0
    bands = []
    for j in range(ny):
        runs = []
        for i in range(nx):
            hits = sorted(heights[j * nx + i])
            if len(hits) % 2:
                raise ValueError("Odd number of intersections with a closed surface")
            if not hits:
                continue
            pairs = list(zip(hits[::2], hits[1::2], strict=True))
            integral += (x[i + 1] - x[i]) * (y[j + 1] - y[j]) * sum(b - a for a, b in pairs)
            z = [span(a, b) for a, b in pairs]
            run = span(x[i] - lower[0], x[i + 1] - lower[0])
            if runs and runs[-1]["x_mm"][1] == run[0] and runs[-1]["solid_z_mm"] == z:
                runs[-1]["x_mm"][1] = run[1]
            else:
                runs.append({"x_mm": run, "solid_z_mm": z})
        row = span(y[j] - lower[1], y[j + 1] - lower[1])
        if bands and bands[-1]["intervals"] == runs:
            bands[-1]["y_mm"][1] = row[1]
        else:
            bands.append({"y_mm": row, "intervals": runs})
    if not np.isclose(integral, mesh.volume, rtol=1e-6, atol=1e-5):
        raise ValueError("Section integration disagrees with the STL volume")
    return {
        "origin_mm": lower.tolist(),
        "cells": nx * ny,
        "integrated_volume_mm3": round(float(integral), 5),
        "bands_from_minimum_corner": bands,
    }


def fit_circle(points: np.ndarray):
    """Fit a circle without assuming the loop's centre or uniform vertex density."""
    matrix = np.column_stack((2 * points, np.ones(len(points))))
    coeff, _, rank, _ = np.linalg.lstsq(matrix, np.sum(points**2, axis=1), rcond=None)
    if rank != 3:
        raise ValueError("Degenerate section")
    centre = coeff[:2]
    r = np.linalg.norm(points - centre, axis=1)
    if np.ptp(r) > max(0.12, 0.005 * r.mean()):
        raise ValueError("A cross section significantly deviates from a circle")
    return centre, 2 * np.max(r)


def round_holes(mesh: trimesh.Trimesh):
    observations = []
    for fraction in (0.17, 0.5, 0.83):
        z = mesh.bounds[0, 2] + fraction * mesh.extents[2]
        circles = sorted((fit_circle(loop) for loop in loops(mesh, z)), key=lambda a: -a[1])
        center, size = circles.pop(0)
        inner = [d for pos, d in circles if np.linalg.norm(pos - center) < 0.05]
        others = [(pos - center, d) for pos, d in circles if np.linalg.norm(pos - center) >= 0.05]
        angular = sorted(others, key=lambda a: np.arctan2(*a[0][::-1]))
        angles = np.array([np.arctan2(*v[::-1]) for v, _ in angular])
        steps = np.diff(np.r_[angles, angles[:1] + 2 * np.pi])
        observations.append(
            {
                "height_mm": round(float(z), 4),
                "outer_diameter_mm": round(float(size), 4),
                "concentric_bores_mm": np.round(inner, 4).tolist(),
                "offset_bore_count": len(others),
                "bore_diameters_mm": [round(float(d), 4) for _, d in angular],
                "pitch_diameters_mm": [round(float(np.linalg.norm(v) * 2), 4) for v, _ in angular],
                "spacing_degrees": np.rad2deg(steps).round(4).tolist(),
            }
        )
    return {"sections": observations}


def fluted(mesh: trimesh.Trimesh, count: int):
    """Track the phase of the nth circular harmonic across successive slices.

    Assumes a concentric cylindrical bore, a planar closed bottom, equally
    spaced radial peaks and less than half a tooth pitch twist per sample.
    """
    center = mesh.bounds.mean(axis=0)
    top = mesh.bounds[1, 2]
    rays, _, _ = mesh.ray.intersects_location(
        [[center[0], center[1], top + 2]], [[0, 0, -1]], multiple_hits=True
    )
    if len(rays) != 2 or abs(rays[:, 2].min() - mesh.bounds[0, 2]) > 0.05:
        raise ValueError("Expected a solid floor at the build plane beneath a central opening")
    base = np.ptp(rays[:, 2])
    if top - rays[:, 2].max() < 0.8:
        raise ValueError("No open cavity")
    heights = np.linspace(rays[:, 2].max() + 0.4, top - 0.4, count)
    phases, counts, inner, groove, peaks, walls = [], [], [], [], [], []
    for z in heights:
        paths = sorted(
            [loop - center[:2] for loop in loops(mesh, z)],
            key=lambda poly: np.max(np.linalg.norm(poly, axis=1)),
        )
        if len(paths) != 2:
            raise ValueError(f"Expected two loops at z={z}, found {len(paths)}")
        hole, poly = paths
        r = np.linalg.norm(poly, axis=1)
        h = np.linalg.norm(hole, axis=1)
        hits, _ = find_peaks(np.tile(r, 3), prominence=0.5)
        hits = hits[(hits >= len(r)) & (hits < 2 * len(r))] - len(r)
        n = len(hits)
        if not n:
            raise ValueError("No distinct radial flutes with at least 0.5 mm prominence")
        phase = np.exp(1j * n * np.arctan2(poly[hits, 1], poly[hits, 0])).mean()
        if abs(phase) < 0.95:
            raise ValueError("Peaks are not evenly spaced")
        phases.append(np.angle(phase))
        counts.append(n)
        inner.append(2 * h.max())
        peaks.append(2 * r.max())
        groove.append(np.ptp(r))
        walls.append(r.min() - h.max())
    if len(set(counts)) != 1:
        raise ValueError(f"Inconsistent number of flutes: {counts}")
    slopes = np.polyfit(heights, np.unwrap(phases) / counts[0], 1)
    rotation = np.rad2deg(slopes[0] * mesh.extents[2])
    return {
        "section_count": count,
        "center_floor_mm": round(float(base), 4),
        "peak_count_each_section": counts[0],
        "outer_diameter_mm": round(float(np.max(peaks)), 4),
        "bore_diameter_mm": round(float(np.max(inner)), 4),
        "minimum_radial_wall_mm": round(float(np.min(walls)), 4),
        "mean_ridge_depth_mm": round(float(np.mean(groove)), 4),
        "estimated_total_twist_degrees": round(float(rotation), 4),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("metadata", type=Path)
    parser.add_argument("--profile", choices=("bores", "fluted", "orthogonal"), required=True)
    parser.add_argument("--sections", type=int, default=32)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    if not 4 <= args.sections <= 512:
        parser.error("Use 4 to 512 sections")
    info = json.loads(args.metadata.read_bytes())
    source = args.metadata.with_suffix(".stl")
    digest = hashlib.sha256(source.read_bytes()).hexdigest()
    if digest != info["sha256"]["stl"]:
        raise ValueError("Digest differs from downloaded report")
    mesh = trimesh.load_mesh(source, process=True)
    if not mesh.is_volume:
        raise ValueError("Invalid volume")
    if args.profile == "fluted":
        measurements = fluted(mesh, args.sections)
    elif args.profile == "orthogonal":
        measurements = orthogonal(mesh)
    else:
        measurements = round_holes(mesh)
    result = {
        "id": info["id"],
        "stl_sha256": digest,
        "profile": args.profile,
        "dimensions_mm": np.round(mesh.extents, 4).tolist(),
        **measurements,
    }
    content = json.dumps(result, indent=2, allow_nan=False)
    if args.out:
        with args.out.open("x") as f:
            f.write(content + "\n")
    print(content)


if __name__ == "__main__":
    main()
