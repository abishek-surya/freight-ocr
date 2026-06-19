# Freight OCR Pipeline

An open-source OCR pipeline for extracting structured data from Indian freight documents — Lorry Receipts (LR), GST Invoices, E-Way Bills, and Proof of Delivery (POD).

Upload a document (image or PDF) → system reads it via OCR → extracts key fields (GSTIN, vehicle number, e-way bill number, invoice number, dates, amounts) → returns structured JSON with per-field confidence scores.

Built for **reviewer assistance**, not autonomous processing. The system pre-fills and flags; a human verifies and approves.

## What it does

- **OCR**: PaddleOCR PP-OCRv5 server model with automatic rotation correction and document dewarping
- **Field extraction**: Regex + rapidfuzz fuzzy matching to recover from OCR character errors
- **PDF support**: Multi-page PDFs processed page-by-page with per-page document type classification
- **Confidence scoring**: Every extracted field has a confidence score (OCR confidence x format validation)
- **Document classification**: Automatically identifies document type (LR / Invoice / EWB / POD / Load Memo)
- **Demo frontend**: Single-file HTML with multi-document upload, cross-document comparison, and reviewer workflow

## Architecture

Four Docker containers orchestrated via Docker Compose:

| Service | Role | Tech |
|---------|------|------|
| API | HTTP endpoints for upload and retrieval | FastAPI |
| Worker | OCR processing and field extraction | PaddleOCR + Python |
| Queue | Job queue between API and worker | Redis + RQ |
| Database | Document and extraction storage | PostgreSQL |

## Quick start

**Requirements**: Docker Desktop, WSL2 (Windows) or native Linux/Mac

```bash
git clone https://github.com/YOUR_USERNAME/freight-ocr.git
cd freight-ocr
cp .env.example .env
docker compose up -d
curl http://localhost:8000/health
```

Upload a document:
```bash
curl -X POST http://localhost:8000/documents/upload \
  -F "file=@your_document.jpg"

# Poll for result (takes 30-60 seconds):
curl http://localhost:8000/documents/<document_id>
```

Open the demo frontend: open `frontend/index.html` in any browser.

## Example output

```json
{
  "status": "completed",
  "extraction": {
    "document_type": "invoice",
    "fields": {
      "gstin": { "value": "33AAACJ6716F1ZV", "confidence": 0.94 },
      "ewb_no": { "value": "571994873827", "confidence": 0.93 },
      "vehicle_no": { "value": "TN88M6624", "confidence": 0.68 },
      "total_amount": { "value": "3,255,856.00", "confidence": 0.96 },
      "invoice_date": { "value": "26.04.2026", "confidence": 0.96 }
    }
  }
}
```

## Supported document types

- **Lorry Receipt (LR)** / Consignment Note
- **GST Invoice** / Delivery Challan
- **E-Way Bill**
- **Proof of Delivery (POD)** — including multi-page PDF packets
- **Load Memo** — classified but used as reference anchor, not extracted

## Known limitations (honest)

- Accuracy is ~70-90% per field on phone photos of real freight documents
- Handwritten text is poorly handled (TrOCR fallback installed but not fully integrated)
- GSTIN extraction sometimes gets 1 character wrong at high confidence
- Cross-document validation catches single-doc OCR errors but requires Phase 1G completion
- PaddleOCR 3.0 has a bug where passing `lang` silently overrides explicit model selection — we work around this by not passing `lang`

## Project structure
## Tech stack

| Component | Choice | License |
|-----------|--------|---------|
| OCR engine | PaddleOCR PP-OCRv5 | Apache 2.0 |
| Fuzzy matching | rapidfuzz | MIT |
| API framework | FastAPI | MIT |
| Database | PostgreSQL 16 | PostgreSQL License |
| Queue | Redis 7 + RQ | BSD-3 / MIT |
| PDF rendering | pdf2image + Poppler | MIT / GPL (system tool) |
| Frontend | Plain HTML + Tailwind CSS | MIT |

## Contributing

PRs welcome. Areas that need help:
- TrOCR handwriting fallback integration
- Cross-document validation backend (trips table + comparison endpoint)
- More regex patterns for regional document layouts
- Test coverage (currently zero automated tests)
- Image preprocessing (deskew, denoise, contrast enhancement)

## License

MIT — see [LICENSE](LICENSE)
