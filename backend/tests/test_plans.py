"""Design review using the real socket kernel and dimensioned test inputs.

No model responses, generated programs, timing data or approvals are substituted in production.
"""

import asyncio
import base64
import hashlib
import io
import json
import math
import runpy
import time
from dataclasses import replace
from pathlib import Path

import httpx
import numpy as np
import pytest
import trimesh
from PIL import Image, ImageDraw
from pydantic import ValidationError

from app import llm, plans, references, sketch, units
from app.main import COOKIE, create_app
from app.model_checks import CheckFailed
from app.pipeline import Build, PlanInput
from tests.test_annulus import PROMPT
from tests.test_desk_hanger import dimensions


def dimensioned_ring():
    params = units.plain_annulus(PROMPT)
    return {
        "title": "同心平垫圈",
        "params": params,
        "labels": {"outer_diameter_mm": "外径", "inner_diameter_mm": "内径", "thickness_mm": "厚度"},
        "tolerance_mm": 0.3,
        "constraints": ["同心通孔"],
        "load_kg": None,
        "concept": {
            "shape": "圆形平板，中间为沿 Z 方向的同心通孔，两个端面平行。",
            "observations": [],
            "uncertainties": [],
            "sources": {**dict.fromkeys(params, "text"), "tolerance_mm": "estimate"},
            "profile": "washer",
            "views": [],
            "locked": [],
        },
    }


def mesh_of(data):
    mesh = trimesh.Trimesh(
        vertices=np.asarray(data["vertices"]).reshape(-1, 3),
        faces=np.asarray(data["indices"]).reshape(-1, 3),
        process=False,
    )
    assert mesh.is_watertight and mesh.is_volume
    assert np.allclose(mesh.extents, data["dimensions_mm"], atol=0.00001)
    return mesh


async def ring_plan(api, settings, user):
    start = time.perf_counter()
    spec = dimensioned_ring()
    mesh = await plans.draw(settings, api.state.cad, spec, [])
    elapsed = round((time.perf_counter() - start) * 1000)
    return api.state.plans.save(
        owner=user,
        request=Build(mode="generate", prompt=PROMPT).design(),
        spec=spec,
        recipe=[],
        mesh=mesh,
        calls=[],
        retries=[],
        stage={"index": 1, "status": "done", "detail": "解析校准件尺寸并绘制草图", "elapsed_ms": elapsed},
        elapsed_ms=elapsed,
        baseline=None,
    )


@pytest.fixture
async def review(configuration):
    api = create_app(configuration)
    async with (
        api.router.lifespan_context(api),
        httpx.AsyncClient(transport=httpx.ASGITransport(app=api), base_url="http://factory") as owner,
        httpx.AsyncClient(transport=httpx.ASGITransport(app=api), base_url="http://factory") as other,
    ):
        for browser in [owner, other]:
            assert (await browser.get("/api/bootstrap")).is_success
        user = hashlib.sha256(owner.cookies[COOKIE].split(".")[0].encode()).hexdigest()
        plan = await ring_plan(api, configuration, user)
        yield api, plan, owner, other


def approval(plan):
    return plans.Approval(plan_id=plan.id, version=plan.version, confirmed=True)


def changes(plan, **params):
    return {
        "version": plan.version,
        "params": {**plan.spec["params"], **params},
        "tolerance_mm": plan.spec["tolerance_mm"],
    }


async def test_cli_benchmark_waits_for_review_and_rejects_other_sizes(review):
    api, plan, owner, _ = review
    path = Path(__file__).parents[2] / "tools" / "verify_models.py"
    review_washer = (await asyncio.to_thread(runpy.run_path, str(path)))["review_washer"]
    for answer in ("", "回去修改\n", "no\n"):
        with pytest.raises(CheckFailed, match="未提交建模"):
            review_washer(plan.public(), io.StringIO(answer))
    for answer in ("确认\n", "yes\n"):
        body = Build.model_validate(review_washer(plan.public(), io.StringIO(answer)))
        assert api.state.plans.verify(plan.owner, body.design(), body.approval) is plan
    changed = await owner.post(f"/api/plans/{plan.id}/preview", json=changes(plan, thickness_mm=5))
    changed.raise_for_status()
    with pytest.raises(CheckFailed, match="草图与标准垫圈不符"):
        review_washer(changed.json(), io.StringIO("yes\n"))
    assert (await owner.get("/api/parts")).json() == []


async def test_revision_is_private_recomputes_mesh_and_consumes_exactly_once(review):
    api, plan, owner, other = review
    cache = api.state.plans
    url = "/api/plans/" + plan.id
    response = await owner.get(url)
    assert response.json() == plan.public()
    assert "no-store" in response.headers["cache-control"]
    assert plan.owner not in response.text
    assert (await other.get(url)).status_code == 409
    assert (await other.delete(url)).status_code == 409
    update = {**changes(plan, outer_diameter_mm=48, thickness_mm=5), "tolerance_mm": 0.1}
    assert (await other.post(url + "/preview", json=update)).status_code == 409
    before = mesh_of(plan.mesh)
    assert before.euler_number == 0
    assert before.volume == pytest.approx(math.pi * (16**2 - 7**2) * 4, rel=0.003)
    invalid = await owner.post(url + "/preview", json=changes(plan, inner_diameter_mm=80))
    assert invalid.status_code == 422
    assert (await owner.get(url)).json() == plan.public()
    new = await owner.post(url + "/preview", json=update)
    new.raise_for_status()
    current = cache.get(plan.owner, plan.id)
    assert new.json() == current.public() and current.version != plan.version
    assert current.mesh["dimensions_mm"] == [48, 48, 5]
    assert mesh_of(current.mesh).volume == pytest.approx(math.pi * (24**2 - 7**2) * 5, rel=0.003)
    assert current.spec["concept"]["sources"]["outer_diameter_mm"] == "edited"
    assert current.spec["concept"]["sources"]["tolerance_mm"] == "edited"
    assert current.spec["concept"]["sources"]["inner_diameter_mm"] == "text"
    assert current.calls == []
    assert "outer_diameter_mm': 48" in llm.code_messages(PROMPT, current.spec)[-1]["content"]
    assert (await owner.post(url + "/preview", json=update)).status_code == 409
    assert (await owner.get("/api/parts")).json() == []
    data = {**plan.request, "approval": approval(plan).model_dump()}
    assert (await owner.post("/api/build", json=data)).status_code == 409
    data["approval"] = approval(current).model_dump()
    assert (await other.post("/api/build", json=data)).status_code == 409
    for diff in ({"prompt": "形状已变"}, {"strengthen": True}):
        assert (await owner.post("/api/build", json={**data, **diff})).status_code == 409
    assert (await owner.post("/api/plan", json=data)).status_code == 422
    assert cache.consume(plan.owner, plan.request, approval(current)) == current
    with pytest.raises(plans.StalePlan):
        cache.consume(plan.owner, plan.request, approval(current))
    assert (await owner.get(url)).status_code == 409
    assert (await owner.post("/api/build", json=data)).status_code == 409


async def test_two_concurrent_edits_cannot_overwrite_the_winner(review):
    api, plan, owner, _ = review
    url = "/api/plans/" + plan.id
    responses = await asyncio.gather(
        *[owner.post(url + "/preview", json=changes(plan, thickness_mm=n)) for n in (6, 8)]
    )
    assert sorted(r.status_code for r in responses) == [200, 409]
    assert (await owner.get(url)).json() == next(r.json() for r in responses if r.is_success)
    assert (await owner.delete(url)).is_success
    assert not api.state.plans.timers and (await owner.get(url)).status_code == 409


async def test_expiry_eviction_and_type_safety(review, configuration):
    api, plan, owner, _ = review
    url = "/api/plans/" + plan.id
    checks = [
        changes(plan, unknown=1),
        changes(plan, thickness_mm=True),
        changes(plan, thickness_mm=0),
        changes(plan, inner_diameter_mm="10"),
        {**changes(plan), "tolerance_mm": -1},
    ]
    for change in checks:
        assert (await owner.post(url + "/preview", json=change)).status_code == 422
    check = approval(plan).model_dump()
    for confirmed in (False, 0, 1, "true", None):
        with pytest.raises(ValidationError):
            plans.Approval.model_validate({**check, "confirmed": confirmed})
    for _ in range(3):
        await ring_plan(api, configuration, plan.owner)
    assert len(api.state.plans.items) == len(api.state.plans.timers) == 3
    assert (await owner.get(url)).status_code == 409
    entry = next(iter(api.state.plans.items.values()))
    api.state.plans.update(entry, replace(entry, expires=0))
    with pytest.raises(plans.StalePlan):
        api.state.plans.consume(plan.owner, plan.request, approval(entry))


async def test_default_hanger_and_interactive_cut_have_measured_openings(configuration):
    spec = {"concept": {"profile": "hanger"}, "params": dimensions(), "tolerance_mm": 0.3}
    hanger_mesh = mesh_of(await plans.draw(configuration, asyncio.Semaphore(1), spec, []))
    assert np.allclose(hanger_mesh.extents, [20, 39, 28.3])
    # Spine + jaws + two arms and lips, minus the through notch.
    assert hanger_mesh.volume == pytest.approx(20 * 4 * (28.3 + 28) + 2 * 7 * 4 * (21 + 3) - 5 * 4 * 4)
    plate = {
        "params": {"length_mm": 60, "width_mm": 20, "height_mm": 8, "bore_mm": 10, "open": True},
        "concept": {"profile": ""},
        "tolerance_mm": 0.25,
    }
    recipe = [
        {"kind": "box", "center": [0, 0, "height_mm/2"], "size": ["length_mm", "width_mm", "height_mm"]},
        {
            "kind": "cylinder",
            "op": "cut",
            "enabled_by": "open",
            "center": [0, 0, "height_mm/2"],
            "size": ["bore_mm", "bore_mm", "height_mm+2"],
        },
    ]
    cut = mesh_of(await plans.draw(configuration, asyncio.Semaphore(1), plate, recipe))
    assert cut.euler_number == 0 and plate["concept"]["unlinked"] == []
    assert cut.volume == pytest.approx(60 * 20 * 8 - math.pi * 25 * 8, rel=0.001)
    plate["params"]["open"] = False
    plain = mesh_of(await plans.draw(configuration, asyncio.Semaphore(1), plate, recipe))
    assert plain.volume == pytest.approx(60 * 20 * 8)
    assert "bore_mm" in plate["concept"]["unlinked"]
    assert len(plate["concept"]["layout"]) == 1
    with pytest.raises(ValueError, match="草图为空"):
        await plans.draw(
            configuration,
            asyncio.Semaphore(1),
            plate,
            [recipe[0], {"kind": "box", "op": "cut", "center": [0, 0, 0], "size": [100, 100, 100]}],
        )


@pytest.mark.parametrize(
    "expr", ["height_mm[0]", "foo()", "a.__class__", "x+1", "1/0", "2**100", "1e999", "'a'", "True"]
)
def test_no_executable_expressions(expr):
    with pytest.raises(ValueError):
        sketch.scalar(expr, {"height_mm": 10}, set())


def print_reference(side=200):
    # A dimensioned top view for testing image transport. No generated model output.
    image = Image.new("RGB", (side, side), "white")
    pen = ImageDraw.Draw(image)
    for d in (160, 70):
        pen.ellipse((100 - d // 2, 100 - d // 2, 100 + d // 2, 100 + d // 2), outline="black", width=2)
    pen.text((72, 6), "32 mm", fill="black")
    data = io.BytesIO()
    exif = Image.Exif()
    exif[0x010E] = "private description"
    image.save(data, format="JPEG", exif=exif)
    return references.Reference(data=base64.b64encode(data.getvalue()).decode(), view="俯视")


def test_jpeg_metadata_removed_and_visual_data_stays_in_planner_message():
    photo = print_reference()
    messages = references.planning_messages(llm.spec_messages(PROMPT, visual=True), [photo], "")
    content = messages[1]["content"]
    assert content[0]["type"] == "text" and PROMPT in content[0]["text"]
    assert content[1]["text"].endswith("俯视")
    encoded = content[2]["image_url"]["url"]
    assert encoded.startswith("data:image/jpeg;base64,")
    pixels = base64.b64decode(encoded.split(",")[1])
    assert b"private description" not in pixels
    with Image.open(io.BytesIO(pixels)) as cleaned:
        assert cleaned.format == "JPEG" and cleaned.mode == "RGB"
        assert cleaned.size == (200, 200) and not cleaned.getexif()
    with pytest.raises(ValueError):
        references.image_url(print_reference(1601))
    with pytest.raises(ValueError):
        references.image_url(references.Reference(view="正面", data="*" * 120))
    req = PlanInput(prompt=PROMPT, images=[photo])
    assert req.design() == Build(prompt=PROMPT).design()
    assert photo.data not in json.dumps(req.design())
    with pytest.raises(ValidationError):
        PlanInput(prompt=PROMPT, images=[photo] * 4)
    with pytest.raises(ValidationError):
        PlanInput(mode="reinforce", parent_id="a" * 32, images=[photo])


@pytest.mark.parametrize(("mode", "fmt"), [("RGBA", "PNG"), ("I", "TIFF")])
def test_reference_api_requires_browser_conversion_to_jpeg(mode, fmt):
    raw = io.BytesIO()
    Image.new(mode, (48, 48)).save(raw, format=fmt)
    photo = references.Reference(view="正面", data=base64.b64encode(raw.getvalue()).decode())
    with pytest.raises(ValueError, match="参考图无法解码"):
        references.image_url(photo)


async def test_invalid_uploads_are_bounded_and_not_echoed(client):
    await client.get("/api/bootstrap")
    legacy = await client.post(
        "/api/build", json={"mode": "generate", "prompt": PROMPT}, headers={"Sec-Fetch-Site": "same-origin"}
    )
    assert legacy.status_code == 428 and "未调用模型" in legacy.json()["detail"]
    assert not (await client.get("/api/failures")).json()
    photo = print_reference()
    data = {"mode": "generate", "prompt": PROMPT, "images": [photo.model_dump()]}
    for path in ["/api/build", "/api/plan"]:
        response = await client.post(path, json={**data, "images": data["images"] * 4})
        assert response.status_code == 422
        assert photo.data[:64] not in response.text
    assert (await client.post("/api/plan", content=b" " * (references.MAX_REQUEST + 1))).status_code == 413
    assert (await client.post("/api/build", content=b" " * 150001)).status_code == 413
    for path in ["/api/build", "/api/plan"]:
        payload = data if path.endswith("plan") else {"mode": "generate", "prompt": PROMPT}
        response = await client.post(path, json=payload)
        assert "event: failure" in response.text
        assert "event: complete" not in response.text and "event: plan" not in response.text
        assert photo.data[:64] not in response.text
    assert (await client.get("/api/parts")).json() == []


def test_unverified_image_dimensions_cannot_be_claimed_as_text():
    spec = dimensioned_ring()
    spec["concept"]["sources"] = {"outer_diameter_mm": "drawing", "inner_diameter_mm": "text"}
    result = references.sources(spec, "只标注了外径 32 mm。")
    assert set(result.values()) == {"estimate"}
    spec["concept"]["views"] = ["俯视"]
    assert references.sources(spec, PROMPT)["outer_diameter_mm"] == "drawing"


async def test_concave_profile_after_rotation_and_edit_tracks_independent_volume(configuration):
    # Draw a notched plate in the XY plane then stand it upright.
    sketch_spec = {
        "params": {"w_mm": 40, "h_mm": 20, "depth_mm": 6, "slot_mm": 9},
        "tolerance_mm": 0.2,
        "concept": {"profile": ""},
    }
    polygon = {
        "kind": "prism",
        "center": [0, 0, 0],
        "rotation": [90, 0, 0],
        "height": "depth_mm",
        "outline": [
            [0, 0],
            [0, "h_mm"],
            ["w_mm/2 - slot_mm/2", "h_mm"],
            ["w_mm/2 - slot_mm/2", 5],
            ["w_mm/2 + slot_mm/2", 5],
            ["w_mm/2 + slot_mm/2", "h_mm"],
            ["w_mm", "h_mm"],
            ["w_mm", 0],
            [0, 0],
        ],
    }
    for gap in [9, 15]:
        sketch_spec["params"]["slot_mm"] = gap
        data = await plans.draw(configuration, asyncio.Semaphore(1), sketch_spec, [polygon])
        mesh = mesh_of(data)
        assert np.allclose(mesh.extents, [40, 6, 20])
        assert mesh.volume == pytest.approx((40 * 20 - 15 * gap) * 6)
        assert mesh.center_mass[2] < 0
        assert not sketch_spec["concept"]["unlinked"]
    with pytest.raises(ValueError, match="交叉"):
        sketch.simple_outline([[0, 0], [2, 2], [0, 2], [2, 0]])
    with pytest.raises(ValueError, match="未切到材料"):
        await plans.draw(
            configuration,
            asyncio.Semaphore(1),
            sketch_spec,
            [polygon, {"kind": "box", "op": "cut", "size": [2, 2, 2], "center": [0, 400, 0]}],
        )


def test_parent_dimensions_survive_reinforcement_and_cannot_be_replaced_by_old_text():
    parent = dimensioned_ring()
    parent["params"]["outer_diameter_mm"] = 47
    parent["tolerance_mm"] = 0.4
    parent["concept"]["sources"]["outer_diameter_mm"] = "edited"
    spec = dimensioned_ring()
    spec["params"]["thickness_mm"] = 6
    locked = plans.keep_parent_controls(spec, parent, "washer")
    assert sorted(locked) == ["inner_diameter_mm", "outer_diameter_mm"]
    assert spec["params"]["outer_diameter_mm"] == 47
    assert spec["params"]["thickness_mm"] == 6
    assert spec["tolerance_mm"] == 0.4
    del spec["params"]["inner_diameter_mm"]
    with pytest.raises(ValueError, match="保留"):
        plans.keep_parent_controls(spec, parent, "washer")


def test_reference_contract_normalizes_and_keeps_the_reviewed_geometry_without_pixels():
    # Encode the same dimensioned engineering input as the wire format.
    ring = dimensioned_ring()
    concept = ring.pop("concept")
    ring.update(
        shape=concept["shape"],
        observations=["外圆和内圆同心，能看到孔口。"],
        uncertainties=["请核对厚度。"],
        sources=concept["sources"],
        sketch=sketch.measured_profile(ring, "washer"),
    )
    spec, recipe = references.read_plan(json.dumps(ring, ensure_ascii=False), ["俯视"], "")
    spec["concept"]["layout"], _ = sketch.primitives(recipe, spec["params"], spec["tolerance_mm"])
    spec["concept"]["dimensions_mm"] = [32, 32, 4]
    content = llm.code_messages(PROMPT, spec)[-1]["content"]
    assert "approved_rough_layout_in_order" in content and "外圆和内圆同心" in content
    assert "data:image" not in content
    with pytest.raises(ValueError, match="逐|按顺序"):
        references.read_plan(json.dumps(ring), [], "")
    with pytest.raises(ValueError, match="图片数据"):
        references.read_plan(
            json.dumps({**ring, "shape": "data:image/jpeg;base64," + "a" * 163}), ["俯视"], ""
        )
    with pytest.raises(ValueError, match="轮廓"):
        references.read_plan(json.dumps({**ring, "sketch": []}), ["俯视"], "")


async def test_worker_connection_refusal_after_confirm_does_not_resubmit_planner_or_allow_replay(
    configuration,
):
    """Use a real non-listening loopback socket. The API cannot reach any provider."""
    import secrets
    import socket

    from app.config import Settings

    with socket.socket() as endpoint:
        endpoint.bind(("127.0.0.1", 0))
        cfg = Settings(
            _env_file=None,
            **{
                **configuration.model_dump(),
                "llm_base_url": f"http://127.0.0.1:{endpoint.getsockname()[1]}",
                "llm_max_retries": 1,
                "llm_api_key": secrets.token_hex(16),
            },
        )
        api = create_app(cfg)
        async with (
            api.router.lifespan_context(api),
            httpx.AsyncClient(transport=httpx.ASGITransport(app=api), base_url="http://factory") as browser,
        ):
            await browser.get("/api/bootstrap")
            owner = hashlib.sha256(browser.cookies[COOKIE].split(".")[0].encode()).hexdigest()
            plan = await ring_plan(api, cfg, owner)
            confirm = {**plan.request, "approval": approval(plan).model_dump()}
            responses = await asyncio.gather(*[browser.post("/api/build", json=confirm) for _ in range(2)])
            # If both requests arrive before the first generator consumes the plan,
            # both streams have already sent HTTP headers. Only their final events
            # distinguish a rejected duplicate from the call which reached the worker.
            started = []
            refused = 0
            for response in responses:
                if response.status_code == 409:
                    refused += 1
                    continue
                response.raise_for_status()
                events = [
                    (line.splitlines()[0][7:], json.loads(line.splitlines()[1][6:]))
                    for line in response.text.strip().split("\n\n")
                    if line.startswith("event: ")
                ]
                if events[-1][1].get("reason") == "expired_plan":
                    assert [e for e, _ in events] == ["step", "failure"]
                    assert all(v["index"] == 1 for _, v in events)
                    assert events[0][1]["status"] == "error"
                    refused += 1
                else:
                    started.append(events)
            assert refused == len(started) == 1
            stream = started[0]
            assert (
                stream[0][0] == "step" and stream[0][1]["index"] == 1 and stream[0][1]["status"] == "done"
            )
            assert stream[1][0] == "spec" and stream[1][1]["spec"]["concept"]["version"] == plan.version
            assert [v["stage"] for event, v in stream if event == "retry"] == [2]
            assert stream[-1][0] == "failure" and stream[-1][1]["index"] == 2
            assert all(x.role == "worker" for x in plan.calls) and len(plan.calls) == 2
            assert (await browser.post("/api/build", json=confirm)).status_code == 409
            assert (await browser.get("/api/parts")).json() == []
            assert not api.state.ai.locked() and not api.state.cad.locked()
