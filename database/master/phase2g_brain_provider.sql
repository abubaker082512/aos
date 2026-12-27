CREATE TABLE IF NOT EXISTS tenant_ai_providers (
    tenant_id UUID PRIMARY KEY REFERENCES platform_tenants(id) ON DELETE CASCADE,

    provider VARCHAR(40) NOT NULL DEFAULT 'ollama',
    model VARCHAR(180) NOT NULL DEFAULT 'qwen3:4b',
    endpoint TEXT,
    api_key_cipher TEXT,

    temperature NUMERIC(4,3) NOT NULL DEFAULT 0.35,
    enabled BOOLEAN NOT NULL DEFAULT TRUE,

    provider_locked_by_platform BOOLEAN NOT NULL DEFAULT FALSE,
    config_version INTEGER NOT NULL DEFAULT 1,

    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS ix_tenant_ai_provider_provider
ON tenant_ai_providers(provider);

CREATE TABLE IF NOT EXISTS tenant_brain_policies (
    tenant_id UUID PRIMARY KEY REFERENCES platform_tenants(id) ON DELETE CASCADE,

    system_prompt_version VARCHAR(40) NOT NULL DEFAULT 'v1',
    human_conversation_enabled BOOLEAN NOT NULL DEFAULT TRUE,
    memory_enabled BOOLEAN NOT NULL DEFAULT TRUE,
    tool_calling_enabled BOOLEAN NOT NULL DEFAULT TRUE,

    max_history_messages INTEGER NOT NULL DEFAULT 24,
    max_tool_results INTEGER NOT NULL DEFAULT 5,

    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    CHECK (max_history_messages BETWEEN 1 AND 100),
    CHECK (max_tool_results BETWEEN 1 AND 20)
);
