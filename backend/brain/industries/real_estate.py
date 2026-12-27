from __future__ import annotations

from backend.brain.industries.base import BaseIndustryModule


class RealEstateIndustryModule(BaseIndustryModule):
    code = "real_estate"
    display_name = "Real Estate"

    def tool_names(self) -> list[str]:
        return [
            "inventory.search",
        ]

    def prompt_context(self, tenant) -> str:
        return """
Industry: Real Estate.

Persistent customer requirements may include:
- buy / rent intent;
- location / area / community / building;
- property type;
- bedrooms / bathrooms;
- budget;
- furnishing;
- viewing preferences.

Never invent listing data.
Property results must come from deterministic tenant tools.
""".strip()
