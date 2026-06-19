-- Documents table: one row per uploaded file.
-- Tracks the file's location and where it is in the pipeline.
CREATE TABLE IF NOT EXISTS documents (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    original_filename TEXT NOT NULL,
    storage_path TEXT NOT NULL,
    document_type TEXT,                          -- 'lr', 'invoice', 'pod', 'ewb', 'unknown'
    status TEXT NOT NULL DEFAULT 'pending',      -- pending, processing, completed, failed
    uploaded_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    processed_at TIMESTAMPTZ,
    error_message TEXT
);

-- Extractions table: structured OCR results for a document.
-- Separated from documents so we can re-run extraction without losing the file record.
CREATE TABLE IF NOT EXISTS extractions (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    document_id UUID NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    raw_text TEXT,                               -- full OCR text dump (for debugging)
    fields JSONB NOT NULL DEFAULT '{}'::jsonb,   -- structured extracted fields
    confidence_scores JSONB DEFAULT '{}'::jsonb, -- per-field confidence (0.0-1.0)
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_documents_status ON documents(status);
CREATE INDEX IF NOT EXISTS idx_documents_type ON documents(document_type);
CREATE INDEX IF NOT EXISTS idx_extractions_document ON extractions(document_id);
CREATE INDEX IF NOT EXISTS idx_extractions_fields ON extractions USING GIN (fields);
