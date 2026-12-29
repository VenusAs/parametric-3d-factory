"""Failure handling through the real isolated CQ worker, HTTP stream and SQLite store."""

import asyncio
import logging
import sqlite3

import httpx
import pytest

from app import llm
from app.failure_store import MAX_DRAFTS
from app.main import COOKIE, create_app
from tests.test_geometry import build, complete

BAD_FILLET = """import cadquery as cq
PARAMS = {"length_mm": 25, "width_mm": 16, "height_mm": 5}
p = PARAMS
base = cq.Workplane("XY").box(p["length_mm"], p["width_mm"], p["height_mm"])
result = base.edges().fillet(8)"""


async def test_failure_survives_restart_and_is_not_a_revision(configuration, coupon, caplog):
    caplog.set_level(logging.INFO, logger="uvicorn.error.factory")
    app = create_app(configuration)
    code = BAD_FILLET + "  # private-design-cp493"
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://factory") as browser,
    ):
        assert (await browser.get("/api/failures")).status_code == 401
        await browser.get("/api/bootstrap")
        cookie = browser.cookies[COOKIE]
        parent = await complete(browser, mode="code", code=coupon)
        ending, failure = (await build(browser, mode="code", code=code))[-1]
        assert ending == "failure" and failure["saved"] is True
        job = failure["job_id"]
        assert failure["line"] == 5 and failure["reason"] == "fillet"
        assert 'File "part.py", line 5' in failure["trace"]
        assert "private-design-cp493" not in caplog.text and "Traceback" not in caplog.text
        assert f"job={job} event=failure repairs=0 calls=0 stage=3 reason=fillet line=5" in caplog.text
        url = "/api/failures/" + job
        assert (await browser.get(url)).json()["code"] == code
        with app.state.store.database() as db:
            blob = db.execute("SELECT encrypted FROM failed_builds WHERE job=?", (job,)).fetchone()[0]
            assert b"private-design-cp493" not in blob and b"part.py" not in blob
        assert (await browser.get("/api/bootstrap")).json()["part"]["id"] == parent["id"]
        assert len((await browser.get("/api/parts")).json()) == 1
        assert (await browser.get("/api/parts/" + job + "/file/step")).status_code == 404

    restarted = create_app(configuration)
    async with (
        restarted.router.lifespan_context(restarted),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=restarted), base_url="http://factory"
        ) as browser,
    ):
        await browser.get("/api/bootstrap")
        assert (await browser.get("/api/failures")).json() == []
        assert (await browser.get(url)).status_code == 404
        assert (await browser.delete(url)).status_code == 404
        browser.cookies.clear()
        browser.cookies.set(COOKIE, cookie)
        history = await browser.get("/api/failures")
        assert "no-store" in history.headers["cache-control"]
        assert len(history.json()) == 1 and history.json()[0]["job_id"] == job
        assert "private-design-cp493" not in history.text and "trace" not in history.text
        result = await browser.get(url)
        assert "no-store" in result.headers["cache-control"] and cookie not in result.text
        draft = result.json()
        assert draft["trace"] == failure["trace"] and draft["code"] == code
        assert draft["llm_calls"] == 0 and draft["stages"][-1]["status"] == "error"
        fixed = await complete(browser, mode="code", code=draft["code"].replace("fillet(8)", "fillet(1)"))
        assert fixed["dfm"]["step_valid"] and fixed["dfm"]["watertight"]
        assert (await browser.delete(url)).is_success
        assert (await browser.get(url)).status_code == 404
        assert (await browser.get("/api/bootstrap")).json()["part"]["id"] == fixed["id"]


async def test_real_trace_uses_submitted_lines_in_repair(client):
    await client.get("/api/bootstrap")
    script = "\n\n" + BAD_FILLET.replace("import cadquery as cq\n", "").replace("\n", "\r\n")
    failure = (await build(client, mode="code", code=script))[-1][1]
    assert failure["line"] == 6
    parent = await complete(client, mode="code", code=script.replace("fillet(8)", "fillet(1)"))
    context = {"error": failure["trace"], "code": script, "stage": 3, "repeated": True}
    prompt = llm.code_messages("板", parent["spec"], repair=context)[-1]["content"]
    assert "Line 6: result = base.edges().fillet(8)" in prompt and "different construction" in prompt


async def test_same_line_literal_keeps_assignment_and_tune_roundtrip(client):
    await client.get("/api/bootstrap")
    code = """PARAMS = {'side_mm': 12}; side = PARAMS["side_mm"]  # 尺寸
result = cq.Workplane("XY").box(side, side, side)"""
    parent = await complete(client, mode="code", code=code)
    assert parent["dfm"]["step_dimensions_mm"] == [12, 12, 12]
    assert 'side = PARAMS["side_mm"]  # 尺寸' in parent["code"]
    child = await complete(client, mode="tune", parent_id=parent["id"], params={"side_mm": 7})
    assert child["dfm"]["step_dimensions_mm"] == [7, 7, 7]
    assert (await complete(client, mode="code", code=child["code"]))["spec"]["params"] == {"side_mm": 7}


@pytest.mark.parametrize(
    ("fragment", "reason"),
    [
        ("result = p['height_mm'] +", "syntax"),
        ("result = missing_name.box(1, 2, 3)", "NameError"),
        ("result = base.translateXYZ(1, 2, 3)", "unsupported_operation"),
        ("result = (lambda v: v)(base)", "unsupported_operation"),
        ("pick = lambda v: v", "unsupported_operation"),
    ],
)
async def test_diagnostics_use_real_sandbox_errors(client, fragment, reason):
    await client.get("/api/bootstrap")
    script = BAD_FILLET.rsplit("\n", 1)[0] + "\n" + fragment
    _, failure = (await build(client, mode="code", code=script))[-1]
    assert (failure["reason"], failure["line"]) == (reason, 5)
    assert failure["saved"] and "Traceback" in failure["trace"]
    if "lambda" in fragment:
        assert "lambda" in failure["message"]
        assert "Remove every lambda" in llm.correction_hint(failure["trace"])


async def test_failed_tuning_recovers_effective_dimensions(client):
    await client.get("/api/bootstrap")
    parent = await complete(client, mode="code", code=BAD_FILLET.replace("fillet(8)", "fillet(1)"))
    event, failure = (await build(client, mode="tune", parent_id=parent["id"], params={"height_mm": 1}))[-1]
    assert event == "failure" and failure["reason"] == "fillet"
    draft = (await client.get("/api/failures/" + failure["job_id"])).json()
    assert draft["params"]["height_mm"] == 1
    assert draft["code"] != parent["code"]
    assert draft["code"].splitlines()[failure["line"] - 1] == "result = base.edges().fillet(1)"
    replay, result = (await build(client, mode="code", code=draft["code"]))[-1]
    assert replay == "failure" and result["reason"] == "fillet" and result["line"] == failure["line"]
    assert (await client.get("/api/bootstrap")).json()["part"]["id"] == parent["id"]


@pytest.mark.parametrize("finish", ["length", "max_tokens"])
def test_truncation_has_distinct_repair_instruction(finish):
    with pytest.raises(llm.IncompleteProgram) as caught:
        llm.check_finish(finish)
    assert caught.value.reason == "token_limit"
    hint = llm.compact_retry({"reason": caught.value.reason})
    assert "provider output limit" in hint


async def test_parallel_failures_have_independent_bounded_records(client, configuration):
    await client.get("/api/bootstrap")
    runs = await asyncio.gather(
        *(build(client, mode="code", code=f"PARAMS = {{'width': {n}}}\nresult =") for n in range(8))
    )
    ids = {events[-1][1]["job_id"]: n for n, events in enumerate(runs)}
    assert len(ids) == 8
    items = (await client.get("/api/failures")).json()
    assert len(items) == MAX_DRAFTS
    for item in items:
        job = item["job_id"]
        record = (await client.get("/api/failures/" + job)).json()
        assert record["code"] == f"PARAMS = {{'width': {ids[job]}}}\nresult ="
    with sqlite3.connect(configuration.data_dir / "factory.sqlite") as db:
        db.execute("UPDATE failed_builds SET encrypted=x'00' WHERE job=?", (items[0]["job_id"],))
        db.execute("UPDATE failed_builds SET expires=0 WHERE job=?", (items[1]["job_id"],))
    for item in items[:2]:
        assert (await client.get("/api/failures/" + item["job_id"])).status_code == 404
    assert len((await client.get("/api/failures")).json()) == MAX_DRAFTS - 2
    assert (await client.get("/api/parts")).json() == []


async def test_database_rejection_preserves_the_original_failure(client, configuration, coupon):
    await client.get("/api/bootstrap")
    with sqlite3.connect(configuration.data_dir / "factory.sqlite") as db:
        db.execute("""CREATE TRIGGER deny_drafts BEFORE INSERT ON failed_builds
                      BEGIN SELECT RAISE(ABORT,'test quota reached'); END""")
    event, failure = (await build(client, mode="code", code=BAD_FILLET))[-1]
    assert event == "failure" and failure["saved"] is False
    assert "fillet" in failure["trace"] and "test quota" not in failure["message"]
    assert (await client.get("/api/failures")).json() == []
    assert (await complete(client, mode="code", code=coupon))["dfm"]["step_valid"]
