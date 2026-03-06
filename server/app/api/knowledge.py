"""
app/api/knowledge.py — Document upload and embedding routes.
"""
import io
import logging
from typing import Any, Dict

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import get_current_user
from app.db.session import get_db
from app.models.user import User
from app.services import rag_service

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/knowledge", tags=["Knowledge & RAG"])


@router.post("/upload-document", summary="Upload a document for context (RAG)")
async def upload_document(
    meeting_id: str = Form(...),
    document: UploadFile = File(...),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Dict[str, Any]:
    """
    Extracts text from a document (PDF or TXT) and embeds it immediately into
    the meeting's RAG FAISS index so the LLM has context.
    """
    filename = document.filename or "unknown.pdf"
    
    if not (filename.lower().endswith(".pdf") or filename.lower().endswith(".txt")):
        raise HTTPException(400, "Only PDF and TXT files are supported for document upload.")

    text_content = ""
    try:
        content_bytes = await document.read()
        
        if filename.lower().endswith(".txt"):
            text_content = content_bytes.decode("utf-8", errors="replace")
        elif filename.lower().endswith(".pdf"):
            import pypdf
            pdf_reader = pypdf.PdfReader(io.BytesIO(content_bytes))
            for page in pdf_reader.pages:
                text_content += page.extract_text() + "\n\n"
                
    except Exception as exc:
        logger.error("Failed to parse document: %s", exc)
        raise HTTPException(500, f"Error extracting text from document: {exc}")

    if not text_content.strip():
        raise HTTPException(400, "Could not extract any text from the provided document.")

    # Send to FAISS in background or directly (await)
    # We will await here since document embedding shouldn't take too long,
    # but for massive PDFs, it would be better as a background task.
    chunks_added = await rag_service.add_document_text(
        meeting_id=meeting_id.upper(),
        filename=filename,
        text=text_content,
    )

    logger.info("Embedded %d chunks from %s into meeting %s", chunks_added, filename, meeting_id)

    return {
        "status": "success",
        "filename": filename,
        "chunks_embedded": chunks_added,
        "message": f"Successfully loaded {chunks_added} sections from {filename} into memory.",
    }
