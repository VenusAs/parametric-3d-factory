"""Integration tests use a real fork server with the production seccomp policy."""

from __future__ import annotations

import asyncio
import os
import subprocess
import sys
import time
from pathlib import Path

import httpx
import pytest

from app import wire
from app.config import Settings
from app.main import create_app

for key in ("OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "OMP_NUM_THREADS", "IGL_NUM_THREADS"):
    os.environ[key] = "1"


@pytest.fixture(scope="session")
def cad(tmp_path_factory):
    base = tmp_path_factory.mktemp("kernel")
    path = base / "cad.sock"
    env = {**os.environ, "KERNEL_SOCKET": str(path), "HOME": str(base)}
    for k in list(env):
        if k.startswith(("LLM_", "FACTORY_", "ANTHROPIC_", "OPENAI_", "CLAUDE_", "AIHUBMIX_")):
            del env[k]
    worker = subprocess.Popen([sys.executable, "-m", "app.kernel"], env=env, cwd=Path(__file__).parents[1])
    try:
        deadline = time.monotonic() + 180
        while time.monotonic() < deadline:
            if worker.poll() is not None:
                pytest.fail(f"CAD worker exited {worker.returncode}")
            if path.is_socket():
                if asyncio.run(wire.ping(path))["cadquery"]:
                    break
            time.sleep(0.12)
        else:
            pytest.fail("Timed out while starting CadQuery")
        yield path
    finally:
        worker.terminate()
        worker.wait(timeout=10)


@pytest.fixture
def configuration(cad, tmp_path):
    return Settings(
        _env_file=None,
        llm_routing="single",
        llm_api_key="",
        factory_password="",
        secure_cookies=False,
        kernel_socket=cad,
        data_dir=tmp_path / "artifacts",
        max_revisions=3,
        retention_days=10,
    )


@pytest.fixture
async def client(configuration):
    api = create_app(configuration)
    async with (
        api.router.lifespan_context(api),
        httpx.AsyncClient(transport=httpx.ASGITransport(app=api), base_url="http://factory") as session,
    ):
        yield session


@pytest.fixture
def coupon():
    # A parameterized test coupon with analytically known physical properties.
    # This script is input to the code editor endpoint, never an LLM response.
    return """import cadquery as cq
PARAMS = {"length_mm": 42.0, "width_mm": 12, "height_mm": 20, "bore": False}
result = cq.Workplane("XY").box(PARAMS["length_mm"], PARAMS["width_mm"], PARAMS["height_mm"])
if PARAMS["bore"]:
    result = result.faces(">Z").workplane().hole(3)
"""
