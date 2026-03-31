"""
Named-entity extraction via NuExtract 3.8B (running locally on Ollama).

NuExtract is a structured extraction model that takes a JSON template
and fills in values from the input text.  It replaces GLiNER for
domain-specific labels (invoice number, PO number, etc.).
"""

from __future__ import annotations

import json
import re
import logging
import requests

from ext_data.config import OLLAMA_BASE_URL, NUEXTRACT_MODEL

logger = logging.getLogger(__name__)

# The JSON template that NuExtract will populate from invoice text.
# Field names are explicit to help the model distinguish vendor vs bill-to.
INVOICE_TEMPLATE = {
    "invoice number": "",
    "purchase order number": "",
    "invoice date": "",
    "due date": "",
    "vendor or seller name": "",
    "vendor or seller address": "",
    "bill to or invoice to company name": "",
    "bill to or invoice to address": "",
    "subtotal amount before tax": "",
    "tax amount": "",
    "total amount after tax": "",
    "currency code": "",
    "bank name": "",
    "bank account number": "",
    "bank sort code": "",
    "phone number": "",
    "email address": "",
}

# Map the explicit template keys back to the labels the pipeline expects
_LABEL_MAP = {
    "invoice number": "invoice number",
    "purchase order number": "purchase order number",
    "invoice date": "date",
    "due date": "due date",
    "vendor or seller name": "vendor name",
    "vendor or seller address": "address",
    "bill to or invoice to company name": "company name",
    "bill to or invoice to address": "bill_to_address",
    "subtotal amount before tax": "subtotal",
    "tax amount": "tax amount",
    "total amount after tax": "total amount",
    "currency code": "currency",
    "bank name": "bank name",
    "bank account number": "bank account",
    "bank sort code": "sort code",
    "phone number": "phone number",
    "email address": "email address",
}


def extract_entities(text: str, labels: list[str] | None = None) -> dict[str, list[str]]:
    """
    Run NuExtract via local Ollama on *text*.

    Parameters
    ----------
    text : str
        Raw document text.
    labels : list[str], optional
        Unused — kept for API compatibility with the old GLiNER interface.

    Returns
    -------
    dict
        label → deduplicated list of extracted values.
    """
    chunks = _split_text(text, max_chars=3000)
    entities: dict[str, list[str]] = {}

    for chunk in chunks:
        try:
            extracted = _call_nuextract(chunk)
        except Exception as exc:
            logger.warning("NuExtract extraction failed on chunk: %s", exc)
            continue

        for key, value in extracted.items():
            if key not in _LABEL_MAP:
                continue

            # Map to the pipeline's expected label
            label = _LABEL_MAP[key]
            values = value if isinstance(value, list) else [value]

            for v in values:
                v = str(v).strip()
                if not v:
                    continue
                entities.setdefault(label, [])
                if v not in entities[label]:
                    entities[label].append(v)

    return entities


def _call_nuextract(text: str) -> dict:
    """
    Call the NuExtract model via Ollama's local /api/generate endpoint.
    No API key required — Ollama runs entirely on localhost.
    """
    template_str = json.dumps(INVOICE_TEMPLATE, indent=2)

    prompt = f"""<|input|>
{text}
<|template|>
{template_str}
<|output|>"""

    response = requests.post(
        f"{OLLAMA_BASE_URL}/api/generate",
        json={
            "model": NUEXTRACT_MODEL,
            "prompt": prompt,
            "stream": False,
            "options": {
                "temperature": 0,
                "num_predict": 2048,
            },
        },
        timeout=120,
    )
    response.raise_for_status()

    raw_output = response.json().get("response", "").strip()
    logger.debug("NuExtract raw output: %s", raw_output[:500])

    return _parse_response(raw_output)


def _parse_response(raw: str) -> dict:
    """Parse NuExtract's JSON response, handling common quirks."""
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        pass

    # Sometimes the model wraps output in markdown code blocks
    m = re.search(r"```(?:json)?\s*\n?(.*?)```", raw, re.DOTALL)
    if m:
        try:
            return json.loads(m.group(1).strip())
        except json.JSONDecodeError:
            pass

    # Try to find any JSON object in the output
    brace_start = raw.find("{")
    brace_end = raw.rfind("}")
    if brace_start != -1 and brace_end > brace_start:
        try:
            return json.loads(raw[brace_start:brace_end + 1])
        except json.JSONDecodeError:
            pass

    logger.warning("Could not parse NuExtract output as JSON: %s", raw[:200])
    return {}


def _split_text(text: str, max_chars: int = 3000) -> list[str]:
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
