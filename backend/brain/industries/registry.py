from __future__ import annotations

from backend.brain.industries.general import GeneralIndustryModule
from backend.brain.industries.medical import MedicalIndustryModule
from backend.brain.industries.real_estate import RealEstateIndustryModule


_INDUSTRIES = {
    "general": GeneralIndustryModule(),
    "real_estate": RealEstateIndustryModule(),
    "medical": MedicalIndustryModule(),
}


def get_industry_module(
    industry_code: str,
):
    return _INDUSTRIES.get(
        str(industry_code or "").strip().lower(),
        _INDUSTRIES["general"],
    )


def registered_industries() -> list[str]:
    return sorted(_INDUSTRIES.keys())
