"""
Digital PDF text extraction using PyMuPDF (fitz).
"""

import re
import fitz  # PyMuPDF


def _collapse_spaced_text(text: str) -> str:
    """
    Collapse spaced-out characters like  'I N V O I C E  N O :'  →  'INVOICE NO:'.

    Some PDFs use letter-spacing for headers, which PyMuPDF extracts as
    individual characters separated by spaces.  This detects sequences of
    single characters separated by single spaces and joins them.
    """
    def _collapse_match(m: re.Match) -> str:
        # Remove the single spaces between single characters
        collapsed = m.group(0).replace(" ", "")
        return collapsed

    # Pattern: 2+ single characters each separated by a single space
    # e.g. "I N V O I C E", "P O" but not "Black Ink"
    text = re.sub(
        r"(?<!\S)([A-Za-z0-9:,] ){1,}[A-Za-z0-9:,](?!\S)",
        _collapse_match,
        text,
    )
    return text


def _clean_text(text: str) -> str:
    """
    Normalise text extracted by PyMuPDF.

    U+00A3 (£) is already correct but may display as '?' in some terminals.
    We keep it as-is since it's the correct Unicode codepoint.
    U+FFFD (replacement character) is mapped to £ as a common heuristic
    for UK invoice PDFs.
    """
    text = text.replace("\ufffd", "\u00a3")  # replacement char → £
    text = _collapse_spaced_text(text)
    return text


class PDFParser:
    """Extract text from digitally-created (non-scanned) PDFs."""

    @staticmethod
    def extract_text(file_path: str) -> str:
        """
        Return the concatenated text of every page.

        Parameters
        ----------
        file_path : str
            Path to the PDF file.

        Returns
        -------
        str
            Extracted text (may be empty for scanned PDFs).
        """
        text_parts: list[str] = []
        with fitz.open(file_path) as doc:
            for page in doc:
                page_text = page.get_text("text")
                if page_text:
                    text_parts.append(page_text.strip())
        return _clean_text("\n".join(text_parts))

    @staticmethod
    def extract_text_by_page(file_path: str) -> list[str]:
        """Return a list of text strings, one per page."""
        pages: list[str] = []
        with fitz.open(file_path) as doc:
            for page in doc:
                pages.append(page.get_text("text").strip())
        return pages

    @staticmethod
    def is_scanned(file_path: str, min_chars: int = 50) -> bool:
        """
        Heuristic: if every page yields fewer than *min_chars* characters
        the PDF is likely scanned / image-based.
        """
        with fitz.open(file_path) as doc:
            for page in doc:
                if len(page.get_text("text").strip()) >= min_chars:
                    return False
        return True
