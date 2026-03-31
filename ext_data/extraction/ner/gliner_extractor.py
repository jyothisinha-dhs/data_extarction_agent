"""
Named-entity extraction via GLiNER – a zero-shot NER model.

GLiNER is especially useful for domain-specific labels that spaCy's
pretrained pipeline does not cover (e.g. "invoice number", "PO number").
"""

from __future__ import annotations

import logging
from ext_data.extraction.nlp_loader import get_gliner

logger = logging.getLogger(__name__)

# Labels we ask GLiNER to look for in invoice documents
INVOICE_LABELS = [
    "invoice number",
    "purchase order number",
    "date",
    "due date",
    "vendor name",
    "company name",
    "person name",
    "address",
    "total amount",
    "subtotal",
    "tax amount",
    "currency",
    "phone number",
    "email address",
    "bank account",
]


def extract_entities(text: str, labels: list[str] | None = None) -> dict[str, list[str]]:
    """
    Run GLiNER zero-shot NER on *text*.

    Parameters
    ----------
    text : str
        Raw document text.
    labels : list[str], optional
        Custom label set.  Defaults to INVOICE_LABELS.

    Returns
    -------
    dict
        label → deduplicated list of extracted spans.
    """
    if labels is None:
        labels = INVOICE_LABELS

    model = get_gliner()

    # GLiNER has a token-window limit; split long text into chunks
    chunks = _split_text(text, max_chars=1500)
    entities: dict[str, list[str]] = {}

    for chunk in chunks:
        try:
            preds = model.predict_entities(chunk, labels, threshold=0.3)
        except Exception as exc:
            logger.warning("GLiNER prediction failed on chunk: %s", exc)
            continue

        for pred in preds:
            label = pred["label"]
            value = pred["text"].strip()
            if not value:
                continue
            entities.setdefault(label, [])
            if value not in entities[label]:
                entities[label].append(value)

    return entities


def _split_text(text: str, max_chars: int = 1500) -> list[str]:
    """Split text into roughly *max_chars*-sized chunks at line boundaries."""
    lines = text.split("\n")
    chunks: list[str] = []
    current: list[str] = []
    length = 0

    for line in lines:
        if length + len(line) > max_chars and current:
            chunks.append("\n".join(current))
            current = []
            length = 0
        current.append(line)
        length += len(line) + 1

    if current:
        chunks.append("\n".join(current))

    return chunks
