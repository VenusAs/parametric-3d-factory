#!/usr/bin/env python3
"""Run real STL acceptance slices with a locally installed Bambu Studio or CuraEngine.

The user supplies the executable and its matching resource directory. No slicer,
profile or machine code is distributed. Temporary output is never sent to a printer.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path


def read(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def run(cmd, work: Path, env=None) -> str:
    response = subprocess.run(
        cmd,
        cwd=work,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        errors="replace",
        timeout=480,
    )
    if response.returncode:
        raise RuntimeError(f"Slicer exited with {response.returncode}\n{response.stdout[-1800:]}")
    return response.stdout


def paths(path: Path, engine: str, height: float) -> dict:
    layers = moves = support_moves = 0
    on_support = False
    top = last_z = extruder = 0.0
    relative_e = False
    active_layers = set()
    e_field = re.compile(r"(?:^|\s)E([-+]?(?:\d+(?:\.\d*)?|\.\d+))(?=\s|$)")
    with path.open(encoding="utf-8", errors="replace") as stream:
        for line in stream:
            if line.startswith((";TYPE:", "; FEATURE:", ";FEATURE:")):
                feature = line.partition(":")[2].strip().lower()
                on_support = feature.startswith(("support", "tree support"))
            if engine == "cura" and line.startswith(";LAYER:"):
                layers += 1
            if engine == "bambu" and line.startswith("; Z_HEIGHT:"):
                layers += 1
                top = float(line.split(":")[1])
            if line.startswith(("M82", "M83")):
                relative_e = line.startswith("M83")
            if not line.startswith(("G0 ", "G1 ", "G2 ", "G3 ", "G92 ")):
                continue
            command = line.partition(";")[0]
            if engine == "cura" and " Z" in command:
                if match := re.search(r"\bZ([\d.]+)", command):
                    last_z = float(match[1])
            if not (match := e_field.search(command)):
                continue
            e = float(match[1])
            if command.startswith("G92 "):
                extruder = e
                continue
            delta = e if relative_e else e - extruder
            extruder += delta
            if layers and delta > 0 and (" X" in command or " Y" in command):
                moves += 1
                support_moves += int(on_support)
                active_layers.add(layers)
                if engine == "cura":
                    top = last_z
    if (
        not moves
        or layers < 1
        or len(active_layers) != layers
        or not math.isclose(top, height, abs_tol=0.21)
    ):
        raise ValueError(f"Unexpected toolpath count or height: {layers} layers, {moves} moves at {top} mm")
    return {
        "layers": layers,
        "extruding_layers": len(active_layers),
        "top_z_mm": top,
        "xy_e_moves": moves,
        "support_xy_e_moves": support_moves,
    }


def cura(exe: str, resources: Path, work: Path, height: float, support: bool):
    definitions = resources / "definitions"
    env = {
        **os.environ,
        "CURA_ENGINE_SEARCH_PATH": os.pathsep.join(
            str(resources / folder) for folder in ("definitions", "extruders")
        ),
    }
    args = [exe, "slice", "-v", "-m2", "-j", definitions / "fdmprinter.def.json"]
    general = {
        "machine_width": 256,
        "machine_depth": 256,
        "machine_height": 256,
        "center_object": "true",
        "layer_height": 0.2,
        "layer_height_0": 0.2,
        "wall_line_count": 2,
        "infill_sparse_density": 20,
        "infill_pattern": "lines",
        "infill_line_distance": 2.0,
        "line_width": 0.4,
        "infill_line_width": 0.4,
        "support_enable": "true" if support else "false",
        "adhesion_type": "none",
    }
    if support:
        general.update(support_angle=45, support_type="everywhere")
    for key, value in general.items():
        args.extend(["-s", f"{key}={value}"])
    args += [
        "-e0",
        "-j",
        definitions / "fdmextruder.def.json",
        "-s",
        "material_diameter=1.75",
        "-s",
        "machine_nozzle_size=0.4",
        "-l",
        "part.stl",
        "-o",
        "model.gcode",
    ]
    log = run(args, work, env)
    # Older CuraEngine writes a provisional header before the actual slice.
    # Read the final estimate from its post-slice log, and count the actual moves.
    result = paths(work / "model.gcode", "cura", height)
    result["profile"] = "fdmprinter + fdmextruder · 0.4 mm nozzle, 1.75 mm filament, 2 walls, lines"
    for key, pattern, convert in [
        ("version", r"Cura_SteamEngine version (\S+)", str),
        ("time_s", r"Print time \(s\): (\d+)", int),
        ("filament_mm3", r"Filament \(mm\^3\): ([\d.]+)", float),
    ]:
        if values := re.findall(pattern, log):
            result[key] = convert(values[-1])
    return result


def profile(folder: Path, name: str, visited=()) -> dict:
    """Flatten the packaged preset's inheritance and local G-code includes."""
    if name in visited or Path(name).name != name or len(visited) > 20:
        raise ValueError("Unexpected preset dependency")
    own = read(folder / (name + ".json"))
    parents = []
    if parent := own.pop("inherits", None):
        parents.append(parent)
    parents.extend(own.pop("include", []))
    data = {}
    for parent in parents:
        dependency = profile(folder, parent, (*visited, name))
        data.update(dependency)
    return {**data, **own}


def bambu(exe: str, resources: Path, work: Path, height: float, support: bool):
    bbl = resources / "profiles" / "BBL"
    presets = {
        "machine": "Bambu Lab A1 0.4 nozzle",
        "process": "0.20mm Standard @BBL A1",
        "filament": "Generic PLA @BBL A1",
    }
    for kind, name in presets.items():
        values = profile(bbl / kind, name)
        if kind == "process":
            values.update(
                sparse_infill_density="20%",
                layer_height="0.2",
                initial_layer_print_height="0.2",
                enable_support="1" if support else "0",
            )
            if support:
                values.update(support_threshold_angle="45", support_on_build_plate_only="0")
        (work / (kind + ".json")).write_text(json.dumps(values), encoding="utf-8")
    cmd = [exe, "--datadir", str(work / "settings"), "--debug", "1"]
    report = run([*cmd, "--info", "part.stl"], work)
    info = dict(re.findall(r"(?m)^(\w+)\s*=\s*(\S+)", report))
    if info.get("manifold") != "yes" or info.get("number_of_parts") != "1":
        raise ValueError(f"Bambu Studio did not find a single manifold part: {report[-600:]}")
    run(
        [
            *cmd,
            "--load-settings",
            "machine.json;process.json",
            "--load-filaments",
            "filament.json",
            "--arrange",
            "1",
            "--orient",
            "0",
            "--slice",
            "0",
            "--outputdir",
            str(work),
            "part.stl",
        ],
        work,
    )
    summary = read(work / "result.json")
    if summary["return_code"] or len(summary["sliced_plates"]) != 1:
        raise ValueError(f"Failed Bambu Studio slice: {summary.get('error_string')}")
    if not math.isclose(float(summary["layer_height"]), 0.2, abs_tol=1e-5):
        raise ValueError("Unexpected Bambu Studio layer height")
    plate = summary["sliced_plates"][0]
    gcode = work / "plate_1.gcode"
    with gcode.open(encoding="utf-8", errors="replace") as f:
        header = f.read(65536)
    if not re.search(r"; sparse_infill_density = 20%", header):
        raise ValueError("Slicer did not apply the requested infill")
    if not re.search(rf"; enable_support = {int(support)}\b", header):
        raise ValueError("Bambu Studio did not apply the requested support setting")
    result = paths(gcode, "bambu", height)
    result.update(
        {
            "profile": presets,
            "manifold": True,
            "components": int(info["number_of_parts"]),
            "dimensions_mm": [float(info["size_" + axis]) for axis in "xyz"],
            "facets": int(info["number_of_facets"]),
            "warnings": plate.get("warning_message", []),
        }
    )
    if match := re.search(r"; BambuStudio (\S+)", header):
        result["version"] = match[1]
    if match := re.search(r"; total filament weight \[g\]\s*:\s*([\d.]+)", header):
        result["filament_g"] = float(match[1])
    if "total_predication" in plate:
        result["time_s"] = plate["total_predication"]
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("metadata", type=Path)
    parser.add_argument("--engine", choices=("bambu", "cura"), required=True)
    parser.add_argument("--support", action="store_true", help="Enable automatic 45 degree support")
    parser.add_argument("--exe", required=True, help="Installed slicer executable")
    parser.add_argument(
        "--resources",
        type=Path,
        required=True,
        help="Matching slicer resources directory",
    )
    parser.add_argument("--report", type=Path, required=True, help="New JSON report path")
    options = parser.parse_args()
    exe = shutil.which(options.exe)
    if not exe:
        parser.error("Executable is not available")
    meta = read(options.metadata)
    raw = options.metadata.with_suffix(".stl").read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    if meta["sha256"]["stl"] != digest or not meta["dfm"]["manifold"] or not meta["dfm"]["watertight"]:
        raise ValueError("Invalid, non-manifold or mismatched STL")
    dims = meta["dfm"]["dimensions_mm"]
    if max(dims) > 256:
        raise ValueError("This acceptance profile uses a 256 mm build volume")
    fn = bambu if options.engine == "bambu" else cura
    with tempfile.TemporaryDirectory(prefix="factory-slice-") as tmp:
        work = Path(tmp)
        (work / "part.stl").write_bytes(raw)
        data = fn(str(Path(exe).absolute()), options.resources.resolve(), work, dims[2], options.support)
    if (
        "dimensions_mm" in data
        and max(abs(a - b) for a, b in zip(dims, data["dimensions_mm"], strict=True)) > 0.05
    ):
        raise ValueError("Slicer and STL report differ by over 0.05 mm")
    check = {
        "id": meta["id"],
        "stl_sha256": digest,
        "engine": options.engine,
        "layer_mm": 0.2,
        "infill": 0.2,
        "support": options.support,
        **data,
    }
    text = json.dumps(check, ensure_ascii=False, indent=2, allow_nan=False)
    with options.report.open("x", encoding="utf-8") as f:
        f.write(text + "\n")
    print(text)


if __name__ == "__main__":
    main()
