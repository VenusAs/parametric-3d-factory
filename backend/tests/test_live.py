"""Explicit opt-in: provider calls can incur charges. No substitute provider or local responses."""

import asyncio
import hashlib
import json
import math
import os
from pathlib import Path

import httpx
import pytest

from app.config import Settings
from app.main import create_app
from app.model_identity import issue
from tests.test_geometry import build


async def reviewed_build(client, **request):
    """The explicitly enabled live test has to pass the same two-step contract."""
    proposal = await build(client, **request)
    if proposal[-1][0] == "failure":
        return proposal
    assert proposal[-1][0] == "plan"
    assert not any(kind in {"spec", "source", "code_delta", "complete"} for kind, _ in proposal)
    draft = proposal[-1][1]["plan"]
    assert draft["request"]["prompt"] == request["prompt"].strip()
    assert draft["request"]["strengthen"] == request.get("strengthen", False)
    assert draft["spec"]["concept"]["shape"] and draft["spec"]["params"]
    assert draft["mesh"]["indices"] and draft["mesh"]["vertices"]
    assert draft["llm_calls"] >= 1
    approval = {"confirmed": True, "plan_id": draft["id"], "version": draft["version"]}
    events = await build(client, **draft["request"], approval=approval)
    if events[-1][0] == "complete":
        part = events[-1][1]["part"]
        assert part["spec"]["concept"]["version"] == draft["version"]
        assert part["spec"]["params"] == draft["spec"]["params"]
        assert sum(call["role"] == "planner" for call in part["model_calls"]) == draft["llm_calls"]
    return proposal + events


def check_invocations(part: dict, settings: Settings) -> None:
    assert part["llm_routing"] == settings.llm_routing
    calls = part["model_calls"]
    assert part["llm_calls"] == len(calls) > 0
    roles = list(dict.fromkeys(call["role"] for call in calls))
    ai = part["kind"] in ("generate", "reinforce")
    assert roles == (["planner", "worker"] if ai else ["worker"])
    assert part["model"] == " → ".join(dict.fromkeys(settings.target(r).model for r in roles))
    planner_done = False
    for call in calls:
        assert call["model"] == settings.target(call["role"]).model
        if call["role"] == "planner":
            assert not call["repair_round"] and not planner_done
        else:
            planner_done = True
            if not ai:
                assert call["repair_round"] > 0
        if call["status"] == "received" and settings.llm_routing != "single":
            assert not issue(
                call["model"],
                call.get("gateway_model"),
                call["reported_model"],
                call.get("gateway_fallback", False),
                opaque_body=call.get("opaque_body", False),
            )
    assert calls[-1]["status"] == "received" and calls[-1]["role"] == "worker"
    assert calls[-1]["repair_round"] == len(part["repairs"])


def save_bundle(out: Path, uid: str, bundle: dict[str, bytes]):
    out.mkdir(parents=True, exist_ok=True, mode=0o700)
    for kind, content in bundle.items():
        with (out / f"{uid}.{kind}").open("xb") as handle:
            handle.write(content)


@pytest.mark.live
@pytest.mark.skipif(
    not os.getenv("FACTORY_LIVE_PROMPT"),
    reason="Set FACTORY_LIVE_PROMPT to use the configured real provider",
)
async def test_real_model_and_manufacturing_pipeline(cad, tmp_path):
    settings = Settings(
        kernel_socket=cad, data_dir=tmp_path / "live", factory_password="", secure_cookies=False
    )
    assert settings.configured
    app = create_app(settings)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://factory") as client,
    ):
        await client.get("/api/bootstrap")
        sequence = await reviewed_build(client, mode="generate", prompt=os.environ["FACTORY_LIVE_PROMPT"])
        if sequence[-1][0] != "complete":
            # Retain the actual sequence of rejections, including earlier
            # rounds. Do not print the entire prompt or generated source.
            reasons = []
            for event, data in sequence:
                if event not in {"repair", "failure"}:
                    continue
                detail = data.get("trace") or data.get("message") or "No diagnostic"
                reasons.append(f"{event} {data.get('round', '')} {detail.splitlines()[-1][:450]}")
            pytest.fail("No completed build.\n" + "\n".join(reasons))
        part = sequence[-1][1]["part"]
        check_invocations(part, settings)
        assert part["llm_calls"] >= 2
        assert [s["status"] for s in part["stages"]] == ["done"] * 4
        assert [s["index"] for s in part["stages"]] == [1, 2, 3, 4]
        assert len(part["repairs"]) <= 3
        assert all("trace" in repair for repair in part["repairs"])
        assert any(event == "source" for event, data in sequence)
        assert part["dfm"]["watertight"] and part["dfm"]["manifold"] and part["dfm"]["step_valid"]
        assert not part["dfm"]["self_intersections"]
        if part["prompt"] == "做一个同心平垫圈，外径 32 mm，内径 14 mm，厚度 4 mm。":
            assert part["dfm"]["step_dimensions_mm"] == pytest.approx((32, 32, 4), abs=0.015)
            volume = math.pi * (16**2 - 7**2) * 4 / 1000
            assert part["dfm"]["step_volume_cm3"] == pytest.approx(volume, abs=0.0001)
        bundle = {}
        for ext in ("py", "stl", "step", "json"):
            response = await client.get(f"/api/parts/{part['id']}/file/{ext}")
            assert response.is_success and len(response.content) > 0
            if ext in {"stl", "step"}:
                assert hashlib.sha256(response.content).hexdigest() == part["sha256"][ext]
            if ext == "json":
                assert json.loads(response.content) == part
            if ext == "py":
                assert response.content.decode() == part["code"]
            bundle[ext] = response.content
        if directory := os.getenv("FACTORY_EVIDENCE_DIR"):
            await asyncio.to_thread(save_bundle, Path(directory), part["id"], bundle)


@pytest.mark.live
@pytest.mark.skipif(os.getenv("FACTORY_QUALITY_LIVE") != "1", reason="Uses the configured provider")
async def test_repair_of_disconnected_boolean_preserves_both_features(cad, tmp_path):
    # Real OCCT union with a 3 mm gap. Neither a detached compound nor a
    # repair that merely removes the boss is an acceptable result.
    script = """import cadquery as cq
PARAMS = {"base_length_mm":32, "base_width_mm":16, "base_height_mm":4, "boss_width_mm":8, "boss_rise_mm":8}
h = PARAMS["base_height_mm"]
w = PARAMS["boss_width_mm"]
base = cq.Workplane("XY").box(PARAMS["base_length_mm"], PARAMS["base_width_mm"], h, centered=(True,True,False))
boss = cq.Workplane("XY", origin=(0,0,h+3)).box(w, w, PARAMS["boss_rise_mm"], centered=(True,True,False))
result = base.union(boss)
"""
    settings = Settings(
        kernel_socket=cad, data_dir=tmp_path / "boolean", factory_password="", secure_cookies=False
    )
    assert settings.configured
    app = create_app(settings)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://factory") as client,
    ):
        await client.get("/api/bootstrap")
        rejected = await build(client, mode="code", code=script)
        assert rejected[-1][0] == "failure" and "one fused solid" in rejected[-1][1]["trace"]
        assert (await client.get("/api/parts")).json() == []
        events = await build(client, mode="code", code=script, auto_repair=True)
        assert events[-1][0] == "complete", events[-1]
        part = events[-1][1]["part"]
        assert 1 <= len(part["repairs"]) <= 3 and part["llm_calls"] > 0
        trace = part["repairs"][0]["trace"]
        assert "Found 2 solids" in trace and part["repairs"][0]["stage"] == 3
        check_invocations(part, settings)
        assert ".union(" in part["code"]
        dfm = part["dfm"]
        assert dfm["solid_count"] == 1 and dfm["step_self_interference"] is False
        assert dfm["step_dimensions_mm"] == pytest.approx([32, 16, 12], abs=0.015)
        assert dfm["step_volume_cm3"] == pytest.approx((32 * 16 * 4 + 8**3) / 1000, abs=0.0001)
        bundle = {}
        for ext in ("py", "stl", "step", "json"):
            received = await client.get(f"/api/parts/{part['id']}/file/{ext}")
            assert received.is_success
            bundle[ext] = received.content
        assert json.loads(bundle["json"]) == part and bundle["py"].decode() == part["code"]
        for ext in ("stl", "step"):
            assert hashlib.sha256(bundle[ext]).hexdigest() == part["sha256"][ext]
        if directory := os.getenv("FACTORY_EVIDENCE_DIR"):
            await asyncio.to_thread(save_bundle, Path(directory), part["id"], bundle)
