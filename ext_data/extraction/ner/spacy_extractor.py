
from __future__ import annotations

from ext_data.extraction.nlp_loader import get_spacy


def extract_entities(text: str) -> dict[str, list[str]]:
    nlp = get_spacy()
    doc = nlp(text)

    entities: dict[str, list[str]] = {}
    for ent in doc.ents:
        label = ent.label_
        value = ent.text.strip()
        if not value:
            continue
        entities.setdefault(label, [])
        if value not in entities[label]:
            entities[label].append(value)

    return entities
