"""/v1/chats: the dashboard's chats on the server."""

from __future__ import annotations

import pytest

pytest.importorskip("fastapi")

from fastapi.testclient import TestClient  # noqa: E402

from openjarvis.server.app import create_app  # noqa: E402

URL = "/v1/chats"


class _Engine:
    engine_id = "stand-in"

    def list_models(self):
        return ["m"]

    def health(self):
        return True


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("OPENJARVIS_HOME", str(tmp_path))
    return tmp_path


@pytest.fixture
def client(home):
    with TestClient(create_app(_Engine(), "m"), base_url="http://localhost") as c:
        yield c


def changes(*contents, at=100, **more):
    return {
        "model": "m",
        "createdAt": 50,
        "updatedAt": at,
        "messages": [
            {"id": str(n), "role": "user", "content": text, "timestamp": n}
            for n, text in enumerate(contents)
        ],
        **more,
    }


def test_save_list_and_read(client, home):
    saved = client.put(f"{URL}/a", json=changes("hello", title="Hello"))
    assert saved.json() == {"messageCount": 1}

    listed = client.get(URL)
    assert listed.headers["cache-control"] == "no-store"
    assert listed.json()["chats"] == [
        {
            "id": "a",
            "title": "Hello",
            "model": "m",
            "createdAt": 50,
            "updatedAt": 100,
            "messageCount": 1,
        }
    ]
    assert client.get(f"{URL}/a").json()["messages"][0]["content"] == "hello"
    assert client.get(f"{URL}/none").status_code == 404
    assert (home / "chats.db").is_file()


def test_looking_at_no_chats_works(client):
    assert client.get(URL).json()["chats"] == []


def test_chats_are_there_after_a_restart(home):
    for expected in ([], ["a"]):
        with TestClient(create_app(_Engine(), "m"), base_url="http://localhost") as c:
            assert [chat["id"] for chat in c.get(URL).json()["chats"]] == expected
            c.put(f"{URL}/a", json=changes("hello"))


def test_everything_at_once_for_an_export(client):
    client.put(f"{URL}/a", json=changes("one", "two"))
    chats = client.get(URL, params={"with_messages": True}).json()["chats"]
    assert [m["content"] for m in chats[0]["messages"]] == ["one", "two"]


def test_a_deleted_chat_is_refused_and_named_as_deleted(client):
    client.put(f"{URL}/a", json=changes("hello"))
    assert client.delete(f"{URL}/a").json() == {"deleted": True}
    assert client.delete(f"{URL}/a").json() == {"deleted": False}
    assert client.put(f"{URL}/a", json=changes("hello")).status_code == 410
    assert client.get(f"{URL}/a").status_code == 404
    assert client.get(URL).json()["deleted"] == ["a"]


def test_replace_all(client):
    client.put(f"{URL}/a", json=changes("old"))
    body = {"chats": [{"id": "b/1", "title": "B", **changes("new")}]}
    assert client.put(URL, json=body).json() == {"count": 1}
    assert [c["id"] for c in client.get(URL).json()["chats"]] == ["b/1"]
    assert client.get(f"{URL}/b%2F1").json()["title"] == "B"
    assert client.put(URL, json={"chats": []}).json() == {"count": 0}
    assert client.get(URL).json()["chats"] == []


def test_half_an_emoji_from_a_browser_is_accepted(client):
    text = (
        '{"title": "Hi \\ud83d", "model": "m", "createdAt": 1, "updatedAt": 1,'
        ' "messages": [{"id": "1", "role": "user", "content": "a \\ud83d"}]}'
    )
    saved = client.put(
        f"{URL}/a", content=text, headers={"content-type": "application/json"}
    )
    assert saved.status_code == 200, saved.text
    chat = client.get(f"{URL}/a").json()
    assert (chat["title"], chat["messages"][0]["content"]) == ("Hi \ufffd", "a \ufffd")


@pytest.mark.parametrize(
    "message",
    [
        {"role": "user", "content": "x"},
        {"id": "", "role": "user", "content": "x"},
        {"id": "1", "role": "system", "content": "x"},
        {"id": "1", "role": "user"},
    ],
)
def test_a_message_that_could_not_be_shown_is_refused(client, message):
    body = {**changes(), "messages": [message]}
    assert client.put(f"{URL}/a", json=body).status_code == 422
    assert client.get(URL).json()["chats"] == []


def test_a_damaged_file_is_reported_and_left_as_it_is(client, home):
    (home / "chats.db").write_bytes(b"not a database, but maybe repairable" * 40)
    before = (home / "chats.db").read_bytes()
    for answer in (client.get(URL), client.put(f"{URL}/a", json=changes("x"))):
        assert answer.status_code == 503
        assert "chats.db" in answer.json()["detail"]
    assert (home / "chats.db").read_bytes() == before


def test_other_sites_can_not_write(client):
    evil = {"Origin": "https://example.com"}
    assert client.delete(f"{URL}/a", headers=evil).status_code == 403
    assert client.put(URL, json={"chats": []}, headers=evil).status_code == 403


def test_the_key_is_needed_when_one_is_set(home):
    app = create_app(_Engine(), "m", api_key="secret")
    with TestClient(app, base_url="http://localhost") as c:
        assert c.get(URL).status_code == 401
        key = {"Authorization": "Bearer secret"}
        assert c.get(URL, headers=key).status_code == 200


def test_a_server_that_only_answers_chat_makes_no_file(client, home):
    client.get("/health")
    assert not (home / "chats.db").exists()


# -- the traces of a chat's requests -------------------------------------------


class _Talking(_Engine):
    """Says what it was asked, so that a trace has both in it."""

    async def stream(self, messages, *, model, **more):
        yield f"You said {messages[-1].content}."


@pytest.fixture
def talking(home):
    with TestClient(create_app(_Talking(), "m"), base_url="http://localhost") as c:
        yield c


def _ask(client, text: str, chat: str | None = None, **more) -> None:
    body = {
        "model": "m",
        "stream": True,
        "memory_context": False,
        "messages": [{"role": "user", "content": text}],
        **more,
    }
    if chat is not None:
        body["chat_id"] = chat
    assert client.post("/v1/chat/completions", json=body).status_code == 200


def _asked(client) -> list[str]:
    return sorted(t.query for t in client.app.state.trace_store.list_traces())


def test_deleting_a_chat_removes_the_traces_of_its_requests(talking):
    talking.put(f"{URL}/a", json=changes("zebra"))
    _ask(talking, "zebra", chat="a")
    _ask(talking, "yak", chat="a")
    _ask(talking, "gnu", chat="b")
    _ask(talking, "koi")
    assert _asked(talking) == ["gnu", "koi", "yak", "zebra"]
    (trace,) = talking.app.state.trace_store.list_traces(limit=1)
    assert trace.result == "You said koi."

    assert talking.delete(f"{URL}/a").json() == {"deleted": True}

    assert _asked(talking) == ["gnu", "koi"]


def test_a_chat_that_was_never_saved_loses_its_traces_too(talking):
    _ask(talking, "zebra", chat="a")

    assert talking.delete(f"{URL}/a").json() == {"deleted": False}

    assert _asked(talking) == []


def test_clearing_all_chats_removes_their_traces_and_no_others(talking):
    talking.put(f"{URL}/a", json=changes("zebra"))
    talking.put(f"{URL}/b", json=changes("gnu"))
    _ask(talking, "zebra", chat="a")
    _ask(talking, "gnu", chat="b")
    _ask(talking, "koi")

    assert talking.put(URL, json={"chats": []}).json() == {"count": 0}

    assert _asked(talking) == ["koi"]


def test_replacing_chats_keeps_the_traces_of_those_that_stay(talking):
    talking.put(f"{URL}/a", json=changes("zebra", title="A"))
    talking.put(f"{URL}/b", json=changes("gnu", title="B"))
    _ask(talking, "zebra", chat="a")
    _ask(talking, "gnu", chat="b")
    (kept,) = [
        c
        for c in talking.get(f"{URL}?with_messages=true").json()["chats"]
        if c["id"] == "b"
    ]

    talking.put(URL, json={"chats": [kept]})

    assert _asked(talking) == ["gnu"]


def test_a_reply_that_ends_after_its_chat_was_deleted_leaves_no_trace(talking):
    talking.put(f"{URL}/a", json=changes("zebra"))
    talking.delete(f"{URL}/a")

    _ask(talking, "zebra", chat="a")

    assert _asked(talking) == []


def test_traces_that_could_not_be_removed_go_at_the_next_start(home, monkeypatch):
    import sqlite3

    from openjarvis.traces.store import TraceStore

    def locked(self, chat_ids):
        raise sqlite3.OperationalError("database is locked")

    with TestClient(create_app(_Talking(), "m"), base_url="http://localhost") as first:
        first.put(f"{URL}/a", json=changes("zebra"))
        _ask(first, "zebra", chat="a")
        _ask(first, "koi")
        with monkeypatch.context() as patch:
            patch.setattr(TraceStore, "forget_chats", locked)
            assert first.delete(f"{URL}/a").json() == {"deleted": True}
        assert _asked(first) == ["koi", "zebra"]

    with TestClient(create_app(_Talking(), "m"), base_url="http://localhost") as again:
        assert again.get(URL).json()["chats"] == []
        assert _asked(again) == ["koi"]


def test_only_koi_requests_are_noted_as_hers(talking):
    _ask(talking, "from the terminal")
    _ask(talking, "from Koi", from_koi=True)
    _ask(talking, "from Chat", chat="a")
    _ask(talking, "both", chat="a", from_koi=True)

    noted = {t.query: t.metadata for t in talking.app.state.trace_store.list_traces()}
    assert noted == {
        "from the terminal": {},
        "from Koi": {"from": "koi"},
        "from Chat": {"chat_id": "a"},
        "both": {"chat_id": "a"},
    }


def test_the_list_says_since_when_traces_name_their_chat(talking):
    assert talking.get(URL).json()["tracesSince"] == 0


def test_chats_work_with_traces_switched_off(talking):
    talking.app.state.trace_store = None
    talking.put(f"{URL}/a", json=changes("zebra"))
    _ask(talking, "zebra", chat="a")

    assert talking.get(URL).json()["tracesSince"] == 0
    assert talking.delete(f"{URL}/a").json() == {"deleted": True}
    assert talking.put(URL, json={"chats": []}).json() == {"count": 0}
