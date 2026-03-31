"""
Map internal extraction results to the target output schemas.

Produces two dicts:
  1. Invoice-level fields  -> (invoice_name)_invoice.json
  2. Line-item-level fields -> (invoice_name)_line_items.json

Fields that have no extracted value are left as empty strings.
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta
from typing import Any


# ── Helpers ──────────────────────────────────────────────────

def _parse_numeric(val: str) -> str:
    """Strip currency symbols, return clean numeric string or ''."""
    if not val:
        return ""
    cleaned = re.sub(r"[£$€¥₹\u00a3\s]", "", val).strip()
    # Keep commas for readability? No — output clean numbers.
    cleaned = cleaned.replace(",", "")
    try:
        float(cleaned)
        return cleaned
    except ValueError:
        return val


def _compute_tax_percent(subtotal: str, tax: str) -> str:
    """Derive tax percentage from subtotal and tax amounts."""
    try:
        sub_val = float(_parse_numeric(subtotal))
        tax_val = float(_parse_numeric(tax))
        if sub_val > 0:
            pct = (tax_val / sub_val) * 100
            return f"{pct:.1f}"
    except (ValueError, ZeroDivisionError):
        pass
    return ""


_DATE_FORMATS = [
    "%d/%m/%Y",          # 27/09/2024
    "%d-%m-%Y",          # 27-09-2024
    "%Y-%m-%d",          # 2024-09-27
    "%d/%m/%y",          # 27/09/24
    "%d-%m-%y",          # 27-09-24
    "%d %B %Y",          # 27 September 2024
    "%d %b %Y",          # 27 Sep 2024
    "%d %b, %Y",         # 1 Oct, 2024
    "%d %B, %Y",         # 1 October, 2024
    "%B %d, %Y",         # September 27, 2024
    "%b %d, %Y",         # Sep 27, 2024
]


def _parse_date(date_str: str) -> datetime | None:
    """Try to parse a date string in common invoice formats."""
    if not date_str:
        return None

    # Normalise ordinal suffixes: "1st" -> "1", "2nd" -> "2", etc.
    cleaned = re.sub(r"(\d{1,2})(?:st|nd|rd|th)\b", r"\1", date_str)
    # Collapse extra whitespace
    cleaned = " ".join(cleaned.split()).strip()

    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(cleaned, fmt)
        except ValueError:
            continue
    return None


def _format_date(dt: datetime, original: str) -> str:
    """Format a datetime back to the same style as the original date string."""
    if "/" in original:
        return dt.strftime("%d/%m/%Y")
    if "-" in original and re.match(r"\d{4}-", original):
        return dt.strftime("%Y-%m-%d")
    if "-" in original:
        return dt.strftime("%d-%m-%Y")
    return dt.strftime("%d/%m/%Y")


def _normalize_date(date_str: str) -> str:
    """Normalize any date string to DD/MM/YYYY format, or '' if unparseable."""
    parsed = _parse_date(date_str)
    if parsed is None:
        return ""
    return parsed.strftime("%d/%m/%Y")


def _default_due_date(invoice_date: str, days: int = 90) -> str:
    """Return invoice_date + days in DD/MM/YYYY format, or '' if unparseable."""
    parsed = _parse_date(invoice_date)
    if parsed is None:
        return ""
    due = parsed + timedelta(days=days)
    return due.strftime("%d/%m/%Y")


# ── Invoice mapping ─────────────────────────────────────────

def map_invoice(result: dict[str, Any]) -> dict[str, str]:
    """
    Map extraction result to invoice-level output schema.

    All 28 fields are always present; missing values are "".
    """
    subtotal = result.get("subtotal", "")
    tax = result.get("tax", "")
    total = result.get("total_amount", "")
    tax_pct = _compute_tax_percent(subtotal, tax)

    invoice_date_raw = result.get("invoice_date", "")
    due_date_raw = result.get("due_date", "")
    terms_days = result.get("payment_terms_days", "")

    # Normalize dates to DD/MM/YYYY
    invoice_date = _normalize_date(invoice_date_raw)
    due_date = _normalize_date(due_date_raw)

    # Due date priority: explicit due_date > invoice_date + terms_days > invoice_date + 90
    if not due_date and invoice_date_raw:
        days = int(terms_days) if terms_days else 90
        due_date = _default_due_date(invoice_date_raw, days)

    # Payment terms: only populate if explicitly mentioned in the invoice
    payment_terms = f"Net {terms_days}" if terms_days else ""

    # Buyer: extract company name from bill_to (first part before comma/address)
    bill_to = result.get("bill_to", "")
    buyer_name = bill_to.split(",")[0].strip() if bill_to else ""

    return {
        "invoice_id": result.get("invoice_number", ""),
        "po_id": result.get("po_number", ""),
        "supplier_name": result.get("vendor_name", ""),
        "buyer_id": buyer_name,
        "requisition_id": "",
        "requested_by": "",
        "requested_date": "",
        "invoice_date": invoice_date,
        "due_date": due_date,
        "invoice_paid_date": "",
        "payment_terms": payment_terms,
        "currency": result.get("currency", ""),
        "invoice_amount": _parse_numeric(subtotal),
        "tax_percent": tax_pct,
        "tax_amount": _parse_numeric(tax),
        "invoice_total_incl_tax": _parse_numeric(total),
        "exchange_rate_to_usd": "",
        "converted_amount_usd": "",
        "country": "",
        "region": "",
        "invoice_status": "",
        "ai_flag_required": "",
        "trigger_type": "",
        "trigger_context_description": "",
        "created_date": "",
        "created_by": "",
        "last_modified_by": "",
        "last_modified_date": "",
    }


# ── Line items mapping ──────────────────────────────────────

def map_line_items(
    result: dict[str, Any],
) -> list[dict[str, str]]:
    """
    Map extraction result to line-item output schema.

    Each line item gets all 14 fields; missing values are "".
    """
    invoice_id = result.get("invoice_number", "")
    po_id = result.get("po_number", "")
    items = result.get("line_items", [])

    # Derive invoice-level tax percent for per-line computation
    subtotal = result.get("subtotal", "")
    tax = result.get("tax", "")
    tax_pct = _compute_tax_percent(subtotal, tax)

    mapped: list[dict[str, str]] = []
    for i, item in enumerate(items, start=1):
        unit_price = item.get("unit_price", "")
        quantity = item.get("quantity", "")
        line_total = item.get("amount", "")

        # Compute per-line tax and total with tax
        line_tax = ""
        total_with_tax = ""
        try:
            lt_val = float(_parse_numeric(line_total))
            if tax_pct:
                pct = float(tax_pct) / 100
                line_tax_val = lt_val * pct
                line_tax = f"{line_tax_val:.2f}"
                total_with_tax = f"{lt_val + line_tax_val:.2f}"
        except (ValueError, ZeroDivisionError):
            pass

        mapped.append({
            "invoice_id": invoice_id,
            "line_no": str(i),
            "item_id": item.get("item", ""),
            "quantity": quantity,
            "unit_price": _parse_numeric(unit_price),
            "tax_percent": tax_pct,
            "po_id": po_id,
            "line_total": _parse_numeric(line_total),
            "tax_amount": line_tax,
            "total_with_tax": total_with_tax,
            "created_date": "",
            "created_by": "",
            "last_modified_by": "",
            "last_modified_date": "",
        })

    return mapped
