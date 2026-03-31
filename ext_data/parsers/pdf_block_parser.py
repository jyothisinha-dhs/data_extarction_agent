"""
Block-level PDF text extraction using PyMuPDF get_text("dict").

Returns text lines with spatial coordinates (x/y bounding boxes),
enabling layout-aware reconstruction of multi-column invoices.
Unlike get_text("text"), this preserves the spatial relationship
between text elements so we can separate left/right columns and
keep table rows intact.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

import fitz  # PyMuPDF


@dataclass
class TextBlock:
    """A single line of text with its bounding box on the page."""

    text: str
    x0: float
    y0: float
    x1: float
    y1: float
    page: int = 0

    @property
    def mid_x(self) -> float:
        return (self.x0 + self.x1) / 2

    @property
    def mid_y(self) -> float:
        return (self.y0 + self.y1) / 2

    @property
    def width(self) -> float:
        return self.x1 - self.x0

    @property
    def height(self) -> float:
        return self.y1 - self.y0

    def __repr__(self) -> str:
        return (
            f"TextBlock({self.text!r}, "
            f"x={self.x0:.0f}-{self.x1:.0f}, "
            f"y={self.y0:.0f}-{self.y1:.0f})"
        )


# ── Text cleaning (mirrors pdf_parser.py logic) ──────────────


def _collapse_spaced_text(text: str) -> str:
    """Collapse spaced-out chars: 'I N V O I C E' → 'INVOICE'."""
    def _collapse(m: re.Match) -> str:
        return m.group(0).replace(" ", "")

    return re.sub(
        r"(?<!\S)([A-Za-z0-9:,] ){1,}[A-Za-z0-9:,](?!\S)",
        _collapse,
        text,
    )


def _clean_block_text(text: str) -> str:
    text = text.replace("\ufffd", "\u00a3")  # replacement char → £
    text = _collapse_spaced_text(text)
    return text.strip()


# ── Main parser ──────────────────────────────────────────────


class PDFBlockParser:
    """Extract text blocks with spatial coordinates from digital PDFs."""

    @staticmethod
    def extract_blocks(file_path: str) -> list[TextBlock]:
        """
        Extract all text lines with bounding-box coordinates.

        Uses ``page.get_text("dict")`` which returns a hierarchy of
        blocks → lines → spans.  We flatten to line-level TextBlock
        objects, combining all spans within each line.

        Returns
        -------
        list[TextBlock]
            Sorted by (page, y0, x0).
        """
        blocks: list[TextBlock] = []

        with fitz.open(file_path) as doc:
            for page_num, page in enumerate(doc):
                page_dict = page.get_text("dict")

                for block in page_dict.get("blocks", []):
                    # type 0 = text, type 1 = image
                    if block.get("type") != 0:
                        continue

                    for line in block.get("lines", []):
                        # Combine all spans in the line
                        line_text = ""
                        for span in line.get("spans", []):
                            line_text += span.get("text", "")

                        line_text = _clean_block_text(line_text)
                        if not line_text:
                            continue

                        bbox = line.get("bbox", block.get("bbox", [0, 0, 0, 0]))
                        blocks.append(TextBlock(
                            text=line_text,
                            x0=bbox[0],
                            y0=bbox[1],
                            x1=bbox[2],
                            y1=bbox[3],
                            page=page_num,
                        ))

        blocks.sort(key=lambda b: (b.page, b.y0, b.x0))
        return blocks

    @staticmethod
    def page_width(file_path: str) -> float:
        """Return the width of the first page in points."""
        with fitz.open(file_path) as doc:
            if doc.page_count > 0:
                return doc[0].rect.width
        return 595.0  # A4 default
