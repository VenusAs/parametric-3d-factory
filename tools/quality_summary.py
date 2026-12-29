"""Summarize an actual quality gate run. Never count disabled suites as passed."""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import math
import xml.etree.ElementTree as ET
from itertools import pairwise
from pathlib import Path


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def junit(path: Path) -> dict:
    cases = ET.parse(path).findall(".//testcase")
    skipped = [test.get("name") for test in cases if test.find("skipped") is not None]
    for test in cases:
        require(
            test.find("failure") is None and test.find("error") is None,
            test.get("name"),
        )
    require(len(cases) > len(skipped), f"No successful test cases in {path.name}")
    return {"passed": len(cases) - len(skipped), "skipped": skipped}


def completed(suites: list[dict]):
    for suite in suites:
        yield from completed(suite.get("suites", []))
        for spec in suite.get("specs", []):
            for test in spec["tests"]:
                if test.get("status") == "skipped":
                    continue
                last = test["results"][-1]
                require(last["status"] == "passed", spec["title"])
                yield last


def verified_scroll(report: dict) -> dict:
    """Check mounted coverage and recalculate timing from the browser's frame clock."""
    stamps = report["times"]
    require(len(stamps) == 121 and report["frames"] == 120, "Partial frame trace")
    intervals = sorted(after - before for before, after in pairwise(stamps))
    require(all(math.isfinite(n) and n > 0 for n in intervals), "Invalid scroll timestamps")
    fps = 1000 * len(intervals) / (stamps[-1] - stamps[0])
    p95 = intervals[math.ceil(len(intervals) * 0.95) - 1]
    require(abs(fps - report["meanFps"]) <= 0.0051, "Incorrect measured scrolling rate")
    require(abs(p95 - report["p95"]) <= 0.0051, "Incorrect scrolling P95")
    require(
        report["emptyFrames"] == report["gapFrames"] == report["discontinuousFrames"] == 0
        and 0 <= report["maxUncoveredPx"] <= 2
        and 1 <= report["toFirst"] <= 20
        and 1 <= report["toLast"] <= 20,
        "Facet table lost visible rows",
    )
    require(
        0 < report["capacity"] <= report["peakMounted"] <= report["capacity"] + 15
        and report["peakMounted"] < report["total"]
        and len(report["stl_sha256"]) == 64
        and report["llm_calls"] == 0,
        "Invalid facet virtualization or unexpected model call",
    )
    return {key: value for key, value in report.items() if key != "times"}


def read_browser(root: Path, summary: dict) -> None:
    report = json.loads((root / "browser.json").read_bytes())
    stats = report["stats"]
    require(
        stats["unexpected"] == stats["flaky"] == 0 and not report.get("errors"),
        "Browser failure",
    )
    results = list(completed(report["suites"]))
    require(len(results) == stats["expected"] > 0, "Browser result count mismatch")
    summary["browser"] = {"passed": len(results), "skipped": stats["skipped"]}
    keep = {
        "overload.png",
        "stronger.png",
        "reinforced.png",
        "slider.json",
        "face-scroll.json",
        "stalls.json",
        "orbit.json",
        "accessibility.json",
    }
    for result in results:
        for item in result.get("attachments", []):
            name = item["name"]
            if name not in keep or "body" not in item:
                continue
            content = base64.b64decode(item["body"], validate=True)
            (root / name).write_bytes(content)
            if name == "slider.json":
                summary["slider"] = json.loads(content)["result"]
            elif name == "face-scroll.json":
                summary["face_scroll"] = verified_scroll(json.loads(content))
            elif name == "stalls.json":
                stalls = json.loads(content)
                require(
                    len(stalls["stalls"]) == 3
                    and min(stalls["stalls"]) > 300
                    and stalls["submissions"] == 2
                    and stalls["finalDiameter"] == 60,
                    "Interrupted drag did not yield one revision per gesture",
                )
                summary["stalled_input"] = stalls
            elif name == "orbit.json":
                summary["orbit"] = {k: v for k, v in json.loads(content).items() if k != "times"}
            elif name == "accessibility.json":
                views = json.loads(content)
                require(
                    views and not any(v["issues"] for v in views),
                    "Accessibility findings",
                )
                summary["axe_scans"] = [v["view"] for v in views]
    require("axe_scans" in summary, "Missing accessibility scan")


def verified_load(result: dict) -> dict:
    """Require the saved pass/fail transition and recompute the reported decrease."""
    before = result["before"]["peak_mpa"]
    after = result["after"]["peak_mpa"]
    require(
        0 < after <= result["allowable_mpa"] < before,
        "Load comparison does not cross the limit",
    )
    require(
        math.isclose((before - after) * 100 / before, result["reduction_pct"], abs_tol=0.001),
        "Invalid stress decrease",
    )
    for key in ("before", "after"):
        state = result[key]
        require(state["elements"] > 0 and state["nodes"] > 0, "No solved mesh")
    return result


def check_exports(root: Path, recompiled: dict) -> list[dict]:
    parts = []
    for manifest in sorted((root / "parts").glob("*.json")):
        data = json.loads(manifest.read_bytes())
        uid = manifest.stem
        require(uid == data["id"] == recompiled[uid]["original_id"], "Wrong revision")
        require(
            data["sha256"] == recompiled[uid]["original_sha256"],
            "Recompiled a different artifact",
        )
        require(
            hashlib.sha256(manifest.with_suffix(".py").read_bytes()).hexdigest()
            == recompiled[uid]["source_sha256"],
            "Recompiled a different program",
        )
        require(
            manifest.with_suffix(".py").read_text(encoding="utf-8") == data["code"],
            "Source mismatch",
        )
        for ext in ("stl", "step"):
            actual = hashlib.sha256(manifest.with_suffix("." + ext).read_bytes()).hexdigest()
            require(actual == data["sha256"][ext], f"Digest mismatch for {uid}.{ext}")
        dfm = data["dfm"]
        require(
            all(dfm[k] for k in ("watertight", "consistent_winding", "manifold", "step_valid")),
            uid,
        )
        require(dfm["solid_count"] == 1 and dfm["self_intersections"] is False, uid)
        if dfm.get("load_check"):
            verified_load(dfm["load_check"])
        parts.append(
            {
                "id": uid,
                "kind": data["kind"],
                "parent_id": data["parent_id"],
                "model": data["model"],
                "calls": data["llm_calls"],
                "repairs": len(data["repairs"]),
                "dimensions_mm": dfm["step_dimensions_mm"],
                "triangles": dfm["triangles"],
                "min_wall_mm": dfm["wall"]["min_mm"],
                "load_check": dfm.get("load_check"),
            }
        )
    return parts


def verified_hook_sweep(root: Path, exports: list[dict]) -> dict:
    """Require physical evidence of five independent edits to the same generated hook."""
    dimensions = {
        "width_mm",
        "height_mm",
        "opening_mm",
        "lip_rise_mm",
        "wall_thickness_mm",
    }
    manifests = {p["id"]: json.loads((root / "parts" / (p["id"] + ".json")).read_bytes()) for p in exports}
    by_parent: dict[str, dict] = {}
    for child in manifests.values():
        parent = manifests.get(child["parent_id"])
        if child["kind"] != "tune" or not parent or parent["kind"] != "generate":
            continue
        base = parent["spec"]["params"]
        if set(base) != dimensions or parent["dfm"].get("inspection", {}).get("hook_sections") != 3:
            continue
        target = child["spec"]["params"]
        require(
            set(target) == dimensions and parent["llm_calls"] > 0,
            "Missing generated controls",
        )
        changed = [key for key in dimensions if base[key] != target[key]]
        require(
            len(changed) == 1 and not child["llm_calls"] and not child["repairs"],
            "Invalid edit",
        )
        require(child["sha256"]["stl"] != parent["sha256"]["stl"], "Inert hook control")
        name = changed[0]
        dfm = child["dfm"]
        w, h = target["width_mm"], target["height_mm"]
        g, t, u = (
            target["opening_mm"],
            target["wall_thickness_mm"],
            target["lip_rise_mm"],
        )
        section = dfm["inspection"]
        measured = [
            *dfm["step_dimensions_mm"],
            section["hook_opening_mm"],
            section["shelf_thickness_mm"],
            section["lip_rise_mm"],
        ]
        expected = [w, g + 2 * t, h, g, t, u]
        require(
            section["hook_sections"] == 3
            and all(abs(x - y) <= 0.02 for x, y in zip(measured, expected, strict=True)),
            "Incorrect measured hook section",
        )
        volume = dfm["step_volume_cm3"] * 1000
        require(abs(volume - w * t * (h + g + t + u)) <= 0.01, "Incorrect hook volume")
        by_parent.setdefault(parent["id"], {})[name] = {
            "id": child["id"],
            "from_mm": base[name],
            "to_mm": target[name],
            "volume_mm3": round(volume, 4),
            "llm_calls": child["llm_calls"],
        }
    for uid, changes in by_parent.items():
        if set(changes) == dimensions:
            return {"parent_id": uid, "controls": changes}
    raise ValueError("Missing independently tuned hook controls")


def verify_occt(root: Path, records: dict) -> int:
    folder = root / "occt"
    require(
        records and {p.stem for p in folder.glob("*.json")} == records.keys(),
        "Missing STEP reports",
    )
    for name, record in records.items():
        cad = json.loads((folder / (name + ".json")).read_bytes())
        require(cad["id"] == record["original_id"], f"Wrong OCCT revision for {name}")
        require(
            cad["step_sha256"] == record["original_sha256"]["step"],
            f"Wrong STEP for {name}",
        )
        require(
            cad["occt_strict"] and cad["valid"] and cad["solid_count"] == 1,
            f"Invalid STEP for {name}",
        )
        require(
            math.isclose(
                cad["volume_mm3"] / 1000,
                record["step_volume_cm3"],
                abs_tol=1e-4,
                rel_tol=0,
            ),
            f"STEP volume mismatch for {name}",
        )
        require(
            all(
                math.isclose(a, b, abs_tol=1e-4, rel_tol=0)
                for a, b in zip(cad["dimensions_mm"], record["step_dimensions_mm"], strict=True)
            ),
            f"STEP bounds mismatch for {name}",
        )
    return len(records)


def summarize(
    root: Path,
    live: bool,
    profile: bool,
    sliced: bool,
    strict: bool,
    occt: bool = False,
    no_skips: bool = False,
) -> dict:
    summary = {
        "kernel": junit(root / "kernel.xml"),
        "beam": verified_load(json.loads((root / "beam.json").read_bytes())["result"]),
    }
    read_browser(root, summary)
    if no_skips:
        require(
            not summary["browser"]["skipped"] and not summary["kernel"]["skipped"],
            "Skipped tests",
        )
        require("orbit" in summary, "No orbit measurements")
        require("stalled_input" in summary, "No stalled browser measurements")
    if profile:
        require("slider" in summary, "No slider measurements")
        require("face_scroll" in summary, "No virtual table measurements")
    if strict:
        table = summary["face_scroll"]
        require(
            table["meanFps"] >= 59 and table["p95"] <= 18,
            "Facet scrolling below target",
        )
        slider = summary["slider"]
        require(slider["rafFps"] >= 59 and slider["ms95"] <= 18, "Slider below target")
        require(
            slider["applicationUpdates"] >= (slider["frames"] + 1) * 0.95 and slider["submits"] == 1,
            "Missing slider updates or redundant submissions",
        )
    summary["strict_60hz"] = strict
    path = root / "recompile.json"
    records = json.loads(path.read_bytes()) if path.is_file() else {}
    for name, record in records.items():
        require(record["llm_calls"] == 0 and record["same_stl"] is True, name)
        require(
            record["step_self_interference"] is False,
            f"Unverified STEP topology for {name}",
        )
        require(record["original_sha256"]["stl"] == record["sha256"]["stl"], name)
    summary["recompiled"] = len(records)
    if occt:
        summary["independent_step_checks"] = verify_occt(root, records)
    if live:
        summary["inference"] = junit(root / "inference.xml")
        require(not summary["inference"]["skipped"], "Skipped live inference")
        parts = check_exports(root, records)
        summary["hook_controls"] = verified_hook_sweep(root, parts)
        require(
            any(p["kind"] == "generate" and p["calls"] > 0 for p in parts),
            "Missing inference",
        )
        require(
            any(p["kind"] == "code" and p["repairs"] > 0 for p in parts),
            "Missing repair",
        )
        require(
            any(p["kind"] == "reinforce" and p["load_check"] for p in parts),
            "Missing paired analysis",
        )
        for p in parts:
            if p["kind"] == "reinforce" and p["load_check"]:
                require(p["parent_id"] in records, "Missing parent of reinforced part")
        for evidence in ("overload.png", "stronger.png", "reinforced.png"):
            require((root / evidence).is_file(), f"Missing browser evidence {evidence}")
        summary["exports"] = parts
    if sliced:
        require(records, "No actual files to slice")
        for name, record in records.items():
            sliced_part = json.loads((root / "slices" / f"{name}.json").read_bytes())
            require(
                sliced_part["id"] == record["original_id"],
                f"Wrong slice result for {name}",
            )
            require(
                sliced_part["sha256"] == record["original_sha256"],
                f"Wrong slice files for {name}",
            )
            for kind in ("stl", "step"):
                check = sliced_part["checks"][kind]
                require(
                    check["manifold"]
                    and check["components"] == 1
                    and check["extrusion_moves"] > 0
                    and check["layers"] == check["extruding_layers"] > 0,
                    name,
                )
        summary["prusa_sliced_files"] = len(records) * 2
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    for opt in ("live", "profile", "slice", "strict-60hz", "occt", "no-skips"):
        parser.add_argument("--" + opt, action="store_true")
    args = parser.parse_args()
    summary = summarize(
        args.directory,
        args.live,
        args.profile,
        args.slice,
        args.strict_60hz,
        args.occt,
        args.no_skips,
    )
    output = args.directory / "summary.json"
    output.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print("Verified results", output)


if __name__ == "__main__":
    main()
