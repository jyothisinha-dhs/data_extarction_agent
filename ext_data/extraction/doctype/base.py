"""
Abstract base class for document-type extractors.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any


class BaseExtractor(ABC):
    """
    Every document-type extractor must implement *extract()*.

    Parameters passed in via the context dict:
      - text          : raw text of the document
      - spacy_ents    : dict from spaCy NER
      - gliner_ents   : dict from GLiNER NER
      - word_boxes    : OCR word boxes (may be empty)
    """

    @abstractmethod
    def extract(self, context: dict[str, Any]) -> dict[str, Any]:
        """Return structured fields for this document type."""
        ...
