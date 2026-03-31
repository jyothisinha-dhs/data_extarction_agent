"""
DOCX text and table extraction using python-docx.
"""

from docx import Document
from io import BytesIO


class DOCXParser:
    """Extract text and tables from .docx files."""

    @staticmethod
    def extract_text(file_path: str) -> str:
        """
        Extract all paragraph text and table content from a DOCX file.

        Tables are rendered as pipe-delimited rows.
        """
        doc = Document(file_path)
        parts: list[str] = []

        for para in doc.paragraphs:
            text = para.text.strip()
            if text:
                parts.append(text)

        for table in doc.tables:
            for row in table.rows:
                cells = [cell.text.strip() for cell in row.cells]
                parts.append(" | ".join(cells))

        return "\n".join(parts)

    @staticmethod
    def extract_from_bytes(data: bytes) -> str:
        """Extract text from raw DOCX bytes."""
        doc = Document(BytesIO(data))
        parts: list[str] = []

        for para in doc.paragraphs:
            text = para.text.strip()
            if text:
                parts.append(text)

        for table in doc.tables:
            for row in table.rows:
                cells = [cell.text.strip() for cell in row.cells]
                parts.append(" | ".join(cells))

        return "\n".join(parts)

    @staticmethod
    def extract_tables(file_path: str) -> list[list[list[str]]]:
        """
        Return tables as a list of tables, each table being a list of rows,
        each row a list of cell strings.
        """
        doc = Document(file_path)
        tables: list[list[list[str]]] = []
        for table in doc.tables:
            rows: list[list[str]] = []
            for row in table.rows:
                rows.append([cell.text.strip() for cell in row.cells])
            tables.append(rows)
        return tables
