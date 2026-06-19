import logging
import uuid
from pathlib import Path
from uuid import UUID

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from sqlalchemy.orm import Session

from app.config import settings
from app.db import get_db
from app.models import Document, Extraction
from app.queue import ocr_queue

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/documents", tags=["documents"])

ALLOWED_EXTENSIONS = {".jpg", ".jpeg", ".png", ".pdf"}
MAX_FILE_SIZE_MB = 20


@router.post("/upload")
async def upload_document(
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
):
    suffix = Path(file.filename).suffix.lower()
    if suffix not in ALLOWED_EXTENSIONS:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported file type '{suffix}'. Allowed: {sorted(ALLOWED_EXTENSIONS)}",
        )

    content = await file.read()
    if len(content) == 0:
        raise HTTPException(status_code=400, detail="Empty file")
    if len(content) > MAX_FILE_SIZE_MB * 1024 * 1024:
        raise HTTPException(
            status_code=400,
            detail=f"File too large (max {MAX_FILE_SIZE_MB}MB)",
        )

    doc_id = uuid.uuid4()
    safe_name = Path(file.filename).name
    storage_filename = f"{doc_id}_{safe_name}"
    storage_dir = Path(settings.storage_path) / "uploads"
    storage_dir.mkdir(parents=True, exist_ok=True)
    storage_full_path = storage_dir / storage_filename

    with open(storage_full_path, "wb") as f:
        f.write(content)

    logger.info("Saved %s (%d bytes) to %s", file.filename, len(content), storage_full_path)

    doc = Document(
        id=doc_id,
        original_filename=file.filename,
        storage_path=str(storage_full_path),
        status="pending",
    )
    db.add(doc)
    db.commit()
    db.refresh(doc)

    job = ocr_queue.enqueue(
        "app.jobs.run_ocr",
        str(doc_id),
        job_timeout=600,  # 10 min — increased for multi-page PDFs
        result_ttl=3600,
    )

    logger.info("Queued OCR job %s for document %s", job.id, doc_id)

    return {
        "document_id": str(doc_id),
        "filename": file.filename,
        "status": "pending",
        "job_id": job.id,
    }


@router.get("/{document_id}")
def get_document(document_id: str, db: Session = Depends(get_db)):
    """
    Fetch a document's processing status and OCR results.
    For multi-page PDFs, returns aggregated fields plus per-page details.
    """
    try:
        doc_uuid = UUID(document_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid document_id format")

    doc = db.query(Document).filter(Document.id == doc_uuid).first()
    if doc is None:
        raise HTTPException(status_code=404, detail="Document not found")

    response = {
        "document_id": str(doc.id),
        "filename": doc.original_filename,
        "status": doc.status,
        "uploaded_at": doc.uploaded_at.isoformat() if doc.uploaded_at else None,
        "processed_at": doc.processed_at.isoformat() if doc.processed_at else None,
    }

    if doc.status == "failed":
        response["error_message"] = doc.error_message
        return response

    if doc.status != "completed":
        return response

    # Completed: fetch latest extraction
    extraction = (
        db.query(Extraction)
        .filter(Extraction.document_id == doc_uuid)
        .order_by(Extraction.created_at.desc())
        .first()
    )

    if extraction is None:
        response["warning"] = "Document marked completed but no extraction found"
        return response

    confidence_scores = extraction.confidence_scores or {}
    pages = confidence_scores.get("pages", [])

    # Build the aggregated extraction view (top-level fields)
    extraction_view = {
        "document_type": confidence_scores.get("document_type"),
        "document_type_confidence": confidence_scores.get("document_type_confidence"),
        "raw_text": extraction.raw_text,
        "fields": extraction.fields or {},
        "page_count": confidence_scores.get("page_count", 1),
        "total_line_count": confidence_scores.get("total_line_count"),
        "average_line_confidence": confidence_scores.get("average_line_confidence"),
    }

    # If multi-page, include per-page breakdown
    if pages and len(pages) > 1:
        extraction_view["pages"] = [
            {
                "page_number": p["page_number"],
                "document_type": p["document_type"],
                "document_type_confidence": p["document_type_confidence"],
                "line_count": p["line_count"],
                "average_line_confidence": p["average_line_confidence"],
                "fields": p.get("fields", {}),
                # NB: not including raw_text per-page in the response to keep
                # payload small; available via raw_text at top level if needed
            }
            for p in pages
        ]
    else:
        # Single-page: keep response shape compatible with pre-PDF clients
        # by NOT including a `pages` field. They see the same shape as before.
        pass

    response["extraction"] = extraction_view
    return response
