"""
Lazy-loaded NLP model singletons.

- spaCy → loaded eagerly on first import
"""

from __future__ import annotations

import logging
from typing import Optional

import spacy
from spacy.language import Language

from ext_data.config import SPACY_MODEL

logger = logging.getLogger(__name__)

# ── spaCy (eager) ─────────────────────────────────────────────

_spacy_nlp: Optional[Language] = None


def get_spacy() -> Language:
    global _spacy_nlp
    if _spacy_nlp is None:
        logger.info("Loading spaCy model: %s", SPACY_MODEL)
        try:
            _spacy_nlp = spacy.load(SPACY_MODEL)
        except OSError:
            logger.warning("spaCy model not found – downloading %s", SPACY_MODEL)
            from spacy.cli import download
            download(SPACY_MODEL)
            _spacy_nlp = spacy.load(SPACY_MODEL)
        logger.info("spaCy model loaded.")
    return _spacy_nlp
