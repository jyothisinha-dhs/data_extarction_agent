
from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any


class BaseExtractor(ABC):



    @abstractmethod
    def extract(self, context: dict[str, Any]) -> dict[str, Any]:
        ...
