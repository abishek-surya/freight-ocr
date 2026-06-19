"""
Field extraction engine.

Takes OCR output (per-line text + confidence) and produces structured
fields with confidence scores.
"""
import logging
import re
from itertools import combinations, product
from typing import Optional

from rapidfuzz import fuzz

from app.extraction.patterns import (
    AMOUNT_PATTERN,
    DATE_PATTERN,
    EWB_PATTERN,
    FIELD_LABELS,
    FUZZY_LABEL_THRESHOLD,
    GSTIN_PATTERN,
    OCR_CONFUSIONS,
    VEHICLE_PATTERN,
    classify_document_type,
    normalize_for_gstin_search,
)

logger = logging.getLogger(__name__)

FIELD_PATTERNS = {
    "gstin": GSTIN_PATTERN,
    "vehicle_no": VEHICLE_PATTERN,
    "ewb_no": EWB_PATTERN,
    "invoice_date": DATE_PATTERN,
    "total_amount": AMOUNT_PATTERN,
}

# Fields that ONLY accept label-anchored values (not standalone regex matches).
# Used for fields like total_amount where the regex is too generic to scan
# the whole document; we want the value only when it's near a known label.
LABEL_ANCHORED_ONLY = {"total_amount"}

MAX_CORRECTIONS = 3


def _normalize(text: str) -> str:
    """Uppercase and collapse whitespace."""
    return re.sub(r"\s+", " ", text.upper().strip())


def _label_matches(label: str, mode: str, line_text: str) -> bool:
    """Check if a label matches a line, using either exact or fuzzy mode."""
    if mode == "exact":
        return label.upper() in line_text.upper()
    elif mode == "fuzzy":
        return fuzz.partial_ratio(label.upper(), line_text.upper()) >= FUZZY_LABEL_THRESHOLD
    return False


def _try_corrections(candidate: str, pattern: re.Pattern) -> Optional[tuple[str, int]]:
    """Try OCR-confusion substitutions to make `candidate` match `pattern`."""
    if pattern.search(candidate):
        return (candidate, 0)

    confusable_positions = [
        i for i, ch in enumerate(candidate) if ch in OCR_CONFUSIONS
    ]
    if not confusable_positions:
        return None

    for n_subs in range(1, MAX_CORRECTIONS + 1):
        if n_subs > len(confusable_positions):
            break
        for positions in combinations(confusable_positions, n_subs):
            options_per_pos = [OCR_CONFUSIONS[candidate[p]] for p in positions]
            for replacements in product(*options_per_pos):
                corrected = list(candidate)
                for pos, repl in zip(positions, replacements):
                    corrected[pos] = repl
                corrected_str = "".join(corrected)
                if pattern.search(corrected_str):
                    return (corrected_str, n_subs)

    return None


def _format_confidence(num_substitutions: int, value_length: int) -> float:
    if num_substitutions == 0:
        return 1.0
    penalty = num_substitutions / max(value_length, 1)
    return round(max(0.3, 1.0 - penalty * 1.5), 2)


def _find_label_lines(lines: list[dict], label_specs: list[tuple[str, str]]) -> list[int]:
    """Return indices of lines containing any of the field's label aliases."""
    matches = []
    for idx, line in enumerate(lines):
        for alias, mode in label_specs:
            if _label_matches(alias, mode, line["text"]):
                matches.append(idx)
                break
    return matches


def _extract_with_pattern(
    field_name: str,
    pattern: re.Pattern,
    lines: list[dict],
) -> list[dict]:
    """Pass 1 + Pass 2: direct regex + fuzzy correction."""
    candidates = []
    for line in lines:
        # Apply GSTIN normalization to recover from server-OCR-introduced spaces
        text = _normalize(line["text"])
        if field_name == "gstin":
            text = normalize_for_gstin_search(text)

        # Pass 1: direct regex
        for match in pattern.finditer(text):
            value = match.group(1)
            candidates.append({
                "field": field_name,
                "value": value,
                "ocr_confidence": line["confidence"],
                "format_confidence": 1.0,
                "confidence": round(line["confidence"] * 1.0, 3),
                "source_line": line["text"],
                "method": "direct_regex",
            })

        # Pass 2: fuzzy correction (only if no direct match in this line)
        if not pattern.search(text):
            for token in text.split():
                if len(token) < 4:
                    continue
                result = _try_corrections(token, pattern)
                if result is None:
                    continue
                corrected, n_subs = result
                match = pattern.search(corrected)
                if match is None:
                    continue
                value = match.group(1)
                fmt_conf = _format_confidence(n_subs, len(value))
                candidates.append({
                    "field": field_name,
                    "value": value,
                    "ocr_confidence": line["confidence"],
                    "format_confidence": fmt_conf,
                    "confidence": round(line["confidence"] * fmt_conf, 3),
                    "source_line": line["text"],
                    "method": "fuzzy_correction",
                })

    return candidates


def _extract_label_anchored(
    field_name: str,
    label_specs: list[tuple[str, str]],
    pattern: Optional[re.Pattern],
    lines: list[dict],
) -> list[dict]:
    """Pass 3: find label, then extract value from same/next lines."""
    candidates = []
    label_indices = _find_label_lines(lines, label_specs)

    for idx in label_indices:
        for offset in range(0, 8):
            target_idx = idx + offset
            if target_idx >= len(lines):
                break
            target_line = lines[target_idx]
            text = _normalize(target_line["text"])

            if pattern is not None:
                for match in pattern.finditer(text):
                    value = match.group(1)
                    candidates.append({
                        "field": field_name,
                        "value": value,
                        "ocr_confidence": target_line["confidence"],
                        "format_confidence": 1.0,
                        "confidence": round(target_line["confidence"] * 1.0, 3),
                        "source_line": target_line["text"],
                        "method": f"label_anchored_offset{offset}",
                    })
            else:
                # Generic field: grab a plausible alphanumeric token after label
                if offset == 0:
                    for alias, mode in label_specs:
                        idx_in_text = text.find(alias.upper())
                        if idx_in_text >= 0:
                            tail = text[idx_in_text + len(alias):].strip(" :.")
                            tokens = tail.split()
                            if tokens:
                                value = tokens[0]
                                # Sanity filter: must contain digits and be reasonable length
                                if 4 <= len(value) <= 25 and any(c.isdigit() for c in value):
                                    candidates.append({
                                        "field": field_name,
                                        "value": value,
                                        "ocr_confidence": target_line["confidence"],
                                        "format_confidence": 0.7,
                                        "confidence": round(target_line["confidence"] * 0.7, 3),
                                        "source_line": target_line["text"],
                                        "method": "label_anchored_inline",
                                    })
                            break
                else:
                    tokens = text.split()
                    for token in tokens:
                        if 4 <= len(token) <= 25 and any(c.isdigit() for c in token):
                            candidates.append({
                                "field": field_name,
                                "value": token,
                                "ocr_confidence": target_line["confidence"],
                                "format_confidence": 0.6,
                                "confidence": round(target_line["confidence"] * 0.6, 3),
                                "source_line": target_line["text"],
                                "method": f"label_anchored_nextline{offset}",
                            })
                            break
    return candidates


def _pick_best(candidates: list[dict], field_name: str = "") -> Optional[dict]:
    if not candidates:
        return None

    # For total_amount: prefer values with thousand-separator commas
    # (real freight totals are formatted with commas), and amounts >= 100
    # (filters out package counts near "Total Wt" labels).
    if field_name == "total_amount":
        # First filter: drop tiny candidates that are clearly not totals
        def _amount_value(c):
            try:
                return float(c["value"].replace(",", ""))
            except (ValueError, AttributeError):
                return 0.0
        # Prefer values >= 1000 if any exist; else fall through to all
        big_enough = [c for c in candidates if _amount_value(c) >= 1000.0]
        candidates = big_enough if big_enough else candidates
        # Among remaining, prefer comma-formatted (real currency formatting)
        with_commas = [c for c in candidates if "," in c["value"]]
        if with_commas:
            candidates = with_commas

    return max(candidates, key=lambda c: c["confidence"])


def extract_fields(lines: list[dict]) -> dict:
    """Run extraction on all known fields."""
    raw_text = "\n".join(line["text"] for line in lines)
    doc_type, doc_type_conf = classify_document_type(raw_text)

    extracted: dict[str, dict] = {}

    # Fields with primary regex patterns
    for field_name, pattern in FIELD_PATTERNS.items():
        candidates = []

        # Direct regex + fuzzy: skip for label-anchored-only fields
        if field_name not in LABEL_ANCHORED_ONLY:
            candidates.extend(_extract_with_pattern(field_name, pattern, lines))

        # Label-anchored search
        if field_name in FIELD_LABELS:
            label_candidates = _extract_label_anchored(
                field_name, FIELD_LABELS[field_name], pattern, lines
            )
            candidates.extend(label_candidates)

        best = _pick_best(candidates, field_name)
        if best is not None:
            extracted[field_name] = best

    # Generic label-only fields (no primary regex)
    for field_name in ["invoice_no", "lr_no"]:
        if field_name not in FIELD_LABELS:
            continue
        candidates = _extract_label_anchored(
            field_name, FIELD_LABELS[field_name], None, lines
        )
        best = _pick_best(candidates, field_name)
        if best is not None:
            extracted[field_name] = best

    return {
        "document_type": doc_type,
        "document_type_confidence": doc_type_conf,
        "fields": extracted,
    }
