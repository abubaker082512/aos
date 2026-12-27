from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from backend.brain.industries.registry import get_industry_module
from backend.brain.provider_config import to_provider_settings
from backend.brain.providers.base import BaseAIProvider, ProviderSettings
from backend.brain.providers.router import create_provider


@dataclass
class TenantBrainContext:
    tenant: dict[str, Any]
    user: dict[str, Any]
    industry_code: str
    provider_settings: ProviderSettings
    provider: BaseAIProvider
    industry_module: Any

    @property
    def tenant_id(self):
        return self.tenant["id"]

    @property
    def business_name(self) -> str:
        return str(self.tenant.get("business_name") or "")


def build_tenant_brain_context(
    tenant: dict[str, Any],
    user: dict[str, Any],
) -> TenantBrainContext:
    """
    Build the complete isolated Brain context for one request.

    Tenant selection must happen before this function is called.
    The Brain never guesses the tenant from the user's message.
    """

    industry_code = str(
        tenant.get("industry_code")
        or "general"
    ).strip().lower()

    provider_settings = to_provider_settings(tenant)
    provider = create_provider(provider_settings)
    industry_module = get_industry_module(industry_code)

    return TenantBrainContext(
        tenant=tenant,
        user=user,
        industry_code=industry_code,
        provider_settings=provider_settings,
        provider=provider,
        industry_module=industry_module,
    )
