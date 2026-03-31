"""
Spatial layout analysis for invoice PDFs.

Takes text blocks with (x, y) coordinates and reconstructs the document
structure by:
  - Grouping blocks into visual rows (same Y position)
  - Detecting left/right column layout in the header area
  - Identifying table regions via header keywords
  - Extracting table rows with columns aligned by X position
  - Pairing label → value in totals/footer sections

Produces two outputs:
  1. **reconstructed_text** – a layout-aware text string where columns
     are properly separated (not interleaved) so downstream regex and
     NER work correctly.
  2. **layout_fields** – structured dict of spatially-derived field
     values (vendor zone, bill-to zone, table rows, totals, etc.)
     that can feed into the confidence-scoring pipeline as a high-
     reliability candidate source.
"""

from __future__ import annotations

import re
import logging
from dataclasses import dataclass, field
from typing import Optional

from ext_data.parsers.pdf_block_parser import TextBlock
from ext_data.config import LINE_ITEM_ROW_Y_TOLERANCE

logger = logging.getLogger(__name__)

# ── Configuration ────────────────────────────────────────────

ROW_Y_TOLERANCE = 6.0          # points – blocks within this Y gap → same row
COLUMN_GAP_RATIO = 0.20        # fraction of page width that separates columns
TABLE_HEADER_KEYWORDS = {
    "description", "item", "particular", "particulars", "product",
    "service", "details", "qty", "quantity", "units", "count",
    "price", "rate", "unit price", "cost", "amount", "subtotal",
    "sub-total", "total", "line total", "extended",
}
TOTALS_KEYWORDS = {
    "sub-total", "subtotal", "tax", "vat", "gst", "total",
    "grand total", "amount due", "balance due", "net",
}
PAYMENT_KEYWORDS = {
    "bank", "account", "sort code", "iban", "swift", "bic",
    "payable to", "remit to",
}
BILL_TO_KEYWORDS = {
    "bill to", "billed to", "invoice to", "invoiced to",
    "sold to", "customer",
}

_CURR = r"[£$€¥₹\u00a3]"
_MONEY_RE = re.compile(rf"{_CURR}\s*[\d,]+\.?\d*")


# ── Data structures ──────────────────────────────────────────


@dataclass
class LayoutRow:
    """A visual row of text blocks at approximately the same Y position."""

    blocks: list[TextBlock] = field(default_factory=list)

    @property
    def y(self) -> float:
        return min(b.y0 for b in self.blocks) if self.blocks else 0

    @property
    def left_blocks(self) -> list[TextBlock]:
        """Blocks sorted left to right."""
        return sorted(self.blocks, key=lambda b: b.x0)

    @property
    def full_text(self) -> str:
        """All blocks joined left→right with tab separator."""
        return "\t".join(b.text for b in self.left_blocks)

    @property
    def texts(self) -> list[str]:
        return [b.text for b in self.left_blocks]

    def column_text(self, page_mid: float, side: str) -> str:
        """Text from blocks on the given side ('left' or 'right')."""
        if side == "left":
            parts = [b.text for b in self.left_blocks if b.mid_x < page_mid]
        else:
            parts = [b.text for b in self.left_blocks if b.mid_x >= page_mid]
        return " ".join(parts)


@dataclass
class InvoiceLayout:
    """Structured output from layout analysis."""

    # Zone text (list of lines per zone)
    vendor_zone: list[str] = field(default_factory=list)
    bill_to_zone: list[str] = field(default_factory=list)

    # Header fields found via label→value pairing
    header_fields: dict[str, str] = field(default_factory=dict)

    # Table data
    table_headers: list[str] = field(default_factory=list)
    table_rows: list[list[str]] = field(default_factory=list)

    # Totals (label → value)
    totals: dict[str, str] = field(default_factory=dict)

    # Payment zone lines
    payment_zone: list[str] = field(default_factory=list)

    # Reconstructed text for downstream pipeline
    reconstructed_text: str = ""


# ── Helpers ──────────────────────────────────────────────────


def _group_into_rows(
    blocks: list[TextBlock],
    y_tolerance: float = ROW_Y_TOLERANCE,
) -> list[LayoutRow]:
    """
    Group blocks into rows by Y proximity.

    Blocks whose y0 values are within *y_tolerance* points are
    considered to be on the same visual row.
    """
    if not blocks:
        return []

    rows: list[LayoutRow] = []
    current_row = LayoutRow(blocks=[blocks[0]])

    for block in blocks[1:]:
        if abs(block.y0 - current_row.blocks[0].y0) <= y_tolerance:
            current_row.blocks.append(block)
        else:
            rows.append(current_row)
            current_row = LayoutRow(blocks=[block])

    rows.append(current_row)
    return rows


def _is_table_header_row(row: LayoutRow) -> bool:
    """Check if a row contains enough table header keywords."""
    matches = 0
    for block in row.blocks:
        if block.text.strip().lower() in TABLE_HEADER_KEYWORDS:
            matches += 1
    # Need at least 2 header keywords (e.g. "Description" + "Qty")
    return matches >= 2


def _has_label(text: str, keywords: set[str]) -> Optional[str]:
    """Check if text starts with a known label keyword. Return the keyword."""
    lower = text.strip().lower().rstrip(":")
    for kw in keywords:
        if lower.startswith(kw):
            return kw
    return None


def _detect_page_mid(blocks: list[TextBlock], page_width: float) -> float:
    """
    Detect the column divider by finding the largest horizontal gap
    in the top portion of the page. Falls back to page center.
    """
    # Use blocks from the top third of the page
    if not blocks:
        return page_width / 2

    max_y = max(b.y1 for b in blocks)
    top_blocks = [b for b in blocks if b.y0 < max_y * 0.35]

    if len(top_blocks) < 2:
        return page_width / 2

    # Sort by x0 and find the largest gap
    sorted_blocks = sorted(top_blocks, key=lambda b: b.x0)
    best_gap = 0
    best_mid = page_width / 2

    for i in range(len(sorted_blocks) - 1):
        gap_start = sorted_blocks[i].x1
        gap_end = sorted_blocks[i + 1].x0
        gap = gap_end - gap_start

        if gap > best_gap and gap > page_width * COLUMN_GAP_RATIO:
            best_gap = gap
            best_mid = (gap_start + gap_end) / 2

    return best_mid


# ── Main analyzer ────────────────────────────────────────────


class LayoutAnalyzer:
    """
    Analyze spatial layout of invoice text blocks.

    Usage::

        from ext_data.parsers.pdf_block_parser import PDFBlockParser
        blocks = PDFBlockParser.extract_blocks("invoice.pdf")
        page_w = PDFBlockParser.page_width("invoice.pdf")
        layout = LayoutAnalyzer().analyze(blocks, page_w)
    """

    def analyze(
        self,
        blocks: list[TextBlock],
        page_width: float = 595.0,
    ) -> InvoiceLayout:
        if not blocks:
            return InvoiceLayout()

        layout = InvoiceLayout()
        rows = _group_into_rows(blocks)
        page_mid = _detect_page_mid(blocks, page_width)

        logger.debug(
            "Layout: %d blocks -> %d rows, page_mid=%.0f",
            len(blocks), len(rows), page_mid,
        )

        # ── Find table header row ────────────────────────────
        table_start = None
        for i, row in enumerate(rows):
            if _is_table_header_row(row):
                table_start = i
                layout.table_headers = [b.text.strip() for b in row.left_blocks]
                break

        # ── Find table end (totals / payment / end of data) ──
        table_end = None
        if table_start is not None:
            table_end = self._find_table_end(rows, table_start)

        # ── Process header zone (before table) ───────────────
        header_rows = rows[:table_start] if table_start else rows
        self._process_header_zone(header_rows, page_mid, layout)

        # ── Process table zone ───────────────────────────────
        if table_start is not None and table_end is not None:
            self._process_table_zone(rows, table_start, table_end, layout)

        # ── Process footer zone (after table) ────────────────
        footer_start = table_end if table_end else (table_start or len(rows))
        if footer_start < len(rows):
            self._process_footer_zone(rows[footer_start:], layout)

        # ── Build reconstructed text ─────────────────────────
        layout.reconstructed_text = self._reconstruct_text(layout, rows, page_mid)

        return layout

    # ── Header zone ──────────────────────────────────────────

    def _process_header_zone(
        self,
        rows: list[LayoutRow],
        page_mid: float,
        layout: InvoiceLayout,
    ) -> None:
        """
        Split the header area into left column (vendor) and right column
        (bill-to / invoice details). Also extract labelled fields.

        Filters out lines that are header fields (Invoice No, Date, PO)
        and title words ("INVOICE") from the vendor zone.
        """
        left_lines: list[str] = []
        right_lines: list[str] = []
        bill_to_label_side: str | None = None  # "left" or "right"

        # Lines to exclude from vendor zone (titles and field labels)
        _skip_vendor = re.compile(
            r"^(invoice|bill|receipt|statement|tax\s*invoice|credit\s*note"
            r"|invoice\s*no|inv\s*no|p\.?o\.?\s*no|date|due\s*date"
            r"|purchase\s*order)",
            re.IGNORECASE,
        )
        _date_line = re.compile(
            r"^\d{1,2}[/\-]\d{1,2}[/\-]"    # DD/MM/YYYY or DD-MM-YYYY
            r"|^(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)"
            r"|^\d{1,2}(?:st|nd|rd|th)?\s+(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)",  # 10 Jan, 2024 or 1st Oct, 2024
            re.IGNORECASE,
        )

        for row in rows:
            left_text = row.column_text(page_mid, "left")
            right_text = row.column_text(page_mid, "right")

            # Check for labelled header fields (Invoice No, Date, PO, etc.)
            extracted_field = False
            for block in row.left_blocks:
                if self._try_extract_header_field(block.text, row, layout):
                    extracted_field = True

            # Check for "Bill To" / "Invoice To" label and record which side
            for block in row.left_blocks:
                if _has_label(block.text.strip().lower(), BILL_TO_KEYWORDS):
                    if block.mid_x < page_mid:
                        bill_to_label_side = "left"
                    else:
                        bill_to_label_side = "right"
                    break

            # For rows with a bill-to label, extract non-label content
            # (e.g., "Billed to: Assurity Ltd" → keep "Assurity Ltd")
            full = row.full_text.lower()
            if _has_label(full, BILL_TO_KEYWORDS):
                _header_field_labels = re.compile(
                    r"^(invoice\s*no|inv\s*no|p\.?o\.?\s*no|date|po\s*no)",
                    re.IGNORECASE,
                )
                for block in row.left_blocks:
                    bt = block.text.strip()
                    bt_lower = bt.lower()
                    # Skip bill-to label, header field labels, and their values
                    if _has_label(bt_lower, BILL_TO_KEYWORDS):
                        continue
                    if _header_field_labels.match(bt_lower):
                        continue
                    # Skip values that match already-extracted header fields
                    if any(val and val == bt for val in layout.header_fields.values()):
                        continue
                    if block.mid_x < page_mid:
                        left_lines.append(bt)
                    else:
                        right_lines.append(bt)
                continue

            # Add to left/right zones (skip extracted fields, titles, dates)
            if left_text and not extracted_field:
                stripped = left_text.strip()
                if not _skip_vendor.match(stripped) and not _date_line.match(stripped):
                    left_lines.append(left_text)
                elif _date_line.match(stripped):
                    if "invoice_date" not in layout.header_fields:
                        dates = re.findall(
                            r"\d{1,2}[/\-]\d{1,2}[/\-]\d{2,4}", stripped,
                        )
                        if dates:
                            layout.header_fields["invoice_date"] = dates[0]
                        else:
                            layout.header_fields["invoice_date"] = stripped

            if right_text and not extracted_field:
                # Skip right-side text that's already captured as a header field value
                skip_right = False
                for val in layout.header_fields.values():
                    if val and val in right_text:
                        skip_right = True
                        break
                if not skip_right:
                    right_lines.append(right_text)

        raw_left = [l for l in left_lines if l.strip()]
        raw_right = [r for r in right_lines if r.strip()]

        # Clean bill-to zone: remove the "Invoice to:" / "Bill To:" label,
        # "PO NO:" lines, and other header field lines
        _skip_bill_to = re.compile(
            r"^(invoice\s*to|bill\s*to|billed\s*to|sold\s*to|customer)"
            r"|^(invoice\s*no|inv\s*no|p\.?o\.?\s*no|date|due\s*date)",
            re.IGNORECASE,
        )

        def _clean_zone(lines: list[str]) -> list[str]:
            return [l for l in lines if not _skip_bill_to.match(l.strip())]

        cleaned_left = _clean_zone(raw_left)
        cleaned_right = _clean_zone(raw_right)

        # Detect vendor/bill-to swap based on where the "Bill To" label was found
        if bill_to_label_side == "left":
            # "Billed to:" is on the left → left=bill-to, right=vendor
            layout.vendor_zone = cleaned_right
            layout.bill_to_zone = cleaned_left
        else:
            # Default (label on right or no label): left=vendor, right=bill-to
            layout.vendor_zone = cleaned_left
            layout.bill_to_zone = cleaned_right

        # Try to extract header fields from right-column lines too
        for line in right_lines:
            stripped = line.strip()
            if re.match(r"p\.?o\.?\s*no", stripped, re.IGNORECASE) and ":" in stripped:
                m = re.search(r":\s*(\S+)", stripped)
                if m and "po_number" not in layout.header_fields:
                    layout.header_fields["po_number"] = m.group(1)

    def _try_extract_header_field(
        self,
        text: str,
        row: LayoutRow,
        layout: InvoiceLayout,
    ) -> bool:
        """
        Extract label→value from header fields like 'Invoice No: 12345'.

        Returns True if a field was extracted.
        """
        field_labels = {
            r"invoice\s*(?:no|number|#|num)": "invoice_number",
            r"p\.?o\.?\s*(?:no|number|#|num)?": "po_number",
            r"(?:invoice\s*)?date\s*(?:issued)?": "invoice_date",
            r"due\s*date|payment\s*due": "due_date",
        }

        lower = text.strip().lower().rstrip(":")
        for pattern, field_name in field_labels.items():
            if re.match(pattern, lower):
                # Value might be in the same text after ":"
                colon_match = re.search(r":\s*(.+)", text)
                if colon_match:
                    layout.header_fields[field_name] = colon_match.group(1).strip()
                    return True

                # Or value might be in the next block on the same row
                blocks = row.left_blocks
                for i, b in enumerate(blocks):
                    if b.text == text and i + 1 < len(blocks):
                        layout.header_fields[field_name] = blocks[i + 1].text.strip()
                        return True
                return True  # Matched label but no value found
        return False

    # ── Table zone ───────────────────────────────────────────

    def _find_table_end(
        self,
        rows: list[LayoutRow],
        table_start: int,
    ) -> int:
        """
        Find where the table data ends. Looks for totals keywords,
        payment section, or a significant Y gap.

        The Y-gap threshold is adaptive: it measures the typical row
        spacing from the first two data rows and only breaks on gaps
        that are significantly larger (2x the normal spacing).
        """
        # Compute typical row spacing from first data rows
        typical_gap = 50.0  # generous default
        if table_start + 2 < len(rows):
            first_gap = rows[table_start + 2].y - rows[table_start + 1].y
            if first_gap > 5:
                typical_gap = first_gap
        gap_threshold = max(typical_gap * 2.0, 60.0)

        for i in range(table_start + 1, len(rows)):
            # Check individual blocks for totals/payment labels
            for block in rows[i].left_blocks:
                text_lower = block.text.strip().lower().rstrip(":")
                text_lower = re.sub(r"\s*\([\d.]+%\)", "", text_lower).strip()

                # Standalone totals label (not part of table header)
                if text_lower in TOTALS_KEYWORDS and i > table_start + 1:
                    return i

                # Payment section start
                if _has_label(text_lower, PAYMENT_KEYWORDS):
                    return i

            # Abnormally large Y gap suggests table ended
            if i > table_start + 2:
                prev_y = rows[i - 1].y
                curr_y = rows[i].y
                if curr_y - prev_y > gap_threshold:
                    return i

        return len(rows)

    def _process_table_zone(
        self,
        rows: list[LayoutRow],
        table_start: int,
        table_end: int,
        layout: InvoiceLayout,
    ) -> None:
        """
        Extract table data rows. Each row's blocks are aligned to
        the header columns by X position.

        Handles multi-line descriptions by merging continuation rows
        (rows that only have content in the description column) into
        the previous data row.
        """
        if table_start + 1 >= table_end:
            return

        header_row = rows[table_start]
        header_xs = [b.mid_x for b in header_row.left_blocks]
        n_cols = len(header_xs)

        for i in range(table_start + 1, table_end):
            row = rows[i]
            row_blocks = row.left_blocks

            if not row_blocks:
                continue

            # Skip rows that look like subtotals
            first_text = row_blocks[0].text.strip().lower()
            if first_text in TOTALS_KEYWORDS or first_text.startswith("sub"):
                continue

            # Assign blocks to columns by nearest header X position
            cells = [""] * n_cols
            for block in row_blocks:
                best_col = min(
                    range(n_cols),
                    key=lambda c: abs(block.mid_x - header_xs[c]),
                )
                if cells[best_col]:
                    cells[best_col] += " " + block.text
                else:
                    cells[best_col] = block.text

            if not cells[0].strip():
                continue

            # Check if this is a continuation row (only description, no numbers)
            has_numeric = any(
                _MONEY_RE.search(cells[c]) or re.match(r"^\d+$", cells[c].strip())
                for c in range(1, n_cols)
                if cells[c].strip()
            )

            if not has_numeric and layout.table_rows:
                # Merge into previous row's description
                layout.table_rows[-1][0] += " " + cells[0].strip()
            else:
                layout.table_rows.append(cells)

    # ── Footer zone (totals + payment) ───────────────────────

    def _process_footer_zone(
        self,
        rows: list[LayoutRow],
        layout: InvoiceLayout,
    ) -> None:
        """
        Extract totals and payment info from the footer zone.

        Handles mixed rows where totals labels (Tax, TOTAL) share
        horizontal space with payment labels (Bank Code, Bank Name)
        in a multi-column footer layout.
        """
        for row in rows:
            # Check each block individually — a single row may have
            # both payment info (left) and totals (right)
            for block in row.left_blocks:
                text = block.text.strip()
                text_lower = text.lower()

                # Try to extract as a total (block-level)
                self._try_extract_total_from_block(block, row, layout)

            # Collect payment-related blocks
            for block in row.left_blocks:
                text_lower = block.text.strip().lower()
                if _has_label(text_lower, PAYMENT_KEYWORDS):
                    layout.payment_zone.append(row.full_text)
                    break

    def _try_extract_total_from_block(
        self,
        block: TextBlock,
        row: LayoutRow,
        layout: InvoiceLayout,
    ) -> None:
        """
        Check if a block is a totals label, and if so find its value
        in the nearest block to its right on the same row.
        """
        total_labels = {
            "sub-total": "subtotal",
            "subtotal": "subtotal",
            "net": "subtotal",
            "tax": "tax",
            "vat": "tax",
            "gst": "tax",
            "total": "total",
            "grand total": "total",
            "amount due": "total",
            "balance due": "total",
        }

        text = block.text.strip()
        text_lower = text.lower().rstrip(":")
        # Strip percentage like "Tax (20%)"
        text_lower = re.sub(r"\s*\([\d.]+%\)", "", text_lower).strip()

        matched_field = None
        for kw, field_name in total_labels.items():
            if text_lower == kw:
                matched_field = field_name
                break

        if matched_field is None:
            # Also check if the block itself contains label + value
            for kw, field_name in total_labels.items():
                if text_lower.startswith(kw):
                    money = _MONEY_RE.search(text)
                    if money:
                        layout.totals[field_name] = money.group(0)
                        return
            return

        # Find the nearest monetary block to the right
        for other in row.left_blocks:
            if other.x0 > block.x1 and _MONEY_RE.search(other.text):
                layout.totals[matched_field] = other.text.strip()
                return

    # ── Text reconstruction ──────────────────────────────────

    def _reconstruct_text(
        self,
        layout: InvoiceLayout,
        rows: list[LayoutRow],
        page_mid: float,
    ) -> str:
        """
        Build a layout-aware text representation.

        Instead of interleaving left/right columns (which breaks regex),
        we output:
          1. Vendor zone lines
          2. Bill-to zone lines (with "Bill To:" label)
          3. Header fields (Invoice No, Date, PO, etc.)
          4. Table (header + data, tab-separated columns)
          5. Totals (label: value)
          6. Payment info
        """
        parts: list[str] = []

        # Vendor zone
        if layout.vendor_zone:
            parts.extend(layout.vendor_zone)
            parts.append("")

        # Bill-to zone
        if layout.bill_to_zone:
            parts.append("Bill To:")
            parts.extend(layout.bill_to_zone)
            parts.append("")

        # Header fields
        field_labels = {
            "invoice_number": "Invoice No",
            "po_number": "PO No",
            "invoice_date": "Date Issued",
            "due_date": "Due Date",
        }
        for key, label in field_labels.items():
            val = layout.header_fields.get(key, "")
            if val:
                parts.append(f"{label}: {val}")
        if layout.header_fields:
            parts.append("")

        # Table
        if layout.table_headers:
            parts.append("\t".join(layout.table_headers))
            for row_cells in layout.table_rows:
                parts.append("\t".join(row_cells))
            parts.append("")

        # Totals
        if layout.totals:
            for key in ("subtotal", "tax", "total"):
                val = layout.totals.get(key, "")
                if val:
                    label = {"subtotal": "Sub-Total", "tax": "Tax", "total": "TOTAL"}[key]
                    parts.append(f"{label}: {val}")
            parts.append("")

        # Payment info
        if layout.payment_zone:
            parts.extend(layout.payment_zone)

        text = "\n".join(parts)

        # If reconstruction produced very little, fall back to simple
        # row-based join (still better than interleaved flat text)
        if len(text.strip()) < 50:
            text = "\n".join(row.full_text for row in rows)

        return text
