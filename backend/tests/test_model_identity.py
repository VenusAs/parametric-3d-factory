"""Exercise metadata decisions only. No generated responses, geometric data or billable requests."""

import json
import secrets

import httpx
import pytest

from app import model_identity
from app.model_checks import EXPECTED
from app.provider import Invocation, ModelIdentityError

ASTRA = EXPECTED["planner"]
OPUS = EXPECTED["worker"]


@pytest.mark.parametrize(
    ("role", "gateway", "reported"),
    [
        ("planner", ASTRA, None),
        ("planner", ASTRA, ""),
        ("planner", None, ASTRA),
        ("planner", ASTRA, "gpt-6.3"),
        ("planner", ASTRA, "openai/gpt-6.3-2026-12-10"),
        ("planner", None, "openai/gpt-6.3-astra-2026-12-10"),
        ("worker", OPUS, "claude-opus-5.6"),
        ("worker", OPUS, None),
        ("worker", None, "anthropic/claude-opus-5-6-20261210"),
    ],
)
def test_verified_route_evidence(role, gateway, reported):
    call = Invocation(role, EXPECTED[role])
    headers = httpx.Headers({"x-aihUbMiX-mOdel": gateway} if gateway else {})
    call.observe_gateway(headers)
    call.observe(reported)
    call.finish(strict=True)
    assert call.gateway_model == gateway and call.reported_model == (reported or None)
    assert not call.gateway_fallback and call.status == "received"


@pytest.mark.parametrize(
    ("header", "reported", "reason"),
    [
        ({}, None, "missing"),
        ({}, "", "missing"),
        ({}, "gpt-6.3", "body_mismatch"),
        ({}, "gpt-6.3-astra-preview", "body_mismatch"),
        ({}, "unrelated/" + ASTRA, "body_mismatch"),
        ({}, "gpt-6.3-astra-20260230", "body_mismatch"),
        ({"X-Aihubmix-Model": "gpt-6.3"}, ASTRA, "gateway_mismatch"),
        ({"X-Aihubmix-Model": OPUS}, ASTRA, "gateway_mismatch"),
        ({"X-Aihubmix-Fallback": "true", "X-Aihubmix-Model": ASTRA}, ASTRA, "fallback"),
        ({"X-Aihubmix-Fallback": "1"}, ASTRA, "fallback"),
        ({"X-Aihubmix-Fallback": "false, true"}, ASTRA, "invalid_gateway"),
        ({"X-Aihubmix-Model": ASTRA + ", " + ASTRA}, ASTRA, "invalid_gateway"),
        ({"X-Aihubmix-Model": ASTRA}, "gpt-6.2-astra", "conflict"),
        ({"X-Aihubmix-Model": ASTRA}, OPUS, "conflict"),
        ({"X-Aihubmix-Model": ASTRA}, "gpt-6.3-mini", "conflict"),
        ({"X-Aihubmix-Model": ASTRA + "-20261210"}, ASTRA + "-20261211", "conflict"),
        ({"X-Aihubmix-Model": ASTRA}, "not a model", "invalid_body"),
    ],
)
def test_ambiguous_or_contradictory_evidence_is_terminal(header, reported, reason):
    call = Invocation("planner", ASTRA)
    with pytest.raises(ModelIdentityError) as caught:
        call.observe_gateway(httpx.Headers(header))
        call.observe(reported)
        call.finish(strict=True)
    assert caught.value.diagnostic["issue"] == reason and call.status == "error"
    assert caught.value.diagnostic["requested"] == ASTRA


def test_stable_stream_allows_versioned_frames_but_cannot_switch_snapshots():
    call = Invocation("worker", OPUS)
    call.observe_gateway(httpx.Headers({"X-Aihubmix-Model": OPUS, "X-Aihubmix-Fallback": "false"}))
    for name in (OPUS, None, OPUS + "-20261210", OPUS, "", "claude-opus-5.6"):
        call.observe(name)
    assert call.reported_model == OPUS + "-20261210"
    with pytest.raises(ModelIdentityError) as caught:
        call.observe(OPUS + "-20261211")
    assert caught.value.diagnostic["issue"] == "changed"
    assert caught.value.diagnostic["changed"] == OPUS + "-20261211"


def test_diagnostics_cannot_echo_arbitrary_upstream_fields():
    secret = secrets.token_hex(32)
    for raw in (secret, "sk-" + secret, "gpt-6.3-" + secret, "Authorization: " + secret):
        assert model_identity.diagnostic_id(raw) == "已隐藏"
        for is_header in (False, True):
            call = Invocation("planner", ASTRA)
            with pytest.raises(ModelIdentityError) as caught:
                if is_header:
                    call.observe_gateway(httpx.Headers({"X-Aihubmix-Model": raw}))
                else:
                    call.observe(raw)
                call.finish(strict=True)
            message = str(caught.value) + json.dumps(caught.value.diagnostic)
            assert secret not in message
