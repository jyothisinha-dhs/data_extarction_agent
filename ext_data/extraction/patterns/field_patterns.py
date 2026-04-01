
from __future__ import annotations

import re
from typing import Optional

# Currency char that PyMuPDF may render – U+00A3 is £
_CURR = r"[£$€¥₹\u00a3]"


# ── Invoice number ────────────────────────────────────────────

_INVOICE_NUM_PATTERNS = [
    # "INVOICE\n148769" (title followed by number on next line)
    re.compile(
        r"(?:^|\n)\s*INVOICE\s*\n\s*(\d{3,20})\s*(?:\n|$)",
    ),
    # "Invoice No. 2025-290" or "Invoice No: 148769" – value must contain digits
    # Handles colon, period, or whitespace after "No"/"Number"
    re.compile(
        r"(?:invoice\s*(?:no|number|#|num))\s*[.:\s]*\n?\s*"
        r"(\d[\w\-/]{2,20})",
        re.IGNORECASE,
    ),
    # "Invoice No. INV-148769" – alphanumeric with digits
    re.compile(
        r"(?:invoice\s*(?:no|number|#|num))\s*[.:\s]*\n?\s*"
        r"([A-Z][\w\-/]*\d[\w\-/]*)",
        re.IGNORECASE,
    ),
    re.compile(
        r"(?:inv[\s.#:]+)"
        r"(\d[\w\-/]{2,20})",
        re.IGNORECASE,
    ),
    re.compile(
        r"(?:bill\s*(?:no|number|#)[\s.:]*)"
        r"(\d[\w\-/]{2,20})",
        re.IGNORECASE,
    ),
]


def find_invoice_number(text: str) -> Optional[str]:
    for pat in _INVOICE_NUM_PATTERNS:
        m = pat.search(text)
        if m:
            return m.group(1).strip()
    return None


# ── PO number ─────────────────────────────────────────────────

_PO_NUM_PATTERNS = [
    # "Purchase Order Number: PO519999" – value may have "PO" prefix
    re.compile(
        r"(?:purchase\s*order\s*(?:no|number|#)?)\s*[:\s]*\n?\s*"
        r"(?:PO\s*)?(\d[\w\-/]{2,20})",
        re.IGNORECASE,
    ),
    # "PO No: 526689" or "PO Reference: 389948" (value on same line)
    re.compile(
        r"(?:p\.?o\.?\s*(?:no|number|#|num|ref(?:erence)?)?)\s*[.:\s]+(?:PO\s*)?(\d[\w\-/]{2,20})",
        re.IGNORECASE,
    ),
    # "PO No:\n526689" or "PO No:\nPO526689" (value on next line)
    re.compile(
        r"(?:p\.?o\.?\s*(?:no|number|#|num|ref(?:erence)?)?)\s*[.:\s]*\n\s*(?:PO\s*)?(\d[\w\-/]{2,20})",
        re.IGNORECASE,
    ),
    # "526689\nPO No:" (value BEFORE label – common in column-based PDF layout)
    # Negative lookahead: the PO label must NOT be immediately followed by digits
    # (that would be a standalone "PO507222" which is a different pattern)
    re.compile(
        r"(\d{4,20})\s*\n\s*(?:p\.?o\.?\s*(?:no|number|#|num|ref(?:erence)?)?)\s*[.:\s]*(?!\d)",
        re.IGNORECASE,
    ),
    # Standalone "PO507222" on its own line (no label, just PO prefix + digits)
    # Require at least 5 digits to avoid matching years like "2025"
    re.compile(
        r"(?:^|\n)\s*PO\s*(\d{5,20})\s*(?:\n|$)",
    ),
]


def find_po_number(text: str) -> Optional[str]:
    for pat in _PO_NUM_PATTERNS:
        m = pat.search(text)
        if m:
            return m.group(1).strip()
    return None


# ── Dates ─────────────────────────────────────────────────────

_DATE_PATTERNS = [
    re.compile(r"\b(\d{1,2}[/\-]\d{1,2}[/\-]\d{2,4})\b"),
    # "Jan 10, 2024" or "January 10 2024"
    re.compile(
        r"\b((?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*"
        r"\s+\d{1,2},?\s+\d{4})\b",
        re.IGNORECASE,
    ),
    # "10 Jan, 2024" or "10th January 2024" or "1st Oct, 2024"
    re.compile(
        r"\b(\d{1,2}(?:st|nd|rd|th)?\s+(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*"
        r",?\s+\d{4})\b",
        re.IGNORECASE,
    ),
    re.compile(r"\b(\d{4}-\d{2}-\d{2})\b"),
    # "Mar 2025" or "March 2025" – month + year only (no day)
    re.compile(
        r"\b((?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*"
        r"\s+\d{4})\b",
        re.IGNORECASE,
    ),
]


def find_all_dates(text: str) -> list[str]:
    dates: list[str] = []
    for pat in _DATE_PATTERNS:
        for m in pat.finditer(text):
            val = m.group(1).strip()
            if val not in dates:
                dates.append(val)
    return dates


_INVOICE_DATE_PATTERNS = [
    # "Date Issued:\n...\n27/09/2024" – search ahead for a date
    re.compile(
        r"(?:invoice\s*date|date\s*(?:of\s*)?invoice|date\s*issued|issued\s*(?:on|date))"
        r"[\s.:]*\n?([\s\S]{0,200})",
        re.IGNORECASE,
    ),
    re.compile(r"(?:date)[\s.:]+(\d{1,2}[/\-]\d{1,2}[/\-]\d{2,4})", re.IGNORECASE),
]


def find_invoice_date(text: str) -> Optional[str]:
    for pat in _INVOICE_DATE_PATTERNS:
        m = pat.search(text)
        if m:
            raw = m.group(1).strip()
            for dp in _DATE_PATTERNS:
                dm = dp.search(raw)
                if dm:
                    return dm.group(1)
    return None


_DUE_DATE_PATTERNS = [
    re.compile(
        r"(?:due\s*date|payment\s*due|date\s*due|pay\s*by)"
        r"[\s.:]*\n?([\s\S]{0,80})",
        re.IGNORECASE,
    ),
]


def find_due_date(text: str) -> Optional[str]:
    for pat in _DUE_DATE_PATTERNS:
        m = pat.search(text)
        if m:
            raw = m.group(1).strip()
            for dp in _DATE_PATTERNS:
                dm = dp.search(raw)
                if dm:
                    return dm.group(1)
    return None


# ── Monetary amounts ──────────────────────────────────────────

_CURRENCY_SYMBOLS = {
    "£": "GBP", "\u00a3": "GBP",
    "$": "USD", "€": "EUR", "¥": "JPY", "₹": "INR",
}

_MONEY_PATTERN = re.compile(rf"({_CURR})\s*([\d,]+\.?\d*)")


def detect_currency(text: str) -> Optional[str]:
    m = _MONEY_PATTERN.search(text)
    if m:
        return _CURRENCY_SYMBOLS.get(m.group(1), m.group(1))
    for code in ("GBP", "USD", "EUR", "JPY", "INR"):
        if code in text.upper():
            return code
    return None


# ── TOTAL ─────────────────────────────────────────────────────
# Must NOT match "SUBTOTAL" – use word boundary or start-of-line

_TOTAL_PATTERNS = [
    # "TOTAL\n£3,391.98" – "TOTAL" at start of line (not SUBTOTAL)
    re.compile(
        rf"(?:^|\n)\s*TOTAL\s*[:\s]*\n\s*({_CURR}\s*[\d,]+\.?\d*)",
        re.IGNORECASE,
    ),
    # "TOTAL £3,391.98" on same line
    re.compile(
        rf"(?:^|\n)\s*TOTAL\s+({_CURR}\s*[\d,]+\.?\d*)",
        re.IGNORECASE,
    ),
    re.compile(
        rf"(?:grand\s*total|amount\s*due|balance\s*due)\s*[:\s]*\n?\s*({_CURR}?\s*[\d,]+\.?\d*)",
        re.IGNORECASE,
    ),
    re.compile(
        rf"(?:total\s*(?:amount|due|payable))\s*[:\s]*\n?\s*({_CURR}?\s*[\d,]+\.?\d*)",
        re.IGNORECASE,
    ),
]


# ── SUBTOTAL ──────────────────────────────────────────────────
# Handle: "Sub-Total\nTax (20%)\n£2,826.65\n£565.33"
# i.e. label block followed by value block

_SUBTOTAL_PATTERNS = [
    # "Sub-Total: £2,826.65" on same line
    re.compile(
        rf"(?:sub[\s\-]total|net\s*(?:amount|total))\s*[:\s]+({_CURR}?\s*[\d,]+\.?\d*)",
        re.IGNORECASE,
    ),
    # "Sub-Total\n...£2,826.65" – must have hyphen/space (NOT "SUBTOTAL" column header)
    re.compile(
        rf"(?:sub[\s\-]total)\s*\n"
        rf"(?:.*\n)*?"  # skip intervening lines (like "Tax (20%)")
        rf"\s*({_CURR}\s*[\d,]+\.?\d*)",
        re.IGNORECASE,
    ),
]


# ── TAX ───────────────────────────────────────────────────────
# Handle: "Tax (20%)\n£565.33" but also the tricky layout where
# Sub-Total and Tax labels come first, then their values

_TAX_PATTERNS = [
    # "Tax (20%) £565.33" – same line only (use [: \t]+ not [\s]+ to avoid matching across newlines)
    re.compile(
        rf"(?:tax|vat|gst|sales\s*tax)\s*(?:\([\d.]+%\))?[: \t]+({_CURR}\s*[\d,]+\.?\d*)",
        re.IGNORECASE,
    ),
]


def _extract_amount(patterns: list[re.Pattern], text: str) -> Optional[str]:
    for pat in patterns:
        m = pat.search(text)
        if m:
            raw = m.group(1).strip()
            if raw:
                return raw
    return None


def find_total(text: str) -> Optional[str]:
    return _extract_amount(_TOTAL_PATTERNS, text)


def find_subtotal(text: str) -> Optional[str]:
    # First try direct patterns
    result = _extract_amount(_SUBTOTAL_PATTERNS, text)
    if result:
        return result

    # Special case: labels block followed by values block
    m = re.search(
        rf"Sub[\s\-]?Total\s*\n\s*(?:Tax|VAT|GST).*?\n\s*({_CURR}\s*[\d,]+\.?\d*)\s*\n",
        text,
        re.IGNORECASE,
    )
    if m:
        return m.group(1).strip()

    return None


def find_tax(text: str) -> Optional[str]:
    # First try direct patterns
    result = _extract_amount(_TAX_PATTERNS, text)
    if result:
        return result

    # Special case: labels block then values – tax is the SECOND value
    m = re.search(
        rf"Sub[\s\-]?Total\s*\n\s*(?:Tax|VAT|GST).*?\n"
        rf"\s*{_CURR}\s*[\d,]+\.?\d*\s*\n"  # skip subtotal value
        rf"\s*({_CURR}\s*[\d,]+\.?\d*)",
        text,
        re.IGNORECASE,
    )
    if m:
        return m.group(1).strip()

    return None


# ── Bill-to / Ship-to blocks ─────────────────────────────────

_BILL_TO_PATTERN = re.compile(
    r"(?:bill\s*(?:to|ed\s*to))\s*[:\s]*\n?((?:.+\n?){1,10})",
    re.IGNORECASE,
)

_SHIP_TO_PATTERN = re.compile(
    r"(?:ship\s*to|deliver\s*to|delivery\s*address)\s*[:\s]*\n?((?:.+\n?){1,5})",
    re.IGNORECASE,
)


def find_bill_to(text: str) -> Optional[str]:
    m = _BILL_TO_PATTERN.search(text)
    if m:
        block = m.group(1).strip()
        lines = [l.strip() for l in block.split("\n") if l.strip()]
        filtered: list[str] = []
        for line in lines:
            # Stop at section boundaries
            if re.match(r"^(payable|notes|payment|bank|account|total|description|item\s+description|purchase\s*order|p\.?o\.?\s*(?:no|number|#|ref))", line, re.IGNORECASE):
                break
            # Skip lines that are just labels without values
            if re.match(r"^(date\s*issued|invoice\s*no|po\s*no)\s*[:.]?\s*$", line, re.IGNORECASE):
                continue
            # Skip standalone document-type labels (e.g. "INVOICE", "INVOICE TO")
            if re.match(r"^(invoice(\s+to)?|bill(\s+to)?|billed(\s+to)?|receipt|statement)\s*[:.]?\s*$", line, re.IGNORECASE):
                continue
            # Skip standalone dates
            if re.match(r"^\d{1,2}[/\-]\d{1,2}[/\-]\d{2,4}$", line):
                continue
            # Skip URLs, emails, and domain-like strings
            if re.match(r"^(https?://|www\.|.*@)", line, re.IGNORECASE):
                break
            if re.match(r"^[\w\-]+\.\w{2,3}(\.\w{2,3})?$", line):  # e.g. perryoffice.co.uk
                break
            filtered.append(line)
        if filtered:
            return ", ".join(filtered[:4])
    return None


def find_ship_to(text: str) -> Optional[str]:
    m = _SHIP_TO_PATTERN.search(text)
    if m:
        block = m.group(1).strip()
        lines = [l.strip() for l in block.split("\n") if l.strip()][:5]
        return ", ".join(lines)
    return None


# ── Recipient ────────────────────────────────────────────────

_RECIPIENT_PATTERN = re.compile(
    r"(?:recipient|attention|attn|for\s+the\s+attention\s+of)\s*[:\s]*\n?((?:.+\n?){1,5})",
    re.IGNORECASE,
)


def find_recipient(text: str) -> Optional[str]:
    m = _RECIPIENT_PATTERN.search(text)
    if m:
        block = m.group(1).strip()
        lines = [l.strip() for l in block.split("\n") if l.strip()]
        filtered: list[str] = []
        for line in lines:
            if re.match(r"^(payable|notes|payment|bank|account|total|description)", line, re.IGNORECASE):
                break
            if re.match(r"^(https?://|www\.|.*@)", line, re.IGNORECASE):
                break
            filtered.append(line)
        if filtered:
            return ", ".join(filtered[:3])
    return None


# ── Line-item patterns (text-based fallback) ──────────────────

_LINE_ITEM_PATTERN = re.compile(
    r"^(.+?)\s+"
    rf"({_CURR}?\d[\d,]*\.?\d{{0,2}})\s+"
    r"(\d+)\s+"
    rf"({_CURR}?\d[\d,]*\.?\d{{0,2}})\s*$",
    re.MULTILINE,
)

_LINE_ITEM_PATTERN_ALT = re.compile(
    r"^(.+?)\s+"
    r"(\d+)\s+"
    rf"({_CURR}?\d[\d,]*\.?\d{{0,2}})\s+"
    rf"({_CURR}?\d[\d,]*\.?\d{{0,2}})\s*$",
    re.MULTILINE,
)


def find_line_items_from_text(text: str) -> list[dict[str, str]]:
    # Pre-filter: remove phone number lines that look like data rows
    filtered_text = _remove_phone_lines(text)

    all_sets: list[list[dict[str, str]]] = []

    # Strategy 1: single-line patterns
    items: list[dict[str, str]] = []
    for m in _LINE_ITEM_PATTERN.finditer(filtered_text):
        desc = m.group(1).strip()
        if _is_summary_label(desc) or _is_phone_fragment(desc):
            continue
        items.append({
            "item": desc,
            "unit_price": m.group(2),
            "quantity": m.group(3),
            "amount": m.group(4),
        })
    if items:
        all_sets.append(items)

    items = []
    for m in _LINE_ITEM_PATTERN_ALT.finditer(filtered_text):
        desc = m.group(1).strip()
        if _is_summary_label(desc) or _is_phone_fragment(desc):
            continue
        items.append({
            "item": desc,
            "quantity": m.group(2),
            "unit_price": m.group(3),
            "amount": m.group(4),
        })
    if items:
        all_sets.append(items)

    # Strategy 2: newline-separated format
    items = _parse_newline_separated_table(filtered_text)
    if items:
        all_sets.append(items)

    if not all_sets:
        return []

    # Pick the best set: prefer more items with amounts, then longer descriptions
    def _set_quality(item_set: list[dict[str, str]]) -> tuple[int, float]:
        items_with_amounts = sum(1 for it in item_set if it.get("amount", "").strip())
        avg_desc_len = sum(len(it.get("item", "")) for it in item_set) / len(item_set)
        return (items_with_amounts, avg_desc_len)

    all_sets.sort(key=_set_quality, reverse=True)
    best = all_sets[0]

    # Enrich: if another set has longer descriptions for items with matching
    # amounts, use those longer descriptions (e.g. merge multi-line names
    # from newline-separated parser into regex results)
    for other_set in all_sets[1:]:
        for other_item in other_set:
            other_amt = re.sub(r"[£$€¥₹\u00a3,\s]", "", other_item.get("amount", ""))
            other_desc = other_item.get("item", "")
            for best_item in best:
                best_amt = re.sub(r"[£$€¥₹\u00a3,\s]", "", best_item.get("amount", ""))
                best_desc = best_item.get("item", "")
                # Same amount and the other description is longer and contains ours
                if (best_amt and best_amt == other_amt
                        and len(other_desc) > len(best_desc)
                        and best_desc.lower() in other_desc.lower()):
                    best_item["item"] = other_desc

    return best


def _parse_newline_separated_table(text: str) -> list[dict[str, str]]:
    lines = text.split("\n")

    # Find header block
    header_idx = _find_table_header(lines)
    if header_idx is None:
        return []

    header_info = _detect_header_columns(lines, header_idx)
    if not header_info:
        return []

    col_count, start_idx = header_info
    data_lines = lines[start_idx:]

    items: list[dict[str, str]] = []
    i = 0
    skipped = 0  # consecutive lines skipped without finding an item
    while i + col_count - 1 < len(data_lines):
        row = [data_lines[i + j].strip() for j in range(col_count)]

        desc = row[0]
        # Skip empty, summary, or numeric lines
        if not desc or _is_summary_label(desc) or _looks_like_number(desc) or _is_phone_fragment(desc):
            i += 1
            skipped += 1
            # If we've skipped too many lines, we've left the table
            if skipped > col_count + 2:
                break
            continue

        if col_count == 4:
            # Check if row[1] is a description continuation (not a number/price)
            if not _looks_like_number(row[1]) and i + col_count < len(data_lines):
                extra_desc = row[1]
                qty, price = row[2], row[3]
                amount_line = data_lines[i + col_count].strip()
                # Validate: qty or amount must be numeric
                if not (_looks_like_number(qty) or _looks_like_number(amount_line)):
                    i += 1
                    continue
                items.append({
                    "item": f"{desc} {extra_desc}",
                    "quantity": qty,
                    "unit_price": price,
                    "amount": amount_line,
                })
                skipped = 0
                i += col_count + 1
            else:
                # Validate: at least one numeric field
                if not any(_looks_like_number(row[j]) for j in range(1, 4)):
                    i += 1
                    skipped += 1
                    if skipped > col_count * 2:
                        break
                    continue
                items.append({
                    "item": desc,
                    "unit_price": row[1],
                    "quantity": row[2],
                    "amount": row[3],
                })
                skipped = 0
                i += col_count
        elif col_count == 3:
            if not _looks_like_number(row[1]) and i + col_count < len(data_lines):
                extra_desc = row[1]
                qty = row[2]
                amount_line = data_lines[i + col_count].strip()
                if not (_looks_like_number(qty) or _looks_like_number(amount_line)):
                    i += 1
                    skipped += 1
                    if skipped > col_count * 2:
                        break
                    continue
                items.append({
                    "item": f"{desc} {extra_desc}",
                    "quantity": qty,
                    "unit_price": "",
                    "amount": amount_line,
                })
                skipped = 0
                i += col_count + 1
            else:
                if not any(_looks_like_number(row[j]) for j in range(1, 3)):
                    i += 1
                    skipped += 1
                    if skipped > col_count * 2:
                        break
                    continue
                items.append({
                    "item": desc,
                    "quantity": row[1],
                    "unit_price": "",
                    "amount": row[2],
                })
                skipped = 0
                i += col_count
        else:
            i += 1

    return items


def _find_table_header(lines: list[str]) -> Optional[int]:


    header_starters = {"description", "item", "particular", "particulars",
                       "product", "service", "details"}
    for i, line in enumerate(lines):
        if line.strip().lower() in header_starters:
            return i
    return None


def _detect_header_columns(lines: list[str], header_start: int) -> Optional[tuple[int, int]]:


    header_keywords = {
        "description", "item", "particular", "particulars", "product",
        "service", "details", "price", "rate", "unit price", "cost",
        "qty", "quantity", "units", "count",
        "amount", "subtotal", "sub-total", "total", "line total", "extended",
    }

    col_count = 0
    i = header_start
    while i < len(lines):
        stripped = lines[i].strip().lower()
        if stripped in header_keywords:
            col_count += 1
            i += 1
        else:
            break

    if col_count >= 3:
        return col_count, i

    return None


_PHONE_RE = re.compile(
    r"(?:\+\d{1,3}[\s\-]?)?"           # optional country code: +44
    r"(?:\(?\d{2,5}\)?[\s\-]?)?"        # optional area code
    r"\d{3,4}[\s\-]\d{3,4}"            # core phone pattern: 7721 594 or 594 863
    r"(?:[\s\-]\d{2,4})?",             # optional extension
)


def _is_phone_fragment(s: str) -> bool:


    cleaned = s.strip()
    # Starts with + (country code)
    if cleaned.startswith("+"):
        return True
    # Entire string is just digits/spaces/dashes that match a phone pattern
    if _PHONE_RE.fullmatch(cleaned):
        return True
    return False


def _remove_phone_lines(text: str) -> str:


    lines = text.split("\n")
    filtered = []
    for line in lines:
        stripped = line.strip()
        # Skip lines that are phone numbers (e.g. "+44 7721 594 863")
        if stripped.startswith("+") and re.match(r"^\+[\d\s\-()]{7,20}$", stripped):
            continue
        if _PHONE_RE.fullmatch(stripped):
            continue
        filtered.append(line)
    return "\n".join(filtered)


def _looks_like_number(s: str) -> bool:


    cleaned = re.sub(rf"[£$€¥₹\u00a3,\s]", "", s)
    try:
        float(cleaned)
        return True
    except ValueError:
        return False


def _is_summary_label(label: str) -> bool:


    lower = label.lower().strip().rstrip(":")
    skip_exact = {"total", "sub-total", "subtotal", "tax", "vat", "gst", "discount",
                  "shipping", "freight", "balance", "amount due", "grand total", "net",
                  "total amount", "vat (20%)", "vat (10%)", "vat (5%)"}
    if lower in skip_exact:
        return True

    # Skip lines starting with summary keywords (e.g. "VAT (20%):", "Total Amount:", "TAX 20%")
    skip_starts = ["total amount", "vat ", "vat(", "sales tax", "grand total",
                   "tax ", "tax("]
    for prefix in skip_starts:
        if lower.startswith(prefix):
            return True

    # Skip lines containing payment/metadata keywords
    skip_contains = ["account no", "account number", "sort code", "bank",
                     "iban", "swift", "bic", "payable to", "remit to",
                     "po no", "invoice no", "date issued", "vat no"]
    for kw in skip_contains:
        if kw in lower:
            return True

    return False


# ── Payment terms ────────────────────────────────────────────

_PAYMENT_TERMS_PATTERNS = [
    # "Payment will be required within 60 days of receiving this invoice"
    re.compile(
        r"(?:payment|payable|pay)\s+(?:\w+\s+){0,4}(?:required|expected|needed)\s+within\s+(\d+)\s+days",
        re.IGNORECASE,
    ),
    # "Payment is due within 30 days from the date of the invoice"
    re.compile(
        r"(?:payment|payable|pay)\s+(?:is\s+)?due\s+within\s+(\d+)\s+days",
        re.IGNORECASE,
    ),
    # "Net 30", "Net 60", "Net 90"
    re.compile(
        r"\bNet\s+(\d+)\b",
        re.IGNORECASE,
    ),
    # "Terms: 30 days", "Payment terms: 60 days"
    re.compile(
        r"(?:payment\s*)?terms?\s*[:\s]+(\d+)\s*days",
        re.IGNORECASE,
    ),
    # "Due in 30 days"
    re.compile(
        r"due\s+in\s+(\d+)\s+days",
        re.IGNORECASE,
    ),
    # "within 30 days of invoice/receiving/receipt"
    re.compile(
        r"within\s+(\d+)\s+days\s+(?:of|from)",
        re.IGNORECASE,
    ),
    # "payable within 30 days"
    re.compile(
        r"payable\s+within\s+(\d+)\s+days",
        re.IGNORECASE,
    ),
]


def find_payment_terms(text: str) -> Optional[str]:
    for pat in _PAYMENT_TERMS_PATTERNS:
        m = pat.search(text)
        if m:
            return m.group(1)
    return None
