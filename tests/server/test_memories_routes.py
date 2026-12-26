"""GET /v1/memories and DELETE /v1/memories/{place}/{id}."""

from __future__ import annotations

import pytest

pytest.importorskip("fastapi")

from fastapi.testclient import TestClient  # noqa: E402

from openjarvis.agents.orchestrator import OrchestratorAgent  # noqa: E402
from openjarvis.core.config import load_config  # noqa: E402
from openjarvis.core.events import EventBus  # noqa: E402
from openjarvis.memory import MemoryService  # noqa: E402
from openjarvis.memory.store import LocalFactStore  # noqa: E402
from openjarvis.prompt.builder import SystemPromptBuilder  # noqa: E402
from openjarvis.server.app import create_app  # noqa: E402

URL = "/v1/memories"


class _Engine:
    """Answers every request and keeps what it was sent."""

    engine_id = "stand-in"

    def __init__(self):
        self.sent = ""

    def generate(self, messages, **kwargs):
        self.sent = "\n".join(str(m.content) for m in messages)
        return {"content": "ok", "usage": {}, "model": "m", "finish_reason": "stop"}

    def context_window(self, model):
        return None

    def list_models(self):
        return ["m"]

    def health(self):
        return True


class _NoFacts:
    def extract(self, user_text, assistant_text=""):
        return []


@pytest.fixture
def server(tmp_path):
    """Start the server on a temporary profile, as often as needed."""
    config_file = tmp_path / "config.toml"

    def path(name):
        return (tmp_path / name).as_posix()

    config_file.write_text(
        f"""
[memory]
db_path = "{path("memory.db")}"
facts_path = "{path("facts.jsonl")}"
[memory_files]
soul_path = "{path("SOUL.md")}"
memory_path = "{path("MEMORY.md")}"
user_path = "{path("USER.md")}"
""",
        encoding="utf-8",
    )

    def start(*, learning=True, with_agent=False, backend=None):
        config = load_config(config_file)
        engine = _Engine()
        service = None
        if learning:
            store = LocalFactStore(config.memory.facts_path)
            service = MemoryService(store, _NoFacts())
        agent = None
        if with_agent:
            agent = OrchestratorAgent(
                engine,
                "m",
                prompt_builder=SystemPromptBuilder(
                    agent_template="You are Jarvis.",
                    memory_files_config=config.memory_files,
                ),
            )
        app = create_app(
            engine,
            "m",
            agent=agent,
            bus=EventBus(),
            config=config,
            memory_backend=backend,
            memory_service=service,
        )
        client = TestClient(app, base_url="http://localhost")
        client.engine = engine
        return client

    start.home = tmp_path
    return start


def _place(client, name):
    answer = client.get(URL)
    assert answer.status_code == 200
    return next(p for p in answer.json()["places"] if p["place"] == name)


def _id(client, place, text):
    memories = _place(client, place)["memories"]
    return next(m["id"] for m in memories if text in m["text"])


def _ask(client, text="What do you know about nuts and tea?"):
    body = {"model": "m", "messages": [{"role": "user", "content": text}]}
    assert client.post("/v1/chat/completions", json=body).status_code == 200
    return client.engine.sent


def test_an_empty_profile_lists_nothing_and_creates_nothing(server):
    client = server(learning=False)
    before = sorted(p.name for p in server.home.iterdir())

    answer = client.get(URL)
    view = answer.json()

    assert view["learning"] is False
    assert view["files"] == []
    assert [p["place"] for p in view["places"]] == [
        "learned",
        "saved",
        "profile",
        "notes",
    ]
    assert all(p["readable"] and p["memories"] == [] for p in view["places"])
    assert answer.headers["cache-control"] == "no-store"
    assert sorted(p.name for p in server.home.iterdir()) == before


@pytest.mark.parametrize("with_agent", [False, True])
def test_the_next_reply_no_longer_has_a_deleted_memory(server, with_agent):
    (server.home / "USER.md").write_text("- Tea at four\n- Runs\n", encoding="utf-8")
    (server.home / "MEMORY.md").write_text("- Nuts are out\n- Be kind\n", "utf-8")
    LocalFactStore(server.home / "facts.jsonl").add_many(["Hates tea", "Likes rain"])
    client = server(with_agent=with_agent)
    everything = ["Tea at four", "Runs", "Nuts are out", "Be kind", "Hates tea"]
    assert [t for t in everything if t not in _ask(client)] == []

    for place, text in [
        ("learned", "Hates tea"),
        ("profile", "Tea at four"),
        ("notes", "Nuts are out"),
    ]:
        url = f"{URL}/{place}/{_id(client, place, text)}"
        assert client.delete(url).json() == {"deleted": True}
        assert text not in _ask(client)
        assert client.delete(url).status_code == 404

    for sent in (_ask(client), _ask(server(with_agent=with_agent))):
        assert [t for t in everything if t in sent] == ["Runs", "Be kind"]
        assert "Likes rain" in sent


def test_deleting_saved_text_takes_it_out_of_the_index_and_replies(server):
    pytest.importorskip("openjarvis_rust")
    from openjarvis.tools.storage.sqlite import SQLiteMemory

    db_path = server.home / "memory.db"
    client = server(backend=SQLiteMemory(db_path))
    client.post("/v1/memory/store", json={"content": "Allergic to nuts"})
    client.post("/v1/memory/store", json={"content": "Drinks green tea"})
    assert "Allergic to nuts" in _ask(client)

    url = f"{URL}/saved/{_id(client, 'saved', 'nuts')}"
    assert client.delete(url).status_code == 200

    for each in (client, server(backend=SQLiteMemory(db_path))):
        sent = _ask(each)
        assert "Allergic to nuts" not in sent
        assert "Drinks green tea" in sent
        assert [m["text"] for m in _place(each, "saved")["memories"]] == [
            "Drinks green tea"
        ]


def test_says_which_memories_are_in_use(server):
    LocalFactStore(server.home / "facts.jsonl").add("Likes tea")
    off = server(learning=False)
    assert _place(off, "learned")["in_use"] is False
    assert [m["text"] for m in _place(off, "learned")["memories"]] == ["Likes tea"]
    assert "Likes tea" not in _ask(off)

    on = server()
    assert on.get(URL).json()["learning"] is True
    assert _place(on, "learned")["in_use"] is True
    assert _place(on, "notes")["in_use"] is True


def test_one_unreadable_place_does_not_hide_the_others(server, caplog):
    (server.home / "memory.db").write_bytes(b"not a database, but private words")
    LocalFactStore(server.home / "facts.jsonl").add("Likes tea")
    client = server()

    assert _place(client, "saved")["readable"] is False
    assert _place(client, "learned")["memories"][0]["text"] == "Likes tea"
    assert "private" not in caplog.text


def test_a_failed_delete_says_so_and_keeps_the_memory(server, monkeypatch, caplog):
    LocalFactStore(server.home / "facts.jsonl").add("Likes tea")
    client = server()
    url = f"{URL}/learned/{_id(client, 'learned', 'tea')}"

    def refuse(*args):
        raise PermissionError("Likes tea")

    with monkeypatch.context() as patch:
        patch.setattr("openjarvis.memory.store.write_atomically", refuse)
        answer = client.delete(url)

    assert answer.status_code == 503
    assert "Try again" in answer.json()["detail"]
    assert "Likes tea" not in caplog.text
    assert _place(client, "learned")["memories"][0]["text"] == "Likes tea"


def test_only_the_four_places_can_be_deleted_from(server):
    assert server().delete(f"{URL}/chats/anything").status_code == 422


def test_another_website_cannot_delete(server):
    LocalFactStore(server.home / "facts.jsonl").add("Likes tea")
    client = server()
    url = f"{URL}/learned/{_id(client, 'learned', 'tea')}"
    answer = client.delete(url, headers={"Origin": "https://evil.example"})
    assert answer.status_code == 403
    assert _place(client, "learned")["memories"]


def test_says_when_a_file_is_too_long_for_the_prompt(server):
    lines = "".join(f"- note number {n}\n" for n in range(200))
    (server.home / "MEMORY.md").write_text(lines, encoding="utf-8")
    (server.home / "USER.md").write_text("- Runs\n", encoding="utf-8")
    client = server()

    assert len(_place(client, "notes")["memories"]) == 200
    assert _place(client, "notes")["read_in_part"] is True
    assert "note number 140" not in _ask(client)
    assert _place(client, "profile")["read_in_part"] is False


def test_a_busy_database_is_reported_and_keeps_the_memory(server):
    class Busy:
        def delete(self, row_id):
            raise RuntimeError("database is locked")

    pytest.importorskip("openjarvis_rust")
    from openjarvis.tools.storage.sqlite import SQLiteMemory

    SQLiteMemory(server.home / "memory.db").store("Allergic to nuts")
    client = server(backend=Busy())
    url = f"{URL}/saved/{_id(client, 'saved', 'nuts')}"

    assert client.delete(url).status_code == 503
    assert _place(client, "saved")["memories"]
