"""``jarvis buddy``: the desktop buddy character and its start page sign-in."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Optional

import click
from rich.console import Console

from openjarvis.cli._build_freshness import build_is_stale
from openjarvis.server.client_contract import BUDDY_TOOLS

_SERVER_WAIT_SECONDS = 120


def app_dir() -> Path:
    """Where the buddy app lives: ``apps/desktop-buddy`` in this checkout."""
    override = os.environ.get("OPENJARVIS_BUDDY_DIR", "").strip()
    if override:
        return Path(override).expanduser().resolve()
    import openjarvis

    return Path(openjarvis.__file__).resolve().parents[2] / "apps" / "desktop-buddy"


def jarvis_cli_command() -> list[str]:
    """How the buddy can run this Jarvis install (used to start the server)."""
    return [sys.executable, "-m", "openjarvis.cli"]


def server_running(url: str, timeout: float = 2.0) -> bool:
    """Any answer from ``/health`` means the server is up (503 = engine warming up)."""
    import httpx

    try:
        httpx.get(f"{url}/health", timeout=timeout)
        return True
    except httpx.HTTPError:
        return False


def _server_address(host: Optional[str], port: Optional[int]) -> tuple[str, int]:
    try:
        from openjarvis.core.config import load_config

        cfg = load_config()
        default_host, default_port = cfg.server.host, cfg.server.port
    except Exception:  # noqa: BLE001 - fall back to the documented defaults
        default_host, default_port = "127.0.0.1", 8000
    bind = host or default_host or "127.0.0.1"
    # The buddy always talks to this machine, so reach a wildcard bind locally.
    reach = "127.0.0.1" if bind in ("0.0.0.0", "::", "") else bind
    return reach, port or default_port


def start_server(host: str, port: int) -> subprocess.Popen:
    """Start ``jarvis serve`` in its own window (Windows) or in the background."""
    command = [*jarvis_cli_command(), "serve", "--host", host, "--port", str(port)]
    if sys.platform == "win32":
        return subprocess.Popen(command, creationflags=subprocess.CREATE_NEW_CONSOLE)
    from openjarvis.core.paths import get_config_dir

    log_dir = get_config_dir() / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    log = open(log_dir / "buddy-serve.log", "ab")  # noqa: SIM115 - child owns it
    return subprocess.Popen(
        command,
        stdin=subprocess.DEVNULL,
        stdout=log,
        stderr=subprocess.STDOUT,
        start_new_session=True,
    )


def wait_for_server(url: str, seconds: float = _SERVER_WAIT_SECONDS) -> bool:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if server_running(url):
            return True
        time.sleep(1.0)
    return False


def missing_buddy_tools() -> list[str]:
    """Buddy tools that the server's agent will not offer with the current config."""
    try:
        from openjarvis.core.config import load_config

        cfg = load_config()
    except Exception:  # noqa: BLE001
        return []
    configured = cfg.tools.enabled or cfg.agent.tools
    if isinstance(configured, list):
        enabled = {str(t).strip() for t in configured}
    else:
        enabled = {t.strip() for t in str(configured or "").split(",") if t.strip()}
    return [t for t in BUDDY_TOOLS if t not in enabled]


def _npm() -> str:
    npm = shutil.which("npm")
    if not npm:
        raise click.ClickException(
            "npm was not found. Install Node.js 22 or later, then try again."
        )
    return npm


def electron_binary(folder: Path) -> Optional[Path]:
    """The Electron executable installed in the app's ``node_modules``, if any."""
    package = folder / "node_modules" / "electron"
    try:
        relative = (package / "path.txt").read_text(encoding="utf-8").strip()
    except OSError:
        return None
    binary = package / "dist" / relative
    return binary if relative and binary.is_file() else None


def build_is_outdated(folder: Path) -> bool:
    """True when the buddy's source or packages changed after its last build."""
    out = folder / "out"
    outputs = [
        out / "main" / "index.js",
        out / "preload" / "index.js",
        out / "renderer" / "index.html",
    ]
    extra = [folder / "package-lock.json", folder / "electron.vite.config.ts"]
    return build_is_stale(outputs, folder / "src", [p for p in extra if p.is_file()])


def rebuild_if_outdated(folder: Path, console: Console) -> None:
    """Rebuild a built buddy whose source is newer, so edits are not ignored."""
    if not (folder / "out" / "main" / "index.js").is_file():
        return
    if not build_is_outdated(folder):
        return
    console.print("The buddy changed since its last build. Rebuilding ...")
    if subprocess.run([_npm(), "run", "build"], cwd=folder).returncode != 0:
        console.print("[yellow]The build failed; starting the previous build.[/yellow]")


def launch_command(folder: Path, dev: bool) -> list[str]:
    """Use a built app when there is one, otherwise the live-reload dev mode.

    The built app runs on the Electron binary directly: ``npm run start:built``
    runs the same ``electron .`` but adds npm's own start-up time.
    """
    built = not dev and (folder / "out" / "main" / "index.js").is_file()
    if built:
        electron = electron_binary(folder)
        if electron is not None:
            return [str(electron), "."]
    npm = _npm()
    if built:
        return [npm, "run", "start:built"]
    return [npm, "run", "dev"]


@click.group(invoke_without_command=True)
@click.option("--install", is_flag=True, help="Run npm install in the app first.")
@click.option("--dev", is_flag=True, help="Use live-reload dev mode even if built.")
@click.option("--host", default=None, help="Jarvis server address (default: config).")
@click.option("--port", type=int, default=None, help="Jarvis server port.")
@click.option(
    "--no-server", is_flag=True, help="Do not start the Jarvis server if it is down."
)
@click.pass_context
def buddy(
    ctx: click.Context,
    install: bool,
    dev: bool,
    host: Optional[str],
    port: Optional[int],
    no_server: bool,
) -> None:
    """Start the desktop buddy, with Jarvis as its brain."""
    if ctx.invoked_subcommand is not None:
        return
    console = Console(stderr=True)
    folder = app_dir()
    if not (folder / "package.json").is_file():
        raise click.ClickException(f"The buddy app was not found at {folder}.")

    if install:
        console.print(f"Installing the buddy's packages in {folder} ...")
        done = subprocess.run([_npm(), "install"], cwd=folder)
        if done.returncode != 0:
            raise click.ClickException("npm install failed.")
    if not (folder / "node_modules").is_dir():
        raise click.ClickException(
            "The buddy's packages are not installed yet. Run: jarvis buddy --install"
        )

    reach_host, reach_port = _server_address(host, port)
    url = f"http://{reach_host}:{reach_port}"
    server_started = False
    if no_server:
        # Nothing depends on the answer, and on Windows asking a port that is
        # not open yet takes two seconds before the buddy can start.
        pass
    elif server_running(url):
        console.print(f"Jarvis is already running at {url}.")
    else:
        console.print(f"Starting Jarvis at {url} ...")
        start_server(reach_host, reach_port)
        server_started = True

    if not dev:
        rebuild_if_outdated(folder, console)

    if server_started:
        if wait_for_server(url):
            console.print("[green]Jarvis is ready.[/green]")
        else:
            console.print("[yellow]Jarvis is still starting.[/yellow]")

    missing = missing_buddy_tools()
    if missing:
        console.print(
            "[yellow]Music, Voice Clip and start page tools are off in Jarvis. "
            "Run 'jarvis buddy enable-tools', then restart Jarvis.[/yellow]"
        )

    env = dict(os.environ)
    env["OPENJARVIS_URL"] = url
    env["OPENJARVIS_CLI"] = json.dumps(jarvis_cli_command())
    command = launch_command(folder, dev)
    console.print("Starting the buddy.")
    try:
        subprocess.run(command, cwd=folder, env=env)
    except KeyboardInterrupt:
        pass


@buddy.command("enable-tools")
def enable_tools() -> None:
    """Switch on the buddy's tools for the Jarvis agent (edits config.toml)."""
    import tomlkit

    from openjarvis.core.user_config import config_file

    console = Console(stderr=True)
    path = config_file()
    document = (
        tomlkit.parse(path.read_text(encoding="utf-8"))
        if path.exists()
        else tomlkit.document()
    )
    tools = document.get("tools")
    if tools is None:
        tools = tomlkit.table()
        document["tools"] = tools
    current = tools.get("enabled", "")
    if isinstance(current, list):
        names = [str(t).strip() for t in current if str(t).strip()]
    else:
        names = [t.strip() for t in str(current).split(",") if t.strip()]
    if not names:
        names = ["think", "calculator", "web_search"]
    added = [t for t in BUDDY_TOOLS if t not in names]
    if not added:
        console.print("The buddy's tools are already switched on.")
        return
    names += added
    tools["enabled"] = names if isinstance(current, list) else ",".join(names)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(tomlkit.dumps(document), encoding="utf-8")
    console.print(f"[green]Switched on: {', '.join(added)}[/green] in {path}")
    console.print("Restart Jarvis (jarvis serve) for the change to apply.")


@buddy.command("login-startpage")
@click.option("--email", default=None, help="Email address for the start page.")
@click.option("--url", "supabase_url", default=None, help="Supabase project URL.")
@click.option("--key", "supabase_key", default=None, help="Supabase public key.")
def login_startpage(
    email: Optional[str], supabase_url: Optional[str], supabase_key: Optional[str]
) -> None:
    """Sign in to your start page with an emailed code or link."""
    from openjarvis.tools.startpage import (
        REDIRECT_URL,
        StartpageClient,
        StartpageError,
        load_project_settings,
        save_project_settings,
    )

    console = Console(stderr=True)
    url, key = load_project_settings()
    if supabase_url or supabase_key or not (url and key):
        url = supabase_url or click.prompt("Supabase project URL", default=url or None)
        key = supabase_key or click.prompt(
            "Supabase public key (anon or publishable)", hide_input=True
        )
        try:
            save_project_settings(url, key)
        except StartpageError as exc:
            raise click.ClickException(str(exc)) from None
        url, key = load_project_settings()

    client = StartpageClient(url, key)
    address = email or click.prompt("Email")
    try:
        client.send_code(address)
    except StartpageError as exc:
        raise click.ClickException(str(exc)) from None
    console.print(
        "Email sent. Click its link in a browser on this computer, or paste the "
        "6 digit code or the unclicked link here."
    )
    console.print(f"[dim]The link must point at {REDIRECT_URL}.[/dim]")
    try:
        while not client.status()["signedIn"]:
            answer = click.prompt(
                "Code or link (press Enter after clicking the link)",
                default="",
                show_default=False,
            ).strip()
            if not answer:
                if not client.status()["signedIn"]:
                    console.print("Not signed in yet.")
                continue
            try:
                client.verify(address, answer)
            except StartpageError as exc:
                console.print(f"[red]{exc}[/red]")
    finally:
        client.stop_listening()
    console.print(f"[green]Signed in as {client.status()['email'] or address}.[/green]")


@buddy.command("logout-startpage")
def logout_startpage() -> None:
    """Sign out of the start page on this computer."""
    from openjarvis.tools.startpage import StartpageClient

    StartpageClient.from_credentials().sign_out()
    Console(stderr=True).print("Signed out of the start page.")


@buddy.command("startpage-status")
def startpage_status() -> None:
    """Show whether the start page is set up and signed in."""
    from openjarvis.tools.startpage import StartpageClient

    status = StartpageClient.from_credentials().status()
    console = Console(stderr=True)
    if not status["configured"]:
        console.print("Not set up. Run: jarvis buddy login-startpage")
    elif status["signedIn"]:
        console.print(f"Signed in as {status['email']}.")
    else:
        console.print("Set up, but not signed in. Run: jarvis buddy login-startpage")


__all__ = ["buddy"]
