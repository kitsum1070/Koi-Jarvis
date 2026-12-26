"""Upload / Paste router for ingesting documents into the knowledge store."""

from __future__ import annotations

import logging
import re
import uuid
from pathlib import Path
from typing import Dict, List, Optional

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from pydantic import BaseModel

from openjarvis.connectors.store import KnowledgeStore
from openjarvis.core.config import DEFAULT_CONFIG_DIR
from openjarvis.tools.storage import readers
from openjarvis.tools.storage.versions import same_text

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/v1/connectors/upload", tags=["upload"])

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

_ALLOWED_EXTENSIONS = {*readers.TEXT_SUFFIXES, *readers.DOCUMENT_SUFFIXES}


def _chunk_text(text: str, max_chars: int = 1000) -> List[str]:
    """Split *text* into ~max_chars pieces at paragraph boundaries."""
    paragraphs = text.split("\n\n")
    chunks: List[str] = []
    current = ""
    for para in paragraphs:
        para = para.strip()
        if not para:
            continue
        if current and len(current) + len(para) + 2 > max_chars:
            chunks.append(current.strip())
            current = para
        else:
            current = f"{current}\n\n{para}" if current else para
    if current.strip():
        chunks.append(current.strip())
    # Guard against very large paragraphs that exceed max_chars
    final: List[str] = []
    for chunk in chunks:
        while len(chunk) > max_chars:
            # Find last space within limit
            split_at = chunk.rfind(" ", 0, max_chars)
            if split_at == -1:
                split_at = max_chars
            final.append(chunk[:split_at].strip())
            chunk = chunk[split_at:].strip()
        if chunk:
            final.append(chunk)
    return final


def _get_store() -> KnowledgeStore:
    """Return a KnowledgeStore pointing at the default knowledge DB."""
    db_path = DEFAULT_CONFIG_DIR / "knowledge.db"
    return KnowledgeStore(db_path=db_path)


# ---------------------------------------------------------------------------
# Schemas
# ---------------------------------------------------------------------------


class PasteRequest(BaseModel):
    title: str = ""
    content: str


class SkippedFile(BaseModel):
    file: str
    reason: str


class EarlierFile(BaseModel):
    id: str
    title: str
    # When it was uploaded, in seconds since 1970.
    added: float


class KeptApart(BaseModel):
    file: str
    title: str
    id: str = ""
    # The other uploads with this file name, the newest first.
    earlier: List[EarlierFile] = []


class IngestResponse(BaseModel):
    chunks_added: int
    source: str = "upload"
    # For files: how many went in, the ones that were there already with the
    # same text, the ones left out, and the ones that share their name with a
    # different file, with the title they got instead.
    files_added: int = 0
    unchanged: List[str] = []
    skipped: List[SkippedFile] = []
    kept_apart: List[KeptApart] = []


class ReplaceRequest(BaseModel):
    id: str
    earlier: str


class ReplaceResponse(BaseModel):
    title: str


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------


@router.post("/ingest", response_model=IngestResponse)
async def ingest_paste(body: PasteRequest) -> IngestResponse:
    """Ingest pasted text into the knowledge store."""
    text = body.content.strip()
    if not text:
        raise HTTPException(status_code=400, detail="Content is empty")

    store = _get_store()
    doc_id = str(uuid.uuid4())
    chunks = _chunk_text(text)

    for idx, chunk in enumerate(chunks):
        store.store(
            chunk,
            source="upload",
            doc_type="paste",
            doc_id=doc_id,
            title=body.title or "Pasted text",
            chunk_index=idx,
        )

    logger.info("Ingested %d chunks from pasted text (doc_id=%s)", len(chunks), doc_id)
    return IngestResponse(chunks_added=len(chunks))


_FILE_NAME = "COALESCE(json_extract(metadata, '$.filename'), title)"


def _earlier_copies(store: KnowledgeStore, filename: str) -> Dict[str, List[str]]:
    """The text of each document that an upload called *filename* made before.

    Uploads from before the file name was kept are known by their title, which
    was the file name unless the user gave another.
    """
    rows = store._conn.execute(
        "SELECT doc_id, content FROM knowledge_chunks "
        f"WHERE source = 'upload' AND doc_type != 'paste' AND {_FILE_NAME} = ? "
        "ORDER BY chunk_index",
        (filename,),
    ).fetchall()
    copies: Dict[str, List[str]] = {}
    for doc_id, content in rows:
        copies.setdefault(doc_id, []).append(content)
    return copies


def _uploads(store: KnowledgeStore, doc_ids: List[str]) -> List[EarlierFile]:
    """The uploaded files *doc_ids*, the newest first."""
    marks = ", ".join("?" * len(doc_ids))
    rows = store._conn.execute(
        "SELECT doc_id, title, MIN(created_at) FROM knowledge_chunks "
        f"WHERE doc_id IN ({marks}) GROUP BY doc_id ORDER BY 3 DESC, MAX(rowid) DESC",
        doc_ids,
    ).fetchall()
    return [EarlierFile(id=row[0], title=row[1], added=row[2]) for row in rows]


def _free_title(store: KnowledgeStore, title: str) -> str:
    """*title*, or "notes (2).docx" when there already is a "notes.docx".

    The number is one above the highest in use, so that of two files with one
    name the higher number is always the newer.
    """
    name = Path(title)
    # A title such as "Dr. Lee" has no ending.
    ending = name.suffix if name.suffix.lower() in _ALLOWED_EXTENSIONS else ""
    start = title.removesuffix(ending)
    taken = store._conn.execute(
        "SELECT DISTINCT title FROM knowledge_chunks "
        "WHERE source = 'upload' AND substr(title, 1, ?) = ?",
        (len(start), start),
    ).fetchall()
    highest = 0
    for (other,) in taken:
        if other == title:
            highest = max(highest, 1)
        elif other.endswith(ending):
            number = re.fullmatch(
                r" \((\d+)\)", other[len(start) :].removesuffix(ending)
            )
            highest = max(highest, int(number[1]) if number else 0)
    return f"{start} ({highest + 1}){ending}" if highest else title


def _read(filename: str, data: bytes) -> str:
    """The text of an upload. Raises ``UnreadableDocument`` with the reason."""
    ext = Path(filename).suffix.lower()
    if ext not in _ALLOWED_EXTENSIONS:
        # Say what to save an old Word file as, or that it is not text.
        readers.read_bytes(filename, data)
        allowed = ", ".join(sorted(_ALLOWED_EXTENSIONS))
        raise readers.UnreadableDocument(
            f"Unsupported file type: {ext}. Allowed: {allowed}"
        )
    try:
        text = readers.read_bytes(filename, data).strip()
    except ImportError as exc:
        raise readers.UnreadableDocument(str(exc)) from exc
    if not text:
        empty = ext in readers.TEXT_SUFFIXES
        raise readers.UnreadableDocument("It is empty" if empty else readers.NO_TEXT)
    return text


# Not async: reading a long PDF takes a while, and the server has to go on
# answering in the meantime.
@router.post("/ingest/files", response_model=IngestResponse)
def ingest_files(
    files: List[UploadFile] = File(...),
    title: Optional[str] = Form(None),
) -> IngestResponse:
    """Add uploaded files to the knowledge store.

    A file that is there already with the same text is not added again. Another
    file with the same name is added beside the earlier one under a title of its
    own, and nothing is removed: two bills share a name and most of their words.
    A file that cannot be read is left out, with the reason, and does not stop
    the others.
    """
    store = _get_store()
    done = IngestResponse(chunks_added=0)

    for upload in files:
        filename = upload.filename or "untitled"
        try:
            text = _read(filename, upload.file.read())
        except readers.UnreadableDocument as exc:
            done.skipped.append(SkippedFile(file=filename, reason=str(exc)))
            continue

        chunks = _chunk_text(text)
        copies = _earlier_copies(store, filename)
        if any(same_text(parts, chunks) for parts in copies.values()):
            done.unchanged.append(filename)
            continue
        name = title or filename
        doc_id = str(uuid.uuid4())
        if copies:
            name = _free_title(store, name)
            done.kept_apart.append(
                KeptApart(
                    file=filename,
                    title=name,
                    id=doc_id,
                    earlier=_uploads(store, list(copies)),
                )
            )
        for idx, chunk in enumerate(chunks):
            store.store(
                chunk,
                source="upload",
                doc_type=Path(filename).suffix.lower().lstrip("."),
                doc_id=doc_id,
                title=name,
                metadata={"filename": filename},
                chunk_index=idx,
            )

        done.chunks_added += len(chunks)
        done.files_added += 1
        logger.info(
            "Ingested %d chunks from file %s (doc_id=%s)",
            len(chunks),
            filename,
            doc_id,
        )

    if done.skipped and not (done.files_added or done.unchanged):
        reasons = " ".join(f"{s.file}: {s.reason}." for s in done.skipped)
        raise HTTPException(status_code=400, detail=reasons)
    return done


@router.post("/replace", response_model=ReplaceResponse)
def replace_upload(body: ReplaceRequest) -> ReplaceResponse:
    """Remove the earlier upload *earlier*, which *id* then stands in for.

    Only on the user's own choice, and only between two uploads of one file name.
    """
    store = _get_store()
    names = dict(
        store._conn.execute(
            f"SELECT doc_id, {_FILE_NAME} FROM knowledge_chunks "
            "WHERE source = 'upload' AND doc_type != 'paste' AND doc_id IN (?, ?)",
            (body.id, body.earlier),
        ).fetchall()
    )
    if body.earlier not in names:
        raise HTTPException(status_code=404, detail="That file is no longer there")
    if body.id not in names:
        raise HTTPException(status_code=404, detail="The newer file is not there")
    if body.id == body.earlier or names[body.id] != names[body.earlier]:
        raise HTTPException(status_code=400, detail="These are not the same file")
    kept = _uploads(store, [body.id, body.earlier])[0]
    if kept.id != body.id:
        raise HTTPException(status_code=400, detail="That file is the newer one")
    store.delete(body.earlier)
    logger.info("Removed upload %s, replaced by %s", body.earlier, body.id)
    return ReplaceResponse(title=kept.title)
