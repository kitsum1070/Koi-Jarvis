"""A made-up Jarvis home with data in every part a backup covers."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from openjarvis.agents.manager import AgentManager
from openjarvis.backup import store
from openjarvis.chats import ChatStore
from openjarvis.quick_lists.entries import Kind
from openjarvis.quick_lists.store import Repository
from openjarvis.reminders.store import ReminderStore
from openjarvis.scheduler.store import SchedulerStore

TOKEN = "123456789:AAExampleExampleExampleExample0123"
CONFIG = f"""\
# My settings
[server]
port = 8000  # the usual one

[channel.telegram]
bot_token = "{TOKEN}"
allowed_chat_ids = "42"
"""


class Home:
    """The data folder, and short ways to change and read what is in it."""

    def __init__(self, path: Path) -> None:
        self.path = path

    def write(self, name: str, text: str) -> None:
        target = self.path / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(text.encode("utf-8"))

    def read(self, name: str) -> str:
        return (self.path / name).read_bytes().decode("utf-8")

    def remind(self, text: str) -> None:
        reminders = ReminderStore(self.path / "reminders.db")
        reminders.add(text, 4_000_000_000)
        reminders.close()

    def add(self, title: str) -> None:
        with Repository.open(self.path / "quick_lists.db") as lists:
            lists.add(Kind.TASK, title)

    def chat(self, chat_id: str, *texts: str, at: int = 1000) -> None:
        chats = ChatStore(self.path / "chats.db")
        chats.save(
            chat_id,
            model="m",
            created_at=1,
            updated_at=at,
            messages=[
                {"id": text, "role": "user", "content": text, "timestamp": 1}
                for text in texts
            ],
        )
        chats.close()

    def delete_chat(self, chat_id: str) -> None:
        chats = ChatStore(self.path / "chats.db")
        chats.delete(chat_id)
        chats.close()

    def rows(self, name: str, query: str) -> list:
        conn = sqlite3.connect(self.path / name)
        try:
            return [row[0] for row in conn.execute(query)]
        finally:
            conn.close()

    def reminders(self) -> list[str]:
        return self.rows("reminders.db", "SELECT text FROM reminders ORDER BY id")

    def entries(self) -> list[str]:
        return self.rows("quick_lists.db", "SELECT title FROM entries ORDER BY id")

    def chats(self) -> list[str]:
        return self.rows("chats.db", "SELECT id FROM chats ORDER BY id")

    def state(self) -> dict[str, object]:
        """Everything a restore may put back, to compare before and after.

        Without the highest number each table has given, which never goes back.
        """
        files = {
            p.relative_to(self.path).as_posix(): p.read_bytes()
            for p in sorted(self.path.rglob("*"))
            if p.is_file()
            and "backups" not in p.relative_to(self.path).parts
            and not p.name.endswith((".db", "-wal", "-shm"))
        }
        dumps = {}
        for path in sorted(self.path.rglob("*.db")):
            if "backups" not in path.relative_to(self.path).parts:
                conn = sqlite3.connect(path)
                dumps[path.name] = [
                    line for line in conn.iterdump() if '"sqlite_sequence"' not in line
                ]
                conn.close()
        return {**files, **dumps}


@pytest.fixture
def home(tmp_path, monkeypatch) -> Home:
    path = tmp_path / "home"
    path.mkdir()
    monkeypatch.setenv("OPENJARVIS_HOME", str(path))
    # Tests must pass on a nearly full disk too.
    monkeypatch.setattr(store, "_SPARE_SPACE", 0)
    return Home(path)


@pytest.fixture
def full(home) -> Home:
    """A home with something in each part."""
    home.write("config.toml", CONFIG)
    home.write("USER.md", "- Likes tea\n")
    home.write("memory_facts.jsonl", '{"text": "Lives in London"}\n')
    home.write("skills/tidy/skill.toml", 'name = "tidy"\n')
    home.write("igdigest/profile.md", "Cooking\n")
    home.write("connectors/google.json", '{"refresh_token": "keep out"}')
    home.write("credentials.toml", '[web_search]\nTAVILY_API_KEY = "keep out"\n')
    home.remind("Call mum")
    home.add("Buy milk")
    home.chat("dinner", "What can I cook?")
    manager = AgentManager(str(home.path / "agents.db"))
    agent = manager.create_agent("Scout", config={"instruction": "look"})
    manager.bind_channel(agent["id"], "telegram", config={"bot_token": TOKEN})
    manager.close()
    tasks = SchedulerStore(home.path / "scheduler.db")
    tasks.save_task(
        {
            "id": "t1",
            "prompt": "Say hello",
            "schedule_type": "cron",
            "schedule_value": "0 9 * * *",
            "next_run": "2026-12-22T09:00:00+00:00",
            "last_run": "2026-12-21T09:00:00+00:00",
        }
    )
    tasks.close()
    return home
