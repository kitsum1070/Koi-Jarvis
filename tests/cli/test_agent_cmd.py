"""Tests for the ``jarvis agents`` CLI commands."""

from __future__ import annotations

from unittest.mock import patch

import pytest
from click.testing import CliRunner

from openjarvis.cli import cli


class TestAgentCmd:
    def test_agent_list_help(self) -> None:
        result = CliRunner().invoke(cli, ["agents", "list", "--help"])
        assert result.exit_code == 0

    def test_agent_list_error_with_markup_chars_does_not_crash(self) -> None:
        """Regression for #297.

        When ``_get_manager()`` (or anything in the body) raises an
        exception whose message contains Rich markup metacharacters like
        ``[...]``, the error handler must not re-parse that text as markup
        and blow up with a secondary MarkupError traceback. The command
        should print a clean one-line error instead.
        """
        # A message with bracketed text is what triggers the MarkupError
        # when fed to console.print() unescaped.
        boom = RuntimeError("DB locked at [/var/run/x] not a [valid] tag")
        with patch("openjarvis.cli.agent_cmd._get_manager", side_effect=boom):
            result = CliRunner().invoke(cli, ["agents", "list"])
        # No traceback / unhandled exception leaked through.
        assert result.exception is None, result.output
        # The raw message (brackets intact) is surfaced to the user.
        assert "DB locked at [/var/run/x] not a [valid] tag" in result.output

    def test_agent_info_help(self) -> None:
        result = CliRunner().invoke(cli, ["agents", "info", "--help"])
        assert result.exit_code == 0

    def test_agent_group_help(self) -> None:
        result = CliRunner().invoke(cli, ["agents", "--help"])
        assert result.exit_code == 0
        assert "list" in result.output
        assert "info" in result.output


class TestNewAgentCommands:
    def test_launch_help(self) -> None:
        result = CliRunner().invoke(cli, ["agents", "launch", "--help"])
        assert result.exit_code == 0

    def test_start_help(self) -> None:
        result = CliRunner().invoke(cli, ["agents", "start", "--help"])
        assert result.exit_code == 0

    def test_stop_help(self) -> None:
        result = CliRunner().invoke(cli, ["agents", "stop", "--help"])
        assert result.exit_code == 0

    def test_run_help(self) -> None:
        result = CliRunner().invoke(cli, ["agents", "run", "--help"])
        assert result.exit_code == 0

    def test_status_help(self) -> None:
        result = CliRunner().invoke(cli, ["agents", "status", "--help"])
        assert result.exit_code == 0

    def test_logs_help(self) -> None:
        result = CliRunner().invoke(cli, ["agents", "logs", "--help"])
        assert result.exit_code == 0

    def test_daemon_help(self) -> None:
        result = CliRunner().invoke(cli, ["agents", "daemon", "--help"])
        assert result.exit_code == 0

    def test_watch_help(self) -> None:
        result = CliRunner().invoke(cli, ["agents", "watch", "--help"])
        assert result.exit_code == 0

    def test_recover_help(self) -> None:
        result = CliRunner().invoke(cli, ["agents", "recover", "--help"])
        assert result.exit_code == 0

    def test_errors_help(self) -> None:
        result = CliRunner().invoke(cli, ["agents", "errors", "--help"])
        assert result.exit_code == 0

    def test_ask_help(self) -> None:
        result = CliRunner().invoke(cli, ["agents", "ask", "--help"])
        assert result.exit_code == 0

    def test_instruct_help(self) -> None:
        result = CliRunner().invoke(cli, ["agents", "instruct", "--help"])
        assert result.exit_code == 0

    def test_messages_help(self) -> None:
        result = CliRunner().invoke(cli, ["agents", "messages", "--help"])
        assert result.exit_code == 0

    def test_agents_group_has_new_commands(self) -> None:
        result = CliRunner().invoke(cli, ["agents", "--help"])
        assert result.exit_code == 0
        cmds = (
            "launch",
            "start",
            "stop",
            "run",
            "status",
            "logs",
            "daemon",
            "watch",
            "recover",
            "errors",
            "ask",
            "instruct",
            "messages",
        )
        for cmd in cmds:
            assert cmd in result.output, f"Missing command: {cmd}"


def test_launch_asks_again_for_a_schedule_it_cannot_read(tmp_path, monkeypatch) -> None:
    from openjarvis.agents.manager import AgentManager

    manager = AgentManager(str(tmp_path / "agents.db"))
    monkeypatch.setattr(AgentManager, "list_templates", staticmethod(lambda: []))
    monkeypatch.setattr("openjarvis.cli.agent_cmd._get_manager", lambda: manager)
    answers = ["1", "News", "Read the news", "cron", "9am every day", "0 9 * * *"]
    result = CliRunner().invoke(
        cli, ["agents", "launch"], input="\n".join([*answers, "0", ""]) + "\n"
    )
    assert result.exit_code == 0, result.output
    assert "not a valid cron expression" in result.output
    (agent,) = manager.list_agents()
    assert agent["config"]["schedule_value"] == "0 9 * * *"
    manager.close()


@pytest.mark.parametrize("command", ["run", "ask"])
def test_an_agent_over_its_budget_says_so(tmp_path, monkeypatch, command) -> None:
    from openjarvis.agents.manager import AgentManager

    manager = AgentManager(str(tmp_path / "agents.db"))
    agent = manager.create_agent("News", config={"max_cost": 1, "instruction": "Go"})
    manager.update_agent(agent["id"], total_cost_increment=2.0)
    monkeypatch.setattr("openjarvis.cli.agent_cmd._get_manager", lambda: manager)
    arguments = [command, agent["id"], *(["Hello"] if command == "ask" else [])]
    result = CliRunner().invoke(cli, ["agents", *arguments])
    assert result.exit_code == 1
    assert "used up its budget of $1.00" in result.output
    assert manager.list_messages(agent["id"]) == []
    manager.close()


TEMPLATE = {
    "id": "files",
    "name": "Files",
    "agent_type": "monitor_operative",
    "tools": ["think", "shell_exec"],
}


@pytest.fixture
def terminal(tmp_path, monkeypatch):
    """Runs a command as if someone typed the answers; returns the agents made."""
    from openjarvis.agents.claude_code import ClaudeCodeAgent
    from openjarvis.agents.manager import AgentManager
    from openjarvis.core.registry import AgentRegistry

    AgentRegistry.register_value("claude_code", ClaudeCodeAgent)
    manager = AgentManager(str(tmp_path / "agents.db"))
    monkeypatch.setattr(
        AgentManager, "list_templates", staticmethod(lambda: [TEMPLATE])
    )
    monkeypatch.setattr("openjarvis.cli.agent_cmd._get_manager", lambda: manager)

    def run(command, answers=(), person=True, servers=False):
        monkeypatch.setattr("openjarvis.cli.agent_cmd._at_a_terminal", lambda: person)
        monkeypatch.setattr(
            "openjarvis.cli.agent_cmd._uses_mcp_servers", lambda config: servers
        )
        result = CliRunner().invoke(
            cli, ["agents", *command], input="".join(f"{a}\n" for a in answers)
        )
        return result, [agent["config"] for agent in manager.list_agents()]

    yield run
    manager.close()


LAUNCH = ["1", "", "Tidy up", "manual", "0"]


@pytest.mark.parametrize(
    ("answer", "tools"), [("y", ["think", "shell_exec"]), ("", ["think"])]
)
def test_risky_tools_need_a_yes_at_a_terminal(terminal, answer, tools) -> None:
    for command, answers in (
        (["launch"], [*LAUNCH, answer]),
        (["create", "-n", "Files", "-t", "files"], [answer]),
    ):
        result, agents = terminal(command, answers)
        assert "shell_exec: Runs commands or code" in result.output
        assert agents[-1]["tools"] == tools
        assert "mcp_tools" not in agents[-1]
    assert [agent.get("instruction") for agent in agents].count("Tidy up") == 1


def test_a_script_is_not_asked(terminal) -> None:
    result, agents = terminal(["launch"], LAUNCH, person=False)
    assert result.exit_code == 0, result.output
    assert agents[0]["tools"] == ["think", "shell_exec"]


def test_tools_from_servers_need_a_yes_too(terminal) -> None:
    result, agents = terminal(["create", "-n", "A"], ["n"], servers=True)
    assert "MCP servers" in result.output
    assert agents == [{"mcp_tools": False}]


def test_an_agent_that_runs_code_needs_a_yes(terminal) -> None:
    command = ["create", "-n", "Coder", "--type", "claude_code"]
    result, agents = terminal(command, ["n"])
    assert "No agent was created" in result.output
    assert agents == []
    _, agents = terminal(command, ["y"])
    assert len(agents) == 1
