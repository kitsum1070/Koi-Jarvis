"""Document chunking with configurable size and overlap.

Splits text into fixed-size chunks (measured in words) with a configurable
overlap.  Paragraph boundaries are respected when they fall within the chunk
window.  Chinese has no spaces between words, so two characters of it count as
one word.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from openjarvis.core.chinese import CHARS, has_chinese

_PIECES = re.compile(f"[{CHARS}]{{1,2}}|[^{CHARS}]+")


@dataclass(slots=True)
class ChunkConfig:
    """Parameters controlling the chunking strategy."""

    chunk_size: int = 512
    chunk_overlap: int = 64
    min_chunk_size: int = 50

    def __post_init__(self) -> None:
        self.validate()

    def validate(self) -> None:
        """Reject values that cannot produce a finite, well-formed chunk stream."""
        if (
            isinstance(self.chunk_size, bool)
            or not isinstance(self.chunk_size, int)
            or self.chunk_size < 1
        ):
            raise ValueError("chunk_size must be an integer >= 1")
        if (
            isinstance(self.chunk_overlap, bool)
            or not isinstance(self.chunk_overlap, int)
            or self.chunk_overlap < 0
        ):
            raise ValueError("chunk_overlap must be an integer >= 0")


@dataclass(slots=True)
class Chunk:
    """A single chunk produced by the chunking pipeline."""

    content: str
    source: str = ""
    offset: int = 0
    index: int = 0
    metadata: Dict[str, Any] = field(default_factory=dict)


def _words(text: str) -> List[str]:
    """The words of *text*, each with the space that follows it, if any."""
    words: List[str] = []
    for word in text.split():
        if has_chinese(word):
            words.extend(_PIECES.findall(word))
            words[-1] += " "
        else:
            words.append(word + " ")
    return words


def chunk_text(
    text: str,
    *,
    source: str = "",
    config: Optional[ChunkConfig] = None,
) -> List[Chunk]:
    """Split *text* into chunks respecting paragraph boundaries.

    Parameters
    ----------
    text:
        The full document text.
    source:
        Originating filename or identifier.
    config:
        Chunking parameters (uses defaults if ``None``).

    Returns
    -------
    List of :class:`Chunk` objects, in order.
    """
    cfg = config or ChunkConfig()
    # ``ChunkConfig`` is intentionally mutable for API compatibility. Recheck
    # here so a caller cannot construct a valid config, mutate it, and enter a
    # non-progress loop during ingestion.
    cfg.validate()

    if not text or not text.strip():
        return []

    # Split into paragraphs (double newline)
    paragraphs = [p for p in text.split("\n\n") if p.strip()]

    chunks: List[Chunk] = []
    current_tokens: List[str] = []
    current_offset = 0
    chunk_start_offset = 0
    force_final_chunk = False

    def emit_current(consumed_offset: int) -> None:
        """Emit the buffer and retain a bounded overlap for the next chunk."""
        nonlocal current_tokens, chunk_start_offset, force_final_chunk

        chunks.append(
            Chunk(
                content="".join(current_tokens).strip(),
                source=source,
                offset=chunk_start_offset,
                index=len(chunks),
            )
        )

        # Even a malformed overlap >= chunk_size must leave room for forward
        # progress and may never make the next chunk exceed the hard bound.
        keep = min(cfg.chunk_overlap, max(0, len(current_tokens) - 1))
        current_tokens = current_tokens[-keep:] if keep else []
        chunk_start_offset = consumed_offset - keep
        force_final_chunk = False

    for para in paragraphs:
        para_tokens = _words(para)
        would_overflow = len(current_tokens) + len(para_tokens) > cfg.chunk_size

        # Preserve a paragraph boundary when the buffered paragraph is large
        # enough to stand alone.  A sub-floor lead-in instead stays attached
        # to the following text; dropping it was the original #754 bug.
        preserve_sequence = force_final_chunk
        if current_tokens and would_overflow:
            if len(current_tokens) >= cfg.min_chunk_size:
                emit_current(current_offset)
            else:
                preserve_sequence = True

        para_index = 0
        while para_index < len(para_tokens):
            capacity = cfg.chunk_size - len(current_tokens)
            remaining = len(para_tokens) - para_index

            if remaining <= capacity:
                current_tokens.extend(para_tokens[para_index:])
                para_index = len(para_tokens)
                force_final_chunk = preserve_sequence
                break

            take = capacity
            remainder = remaining - take
            overlap = min(cfg.chunk_overlap, max(0, cfg.chunk_size - 1))

            # With no (or a small) configured overlap, a full window can
            # strand a sub-floor tail.  Rebalance the two windows when both
            # can satisfy the minimum; otherwise the preservation flag below
            # keeps the unavoidable short tail rather than losing content.
            tail_size = overlap + remainder
            if preserve_sequence and tail_size < cfg.min_chunk_size:
                shift = cfg.min_chunk_size - tail_size
                if len(current_tokens) + take - shift >= cfg.min_chunk_size:
                    take -= shift

            current_tokens.extend(para_tokens[para_index : para_index + take])
            para_index += take
            emit_current(current_offset + para_index)
            force_final_chunk = preserve_sequence

        current_offset += len(para_tokens)

    # The buffer contains new document content, even when it also retains an
    # overlap. The minimum guides boundary selection; it must not discard a
    # short final paragraph or the end of an oversized paragraph (#754).
    if current_tokens:
        chunks.append(
            Chunk(
                content="".join(current_tokens).strip(),
                source=source,
                offset=chunk_start_offset,
                index=len(chunks),
            )
        )

    return chunks


__all__ = ["Chunk", "ChunkConfig", "chunk_text"]
