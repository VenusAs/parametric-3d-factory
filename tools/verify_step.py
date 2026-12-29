"""Reopen downloaded STEP files with OCCT independently of the factory service.

Takes trusted, locally generated JSON manifests. Never executes a bundle's Python
program. A new directory is required so stale reports cannot count as fresh ones.
"""

import argparse
import hashlib
import json
import math
import tempfile
import time
from collections import Counter
from pathlib import Path

import cadquery as cq
from OCP.Bnd import Bnd_Box
from OCP.BRepAlgoAPI import BRepAlgoAPI_Check
from OCP.BRepBndLib import BRepBndLib


def require(valid: bool, message: str) -> None:
    if not valid:
        raise ValueError(message)


def inspect_step(path: Path) -> dict:
    started = time.monotonic()
    meta = json.loads(path.read_bytes())
    reference = meta["dfm"]
    step = path.with_suffix(".step")
    require(not step.is_symlink() and 100 < step.stat().st_size < 48 * 1024**2, "Unexpected STEP file")
    data = step.read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    require(digest == meta["sha256"]["step"], "STEP digest mismatch")
    require(data.startswith(b"ISO-10303-21;") and data.rstrip().endswith(b"END-ISO-10303-21;"), "Bad STEP")
    # Read exactly the verified bytes, with no adjacent files for external references.
    with tempfile.TemporaryDirectory(prefix="factory-readback-") as directory:
        copy = Path(directory) / "part.step"
        copy.write_bytes(data)
        roots = cq.importers.importStep(str(copy)).vals()
    require(len(roots) == 1 and len(roots[0].Solids()) == 1, "Expected one STEP root and one solid")
    root = roots[0]
    solid = root.Solids()[0]
    if root.ShapeType() != "Solid":
        require(len(root.Faces()) == len(solid.Faces()), "Detached STEP face")
        require(len(root.Edges()) == len(solid.Edges()), "Detached STEP edge")
        require(len(root.Vertices()) == len(solid.Vertices()), "Detached STEP vertex")
        require(root.isValid(), "Invalid STEP container")
    require(solid.isValid(), "Invalid STEP boundary representation")
    require(BRepAlgoAPI_Check(solid.wrapped, True, True).IsValid(), "Self-interference or short edge")
    volume = solid.Volume()
    require(math.isfinite(volume) and volume > 0, "Invalid STEP volume")
    require(
        math.isclose(volume / 1000, reference["step_volume_cm3"], rel_tol=0, abs_tol=1e-6),
        "STEP volume differs from manifest",
    )
    box = Bnd_Box()
    BRepBndLib.AddOptimal_s(solid.wrapped, box, False, False)
    coords = box.Get()
    sizes = [coords[i + 3] - coords[i] for i in range(3)]
    require(
        all(
            math.isfinite(size) and size > 0 and math.isclose(size, expected, rel_tol=0, abs_tol=1e-4)
            for size, expected in zip(sizes, reference["step_dimensions_mm"], strict=True)
        ),
        "STEP dimensions differ from manifest",
    )
    surfaces = Counter(face.geomType() for face in solid.Faces())
    return {
        "id": meta["id"],
        "step_sha256": digest,
        "solid_count": 1,
        "valid": True,
        "occt_strict": True,
        "elapsed": round(time.monotonic() - started, 4),
        "dimensions_mm": sizes,
        "volume_mm3": volume,
        "cylinders": surfaces["CYLINDER"],
        "faces": surfaces.total(),
        "surface_types": dict(sorted(surfaces.items())),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifests", type=Path, nargs="+")
    parser.add_argument("--out", type=Path, required=True, help="New folder of per-file JSON reports")
    args = parser.parse_args()
    if args.out.exists() or len({path.stem for path in args.manifests}) != len(args.manifests):
        parser.error("Use a new output directory and distinct sample names")
    args.out.mkdir(parents=True)
    for path in args.manifests:
        try:
            report = inspect_step(path)
            with (args.out / (path.stem + ".json")).open("x", encoding="utf-8") as result:
                json.dump(report, result, indent=2, allow_nan=False)
                result.write("\n")
            print(f"{path.stem} | {report['volume_mm3']:.6f} mm³ | {report['surface_types']}", flush=True)
        except (OSError, RuntimeError, KeyError, TypeError, ValueError) as exc:
            raise SystemExit(f"{path}: {exc}") from exc


if __name__ == "__main__":
    main()
