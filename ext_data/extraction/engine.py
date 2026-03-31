"""
Extraction engine – orchestrates NER models + regex + invoice extractor.
"""

from __future__ import annotations

import logging
from typing import Any

from ext_data.extraction.ner.spacy_extractor import extract_entities as spacy_extract
from ext_data.extraction.ner.nuextract_extractor import extract_entities as nuextract_extract
from ext_data.extraction.doctype.invoice import InvoiceExtractor

logger = logging.getLogger(__name__)


class ExtractionEngine:
    """
    Combine multiple NER sources and delegate to the InvoiceExtractor.
    """

    def __init__(self) -> None:
        self._invoice_extractor = InvoiceExtractor()

    def run(
        self,
        text: str,
        word_boxes: list[dict] | None = None,
        layout_fields: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """
        Execute the full extraction pipeline.

        Parameters
        ----------
        text : str
            Raw document text.
        word_boxes : list[dict], optional
            OCR bounding boxes (from run_ocr_with_boxes).
        layout_fields : dict, optional
            Spatially-derived fields from block-level PDF extraction.

        Returns
        -------
        dict
            Structured invoice data.
        """
        if not text.strip():
            logger.warning("Empty text passed to ExtractionEngine.")
            return {"document_type": "invoice", "error": "No text could be extracted"}

        # ── NER extraction ────────────────────────────────────
        logger.info("Running spaCy NER...")
        spacy_ents = spacy_extract(text)
        logger.debug("spaCy entities: %s", list(spacy_ents.keys()))

        logger.info("Running NuExtract NER...")
        try:
            nuext_ents = nuextract_extract(text)
            logger.debug("NuExtract entities: %s", list(nuext_ents.keys()))
        except Exception as exc:
            logger.warning("NuExtract extraction failed: %s – continuing without it.", exc)
            nuext_ents = {}

        # ── Build context ─────────────────────────────────────
        context: dict[str, Any] = {
            "text": text,
            "spacy_ents": spacy_ents,
            "nuext_ents": nuext_ents,
            "word_boxes": word_boxes or [],
            "layout_fields": layout_fields or {},
        }

        # ── Run invoice extractor ─────────────────────────────
        logger.info("Running InvoiceExtractor...")
        result = self._invoice_extractor.extract(context)

        return result
