"""
Field patterns for Indian freight document extraction.

This module is data + tiny helpers. No extraction logic — that lives in
extraction/engine.py. Edit this file when adding new field types or when
tuning regex/labels based on real-world OCR output.
"""
import re
from typing import Pattern

# ============================================================
# Field regex patterns
# ============================================================

# GSTIN: 15 chars (the engine pre-normalizes to strip internal spaces
# inside GSTIN-shaped runs before applying this regex).
GSTIN_PATTERN: Pattern = re.compile(
    r"\b(\d{2}[A-Z]{5}\d{4}[A-Z][A-Z\d]Z[A-Z\d])\b"
)

# Indian commercial vehicle: e.g. TN88M6624, UP25 01 8772 (with optional spaces)
VEHICLE_PATTERN: Pattern = re.compile(
    r"\b([A-Z]{2}[\s-]?\d{1,2}[\s-]?[A-Z]{1,3}[\s-]?\d{4})\b"
)

# E-way bill: 12 digits
EWB_PATTERN: Pattern = re.compile(r"\b(\d{12})\b")

# Date formats (26.04.2026, 26/04/2026, 26-04-2026, 26.04.26)
DATE_PATTERN: Pattern = re.compile(
    r"\b(\d{1,2}[./-]\d{1,2}[./-]\d{2,4})\b"
)

# Currency amounts: at least 4 digits before the decimal point.
# This excludes dates like 26.04 from matching.
# Examples that match: 1234.56, 12,345.67, 1,23,45,678.90
# Examples that DON'T match: 26.04, 5.00, 99.99
AMOUNT_PATTERN: Pattern = re.compile(
    r"\b((?:\d{1,3}(?:,\d{2,3})+|\d{1,4})\.\d{1,2})\b"
)


# ============================================================
# OCR character confusion table
# ============================================================
OCR_CONFUSIONS: dict[str, list[str]] = {
    "0": ["O", "Q", "D"],
    "O": ["0", "Q", "D"],
    "1": ["I", "l", "|"],
    "I": ["1", "l", "|"],
    "l": ["1", "I"],
    "2": ["Z"],
    "Z": ["2"],
    "5": ["S"],
    "S": ["5"],
    "8": ["B", "E"],
    "B": ["8"],
    "E": ["8", "F"],
    "6": ["G"],
    "G": ["6"],
    "9": ["g", "q"],
}


# ============================================================
# Field label aliases
# ============================================================
# Each label is a tuple: (alias_text, match_mode)
#   match_mode = "exact"  → label must appear as exact substring (case-insensitive)
#   match_mode = "fuzzy"  → label fuzzy-matched at FUZZY_LABEL_THRESHOLD
#
# "exact" is for short labels (≤6 chars) where fuzzy matching produces too many
# false positives. "fuzzy" is for longer labels where OCR noise is more likely.
FIELD_LABELS: dict[str, list[tuple[str, str]]] = {
    "gstin": [
        ("GSTIN", "exact"),
        ("GST NO", "exact"),
        ("GST NUMBER", "fuzzy"),
        ("GSTN", "exact"),
    ],
    "vehicle_no": [
        ("VEHICLE NO", "exact"),
        ("TRUCK NO", "exact"),
        ("TRUCK NUMBER", "fuzzy"),
        ("LORRY NO", "exact"),
        ("LORRY NUMBER", "fuzzy"),
        ("VEHICLE NUMBER", "fuzzy"),
        ("LRY NO", "exact"),
        ("VEH NO", "exact"),
    ],
    "ewb_no": [
        ("EWAY BILL", "fuzzy"),
        ("E-WAY BILL", "fuzzy"),
        ("EWB NO", "exact"),
        ("EWAY BIL", "fuzzy"),
        ("EWAYBILL", "fuzzy"),
        ("EWB", "exact"),
    ],
    "invoice_no": [
        ("INVOICE NO", "exact"),
        ("INVOICE NUMBER", "fuzzy"),
        ("INV NO", "exact"),
        # Note: removed bare "INVOICE" (matches "INVOICE VALUE", "INVOICE DATE")
        # and "BILL NO" (matches "EWAY BILL NO" causing false positives).
    ],
    "lr_no": [
        ("LR NO", "exact"),
        ("LR NUMBER", "fuzzy"),
        ("LR/RR NO", "exact"),
        ("LORRY RECEIPT NO", "fuzzy"),
        ("CONSIGNMENT NOTE", "fuzzy"),
        ("CN NO", "exact"),
        ("GR NO", "exact"),
        # Note: removed bare "CONSIGNMENT NO" because it fuzzy-matches "CONSIGNOR"
        # in document body text. Use the longer "CONSIGNMENT NOTE" label instead.
    ],
    "invoice_date": [
        ("INVOICE DATE", "fuzzy"),
        ("BILL DATE", "fuzzy"),
        ("INV DATE", "exact"),
    ],
    "total_amount": [
        ("GRAND TOTAL", "fuzzy"),
        ("TOTAL AMOUNT", "fuzzy"),
        ("TOTAL VALUE", "fuzzy"),
        ("INVOICE VALUE", "fuzzy"),
        ("CHALLAN VALUE", "fuzzy"),
        ("NET AMOUNT", "fuzzy"),
        ("SUB TOTAL", "fuzzy"),
        # Removed bare "TOTAL" — too generic, matches "Total Wt", "Total Pkg", etc.
    ],
}

# Threshold for fuzzy label matching (rapidfuzz partial_ratio scale 0-100).
# Raised from 75 → 88 to eliminate accidental matches like "From" → "Invoice No".
FUZZY_LABEL_THRESHOLD = 88


# ============================================================
# Document type keywords
# ============================================================
DOCUMENT_TYPE_KEYWORDS: dict[str, list[str]] = {
    "ewb": ["e-way bill", "eway bill", "ewb"],
    "lr": [
        "consignment note", "consignee copy", "lorry receipt",
        "freight services", "consignor", "consignee",
    ],
    "invoice": [
        "tax invoice", "delivery challan", "invoice no",
        "taxable value", "cgst", "sgst", "igst",
    ],
    "pod": [
        "proof of delivery", "pod", "acknowledgment", "acknowledgement",
        "received in good condition", "receiving details",
    ],
    "load_memo": [
        "loading memo", "load memo", "loading memo info",
    ],
}


def classify_document_type(raw_text: str) -> tuple[str, float]:
    """Classify the document type from raw OCR text."""
    text_lower = raw_text.lower()
    scores: dict[str, int] = {}

    for doc_type, keywords in DOCUMENT_TYPE_KEYWORDS.items():
        hits = sum(1 for kw in keywords if kw in text_lower)
        if hits > 0:
            scores[doc_type] = hits

    if not scores:
        return ("unknown", 0.0)

    best_type = max(scores, key=scores.get)
    best_hits = scores[best_type]
    total_keywords = len(DOCUMENT_TYPE_KEYWORDS[best_type])
    confidence = min(1.0, best_hits / max(2, total_keywords / 2))

    return (best_type, round(confidence, 2))


def normalize_for_gstin_search(text: str) -> str:
    """
    Strip whitespace inside GSTIN-shaped character runs.

    Server-model OCR sometimes produces "33AAACJ 6716F1ZV" with a space.
    This function detects 15-ish-char alphanumeric runs that look like
    a GSTIN with internal whitespace and removes the spaces, so the
    GSTIN regex can match.
    """
    # Find runs that are GSTIN-shaped if you remove spaces:
    # 2 digits, then 5+ alphanumeric chars with possible spaces, ending in alphanumeric
    # Heuristic: if a 16-19 char window (GSTIN + up to 4 spaces) collapses to a
    # 15-char alphanumeric string, replace the windowed content with the collapsed.
    pattern = re.compile(r"\b(\d{2}[A-Z\d\s]{15,20})\b")

    def collapse(match):
        original = match.group(1)
        no_space = re.sub(r"\s+", "", original)
        if len(no_space) == 15:
            return no_space
        return original

    return pattern.sub(collapse, text)
