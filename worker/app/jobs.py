import logging
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from uuid import UUID

from paddleocr import PaddleOCR
from pdf2image import convert_from_path
from PIL import Image

from app.db import SessionLocal
from app.extraction.engine import extract_fields
from app.models import Document, Extraction

logger = logging.getLogger(__name__)

_ocr_instance = None

# File extensions that pdf2image handles
PDF_EXTENSIONS = {".pdf"}
# Image extensions that PaddleOCR can read directly
IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png"}


def get_ocr() -> PaddleOCR:
    """
    Lazily create and cache the PaddleOCR instance.

    NOTE: We deliberately do NOT pass `lang` here. PaddleOCR 3.0 has a
    precedence bug where passing `lang` causes it to overwrite explicit
    model name parameters with defaults from a (lang, ocr_version) lookup.
    See paddleocr/_pipelines/ocr.py — search for
    "text_detection_model_name = det_model_name"
    """
    global _ocr_instance
    if _ocr_instance is None:
        logger.info("Loading PaddleOCR PP-OCRv5 server models (first call)...")
        _ocr_instance = PaddleOCR(
            text_detection_model_name="PP-OCRv5_server_det",
            text_recognition_model_name="PP-OCRv5_server_rec",
        )
        logger.info("PaddleOCR server models loaded.")
    return _ocr_instance


def _file_to_page_images(file_path: str) -> list[str]:
    """
    Return a list of image file paths to OCR.

    For images: returns [file_path] (single page).
    For PDFs: rasterizes each page to a temp PNG and returns the list of paths.
    """
    suffix = Path(file_path).suffix.lower()

    if suffix in IMAGE_EXTENSIONS:
        return [file_path]

    if suffix in PDF_EXTENSIONS:
        logger.info("Converting PDF to page images: %s", file_path)
        # Render each page at 200 DPI (good balance of quality and speed)
        images = convert_from_path(file_path, dpi=200)
        # Save each page to a temp file (PaddleOCR's predict() takes a path)
        page_paths = []
        tmp_dir = tempfile.mkdtemp(prefix="pdf_pages_")
        for i, img in enumerate(images, start=1):
            page_path = f"{tmp_dir}/page_{i:03d}.png"
            img.save(page_path, "PNG")
            page_paths.append(page_path)
        logger.info("Rasterized %d pages to %s", len(page_paths), tmp_dir)
        return page_paths

    raise ValueError(f"Unsupported file extension: {suffix}")


def _ocr_one_page(image_path: str, page_number: int) -> dict:
    """Run OCR + field extraction on a single page image."""
    ocr = get_ocr()
    logger.info("Running OCR on page %d: %s", page_number, image_path)
    result = ocr.predict(image_path)

    texts = result[0]["rec_texts"]
    scores = result[0]["rec_scores"]

    lines = [
        {"text": text, "confidence": float(score)}
        for text, score in zip(texts, scores)
    ]
    avg_confidence = sum(scores) / len(scores) if scores else 0.0
    raw_text = "\n".join(texts)

    extraction_result = extract_fields(lines)
    doc_type = extraction_result["document_type"]
    doc_type_conf = extraction_result["document_type_confidence"]
    fields = extraction_result["fields"]

    logger.info(
        "Page %d: type=%s (%.2f), %d lines, %d fields, avg conf %.2f",
        page_number,
        doc_type,
        doc_type_conf,
        len(lines),
        len(fields),
        avg_confidence,
    )

    return {
        "page_number": page_number,
        "document_type": doc_type,
        "document_type_confidence": doc_type_conf,
        "raw_text": raw_text,
        "lines": lines,
        "average_line_confidence": float(avg_confidence),
        "line_count": len(lines),
        "fields": fields,
    }


def _aggregate_pages(pages: list[dict]) -> dict:
    """
    Aggregate per-page results into a "best-of" combined view.

    For multi-page documents (PDFs), each field may appear on multiple pages.
    We pick the highest-confidence value across all pages.

    The aggregate document_type is the type of the most-confident classified
    page that isn't 'unknown' (so a 3-page PDF with LR + ack + screenshot
    gets type='lr' from page 1, not 'unknown' from page 3).
    """
    # Pick best document type: highest confidence, ignoring "unknown"
    classified_pages = [p for p in pages if p["document_type"] != "unknown"]
    if classified_pages:
        best_page = max(classified_pages, key=lambda p: p["document_type_confidence"])
        agg_doc_type = best_page["document_type"]
        agg_doc_type_conf = best_page["document_type_confidence"]
    else:
        agg_doc_type = "unknown"
        agg_doc_type_conf = 0.0

    # Aggregate fields: for each field name, pick the highest-confidence
    # candidate across pages
    agg_fields: dict = {}
    for page in pages:
        for field_name, field_data in page.get("fields", {}).items():
            existing = agg_fields.get(field_name)
            if existing is None or field_data["confidence"] > existing["confidence"]:
                # Tag with the page it came from for traceability
                tagged = dict(field_data)
                tagged["source_page"] = page["page_number"]
                agg_fields[field_name] = tagged

    # Aggregate raw stats
    total_lines = sum(p["line_count"] for p in pages)
    if total_lines > 0:
        weighted_conf = sum(
            p["average_line_confidence"] * p["line_count"] for p in pages
        ) / total_lines
    else:
        weighted_conf = 0.0

    return {
        "document_type": agg_doc_type,
        "document_type_confidence": agg_doc_type_conf,
        "fields": agg_fields,
        "page_count": len(pages),
        "total_line_count": total_lines,
        "average_line_confidence": float(weighted_conf),
    }


def run_ocr(document_id: str) -> dict:
    """
    Run OCR + field extraction on a document and store the result.
    Handles single-page images and multi-page PDFs uniformly.
    """
    logger.info("Starting OCR job for document %s", document_id)
    session = SessionLocal()

    try:
        doc = session.query(Document).filter(Document.id == UUID(document_id)).first()
        if doc is None:
            raise ValueError(f"Document {document_id} not found")

        doc.status = "processing"
        session.commit()

        # Resolve file to page images (1 for image, N for PDF)
        page_paths = _file_to_page_images(doc.storage_path)

        # OCR each page
        pages = [
            _ocr_one_page(page_path, page_number)
            for page_number, page_path in enumerate(page_paths, start=1)
        ]

        # Aggregate across pages
        aggregated = _aggregate_pages(pages)

        # Build the full result for storage
        full_result = {
            "pages": pages,
            **aggregated,
        }

        # Persist
        # raw_text is the concatenation of all pages, separated by page breaks
        combined_raw_text = "\n\n--- PAGE BREAK ---\n\n".join(
            p["raw_text"] for p in pages
        )

        extraction = Extraction(
            document_id=doc.id,
            raw_text=combined_raw_text,
            fields=aggregated["fields"],
            confidence_scores={
                "pages": pages,
                "page_count": aggregated["page_count"],
                "total_line_count": aggregated["total_line_count"],
                "average_line_confidence": aggregated["average_line_confidence"],
                "document_type": aggregated["document_type"],
                "document_type_confidence": aggregated["document_type_confidence"],
            },
        )
        session.add(extraction)

        doc.document_type = aggregated["document_type"]
        doc.status = "completed"
        doc.processed_at = datetime.now(timezone.utc)
        session.commit()

        logger.info(
            "OCR job done for %s: %d pages, type=%s, %d aggregated fields",
            document_id,
            aggregated["page_count"],
            aggregated["document_type"],
            len(aggregated["fields"]),
        )

        return {
            "document_id": document_id,
            "status": "completed",
            "document_type": aggregated["document_type"],
            "page_count": aggregated["page_count"],
            "field_count": len(aggregated["fields"]),
            "average_confidence": aggregated["average_line_confidence"],
        }

    except Exception as e:
        logger.exception("OCR job failed for document %s", document_id)
        try:
            session.rollback()
            doc = session.query(Document).filter(Document.id == UUID(document_id)).first()
            if doc:
                doc.status = "failed"
                doc.error_message = f"{type(e).__name__}: {str(e)[:500]}"
                session.commit()
        except Exception:
            logger.exception("Could not mark document as failed")
        raise

    finally:
        session.close()
