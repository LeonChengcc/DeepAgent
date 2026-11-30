"""The only module allowed to import deepagents; everything else stays framework-agnostic."""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Sequence

import httpx
from langchain_openai import ChatOpenAI

from .contracts import ContractError


@dataclass
class AgentBuild:
    """Everything the graph needs, assembled from data only."""

    model: Any
    tools: list[Any]
    visible: Callable[[], Sequence[str]]
    state_schema: type
    system_prompt: str
    workspace: Path
    skills: tuple[str, ...] = ()
    name: str = "harness-agent"


class RetryingTransport(httpx.BaseTransport):
    """Retry transport-level failures: this egress path drops TLS handshakes."""

    def __init__(self, inner: httpx.BaseTransport, attempts: int = 10, backoff: float = 0.4) -> None:
        self._inner = inner
        self._attempts = attempts
        self._backoff = backoff

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        last: Exception | None = None
        for attempt in range(self._attempts):
            try:
                return self._inner.handle_request(request)
            except (httpx.TransportError, OSError) as exc:
                last = exc
                time.sleep(min(self._backoff * (2**attempt), 8.0))
        assert last is not None
        raise last

    def close(self) -> None:
        self._inner.close()


class AsyncRetryingTransport(httpx.AsyncBaseTransport):
    """Async counterpart of RetryingTransport."""

    def __init__(self, inner: httpx.AsyncBaseTransport, attempts: int = 10, backoff: float = 0.4) -> None:
        self._inner = inner
        self._attempts = attempts
        self._backoff = backoff

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        last: Exception | None = None
        for attempt in range(self._attempts):
            try:
                return await self._inner.handle_async_request(request)
            except (httpx.TransportError, OSError) as exc:
                last = exc
                await asyncio.sleep(min(self._backoff * (2**attempt), 8.0))
        assert last is not None
        raise last

    async def aclose(self) -> None:
        await self._inner.aclose()


def build_model(
    *,
    name: str,
    base_url: str,
    api_key: str,
    temperature: float = 0.1,
    max_tokens: int = 8192,
    timeout: float = 120.0,
    proxy: str | None = None,
    max_retries: int = 2,
    attempts: int = 10,
) -> ChatOpenAI:
    """OpenAI-compatible chat model with a retrying, optionally proxied transport."""
    kwargs: dict[str, Any] = {
        "model": name,
        "base_url": base_url,
        "api_key": api_key,
        "temperature": temperature,
        "max_tokens": max_tokens,
        "timeout": timeout,
        "max_retries": max_retries,
        "streaming": True,
        # Neutralise the transport langchain installs for TCP keepalive; it disables
        # httpx proxy auto-detection, which this deployment depends on.
        "http_socket_options": (),
    }
    sync_client = httpx.Client(
        transport=RetryingTransport(httpx.HTTPTransport(proxy=proxy), attempts=attempts),
        timeout=timeout,
        trust_env=False,
    )
    async_client = httpx.AsyncClient(
        transport=AsyncRetryingTransport(httpx.AsyncHTTPTransport(proxy=proxy), attempts=attempts),
        timeout=timeout,
        trust_env=False,
    )
    kwargs["http_client"] = sync_client
    kwargs["http_async_client"] = async_client
    return ChatOpenAI(**kwargs)


def make_middleware(visible: Callable[[], Sequence[str]]) -> Any:
    """Build the tool-visibility middleware; the visible set is recomputed every call."""

    from langchain.agents.middleware import AgentMiddleware

    class ToolVisibility(AgentMiddleware):  # type: ignore[misc]
        """Expose only the tools the constraint layer currently allows."""

        def _filtered(self, request: Any) -> Any:
            names = set(visible())
            tools = [item for item in request.tools if getattr(item, "name", None) in names]
            return request.override(tools=tools)

        def wrap_model_call(self, request: Any, handler: Callable[[Any], Any]) -> Any:
            return handler(self._filtered(request))

        async def awrap_model_call(self, request: Any, handler: Callable[[Any], Any]) -> Any:
            return await handler(self._filtered(request))

    return ToolVisibility()


def compile_agent(build: AgentBuild, checkpointer: Any = None) -> Any:
    """Create the DeepAgent graph. This is the single deepagents coupling point."""
    from deepagents import create_deep_agent
    from deepagents.backends import FilesystemBackend

    backend = FilesystemBackend(root_dir=str(build.workspace), virtual_mode=True)
    return create_deep_agent(
        model=build.model,
        tools=build.tools,
        system_prompt=build.system_prompt,
        state_schema=build.state_schema,
        backend=backend,
        skills=list(build.skills) or None,
        middleware=[make_middleware(build.visible)],
        checkpointer=checkpointer,
        name=build.name,
    )


def stage_skills(skill_dirs: Sequence[Path], workspace: Path) -> tuple[str, ...]:
    """Copy referenced skill folders into the run workspace; return backend sources."""
    if not skill_dirs:
        return ()
    target_root = workspace / "skills"
    target_root.mkdir(parents=True, exist_ok=True)
    for source in skill_dirs:
        if not source.exists():
            raise ContractError(f"skill directory not found: {source}")
        destination = target_root / source.name
        destination.mkdir(parents=True, exist_ok=True)
        for file in source.rglob("*"):
            if file.is_file():
                out = destination / file.relative_to(source)
                out.parent.mkdir(parents=True, exist_ok=True)
                out.write_bytes(file.read_bytes())
    return ("skills/",)


def build_agent(
    *,
    model_spec: Any,
    registry: Any,
    agent: Any,
    workspace: Path,
    tools: list[Any],
    visible: Callable[[], Sequence[str]],
    system_prompt: str,
    state_schema: type,
    cache: dict[str, Any] | None = None,
    checkpointer: Any = None,
) -> Any:
    """Assemble an AgentBuild from registry data; no business knowledge here."""
    cache = cache if cache is not None else {}
    model = cache.get("model")
    if model is None:
        model = build_model(
            name=model_spec.name,
            base_url=model_spec.base_url,
            api_key=model_spec.api_key,
            temperature=model_spec.temperature,
            max_tokens=model_spec.max_tokens,
            timeout=model_spec.timeout,
            proxy=model_spec.proxy,
            max_retries=model_spec.max_retries,
        )
        cache["model"] = model

    sources = stage_skills([registry.skill(ref).path.parent for ref in agent.skills], workspace)
    build = AgentBuild(
        model=model,
        tools=tools,
        visible=visible,
        state_schema=state_schema,
        system_prompt=system_prompt,
        workspace=workspace,
        skills=sources,
        name=f"harness-{agent.id}",
    )
    return compile_agent(build, checkpointer=checkpointer)
