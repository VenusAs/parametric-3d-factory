"""Model evidence used by both inference and the dependency-free acceptance CLI."""

from __future__ import annotations

import re
from datetime import date

# Only permit shortened spellings in a response body corroborated by the
# requested AiHubMix route. They are never request names or fallback targets.
_BODY_NAMES = {
    "gpt-6.3-astra": ("gpt-6.3", "gpt-6-3-astra"),
    "claude-opus-5-6": ("claude-opus-5.6",),
}
_VENDORS = {"gpt-6.3-astra": "openai", "claude-opus-5-6": "anthropic"}
_SNAPSHOT = re.compile(r"-(\d{4}-\d{2}-\d{2}|\d{8})$")
_IDENTIFIER = re.compile(r"[A-Za-z0-9][A-Za-z0-9_./:@+-]{0,191}")

# A family token on its own is not a public model ID. It must not turn an
# unrecognized deployment label containing "GPT" into a different GPT version.
_MODEL_REFERENCE = re.compile(
    r"(?:^|[-/._+@:])(?:"
    r"gpt|chatgpt|codex|o1|o3|o4|claude|opus|sonnet|haiku|fable|mythos|"
    r"agents|agnes|auto|bai|baidu|bytedance|cerebras|chatglm|codestral|cohere|command|"
    r"daisyrose|davinci|deepinfra|deepseek|dots|doubao|ergo|ernie|flint|gemini|gemma|glm|"
    r"google|grok|gryphe|hy|inclusionai|inkling|intellect|intern|jamba|jina|k2|kimi|"
    r"laguna|learnlm|lfm|ling|llama|longcat|mai|meta|mimo|minimax|minimaxai|mistral|"
    r"mistralai|mm|moonshot|moonshotai|muse|nemotron|north|nvidia|particle|phi|qwen|"
    r"router|solar|step|stepfun|tencent|text|thudm|tngtech|unsloth|wizardlm|xiaomi|zai"
    r")(?=$|[0-9/._+@:-])",
    re.I | re.ASCII,
)
_FOREIGN_VENDOR = {
    "gpt-6.3-astra": re.compile(r"(?:^|[-/._+@:])anthropic(?=$|[-/._+@:])", re.I | re.ASCII),
    "claude-opus-5-6": re.compile(r"(?:^|[-/._+@:])openai(?=$|[-/._+@:])", re.I | re.ASCII),
}
_FAMILY = {"gpt-6.3-astra": {"gpt"}, "claude-opus-5-6": {"claude", "opus"}}
_VERSION = {"gpt-6.3-astra": ("6", "3"), "claude-opus-5-6": ("5", "6")}
_NUMBER = re.compile(r"^[-_.]?(\d{1,2})(?:[._-](\d{1,2}))?o?(?=[/._+@:-]|$)", re.ASCII)
_ALTERNATE = re.compile(
    r"(?:^|[-/._+@:])(?:mini|nano|pro|preview|chat|oss|instant|luna|sol|terra|"
    r"lite|ultrafast|economy|sonnet|fable|haiku|router)(?=$|[-/._+@:])",
    re.I | re.ASCII,
)


def valid_id(value: object) -> bool:
    return (
        isinstance(value, str)
        and bool(_IDENTIFIER.fullmatch(value))
        and "sk-" not in value.lower()
        and ".." not in value
    )


def diagnostic_id(value: object) -> str | None:
    """An unknown provider field must not become a free-text log or error oracle."""
    if value is None:
        return None
    if (
        valid_id(value)
        and re.fullmatch(
            r"(?:(?:openai|anthropic|azure|aws)[./])?"
            r"(?:gpt-\d|claude-(?:opus|sonnet|haiku|fable|mythos)-\d|o[134]|qwen\d|gemini-\d|deepseek-)"
            r"[a-z0-9.@_:+-]{0,68}",
            value,
            flags=re.I | re.ASCII,
        )
        and not re.search(r"[A-Za-z0-9]{12,}", value)
    ):
        return value
    return "已隐藏"


def _split(value: str) -> tuple[str, str | None]:
    suffix = _SNAPSHOT.search(value)
    if suffix:
        stamp = suffix[1].replace("-", "")
        try:
            date(int(stamp[:4]), int(stamp[4:6]), int(stamp[6:]))
        except ValueError:
            pass
        else:
            return value[: suffix.start()], stamp
    return value, None


def has_snapshot(value: str) -> bool:
    return _split(value)[1] is not None


def matches(expected: str, value: str, *, corroborated: bool = False) -> bool:
    """Do not match other versions, service tiers, arbitrary suffixes or lookalike paths."""
    if not valid_id(value):
        return False
    if value == expected:
        return True
    if expected in _VENDORS:
        value = value.lower().removeprefix(_VENDORS[expected] + "/")
    else:
        # Preserve existing vendor-qualified IDs for explicitly configured gateways.
        value = value.rsplit("/", 1)[-1]
        expected = expected.rsplit("/", 1)[-1]
    base, _ = _split(value)
    return base == expected or (corroborated and base in _BODY_NAMES.get(expected, ()))


def compatible(expected: str, first: str, second: str, *, corroborated: bool) -> bool:
    if first == second:
        return True
    if not all(matches(expected, v, corroborated=corroborated) for v in (first, second)):
        return False
    a, b = _split(first)[1], _split(second)[1]
    return not (a and b and a != b)


def _alternative(expected: str, body: str) -> str | None:
    """Return only a safe category, even for a provider-private identifier."""
    if _FOREIGN_VENDOR[expected].search(body):
        return "供应商不符"
    if _ALTERNATE.search(body):
        return "检测到其他变体或路由"
    lower = body.lower()
    for marker in _MODEL_REFERENCE.finditer(lower):
        family = marker[0].lstrip("-/._+@:")
        if family not in _FAMILY[expected]:
            return f"检测到其他型号族 {family.upper()}"
        version = _NUMBER.match(lower[marker.end() :])
        if version and version.groups() != _VERSION[expected]:
            return f"{family.upper()} 版本不符"
    return None


def opaque_reference(expected: str, gateway: str | None, body: str) -> bool:
    """Only the exact, fixed AiHubMix route can stand alone for a private deployment ID.

    X-Aihubmix-Model is the responding and billed model. An opaque label is
    neither evidence for that model nor evidence for a competing model.
    https://docs.aihubmix.com/cn/api/Model-Mapping-Fallback
    """
    if expected not in _VENDORS or gateway != expected or not valid_id(body):
        return False
    if matches(expected, body, corroborated=True):
        return False
    # Inspect the original value, not the diagnostic mask. In particular, do
    # not infer a different model solely from a prefix/suffix or an "@" ID.
    # Explicit alternatives, including those in a namespace, remain vetoes.
    return _alternative(expected, body) is None


def conflict_hint(body: str | None, expected: str = "") -> str | None:
    """Show only a fixed category when a conflicting identifier is private."""
    public = diagnostic_id(body)
    if public != "已隐藏" or not body:
        return public
    if expected in _VENDORS and (why := _alternative(expected, body)):
        return f"{why}，完整名称已隐藏"
    marker = _MODEL_REFERENCE.search(body)
    if marker:
        # The expression matched a literal family token, never a user-defined suffix.
        family = marker[0].lstrip("-/._+@:").upper()
        return f"含 {family} 标识，完整名称已隐藏"
    return "完整名称已隐藏"


def issue(
    expected: str,
    gateway: str | None,
    body: str | None,
    fallback: bool = False,
    *,
    opaque_body: bool = False,
) -> str | None:
    """Check both live metadata and the sanitized evidence saved with a part."""
    if fallback:
        return "fallback"
    if opaque_body:
        # Stored opaque references have no public body ID. Never let this flag
        # bypass verification of a name, a different route or a missing header.
        if body is not None or expected not in _VENDORS or gateway != expected:
            return "conflict"
        return None
    if gateway is not None:
        if not matches(expected, gateway):
            return "gateway_mismatch"
        if body is not None and not (
            compatible(expected, gateway, body, corroborated=True)
            or opaque_reference(expected, gateway, body)
        ):
            return "conflict"
    elif body is None:
        return "missing"
    elif not matches(expected, body):
        return "body_mismatch"
    return None
