"""
Output formatter – writes structured extraction results to JSON.
"""

from __future__ import annotations

import json
import os
import logging
from typing import Any

logger = logging.getLogger(__name__)


class JSONWriter:
    """Serialize extraction results to a JSON file or string."""

    @staticmethod
    def to_string(data: dict[str, Any], indent: int = 2) -> str:
        return json.dumps(data, indent=indent, ensure_ascii=False)

    @staticmethod
    def to_file(data: dict[str, Any], output_path: str, indent: int = 2) -> str:
        """
        Write data to a JSON file.

        Returns the absolute path of the written file.
        """
        os.makedirs(os.path.dirname(output_path) or ".", exist_ok=True)

        with open(output_path, "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=indent, ensure_ascii=False)

        abs_path = os.path.abspath(output_path)
        logger.info("JSON output written to %s", abs_path)
        return abs_path
