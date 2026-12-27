from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any


class BaseIndustryModule(ABC):
    code = "general"
    display_name = "General Business"

    @abstractmethod
    def tool_names(self) -> list[str]:
        raise NotImplementedError

    def prompt_context(
        self,
        tenant: dict[str, Any],
    ) -> str:
        return (
            f"Industry: {self.display_name}. "
            "Use only tools registered for this industry."
        )
