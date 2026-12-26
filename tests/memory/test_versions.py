"""Tests for replacing a file that was added before, and only that file."""

from __future__ import annotations

import pytest

from openjarvis.tools.storage.chunking import Chunk, chunk_text
from openjarvis.tools.storage.ingest import store_chunks
from openjarvis.tools.storage.sqlite import SQLiteMemory
from openjarvis.tools.storage.versions import (
    is_new_version,
    names_folder,
    names_same_file,
    same_text,
)

LECTURE = "\n\n".join(
    f"Point {n} of the lecture explains case {n} with example {n} from the book."
    for n in range(200)
)
FULL = r"D:\Study\Module A\week1.pdf"


@pytest.fixture
def memory(tmp_path):
    return SQLiteMemory(tmp_path / "memory.db")


def add(memory, source, text):
    store_chunks(memory, chunk_text(text, source=source))


@pytest.mark.parametrize(
    ("relative", "fits"),
    [
        (r"Module A\week1.pdf", True),
        ("module a/week1.pdf", True),
        ("week1.pdf", True),
        (r"A\week1.pdf", False),
        ("k1.pdf", False),
        (r"Module B\week1.pdf", False),
        (r"\Module A\week1.pdf", False),
        (FULL, False),
        ("", False),
    ],
)
def test_a_relative_path_fits_by_whole_names(relative, fits):
    assert names_same_file(relative, FULL) is fits


def test_an_edited_text_is_a_new_version_and_another_text_is_not():
    old = [c.content for c in chunk_text(LECTURE)]
    longer = [c.content for c in chunk_text(f"A new start.\n\n{LECTURE}")]
    assert is_new_version(old, old) and is_new_version(old, longer)
    assert not is_new_version(longer[:1], ["A new start for something else."])
    assert not is_new_version(["PK \\x03"], ["The plan"])
    assert not is_new_version([], old) and not is_new_version(["..."], old)
    assert is_new_version(["論文大綱第一章"], ["論文大綱第一章，還有第二章"])
    assert not is_new_version(["論文大綱第一章"], ["購物清單：牛奶和雞蛋"])


def test_a_full_path_replaces_the_copy_with_a_relative_one(memory):
    add(memory, r"Module A\week1.pdf", LECTURE)
    add(memory, r"Module A\week2.pdf", "Another lecture about trees.")
    before = memory.count()
    add(memory, FULL, LECTURE)
    assert memory.count() == before
    assert sorted(memory.sources()) == [FULL, r"Module A\week2.pdf"]


def test_the_same_path_in_another_place_is_not_replaced(memory):
    add(memory, r"Module A\week1.pdf", "Another course with the same folder names.")
    add(memory, FULL, LECTURE)
    assert len(memory.sources()) == 2


def test_the_same_text_however_it_was_split():
    assert same_text(
        ["Pay 31.20 by  Friday.", "Thank you."], ["Pay 31.20 by Friday. Thank you."]
    )
    assert not same_text(["Pay 31.20 by Friday."], ["Pay 29.75 by Friday."])
    assert not same_text(["Pay -5"], ["Pay +5"]) and not same_text([], [])
    assert names_folder(r"Module A\week1.pdf") and names_folder("a/b.txt")
    assert not names_folder("week1.pdf") and not names_folder("")


BILL = (
    "Northgate Water, account 0042. Bill for {}. Amount due: {} pounds. Pay by "
    "direct debit, by card on our site, or at any post office near you."
)


def test_a_bare_file_name_is_replaced_only_by_the_same_text(memory):
    add(memory, "bill.txt", BILL.format("November", "31.20"))
    add(memory, r"D:\Bills\2026-12\bill.txt", BILL.format("December", "29.75"))
    assert len(memory.sources()) == 2
    assert memory.retrieve("November")

    replaced = []
    store_chunks(
        memory,
        chunk_text(
            BILL.format("November", "31.20"), source=r"D:\Bills\2026-11\bill.txt"
        ),
        on_replaced=lambda old, new: replaced.append((old, new)),
    )
    assert replaced == [("bill.txt", r"D:\Bills\2026-11\bill.txt")]
    assert "bill.txt" not in memory.sources() and len(memory.sources()) == 2


def test_an_edited_file_in_its_folder_is_still_replaced(memory):
    add(memory, r"Module A\week1.pdf", LECTURE)
    add(memory, FULL, f"{LECTURE}\n\nOne more point was added after the lecture.")
    assert memory.sources() == [FULL]


def test_nothing_is_replaced_when_two_older_copies_fit(memory):
    add(memory, r"Module A\week1.pdf", LECTURE)
    add(memory, "week1.pdf", LECTURE)
    add(memory, FULL, LECTURE)
    assert len(memory.sources()) == 3


def test_a_source_named_in_the_metadata_only_is_found(memory):
    memory.store(LECTURE, metadata={"source": r"Module A\week1.pdf"})
    memory.store("I like tea")
    add(memory, FULL, LECTURE)
    assert memory.sources() == [FULL]
    assert memory.retrieve("tea")


def test_a_store_without_replacing_keeps_working():
    class Plain:
        def store(self, content, *, source, metadata):
            return f"{source}:{content}"

    assert store_chunks(Plain(), [Chunk("x", source="a")]) == {"a": ["a:x"]}
