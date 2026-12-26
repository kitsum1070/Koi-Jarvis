"""Tests for adding files on the Data Sources page."""

from __future__ import annotations

import pytest

pytest.importorskip("fastapi")

from fastapi import FastAPI  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from openjarvis.connectors.store import KnowledgeStore  # noqa: E402
from openjarvis.server import upload_router  # noqa: E402
from tests.memory.test_readers import deck, para, word  # noqa: E402


@pytest.fixture
def store(tmp_path, monkeypatch):
    path = tmp_path / "knowledge.db"
    monkeypatch.setattr(upload_router, "_get_store", lambda: KnowledgeStore(path))
    return KnowledgeStore(path)


@pytest.fixture
def upload(store):
    app = FastAPI()
    app.include_router(upload_router.router)
    client = TestClient(app)

    def send(*files, title=""):
        return client.post(
            "/v1/connectors/upload/ingest/files",
            files=[("files", file) for file in files],
            data={"title": title} if title else {},
        )

    send.client = client
    return send


def test_word_and_powerpoint_files_are_read(store, upload):
    reply = upload(("計劃.docx", word(para("論文大綱"))), ("week6.pptx", deck()))
    assert reply.status_code == 200
    assert reply.json()["files_added"] == 2 and reply.json()["skipped"] == []
    assert store.retrieve("大綱")[0].metadata["title"] == "計劃.docx"
    assert store.retrieve("coreference")[0].metadata["doc_type"] == "pptx"


PLAN = "The plan has four chapters. The first one is about words and what they mean."


def test_the_same_file_again_is_not_added_twice(store, upload):
    upload(("plan.docx", word(para(PLAN))))
    again = upload(("plan.docx", word(para(PLAN)))).json()
    assert (again["files_added"], again["unchanged"]) == (0, ["plan.docx"])
    assert again["kept_apart"] == [] and store.count() == 1


def bill(month: str, amount: str) -> bytes:
    """A made-up bill. Two months differ only in dates and amounts."""
    return (
        f"Northgate Water, account 0042 for Flat 3, 18 Example Road.\n\n"
        f"Bill for {month}. Water used and standing charge: {amount}.\n\n"
        "Pay by direct debit, by card on our site, or at any post office. "
        "If you are moving home, tell us the date and the meter reading. "
        "For help with paying, call the number on the back of this bill."
    ).encode()


def test_next_months_bill_does_not_remove_last_months(store, upload):
    upload(("bill.txt", bill("November 2026", "31.20 pounds")))
    reply = upload(("bill.txt", bill("December 2026", "29.75 pounds"))).json()
    assert reply["files_added"] == 1 and reply["unchanged"] == []
    [kept] = reply["kept_apart"]
    assert (kept["file"], kept["title"]) == ("bill.txt", "bill (2).txt")
    assert [old["title"] for old in kept["earlier"]] == ["bill.txt"]
    found = {r.metadata["title"]: r.content for r in store.retrieve("standing charge")}
    assert "November 2026" in found["bill.txt"]
    assert "December 2026" in found["bill (2).txt"]


def test_an_edited_file_is_kept_beside_the_first(store, upload):
    upload(("plan.docx", word(para(PLAN))))
    again = upload(("plan.docx", word(para(PLAN + " It is due in May.")))).json()
    assert again["files_added"] == 1 and store.count() == 2
    assert again["kept_apart"][0]["title"] == "plan (2).docx"


def test_different_files_with_one_name_are_all_kept(store, upload):
    upload(("notes.txt", b"Syntax trees show how a sentence is built."))
    other = "Word vectors place words near others like them."
    reply = upload(("notes.txt", other.encode()), ("notes.txt", PLAN.encode())).json()
    assert [kept["title"] for kept in reply["kept_apart"]] == [
        "notes (2).txt",
        "notes (3).txt",
    ]
    # The newest of the earlier ones comes first.
    assert [old["title"] for old in reply["kept_apart"][1]["earlier"]] == [
        "notes (2).txt",
        "notes.txt",
    ]
    titles = {r.content: r.metadata["title"] for r in store.retrieve("words sentence")}
    assert titles[other] == "notes (2).txt" and len(titles) == 3


@pytest.fixture
def replace(store, upload):
    def send(new, earlier):
        return upload.client.post(
            "/v1/connectors/upload/replace", json={"id": new, "earlier": earlier}
        )

    return send


def test_the_earlier_file_goes_only_when_the_user_chooses(store, upload, replace):
    upload(("bill.txt", bill("November 2026", "31.20 pounds")))
    upload(("bill.txt", bill("December 2026", "29.75 pounds")))
    [third] = upload(("bill.txt", bill("January 2027", "30.10 pounds"))).json()[
        "kept_apart"
    ]
    december, november = third["earlier"]
    assert december["added"] >= november["added"]

    reply = replace(third["id"], december["id"])
    assert reply.status_code == 200 and reply.json() == {"title": "bill (3).txt"}
    found = {r.metadata["title"] for r in store.retrieve("standing charge")}
    assert found == {"bill.txt", "bill (3).txt"}

    # A higher number stays the newer file, also after one has gone.
    [fourth] = upload(("bill.txt", bill("February 2027", "28 pounds"))).json()[
        "kept_apart"
    ]
    assert fourth["title"] == "bill (4).txt"


def test_only_an_earlier_upload_of_the_same_file_can_be_replaced(
    store, upload, replace
):
    upload(("bill.txt", bill("November 2026", "31.20 pounds")))
    [newer] = upload(("bill.txt", bill("December 2026", "29.75 pounds"))).json()[
        "kept_apart"
    ]
    older = newer["earlier"][0]["id"]
    store.store("A pasted note", source="upload", doc_type="paste", doc_id="pasted")
    store.store("Mail", source="gmail", doc_type="email", doc_id="mail")
    upload(("other.txt", b"Another file altogether."))
    other = store._conn.execute(
        "SELECT doc_id FROM knowledge_chunks WHERE title = 'other.txt'"
    ).fetchone()[0]
    before = store.count()

    assert replace(newer["id"], "gone").status_code == 404
    assert replace("gone", older).status_code == 404
    for earlier in ("pasted", "mail"):
        assert replace(newer["id"], earlier).status_code == 404
    assert replace(newer["id"], other).status_code == 400
    assert replace(newer["id"], newer["id"]).status_code == 400
    # The older one cannot take the place of the newer one.
    assert replace(older, newer["id"]).status_code == 400
    assert store.count() == before


def test_files_that_share_a_title_are_kept_apart(store, upload):
    upload(("week1.txt", b"syntax trees"), ("week2.txt", b"word vectors"), title="NLP")
    third = upload(("week3.txt", b"attention"), title="NLP").json()
    assert third["kept_apart"] == []
    assert store.count() == 3


def test_an_upload_from_an_older_version_counts_as_the_same_file(store, upload):
    store.store(PLAN, source="upload", doc_type="txt", title="notes.txt")
    store.store(f"Pasted. {PLAN}", source="upload", doc_type="paste", title="notes.txt")
    assert upload(("notes.txt", PLAN.encode())).json()["unchanged"] == ["notes.txt"]
    assert store.count() == 2


def test_one_bad_file_does_not_stop_the_others(store, upload):
    reply = upload(("a.txt", b"good text"), ("b.docx", b"junk"), ("c.xlsx", b"PK"))
    assert reply.status_code == 200
    assert reply.json()["files_added"] == 1
    reasons = {s["file"]: s["reason"] for s in reply.json()["skipped"]}
    assert "damaged" in reasons["b.docx"] and "Spreadsheets" in reasons["c.xlsx"]


def test_nothing_readable_is_an_error_with_the_reason(store, upload):
    reply = upload(("scan.docx", word("")))
    assert reply.status_code == 400
    assert "scan.docx: It has no text" in reply.json()["detail"]
    assert "Unsupported file type" in upload(("a.zip", b"PK3")).json()["detail"]
    assert store.count() == 0
