"""Central configuration loader.

Reads config/config.yaml, resolves ${ENV_VAR} placeholders from the process
environment (populated from backend/.env via python-dotenv) and exposes a
validated `settings` object. Secrets never live in the YAML file.
"""
from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any

import yaml
from dotenv import load_dotenv
from pydantic import BaseModel

BACKEND_DIR = Path(__file__).resolve().parent.parent
CONFIG_FILE = Path(__file__).resolve().parent / "config.yaml"

load_dotenv(BACKEND_DIR / ".env")

_PLACEHOLDER = re.compile(r"\$\{([A-Z0-9_]+)\}")

# Safe local defaults for variables that are optional in development.
_DEV_DEFAULTS: dict[str, str] = {
    "APP_ENV": "development",
    "PORT": "8000",
    "LOG_LEVEL": "INFO",
    "DATABASE_URL": f"sqlite:///{(BACKEND_DIR / 'data' / 'app.db').as_posix()}",
    "AI_PROVIDER": "azure",
    "AZURE_OPENAI_ENDPOINT": "",
    "AZURE_OPENAI_API_KEY": "",
    "AZURE_OPENAI_DEPLOYMENT": "gpt-5.3-codex",
    "AZURE_OPENAI_API_VERSION": "",
    "AZURE_OPENAI_API_MODE": "responses",
    "AI_PRICE_IN_PER_1M": "1.25",
    "AI_PRICE_OUT_PER_1M": "10",
    "MAIL_ENABLED": "false",
    "MAIL_HOST": "smtp.gmail.com",
    "MAIL_PORT": "587",
    "MAIL_USE_TLS": "true",
    "MAIL_USERNAME": "",
    "MAIL_PASSWORD": "",
    "MAIL_FROM": "",
    "MAIL_FROM_NAME": "CodePilot",
    "PUBLIC_BASE_URL": "http://localhost:8000",
    "EXEC_SANDBOX": "auto",
    "EXEC_DOCKER_IMAGE": "python:3.12-slim",
    "AZURE_SSO_ENABLED": "false",
    "AZURE_SSO_TENANT_ID": "",
    "AZURE_SSO_CLIENT_ID": "",
    "AZURE_SSO_CLIENT_SECRET": "",
    "AZURE_SSO_REQUIRED_ROLE": "",
    "AZURE_SSO_AUTO_PROVISION": "true",
}

# Variables that must be present; the app refuses to start without them.
_REQUIRED: tuple[str, ...] = ("JWT_SECRET", "APP_ENCRYPTION_KEY")


def _resolve(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: _resolve(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_resolve(v) for v in value]
    if isinstance(value, str):
        def repl(match: re.Match[str]) -> str:
            name = match.group(1)
            if name in os.environ and os.environ[name] != "":
                return os.environ[name]
            if name in _DEV_DEFAULTS:
                return _DEV_DEFAULTS[name]
            if name in _REQUIRED:
                raise RuntimeError(
                    f"Missing required environment variable {name}. "
                    f"Copy backend/.env.example to backend/.env and fill it in."
                )
            return ""
        return _PLACEHOLDER.sub(repl, value)
    return value


class AppSettings(BaseModel):
    name: str
    environment: str
    port: int
    frontend_dist: str


class SecuritySettings(BaseModel):
    jwt_secret: str
    jwt_algorithm: str
    admin_token_hours: int
    encryption_key: str


class DatabaseSettings(BaseModel):
    url: str


class LoggingSettings(BaseModel):
    level: str
    directory: str
    retention_days: int


class AiSettings(BaseModel):
    provider: str
    endpoint: str
    api_key: str
    deployment: str
    api_version: str
    api_mode: str
    reasoning_effort: str
    max_output_tokens: int
    fallback_to_mock: bool
    price_in_per_1m: float
    price_out_per_1m: float


class PlatformPolicySettings(BaseModel):
    max_tokens_per_session: int
    max_duration_min: int
    max_output_tokens_per_request: int
    default_rubric: dict[str, int]


class ExecutionSettings(BaseModel):
    per_test_timeout_sec: int
    total_timeout_sec: int
    memory_limit_mb: int
    sandbox: str = "auto"  # auto | docker | process
    docker_image: str = "python:3.12-slim"
    docker_binary: str = "docker"


class MailSettings(BaseModel):
    enabled: bool = False
    host: str = "smtp.gmail.com"
    port: int = 587
    use_tls: bool = True
    username: str = ""
    password: str = ""
    from_address: str = ""
    from_name: str = "CodePilot"
    public_base_url: str = "http://localhost:8000"


class SsoSettings(BaseModel):
    """Microsoft Entra ID SSO for Super Admin only. Disabled when client_id is empty."""
    enabled: bool = False
    tenant_id: str = ""
    client_id: str = ""
    client_secret: str = ""
    required_role: str = ""
    auto_provision: bool = True


class Settings(BaseModel):
    app: AppSettings
    security: SecuritySettings
    database: DatabaseSettings
    logging: LoggingSettings
    ai: AiSettings
    platform_policy: PlatformPolicySettings
    execution: ExecutionSettings
    mail: MailSettings = MailSettings()
    sso: SsoSettings = SsoSettings()

    @property
    def backend_dir(self) -> Path:
        return BACKEND_DIR


def load_settings() -> Settings:
    with CONFIG_FILE.open("r", encoding="utf-8") as fh:
        raw = yaml.safe_load(fh)
    return Settings.model_validate(_resolve(raw))


settings = load_settings()
