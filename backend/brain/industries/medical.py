from __future__ import annotations

from backend.brain.industries.base import BaseIndustryModule


class MedicalIndustryModule(BaseIndustryModule):
    code = "medical"
    display_name = "Medical / Clinic"

    def tool_names(self) -> list[str]:
        # Medical business tools will be added in a later phase.
        return []

    def prompt_context(self, tenant) -> str:
        return """
Industry: Medical / Clinic.

The shared Brain may handle ordinary conversation naturally.
Do not perform medical business actions until registered,
deterministic medical tools are available.
""".strip()
