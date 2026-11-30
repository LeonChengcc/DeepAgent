"""Plugin contracts: pure data models, no platform imports."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

import yaml

ArgType = Literal["string", "path", "int", "bool"]
_STEP_ID_FORBIDDEN = ":"

_JSON_TYPE = {"string": "string", "path": "string", "int": "integer", "bool": "boolean"}


class ContractError(ValueError):
    """Raised when a plugin file violates its contract."""


def _require(mapping: dict[str, Any], key: str, where: str) -> Any:
    if key not in mapping or mapping[key] in (None, ""):
        raise ContractError(f"{where}: missing required field '{key}'")
    return mapping[key]


def _read_yaml(path: Path) -> dict[str, Any]:
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8-sig"))
    except FileNotFoundError as exc:
        raise ContractError(f"file not found: {path}") from exc
    except yaml.YAMLError as exc:
        raise ContractError(f"invalid YAML in {path}: {exc}") from exc
    if not isinstance(data, dict):
        raise ContractError(f"{path}: expected a mapping at document root")
    return data


@dataclass(frozen=True)
class ToolInput:
    name: str
    type: ArgType = "string"
    required: bool = False
    desc: str = ""
    default: Any = None

    @property
    def json_type(self) -> str:
        return _JSON_TYPE[self.type]


@dataclass(frozen=True)
class ToolSpec:
    id: str
    desc: str
    exe: str
    args: tuple[str, ...] = ()
    inputs: tuple[ToolInput, ...] = ()
    timeout: int = 120
    encoding: str | None = None
    stdin: bool = False
    plugin: str = ""
    source: str = ""

    @property
    def plugin_dir(self) -> Path:
        return Path(self.source).parent.parent if self.source else Path(".")

    def input_map(self) -> dict[str, ToolInput]:
        return {item.name: item for item in self.inputs}

    def json_schema(self) -> dict[str, Any]:
        """Build a flat JSON schema: every declared input is a top-level property."""
        properties: dict[str, Any] = {}
        required: list[str] = []
        for item in self.inputs:
            properties[item.name] = {"type": item.json_type, "description": item.desc}
            if item.default is not None:
                properties[item.name]["default"] = item.default
            if item.required:
                required.append(item.name)
        schema: dict[str, Any] = {
            "type": "object",
            "properties": properties,
            "additionalProperties": False,
        }
        if required:
            schema["required"] = required
        return schema

    def coerce(self, values: dict[str, Any]) -> dict[str, str]:
        """Validate and stringify arguments for the argv template."""
        declared = self.input_map()
        unknown = set(values) - set(declared)
        if unknown:
            raise ContractError(f"tool '{self.id}': unknown arguments {sorted(unknown)}")
        resolved: dict[str, str] = {}
        for name, item in declared.items():
            raw = values.get(name, item.default)
            if raw is None:
                if item.required:
                    raise ContractError(f"tool '{self.id}': missing required argument '{name}'")
                continue
            if item.type == "int":
                try:
                    resolved[name] = str(int(raw))
                except (TypeError, ValueError) as exc:
                    raise ContractError(
                        f"tool '{self.id}': argument '{name}' must be an integer"
                    ) from exc
            elif item.type == "bool":
                resolved[name] = "true" if _as_bool(raw) else "false"
            else:
                resolved[name] = str(raw)
        return resolved


def _as_bool(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.strip().lower() in {"1", "true", "yes", "on"}
    return bool(value)


@dataclass(frozen=True)
class StepSpec:
    id: str
    tool: str
    produces: tuple[str, ...] = ()
    needs: tuple[str, ...] = ()
    optional: bool = False
    args: dict[str, Any] = field(default_factory=dict)
    stage: str = ""


@dataclass(frozen=True)
class WorkflowSpec:
    id: str
    name: str
    steps: tuple[StepSpec, ...]
    plugin: str = ""
    source: str = ""

    @property
    def input_keys(self) -> tuple[str, ...]:
        return tuple(dict.fromkeys(
            value.removeprefix("$inputs.")
            for step in self.steps
            for value in step.args.values()
            if isinstance(value, str) and value.startswith("$inputs.")
        ))

    def step(self, step_id: str) -> StepSpec | None:
        for item in self.steps:
            if item.id == step_id:
                return item
        return None

    @property
    def step_ids(self) -> tuple[str, ...]:
        """Progress counts gate and legacy step IDs; stage operations are repeatable."""
        return tuple(item.id for item in self.steps if not item.stage)


@dataclass(frozen=True)
class PluginManifest:
    id: str
    version: str
    root: Path


@dataclass(frozen=True)
class ReviewRules:
    """Quality gate applied to a draft work order before it is published."""

    goal_min_chars: int = 8
    goal_forbidden: tuple[str, ...] = ("改一下", "优化一下", "弄好", "看看", "随便")
    acceptance_min_items: int = 1
    acceptance_min_chars: int = 4
    acceptance_markers: tuple[str, ...] = ()
    require_inputs: bool = True
    input_suffixes: tuple[str, ...] = (".arxml", ".xml")
    require_goal_mentions_input: bool = True
    ask_hint: str = ""


@dataclass(frozen=True)
class AgentProfile:
    id: str
    prompt: str
    state: str = "conversation"
    workflow: str | None = None
    skills: tuple[str, ...] = ()
    tools: tuple[str, ...] = ()
    permissions: tuple[dict[str, Any], ...] = ()
    model: str | None = None


@dataclass(frozen=True)
class ProfileSpec:
    id: str
    agents: dict[str, AgentProfile]
    source: str = ""
    review: ReviewRules | None = None
    scenarios: tuple[str, ...] = ()

    def agent(self, role: str) -> AgentProfile:
        try:
            return self.agents[role]
        except KeyError as exc:
            raise ContractError(
                f"profile '{self.id}': no agent named '{role}' (have {sorted(self.agents)})"
            ) from exc


@dataclass
class Event:
    seq: int
    ts: str
    type: str
    agent: str
    payload: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {"seq": self.seq, "ts": self.ts, "type": self.type, "agent": self.agent, **self.payload}

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), ensure_ascii=False)


# ---------------------------------------------------------------- loaders


def load_tool(path: Path, plugin: str) -> ToolSpec:
    raw = _read_yaml(path)
    where = f"{plugin}/tools/{path.name}"
    tool_id = str(_require(raw, "id", where))
    if tool_id != path.stem:
        raise ContractError(f"{where}: id '{tool_id}' must match file name '{path.stem}'")
    if _STEP_ID_FORBIDDEN in tool_id:
        raise ContractError(f"{where}: id must not contain ':'")

    inputs: list[ToolInput] = []
    raw_inputs = raw.get("inputs", {}) or {}
    if not isinstance(raw_inputs, dict):
        raise ContractError(f"{where}: 'inputs' must be a mapping")
    for name, spec in raw_inputs.items():
        spec = spec or {}
        kind = str(spec.get("type", "string"))
        if kind not in _JSON_TYPE:
            raise ContractError(f"{where}: input '{name}' has unknown type '{kind}'")
        inputs.append(
            ToolInput(
                name=name,
                type=kind,  # type: ignore[arg-type]
                required=bool(spec.get("required", False)),
                desc=str(spec.get("desc", "")),
                default=spec.get("default"),
            )
        )

    args = raw.get("args", []) or []
    if not isinstance(args, list):
        raise ContractError(f"{where}: 'args' must be a list")
    known = {item.name for item in inputs}
    for template in args:
        for token, field_name, _, _ in _format_fields(str(template)):
            if field_name and field_name not in known:
                raise ContractError(f"{where}: args reference undeclared input '{field_name}'")

    return ToolSpec(
        id=tool_id,
        desc=str(_require(raw, "desc", where)),
        exe=str(_require(raw, "exe", where)),
        args=tuple(str(item) for item in args),
        inputs=tuple(inputs),
        timeout=int(raw.get("timeout", 120)),
        encoding=raw.get("encoding"),
        stdin=bool(raw.get("stdin", False)),
        plugin=plugin,
        source=str(path),
    )


def _format_fields(template: str):
    import string

    return string.Formatter().parse(template)


def load_workflow(path: Path, plugin: str) -> WorkflowSpec:
    raw = _read_yaml(path)
    where = f"{plugin}/workflows/{path.name}"
    workflow_id = str(_require(raw, "id", where))
    if workflow_id != path.stem:
        raise ContractError(f"{where}: id '{workflow_id}' must match file name '{path.stem}'")
    raw_steps = _require(raw, "steps", where)
    if not isinstance(raw_steps, list) or not raw_steps:
        raise ContractError(f"{where}: 'steps' must be a non-empty list")

    steps: list[StepSpec] = []
    seen: set[str] = set()
    for index, item in enumerate(raw_steps):
        item_where = f"{where} step[{index}]"
        if not isinstance(item, dict):
            raise ContractError(f"{item_where}: expected a mapping")
        step_id = str(_require(item, "id", item_where))
        if step_id in seen:
            raise ContractError(f"{item_where}: duplicate step id '{step_id}'")
        seen.add(step_id)
        produces = item.get("produces", []) or []
        if isinstance(produces, str):
            produces = [produces]
        raw_args = item.get("args", {}) or {}
        if not isinstance(raw_args, dict):
            raise ContractError(f"{item_where}: 'args' must be a mapping of input -> fixed value")
        steps.append(
            StepSpec(
                id=step_id,
                tool=str(_require(item, "tool", item_where)),
                produces=tuple(str(p) for p in produces),
                needs=tuple(str(n) for n in (item.get("needs", []) or [])),
                optional=bool(item.get("optional", False)),
                args={str(k): v for k, v in raw_args.items()},
                stage=str(item.get("stage", "")),
            )
        )

    gates = {step.id for step in steps if not step.stage}
    for step in steps:
        if step.stage and step.stage not in gates:
            raise ContractError(f"{where}: operation '{step.id}' references unknown stage '{step.stage}'")
        for need in step.needs:
            if need not in seen:
                raise ContractError(f"{where}: step '{step.id}' needs unknown step '{need}'")
            if need == step.id:
                raise ContractError(f"{where}: step '{step.id}' cannot need itself")

    return WorkflowSpec(
        id=workflow_id,
        name=str(raw.get("name", workflow_id)),
        steps=tuple(steps),
        plugin=plugin,
        source=str(path),
    )


def load_profile(path: Path) -> ProfileSpec:
    raw = _read_yaml(path)
    where = f"profiles/{path.name}"
    profile_id = str(_require(raw, "id", where))
    raw_agents = _require(raw, "agents", where)
    if not isinstance(raw_agents, dict) or not raw_agents:
        raise ContractError(f"{where}: 'agents' must be a non-empty mapping")

    agents: dict[str, AgentProfile] = {}
    for role, spec in raw_agents.items():
        spec = spec or {}
        agent_where = f"{where} agent '{role}'"
        state = str(spec.get("state", "conversation"))
        if state not in {"conversation", "workorder"}:
            raise ContractError(f"{agent_where}: state must be conversation|workorder")
        agents[role] = AgentProfile(
            id=role,
            prompt=str(_require(spec, "prompt", agent_where)),
            state=state,
            workflow=spec.get("workflow"),
            skills=tuple(str(s) for s in (spec.get("skills", []) or [])),
            tools=tuple(str(s) for s in (spec.get("tools", []) or [])),
            permissions=tuple(spec.get("permissions", []) or ()),
            model=spec.get("model"),
        )
    return ProfileSpec(
        id=profile_id,
        agents=agents,
        review=_load_review(raw["review"], where) if "review" in raw else None,
        scenarios=tuple(raw.get("scenarios", ())),
        source=str(path),
    )


def _load_review(raw: dict[str, Any], where: str) -> ReviewRules:
    """Profile-level review rules; every field is optional and falls back to defaults."""
    if not isinstance(raw, dict):
        raise ContractError(f"{where}: 'review' must be a mapping")
    defaults = ReviewRules()

    def names(key: str, fallback: tuple[str, ...]) -> tuple[str, ...]:
        value = raw.get(key)
        if value is None:
            return fallback
        if isinstance(value, str):
            return (value,)
        if not isinstance(value, list):
            raise ContractError(f"{where}: review.{key} must be a list")
        return tuple(str(item) for item in value)

    def flag(key: str, fallback: bool) -> bool:
        value = raw.get(key)
        return fallback if value is None else bool(value)

    def number(key: str, fallback: int) -> int:
        value = raw.get(key)
        if value is None:
            return fallback
        try:
            return int(value)
        except (TypeError, ValueError) as exc:
            raise ContractError(f"{where}: review.{key} must be an integer") from exc

    return ReviewRules(
        goal_min_chars=number("goal_min_chars", defaults.goal_min_chars),
        goal_forbidden=names("goal_forbidden", defaults.goal_forbidden),
        acceptance_min_items=number("acceptance_min_items", defaults.acceptance_min_items),
        acceptance_min_chars=number("acceptance_min_chars", defaults.acceptance_min_chars),
        acceptance_markers=names("acceptance_markers", ()),
        require_inputs=flag("require_inputs", defaults.require_inputs),
        input_suffixes=names("input_suffixes", defaults.input_suffixes),
        require_goal_mentions_input=flag(
            "require_goal_mentions_input", defaults.require_goal_mentions_input
        ),
        ask_hint=str(raw.get("ask_hint", "")),
    )


def load_manifest(path: Path) -> PluginManifest:
    raw = _read_yaml(path)
    where = f"{path.parent.name}/plugin.yaml"
    return PluginManifest(
        id=str(_require(raw, "id", where)),
        version=str(_require(raw, "version", where)),
        root=path.parent,
    )
