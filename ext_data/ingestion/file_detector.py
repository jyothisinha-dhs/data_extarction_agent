
import os
from ext_data.config import SUPPORTED_EXTENSIONS, MAX_FILE_SIZE_MB


class FileDetector:



    @staticmethod
    def detect(file_path: str) -> str:


        if not os.path.isfile(file_path):
            raise FileNotFoundError(f"File not found: {file_path}")

        size_mb = os.path.getsize(file_path) / (1024 * 1024)
        if size_mb > MAX_FILE_SIZE_MB:
            raise ValueError(
                f"File too large ({size_mb:.1f} MB). Max allowed: {MAX_FILE_SIZE_MB} MB"
            )

        ext = os.path.splitext(file_path)[1].lower()
        if ext not in SUPPORTED_EXTENSIONS:
            raise ValueError(
                f"Unsupported file type '{ext}'. Supported: {SUPPORTED_EXTENSIONS}"
            )

        return ext.lstrip(".")
