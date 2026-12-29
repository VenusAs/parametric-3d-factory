import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, PrivateAttr, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from .gateway import validate_gateway
from .model_identity import valid_id

ModelRole = Literal["planner", "worker"]
MODEL_ROLES: tuple[ModelRole, ...] = ("planner", "worker")
AIHUBMIX_URL = "https://aihubmix.com/v1"
OPENROUTER_URL = "https://openrouter.ai/api/v1"
OPENAI_URL = "https://api.openai.com/v1"
ANTHROPIC_URL = "https://api.anthropic.com/v1"
PLANNER = "gpt-6.3-astra"
WORKER = "claude-opus-5-6"
Provider = Literal["aihubmix", "openrouter", "direct", "custom"]


def preset(provider: Provider) -> dict:
    gateway = provider in {"openrouter", "custom"}
    base = {"aihubmix": AIHUBMIX_URL, "openrouter": OPENROUTER_URL, "direct": OPENAI_URL, "custom": ""}[
        provider
    ]
    return {
        "provider": provider,
        "routing": "gateway" if gateway else provider,
        "base_url": base,
        "worker_url": ANTHROPIC_URL if provider == "direct" else base,
        "planner_model": "openai/" + PLANNER if provider == "openrouter" else PLANNER,
        "worker_model": "anthropic/claude-opus-5.6" if provider == "openrouter" else WORKER,
        "json_mode": True,
        "max_tokens": 16384,
    }


PRESETS = {name: preset(name) for name in ("aihubmix", "openrouter", "direct", "custom")}


@dataclass(frozen=True)
class Target:
    role: ModelRole
    model: str
    protocol: Literal["chat", "messages"]
    base_url: str
    key_name: str
    key: SecretStr = field(repr=False)

    @property
    def configured(self) -> bool:
        return bool(self.key.get_secret_value().strip() and self.base_url and self.model)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=("../.env", ".env"), env_file_encoding="utf-8", extra="ignore"
    )
    llm_routing: Literal["aihubmix", "direct", "gateway", "single"] = "aihubmix"
    planner_model: str = PLANNER
    worker_model: str = WORKER
    aihubmix_api_key: SecretStr = SecretStr("")
    openai_api_key: SecretStr = SecretStr("")
    anthropic_api_key: SecretStr = SecretStr("")
    claude_max_tokens: int = Field(default=16384, ge=1, le=128000)
    llm_base_url: str = OPENAI_URL
    llm_api_key: SecretStr = SecretStr("")
    llm_model: str = "gpt-4.1"
    llm_timeout: int = Field(default=360, ge=10, le=3600)
    llm_max_retries: int = Field(default=3, ge=1, le=5)
    llm_stream: bool = True
    llm_json_mode: bool = True
    llm_temperature: float = Field(default=-1, ge=-1, le=2)
    llm_max_tokens: int = Field(default=0, ge=0, le=65536)
    llm_token_field: str = "max_tokens"
    llm_concurrency: int = Field(default=2, ge=1, le=12)
    kernel_socket: Path = Path("/tmp/factory-cad.sock")
    data_dir: Path = Path(".work/store")
    factory_password: SecretStr = SecretStr("")
    secure_cookies: bool = False
    retention_days: int = Field(default=14, ge=1, le=3650)
    max_revisions: int = Field(default=40, ge=2, le=1000)
    storage_limit_mb: int = Field(default=3000, ge=100, le=1000000)
    max_generations_per_hour: int = Field(default=30, ge=1)
    max_compilations_per_minute: int = Field(default=45, ge=1)
    # These are assigned only after authenticating the browser session, never from .env.
    _provider: Provider | None = PrivateAttr(default=None)
    _revision: str | None = PrivateAttr(default=None)
    _checked: bool = PrivateAttr(default=False)

    @property
    def provider(self) -> str:
        if self._provider:
            return self._provider
        if self.llm_routing == "gateway":
            return "openrouter" if self.llm_base_url == OPENROUTER_URL else "custom"
        return self.llm_routing

    @property
    def session_revision(self) -> str | None:
        return self._revision

    @property
    def personal_gateway(self) -> bool:
        return self._provider == "custom"

    def public_config(self) -> dict:
        """Only display endpoints submitted by this session or public preset URLs."""
        planner, worker = (self.target(role) for role in MODEL_ROLES)
        direct = self.llm_routing == "direct"
        show_url = self._provider is not None or self.provider not in {"single", "custom"}
        return {
            "revision": self._revision,
            "checked": self._checked,
            "provider": self.provider,
            "routing": self.llm_routing,
            "base_url": planner.base_url if show_url else "",
            "worker_url": worker.base_url if show_url else "",
            "planner_model": planner.model,
            "worker_model": worker.model,
            "json_mode": self.llm_json_mode,
            "max_tokens": self.claude_max_tokens
            if direct or self.llm_routing == "aihubmix"
            else self.llm_max_tokens,
            "has_key": self.configured,
            "has_openai_key": direct and planner.configured,
            "has_anthropic_key": direct and worker.configured,
        }

    @field_validator("planner_model", "worker_model", "llm_model")
    @classmethod
    def validate_model(cls, value: str) -> str:
        value = value.strip()
        if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.:/@+-]{0,159}", value) or value.startswith("sk-"):
            raise ValueError("模型 ID 无效，请检查服务端配置")
        return value

    @field_validator("llm_base_url")
    @classmethod
    def validate_endpoint(cls, value: str) -> str:
        value = value.strip().rstrip("/")
        if value:
            url = urlsplit(value)
            if (
                url.scheme not in {"http", "https"}
                or not url.hostname
                or url.username is not None
                or url.password is not None
                or url.query
                or url.fragment
                or any(c.isspace() for c in value)
                or url.port == 0
            ):
                raise ValueError("请配置不含凭据、查询参数或片段的 HTTP(S) 模型地址")
        return value

    def target(self, role: ModelRole) -> Target:
        # A role is selected by the pipeline, never by a request field or an
        # output format. A repair can also request JSON for a constrained edit.
        model = {"planner": self.planner_model, "worker": self.worker_model}[role]
        if self.llm_routing == "aihubmix":
            # Never send another provider's key to the shared endpoint, nor
            # follow LLM_BASE_URL left by a prior local or gateway deployment.
            return Target(role, model, "chat", AIHUBMIX_URL, "AIHUBMIX_API_KEY", self.aihubmix_api_key)
        if self.llm_routing == "direct":
            # Provider credentials never follow the legacy gateway URL.
            if role == "planner":
                return Target(role, model, "chat", OPENAI_URL, "OPENAI_API_KEY", self.openai_api_key)
            return Target(
                role,
                model,
                "messages",
                ANTHROPIC_URL,
                "ANTHROPIC_API_KEY",
                self.anthropic_api_key,
            )
        if self.llm_routing == "single":
            model = self.llm_model
        return Target(role, model, "chat", self.llm_base_url, "LLM_API_KEY", self.llm_api_key)

    @property
    def configured(self) -> bool:
        return all(self.target(role).configured for role in MODEL_ROLES)

    def routing_info(self) -> dict:
        targets = [self.target(role) for role in MODEL_ROLES]
        return {
            "mode": self.llm_routing,
            "provider": self.provider,
            "targets": [{"role": t.role, "model": t.model, "configured": t.configured} for t in targets],
        }

    @property
    def model_summary(self) -> str | None:
        if not self.configured:
            return None
        return " → ".join(dict.fromkeys(self.target(role).model for role in MODEL_ROLES))

    @property
    def protected(self):
        return bool(self.factory_password.get_secret_value())


class SessionProviderConfig(BaseModel):
    """One dual-model preset. Credentials remain SecretStr until sealing or dispatch."""

    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)
    provider: Provider
    base_url: str = ""
    planner_model: str | None = None
    worker_model: str | None = None
    json_mode: bool = True
    max_tokens: int = Field(default=16384, ge=1, le=65536)
    api_key: SecretStr | None = Field(default=None, repr=False)
    openai_api_key: SecretStr | None = Field(default=None, repr=False)
    anthropic_api_key: SecretStr | None = Field(default=None, repr=False)

    @field_validator("api_key", "openai_api_key", "anthropic_api_key")
    @classmethod
    def validate_secret(cls, value: SecretStr | None) -> SecretStr | None:
        if value is not None and not re.fullmatch(r"[!-~]{12,512}", value.get_secret_value()):
            raise ValueError("请填写完整的 API Key，密钥中不能有空格或换行。")
        return value

    @model_validator(mode="after")
    def normalize(self):
        defaults = PRESETS[self.provider]
        if self.provider == "custom":
            self.base_url = validate_gateway(self.base_url)
        elif self.base_url and self.base_url != defaults["base_url"]:
            raise ValueError("预设服务的地址不可修改。使用其他地址时请选择自定义聚合网关。")
        else:
            self.base_url = defaults["base_url"]
        if self.provider == "direct":
            if self.api_key is not None:
                raise ValueError("官方直连需要分别填写 OpenAI 和 Anthropic 密钥。")
        elif self.openai_api_key is not None or self.anthropic_api_key is not None:
            raise ValueError("聚合网关只接受一把网关密钥。")
        for name in ("planner_model", "worker_model"):
            value = getattr(self, name)
            if value is None:
                value = defaults[name]
            if not valid_id(value) or len(value) > 160 or value != value.strip():
                raise ValueError("请检查规划和编码模型 ID，不能包含密钥或空格。")
            setattr(self, name, value)
        if self.planner_model == self.worker_model:
            raise ValueError("请为规划和编码填写不同的模型 ID。")
        return self

    @property
    def credentials(self) -> tuple[str, ...]:
        return ("openai_api_key", "anthropic_api_key") if self.provider == "direct" else ("api_key",)

    def complete(self, current: Settings, source: str):
        """Missing keys are allowed only on an authenticated, same-endpoint update."""
        keep = (
            source == "session"
            and self.provider == current.provider
            and self.base_url == current.target("planner").base_url
        )
        values = {}
        for name in self.credentials:
            key = getattr(self, name)
            if key is None:
                if not keep:
                    raise ValueError("请填写完整的 API Key。切换接入方式或网关地址后需要重新输入密钥。")
                key = current.target("worker" if name == "anthropic_api_key" else "planner").key
            values[name] = key
        return self.model_copy(update=values)

    def settings(self, cfg: Settings, revision: str | None, checked: bool = False) -> Settings:
        # Never inherit keys, token-field preferences or temperature from an unrelated deployment.
        public = (self.planner_model, self.worker_model, self.base_url, revision or "")
        for name in self.credentials:
            key = getattr(self, name)
            if not key or any(key.get_secret_value() in value for value in public):
                raise ValueError("密钥缺失或与公开字段重复，请重新填写。")
        empty = SecretStr("")
        current = cfg.model_copy(
            update={
                "llm_routing": PRESETS[self.provider]["routing"],
                "planner_model": self.planner_model,
                "worker_model": self.worker_model,
                "llm_base_url": self.base_url,
                "llm_temperature": -1,
                "llm_token_field": "max_tokens",
                "llm_json_mode": self.json_mode,
                "llm_max_tokens": self.max_tokens,
                "claude_max_tokens": self.max_tokens,
                "aihubmix_api_key": self.api_key if self.provider == "aihubmix" else empty,
                "llm_api_key": self.api_key if self.provider in {"openrouter", "custom"} else empty,
                "openai_api_key": self.openai_api_key or empty,
                "anthropic_api_key": self.anthropic_api_key or empty,
            }
        )
        current._provider = self.provider
        current._revision = revision
        current._checked = checked
        return current
