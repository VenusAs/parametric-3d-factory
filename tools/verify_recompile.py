#!/usr/bin/env python3
"""Verify exported bundles against a new isolated build via the factory HTTP API."""

import argparse
import hashlib
import json
import math
import re
import sys
import time
from pathlib import Path

import httpx


def require(ok: bool, message: str) -> None:
    if not ok:
        raise ValueError(message)


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def completed_part(response: httpx.Response) -> dict:
    result = None
    event = ""
    for line in response.iter_lines():
        if line.startswith("event:"):
            event = line[6:].strip()
        elif line.startswith("data:") and event in {"failure", "complete"}:
            body = json.loads(line[5:])
            if event == "failure":
                raise ValueError(str(body.get("message") or body.get("detail") or body)[:500])
            result = body["part"]
    require(isinstance(result, dict), "SSE stream closed before completion")
    return result


def compile_source(client: httpx.Client, source: str) -> dict:
    """Retry explicit admission refusals only. Never replay an interrupted build stream."""
    for attempt in range(4):
        with client.stream("POST", "/api/build", json={"mode": "code", "code": source}) as response:
            status = response.status_code
            wait = response.headers.get("Retry-After", "")
            if status not in (429, 503) or attempt == 3 or not re.fullmatch(r"[0-9]{1,2}", wait):
                response.raise_for_status()
                return completed_part(response)
            # The server responds in whole seconds. Allow the window to close fully.
            seconds = max(2**attempt, int(wait)) + 1
        print(f"HTTP {status}: admission deferred, waiting {seconds}s ({attempt + 1}/3)", file=sys.stderr)
        time.sleep(seconds)
    raise AssertionError("Unreachable admission state")


def check(client: httpx.Client, manifest: Path, strict_stl: bool) -> dict:
    old = json.loads(manifest.read_bytes())
    source = manifest.with_suffix(".py").read_text(encoding="utf-8")
    require(old["code"] == source, "The .py file differs from the exported program")
    for kind in ("stl", "step"):
        raw = manifest.with_suffix("." + kind).read_bytes()
        require(digest(raw) == old["sha256"][kind], f"Local {kind} digest mismatch")

    history = client.get("/api/parts").raise_for_status().json()
    part = compile_source(client, source)
    uid = part["id"]
    require(bool(re.fullmatch("[0-9a-f]{32}", uid)), "Invalid revision ID")
    require(uid != old["id"] and all(item["id"] != uid for item in history), "Expected a new revision")
    path = "/api/parts/" + uid
    try:
        require(part["llm_calls"] == 0 and part["kind"] == "code", "Unexpected generation")
        states = [stage["status"] for stage in part["stages"]]
        require(states == ["skipped", "skipped", "done", "done"], f"Unexpected stages {states}")
        require(part["spec"]["params"] == old["spec"]["params"], "PARAMS changed")
        dfm = part["dfm"]
        for key in ("watertight", "manifold", "step_valid", "consistent_winding"):
            require(dfm[key] is True, f"Failed {key}")
        require(dfm["solid_count"] == 1 and dfm["self_intersections"] is False, "Invalid topology")
        require(dfm["step_self_interference"] is False, "Failed STEP self-interference check")
        for key in ("dimensions_mm", "step_dimensions_mm", "volume_cm3", "step_volume_cm3"):
            actual, expected = dfm[key], old["dfm"][key]
            if key.endswith("volume_cm3"):
                actual, expected = [actual], [expected]
            matches = all(
                math.isclose(a, b, rel_tol=0, abs_tol=1e-4) for a, b in zip(actual, expected, strict=True)
            )
            require(matches, f"{key} changed from {expected} to {actual}")
        for kind in ("stl", "step"):
            data = client.get(f"{path}/file/{kind}").raise_for_status().content
            require(digest(data) == part["sha256"][kind], f"Downloaded {kind} digest mismatch")
            if kind == "stl":
                require(len(data) == 84 + 50 * dfm["triangles"], "STL size mismatch")
                require(int.from_bytes(data[80:84], "little") == dfm["triangles"], "STL count mismatch")
            else:
                require(data.startswith(b"ISO-10303-21;"), "Missing STEP header")
        identical = old["sha256"]["stl"] == part["sha256"]["stl"]
        require(identical or not strict_stl, "STL byte sequence changed")
        record = {k: part[k] for k in ("id", "llm_calls", "elapsed_ms", "sha256", "kind")}
        record.update(
            original_id=old["id"],
            original_sha256=old["sha256"],
            step_self_interference=dfm["step_self_interference"],
            source_sha256=digest(source.encode()),
            same_stl=identical,
            dimensions_mm=dfm["dimensions_mm"],
            step_dimensions_mm=dfm["step_dimensions_mm"],
            volume_cm3=dfm["volume_cm3"],
            step_volume_cm3=dfm["step_volume_cm3"],
        )
    finally:
        client.delete(path).raise_for_status()
    require(client.get("/api/parts").raise_for_status().json() == history, "Session history changed")
    return record


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "manifests", type=Path, nargs="+", help="Bundle JSON with adjacent .py, .stl, .step"
    )
    parser.add_argument("--origin", default="http://127.0.0.1:3210")
    parser.add_argument("--password-stdin", action="store_true")
    parser.add_argument("--strict-stl", action="store_true", help="Require byte-identical STL")
    parser.add_argument("--out", type=Path, help="Write a new JSON report")
    args = parser.parse_args()
    if args.out and args.out.exists():
        parser.error("The output path already exists")
    if len({p.stem for p in args.manifests}) != len(args.manifests):
        parser.error("Use distinct file stems")
    records = {}
    with httpx.Client(base_url=args.origin, timeout=300, trust_env=False) as client:
        if args.password_stdin:
            client.post("/api/login", json={"password": sys.stdin.readline().rstrip()}).raise_for_status()
        client.get("/api/bootstrap").raise_for_status()
        for manifest in args.manifests:
            try:
                records[manifest.stem] = check(client, manifest, args.strict_stl)
            except (OSError, KeyError, TypeError, ValueError, httpx.HTTPError) as exc:
                raise SystemExit(f"{manifest}: {exc}") from exc
    data = json.dumps(records, indent=2, ensure_ascii=False)
    if args.out:
        with args.out.open("x", encoding="utf-8") as f:
            f.write(data + "\n")
    print(data)


if __name__ == "__main__":
    main()
