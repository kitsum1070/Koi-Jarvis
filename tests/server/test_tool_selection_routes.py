"""GET and PUT /v1/tools/selection."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

pytest.importorskip("fastapi")

from fastapi import FastAPI  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from openjarvis.core.config import load_config  # noqa: E402
from openjarvis.core.tool_selection import FILE_ONLY, SWITCHABLE  # noqa: E402
from openjarvis.server.tool_selection_routes import router  # noqa: E402

URL = "/v1/tools/selection"


@pytest.fixture
def serve(tmp_path):
    """A server started with the given config.toml, and the file's path."""
    path = tmp_path / "config.toml"

    def start(text='[tools]\nenabled = "think,weather,shell_exec"\n', **state):
        if text is not None:
            path.write_text(text, encoding="utf-8")
        app = FastAPI()
        app.include_router(router)
        app.state.config = load_config(path)
        app.state.agent = SimpleNamespace(accepts_tools=True)
        for key, value in state.items():
            setattr(app.state, key, value)
        return TestClient(app)

    start.path = path
    return start


def _tool(view, name, part="tools"):
    return next(t for t in view[part] if t["name"] == name)


def test_shows_what_the_server_has_switched_on(serve):
    view = serve().get(URL).json()

    assert [t["name"] for t in view["tools"] if t["enabled"]] == ["weather", "think"]
    assert _tool(view, "weather") == {
        "name": "weather",
        "group": "Everyday",
        "label": "Weather",
        "description": "Conditions now and the forecast, from Open-Meteo.",
        "enabled": True,
        "running": True,
        "needs_key": False,
    }
    assert _tool(view, "shell_exec", "fixed")["enabled"] is True
    assert _tool(view, "file_write", "fixed")["enabled"] is False
    assert view["restart_needed"] is False
    assert view["agent_uses_tools"] is True


def test_a_change_is_saved_and_waits_for_a_restart(serve):
    client = serve()

    view = client.put(URL, json={"changes": {"lyrics": True, "weather": False}}).json()

    assert view["restart_needed"] is True
    lyrics, weather = _tool(view, "lyrics"), _tool(view, "weather")
    assert (lyrics["enabled"], lyrics["running"]) == (True, False)
    assert (weather["enabled"], weather["running"]) == (False, True)
    restarted = serve(text=None).get(URL).json()
    assert restarted["restart_needed"] is False
    assert _tool(restarted, "lyrics")["running"] is True
    assert load_config(serve.path).tools.enabled == "think,shell_exec,lyrics"


def test_undoing_a_change_needs_no_restart(serve):
    client = serve()
    client.put(URL, json={"changes": {"weather": False}})

    view = client.put(URL, json={"changes": {"weather": True}}).json()

    assert view["restart_needed"] is False


@pytest.mark.parametrize("name", [*FILE_ONLY, "mcp_notes", "no_such_tool"])
@pytest.mark.parametrize("on", [True, False])
def test_other_tools_cannot_be_switched_here(serve, name, on):
    client = serve()
    before = serve.path.read_bytes()

    response = client.put(URL, json={"changes": {"lyrics": True, name: on}})

    assert response.status_code == 403
    assert name in response.json()["detail"]
    assert serve.path.read_bytes() == before


def test_a_tool_that_asks_first_is_never_switchable(serve, monkeypatch):
    """Even one on the reviewed list: some callers approve every question."""
    from openjarvis.core.tool_selection import ToolChoice

    monkeypatch.setitem(SWITCHABLE, "git_commit", ToolChoice("Files", "Git", "x"))
    client = serve()

    response = client.put(URL, json={"changes": {"git_commit": True}})

    assert response.status_code == 403
    names = {t["name"] for t in client.get(URL).json()["tools"]}
    assert "git_commit" not in names


def test_every_reviewed_tool_exists_and_does_not_ask_first(serve):
    view = serve().get(URL).json()

    assert [t["name"] for t in view["tools"]] == list(SWITCHABLE)


def test_mcp_tools_stay_on_when_the_first_choice_is_made(serve):
    notes = SimpleNamespace(spec=SimpleNamespace(name="mcp_notes"))
    client = serve(text="", mcp_tools=[notes])
    assert _tool(client.get(URL).json(), "mcp_notes", "fixed")["enabled"] is True

    view = client.put(URL, json={"changes": {"lyrics": True}}).json()

    assert _tool(view, "mcp_notes", "fixed")["enabled"] is True
    assert "mcp_notes" in load_config(serve.path).tools.enabled


def test_an_unknown_name_in_the_file_is_shown_and_kept(serve):
    client = serve(text='[tools]\nenabled = "think,my_tool"\n')
    assert _tool(client.get(URL).json(), "my_tool", "fixed")["enabled"] is True

    client.put(URL, json={"changes": {"lyrics": True}})

    assert load_config(serve.path).tools.enabled == "think,my_tool,lyrics"


def test_the_last_tool_stays_on(serve):
    client = serve(text='[tools]\nenabled = "think"\n')

    response = client.put(URL, json={"changes": {"think": False}})

    assert response.status_code == 409
    assert response.json()["detail"] == "Leave at least one tool on."


def test_a_file_with_mistakes_is_reported(serve):
    client = serve()
    serve.path.write_text("[tools\n", encoding="utf-8")

    for response in (
        client.get(URL),
        client.put(URL, json={"changes": {"lyrics": True}}),
    ):
        assert response.status_code == 500
        assert "config.toml" in response.json()["detail"]
    assert serve.path.read_text(encoding="utf-8") == "[tools\n"


def test_says_when_the_agent_has_no_use_for_tools(serve):
    assert serve(agent=None).get(URL).json()["agent_uses_tools"] is False


def test_the_real_app_serves_the_route(tmp_path):
    from unittest.mock import MagicMock

    from openjarvis.server.app import create_app

    engine = MagicMock()
    engine.list_models.return_value = ["m"]
    app = create_app(engine, "m", api_key="secret")

    client = TestClient(app)
    assert client.get(URL).status_code == 401
    headers = {"Authorization": "Bearer secret"}
    assert client.get(URL, headers=headers).status_code == 200
    evil = {**headers, "Origin": "https://evil.example"}
    refused = client.put(URL, json={"changes": {"lyrics": True}}, headers=evil)
    assert refused.status_code == 403
