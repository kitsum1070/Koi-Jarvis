"""The text of a document: PDF, Word, PowerPoint or plain text.

Used wherever a file is read for its words: adding files or folders to memory,
uploads on the Data Sources page, mail attachments and ``file_read``. Word and
PowerPoint files are zip archives of XML, so they need no extra package. PDFs
need ``pdfplumber`` (the ``memory-pdf`` extra, which ``scripts/setup.ps1``
installs).
"""

from __future__ import annotations

import io
import posixpath
import re
import zipfile
from pathlib import Path
from typing import Iterator
from xml.etree import ElementTree

#: What an upload may be, and what is described as readable.
DOCUMENT_SUFFIXES = (".pdf", ".docx", ".pptx")
TEXT_SUFFIXES = (".txt", ".md", ".csv")

NO_PDF_READER = (
    "Reading PDFs is not set up (pdfplumber is missing). "
    "Run: uv sync --inexact --extra memory-pdf"
)
NO_TEXT = "It has no text. It may be a scan"
DAMAGED = "It is damaged or protected with a password"

# Files that hold text but that nothing here can read. Taken as plain text they
# would fill the index with code.
_UNSUPPORTED = {
    ".doc": "It is an old Word file. Save it as .docx first",
    ".dot": "It is an old Word file. Save it as .docx first",
    ".ppt": "It is an old PowerPoint file. Save it as .pptx first",
    ".pps": "It is an old PowerPoint file. Save it as .pptx first",
    ".xls": "Spreadsheets cannot be read yet. Save it as .csv first",
    ".xlsx": "Spreadsheets cannot be read yet. Save it as .csv first",
    ".xlsm": "Spreadsheets cannot be read yet. Save it as .csv first",
    ".ods": "Spreadsheets cannot be read yet. Save it as .csv first",
    ".odt": "OpenDocument files cannot be read yet. Save it as .docx first",
    ".odp": "OpenDocument files cannot be read yet. Save it as .pptx first",
    ".rtf": "RTF files cannot be read yet. Save it as .docx first",
    ".pages": "Pages files cannot be read yet. Save it as .docx first",
    ".key": "Keynote files cannot be read yet. Save it as .pptx first",
    ".epub": "E-books cannot be read yet",
}

# A small archive can unpack to gigabytes. No real document has a part this big.
_MAX_PART_BYTES = 64 * 1024 * 1024
_PEEK_BYTES = 8192

_WORD = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
_DRAWING = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
_SLIDES = "{http://schemas.openxmlformats.org/presentationml/2006/main}"
_LINK = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"
# The same text box again, for old versions of Office.
_FALLBACK = "{http://schemas.openxmlformats.org/markup-compatibility/2006}Fallback"


class UnreadableDocument(ValueError):
    """A file that cannot be read. The message says why, in plain words."""


def read_file(path: Path) -> str:
    """The text of the file at *path*.

    Raises ``UnreadableDocument`` when it holds no text that can be read, and
    ``ImportError`` for a PDF when the package that reads them is missing.
    """
    suffix = path.suffix.lower()
    if suffix not in DOCUMENT_SUFFIXES:
        # Look at the start before reading a file that may be a huge disk image.
        with path.open("rb") as file:
            _refuse(suffix, file.read(_PEEK_BYTES))
    return read_bytes(path.name, path.read_bytes())


def read_pages(path: Path, wanted: str = "", enough: int | None = None) -> str:
    """The text of the pages *wanted* ("3", "1-5" or "1,3") of the PDF at *path*.

    Each page starts with its number, or without *wanted* the whole PDF is read
    as ``read_file`` does. After *enough* characters the reading stops at the end
    of a page, and the last line says which pages were read. Raises
    ``UnreadableDocument`` when the PDF has none of the pages.
    """
    return _read_pdf(path.read_bytes(), None, bool(wanted), wanted, enough)


def page_numbers(wanted: str, total: int) -> list[int]:
    """The pages in *wanted* ("1-5", "1,3,5"), counted from 0, of *total* pages."""
    found: set[int] = set()
    for part in wanted.split(","):
        if not part.strip():
            continue
        first, dash, last = part.partition("-")
        start = int(first)
        found.update(range(max(1, start), min(total, int(last) if dash else start) + 1))
    return [number - 1 for number in sorted(found)]


def read_bytes(
    name: str,
    data: bytes,
    max_pages: int | None = None,
    *,
    number_pages: bool = False,
) -> str:
    """The text of a file called *name* with the content *data*.

    Of a PDF, only the first *max_pages* if that is given. With *number_pages*,
    each page of a PDF starts with its number, and one without text says so.
    """
    suffix = Path(name).suffix.lower()
    if suffix == ".pdf":
        return _read_pdf(data, max_pages, number_pages)
    if suffix in (".docx", ".pptx"):
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                read = _read_word if suffix == ".docx" else _read_slides
                return read(archive)
        except (zipfile.BadZipFile, KeyError, ElementTree.ParseError) as exc:
            raise UnreadableDocument(DAMAGED) from exc
        except (RuntimeError, NotImplementedError, OSError, EOFError) as exc:
            # An encrypted or damaged part of the archive.
            raise UnreadableDocument(DAMAGED) from exc
    _refuse(suffix, data[:_PEEK_BYTES])
    return _decode(data)


def _refuse(suffix: str, start: bytes) -> None:
    if suffix in _UNSUPPORTED:
        raise UnreadableDocument(_UNSUPPORTED[suffix])
    if b"\0" in start and not start.startswith((b"\xff\xfe", b"\xfe\xff")):
        raise UnreadableDocument("It is not a text file")


def _decode(data: bytes) -> str:
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        text = data.decode("utf-16", errors="replace")
    else:
        try:
            text = data.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = data.decode("latin-1")
    return text.replace("\r\n", "\n").replace("\r", "\n")


# ----------------------------------------------------------------------------
# PDF
# ----------------------------------------------------------------------------


def _pages_there(wanted: str, total: int) -> list[int]:
    try:
        numbers = page_numbers(wanted, total)
    except ValueError:
        raise UnreadableDocument(
            f"It has {total} pages, and '{wanted}' is none of their numbers. "
            "Write it as 3 or 1-5"
        ) from None
    if not numbers:
        raise UnreadableDocument(f"It has {total} pages, so there is no {wanted}")
    return numbers


def _read_pdf(
    data: bytes,
    max_pages: int | None,
    number_pages: bool,
    wanted: str = "",
    enough: int | None = None,
) -> str:
    try:
        import pdfplumber
    except ImportError:
        raise ImportError(NO_PDF_READER) from None
    pages: list[str] = []
    length = 0
    try:
        with pdfplumber.open(io.BytesIO(data)) as pdf:
            total = len(pdf.pages)
            numbers = range(total)[:max_pages]
            if wanted:
                numbers = _pages_there(wanted, total)
            for number in numbers:
                page = pdf.pages[number]
                pages.append(page.extract_text() or "")
                page.close()  # otherwise every page stays in memory
                length += len(pages[-1])
                if enough is not None and length >= enough:
                    break
    except UnreadableDocument:
        raise
    except Exception as exc:  # noqa: BLE001 - the reader raises many kinds
        raise UnreadableDocument(DAMAGED) from exc
    if number_pages and any(page.strip() for page in pages):
        pages = [
            f"Page {number + 1}\n{page.strip() or '(no text, maybe a picture)'}"
            for number, page in zip(numbers, pages)
        ]
    if len(pages) < len(numbers):
        last = numbers[len(pages) - 1] + 1
        pages.append(
            f"[This ends with page {last} of {total}. The pages after that were not "
            "read. Ask for them by their numbers.]"
        )
    return "\n\n".join(page for page in pages if page.strip())


# ----------------------------------------------------------------------------
# Word and PowerPoint
# ----------------------------------------------------------------------------


def _part(archive: zipfile.ZipFile, name: str) -> ElementTree.Element:
    if archive.getinfo(name).file_size > _MAX_PART_BYTES:
        raise UnreadableDocument("It is too large")
    data = archive.read(name)
    if b"<!DOCTYPE" in data[:2048]:
        raise UnreadableDocument(DAMAGED)  # Office never writes one
    return ElementTree.fromstring(data)


def _links(archive: zipfile.ZipFile, name: str) -> dict[str, str]:
    """The other parts that the part *name* links to, by the id of the link."""
    folder, file = posixpath.split(name)
    try:
        links = _part(archive, f"{folder}/_rels/{file}.rels")
    except KeyError:
        return {}
    return {
        link.get("Id", ""): posixpath.normpath(
            posixpath.join("/" + folder, link.get("Target", ""))
        ).lstrip("/")
        for link in links
    }


def _paragraph(element: ElementTree.Element, namespace: str) -> str:
    """The text of one paragraph, with the text boxes that hang from it."""
    parts: list[str] = []

    def walk(node: ElementTree.Element) -> None:
        for child in node:
            if child.tag == _FALLBACK:
                continue
            if child.tag == f"{namespace}t":
                parts.append(child.text or "")
            elif child.tag == f"{namespace}tab":
                parts.append("\t")
            elif child.tag in (f"{namespace}br", f"{namespace}cr"):
                parts.append("\n")
            elif child.tag == f"{namespace}p":
                parts.append("\n")
                walk(child)
            elif child.tag != f"{namespace}pPr":
                walk(child)

    walk(element)
    return "".join(parts).strip()


def _word_blocks(body: ElementTree.Element) -> Iterator[str]:
    """The paragraphs and tables of a Word file, in order."""
    for child in body:
        if child.tag == f"{_WORD}p":
            yield _paragraph(child, _WORD)
        elif child.tag == f"{_WORD}tbl":
            rows = []
            for row in child.iter(f"{_WORD}tr"):
                cells = [
                    " ".join(filter(None, _word_blocks(cell)))
                    for cell in row.iter(f"{_WORD}tc")
                ]
                rows.append(" | ".join(cells))
            yield "\n".join(rows)
        else:
            # A content control, a table of contents or an inserted change.
            yield from _word_blocks(child)


def _read_word(archive: zipfile.ZipFile) -> str:
    body = _part(archive, "word/document.xml").find(f"{_WORD}body")
    if body is None:
        return ""
    return "\n\n".join(block for block in _word_blocks(body) if block.strip())


def _slide_text(slide: ElementTree.Element) -> str:
    lines = []
    for paragraph in slide.iter(f"{_DRAWING}p"):
        line = _paragraph(paragraph, _DRAWING)
        if line:
            lines.append(line)
    return "\n".join(lines)


def _read_slides(archive: zipfile.ZipFile) -> str:
    deck = "ppt/presentation.xml"
    links = _links(archive, deck)
    slides = []
    # The files are numbered in the order the slides were made. This is the
    # order they are shown in.
    for number, entry in enumerate(_part(archive, deck).iter(f"{_SLIDES}sldId"), 1):
        name = links.get(entry.get(_LINK, ""), "")
        text = _slide_text(_part(archive, name))
        for linked in _links(archive, name).values():
            if re.search(r"/notesSlide\d+\.xml$", linked):
                notes = _slide_text(_part(archive, linked))
                notes = re.sub(rf"\s*\b{number}$", "", notes)  # the slide's number
                if notes:
                    text += f"\nNotes: {notes}"
        if text.strip():
            slides.append(f"Slide {number}\n{text.strip()}")
    return "\n\n".join(slides)


__all__ = [
    "DAMAGED",
    "DOCUMENT_SUFFIXES",
    "NO_PDF_READER",
    "NO_TEXT",
    "TEXT_SUFFIXES",
    "UnreadableDocument",
    "read_bytes",
    "read_file",
]
