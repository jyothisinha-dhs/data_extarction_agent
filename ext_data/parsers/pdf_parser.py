
import re
import fitz  # PyMuPDF


def _collapse_spaced_text(text: str) -> str:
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
    text = text.replace("\ufffd", "\u00a3")  # replacement char → £
    text = _collapse_spaced_text(text)
    return text


class PDFParser:



    @staticmethod
    def extract_text(file_path: str) -> str:


        text_parts: list[str] = []
        with fitz.open(file_path) as doc:
            for page in doc:
                page_text = page.get_text("text")
                if page_text:
                    text_parts.append(page_text.strip())
        return _clean_text("\n".join(text_parts))

    @staticmethod
    def extract_text_by_page(file_path: str) -> list[str]:


        pages: list[str] = []
        with fitz.open(file_path) as doc:
            for page in doc:
                pages.append(page.get_text("text").strip())
        return pages

    @staticmethod
    def is_scanned(file_path: str, min_chars: int = 50) -> bool:


        with fitz.open(file_path) as doc:
            for page in doc:
                if len(page.get_text("text").strip()) >= min_chars:
                    return False
        return True
