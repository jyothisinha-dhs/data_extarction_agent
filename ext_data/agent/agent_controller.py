
from __future__ import annotations

import logging
import re
from typing import Any

from ext_data.ingestion.file_detector import FileDetector
from ext_data.parsers.pdf_parser import PDFParser
from ext_data.parsers.pdf_block_parser import PDFBlockParser
from ext_data.parsers.layout_analyzer import LayoutAnalyzer
from ext_data.parsers.docx_parser import DOCXParser
from ext_data.parsers.ocr_engine import run_ocr, run_ocr_with_boxes
from ext_data.extraction.engine import ExtractionEngine
from ext_data.config import OCR_MIN_TEXT_LENGTH

logger = logging.getLogger(__name__)


class AgentController:



    def __init__(self) -> None:
        self._engine = ExtractionEngine()
        self._layout_analyzer = LayoutAnalyzer()

    def process(self, file_path: str) -> dict[str, Any]:


        # ── Step 1: Detect file type ──────────────────────────
        file_type = FileDetector.detect(file_path)
        logger.info("Detected file type: %s", file_type)

        text = ""
        word_boxes: list[dict] = []
        layout_fields: dict = {}

        # ── Step 2: Extract text ──────────────────────────────
        if file_type == "pdf":
            text, word_boxes, layout_fields = self._extract_from_pdf(file_path)
        elif file_type == "docx":
            text = self._extract_from_docx(file_path)

        if not text.strip():
            logger.error("No text could be extracted from %s", file_path)
            return {
                "document_type": "invoice",
                "error": "No text could be extracted from the document.",
            }

        logger.info(
            "Extracted %d characters of text, %d word boxes, %d layout fields.",
            len(text), len(word_boxes), len(layout_fields),
        )

        # ── Step 3: Run extraction engine ─────────────────────
        result = self._engine.run(text, word_boxes, layout_fields)

        # ── Step 4: Attach metadata ──────────────────────────
        result["_source_file"] = file_path

        return result

    # ── PDF extraction ────────────────────────────────────────

    def _extract_from_pdf(
        self, file_path: str,
    ) -> tuple[str, list[dict], dict]:


        flat_text = PDFParser.extract_text(file_path)
        text = flat_text
        word_boxes: list[dict] = []
        layout_fields: dict = {}

        if len(text.strip()) >= OCR_MIN_TEXT_LENGTH:
            logger.info("Digital PDF – running block-level layout extraction.")

            # Block-level extraction with spatial analysis
            try:
                blocks = PDFBlockParser.extract_blocks(file_path)
                page_w = PDFBlockParser.page_width(file_path)
                layout = self._layout_analyzer.analyze(blocks, page_w)

                # Use reconstructed text (layout-aware) instead of flat text
                if layout.reconstructed_text.strip():
                    text = layout.reconstructed_text
                    logger.info(
                        "Layout analysis: %d vendor lines, %d bill-to lines, "
                        "%d table rows, %d totals, %d header fields.",
                        len(layout.vendor_zone),
                        len(layout.bill_to_zone),
                        len(layout.table_rows),
                        len(layout.totals),
                        len(layout.header_fields),
                    )

                # Package layout-derived fields for the extraction engine
                layout_fields = self._layout_to_fields(layout)

                # Preserve flat text for fields (e.g. payment terms) that
                # may appear in sections dropped by layout reconstruction
                layout_fields["_flat_text"] = flat_text

            except Exception as exc:
                logger.warning(
                    "Block extraction failed, using flat text: %s", exc,
                )
                # Fall through with the flat text from PDFParser

            # Still run OCR for bounding boxes (useful for line-item table parsing)
            try:
                _, word_boxes = run_ocr_with_boxes(file_path)
            except Exception as exc:
                logger.warning("OCR box extraction failed (non-critical): %s", exc)
        else:
            logger.info("Scanned PDF detected – running full OCR.")
            try:
                text, word_boxes = run_ocr_with_boxes(file_path)
            except Exception as exc:
                logger.error("OCR failed: %s", exc)
                text = PDFParser.extract_text(file_path)

        return text, word_boxes, layout_fields

    @staticmethod
    def _layout_to_fields(layout) -> dict:


        fields: dict = {}

        if layout.vendor_zone:
            # Join vendor zone lines that look like a name (no address markers)
            name_parts: list[str] = []
            address_parts: list[str] = []
            for line in layout.vendor_zone:
                stripped = line.strip()
                # Lines with digits, commas, or postal patterns are likely address
                if re.search(r"\d.*[A-Z]{1,2}\d", stripped) or ", " in stripped:
                    address_parts.append(stripped)
                elif address_parts:
                    # Once we hit address, rest is address
                    address_parts.append(stripped)
                else:
                    name_parts.append(stripped)
            fields["vendor_name"] = " ".join(name_parts) if name_parts else layout.vendor_zone[0]
            if address_parts:
                fields["vendor_address"] = ", ".join(address_parts)

        if layout.bill_to_zone:
            fields["bill_to"] = ", ".join(layout.bill_to_zone)

        fields.update(layout.header_fields)

        if layout.totals:
            for key, val in layout.totals.items():
                fields[key] = val

        if layout.table_headers and layout.table_rows:
            fields["_table_headers"] = layout.table_headers
            fields["_table_rows"] = layout.table_rows

        if layout.payment_zone:
            fields["_payment_zone"] = layout.payment_zone

        return fields

    # ── DOCX extraction ───────────────────────────────────────

    @staticmethod
    def _extract_from_docx(file_path: str) -> str:
        logger.info("DOCX – extracting text via python-docx.")
        return DOCXParser.extract_text(file_path)
