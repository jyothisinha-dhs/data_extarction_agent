
from __future__ import annotations

import re
import logging
from typing import Optional

from ext_data.config import LINE_ITEM_ROW_Y_TOLERANCE, LINE_ITEM_COL_X_GAP

logger = logging.getLogger(__name__)


def extract_table_from_boxes(
    word_boxes: list[dict],
    y_tolerance: int = LINE_ITEM_ROW_Y_TOLERANCE,
    x_gap: int = LINE_ITEM_COL_X_GAP,
) -> list[dict[str, str]]:


    if not word_boxes:
        return []

    # 1. Sort by Y then X
    boxes = sorted(word_boxes, key=lambda b: (b["y"], b["x"]))

    # 2. Group into rows
    rows: list[list[dict]] = []
    current_row: list[dict] = [boxes[0]]

    for box in boxes[1:]:
        prev_mid_y = current_row[-1]["y"] + current_row[-1]["h"] / 2
        curr_mid_y = box["y"] + box["h"] / 2

        if abs(curr_mid_y - prev_mid_y) <= y_tolerance:
            current_row.append(box)
        else:
            rows.append(current_row)
            current_row = [box]
    rows.append(current_row)

    # 3. Within each row, cluster words into columns
    text_rows: list[list[str]] = []
    for row in rows:
        row_sorted = sorted(row, key=lambda b: b["x"])
        columns: list[list[str]] = [[row_sorted[0]["text"]]]

        for i in range(1, len(row_sorted)):
            prev_right = row_sorted[i - 1]["x"] + row_sorted[i - 1]["w"]
            curr_left = row_sorted[i]["x"]
            gap = curr_left - prev_right

            if gap > x_gap:
                columns.append([row_sorted[i]["text"]])
            else:
                columns[-1].append(row_sorted[i]["text"])

        text_rows.append([" ".join(col) for col in columns])

    # 4. Find header row
    header_idx, col_map = _find_header(text_rows)
    if header_idx is None or col_map is None:
        logger.debug("Could not identify table header from OCR boxes.")
        return []

    # 5. Parse data rows
    items: list[dict[str, str]] = []
    for row_cells in text_rows[header_idx + 1 :]:
        item = _parse_data_row(row_cells, col_map)
        if item:
            items.append(item)

    return items


# ── Header detection ──────────────────────────────────────────

_HEADER_KEYWORDS = {
    "item": ["description", "item", "product", "service", "particular", "details"],
    "quantity": ["qty", "quantity", "units", "no", "count"],
    "unit_price": ["price", "rate", "unit price", "unit cost", "cost", "each"],
    "amount": ["amount", "subtotal", "sub-total", "total", "line total", "ext", "extended"],
}


def _find_header(
    text_rows: list[list[str]],
) -> tuple[Optional[int], Optional[dict[str, int]]]:


    for idx, row in enumerate(text_rows):
        col_map: dict[str, int] = {}
        for col_idx, cell in enumerate(row):
            cell_lower = cell.lower().strip()
            for field, keywords in _HEADER_KEYWORDS.items():
                if any(kw in cell_lower for kw in keywords):
                    if field not in col_map:
                        col_map[field] = col_idx

        # Need at least description + one numeric column
        if "item" in col_map and len(col_map) >= 2:
            return idx, col_map

    return None, None


# ── Data row parsing ──────────────────────────────────────────

_MONEY_RE = re.compile(r"[£$€¥₹]?\s*[\d,]+\.?\d*")
_PHONE_RE = re.compile(
    r"(?:\+\d{1,3}[\s\-]?)?"
    r"(?:\(?\d{2,5}\)?[\s\-]?)?"
    r"\d{3,4}[\s\-]\d{3,4}"
    r"(?:[\s\-]\d{2,4})?",
)
_SKIP_LABELS = {"total", "sub-total", "subtotal", "tax", "vat", "gst", "discount",
                "shipping", "freight", "grand total", "net", "balance", "total amount",
                "amount due", "vat (20%)", "vat (10%)", "vat (5%)"}


def _parse_data_row(
    row_cells: list[str],
    col_map: dict[str, int],
) -> Optional[dict[str, str]]:


    item_idx = col_map.get("item")
    if item_idx is None or item_idx >= len(row_cells):
        return None

    description = row_cells[item_idx].strip()
    desc_lower = description.lower().rstrip(":")
    if not description or desc_lower in _SKIP_LABELS:
        return None

    # Skip lines starting with summary/payment keywords
    _skip_starts = ("total amount", "vat ", "vat(", "sales tax", "grand total",
                    "tax ", "tax(", "tax:",
                    "account no", "account number", "sort code", "iban",
                    "swift", "bic", "bank", "payment")
    if any(desc_lower.startswith(prefix) for prefix in _skip_starts):
        return None

    # Skip phone numbers mistakenly parsed as line items
    if description.startswith("+") or _PHONE_RE.fullmatch(description):
        return None

    result: dict[str, str] = {"item": description}

    for field in ("quantity", "unit_price", "amount"):
        idx = col_map.get(field)
        if idx is not None and idx < len(row_cells):
            result[field] = row_cells[idx].strip()
        else:
            result[field] = ""

    # Validate: at least one numeric value present
    has_number = any(
        _MONEY_RE.search(result.get(f, ""))
        for f in ("quantity", "unit_price", "amount")
    )
    if not has_number:
        return None

    # Reject rows where numeric fields contain phone numbers
    for f in ("quantity", "unit_price", "amount"):
        val = result.get(f, "").strip()
        if val and (val.startswith("+") or _PHONE_RE.fullmatch(val)):
            return None

    return result
