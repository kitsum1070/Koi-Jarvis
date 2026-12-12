"""Operator loader — load operator manifests from TOML files."""

from __future__ import annotations

from pathlib import Path

from openjarvis.operators.types import OperatorLimits, OperatorManifest

try:
    import tomllib
except ModuleNotFoundError:
    import tomli as tomllib  # type: ignore[no-redef]


def load_operator(path: str | Path) -> OperatorManifest:
    """Load an operator manifest from a TOML file.

    Supports inline ``system_prompt`` or external ``system_prompt_path``
    (resolved relative to the TOML file), a ``required_capabilities``
    allow-list and an optional ``[operator.limits]`` table.
    """
    path = Path(path)
    with open(path, "rb") as fh:
        data = tomllib.load(fh)

    op_data = data.get("operator", {})

    # Resolve schedule sub-table
    schedule = op_data.get("schedule", {})
    schedule_type = schedule.get("type", op_data.get("schedule_type", "interval"))
    schedule_value = schedule.get("value", op_data.get("schedule_value", "300"))
    schedule_timezone = schedule.get("timezone", op_data.get("timezone", "")) or ""
    if not isinstance(schedule_timezone, str):
        raise ValueError(f"{path.name}: schedule timezone must be a string")
    schedule_timezone = schedule_timezone.strip()
    if schedule_timezone:
        from openjarvis.scheduler.timezones import is_valid_timezone

        if not is_valid_timezone(schedule_timezone):
            raise ValueError(
                f"{path.name}: unknown time zone {schedule_timezone!r}; "
                "use an IANA name such as 'Europe/London'"
            )

    # Resolve agent sub-table
    agent_data = op_data.get("agent", {})
    tools = agent_data.get("tools", op_data.get("tools", []))
    max_turns = agent_data.get("max_turns", op_data.get("max_turns", 20))
    temperature = agent_data.get("temperature", op_data.get("temperature", 0.3))
    system_prompt = agent_data.get("system_prompt", op_data.get("system_prompt", ""))
    system_prompt_path = agent_data.get(
        "system_prompt_path",
        op_data.get("system_prompt_path", ""),
    )

    # Load external system prompt if specified and inline is empty
    if not system_prompt and system_prompt_path:
        prompt_path = Path(system_prompt_path)
        if not prompt_path.is_absolute():
            prompt_path = path.parent / prompt_path
        if prompt_path.exists():
            system_prompt = prompt_path.read_text(encoding="utf-8")

    required_capabilities = op_data.get("required_capabilities", [])
    if not isinstance(required_capabilities, list) or not all(
        isinstance(cap, str) and cap.strip() for cap in required_capabilities
    ):
        raise ValueError(
            f"{path.name}: required_capabilities must be a list of capability strings"
        )

    metrics = op_data.get("metrics", [])
    if not isinstance(metrics, list) or not all(
        isinstance(name, str) and name.strip() for name in metrics
    ):
        raise ValueError(f"{path.name}: metrics must be a list of names")

    limits_data = op_data.get("limits", {})
    if not isinstance(limits_data, dict):
        raise ValueError(f"{path.name}: [operator.limits] must be a table")

    return OperatorManifest(
        id=op_data.get("id", path.stem),
        name=op_data.get("name", path.stem),
        version=op_data.get("version", "0.1.0"),
        description=op_data.get("description", ""),
        author=op_data.get("author", ""),
        tools=tools,
        system_prompt=system_prompt,
        system_prompt_path=system_prompt_path,
        max_turns=max_turns,
        temperature=temperature,
        schedule_type=schedule_type,
        schedule_value=str(schedule_value),
        schedule_timezone=schedule_timezone,
        metrics=[name.strip() for name in metrics],
        required_capabilities=[cap.strip() for cap in required_capabilities],
        limits=OperatorLimits.from_dict(limits_data),
        settings=op_data.get("settings", {}),
        metadata=op_data.get("metadata", {}),
    )


__all__ = ["load_operator"]
