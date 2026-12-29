"""Recheck delivered CAD evidence offline. Python standard library only, no script execution.

This checks the supplied files and recorded runs. To repeat OCCT, CGAL and
PrusaSlicer themselves, run quality_gate.sh --samples <evidence>/samples --slice.
"""

import argparse
import hashlib
import json
import math
import struct
from collections import Counter
from pathlib import Path


def require(valid, message):
    if not valid:
        raise ValueError(message)


def sha(path):
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def check_files(root: Path):
    manifest = root / "SHA256SUMS"
    require(manifest.is_file() and not manifest.is_symlink(), "Missing SHA256SUMS")
    expected = manifest.read_text(encoding="utf-8").splitlines()
    actual = []
    for path in sorted(root.rglob("*")):
        require(not path.is_symlink(), f"Unexpected link {path.name}")
        if path.is_file() and path != manifest:
            name = path.relative_to(root).as_posix()
            actual.append(f"{sha(path)}  {name}")
    require(actual and sorted(actual) == sorted(expected), "Missing, additional or altered evidence file")


def verify_source(evidence: Path, source: Path) -> int:
    """Compare only listed project files. Do not traverse a checkout or read its local environment."""
    source = source.resolve(strict=True)
    seen = set()
    inventory = evidence / "validation" / "source-files.sha256"
    for line in inventory.read_text(encoding="utf-8").splitlines():
        checksum, sep, name = line.partition("  ")
        path = Path(name)
        require(
            sep and len(checksum) == 64 and all(c in "0123456789abcdef" for c in checksum),
            "Invalid source checksum",
        )
        require(
            path.parts
            and not path.is_absolute()
            and ".." not in path.parts
            and not any(p.startswith(".env") and p != ".env.example" for p in path.parts)
            and path not in seen,
            "Unsafe or duplicate source entry",
        )
        item = source
        for component in path.parts:
            item = item / component
            require(not item.is_symlink(), f"Linked source path: {name}")
        require(item.is_file() and sha(item) == checksum, f"Source mismatch: {name}")
        seen.add(path)
    require(
        {Path("backend/app/pipeline.py"), Path("frontend/src/lib/useFactory.ts")} <= seen,
        "Missing core source entries",
    )
    return len(seen)


def mesh_check(stl: Path, dfm: dict):
    """Recompute oriented edge pairing and signed volume from the binary STL."""
    with stl.open("rb") as handle:
        header = handle.read(84)
        require(len(header) == 84, "Missing binary STL header")
        count = int.from_bytes(header[80:84], "little")
        record = struct.Struct("<12fH")
        require(count == dfm["triangles"] > 0, "Triangle count mismatch")
        require(stl.stat().st_size == 84 + record.size * count, "STL length mismatch")
        edges = Counter()
        products = []
        for _ in range(count):
            item = record.unpack(handle.read(record.size))
            require(all(map(math.isfinite, item[:12])), "Invalid coordinates")
            a, b, c = item[3:6], item[6:9], item[9:12]
            for u, v in ((a, b), (b, c), (c, a)):
                require(u != v, "Collapsed edge")
                edges[u, v] += 1
            products.append(
                a[0] * (b[1] * c[2] - b[2] * c[1])
                + a[1] * (b[2] * c[0] - b[0] * c[2])
                + a[2] * (b[0] * c[1] - b[1] * c[0])
            )
    require(all(n == 1 and edges[v, u] == 1 for (u, v), n in edges.items()), "Unpaired STL edges")
    volume = math.fsum(products) / 6000
    # The on-disk DFM record rounds STL cm³ to five places. Compare against
    # half of that last decimal plus a small allowance for summation order.
    require(
        volume > 0 and math.isclose(volume, dfm["volume_cm3"], rel_tol=0, abs_tol=5e-6 + 1e-10),
        "STL volume mismatch",
    )


def check_part(path: Path, rebuild: dict, root: Path) -> str:
    def read(target):
        return json.loads(target.read_bytes())

    name = path.stem
    meta = read(path)
    uid, dfm = meta["id"], meta["dfm"]
    require(rebuild["original_id"] == uid and rebuild["id"] != uid, "Invalid rebuilt revision")
    require(rebuild["llm_calls"] == 0 and rebuild["same_stl"] is True, "Rebuild was not reproducible")
    source = path.with_suffix(".py")
    require(source.read_text(encoding="utf-8") == meta["code"], "Program mismatch")
    require(sha(source) == rebuild["source_sha256"], "Recompiled a different program")
    hashes = {k: sha(path.with_suffix("." + k)) for k in ("step", "stl")}
    require(hashes == meta["sha256"] == rebuild["original_sha256"], "Export digest mismatch")
    require(hashes["stl"] == rebuild["sha256"]["stl"], "Recompiled STL differs")
    require(dfm["solid_count"] == 1 and dfm["self_intersections"] is False, "Failed topology")
    require(all(dfm[k] for k in ("manifold", "watertight", "step_valid", "consistent_winding")), name)
    mesh_check(path.with_suffix(".stl"), dfm)
    step = path.with_suffix(".step").read_bytes().strip()
    require(step.startswith(b"ISO-10303-21;") and step.endswith(b"END-ISO-10303-21;"), "STEP truncated")
    cad = read(root / "occt" / (name + ".json"))
    require(cad["id"] == uid and cad["step_sha256"] == hashes["step"], "Wrong STEP readback")
    require(cad["valid"] and cad["occt_strict"] and cad["solid_count"] == 1, "OCCT failure")
    require(rebuild["step_self_interference"] is False, "Rebuilt STEP check missing")
    require(
        math.isclose(cad["volume_mm3"] / 1000, dfm["step_volume_cm3"], abs_tol=1e-6, rel_tol=0),
        "STEP volume",
    )
    require(
        cad["faces"] == sum(cad["surface_types"].values()) > 0
        and cad["cylinders"] == cad["surface_types"].get("CYLINDER", 0),
        "Inconsistent STEP surface inventory",
    )
    require(
        all(
            math.isclose(a, b, rel_tol=0, abs_tol=1e-4)
            for a, b in zip(cad["dimensions_mm"], dfm["step_dimensions_mm"], strict=True)
        ),
        "STEP dimensions",
    )
    for key in ("volume_cm3", "step_volume_cm3"):
        require(math.isclose(dfm[key], rebuild[key], rel_tol=0, abs_tol=1e-4), "Rebuilt volume changed")
    for key in ("dimensions_mm", "step_dimensions_mm"):
        require(
            all(math.isclose(a, b, abs_tol=1e-4) for a, b in zip(dfm[key], rebuild[key], strict=True)),
            "Rebuilt dimensions changed",
        )
    for engine in ("prusa", "bambu", "cura"):
        result = read(root / "slices" / f"{name}.{engine}.json")
        require(result["id"] == uid and result["version"], "Wrong slicer record")
        if engine == "prusa":
            require(result["sha256"] == hashes and result["slicer"] == "PrusaSlicer", "Wrong Prusa input")
            checks = [result["checks"][ext] for ext in ("stl", "step")]
        else:
            require(result["stl_sha256"] == hashes["stl"] and result["engine"] == engine, "Wrong STL")
            checks = [result]
        for check in checks:
            if engine != "cura":
                require(check["manifold"] and check["components"] == 1, "Invalid slicer geometry")
            require(check["layers"] == check["extruding_layers"] > 0, "Missing extrusion layer")
            require(check["extrusion_moves" if engine == "prusa" else "xy_e_moves"] > 0, "No extrusion")
    return hashes["stl"]


def verify(root: Path):
    check_files(root)
    records = json.loads((root / "recompile.json").read_bytes())
    manifests = sorted((root / "samples").glob("*.json"))
    require(manifests and {p.stem for p in manifests} == records.keys(), "Incomplete revision list")
    expected = {f"{name}.{suffix}" for name in records for suffix in ("json", "stl", "step", "py")}
    require({p.name for p in (root / "samples").iterdir()} == expected, "Orphaned or missing artifact")
    seen = set()
    for path in manifests:
        try:
            seen.add(check_part(path, records[path.stem], root))
        except (OSError, ValueError, KeyError, TypeError, struct.error) as exc:
            raise ValueError(f"{path.name}: {exc}") from exc
    return {"exports": len(records), "distinct_stl": len(seen), "slice_records": 4 * len(records)}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("evidence", type=Path)
    parser.add_argument(
        "--source", type=Path, help="Also check the corresponding Parametric 3D Factory source"
    )
    args = parser.parse_args()
    try:
        result = verify(args.evidence)
        if args.source:
            result["matched_source_files"] = verify_source(args.evidence, args.source)
        print(json.dumps(result, ensure_ascii=False))
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise SystemExit(f"Verification failed: {error}") from error
