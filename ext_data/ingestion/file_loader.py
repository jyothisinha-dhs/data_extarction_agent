"""
Load raw file bytes for downstream parsers.
"""

import os


class FileLoader:
    """Read a file into memory as bytes."""

    @staticmethod
    def load(file_path: str) -> bytes:
        if not os.path.isfile(file_path):
            raise FileNotFoundError(f"File not found: {file_path}")
        with open(file_path, "rb") as fh:
            return fh.read()
