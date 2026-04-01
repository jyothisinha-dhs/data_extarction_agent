
from __future__ import annotations

import re
import logging
from typing import Any

from ext_data.extraction.doctype.base import BaseExtractor
from ext_data.extraction.patterns import field_patterns as fp
from ext_data.extraction.tables.table_parser import extract_table_from_boxes
from ext_data.extraction.scoring import (
    Candidate,
    base_score,
    pick_best,
    pick_best_money,
    adjust_vendor_name,
    adjust_invoice_number,
    adjust_date,
    adjust_money,
    adjust_address,
)

logger = logging.getLogger(__name__)

# ── Validation helpers ────────────────────────────────────────

_DATE_RE = re.compile(
    r"\d{1,2}[/\-]\d{1,2}[/\-]\d{2,4}"              # DD/MM/YYYY, DD-MM-YYYY
    r"|\d{4}-\d{2}-\d{2}"                             # YYYY-MM-DD
    r"|\d{1,2}(?:st|nd|rd|th)?\s+(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\w*[\s,]+\d{4}"  # 1st Oct, 2024
    r"|(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\w*\s+\d{1,2},?\s+\d{4}"  # Oct 1, 2024
    r"|(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\w*\s+\d{4}",  # Mar 2025 (month+year)
    re.IGNORECASE,
)
_DIGITS_RE = re.compile(r"\d{2,}")
_MONEY_STRICT_RE = re.compile(r"^[£$€¥₹\u00a3]?\s*[\d,]+\.\d{2}$")
_MONEY_LOOSE_RE = re.compile(r"[£$€¥₹\u00a3]?\s*[\d,]+\.?\d*")


def _has_digits(s: str) -> bool:
    return bool(_DIGITS_RE.search(s))


def _is_clean_ner(s: str) -> bool:
    if "\n" in s:
        return False
    if len(s.strip()) < 2 or len(s.strip()) > 200:
        return False
    label_words = {"sub-total", "subtotal", "tax", "total", "invoice", "description",
                   "payable", "notes", "bank", "account"}
    if s.strip().lower().rstrip(":") in label_words:
        return False
    return True


def _looks_like_date(s: str) -> bool:
    return _is_clean_ner(s) and bool(_DATE_RE.search(s))


def _looks_like_money(s: str) -> bool:
    cleaned = s.strip()
    if not cleaned or not _is_clean_ner(s):
        return False
    if _MONEY_STRICT_RE.match(cleaned):
        return True
    return bool(_MONEY_LOOSE_RE.search(cleaned)) and _has_digits(cleaned)


def _looks_like_address(s: str) -> bool:
    if not _is_clean_ner(s):
        return False
    clean = s.strip()
    alpha_count = sum(1 for c in clean if c.isalpha())
    return len(clean) > 10 and alpha_count > 5


def _clean_value(s: str) -> str:
    return " ".join(s.split()).strip()


# ══════════════════════════════════════════════════════════════

class InvoiceExtractor(BaseExtractor):



    def extract(self, context: dict[str, Any]) -> dict[str, Any]:
        text: str = context.get("text", "")
        spacy_ents: dict[str, list[str]] = context.get("spacy_ents", {})
        nuext_ents: dict[str, list[str]] = context.get("nuext_ents", {})
        word_boxes: list[dict] = context.get("word_boxes", [])
        layout_fields: dict[str, Any] = context.get("layout_fields", {})

        result: dict[str, Any] = {"document_type": "invoice"}

        result["vendor_name"] = self._extract_vendor_name(text, spacy_ents, nuext_ents, layout_fields)
        result["vendor_address"] = self._extract_vendor_address(text, spacy_ents, nuext_ents, layout_fields)
        result["invoice_number"] = self._extract_invoice_number(text, spacy_ents, nuext_ents, layout_fields)
        result["po_number"] = self._extract_po_number(text, spacy_ents, nuext_ents, layout_fields)
        result["invoice_date"] = self._extract_invoice_date(text, spacy_ents, nuext_ents, layout_fields)
        result["due_date"] = self._extract_due_date(text, spacy_ents, nuext_ents, layout_fields)
        result["currency"] = self._extract_currency(text, nuext_ents)
        result["bill_to"] = self._extract_bill_to(text, spacy_ents, nuext_ents, layout_fields)
        result["ship_to"] = self._extract_ship_to(text, spacy_ents, nuext_ents)
        result["subtotal"] = self._extract_subtotal(text, spacy_ents, nuext_ents, layout_fields)
        result["tax"] = self._extract_tax(text, spacy_ents, nuext_ents, layout_fields)
        result["total_amount"] = self._extract_total(text, spacy_ents, nuext_ents, layout_fields)
        result["line_items"] = self._extract_line_items(text, word_boxes, layout_fields)
        result["payment_info"] = self._extract_payment_info(text, nuext_ents)

        # Search for payment terms and recipient in both reconstructed and
        # flat text — layout reconstruction may drop these sections
        full_text = layout_fields.get("_flat_text", text)
        search_texts = [text] if full_text == text else [text, full_text]
        result["payment_terms_days"] = ""
        for t in search_texts:
            terms = fp.find_payment_terms(t)
            if terms:
                result["payment_terms_days"] = terms
                break
        result["recipient"] = ""
        for t in search_texts:
            recipient = fp.find_recipient(t)
            if recipient:
                result["recipient"] = recipient
                break

        return result

    # ══════════════════════════════════════════════════════════
    #  VENDOR NAME
    # ══════════════════════════════════════════════════════════

    def _extract_vendor_name(
        self, text: str, spacy_ents: dict, nuext_ents: dict,
        layout_fields: dict | None = None,
    ) -> str:
        candidates: list[Candidate] = []
        layout_fields = layout_fields or {}
        bill_to_block = fp.find_bill_to(text) or ""
        text_lower = text.lower()

        # Layout-derived vendor name (high confidence – spatially positioned)
        layout_vendor = layout_fields.get("vendor_name", "")
        if layout_vendor and _is_clean_ner(layout_vendor):
            candidates.append(Candidate(
                _clean_value(layout_vendor), base_score("layout") + 0.05, "layout"
            ))

        # Detect if NuExtract swapped vendor/bill-to by checking context:
        # If the "vendor name" from NuExtract appears near an "Invoice to" /
        # "Bill to" label, it's actually the customer.
        nuext_vendor = nuext_ents.get("vendor name", [])
        nuext_company = nuext_ents.get("company name", [])
        swapped = False
        if nuext_vendor:
            vendor_val = nuext_vendor[0].lower()
            # Grab the full "Invoice to" / "Bill to" block (label + surrounding lines)
            inv_to_match = re.search(
                r"((?:.*\n){0,2})(?:invoice\s*to|billed?\s*to)\s*:?\s*\n?((?:.+\n?){0,5})",
                text, re.IGNORECASE,
            )
            if inv_to_match:
                inv_to_block = (inv_to_match.group(1) + inv_to_match.group(2)).lower()
                if vendor_val in inv_to_block:
                    swapped = True
            if bill_to_block and vendor_val in bill_to_block.lower():
                swapped = True

        if swapped and nuext_company:
            # The "company name" is actually the vendor
            for v in nuext_company:
                if _is_clean_ner(v):
                    clean = _clean_value(v)
                    score = base_score("nuextract") + 0.05
                    candidates.append(Candidate(clean, score, "nuextract"))
        else:
            for v in nuext_vendor:
                if _is_clean_ner(v):
                    clean = _clean_value(v)
                    score = base_score("nuextract")
                    if bill_to_block and clean.lower() in bill_to_block.lower():
                        score -= 0.25
                    pos = text_lower.find(clean.lower())
                    if 0 <= pos < 200:
                        score += 0.10
                    candidates.append(Candidate(clean, score, "nuextract"))

        # spaCy ORG — same position awareness
        for org in spacy_ents.get("ORG", []):
            if _is_clean_ner(org):
                clean = _clean_value(org)
                score = base_score("spacy")
                if bill_to_block and clean.lower() in bill_to_block.lower():
                    score -= 0.25
                pos = text_lower.find(clean.lower())
                if 0 <= pos < 200:
                    score += 0.10
                candidates.append(Candidate(clean, score, "spacy"))

        # Heuristic: top-lines (strong signal — the vendor name is almost
        # always the first prominent text on the invoice)
        top = self._vendor_from_top_lines(text)
        if top:
            candidates.append(Candidate(
                top, base_score("heuristic") + 0.10, "heuristic"
            ))

        # Heuristic: also try flat text top-lines (layout may reorder)
        flat_text = layout_fields.get("_flat_text", "")
        if flat_text and flat_text != text:
            flat_top = self._vendor_from_top_lines(flat_text)
            if flat_top and flat_top != top:
                candidates.append(Candidate(
                    flat_top, base_score("heuristic"), "heuristic"
                ))

        # Heuristic: vendor name at the bottom of the document (some invoices
        # place the company name in a footer section)
        search_text = flat_text if flat_text else text
        bottom = self._vendor_from_bottom_lines(search_text, bill_to_block)
        if bottom:
            candidates.append(Candidate(
                bottom, base_score("heuristic") + 0.05, "heuristic_bottom"
            ))

        # Apply field-specific adjustments
        candidates = [adjust_vendor_name(c) for c in candidates]

        # Reject candidates that are just document labels (e.g. "INVOICE INV600820")
        # or single-word tech/product brand names from item descriptions
        _product_brands = {"intel", "amd", "nvidia", "logitech", "hp", "dell",
                           "lenovo", "samsung", "apple", "microsoft", "cisco",
                           "epson", "canon", "brother", "xerox", "asus", "acer"}
        candidates = [
            c for c in candidates
            if not re.match(r"^INVOICE\b", c.value, re.IGNORECASE)
            and c.value.lower().strip() not in _product_brands
        ]

        logger.debug("vendor_name candidates: %s", candidates)
        return pick_best(candidates)

    @staticmethod
    def _vendor_from_top_lines(text: str, max_lines: int = 6) -> str:
        skip = {"invoice", "bill", "receipt", "statement", "tax invoice",
                "credit note", "debit note", "purchase order", "quotation",
                "description", "price", "qty", "subtotal", "amount"}
        name_parts: list[str] = []
        for line in text.split("\n")[:max_lines]:
            clean = line.strip()
            if not clean or len(clean) <= 1:
                continue
            lower = clean.lower()
            if lower in skip:
                break
            if re.match(r"^[\d/\-\s.,]+$", clean):
                break
            if re.search(r"[£$€¥₹\u00a3]\s*\d", clean):
                break
            # Skip phone numbers, URLs, emails
            if re.match(r"^(\+[\d\s\-()]+|https?://|www\.|.*@)", clean, re.IGNORECASE):
                continue
            name_parts.append(clean)
        return " ".join(name_parts) if name_parts else ""

    @staticmethod
    def _vendor_from_bottom_lines(text: str, bill_to: str = "") -> str:


        lines = [l.strip() for l in text.split("\n") if l.strip()]
        bill_to_lower = bill_to.lower()

        # Look for company-like names near "THANK YOU" or after payment section
        thank_idx = None
        for i, line in enumerate(lines):
            if "thank you" in line.lower():
                thank_idx = i
                break

        if thank_idx is not None:
            # Check lines AFTER "THANK YOU" first (vendor name often follows)
            search_range = lines[thank_idx + 1: thank_idx + 5]
        else:
            # Fallback: check last 10 lines
            search_range = lines[-10:]

        skip_lower = {"thank you", "thanks", "payment information", "payment details",
                       "notes", "terms", "terms & conditions"}
        for line in search_range:
            lower = line.lower()
            if lower in skip_lower:
                continue
            # Skip if it's the buyer (bill-to) name
            if bill_to_lower and lower in bill_to_lower:
                continue
            # Skip URLs, emails, phone numbers, pure numbers, addresses
            if re.match(r"^(\+[\d\s\-()]+|https?://|www\.|.*@|\d+$)", line, re.IGNORECASE):
                continue
            if re.search(r"[£$€¥₹\u00a3]\s*\d", line):
                continue
            # Skip short text, address-like lines (postcodes, street numbers)
            if len(line) < 8:
                continue
            if re.match(r"^\d+\s", line):  # starts with number (address)
                continue
            if re.match(r"^[A-Z]{1,2}\d", line):  # postcode-like
                continue
            # Must be mostly letters
            alpha = sum(1 for c in line if c.isalpha())
            if alpha >= len(line) * 0.5 and alpha >= 5:
                return line
        return ""

    # ══════════════════════════════════════════════════════════
    #  VENDOR ADDRESS
    # ══════════════════════════════════════════════════════════

    def _extract_vendor_address(
        self, text: str, spacy_ents: dict, nuext_ents: dict,
        layout_fields: dict | None = None,
    ) -> str:
        candidates: list[Candidate] = []
        layout_fields = layout_fields or {}
        bill_to_block = fp.find_bill_to(text) or ""

        # Layout-derived vendor address
        layout_addr = layout_fields.get("vendor_address", "")
        if layout_addr and _looks_like_address(layout_addr):
            candidates.append(Candidate(
                _clean_value(layout_addr), base_score("layout"), "layout"
            ))

        # NuExtract addresses (skip ones that overlap bill-to)
        for addr in nuext_ents.get("address", []):
            if not _looks_like_address(addr):
                continue
            clean = _clean_value(addr)
            if bill_to_block and clean in bill_to_block:
                continue
            candidates.append(Candidate(clean, base_score("nuextract"), "nuextract"))

        # "Payable To" block heuristic
        payable_addr = self._address_from_payable_to(text)
        if payable_addr:
            candidates.append(Candidate(
                payable_addr, base_score("heuristic") + 0.10, "heuristic"
            ))

        candidates = [adjust_address(c) for c in candidates]
        logger.debug("vendor_address candidates: %s", candidates)
        return pick_best(candidates)

    @staticmethod
    def _address_from_payable_to(text: str) -> str:
        m = re.search(
            r"(?:payable\s*to|remit\s*to)\s*[:\s]*\n?((?:.+\n?){1,10})",
            text, re.IGNORECASE,
        )
        if not m:
            return ""
        lines = [l.strip() for l in m.group(1).split("\n") if l.strip()]
        addr_lines: list[str] = []
        for l in lines:
            if re.match(r"^(NOTES|PAYABLE|REMIT|PO\s*No|Invoice\s*No|Date)\s*:?\s*$", l, re.IGNORECASE):
                continue
            if re.match(r"(?:bank|account|sort|iban|swift)", l, re.IGNORECASE):
                continue
            if re.match(r"^\d{2,4}[\-\s]\d{2,4}[\-\s]\d{2,4}$", l):
                continue
            if re.match(r".*@", l) or re.match(r"(?:https?://|www\.)", l, re.IGNORECASE):
                continue
            if re.match(r"^[\w\-]+\.\w{2,3}(\.\w{2,3})?$", l):
                continue
            if re.match(r"^\d{4,}$", l):
                continue
            addr_lines.append(l)
        if len(addr_lines) > 1:
            return ", ".join(addr_lines[1:])
        return addr_lines[0] if addr_lines else ""

    # ══════════════════════════════════════════════════════════
    #  INVOICE NUMBER
    # ══════════════════════════════════════════════════════════

    def _extract_invoice_number(
        self, text: str, spacy_ents: dict, nuext_ents: dict,
        layout_fields: dict | None = None,
    ) -> str:
        candidates: list[Candidate] = []
        layout_fields = layout_fields or {}

        # Layout-derived invoice number
        layout_inv = layout_fields.get("invoice_number", "")
        if layout_inv and _has_digits(layout_inv):
            candidates.append(Candidate(
                _clean_value(layout_inv), base_score("layout"), "layout"
            ))

        # NuExtract
        for v in nuext_ents.get("invoice number", []):
            if _is_clean_ner(v) and _has_digits(v):
                candidates.append(Candidate(
                    _clean_value(v), base_score("nuextract"), "nuextract"
                ))

        # Regex with context (label-anchored)
        inv_num = fp.find_invoice_number(text)
        if inv_num:
            candidates.append(Candidate(
                inv_num, base_score("regex_context"), "regex_context"
            ))

        candidates = [adjust_invoice_number(c) for c in candidates]
        logger.debug("invoice_number candidates: %s", candidates)
        return pick_best(candidates)

    # ══════════════════════════════════════════════════════════
    #  PO NUMBER
    # ══════════════════════════════════════════════════════════

    def _extract_po_number(
        self, text: str, spacy_ents: dict, nuext_ents: dict,
        layout_fields: dict | None = None,
    ) -> str:
        candidates: list[Candidate] = []
        layout_fields = layout_fields or {}

        # Layout-derived PO number
        layout_po = layout_fields.get("po_number", "")
        if layout_po and _has_digits(layout_po):
            candidates.append(Candidate(
                _clean_value(layout_po), base_score("layout"), "layout"
            ))

        # NuExtract
        for v in nuext_ents.get("purchase order number", []):
            if _is_clean_ner(v) and _has_digits(v):
                candidates.append(Candidate(
                    _clean_value(v), base_score("nuextract"), "nuextract"
                ))

        # Regex — search both reconstructed and flat text
        flat_text = layout_fields.get("_flat_text", text)
        for t in ([text, flat_text] if flat_text != text else [text]):
            po = fp.find_po_number(t)
            if po:
                candidates.append(Candidate(
                    po, base_score("regex_context"), "regex_context"
                ))
                break

        candidates = [adjust_invoice_number(c) for c in candidates]  # same rules
        logger.debug("po_number candidates: %s", candidates)
        return pick_best(candidates)

    # ══════════════════════════════════════════════════════════
    #  DATES
    # ══════════════════════════════════════════════════════════

    def _extract_invoice_date(
        self, text: str, spacy_ents: dict, nuext_ents: dict,
        layout_fields: dict | None = None,
    ) -> str:
        candidates: list[Candidate] = []
        layout_fields = layout_fields or {}

        # Layout-derived invoice date
        layout_date = layout_fields.get("invoice_date", "")
        if layout_date and _looks_like_date(layout_date):
            candidates.append(Candidate(
                _clean_value(layout_date), base_score("layout"), "layout"
            ))

        # NuExtract
        for d in nuext_ents.get("date", []):
            if _looks_like_date(d):
                candidates.append(Candidate(
                    _clean_value(d), base_score("nuextract"), "nuextract"
                ))

        # spaCy DATE
        for d in spacy_ents.get("DATE", []):
            if _looks_like_date(d):
                candidates.append(Candidate(
                    _clean_value(d), base_score("spacy"), "spacy"
                ))

        # Regex with label context ("Date Issued:")
        inv_date = fp.find_invoice_date(text)
        if inv_date:
            candidates.append(Candidate(
                inv_date, base_score("regex_context"), "regex_context"
            ))

        # Fallback: any date in text
        all_dates = fp.find_all_dates(text)
        for d in all_dates:
            candidates.append(Candidate(
                d, base_score("regex_fallback"), "regex_fallback"
            ))

        candidates = [adjust_date(c) for c in candidates]
        logger.debug("invoice_date candidates: %s", candidates)
        return pick_best(candidates)

    def _extract_due_date(
        self, text: str, spacy_ents: dict, nuext_ents: dict,
        layout_fields: dict | None = None,
    ) -> str:
        candidates: list[Candidate] = []
        layout_fields = layout_fields or {}

        # Layout-derived due date
        layout_due = layout_fields.get("due_date", "")
        if layout_due and _looks_like_date(layout_due):
            candidates.append(Candidate(
                _clean_value(layout_due), base_score("layout"), "layout"
            ))

        # NuExtract
        for d in nuext_ents.get("due date", []):
            if _looks_like_date(d):
                candidates.append(Candidate(
                    _clean_value(d), base_score("nuextract"), "nuextract"
                ))

        # Regex — search both reconstructed and flat text
        flat_text = layout_fields.get("_flat_text", text)
        for t in ([text, flat_text] if flat_text != text else [text]):
            due = fp.find_due_date(t)
            if due:
                candidates.append(Candidate(
                    due, base_score("regex_context"), "regex_context"
                ))
                break

        candidates = [adjust_date(c) for c in candidates]
        return pick_best(candidates)

    # ══════════════════════════════════════════════════════════
    #  CURRENCY
    # ══════════════════════════════════════════════════════════

    def _extract_currency(self, text: str, nuext_ents: dict) -> str:
        candidates: list[Candidate] = []

        # NuExtract
        for c in nuext_ents.get("currency", []):
            code = c.strip().upper()
            if code in ("GBP", "USD", "EUR", "JPY", "INR", "CAD", "AUD"):
                candidates.append(Candidate(code, base_score("nuextract"), "nuextract"))

        # Regex / symbol detection
        detected = fp.detect_currency(text)
        if detected:
            candidates.append(Candidate(
                detected, base_score("regex_context"), "regex_context"
            ))

        return pick_best(candidates)

    # ══════════════════════════════════════════════════════════
    #  BILL-TO
    # ══════════════════════════════════════════════════════════

    def _extract_bill_to(
        self, text: str, spacy_ents: dict, nuext_ents: dict,
        layout_fields: dict | None = None,
    ) -> str:
        candidates: list[Candidate] = []
        layout_fields = layout_fields or {}

        # Layout-derived bill-to (spatially from right column)
        layout_bt = layout_fields.get("bill_to", "")
        if layout_bt and _looks_like_address(layout_bt):
            candidates.append(Candidate(
                _clean_value(layout_bt), base_score("layout") + 0.05, "layout"
            ))

        # NuExtract bill-to address (explicit label)
        for addr in nuext_ents.get("bill_to_address", []):
            if _looks_like_address(addr):
                candidates.append(Candidate(
                    _clean_value(addr), base_score("nuextract") + 0.05, "nuextract"
                ))

        # NuExtract bill-to company name + address combined
        for name in nuext_ents.get("company name", []):
            if _is_clean_ner(name):
                for addr in nuext_ents.get("bill_to_address", []):
                    if _looks_like_address(addr):
                        combined = f"{_clean_value(name)}, {_clean_value(addr)}"
                        candidates.append(Candidate(
                            combined, base_score("nuextract"), "nuextract"
                        ))

        # Regex (labelled "Billed to:" block)
        bill_to = fp.find_bill_to(text)
        if bill_to:
            # Strong label context → higher score
            candidates.append(Candidate(
                bill_to, base_score("regex_context") + 0.10, "regex_context"
            ))

        candidates = [adjust_address(c) for c in candidates]
        logger.debug("bill_to candidates: %s", candidates)
        return pick_best(candidates)

    # ══════════════════════════════════════════════════════════
    #  SHIP-TO
    # ══════════════════════════════════════════════════════════

    def _extract_ship_to(
        self, text: str, spacy_ents: dict, nuext_ents: dict
    ) -> str:
        candidates: list[Candidate] = []

        ship = fp.find_ship_to(text)
        if ship:
            candidates.append(Candidate(
                ship, base_score("regex_context"), "regex_context"
            ))

        candidates = [adjust_address(c) for c in candidates]
        return pick_best(candidates)

    # ══════════════════════════════════════════════════════════
    #  MONETARY FIELDS (subtotal, tax, total)
    # ══════════════════════════════════════════════════════════

    def _extract_subtotal(
        self, text: str, spacy_ents: dict, nuext_ents: dict,
        layout_fields: dict | None = None,
    ) -> str:
        candidates: list[Candidate] = []
        layout_fields = layout_fields or {}

        # Layout-derived subtotal
        layout_sub = layout_fields.get("subtotal", "")
        if layout_sub and _looks_like_money(layout_sub):
            candidates.append(Candidate(
                _clean_value(layout_sub), base_score("layout"), "layout"
            ))

        # NuExtract
        for v in nuext_ents.get("subtotal", []):
            if _looks_like_money(v):
                candidates.append(Candidate(
                    _clean_value(v), base_score("nuextract"), "nuextract"
                ))

        # Regex
        sub = fp.find_subtotal(text)
        if sub:
            candidates.append(Candidate(
                sub, base_score("regex_context"), "regex_context"
            ))

        candidates = [adjust_money(c) for c in candidates]
        return pick_best_money(candidates)

    def _extract_tax(
        self, text: str, spacy_ents: dict, nuext_ents: dict,
        layout_fields: dict | None = None,
    ) -> str:
        candidates: list[Candidate] = []
        layout_fields = layout_fields or {}

        # Layout-derived tax
        layout_tax = layout_fields.get("tax", "")
        if layout_tax and _looks_like_money(layout_tax):
            candidates.append(Candidate(
                _clean_value(layout_tax), base_score("layout"), "layout"
            ))

        # NuExtract
        for v in nuext_ents.get("tax amount", []):
            if _looks_like_money(v):
                candidates.append(Candidate(
                    _clean_value(v), base_score("nuextract"), "nuextract"
                ))

        # Regex
        tax = fp.find_tax(text)
        if tax:
            candidates.append(Candidate(
                tax, base_score("regex_context"), "regex_context"
            ))

        candidates = [adjust_money(c) for c in candidates]
        return pick_best_money(candidates)

    def _extract_total(
        self, text: str, spacy_ents: dict, nuext_ents: dict,
        layout_fields: dict | None = None,
    ) -> str:


        candidates: list[Candidate] = []
        layout_fields = layout_fields or {}

        # Layout-derived total
        layout_total = layout_fields.get("total", "")
        if layout_total and _looks_like_money(layout_total):
            candidates.append(Candidate(
                _clean_value(layout_total), base_score("layout") + 0.10, "layout"
            ))

        # NuExtract
        for v in nuext_ents.get("total amount", []):
            if _looks_like_money(v):
                candidates.append(Candidate(
                    _clean_value(v), base_score("nuextract"), "nuextract"
                ))

        # spaCy MONEY (all values — the scoring layer will rank them)
        for v in spacy_ents.get("MONEY", []):
            v = v.strip()
            if _is_clean_ner(v) and _has_digits(v):
                candidates.append(Candidate(
                    v, base_score("spacy") - 0.10, "spacy"
                    # Lower base: spaCy MONEY can't distinguish total from line items
                ))

        # Regex with label context (anchored to "TOTAL" label)
        regex_total = fp.find_total(text)
        if regex_total:
            candidates.append(Candidate(
                regex_total,
                base_score("regex_context") + 0.15,  # strong boost: label-anchored
                "regex_context",
            ))

        candidates = [adjust_money(c) for c in candidates]
        logger.debug("total_amount candidates (top 5): %s",
                     sorted(candidates, key=lambda c: c.confidence, reverse=True)[:5])
        return pick_best_money(candidates)

    # ══════════════════════════════════════════════════════════
    #  LINE ITEMS
    # ══════════════════════════════════════════════════════════

    def _extract_line_items(
        self, text: str, word_boxes: list[dict],
        layout_fields: dict | None = None,
    ) -> list[dict[str, str]]:


        layout_fields = layout_fields or {}
        scored_sets: list[tuple[float, str, list[dict[str, str]]]] = []

        # Source 1: layout-derived table rows (block-level spatial extraction)
        layout_headers = layout_fields.get("_table_headers", [])
        layout_rows = layout_fields.get("_table_rows", [])
        if layout_headers and layout_rows:
            layout_items = self._layout_rows_to_items(layout_headers, layout_rows)
            if layout_items:
                score = self._score_line_item_set(layout_items, base_score("layout"))
                scored_sets.append((score, "layout", layout_items))
                logger.debug("line_items layout: %d items, score=%.2f, items=%s",
                             len(layout_items), score, layout_items)

        # Source 2: text-based parsing (regex + newline-separated)
        text_items = fp.find_line_items_from_text(text)
        if text_items:
            score = self._score_line_item_set(text_items, base_score("text_table"))
            scored_sets.append((score, "text", text_items))
            logger.debug("line_items text: %d items, score=%.2f", len(text_items), score)

        # Source 2b: text-based parsing on flat text (layout reconstruction may
        # lose table structure that the flat PDF text preserves)
        flat_text = layout_fields.get("_flat_text", "")
        if flat_text and flat_text != text:
            flat_items = fp.find_line_items_from_text(flat_text)
            if flat_items:
                score = self._score_line_item_set(flat_items, base_score("text_table"))
                scored_sets.append((score, "flat_text", flat_items))
                logger.debug("line_items flat_text: %d items, score=%.2f, items=%s",
                             len(flat_items), score, flat_items)

        # Source 3: OCR bounding-box table
        if word_boxes:
            ocr_items = extract_table_from_boxes(word_boxes)
            if ocr_items:
                score = self._score_line_item_set(ocr_items, base_score("ocr_table"))
                scored_sets.append((score, "ocr", ocr_items))
                logger.debug("line_items ocr: %d items, score=%.2f, items=%s",
                             len(ocr_items), score, ocr_items)

        if not scored_sets:
            logger.warning("No line items could be extracted.")
            return []

        # Pick the set with highest aggregate score
        scored_sets.sort(key=lambda x: x[0], reverse=True)
        best_score, best_source, best_items = scored_sets[0]
        logger.debug("line_items: picked %s set with score=%.2f (%d items)",
                      best_source, best_score, len(best_items))
        return self._clean_line_items(best_items)

    @staticmethod
    def _score_line_item_set(items: list[dict[str, str]], base: float) -> float:


        if not items:
            return 0.0

        score = base
        completeness_total = 0.0

        for item in items:
            fields_filled = sum(
                1 for k in ("item", "quantity", "unit_price", "amount")
                if item.get(k, "").strip()
            )
            completeness_total += fields_filled / 4.0

            # Quantity parseable as int → boost
            qty = item.get("quantity", "").strip()
            try:
                int(float(qty.replace(",", "")))
                score += 0.02
            except (ValueError, TypeError):
                score -= 0.03

            # Amount has currency symbol → boost
            amt = item.get("amount", "").strip()
            if re.search(r"[£$€¥₹\u00a3]", amt):
                score += 0.02

        # Average completeness across items
        avg_completeness = completeness_total / len(items)
        score += avg_completeness * 0.15

        # More items generally means better extraction
        if len(items) >= 2:
            score += 0.05
        if len(items) >= 4:
            score += 0.03

        return min(score, 1.0)

    @staticmethod
    def _clean_line_items(items: list[dict[str, str]]) -> list[dict[str, str]]:
        # Summary/tax labels that should never appear as line items
        _skip_exact = {"total", "sub-total", "subtotal", "tax", "vat", "gst",
                       "discount", "grand total", "net", "balance", "amount due"}
        _skip_starts = ("total amount", "vat ", "vat(", "sales tax",
                        "grand total", "tax ", "tax(", "tax:")

        # First pass: filter out summary/tax rows
        filtered: list[dict[str, str]] = []
        for item in items:
            desc = item.get("item", "").strip()
            desc_lower = desc.lower().rstrip(":")
            if desc_lower in _skip_exact:
                continue
            if any(desc_lower.startswith(p) for p in _skip_starts):
                continue
            filtered.append(item)

        # Second pass: merge rows that have no numeric data (quantity, unit_price,
        # amount all empty) with the next row that does — the empty row is a
        # title/header and the following row is its description + amounts.
        merged: list[dict[str, str]] = []
        i = 0
        while i < len(filtered):
            item = filtered[i]
            has_data = any(
                item.get(f, "").strip()
                for f in ("quantity", "unit_price", "amount")
            )
            if not has_data and i + 1 < len(filtered):
                next_item = filtered[i + 1]
                # Merge: use current item's description as the name,
                # append next item's description, take next item's numbers
                combined_desc = item.get("item", "").strip()
                next_desc = next_item.get("item", "").strip()
                if next_desc:
                    combined_desc = f"{combined_desc} - {next_desc}"
                merged.append({
                    "item": combined_desc,
                    "quantity": next_item.get("quantity", ""),
                    "unit_price": next_item.get("unit_price", ""),
                    "amount": next_item.get("amount", ""),
                })
                i += 2  # skip both rows
            else:
                merged.append(item)
                i += 1

        # Third pass: clean quantity values
        cleaned: list[dict[str, str]] = []
        for item in merged:
            desc = item.get("item", "").strip()
            qty = item.get("quantity", "").strip()
            qty = re.sub(r"[£$€¥₹\u00a3]", "", qty).strip()
            try:
                qty_int = int(float(qty.replace(",", "")))
                if qty_int > 10000:
                    logger.debug("Suspicious quantity %s for '%s'", qty, desc)
            except (ValueError, TypeError):
                qty_int = None
            cleaned.append({
                "item": desc,
                "quantity": str(qty_int) if qty_int is not None else qty,
                "unit_price": item.get("unit_price", "").strip(),
                "amount": item.get("amount", "").strip(),
            })
        return cleaned

    @staticmethod
    def _layout_rows_to_items(
        headers: list[str], rows: list[list[str]],
    ) -> list[dict[str, str]]:


        # Map header names to our standard field names
        header_map: dict[str, str] = {}
        desc_keys = {"description", "item", "particular", "particulars",
                      "product", "service", "details"}
        qty_keys = {"qty", "quantity", "units", "count"}
        price_keys = {"price", "rate", "unit price", "cost"}
        amount_keys = {"amount", "subtotal", "sub-total", "total",
                       "line total", "extended"}

        for i, h in enumerate(headers):
            h_lower = h.strip().lower()
            # Exact match first
            if h_lower in desc_keys:
                header_map[i] = "item"
            elif h_lower in qty_keys:
                header_map[i] = "quantity"
            elif h_lower in price_keys:
                header_map[i] = "unit_price"
            elif h_lower in amount_keys:
                header_map[i] = "amount"
            else:
                # Substring match for compound headers (e.g. "Item Description")
                if any(kw in h_lower for kw in desc_keys):
                    header_map[i] = "item"
                elif any(kw in h_lower for kw in qty_keys):
                    header_map[i] = "quantity"
                elif any(kw in h_lower for kw in price_keys):
                    header_map[i] = "unit_price"
                elif any(kw in h_lower for kw in amount_keys):
                    header_map[i] = "amount"

        if "item" not in header_map.values():
            # Can't identify description column – fall back
            if len(headers) >= 3:
                header_map = {0: "item", 1: "quantity", 2: "unit_price"}
                if len(headers) >= 4:
                    header_map[3] = "amount"
            elif len(headers) == 2:
                # 2-column table: description + amount
                header_map = {0: "item", 1: "amount"}

        items: list[dict[str, str]] = []
        for row in rows:
            item: dict[str, str] = {
                "item": "", "quantity": "", "unit_price": "", "amount": "",
            }
            for col_idx, field_name in header_map.items():
                if col_idx < len(row):
                    item[field_name] = row[col_idx].strip()
            if item["item"]:
                items.append(item)

        return items

    # ══════════════════════════════════════════════════════════
    #  PAYMENT INFO
    # ══════════════════════════════════════════════════════════

    @staticmethod
    def _extract_payment_info(text: str, nuext_ents: dict) -> dict[str, str]:
        info: dict[str, str] = {}

        # Bank name: NuExtract → regex fallback
        for bn in nuext_ents.get("bank name", []):
            if _is_clean_ner(bn):
                info["bank"] = _clean_value(bn)
                break
        if "bank" not in info:
            bank = re.search(r"(?:bank\s*name)\s*[:\s]*(.+)", text, re.IGNORECASE)
            if bank:
                info["bank"] = bank.group(1).strip().split("\n")[0].strip()

        # Account number: NuExtract → regex
        acct_candidates: list[Candidate] = []
        for ba in nuext_ents.get("bank account", []):
            if _has_digits(ba) and _is_clean_ner(ba):
                acct_candidates.append(Candidate(
                    _clean_value(ba), base_score("nuextract"), "nuextract"
                ))
        acct_match = re.search(
            r"(?:account\s*(?:no|number|#)?)\s*[:\s]*([\d][\d\s\-]{4,25})",
            text, re.IGNORECASE,
        )
        if acct_match:
            acct_candidates.append(Candidate(
                acct_match.group(1).strip(),
                base_score("regex_context"),
                "regex_context",
            ))
        acct = pick_best(acct_candidates)
        if acct:
            info["account_number"] = acct

        # Sort code: NuExtract → regex fallback
        for sc in nuext_ents.get("sort code", []):
            if _has_digits(sc) and _is_clean_ner(sc):
                info["sort_code"] = _clean_value(sc)
                break
        if "sort_code" not in info:
            sort_code = re.search(
                r"(?:sort\s*code)\s*[:\s]*([\d\-\s]+)", text, re.IGNORECASE
            )
            if sort_code:
                info["sort_code"] = sort_code.group(1).strip()

        # Phone / email from NuExtract
        for phone in nuext_ents.get("phone number", []):
            if _has_digits(phone) and _is_clean_ner(phone):
                info["phone"] = _clean_value(phone)
                break
        for email in nuext_ents.get("email address", []):
            if "@" in email and _is_clean_ner(email):
                info["email"] = _clean_value(email)
                break

        return info
