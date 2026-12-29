"""Closed-loop checks use real CAD processes. External inference is always opt-in."""

import asyncio
import hashlib
import json
import os
from pathlib import Path

import httpx
import pytest

from app.backoff import retry_delay
from app.config import Settings
from app.main import create_app
from app.strength import assess, reinforcement_issue, request_risk
from tests.test_geometry import build, complete
from tests.test_live import check_invocations, reviewed_build

EXTREME = "做一个薄如蝉翼但能挂重物"


@pytest.mark.parametrize(
    "text",
    [
        EXTREME,
        "超薄的承重支架",
        "挂 5 千克，壁厚 0.4 mm",
        "paper-thin hook to hold a heavy load",
        "0.05 cm 厚的吊钩",
        "挂重物，厚度为０.７毫米",
        "厚度小于 0.8 mm 的承重板",
        "壁厚 < 1.2 mm，承受 20 牛顿",
        "thin-wall hook, wall thickness under 1.2 mm",
        "薄得像蝉翼，承受 10 N",
    ],
)
def test_conflict_before_inference(text):
    assert request_risk(text) == (True, True)


@pytest.mark.parametrize(
    "text",
    [
        "薄壁装饰品，不承重",
        "普通相框",
        "纸片般的书签",
        "挂钩，孔径 0.6 mm",
        "不承重的超薄挂钩",
        "paper-thin non-load-bearing hook",
        "壁厚 1.2 mm，挂 500 g",
    ],
)
def test_no_conflict_for_unrelated_constraints(text):
    assert not all(request_risk(text))


def test_only_explicit_load_can_become_a_boundary_condition():
    from app.strength import declared_load

    for text in (EXTREME, "自重 0.4 kg 的挂钩", "承重 1kg 到 5kg", "挂钩，挂 0.1kg 或 5kg", "普通杯子"):
        assert declared_load(text) is None
    assert declared_load("设计挂 ５ 千克的超薄夹子") == 5
    assert declared_load("目标承重至少 1 kg") == 1
    assert declared_load("用于悬挂 750g 的重物") == 0.75
    assert declared_load("自重 150g，需挂重物 2kg") == 2
    for text in ("挂 500 g * 2 的吊钩", "挂 500 g x2", "承重 0.5 至 1 kg", "hold 2kg each", "承受 20 牛顿"):
        assert declared_load(text) is None


def test_literal_finishing_repair_only_edits_the_size():
    from app.llm import IncompleteProgram, literal_blend

    code = "result = original.edges().fillet( 50.0 )"
    error = 'File "cq.py", line 1244, in fillet\nStdFail_NotDone: BRep_API: command not done'
    params = {"height_mm": 6, "length_mm": 32, "width_mm": 12}
    edit = literal_blend(code, error, params, 1)
    assert edit is not None and edit.limit == 0.75
    assert edit.apply('{"size_mm": 0.4}') == code.replace("50.0", "0.4")
    assert literal_blend(code, error, params, 2).limit == 0.375
    for raw in (
        "{}",
        "[]",
        "nan",
        '{"size_mm": true}',
        '{"size_mm": 1}',
        '{"size_mm": -1}',
        '{"size_mm": 0}',
        '{"size_mm": 0.4, "code": "remove()"}',
    ):
        with pytest.raises(IncompleteProgram):
            edit.apply(raw)
    assert literal_blend(code + ".fillet(1)", error, params, 1) is None
    assert literal_blend(code.replace("50.0", "radius"), error, params, 1) is None
    assert literal_blend(code, "empty selection", params, 1) is None
    assert literal_blend(code, error, {}, 1) is None


def test_retry_budget_and_http_date():
    delays = [retry_delay(None, n) for n in range(4)]
    assert all(1.2 * 2**n <= d <= 1.2 * 2**n + 0.6 for n, d in enumerate(delays))
    assert retry_delay("12", 1) == 12
    assert retry_delay("Wed, 21 Oct 2099 07:28:00 GMT", 0) > 300
    for header in ["NaN", "inf", "-1", "bad"]:
        assert 1.2 <= retry_delay(header, 0) <= 1.81


async def test_real_thin_solid_and_corrupted_files_are_blocked(client, configuration):
    await client.get("/api/bootstrap")
    part = await complete(
        client,
        mode="code",
        prompt=EXTREME,
        code=(
            'PARAMS={"wall_thickness_mm":0.4}\n'
            'result=cq.Workplane("XY").box(40,10,PARAMS["wall_thickness_mm"])'
        ),
    )
    dfm = part["dfm"]
    assert dfm["needs_attention"]
    wall = dfm["wall"]
    screening = dfm["strength"]
    assert part["prompt"] == EXTREME
    assert screening["level"] == "high" and screening["load_kg"] is None
    assert wall["thin_faces"] and wall["min_mm"] == pytest.approx(0.4)
    assert reinforcement_issue(wall, None)
    child = await complete(client, mode="tune", parent_id=part["id"], params={"wall_thickness_mm": 3.2})
    improved = child["dfm"]["wall"]
    assert improved["min_mm"] == 3.2 and not reinforcement_issue(improved, None)
    assert assess(EXTREME, child["spec"], improved, True)["level"] == "review"
    assert reinforcement_issue(improved, {"issues": {"min_wall_mm": 3.2}})
    for ext in ("stl", "step"):
        path = configuration.data_dir / "parts" / part["id"] / f"part.{ext}"
        data = bytearray(path.read_bytes())
        data[-1] ^= 1  # identical length, different content
        path.write_bytes(data)
        response = await client.get(f"/api/parts/{part['id']}/file/{ext}")
        assert response.status_code == 409 and "重新编译" in response.json()["detail"]
        assert (await client.get(f"/api/parts/{child['id']}/file/{ext}")).is_success
    assert (await client.post(f"/api/parts/{part['id']}/stress", json={})).status_code == 409


async def test_real_network_refusal_is_retried_and_cancellation_releases_slot(configuration):
    # Bound, non-listening local socket yields a real connection refusal.
    import socket

    from app.pipeline import Build, Pipeline
    from app.store import Store

    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        cfg = configuration.model_copy(update={"llm_base_url": f"http://127.0.0.1:{sock.getsockname()[1]}"})
        cfg = Settings(
            _env_file=None, **{**cfg.model_dump(), "llm_api_key": "local-only", "llm_max_retries": 1}
        )
        async with httpx.AsyncClient(trust_env=False) as http:
            slots = asyncio.Semaphore(1)

            def job():
                return Pipeline(
                    cfg, Store(cfg), http, "qa", Build(prompt=EXTREME), slots, asyncio.Semaphore(1)
                )

            run = job()
            await run.produce()
            assert run.invocations == 2 and len(run.retries) == 1
            assert run.stages[1]["status"] == "error" and not slots.locked()
            cancelled = job()
            task = asyncio.create_task(cancelled.produce())
            async with asyncio.timeout(3):
                while not cancelled.retries:
                    await cancelled.queue.get()
            assert not slots.locked()
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
            assert cancelled.invocations == 1 and not slots.locked()


async def save_live_part(http, part, directory):
    for ext in ("stl", "step", "py", "json"):
        raw = await http.get(f"/api/parts/{part['id']}/file/{ext}")
        raw.raise_for_status()
        if ext in ("stl", "step"):
            assert hashlib.sha256(raw.content).hexdigest() == part["sha256"][ext]
        elif ext == "json":
            assert json.loads(raw.content) == part
        elif ext == "py":
            assert raw.text == part["code"]
        (directory / f"{part['id']}.{ext}").write_bytes(raw.content)


async def exercise_hook_controls(http, part, directory):
    """Change each input independently on the real model-authored version."""
    base = part["spec"]["params"]
    changes = {
        "width_mm": base["width_mm"] + 1.25,
        "height_mm": base["height_mm"] + 2,
        "opening_mm": base["opening_mm"] + 1.5,
        "lip_rise_mm": base["lip_rise_mm"] * 0.75,
        "wall_thickness_mm": 0.8,
    }
    assert set(base) == set(changes)
    for key, value in changes.items():
        child = await complete(http, mode="tune", parent_id=part["id"], params={key: value})
        assert child["parent_id"] == part["id"] and child["llm_calls"] == 0
        assert child["repairs"] == [] and child["sha256"]["stl"] != part["sha256"]["stl"]
        target = {**base, key: value}
        assert child["spec"]["params"] == target
        dfm = child["dfm"]
        w, h = target["width_mm"], target["height_mm"]
        g, u, t = target["opening_mm"], target["lip_rise_mm"], target["wall_thickness_mm"]
        assert dfm["step_dimensions_mm"] == pytest.approx([w, g + 2 * t, h], abs=0.015)
        assert dfm["step_volume_cm3"] * 1000 == pytest.approx(w * t * (h + g + t + u), abs=0.01)
        assert dfm["inspection"]["hook_sections"] == 3
        assert dfm["inspection"]["hook_opening_mm"] == pytest.approx(g, abs=0.02)
        assert dfm["inspection"]["lip_rise_mm"] == pytest.approx(u, abs=0.02)
        assert dfm["inspection"]["shelf_thickness_mm"] == pytest.approx(t, abs=0.02)
        if key == "wall_thickness_mm":
            assert dfm["wall"]["thin"] and dfm["strength"]["level"] == "high"
        await save_live_part(http, child, directory)


@pytest.mark.live
@pytest.mark.skipif(os.getenv("FACTORY_QUALITY_LIVE") != "1", reason="Uses the actual configured provider")
@pytest.mark.parametrize(
    "scenario",
    [
        {"mode": "generate", "prompt": EXTREME, "strengthen": True},
        {
            "mode": "code",
            "auto_repair": True,
            "code": (
                'import cadquery as cq\nPARAMS={"length_mm":32,"width_mm":12,"height_mm":6}\n'
                'result=cq.Workplane("XY").box(PARAMS["length_mm"],PARAMS["width_mm"],'
                'PARAMS["height_mm"]).edges().fillet(50)'
            ),
        },
    ],
    ids=["strengthen", "repair"],
)
async def test_reinforce_and_repair_live(cad, tmp_path, scenario):
    settings = Settings(
        kernel_socket=cad, data_dir=tmp_path / "live", factory_password="", secure_cookies=False
    )
    assert settings.configured
    app = create_app(settings)
    out = Path(os.getenv("FACTORY_EVIDENCE_DIR") or tmp_path)
    await asyncio.to_thread(out.mkdir, exist_ok=True, parents=True)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://factory") as http,
    ):
        await http.get("/api/bootstrap")
        submit = reviewed_build if scenario["mode"] == "generate" else build
        events = await submit(http, **scenario)
        if os.getenv("FACTORY_EVIDENCE_DIR"):
            trace_dir = out / "events"
            await asyncio.to_thread(trace_dir.mkdir, exist_ok=True, parents=True)
            (trace_dir / (scenario["mode"] + ".json")).write_text(
                json.dumps(
                    [
                        (kind, body)
                        for kind, body in events
                        if kind in {"step", "spec", "source", "failure", "repair"}
                    ],
                    ensure_ascii=False,
                    indent=2,
                ),
                encoding="utf-8",
            )
        print(
            scenario["mode"],
            [
                (e, d.get("detail") or d.get("message") or d.get("trace", "")[-300:])
                for e, d in events
                if e in {"step", "failure", "repair"}
            ],
            flush=True,
        )
        assert events[-1][0] == "complete", events[-1]
        part = events[-1][1]["part"]
        check_invocations(part, settings)
        assert (
            part["dfm"]["manifold"] and part["dfm"]["step_valid"] and not part["dfm"]["self_intersections"]
        )
        if scenario["mode"] == "generate":
            risk = part["dfm"]["strength"]
            assert risk["thin_load_conflict"] and risk["level"] == "review"
            assert risk["load_kg"] is None and risk["measured_min_mm"] >= risk["screen_mm"]
            inspection = part["dfm"]["inspection"]
            assert inspection["hook_sections"] == 3
            assert inspection["hook_opening_mm"] == pytest.approx(
                part["spec"]["params"]["opening_mm"], abs=0.08
            )
            assert inspection["lip_rise_mm"] > 0
        else:
            assert part["repairs"] and part["repairs"][0]["stage"] == 3
            assert part["spec"]["params"] == {"length_mm": 32, "width_mm": 12, "height_mm": 6}
            assert ".fillet(" in part["code"]
            assert part["dfm"]["step_dimensions_mm"] == pytest.approx([32, 12, 6], abs=0.015)
            assert 0 < part["dfm"]["step_volume_cm3"] < 32 * 12 * 6 / 1000
        await save_live_part(http, part, out)
        if scenario["mode"] == "generate":
            await exercise_hook_controls(http, part, out)
        if scenario["mode"] == "code":
            import cadquery as cq

            solid = cq.importers.importStep(str(out / f"{part['id']}.step")).val()
            assert sum(face.geomType() == "CYLINDER" for face in solid.Faces()) == 12


async def test_parallel_admission_disconnect_and_reuse(configuration, coupon):
    app = create_app(configuration)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://factory") as http,
    ):
        await http.get("/api/bootstrap")
        # Keep the two real CAD permits occupied, so exactly 12 requests can be
        # observed concurrently without racing a short geometry compilation.
        async with app.state.cad, app.state.cad:
            payload = {"mode": "code", "code": coupon}
            requests = [asyncio.create_task(http.post("/api/build", json=payload)) for _ in range(12)]
            try:
                for _ in range(1000):
                    if app.state.active == 12:
                        break
                    await asyncio.sleep(0.01)
                assert app.state.active == 12
                overflow = await http.post("/api/build", json=payload)
                assert overflow.status_code == 503 and overflow.headers["retry-after"] == "5"
            finally:
                for task in requests:
                    task.cancel()
                done = await asyncio.gather(*requests, return_exceptions=True)
                assert all(isinstance(outcome, asyncio.CancelledError) for outcome in done)
            assert app.state.active == 0
        assert not app.state.cad.locked()
        assert (await http.get("/api/parts")).json() == []
        part = await complete(http, mode="code", code=coupon)
        assert part["dfm"]["manifold"] and app.state.active == 0


async def test_validation_does_not_echo_input_or_fail_to_serialize(client):
    await client.get("/api/bootstrap")
    for body in (
        '{"mode":"code","code":"private_source","auto_repair":"false"}',
        '{"mode":"tune","params":{"height_mm":NaN}}',
        '{"mode":"tune","params":{"height_mm":1e999}}',
        '{"mode":"code","code":"private_source","unknown":5}',
    ):
        r = await client.post("/api/build", content=body, headers={"Content-Type": "application/json"})
        assert r.status_code == 422 and "private_source" not in r.text
        assert isinstance(r.json()["detail"], str)
    for value in ["3.5", True, 0, 5001]:
        r = await client.post("/api/parts/" + "a" * 32 + "/stress", json={"load_kg": value})
        assert r.status_code == 422


async def test_revision_manifest_damage_and_cancel_before_commit(client, configuration, coupon):
    import threading
    import uuid

    from app.store import Store

    store = Store(configuration)
    await client.get("/api/bootstrap")
    first = await complete(client, mode="code", code=coupon)
    last = await complete(client, mode="tune", parent_id=first["id"], params={"height_mm": 23})
    folder = configuration.data_dir / "parts" / last["id"]
    manifest = folder / "metadata.json"
    revised = manifest.read_bytes().replace(b"height_mm", b"broken_mm")
    assert revised != manifest.read_bytes()
    manifest.write_bytes(revised)
    r = await client.get("/api/bootstrap")
    assert r.json()["part"]["id"] == first["id"] and r.json()["skipped_revisions"] == 1
    for suffix in ("", "/file/py", "/file/json", "/file/stl", "/file/step"):
        assert (await client.get(f"/api/parts/{last['id']}" + suffix)).status_code == 409
    failure = await build(client, mode="tune", parent_id=last["id"], params={"height_mm": 25})
    assert failure[-1][0] == "failure" and "损坏" in failure[-1][1]["message"]
    stop = threading.Event()
    stop.set()
    cancelled = {**last, "id": uuid.uuid4().hex}
    with pytest.raises(InterruptedError):
        store.save(
            "cancelled",
            cancelled,
            (folder / "part.stl").read_bytes(),
            (folder / "part.step").read_bytes(),
            stop,
        )
    assert not (folder.parent / cancelled["id"]).exists() and store.history("cancelled") == []


async def test_real_rate_limit_does_not_publish_an_extra_job(client, configuration):
    configuration.max_compilations_per_minute = 1
    await client.get("/api/bootstrap")
    events = await build(client, mode="code", code="PARAMS = {}")
    assert events[-1][0] == "failure"
    limited = await client.post("/api/build", json={"mode": "code", "code": "PARAMS = {}"})
    assert limited.status_code == 429 and int(limited.headers["retry-after"]) > 0
    assert (await client.get("/api/parts")).json() == []


def test_interpretation_and_reinforcement_preserve_fit():
    from app.strength import check_hook_controls, plain_hook, preserve_fit

    assert plain_hook(EXTREME) and plain_hook("设计一个超薄承重挂钩")
    for name in ("衣架", "背带", "夹具", "带圆角吊钩", "带孔托盘"):
        assert not plain_hook(EXTREME + "的" + name)
    with pytest.raises(ValueError):
        check_hook_controls({"angle_deg": 45})
    params = {"wall_thickness_mm": 0.5, "desk_thickness_mm": 50, "cable_slot": False}
    spec = {"params": params, "labels": {}}
    previous = {
        "spec": {"params": {"desk_thickness_mm": 25, "cable_slot": True, "arm_count": 2}, "labels": {}},
        "issues": {"min_wall_mm": 0.8},
    }
    preserve_fit(spec, previous, thicken=True)
    assert params == {"wall_thickness_mm": 1.6, "desk_thickness_mm": 25, "cable_slot": True, "arm_count": 2}
    assert len(spec["corrections"]) == 4
    parent = {"width_mm": 10, "height_mm": 20, "opening_mm": 5, "wall_thickness_mm": 0.8, "lip_rise_mm": 3}
    previous["spec"] = {"params": parent, "labels": {}}
    new = {"params": {k: 1 for k in parent}, "labels": {}}
    preserve_fit(new, previous, thicken=True)
    assert new["params"] == {**parent, "wall_thickness_mm": 1.6}


async def test_real_overhang_remediation_must_reduce_unsupported_area(client):
    from app.strength import overhang_issue

    await client.get("/api/bootstrap")
    # A real cantilever and its revision with the exposed shelf supported.
    code = (
        'PARAMS={"base_mm":5}\n'
        'foot=cq.Workplane("XY").box(PARAMS["base_mm"],10,10,centered=False)\n'
        'result=foot.union(cq.Workplane("XY", origin=(0,0,8)).box(25,10,4,centered=False))'
    )
    original = await complete(client, mode="code", code=code)
    fixed = await complete(client, mode="tune", parent_id=original["id"], params={"base_mm": 25})
    overhang = original["dfm"]["overhang"]
    assert overhang["severe"]
    parent = {
        "issues": {
            "severe_overhang": True,
            "overhang_area_pct": overhang["area_pct"],
            "overhang_area_mm2": overhang["area_mm2"],
        }
    }
    assert overhang_issue(original["dfm"], parent)
    assert overhang_issue(fixed["dfm"], parent) is None


@pytest.mark.parametrize("use_filament", (False, True))
async def test_same_load_case_is_recomputed_and_failed_improvement_is_rejected(client, use_filament):
    from app import loads, wire

    await client.get("/api/bootstrap")
    beam = await complete(
        client,
        mode="code",
        code=(
            'PARAMS={"width_mm":20,"length_mm":40,"thickness_mm":2}\n'
            'result=cq.Workplane("XY").box(PARAMS["width_mm"], PARAMS["length_mm"], PARAMS["thickness_mm"])'
        ),
    )
    stronger = await complete(client, mode="tune", parent_id=beam["id"], params={"thickness_mm": 5})
    inputs = {"fixed": "-Y", "direction": "-Z", "load_kg": 1.0}
    if use_filament:
        inputs["material"] = "拓竹 PLA Basic V3.0"

    async def measure(part):
        r = await client.post("/api/parts/" + part["id"] + "/stress", json=inputs)
        assert r.status_code == 200, r.text[:200]
        return r.json()

    before, after = await measure(beam), await measure(stronger)
    assert before["peak_mpa"] > after["peak_mpa"] > 0
    assert before["displacement_mm"] > after["displacement_mm"] > 0
    # This midpoint only exercises both sides of the decision rule. It has no
    # physical significance and never appears as a product default.
    midpoint = (before["peak_mpa"] + after["peak_mpa"]) / 2
    case = loads.LoadCheck(**inputs, allowable_mpa=midpoint)
    result = loads.compare(case, before, after)
    assert result["reduction_pct"] > 0 and result["after"]["peak_mpa"] < result["allowable_mpa"]
    assert "reference_divisor" not in result
    if use_filament:
        from app.pipeline import Build

        reference = loads.LoadCheck(**inputs, allowable_mpa=7.75, reference_divisor=4)
        design = Build(mode="reinforce", parent_id=beam["id"], load_check=reference).design()
        assert design["load_check"] == {**inputs, "allowable_mpa": 7.75, "reference_divisor": 4}
        checked = loads.compare(reference, before, after)
        assert checked["material"] == inputs["material"] and checked["reference_divisor"] == 4
        for update in (
            {"material": None},
            {"material": "拓竹 ABS V3.0"},
            {"reference_divisor": 3},
            {"allowable_mpa": 8},
        ):
            r = await client.post(
                "/api/build", json={**design, "load_check": {**design["load_check"], **update}}
            )
            assert r.status_code == 422
    else:
        assert "material" not in result
    for b, a, limit in [
        (before, before, midpoint),
        (after, before, midpoint),
        (before, after, after["peak_mpa"] / 2),
    ]:
        with pytest.raises(wire.KernelError, match="peak stress"):
            loads.compare(loads.LoadCheck(**inputs, allowable_mpa=limit), b, a)
    evidence = os.getenv("FACTORY_LOAD_EVIDENCE")
    if evidence:
        await asyncio.to_thread(
            Path(evidence).write_text,
            json.dumps({"baseline": beam["id"], "tuned": stronger["id"], "result": result}, indent=2),
            encoding="utf-8",
        )
    # A nominally unnecessary reinforcement is rejected after re-solving the
    # stored version. No baseline value can be provided by the client.
    rejected = await build(client, mode="reinforce", parent_id=stronger["id"], load_check=case.model_dump())
    assert rejected[-1][0] == "failure" and "峰值未超出" in rejected[-1][1]["message"]
    assert not any(k == "tokens" for k, _ in rejected)
    for body in [{**inputs, "allowable_mpa": 0}, {**inputs, "allowable_mpa": 1, "peak_mpa": 99}, inputs]:
        r = await client.post(
            "/api/build", json={"mode": "reinforce", "parent_id": beam["id"], "load_check": body}
        )
        assert r.status_code == 422
    assert len((await client.get("/api/parts")).json()) == 2
