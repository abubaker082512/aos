-- Phase 3: Multi-tenant Bring Your Own Phone Number (BYON) & Channel Registry
CREATE TABLE IF NOT EXISTS tenant_phone_channels (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL REFERENCES platform_tenants(id) ON DELETE CASCADE,
    channel_type VARCHAR(30) NOT NULL CHECK (channel_type IN ('VOICE', 'WHATSAPP', 'WIDGET')),
    provider VARCHAR(60) NOT NULL DEFAULT 'BYOC_SIP',
    phone_number VARCHAR(40),
    display_name VARCHAR(160),
    config_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    credentials_cipher TEXT,
    status VARCHAR(30) NOT NULL DEFAULT 'NOT_CONFIGURED'
        CHECK (status IN ('NOT_CONFIGURED', 'CONFIGURED', 'CONNECTED', 'ERROR')),
    last_tested_at TIMESTAMPTZ,
    last_test_message TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (tenant_id, channel_type)
);

CREATE INDEX IF NOT EXISTS ix_tenant_phone_channels_phone
    ON tenant_phone_channels(phone_number)
    WHERE phone_number IS NOT NULL;
