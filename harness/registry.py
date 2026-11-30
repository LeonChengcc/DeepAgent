"""Scan plugin directories into a registry; resolve "plugin:resource" references."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from . import contracts
from .contracts import (
    AgentProfile,
    ContractError,
    PluginManifest,
    ProfileSpec,
    StepSpec,
    ToolSpec,
    WorkflowSpec,
)


@dataclass(frozen=True)
class SkillRef:
    plugin: str
    name: str
    path: Path

    @property
    def ref(self) -> str:
        return f"{self.plugin}:{self.name}"


@dataclass(frozen=True)
class PromptRef:
    plugin: str
    name: str
    path: Path

    def read(self) -> str:
        return self.path.read_text(encoding="utf-8-sig")


@dataclass
class Registry:
    plugins: dict[str, PluginManifest] = field(default_factory=dict)
    tools: dict[str, dict[str, ToolSpec]] = field(default_factory=dict)
    workflows: dict[str, dict[str, WorkflowSpec]] = field(default_factory=dict)
    skills: dict[str, dict[str, SkillRef]] = field(default_factory=dict)
    prompts: dict[str, dict[str, PromptRef]] = field(default_factory=dict)
    profiles: dict[str, ProfileSpec] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)

    # ------------------------------------------------------------ lookups

    def tool(self, ref: str) -> ToolSpec:
        plugin, name = _split(ref, "tool")
        try:
            return self.tools[plugin][name]
        except KeyError as exc:
            raise ContractError(f"unknown tool reference '{ref}'") from exc

    def workflow(self, ref: str) -> WorkflowSpec:
        plugin, name = _split(ref, "workflow")
        try:
            return self.workflows[plugin][name]
        except KeyError as exc:
            raise ContractError(f"unknown workflow reference '{ref}'") from exc

    def skill(self, ref: str) -> SkillRef:
        plugin, name = _split(ref, "skill")
        try:
            return self.skills[plugin][name]
        except KeyError as exc:
            raise ContractError(f"unknown skill reference '{ref}'") from exc

    def prompt(self, ref: str) -> PromptRef:
        plugin, name = _split(ref, "prompt")
        try:
            return self.prompts[plugin][name]
        except KeyError as exc:
            raise ContractError(f"unknown prompt reference '{ref}'") from exc

    def profile(self, name: str) -> ProfileSpec:
        try:
            return self.profiles[name]
        except KeyError as exc:
            raise ContractError(
                f"unknown profile '{name}' (have {sorted(self.profiles)})"
            ) from exc

    def step_tools(self, workflow: WorkflowSpec) -> dict[str, ToolSpec]:
        """Map step id -> tool spec for a workflow."""
        result: dict[str, ToolSpec] = {}
        for step in workflow.steps:
            result[step.id] = self.tool(f"{workflow.plugin}:{step.tool}")
        return result

    def validate_profile(self, profile: ProfileSpec) -> list[str]:
        """Return every unresolved reference in a profile, instead of failing on the first."""
        from .tools import BUILTIN_TOOLS

        problems: list[str] = []
        for role, agent in profile.agents.items():
            for kind, refs, resolver in (
                ("tool", agent.tools, self.tools),
                ("skill", agent.skills, self.skills),
                ("prompt", (agent.prompt,), self.prompts),
            ):
                for ref in refs:
                    name = str(ref).partition(":")[2]
                    if kind == "tool" and name in BUILTIN_TOOLS:
                        continue
                    plugin = str(ref).partition(":")[0]
                    if not plugin or plugin not in resolver or name not in resolver[plugin]:
                        problems.append(f"{profile.id}/{role}: unresolved {kind} '{ref}'")
            if agent.workflow:
                plugin, _, name = agent.workflow.partition(":")
                workflow = self.workflows.get(plugin, {}).get(name)
                if workflow is None:
                    problems.append(f"{profile.id}/{role}: unresolved workflow '{agent.workflow}'")
                    continue
                for step in workflow.steps:
                    if step.tool not in self.tools.get(workflow.plugin, {}):
                        problems.append(
                            f"{profile.id}/{role}: workflow '{workflow.id}' step "
                            f"'{step.id}' references unknown tool '{step.tool}'"
                        )
        return problems


def _split(ref: str, kind: str) -> tuple[str, str]:
    plugin, sep, name = str(ref).partition(":")
    if not sep or not plugin or not name:
        raise ContractError(f"{kind} reference must look like 'plugin:name', got '{ref}'")
    return plugin, name


def scan(plugins_dir: Path, profiles_dir: Path) -> Registry:
    """Walk plugins/ and profiles/ and build a registry. Contract errors are collected."""
    registry = Registry()
    if not plugins_dir.exists():
        raise ContractError(f"plugins directory not found: {plugins_dir}")

    for plugin_root in sorted(p for p in plugins_dir.iterdir() if p.is_dir()):
        manifest_path = plugin_root / "plugin.yaml"
        if not manifest_path.exists():
            registry.warnings.append(f"skip '{plugin_root.name}': no plugin.yaml")
            continue
        try:
            manifest = contracts.load_manifest(manifest_path)
        except ContractError as exc:
            registry.warnings.append(f"skip '{plugin_root.name}': {exc}")
            continue
        if manifest.id != plugin_root.name:
            registry.warnings.append(
                f"plugin '{plugin_root.name}': manifest id '{manifest.id}' differs from directory"
            )
        if manifest.id in registry.plugins:
            registry.warnings.append(
                f"duplicate plugin id '{manifest.id}': keeping {registry.plugins[manifest.id].root}"
            )
            continue
        registry.plugins[manifest.id] = manifest
        registry.tools[manifest.id] = {}
        registry.workflows[manifest.id] = {}
        registry.skills[manifest.id] = {}
        registry.prompts[manifest.id] = {}

        for path in sorted((plugin_root / "tools").glob("*.yaml")):
            try:
                spec = contracts.load_tool(path, manifest.id)
            except ContractError as exc:
                registry.warnings.append(f"{manifest.id}: {exc}")
                continue
            if spec.id in registry.tools[manifest.id]:
                registry.warnings.append(f"{manifest.id}: duplicate tool '{spec.id}'")
                continue
            registry.tools[manifest.id][spec.id] = spec

        for path in sorted((plugin_root / "workflows").glob("*.yaml")):
            try:
                workflow = contracts.load_workflow(path, manifest.id)
            except ContractError as exc:
                registry.warnings.append(f"{manifest.id}: {exc}")
                continue
            registry.workflows[manifest.id][workflow.id] = workflow

        skills_root = plugin_root / "skills"
        if skills_root.exists():
            for skill_dir in sorted(p for p in skills_root.iterdir() if p.is_dir()):
                skill_file = skill_dir / "SKILL.md"
                if not skill_file.exists():
                    registry.warnings.append(f"{manifest.id}: '{skill_dir.name}' has no SKILL.md")
                    continue
                registry.skills[manifest.id][skill_dir.name] = SkillRef(
                    plugin=manifest.id, name=skill_dir.name, path=skill_file
                )

        for path in sorted((plugin_root / "prompts").glob("*.md")):
            registry.prompts[manifest.id][path.stem] = PromptRef(
                plugin=manifest.id, name=path.stem, path=path
            )

    if profiles_dir.exists():
        for path in sorted(profiles_dir.glob("*.yaml")):
            try:
                profile = contracts.load_profile(path)
            except ContractError as exc:
                registry.warnings.append(f"profiles: {exc}")
                continue
            registry.profiles[profile.id] = profile

    return registry


def resolve_agent(registry: Registry, profile_id: str, role: str) -> tuple[AgentProfile, ProfileSpec]:
    profile = registry.profile(profile_id)
    return profile.agent(role), profile


def step_tool_map(registry: Registry, workflow: WorkflowSpec) -> dict[str, ToolSpec]:
    return registry.step_tools(workflow)


def ordered_steps(workflow: WorkflowSpec) -> list[StepSpec]:
    """Topologically order steps by `needs`, preserving declaration order otherwise."""
    done: list[StepSpec] = []
    placed: set[str] = set()
    pending = list(workflow.steps)
    guard = 0
    while pending:
        guard += 1
        if guard > len(workflow.steps) + 1:
            raise ContractError(f"workflow '{workflow.id}': cyclic 'needs' graph")
        progressed = False
        for step in list(pending):
            if all(need in placed for need in step.needs):
                done.append(step)
                placed.add(step.id)
                pending.remove(step)
                progressed = True
        if not progressed:
            raise ContractError(
                f"workflow '{workflow.id}': cyclic 'needs' among {[s.id for s in pending]}"
            )
    return done
