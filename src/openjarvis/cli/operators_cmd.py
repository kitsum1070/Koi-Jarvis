"""``jarvis operators`` — operator lifecycle management commands."""

from __future__ import annotations

import json
import re
import shutil
import time
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Optional

import click
from rich.console import Console
from rich.table import Table


def _builtin_operators_dir() -> Path:
    """Return the path to built-in operator manifests shipped with the package."""
    return Path(__file__).resolve().parents[1] / "operators" / "data"


@click.group()
def operators() -> None:
    """Manage operators (agents that run on a schedule)."""


@operators.command("list")
def list_operators() -> None:
    """List all discovered operators and their status."""
    console = Console(stderr=True)
    try:
        from openjarvis.core.config import DEFAULT_CONFIG_DIR, load_config
        from openjarvis.operators.loader import load_operator

        config = load_config()
        manifests_dir = (
            Path(config.operators.manifests_dir).expanduser()
            if hasattr(config, "operators")
            else (DEFAULT_CONFIG_DIR / "operators")
        )

        # Also check project-local operators/ directory
        project_dirs = [manifests_dir]
        local_ops = _builtin_operators_dir()
        if local_ops.is_dir():
            project_dirs.append(local_ops)

        found = []
        for d in project_dirs:
            if not d.is_dir():
                continue
            for toml_path in sorted(d.glob("*.toml")):
                try:
                    m = load_operator(toml_path)
                    found.append(m)
                except Exception:
                    pass

        if not found:
            console.print("[dim]No operators discovered.[/dim]")
            console.print(
                f"[dim]Place TOML manifests in {manifests_dir} or ./operators/[/dim]"
            )
            return

        table = Table(title="Operators")
        table.add_column("ID", style="cyan")
        table.add_column("Name", style="green")
        table.add_column("Schedule", style="yellow")
        table.add_column("Tools", style="magenta")
        table.add_column("Version", style="dim")

        for m in found:
            sched = f"{m.schedule_type}:{m.schedule_value}"
            tools = ", ".join(m.tools[:3])
            if len(m.tools) > 3:
                tools += f" (+{len(m.tools) - 3})"
            table.add_row(m.id, m.name, sched, tools, m.version)

        console.print(table)
    except Exception as exc:
        console.print(f"[red]Error: {exc}[/red]")


@operators.command()
@click.argument("operator_id")
def info(operator_id: str) -> None:
    """Show detailed info about an operator."""
    console = Console(stderr=True)
    try:
        manifest = _find_manifest(operator_id)
        if manifest is None:
            console.print(f"[red]Operator not found: {operator_id}[/red]")
            return

        console.print(f"[bold cyan]{manifest.name}[/bold cyan] ({manifest.id})")
        console.print(f"  Version: {manifest.version}")
        console.print(f"  Author: {manifest.author or 'unknown'}")
        console.print(f"  Description: {manifest.description}")
        sched = f"{manifest.schedule_type} = {manifest.schedule_value}"
        console.print(f"  Schedule: {sched}")
        console.print(f"  Tools: {', '.join(manifest.tools) or 'none'}")
        console.print(f"  Max turns: {manifest.max_turns}")
        console.print(f"  Temperature: {manifest.temperature}")
        if manifest.metrics:
            console.print(f"  Metrics: {', '.join(manifest.metrics)}")
        caps = ", ".join(manifest.required_capabilities) or "unrestricted"
        console.print(f"  Required capabilities: {caps}")
        limits = manifest.limits.to_dict()
        declared = {k: v for k, v in limits.items() if v is not None}
        if declared:
            text = ", ".join(f"{k}={v}" for k, v in declared.items())
            console.print(f"  Limits: {text}")
        if manifest.system_prompt:
            preview = manifest.system_prompt[:200].replace("\n", " ")
            console.print(f"  System prompt: {preview}...")
    except Exception as exc:
        console.print(f"[red]Error: {exc}[/red]")


@operators.command()
@click.argument("operator_id")
def activate(operator_id: str) -> None:
    """Activate an operator (creates a scheduler task)."""
    console = Console(stderr=True)
    try:
        system, manager = _build_system_with_operators()
        task_id = manager.activate(operator_id)
        msg = f"Activated operator {operator_id} (task: {task_id})"
        console.print(f"[green]{msg}[/green]")
        manifest = manager.get_manifest(operator_id)
        if manifest is not None and manifest.schedule_type == "cron":
            zone = manager.schedule_timezone(operator_id)
            console.print(f"  Cron times are in {zone}.")
        if not system.config.scheduler.enabled:
            console.print(
                "[yellow]Ticks run only while a scheduler process is up: set "
                "\\[scheduler] enabled = true and run `jarvis serve`, or run "
                "`jarvis scheduler start`.[/yellow]"
            )
    except Exception as exc:
        console.print(f"[red]Error: {exc}[/red]")


@operators.command()
@click.argument("operator_id")
def deactivate(operator_id: str) -> None:
    """Deactivate an operator (cancels its scheduler task)."""
    console = Console(stderr=True)
    try:
        system, manager = _build_system_with_operators()
        manager.deactivate(operator_id)
        console.print(f"[yellow]Deactivated operator {operator_id}[/yellow]")
    except Exception as exc:
        console.print(f"[red]Error: {exc}[/red]")


@operators.command()
@click.argument("operator_id")
def pause(operator_id: str) -> None:
    """Pause an active operator."""
    console = Console(stderr=True)
    try:
        system, manager = _build_system_with_operators()
        manager.pause(operator_id)
        console.print(f"[yellow]Paused operator {operator_id}[/yellow]")
    except Exception as exc:
        console.print(f"[red]Error: {exc}[/red]")


@operators.command()
@click.argument("operator_id")
def resume(operator_id: str) -> None:
    """Resume a paused operator."""
    console = Console(stderr=True)
    try:
        system, manager = _build_system_with_operators()
        manager.resume(operator_id)
        console.print(f"[green]Resumed operator {operator_id}[/green]")
    except Exception as exc:
        console.print(f"[red]Error: {exc}[/red]")


@operators.command("run")
@click.argument("operator_id")
def run_once(operator_id: str) -> None:
    """Execute a single tick of an operator immediately (for testing)."""
    console = Console(stderr=True)
    try:
        system, manager = _build_system_with_operators()
        console.print(f"[dim]Running operator {operator_id}...[/dim]")
        result = manager.run_once(operator_id)
        console.print(f"\n[bold]Result:[/bold]\n{result}")
    except Exception as exc:
        console.print(f"[red]Error: {exc}[/red]")


@operators.command()
@click.argument("operator_id")
@click.option("-n", "--lines", default=10, help="Number of log entries to show.")
def logs(operator_id: str, lines: int) -> None:
    """Show execution logs for an operator."""
    console = Console(stderr=True)
    try:
        from openjarvis.core.config import load_config
        from openjarvis.scheduler.store import SchedulerStore

        config = load_config()
        db_path = config.scheduler.db_path
        if not db_path:
            from openjarvis.core.config import DEFAULT_CONFIG_DIR

            db_path = str(DEFAULT_CONFIG_DIR / "scheduler.db")

        store = SchedulerStore(db_path=db_path)
        task_id = f"operator:{operator_id}"
        runs = store.get_run_logs(task_id, limit=lines)

        if not runs:
            console.print(f"[dim]No logs found for operator {operator_id}[/dim]")
            return

        table = Table(title=f"Logs for {operator_id}")
        table.add_column("Started", style="dim")
        table.add_column("Finished", style="dim")
        table.add_column("Success", style="green")
        table.add_column("Result", style="cyan", max_width=60)

        for run in runs:
            success = "[green]yes[/green]" if run.get("success") else "[red]no[/red]"
            result_text = run.get("result", "")[:60]
            table.add_row(
                run.get("started_at", ""),
                run.get("finished_at", ""),
                success,
                result_text,
            )
        console.print(table)
    except Exception as exc:
        console.print(f"[red]Error: {exc}[/red]")


@operators.command("status")
@click.option(
    "--since",
    default="24h",
    show_default=True,
    help="Metrics window, for example 30m, 24h, 7d or all.",
)
def status_cmd(since: str) -> None:
    """Show operator state with a compact metrics summary."""
    console = Console(stderr=True)
    try:
        since_ts = _parse_since(since)
        manager = _metrics_manager()
        if not manager.manifests:
            console.print("[dim]No operators discovered.[/dim]")
            return
        tasks = _scheduler_tasks()

        table = Table(title=f"Operator status (metrics: last {since})")
        table.add_column("ID", style="cyan")
        table.add_column("State", style="yellow")
        table.add_column("Schedule", style="white")
        table.add_column("Last run", style="dim")
        table.add_column("Runs", justify="right")
        table.add_column("OK/Fail/Limited", justify="right")
        table.add_column("Avg time", justify="right")
        table.add_column("Tokens", justify="right")

        for op_id, manifest in sorted(manager.manifests.items()):
            task = tasks.get(f"operator:{op_id}", {})
            metrics = manager.collect_metrics(op_id, since=since_ts)
            limited = metrics["rate_limited"] + metrics["inference_limited"]
            table.add_row(
                op_id,
                task.get("status", "registered"),
                f"{manifest.schedule_type}:{manifest.schedule_value}",
                _format_ts(metrics["last_run_at"]),
                str(metrics["runs"]),
                f"{metrics['successes']}/{metrics['failures']}/{limited}",
                f"{metrics['avg_duration_seconds']:.1f}s",
                f"{metrics['total_tokens']:,}",
            )
        console.print(table)
    except Exception as exc:
        console.print(f"[red]Error: {exc}[/red]")


@operators.command("metrics")
@click.argument("operator_id")
@click.option(
    "--since",
    default="7d",
    show_default=True,
    help="Metrics window, for example 30m, 24h, 7d or all.",
)
@click.option("--json", "as_json", is_flag=True, help="Print the metrics as JSON.")
def metrics_cmd(operator_id: str, since: str, as_json: bool) -> None:
    """Show per-operator metrics, including custom counters."""
    console = Console(stderr=True)
    try:
        since_ts = _parse_since(since)
        manager = _metrics_manager()
        if manager.get_manifest(operator_id) is None:
            console.print(f"[red]Operator not found: {operator_id}[/red]")
            return
        metrics = manager.collect_metrics(operator_id, since=since_ts)
        if as_json:
            click.echo(json.dumps(metrics, indent=2))
            return

        table = Table(title=f"Metrics for {operator_id} (last {since})")
        table.add_column("Metric", style="cyan")
        table.add_column("Value", justify="right")
        rows = [
            ("Runs", str(metrics["runs"])),
            ("Successes", str(metrics["successes"])),
            ("Failures", str(metrics["failures"])),
            ("Skipped (rate limited)", str(metrics["rate_limited"])),
            ("Stopped (inference limit)", str(metrics["inference_limited"])),
            ("Success rate", f"{metrics['success_rate'] * 100:.0f}%"),
            ("Total duration", f"{metrics['total_duration_seconds']:.1f}s"),
            ("Average duration", f"{metrics['avg_duration_seconds']:.1f}s"),
            ("Inference calls", str(metrics["inference_calls"])),
            ("Prompt tokens", f"{metrics['prompt_tokens']:,}"),
            ("Completion tokens", f"{metrics['completion_tokens']:,}"),
            ("Energy", f"{metrics['energy_joules']:.1f} J"),
            ("Cost", f"${metrics['cost_usd']:.4f}"),
            ("Last run", _format_ts(metrics["last_run_at"])),
            ("Last status", metrics["last_status"] or "-"),
        ]
        if metrics.get("last_error"):
            rows.append(("Last error", str(metrics["last_error"])[:80]))
        for label, value in rows:
            table.add_row(label, value)
        for name, value in metrics["custom"].items():
            table.add_row(f"[magenta]{name}[/magenta]", f"{value:g}")
        console.print(table)
    except Exception as exc:
        console.print(f"[red]Error: {exc}[/red]")


@operators.command()
@click.argument("path")
def install(path: str) -> None:
    """Install an operator TOML manifest to the manifests directory."""
    console = Console(stderr=True)
    try:
        from openjarvis.core.config import DEFAULT_CONFIG_DIR

        src = Path(path)
        if not src.exists():
            console.print(f"[red]File not found: {path}[/red]")
            return

        dest_dir = DEFAULT_CONFIG_DIR / "operators"
        dest_dir.mkdir(parents=True, exist_ok=True)
        dest = dest_dir / src.name
        shutil.copy2(src, dest)
        console.print(f"[green]Installed operator to {dest}[/green]")
    except Exception as exc:
        console.print(f"[red]Error: {exc}[/red]")


# -- Helpers -----------------------------------------------------------------


def _find_manifest(operator_id: str):
    """Find an operator manifest by ID across known directories."""
    from openjarvis.core.config import DEFAULT_CONFIG_DIR
    from openjarvis.operators.loader import load_operator

    dirs = [DEFAULT_CONFIG_DIR / "operators", _builtin_operators_dir()]
    for d in dirs:
        if not d.is_dir():
            continue
        for toml_path in d.glob("*.toml"):
            try:
                m = load_operator(toml_path)
                if m.id == operator_id:
                    return m
            except Exception:
                pass
    return None


_SINCE_RE = re.compile(r"^\s*(\d+(?:\.\d+)?)\s*([smhdw])\s*$", re.IGNORECASE)
_SINCE_UNITS = {"s": 1, "m": 60, "h": 3600, "d": 86400, "w": 604800}


def _parse_since(value: str) -> Optional[float]:
    """Turn ``7d``/``24h``/``30m``/``all`` (or an ISO date) into a timestamp."""
    text = (value or "").strip().lower()
    if text in {"", "all"}:
        return None
    match = _SINCE_RE.match(text)
    if match:
        amount = float(match.group(1))
        return time.time() - amount * _SINCE_UNITS[match.group(2).lower()]
    try:
        return datetime.fromisoformat(value.strip()).timestamp()
    except ValueError:
        raise click.BadParameter(
            f"Invalid --since value {value!r}; use for example 30m, 24h, 7d, "
            "all or an ISO date."
        ) from None


def _format_ts(ts: Optional[float]) -> str:
    if not ts:
        return "-"
    return datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M")


def _manifest_dirs() -> list[Path]:
    from openjarvis.core.config import DEFAULT_CONFIG_DIR, load_config

    dirs = [DEFAULT_CONFIG_DIR / "operators"]
    try:
        configured = Path(load_config().operators.manifests_dir).expanduser()
        if configured not in dirs:
            dirs.insert(0, configured)
    except Exception:
        pass
    dirs.append(_builtin_operators_dir())
    return dirs


def _metrics_manager() -> Any:
    """Build an OperatorManager that can read metrics without an engine."""
    from openjarvis.core.config import load_config
    from openjarvis.operators.manager import OperatorManager

    system = SimpleNamespace(config=load_config(), scheduler=None, bus=None)
    manager = OperatorManager(system)
    seen: set[str] = set()
    for directory in _manifest_dirs():
        if not directory.is_dir():
            continue
        for toml_path in sorted(directory.glob("*.toml")):
            try:
                from openjarvis.operators.loader import load_operator

                manifest = load_operator(toml_path)
            except Exception:
                continue
            if manifest.id in seen:
                continue
            seen.add(manifest.id)
            manager._manifests[manifest.id] = manifest
    return manager


def _scheduler_tasks() -> dict[str, dict]:
    """Return scheduler tasks keyed by ID (empty if the store is unavailable)."""
    try:
        from openjarvis.core.config import DEFAULT_CONFIG_DIR, load_config
        from openjarvis.scheduler.store import SchedulerStore

        db_path = load_config().scheduler.db_path or str(
            DEFAULT_CONFIG_DIR / "scheduler.db"
        )
        if not Path(db_path).expanduser().exists():
            return {}
        store = SchedulerStore(db_path=db_path)
        return {t["id"]: t for t in store.list_tasks()}
    except Exception:
        return {}


def _build_system_with_operators():
    """Build a JarvisSystem with operators wired up."""
    from openjarvis.operators.manager import OperatorManager
    from openjarvis.system import SystemBuilder

    system = SystemBuilder().scheduler(True).sessions(True).build()

    manager = OperatorManager(system)
    system.operator_manager = manager

    # User manifests first, then the built-in ones
    manager.discover_default()

    return system, manager


__all__ = ["operators"]
