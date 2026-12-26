"""Tests for reading PDF, Word and PowerPoint files, made here by hand."""

from __future__ import annotations

import io
import zipfile
from pathlib import Path

import pytest

from openjarvis.tools.storage import readers
from openjarvis.tools.storage.ingest import ingest_path, store_chunks

W = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
A = 'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"'
P = 'xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main"'
R = 'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"'
MC = 'xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006"'
RELS = "http://schemas.openxmlformats.org/package/2006/relationships"


def archive(parts: dict[str, str]) -> bytes:
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w", zipfile.ZIP_DEFLATED) as file:
        for name, text in parts.items():
            file.writestr(name, text)
    return data.getvalue()


def word(body: str) -> bytes:
    document = f"<w:document {W} {MC}><w:body>{body}</w:body></w:document>"
    return archive({"word/document.xml": document})


def para(text: str) -> str:
    return f"<w:p><w:r><w:t>{text}</w:t></w:r></w:p>"


def rels(**targets: str) -> str:
    links = "".join(
        f'<Relationship Id="{name}" Target="{target}"/>'
        for name, target in targets.items()
    )
    return f'<Relationships xmlns="{RELS}">{links}</Relationships>'


def slide(*lines: str) -> str:
    text = "".join(f"<a:p><a:r><a:t>{line}</a:t></a:r></a:p>" for line in lines)
    return f"<p:sld {P} {A}><p:txBody>{text}</p:txBody></p:sld>"


def deck() -> bytes:
    """Two slides, shown in the other order than they were made in."""
    return archive(
        {
            "ppt/presentation.xml": (
                f'<p:presentation {P} {R}><p:sldIdLst><p:sldId id="1" r:id="rId8"/>'
                '<p:sldId id="2" r:id="rId7"/></p:sldIdLst></p:presentation>'
            ),
            "ppt/_rels/presentation.xml.rels": rels(
                rId7="slides/slide1.xml", rId8="slides/slide2.xml"
            ),
            "ppt/slides/slide1.xml": slide("Summary", "Coreference links mentions"),
            "ppt/slides/slide2.xml": slide("Lecture 6", "共指消解"),
            "ppt/slides/_rels/slide2.xml.rels": rels(
                rId1="../notesSlides/notesSlide1.xml"
            ),
            "ppt/notesSlides/notesSlide1.xml": slide("Mention the deadline", "1"),
        }
    )


def pdf(*pages: str) -> bytes:
    """A PDF with a page for each text. An empty text is a page without any."""
    first = 4  # The numbers before it are the list, the pages and the font.
    kids = " ".join(f"{first + 2 * place} 0 R" for place in range(len(pages)))
    objects = [
        "<< /Type /Catalog /Pages 2 0 R >>",
        f"<< /Type /Pages /Kids [{kids}] /Count {len(pages)} >>",
        "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    for place, text in enumerate(pages):
        draw = f"BT /F1 12 Tf 20 100 Td ({text}) Tj ET" if text else ""
        objects += [
            "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 400 200] "
            f"/Contents {first + 2 * place + 1} 0 R "
            "/Resources << /Font << /F1 3 0 R >> >> >>",
            f"<< /Length {len(draw)} >>\nstream\n{draw}\nendstream",
        ]
    data, offsets = b"%PDF-1.4\n", []
    for number, body in enumerate(objects, 1):
        offsets.append(len(data))
        data += f"{number} 0 obj\n{body}\nendobj\n".encode()
    table = "".join(f"{offset:010d} 00000 n \n" for offset in offsets)
    size = len(objects) + 1
    end = (
        f"xref\n0 {size}\n0000000000 65535 f \n{table}"
        f"trailer\n<< /Size {size} /Root 1 0 R >>\nstartxref\n{len(data)}\n%%EOF"
    )
    return data + end.encode()


def locked_pdf() -> bytes:
    """A PDF that opens only with a password."""
    key = "00" * 32
    lock = (
        "/Encrypt << /Filter /Standard /V 1 /R 2 /Length 40 /P -4 "
        f"/O <{key}> /U <{key}> >> /ID [<{key}> <{key}>] "
    )
    return pdf("Secret").replace(b"/Root 1 0 R", lock.encode() + b"/Root 1 0 R")


def test_word_paragraphs_and_tables_in_order():
    table = (
        "<w:tbl><w:tr>"
        f"<w:tc>{para('Week')}</w:tc><w:tc>{para('Topic')}</w:tc></w:tr>"
        f"<w:tr><w:tc>{para('6')}</w:tc><w:tc>{para('共指消解')}</w:tc></w:tr></w:tbl>"
    )
    text = readers.read_bytes(
        "plan.docx", word(para("Before") + table + para("") + para("After"))
    )
    assert text == "Before\n\nWeek | Topic\n6 | 共指消解\n\nAfter"


def test_word_text_boxes_are_read_once():
    box = f"<w:txbxContent>{para('In a box')}</w:txbxContent>"
    body = (
        "<w:p><w:r><w:t>Beside</w:t></w:r><w:r><mc:AlternateContent>"
        f"<mc:Choice>{box}</mc:Choice><mc:Fallback>{box}</mc:Fallback>"
        "</mc:AlternateContent></w:r></w:p>"
        f"<w:sdt><w:sdtContent>{para('In a control')}</w:sdtContent></w:sdt>"
    )
    text = readers.read_bytes("a.docx", word(body))
    assert text == "Beside\nIn a box\n\nIn a control"


def test_slides_come_in_the_order_they_are_shown():
    assert readers.read_bytes("lecture.pptx", deck()) == (
        "Slide 1\nLecture 6\n共指消解\nNotes: Mention the deadline\n\n"
        "Slide 2\nSummary\nCoreference links mentions"
    )


def test_pdf():
    pytest.importorskip("pdfplumber")
    assert readers.read_bytes("a.pdf", pdf("Week 7 reading")) == "Week 7 reading"
    assert readers.read_bytes("a.pdf", pdf("")) == ""
    assert readers.read_bytes("a.pdf", pdf("One", "Two")) == "One\n\nTwo"
    assert readers.read_bytes("a.pdf", pdf("One", "Two"), max_pages=1) == "One"


def test_pdf_pages_can_be_numbered():
    pytest.importorskip("pdfplumber")
    scanned = readers.read_bytes("a.pdf", pdf("One", "", "Three"), number_pages=True)
    assert scanned == (
        "Page 1\nOne\n\nPage 2\n(no text, maybe a picture)\n\nPage 3\nThree"
    )
    assert readers.read_bytes("a.pdf", pdf("", ""), number_pages=True) == ""


@pytest.mark.parametrize(
    "name, data, reason",
    [
        ("a.docx", b"not a zip", "damaged"),
        ("a.docx", archive({"other.xml": "<a/>"}), "damaged"),
        ("a.docx", archive({"word/document.xml": "<broken"}), "damaged"),
        (
            "a.docx",
            archive({"word/document.xml": '<!DOCTYPE a [<!ENTITY b "c">]><a>&b;</a>'}),
            "damaged",
        ),
        ("a.pptx", word(para("x")), "damaged"),
        ("a.doc", b"\xd0\xcf\x11\xe0", "old Word file"),
        ("a.xlsx", b"PK", "Spreadsheets"),
        ("a.bin", b"text\0more", "not a text file"),
    ],
)
def test_what_cannot_be_read_says_why(name, data, reason):
    with pytest.raises(readers.UnreadableDocument, match=reason):
        readers.read_bytes(name, data)


def test_a_part_that_unpacks_to_too_much_is_refused(monkeypatch):
    monkeypatch.setattr(readers, "_MAX_PART_BYTES", 100)
    with pytest.raises(readers.UnreadableDocument, match="too large"):
        readers.read_bytes("a.docx", word(para("a" * 1000)))


def test_text_files_from_windows():
    assert readers.read_bytes("a.txt", "論文".encode("utf-16")) == "論文"
    assert readers.read_bytes("a.txt", "\ufeffone\r\ntwo".encode()) == "one\ntwo"


def test_a_folder_of_documents(tmp_path: Path):
    (tmp_path / "plan.docx").write_bytes(word(para("The plan")))
    (tmp_path / "lecture.pptx").write_bytes(deck())
    (tmp_path / "old.doc").write_bytes(b"\xd0\xcf\x11\xe0\0\0")
    (tmp_path / "~$plan.docx").write_bytes(b"\0marker")
    (tmp_path / "empty.docx").write_bytes(word(""))
    (tmp_path / "data.bin").write_bytes(b"\0" * 100)
    skipped: dict[str, str] = {}
    chunks = ingest_path(
        tmp_path, on_skip=lambda path, reason: skipped.update({path.name: reason})
    )

    assert {Path(c.source).name for c in chunks} == {"plan.docx", "lecture.pptx"}
    assert not any("PK" in c.content or "<w:" in c.content for c in chunks)
    assert skipped.keys() == {"old.doc", "empty.docx", "data.bin"}
    assert "no text" in skipped["empty.docx"]


def test_adding_a_file_again_replaces_it(tmp_path: Path):
    from openjarvis.tools.storage.sqlite import SQLiteMemory

    memory = SQLiteMemory(tmp_path / "memory.db")
    memory.store("I like tea")
    file = tmp_path / "plan.docx"
    for text in ("The first plan", "The second plan"):
        file.write_bytes(word(para(text)))
        assert len(store_chunks(memory, ingest_path(file))) == 1
    assert memory.count() == 2
    assert [r.content for r in memory.retrieve("plan")] == ["The second plan"]
