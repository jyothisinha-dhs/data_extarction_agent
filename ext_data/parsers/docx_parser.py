
from docx import Document
from io import BytesIO


class DOCXParser:



    @staticmethod
    def extract_text(file_path: str) -> str:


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


        doc = Document(file_path)
        tables: list[list[list[str]]] = []
        for table in doc.tables:
            rows: list[list[str]] = []
            for row in table.rows:
                rows.append([cell.text.strip() for cell in row.cells])
            tables.append(rows)
        return tables
