from __future__ import annotations

from backend.brain.industries.base import BaseIndustryModule


class GeneralIndustryModule(BaseIndustryModule):
    code = "general"
    display_name = "General Business"

    def tool_names(self) -> list[str]:
        return []
