"""
Table extraction from OCR bounding boxes.

Groups word boxes into rows (by Y position) and columns (by X alignment),
then maps columns to invoice line-item fields.
"""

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
    """
    Build structured line items from OCR word bounding boxes.

    Steps
    -----
    1. Sort boxes by Y then X.
    2. Group into rows – words whose Y midpoints are within *y_tolerance*.
    3. Within each row, cluster words into columns using *x_gap*.
    4. Identify the header row to determine column mapping.
    5. Parse data rows into line-item dicts.
    """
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
    """
    Scan rows for a header row that maps columns to line-item fields.
    Returns (header_row_index, {field_name: column_index}) or (None, None).
    """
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
_SKIP_LABELS = {"total", "sub-total", "subtotal", "tax", "vat", "discount",
                "shipping", "grand total", "net", "balance"}


def _parse_data_row(
    row_cells: list[str],
    col_map: dict[str, int],
) -> Optional[dict[str, str]]:
    """Parse a single data row using the column map."""
    item_idx = col_map.get("item")
    if item_idx is None or item_idx >= len(row_cells):
        return None

    description = row_cells[item_idx].strip()
    if not description or description.lower() in _SKIP_LABELS:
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

    return result
