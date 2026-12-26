"""The database that keeps the dashboard's chats."""

from __future__ import annotations

import sqlite3
import threading

import pytest

from openjarvis.chats import ChatDeleted, ChatStore


def message(message_id, content="hi", role="user", **more):
    return {"id": message_id, "role": role, "content": content, "timestamp": 1, **more}


def save(store, chat_id="a", *messages, at=100, title=None):
    return store.save(
        chat_id,
        title=title,
        model="m",
        created_at=50,
        updated_at=at,
        messages=messages,
    )


def texts(store, chat_id="a"):
    return [m["content"] for m in store.get(chat_id)["messages"]]


@pytest.fixture
def store(tmp_path):
    with_path = ChatStore(tmp_path / "chats.db")
    yield with_path
    with_path.close()


def test_a_chat_is_there_after_a_restart(tmp_path):
    first = ChatStore(tmp_path / "chats.db")
    reply = message(
        "2", "It is 3°", "assistant", toolCalls=[{"id": "t", "result": "冷"}]
    )
    save(first, "a", message("1", "How cold is it?"), reply, title="How cold")
    first.close()

    again = ChatStore(tmp_path / "chats.db")
    assert again.id == first.id
    assert again.get("a") == {
        "id": "a",
        "title": "How cold",
        "model": "m",
        "createdAt": 50,
        "updatedAt": 100,
        "messages": [message("1", "How cold is it?"), reply],
    }
    again.close()


def test_a_database_started_afresh_has_another_id(tmp_path):
    ids = set()
    for name in ("one.db", "two.db"):
        store = ChatStore(tmp_path / name)
        ids.add(store.id)
        store.close()
    assert len(ids) == 2


def test_saving_again_changes_nothing(store):
    for _ in range(3):
        assert save(store, "a", message("1"), message("2")) == 2
    assert [c["messageCount"] for c in store.summaries()] == [2]


def test_two_tabs_can_add_to_one_chat(store):
    save(store, "a", message("1", "start"))
    save(store, "a", message("2", "from one tab"), at=200)
    save(store, "a", message("3", "from another"), at=150)
    assert texts(store) == ["start", "from one tab", "from another"]
    assert store.get("a")["updatedAt"] == 200


def test_an_older_copy_adds_what_is_missing_and_undoes_nothing(store):
    save(store, "a", message("1"), message("2", "whole reply"), at=300, title="New")
    save(
        store,
        "a",
        message("1"),
        message("2", "half a re"),
        message("3", "only there"),
        at=200,
        title="Old",
    )
    assert texts(store) == ["hi", "whole reply", "only there"]
    assert store.get("a")["title"] == "New"


def test_a_reply_is_replaced_as_it_grows_and_keeps_its_place(store):
    save(store, "a", message("1", "It"), message("2", "next"))
    save(store, "a", message("1", "It is cold"), at=101)
    assert texts(store) == ["It is cold", "next"]


def test_a_title_stays_when_none_is_given(store):
    save(store)
    assert store.get("a")["title"] == "New chat"
    save(store, title="Weather", at=101)
    save(store, "a", message("1"), at=102)
    assert store.get("a")["title"] == "Weather"


def test_a_deleted_chat_stays_deleted(store):
    save(store, "a", message("1"))
    save(store, "b", message("1", "other"))
    assert store.delete("a") is True
    with pytest.raises(ChatDeleted):
        save(store, "a", message("1"), at=10**13)
    assert store.get("a") is None
    assert texts(store, "b") == ["other"]


def test_a_chat_deleted_before_it_was_moved_here_does_not_arrive_later(store):
    assert store.delete("a") is False
    with pytest.raises(ChatDeleted):
        save(store, "a", message("1"))


def test_deleted_text_is_gone_from_the_disk(store, tmp_path):
    save(store, "a", message("1", "a very private sentence"), title="private title")
    store.delete("a")
    for file in tmp_path.iterdir():
        content = file.read_bytes()
        assert b"private" not in content, file.name


def test_half_an_emoji_does_not_stop_a_chat(store):
    save(store, "a", message("1", "cut \ud83d", note="\udc00"), title="Hello \ud83d")
    save(store, "b", message("1", "whole \ud83d\ude00"))
    assert store.get("a")["title"] == "Hello \ufffd"
    assert texts(store) == ["cut \ufffd"]
    assert texts(store, "b") == ["whole \U0001f600"]


def test_a_failed_save_leaves_nothing_behind(store):
    with pytest.raises(KeyError):
        save(store, "a", message("1"), {"content": "no id"})
    assert store.get("a") is None


def whole(chat_id, *messages, title="T"):
    return {
        "id": chat_id,
        "title": title,
        "model": "m",
        "createdAt": 1,
        "updatedAt": 2,
        "messages": list(messages),
    }


def test_replacing_brings_back_only_what_is_in_the_file(store):
    for chat_id in ("a", "b", "c"):
        save(store, chat_id, message("1", "before"))
    store.delete("a")
    store.replace([whole("a", message("1", "back")), whole("b", message("9", "new"))])
    assert texts(store) == ["back"]
    assert texts(store, "b") == ["new"]
    assert save(store, "a", message("2"), at=3) == 2
    with pytest.raises(ChatDeleted):
        save(store, "c")


def test_replacing_that_fails_keeps_every_chat(store):
    save(store, "a", message("1", "keep"))
    with pytest.raises(KeyError):
        store.replace([whole("b"), {"id": "broken"}])
    assert [c["id"] for c in store.everything()] == ["a"]
    assert texts(store) == ["keep"]


def test_everything_has_each_message_in_its_own_chat(store):
    save(store, "a", message("1", "a1"), message("2", "a2"), at=1)
    save(store, "b", message("1", "b1"), at=2)
    assert [
        (c["id"], [m["content"] for m in c["messages"]]) for c in store.everything()
    ] == [("b", ["b1"]), ("a", ["a1", "a2"])]


def test_saves_at_the_same_time_all_arrive(store):
    def write(tab):
        for n in range(20):
            save(store, "a", message(f"{tab}-{n}"), at=n)

    tabs = [threading.Thread(target=write, args=(tab,)) for tab in range(5)]
    for tab in tabs:
        tab.start()
    for tab in tabs:
        tab.join()
    assert store.summaries()[0]["messageCount"] == 100


def test_a_database_of_a_newer_version_is_left_alone(tmp_path):
    path = tmp_path / "chats.db"
    ChatStore(path).close()
    with sqlite3.connect(path) as conn:
        conn.execute("PRAGMA user_version = 99")
    conn.close()
    with pytest.raises(sqlite3.DatabaseError, match="newer version"):
        ChatStore(path)
