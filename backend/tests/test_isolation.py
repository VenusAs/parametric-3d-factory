import json
import os

import httpx
import pytest

from app import llm
from app.main import create_app
from app.store import Store
from tests.test_geometry import build, complete


@pytest.mark.parametrize(
    "code,pattern",
    [
        ("import pathlib", "Only import"),
        ("PARAMS={'x':4}\nresult=PARAMS['x']+", "SyntaxError"),
        ("PARAMS={'d':12/2}\nresult=cq.Workplane().box(PARAMS['d'],5,4)", "literal numbers"),
        ("PARAMS={'d':12}\n_r=PARAMS['d']/2\nresult=cq.Workplane().circle(_r).extrude(2)", "private names"),
        ("PARAMS={'width':5}\nresult=cq.Workplane('XY').box(1,1,1)", "read PARAMS"),
        (
            "PARAMS={'width':5, 'depth':8}\nresult=cq.Workplane('XY').box(PARAMS['width'],1,1)",
            "Unused PARAMS",
        ),
        (
            "PARAMS={'length':4}\nresult=cq.Workplane('XY').box(PARAMS['length'],3,2).edges().fillet(4)",
            "Traceback",
        ),
        (
            "PARAMS={'length':4}\nresult=cq.Workplane('XY').box(PARAMS['length'],3,2).union(cq.Workplane('XY').box(1,1,1).translate((0,0,20)))",
            "one fused solid",
        ),
    ],
)
async def test_invalid_scripts_rejected_without_publication(client, coupon, code, pattern):
    await client.get("/api/bootstrap")
    parent = await complete(client, mode="code", code=coupon)
    events = await build(client, mode="code", parent_id=parent["id"], code=code)
    assert events[-1][0] == "failure" and pattern in events[-1][1]["trace"], events[-1]
    if pattern == "one fused solid":
        trace = events[-1][1]["trace"]
        assert "检测到 2 个实体" in events[-1][1]["message"]
        assert "Actual component bounds (mm)" in trace and "Z[19.5,20.5]" in trace
        diagnosis = llm.code_messages("", parent["spec"], repair={"error": trace, "code": code})
        assert diagnosis[-2]["content"] == code
        assert trace in diagnosis[-1]["content"]
    assert not any(event == "repair" for event, _ in events)
    assert (await client.get("/api/bootstrap")).json()["part"]["id"] == parent["id"]
    assert len((await client.get("/api/parts")).json()) == 1


@pytest.mark.parametrize(
    ("placement", "axis", "shift"), [("d+2.5,0,0", "X", -2.5), ("0,0,z0-2.5", "Z", 2.5)]
)
async def test_alignment_requires_one_measured_gap_and_preserves_features(client, placement, axis, shift):
    await client.get("/api/bootstrap")
    source = f"""import cadquery as cq
PARAMS={{"side_mm":8}}
d=PARAMS['side_mm']
z0=-d/2
base=cq.Workplane("XY").box(d,d,d,centered=False)
other=cq.Workplane("XY",origin=({placement})).box(d/2,d/2,d/2,centered=False)
result=base.union(other)
"""
    events = await build(client, mode="code", code=source)
    assert events[-1][0] == "failure"
    trace = events[-1][1]["trace"]
    edit = llm.literal_alignment(source, trace)
    assert edit and edit.axis == axis and edit.offset == -shift
    assert source in json.loads(edit.messages(trace)[-1]["content"])["script"]
    for invalid in (True, None, 0, -shift, 2 * shift):
        with pytest.raises(llm.IncompleteProgram):
            edit.apply(json.dumps({"shift_mm": invalid}))
    assert llm.literal_alignment(source.replace("2.5", "3"), trace) is None
    assert llm.literal_alignment(source + f"\nextra=other.translate(({placement}))", trace) is None
    assert llm.literal_alignment(source, "") is None
    repaired = edit.apply(json.dumps({"shift_mm": shift}))
    assert repaired == source.replace("+2.5", "").replace("-2.5", "")
    part = await complete(client, mode="code", code=repaired)
    assert part["dfm"]["step_volume_cm3"] == pytest.approx((8**3 + 4**3) / 1000)
    assert part["dfm"]["step_dimensions_mm"] == [12 if d == axis else 8 for d in "XYZ"]


async def test_terminal_cad_display_marker_is_normalized_without_display_calls(client, coupon):
    await client.get("/api/bootstrap")
    base = await complete(client, mode="code", code=coupon)
    for name in ("result", "finished"):
        source = coupon.replace("result", name) + f"show_object({name})\n"
        part = await complete(client, mode="code", code=source)
        assert part["sha256"]["stl"] == base["sha256"]["stl"]
        assert part["llm_calls"] == 0 and "show_object" not in part["code"]
        if name != "result":
            assert part["code"].rstrip().endswith("result = finished")
    for suffix in (
        "show_object(result, name='extra')",
        "show_object(result.translate((1,2,3)))",
        "second = result\nshow_object(second)",
        "show_object(result)\nshow_object(result)",
        "show_object(result)\nother = 23",
    ):
        events = await build(client, mode="code", code=coupon + suffix)
        assert events[-1][0] == "failure" and "show_object" in events[-1][1]["trace"]


async def test_no_key_no_generation(client):
    await client.get("/api/bootstrap")
    events = await build(client, mode="generate", prompt="直径 32 毫米的旋钮")
    assert events[-1][0] == "failure" and "配置" in events[-1][1]["message"]
    assert not (await client.get("/api/parts")).json()


async def test_session_and_retention(client, coupon):
    assert (await client.get("/api/parts")).status_code == 401
    await client.get("/api/bootstrap")
    first = await complete(client, mode="code", code=coupon)
    part = first
    for length in [49, 48, 47]:
        part = await complete(client, mode="tune", parent_id=part["id"], params={"length_mm": length})
    assert len((await client.get("/api/parts")).json()) == 3
    assert (await client.get("/api/parts/" + first["id"])).status_code == 404
    path = "/api/parts/" + part["id"]
    cookie = client.cookies.get("factory_session")
    client.cookies.clear()
    await client.get("/api/bootstrap")
    assert (await client.get(path)).status_code == 404
    assert (await client.get(path + "/file/stl")).status_code == 404
    assert (await client.delete(path)).status_code == 404
    client.cookies.clear()
    client.cookies.set("factory_session", cookie)
    assert (await client.get(path)).status_code == 200
    assert (await client.delete(path)).is_success
    assert (await client.get(path + "/file/step")).status_code == 404


async def test_store_rollback(client, configuration, coupon):
    await client.get("/api/bootstrap")
    for _ in range(configuration.max_revisions):
        await complete(client, mode="code", code=coupon)
    before = (await client.get("/api/parts")).json()
    # Reserve a real quota smaller than the verified artifacts. A failed
    # revision must not consume an existing slot.
    configuration.storage_limit_mb = 0
    events = await build(client, mode="code", code=coupon)
    assert events[-1][0] == "failure"
    after = (await client.get("/api/parts")).json()
    assert after == before and all(
        (configuration.data_dir / "parts" / e["id"] / "part.stl").exists() for e in after
    )
    with pytest.raises(ValueError, match="generation"):
        Store(configuration).publish(before[0]["id"])


async def test_body_and_password_guards(configuration):
    password = os.urandom(12).hex()
    api = create_app(
        configuration.model_copy(
            update={"factory_password": type(configuration.factory_password)(password)}
        )
    )
    async with (
        api.router.lifespan_context(api),
        httpx.AsyncClient(transport=httpx.ASGITransport(app=api), base_url="http://factory") as c,
    ):
        assert (await c.get("/api/bootstrap")).status_code == 401
        assert (await c.post("/api/login", json={"password": ""})).status_code == 401
        response = await c.post("/api/login", json={"password": password})
        assert response.is_success and "HttpOnly" in response.headers["set-cookie"]
        assert (await c.get("/api/bootstrap")).is_success
        assert (await c.post("/api/build", json={"prompt": "a" * 151000})).status_code == 413
        assert (await c.post("/api/build", content=json.dumps({"prompt": "a"}))).status_code == 403
        assert (
            await c.post("/api/build", json={"prompt": "a"}, headers={"sec-fetch-site": "cross-site"})
        ).status_code == 403
        assert (await c.post("/api/build", json={"mode": "tune"})).status_code == 422


async def test_invalid_degree_conversion_and_unused_solid(client):
    await client.get("/api/bootstrap")
    events = await build(
        client,
        mode="code",
        code="""import cadquery as cq
import math
PARAMS = {'angle_deg':45, 'base_mm':2}
theta = math.radians(PARAMS['angle_deg'])
base = cq.Workplane('XY').box(1,1,PARAMS['base_mm'])
result = cq.Workplane('XY').rect(2,3).twistExtrude(20,theta)
""",
    )
    error = events[-1][1]["trace"]
    assert "Unused PARAMS: base_mm" in error and "expects degrees" in error
    assert not (await client.get("/api/parts")).json()


async def test_collect_several_actionable_diagnostics_in_one_repair(client):
    await client.get("/api/bootstrap")
    events = await build(
        client,
        mode="code",
        code="""import cadquery as cq
PARAMS = {'depth_mm': 12, 'width_mm': 1}
dx = PARAMS['gap_mm']
result = cq.Workplane("XY").move((dx, 1, 2)).box(1, 1, PARAMS['depth_mm'])
""",
    )
    trace = events[-1][1]["trace"]
    assert "undeclared control" in trace and "invalid arguments in move" in trace
    assert "Unused PARAMS: width_mm" in trace
