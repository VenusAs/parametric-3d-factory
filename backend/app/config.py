import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

ModelRole = Literal["planner", "worker"]
MODEL_ROLES: tuple[ModelRole, ...] = ("planner", "worker")
AIHUBMIX_URL = "https://aihubmix.com/v1"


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
    planner_model: str = "gpt-6.3-astra"
    worker_model: str = "claude-opus-5-6"
    aihubmix_api_key: SecretStr = SecretStr("")
    openai_api_key: SecretStr = SecretStr("")
    anthropic_api_key: SecretStr = SecretStr("")
    claude_max_tokens: int = Field(default=16384, ge=1, le=128000)
    llm_base_url: str = "https://api.openai.com/v1"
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
                return Target(
                    role, model, "chat", "https://api.openai.com/v1", "OPENAI_API_KEY", self.openai_api_key
                )
            return Target(
                role,
                model,
                "messages",
                "https://api.anthropic.com/v1",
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
