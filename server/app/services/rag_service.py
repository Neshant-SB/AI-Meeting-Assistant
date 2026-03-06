"""
app/services/rag_service.py — FAISS-based RAG (Retrieval-Augmented Generation)

Per-meeting FAISS index stored in memory.
Segments are added as they arrive; queries return top-k relevant segments.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Dict, List, Optional

import numpy as np

from app.core.config import get_settings
from app.services import embedding_service

logger = logging.getLogger(__name__)
settings = get_settings()

try:
    import faiss # type: ignore
    _FAISS_AVAILABLE = True
except ImportError:
    logger.warning("faiss-cpu not installed — RAG search disabled")
    _FAISS_AVAILABLE = False


@dataclass
class IndexedSegment:
    """A transcript segment stored in FAISS with its original text."""
    id: str
    text: str
    speaker_name: Optional[str]
    speaker_label: Optional[str]
    timestamp: datetime
    embedding: Optional[List[float]] = None


@dataclass
class MeetingIndex:
    """Per-meeting FAISS index and associated segment store."""
    meeting_id: str
    dimension: int = field(default=1024)
    segments: List[IndexedSegment] = field(default_factory=list)
    _index: Any = field(default=None, init=False, repr=False)

    def __post_init__(self) -> None:
        if _FAISS_AVAILABLE:
            import faiss # type: ignore
            self._index = faiss.IndexFlatIP(self.dimension)  # Inner product (cosine sim after normalize)

    @property
    def size(self) -> int:
        return len(self.segments)


# Global registry: meeting_id → MeetingIndex
_indices: Dict[str, MeetingIndex] = {}


def _get_or_create_index(meeting_id: str) -> MeetingIndex:
    if meeting_id not in _indices:
        _indices[meeting_id] = MeetingIndex(
            meeting_id=meeting_id,
            dimension=settings.EMBEDDING_DIMENSION,
        )
    return _indices[meeting_id]


async def add_segment(
    meeting_id: str,
    segment_id: str,
    text: str,
    speaker_name: Optional[str] = None,
    speaker_label: Optional[str] = None,
    timestamp: Optional[datetime] = None,
) -> bool:
    """
    Embed a transcript segment and add it to the meeting's FAISS index.
    Returns True on success, False if embedding failed.
    """
    if not text.strip():
        return False

    embedding = await embedding_service.embed_text(text)
    if embedding is None:
        logger.warning("Could not embed segment for meeting %s — skipping RAG index", meeting_id)
        return False

    index = _get_or_create_index(meeting_id)
    segment = IndexedSegment(
        id=segment_id,
        text=text,
        speaker_name=speaker_name,
        speaker_label=speaker_label,
        timestamp=timestamp or datetime.now(timezone.utc),
        embedding=embedding,
    )
    index.segments.append(segment)

    if _FAISS_AVAILABLE and index._index is not None:
        vec = np.array([embedding], dtype=np.float32)
        index._index.add(vec)

    return True


async def search(
    meeting_id: str,
    query: str,
    top_k: Optional[int] = None,
) -> List[IndexedSegment]:
    """
    Search for the most relevant transcript segments for a query.
    Falls back to keyword search if FAISS is unavailable.
    """
    k = top_k or settings.FAISS_TOP_K
    index = _indices.get(meeting_id)
    if not index or not index.segments:
        return []

    query_embedding = await embedding_service.embed_text(query)
    if query_embedding is None or not _FAISS_AVAILABLE or index._index is None:
        # Fallback: simple keyword overlap
        return _keyword_search(index.segments, query, k)

    query_vec = np.array([query_embedding], dtype=np.float32)
    distances, idx_list = index._index.search(query_vec, min(k, index.size)) # type: ignore

    results: List[IndexedSegment] = []
    for i, dist in zip(idx_list[0], distances[0]):
        idx = int(i)
        if idx < 0 or idx >= len(index.segments):
            continue
        results.append(index.segments[idx])

    return results


def _keyword_search(segments: List[IndexedSegment], query: str, k: int) -> List[IndexedSegment]:
    """Simple keyword overlap fallback when FAISS is unavailable."""
    query_words = set(query.lower().split())
    scored = []
    for seg in segments:
        seg_words = set(seg.text.lower().split())
        overlap = len(query_words & seg_words)
        if overlap > 0:
            scored.append((overlap, seg))
    scored.sort(key=lambda x: -x[0])
    return [seg for _, seg in scored[:k]]


def clear_meeting_index(meeting_id: str) -> None:
    """Remove FAISS index for a meeting (call when meeting ends to free memory)."""
    if meeting_id in _indices:
        del _indices[meeting_id]
        logger.info("Cleared FAISS index for meeting %s", meeting_id)


def get_index_stats(meeting_id: str) -> dict:
    index = _indices.get(meeting_id)
    if not index:
        return {"meeting_id": meeting_id, "indexed_segments": 0, "faiss_available": _FAISS_AVAILABLE}
    return {
        "meeting_id": meeting_id,
        "indexed_segments": index.size,
        "faiss_available": _FAISS_AVAILABLE,
    }


def get_document_names(meeting_id: str) -> list[str]:
    """Return a list of unique document filenames uploaded to this meeting's RAG index."""
    index = _indices.get(meeting_id)
    if not index or not index.segments:
        return []
    
    docs = set()
    for seg in index.segments:
        if seg.speaker_label == "DOCUMENT" and seg.speaker_name and seg.speaker_name.startswith("Document: "):
            docs.add(seg.speaker_name.replace("Document: ", ""))
    return list(docs)


async def add_document_text(
    meeting_id: str,
    filename: str,
    text: str,
) -> int:
    """
    Chunk document text and embed it into the meeting's FAISS index.
    Returns the number of chunks successfully embedded.
    """
    if not text.strip():
        return 0

    # Naive chunking: split by paragraphs
    paragraphs = [p.strip() for p in text.split("\n\n") if len(p.strip()) > 30]
    
    chunks = []
    for p in paragraphs:
        if len(p) > 1500:
            # force split long block
            for i in range(0, len(p), 1200):
                chunks.append(p[i:i+1200])
        else:
            chunks.append(p)
            
    success_count = 0
    import uuid
    for chunk in chunks:
        doc_segment_id = f"doc_{uuid.uuid4().hex[:8]}"
        added = await add_segment(
            meeting_id=meeting_id,
            segment_id=doc_segment_id,
            text=f"[Document excerpt from {filename}]:\n{chunk}",
            speaker_name=f"Document: {filename}",
            speaker_label="DOCUMENT",
        )
        if added:
            success_count += 1

    return success_count
