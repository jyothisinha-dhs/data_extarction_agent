
from __future__ import annotations

import re
import logging
from dataclasses import dataclass, field
from typing import Optional

logger = logging.getLogger(__name__)

# ── Source base scores ────────────────────────────────────────
# These represent the inherent reliability of each extraction method.

SOURCE_BASE_SCORES: dict[str, float] = {
    "nuextract":        0.72,
    "spacy":            0.68,
    "regex_context":    0.65,   # regex with a clear label nearby
    "regex_fallback":   0.55,   # regex without contextual label
    "ocr_table":        0.75,   # structured table from OCR boxes
    "heuristic":        0.60,   # layout / position based rules
    "text_table":       0.70,   # table parsed from plain text
    "layout":           0.78,   # spatially-derived from block-level PDF extraction
}


@dataclass
class Candidate:


    value: str
    confidence: float
    source: str

    def __repr__(self) -> str:
        return f"Candidate({self.value!r}, conf={self.confidence:.2f}, src={self.source!r})"


# ══════════════════════════════════════════════════════════════
#  QUALITY ADJUSTERS
#  Bump or penalise confidence based on data quality signals.
# ══════════════════════════════════════════════════════════════

_COMPANY_SUFFIXES = re.compile(
    r"\b(ltd|limited|llc|inc|incorporated|corp|corporation|plc|gmbh|"
    r"pvt|private|co|company|sa|srl|ag|pty)\b",
    re.IGNORECASE,
)

_CLEAN_MONEY_RE = re.compile(r"^[£$€¥₹\u00a3]?\s*[\d,]+\.\d{2}$")
_HAS_CURRENCY_RE = re.compile(r"[£$€¥₹\u00a3]")
_DATE_FULL_RE = re.compile(r"\d{1,2}[/\-]\d{1,2}[/\-]\d{4}")
_DATE_SHORT_RE = re.compile(r"\d{1,2}[/\-]\d{1,2}[/\-]\d{2}")


def adjust_vendor_name(c: Candidate) -> Candidate:


    v = c.value.strip()
    conf = c.confidence

    # Multi-word → boost
    word_count = len(v.split())
    if word_count >= 2:
        conf += 0.10
    elif word_count == 1 and len(v) <= 3:
        conf -= 0.10  # too short, likely noise

    # Has company suffix → strong boost
    if _COMPANY_SUFFIXES.search(v):
        conf += 0.12

    # All caps is common for vendor names on invoices → small boost
    if v.isupper() and word_count >= 1:
        conf += 0.03

    # Contains digits → probably not a name → penalise
    if re.search(r"\d", v):
        conf -= 0.15

    return Candidate(c.value, _clamp(conf), c.source)


def adjust_invoice_number(c: Candidate) -> Candidate:


    v = c.value.strip()
    conf = c.confidence

    # Purely numeric → good
    if re.match(r"^\d+$", v):
        conf += 0.08

    # Has a common prefix like INV-, #, etc. → very good
    if re.match(r"^(INV|INV-|#)\d+", v, re.IGNORECASE):
        conf += 0.10

    # Too short (< 3 chars) → suspicious
    if len(v) < 3:
        conf -= 0.15

    # Too long (> 20 chars) → probably captured extra text
    if len(v) > 20:
        conf -= 0.10

    # Contains spaces → unusual for invoice numbers
    if " " in v:
        conf -= 0.08

    return Candidate(c.value, _clamp(conf), c.source)


def adjust_date(c: Candidate) -> Candidate:


    v = c.value.strip()
    conf = c.confidence

    # Full 4-digit year → boost
    if _DATE_FULL_RE.match(v):
        conf += 0.12
    elif _DATE_SHORT_RE.match(v):
        conf += 0.05

    # ISO format (YYYY-MM-DD) → very clean
    if re.match(r"^\d{4}-\d{2}-\d{2}$", v):
        conf += 0.15

    # Contains non-date junk → penalise
    if re.search(r"[a-zA-Z]{4,}", v):
        conf -= 0.10

    # Validate numeric date components — reject impossible dates
    # (e.g., "20-36-44" where month=36 is the sort code, not a date)
    numeric_date = re.match(r"^(\d{1,2})[/\-](\d{1,2})[/\-](\d{2,4})$", v)
    if numeric_date:
        d, m, y = int(numeric_date.group(1)), int(numeric_date.group(2)), int(numeric_date.group(3))
        if m > 12 or d > 31 or (m == 0 or d == 0):
            conf -= 0.50  # invalid date → heavy penalty
        # Also reject 2-digit years that look like sort codes (e.g., 44)
        if y < 100 and y > 50:
            conf -= 0.20

    return Candidate(c.value, _clamp(conf), c.source)


def adjust_money(c: Candidate) -> Candidate:


    v = c.value.strip()
    conf = c.confidence

    # Clean format: £1,234.56 → strong boost
    if _CLEAN_MONEY_RE.match(v):
        conf += 0.15

    # Has currency symbol → boost
    if _HAS_CURRENCY_RE.search(v):
        conf += 0.08

    # No decimal places → slight penalty (amounts usually have .XX)
    if re.match(r"^[£$€¥₹\u00a3]?\s*[\d,]+$", v):
        conf -= 0.05

    # Contains non-numeric garbage → penalise
    stripped = re.sub(r"[£$€¥₹\u00a3,.\s]", "", v)
    if not stripped.isdigit():
        conf -= 0.20

    return Candidate(c.value, _clamp(conf), c.source)


def adjust_address(c: Candidate) -> Candidate:


    v = c.value.strip()
    conf = c.confidence

    # Longer addresses are usually more complete
    if len(v) > 40:
        conf += 0.10
    elif len(v) > 20:
        conf += 0.05
    elif len(v) < 10:
        conf -= 0.15

    # Contains postcode pattern → boost
    if re.search(r"[A-Z]{1,2}\d{1,2}\s*\d[A-Z]{2}", v, re.IGNORECASE):
        conf += 0.08  # UK postcode
    if re.search(r"\b\d{5}(?:-\d{4})?\b", v):
        conf += 0.08  # US ZIP

    # Contains comma separators (well-formatted) → boost
    if "," in v:
        conf += 0.05

    return Candidate(c.value, _clamp(conf), c.source)


def adjust_line_item(c: Candidate) -> Candidate:


    conf = c.confidence
    # Line items are stored as the source tag; the value is the entire row.
    # This is applied at the set level, not individual fields.
    return Candidate(c.value, _clamp(conf), c.source)


# ══════════════════════════════════════════════════════════════
#  PICKING THE BEST CANDIDATE
# ══════════════════════════════════════════════════════════════

def pick_best(candidates: list[Candidate]) -> str:
    if not candidates:
        return ""

    # Filter out empty values
    valid = [c for c in candidates if c.value.strip()]
    if not valid:
        return ""

    # Sort by confidence descending, then by value length descending (prefer more detail)
    valid.sort(key=lambda c: (c.confidence, len(c.value)), reverse=True)

    winner = valid[0]
    if len(valid) > 1:
        logger.debug(
            "Candidate ranking: winner=%r (%.2f), runner-up=%r (%.2f)",
            winner.value, winner.confidence,
            valid[1].value, valid[1].confidence,
        )

    return winner.value


def pick_best_money(candidates: list[Candidate]) -> str:
    if not candidates:
        return ""

    valid = [c for c in candidates if c.value.strip()]
    if not valid:
        return ""

    def _numeric(v: str) -> float:
        m = re.search(r"[\d,]+\.?\d*", v)
        if m:
            try:
                return float(m.group(0).replace(",", ""))
            except ValueError:
                pass
        return 0.0

    # Sort primarily by confidence; for ties (within 0.10), break by numeric value desc
    valid.sort(
        key=lambda c: (round(c.confidence, 1), _numeric(c.value)),
        reverse=True,
    )

    winner = valid[0]
    logger.debug("Money candidate winner: %r (conf=%.2f, val=%.2f)",
                 winner.value, winner.confidence, _numeric(winner.value))
    return winner.value


# ══════════════════════════════════════════════════════════════
#  HELPERS
# ══════════════════════════════════════════════════════════════

def _clamp(v: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return max(lo, min(hi, v))


def base_score(source: str) -> float:


    return SOURCE_BASE_SCORES.get(source, 0.50)
