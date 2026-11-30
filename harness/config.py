"""Single place that reads .env and config.yaml; everything else takes RuntimeConfig."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parent.parent


class ConfigError(ValueError):
    """Raised when configuration is missing or malformed."""


def _load_dotenv(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if not path.exists():
        return values
    for raw in path.read_text(encoding="utf-8-sig").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        values[key.strip()] = value.strip().strip('"').strip("'")
    return values


def _resource_root() -> Path:
    """Locate the directory holding config.yaml, honouring an explicit override."""
    override = os.environ.get("HARNESS_ROOT")
    if override:
        return Path(override).resolve()
    return ROOT


def system_proxy() -> str | None:
    """Return the Windows system proxy, if configured.

    httpx only reads environment variables, while this deployment configures the
    proxy in the registry; bridging the two keeps every HTTP client consistent.
    """
    if os.name != "nt":
        return None
    try:
        import winreg

        key = winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\CurrentVersion\Internet Settings",
        )
        with key:
            enabled, _ = winreg.QueryValueEx(key, "ProxyEnable")
            if not enabled:
                return None
            server, _ = winreg.QueryValueEx(key, "ProxyServer")
    except OSError:
        return None
    if not server:
        return None
    server = str(server).split(";")[0]
    if "=" in server:
        _, _, server = server.partition("=")
    server = server.strip()
    if not server:
        return None
    return server if "://" in server else f"http://{server}"


@dataclass(frozen=True)
class ModelConfig:
    base_url: str
    api_key: str
    name: str
    temperature: float = 0.1
    max_tokens: int = 8192
    timeout: float = 120.0
    context_window: int = 32768
    proxy: str | None = None
    max_retries: int = 2

    def masked(self) -> str:
        if not self.api_key:
            return "<empty>"
        return self.api_key[:6] + "..." + self.api_key[-4:] if len(self.api_key) > 12 else "***"


@dataclass(frozen=True)
class PathsConfig:
    root: Path
    plugins: Path
    profiles: Path
    workspaces: Path
    data: Path
    logs: Path

    def ensure(self) -> None:
        for path in (self.workspaces, self.data, self.logs):
            path.mkdir(parents=True, exist_ok=True)


@dataclass(frozen=True)
class RenderConfig:
    reasoning_lines: int = 8
    show_args: bool = True
    color: bool = True
    log_lines: int = 12


@dataclass(frozen=True)
class AgentConfig:
    max_iterations: int = 50
    recursion_limit: int = 80
    step_retries: int = 3
    turn_retries: int = 3


@dataclass(frozen=True)
class RuntimeConfig:
    model: ModelConfig
    paths: PathsConfig
    render: RenderConfig
    agent: AgentConfig
    raw_env: dict[str, str] = field(default_factory=dict)

    @property
    def db_path(self) -> Path:
        return self.paths.data / "harness.db"

    def workspace(self, run_id: str) -> Path:
        return self.paths.workspaces / run_id


def _int(value: Any, default: int) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _float(value: Any, default: float) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def load(root: Path | None = None) -> RuntimeConfig:
    """Merge .env (deployment) with config.yaml (structure) into one frozen object."""
    base = (root or _resource_root()).resolve()
    env_file = _load_dotenv(base / ".env")
    env = {**env_file, **{k: v for k, v in os.environ.items() if k.startswith("HARNESS_")}}

    def pick(*keys: str) -> str | None:
        for key in keys:
            value = (env.get(key) or env_file.get(key) or os.environ.get(key) or "").strip()
            if value:
                return value
        return None

    config_path = base / "config.yaml"
    if config_path.exists():
        try:
            raw = yaml.safe_load(config_path.read_text(encoding="utf-8-sig")) or {}
        except yaml.YAMLError as exc:
            raise ConfigError(f"invalid config.yaml: {exc}") from exc
    else:
        raw = {}
    if not isinstance(raw, dict):
        raise ConfigError("config.yaml: expected a mapping")

    model_name = env.get("HARNESS_MODEL_NAME", "").strip()
    if not model_name:
        raise ConfigError("HARNESS_MODEL_NAME is required (set it in .env)")
    base_url = env.get("HARNESS_MODEL_BASE_URL", "").strip()
    if not base_url:
        raise ConfigError("HARNESS_MODEL_BASE_URL is required (set it in .env)")

    model = ModelConfig(
        base_url=base_url,
        api_key=env.get("HARNESS_API_KEY", "").strip(),
        name=model_name,
        temperature=_float(env.get("HARNESS_TEMPERATURE"), 0.1),
        max_tokens=_int(env.get("HARNESS_MAX_TOKENS"), 8192),
        timeout=_float(env.get("HARNESS_TIMEOUT"), 120.0),
        context_window=_int(env.get("HARNESS_CONTEXT_WINDOW"), 32768),
        proxy=pick("HARNESS_HTTP_PROXY", "HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy")
        or system_proxy(),
        max_retries=_int(env.get("HARNESS_MAX_RETRIES"), 2),
    )

    raw_paths = raw.get("paths", {}) or {}

    def rel(key: str, default: str) -> Path:
        value = Path(str(raw_paths.get(key, default)))
        return value if value.is_absolute() else base / value

    paths = PathsConfig(
        root=base,
        plugins=rel("plugins", "plugins"),
        profiles=rel("profiles", "profiles"),
        workspaces=rel("workspaces", "workspaces"),
        data=rel("data", "data"),
        logs=rel("logs", "logs"),
    )

    raw_render = raw.get("render", {}) or {}
    render = RenderConfig(
        reasoning_lines=_int(raw_render.get("reasoning_lines"), 8),
        show_args=bool(raw_render.get("show_args", True)),
        color=bool(raw_render.get("color", True)),
        log_lines=_int(raw_render.get("log_lines"), 12),
    )

    raw_agent = raw.get("agent", {}) or {}
    agent = AgentConfig(
        max_iterations=_int(raw_agent.get("max_iterations"), 50),
        recursion_limit=_int(raw_agent.get("recursion_limit"), 80),
        step_retries=_int(raw_agent.get("step_retries"), 3),
        turn_retries=_int(raw_agent.get("turn_retries"), 3),
    )

    return RuntimeConfig(model=model, paths=paths, render=render, agent=agent, raw_env=env)
