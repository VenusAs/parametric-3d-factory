"""Metadata-only checks. No model text, CAD results or network replies are invented."""

import json
import secrets
from dataclasses import asdict

import httpx
import pytest

from app.model_checks import EXPECTED
from app.model_identity import diagnostic_id, issue
from app.provider import Invocation, ModelIdentityError

ASTRA = EXPECTED["planner"]
OPUS = EXPECTED["worker"]


@pytest.mark.parametrize(("role", "repair_round"), [("planner", 0), ("worker", 0), ("worker", 1)])
def test_exact_final_gateway_can_verify_an_opaque_reference_without_saving_it(role, repair_round):
    model = EXPECTED[role]
    label = secrets.token_hex(24)
    assert diagnostic_id(label) == "已隐藏"
    call = Invocation(role, model, repair_round)
    call.observe_gateway(httpx.Headers({"X-Aihubmix-Model": model}))
    for item in (label, None, label, "", label):
        call.observe(item)
        assert label not in json.dumps(asdict(call)) + repr(call)
    call.finish(strict=True)
    saved = asdict(call)
    assert saved["status"] == "received" and saved["opaque_body"]
    assert saved["reported_model"] is None and saved["gateway_model"] == model
    assert label not in json.dumps(saved) + repr(call)
    assert not issue(model, model, label)
    assert not issue(model, saved["gateway_model"], saved["reported_model"], opaque_body=True)


@pytest.mark.parametrize("role", ["planner", "worker"])
def test_opaque_reference_cannot_establish_an_identity_or_override_fallback(role):
    model = EXPECTED[role]
    other = OPUS if role == "planner" else ASTRA
    label = "deployment/" + secrets.token_hex(18)
    assert issue(model, None, label) == "body_mismatch"
    assert issue(model, other, label) == "gateway_mismatch"
    assert issue(model, model, label, True) == "fallback"
    assert issue(model, model + "-20261201", label) == "conflict"
    assert issue("custom-route", "custom-route", label) == "conflict"
    call = Invocation(role, model)
    call.observe(label)
    with pytest.raises(ModelIdentityError) as exc:
        call.finish(strict=True)
    assert label not in str(exc.value) and not call.opaque_body


@pytest.mark.parametrize("role", ["planner", "worker"])
def test_serialized_evidence_cannot_suppress_a_conflict(role):
    model = EXPECTED[role]
    other = OPUS if role == "planner" else ASTRA
    for gateway, body in ((None, None), (other, None), (model, other), (model, model)):
        assert issue(model, gateway, body, opaque_body=True)
    assert issue(model, model, None, True, opaque_body=True) == "fallback"


@pytest.mark.parametrize(
    "name",
    [
        "azure/deployments/gpt-6.3-mini",
        "provider:anthropic/claude-opus-5-6",
        "parametric-qwen3:4b",
        "claude-sonnet-4-6",
        "gpt-6.3-astra-preview",
        "deepseek-v4-pro",
        "Kimi-K2.6",
        "aihubmix-router",
        "auto",
    ],
)
def test_conflicting_model_blocked_even_when_the_ui_would_mask_its_name(name):
    call = Invocation("planner", ASTRA)
    call.observe_gateway(httpx.Headers({"X-Aihubmix-Model": ASTRA}))
    with pytest.raises(ModelIdentityError) as exc:
        call.observe(name)
    assert exc.value.diagnostic["issue"] == "conflict" and call.status == "error"
    assert issue(ASTRA, ASTRA, name) == "conflict"


@pytest.mark.parametrize("direction", ["opaque-opaque", "opaque-public", "public-opaque"])
def test_changed_stream_rejected_without_revealing_either_private_reference(direction):
    a, b = (secrets.token_hex(22) for _ in range(2))
    call = Invocation("worker", OPUS)
    call.observe_gateway(httpx.Headers({"X-Aihubmix-Model": OPUS, "X-Aihubmix-Fallback": "false"}))
    call.observe(OPUS if direction.startswith("public") else a)
    with pytest.raises(ModelIdentityError) as exc:
        call.observe(OPUS if direction.endswith("public") else b)
    assert exc.value.diagnostic["issue"] == "changed" and call.status == "error"
    public = str(exc.value) + json.dumps(exc.value.diagnostic) + json.dumps(asdict(call))
    assert a not in public and b not in public


@pytest.mark.parametrize("role", ["planner", "worker"])
def test_private_deployment_prefix_is_not_evidence_for_a_model(role):
    expected = EXPECTED[role]
    private = secrets.token_hex(18)
    label = f"region/{private}/deployments/{expected}"
    assert issue(expected, None, label) == "body_mismatch"
    call = Invocation(role, expected)
    call.observe_gateway(httpx.Headers({"X-Aihubmix-Model": expected}))
    call.observe(label)
    call.finish(strict=True)
    assert call.opaque_body and call.reported_model is None and private not in repr(asdict(call))


@pytest.mark.parametrize(
    "body",
    [f"{OPUS}/{ASTRA}", f"anthropic/region/{ASTRA}", f"custom/{ASTRA}-mini", f"router:{ASTRA}"],
)
def test_namespaces_cannot_disguise_a_competing_model_or_vendor(body):
    assert issue(ASTRA, ASTRA, body) == "conflict"


def test_masked_conflict_identifies_only_a_public_family():
    private = secrets.token_hex(20)
    call = Invocation("planner", ASTRA)
    call.observe_gateway(httpx.Headers({"X-Aihubmix-Model": ASTRA}))
    with pytest.raises(ModelIdentityError) as exc:
        call.observe(f"tenant/{private}/{OPUS}")
    assert "CLAUDE" in exc.value.diagnostic["body"]
    assert private not in json.dumps(exc.value.diagnostic) + str(exc.value)


@pytest.mark.parametrize(
    ("role", "label"),
    [
        ("planner", "deployment-GPT"),
        ("planner", "GPT@deployment"),
        ("planner", "gpt-6.3-astra"),
        ("planner", "azure.gpt-6.3-astra"),
        ("planner", "region/GPT-6-3-Astra"),
        ("worker", "us.anthropic.claude-opus-5-6-v1"),
        ("worker", "deployment-Claude-Opus-5.6"),
    ],
)
def test_family_is_not_a_conflict_with_the_exact_final_route(role, label):
    # These are private metadata labels with the same redaction category as
    # production. The original response and the credential were never logged.
    private = secrets.token_hex(16)
    name = f"{label}-{private}"
    expected = EXPECTED[role]
    assert diagnostic_id(name) == "已隐藏"
    assert issue(expected, None, name) == "body_mismatch"
    assert issue(expected, expected, name, True) == "fallback"
    call = Invocation(role, expected)
    call.observe_gateway(httpx.Headers({"X-Aihubmix-Model": expected}))
    call.observe(name)
    call.observe(name)
    call.finish(strict=True)
    assert call.opaque_body and call.reported_model is None and call.status == "received"
    assert private not in json.dumps(asdict(call))


@pytest.mark.parametrize(
    ("expected", "alternate"),
    [
        (ASTRA, "gpt-4o"),
        (ASTRA, "gpt-6.2-astra"),
        (ASTRA, "gpt-6.3-astra-preview"),
        (ASTRA, "gpt-6.3-mini"),
        (ASTRA, "gpt-6.3-astra/gpt-5.5"),
        (OPUS, "claude-opus-5-5"),
        (OPUS, "claude-sonnet-5-6"),
        (OPUS, "claude-3-opus"),
        (OPUS, "gpt-6.3-astra"),
    ],
)
def test_private_prefix_is_not_a_reason_to_allow_an_explicit_alternative(expected, alternate):
    assert issue(expected, expected, f"deployment-{alternate}-{secrets.token_hex(16)}") == "conflict"


@pytest.mark.parametrize(
    ("alternate", "why"),
    [
        ("GPT-6.2", "GPT 版本不符"),
        ("GPT-6.3-mini", "其他变体"),
        ("other/claude-opus-5-6", "CLAUDE"),
        ("anthropic/model", "供应商不符"),
    ],
)
def test_private_conflict_distinguishes_the_reason_without_revealing_the_name(alternate, why):
    value = secrets.token_hex(20)
    call = Invocation("planner", ASTRA)
    call.observe_gateway(httpx.Headers({"X-Aihubmix-Model": ASTRA}))
    with pytest.raises(ModelIdentityError) as exc:
        call.observe(f"region/{value}/{alternate}")
    assert why in exc.value.diagnostic["body"]
    assert value not in str(exc.value) + json.dumps(exc.value.diagnostic)
