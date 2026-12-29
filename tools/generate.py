#!/usr/bin/env python3
"""Submit a real prompt from the CLI. Works over HTTP or the private API socket."""

import argparse
import hashlib
import json
import re
import sys
import time
from pathlib import Path

import httpx

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("prompt")
parser.add_argument("--origin", default="http://127.0.0.1:3210")
parser.add_argument("--socket", help="Unix socket of a local API")
parser.add_argument("--out", help="Optional local directory to download the verified files")
parser.add_argument("--password-stdin", action="store_true")
parser.add_argument(
    "--strengthen",
    action="store_true",
    help="Request a reinforced design and verify the sampled wall thickness",
)
args = parser.parse_args()
transport = httpx.HTTPTransport(uds=args.socket) if args.socket else None
with httpx.Client(base_url=args.origin, transport=transport, timeout=3600) as client:
    if args.password_stdin:
        client.post("/api/login", json={"password": sys.stdin.readline().rstrip()}).raise_for_status()
    client.get("/api/bootstrap").raise_for_status()
    start = time.perf_counter()
    completed = None
    payload = {"mode": "generate", "prompt": args.prompt, "strengthen": args.strengthen}
    with client.stream("POST", "/api/plan", json=payload) as response:
        response.raise_for_status()
        plan = None
        event = ""
        for line in response.iter_lines():
            if line.startswith("event:"):
                event = line.split(":", 1)[1].strip()
            elif line.startswith("data:"):
                body = json.loads(line.split(":", 1)[1])
                if event == "failure":
                    sys.exit(body.get("message", "Planning failed"))
                if event == "plan":
                    plan = body["plan"]
                    break
                if event in ("progress", "step", "retry"):
                    print(json.dumps(body, ensure_ascii=False), flush=True)
    if not plan or plan["request"] != {**payload, "prompt": args.prompt.strip()}:
        sys.exit("No matching design was returned. Generation was not started.")
    spec = plan["spec"]
    concept = spec["concept"]
    print("请核对草图方案", spec["title"], flush=True)
    print(concept["shape"])
    print("外廓 XYZ (mm)", " × ".join(str(x) for x in plan["mesh"]["dimensions_mm"]))
    for name, value in {**spec["params"], "tolerance_mm": spec["tolerance_mm"]}.items():
        print(name, value, concept["sources"].get(name, "estimate"))
    for note in concept["uncertainties"] + spec["constraints"]:
        print("•", note)
    print("确认后将调用编程模型并可能产生费用。请输入 确认 或 yes 继续，其他输入取消。", flush=True)
    if sys.stdin.readline().strip().casefold() not in {"确认", "yes"}:
        client.delete("/api/plans/" + plan["id"]).raise_for_status()
        sys.exit("已取消，没有创建打印件。")
    payload["approval"] = {"plan_id": plan["id"], "version": plan["version"], "confirmed": True}
    with client.stream("POST", "/api/build", json=payload) as response:
        response.raise_for_status()
        event = ""
        for line in response.iter_lines():
            if line.startswith("event:"):
                event = line.split(":", 1)[1].strip()
            elif line.startswith("data:"):
                body = json.loads(line.split(":", 1)[1])
                if event == "complete":
                    completed = body["part"]
                elif event == "failure":
                    sys.exit(body.get("message", "Build failed") + "\n" + body.get("trace", ""))
                elif event not in {"tokens", "code_delta"}:
                    print(
                        f"{time.perf_counter() - start:6.2f}s {event}",
                        json.dumps(body, ensure_ascii=False),
                        flush=True,
                    )
    if completed is None or event != "complete":
        sys.exit("No verified model was published.")
    if (
        completed["spec"]["concept"]["version"] != plan["version"]
        or completed["spec"]["params"] != spec["params"]
    ):
        sys.exit("Returned model differs from the approved design.")
    part_id = completed["id"]
    if not re.fullmatch(r"[a-f0-9]{32}", part_id):
        sys.exit("Invalid revision identifier.")
    dfm = completed["dfm"]
    if not all(
        dfm.get(k) is True for k in ("step_valid", "manifold", "watertight", "consistent_winding")
    ) or (dfm.get("self_intersections") is not False or dfm.get("solid_count") != 1):
        sys.exit("Geometry did not pass the required checks.")
    if args.strengthen and (
        not dfm["strength"]["reinforcement_requested"]
        or dfm["wall"]["thin"]
        or not dfm["wall"]["sample_count"]
    ):
        sys.exit("Missing wall check on the reinforced part.")
    print("Verified", part_id, dfm["dimensions_mm"], "mm", flush=True)
    if args.out:
        bundle = {}
        for ext in ("json", "py", "stl", "step"):
            r = client.get(f"/api/parts/{part_id}/file/{ext}")
            r.raise_for_status()
            if ext in {"stl", "step"} and hashlib.sha256(r.content).hexdigest() != completed["sha256"][ext]:
                sys.exit(f"{ext} digest mismatch")
            if ext == "py" and r.content.decode("utf-8") != completed["code"]:
                sys.exit("Downloaded script differs from the published program")
            if ext == "json" and r.json() != completed:
                sys.exit("Downloaded manifest does not match the completed build")
            bundle[ext] = r.content
        out = Path(args.out)
        out.mkdir(mode=0o700, parents=True, exist_ok=True)
        for ext, data in bundle.items():
            with (out / f"{part_id}.{ext}").open("xb") as fp:
                fp.write(data)
        print("Downloaded and checked", out / f"{part_id}.json")
