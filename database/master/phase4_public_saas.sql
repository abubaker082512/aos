-- Phase 4: Public SaaS Website, Universal Multi-Company User Directory, Team Invites & Enquiries

ALTER TABLE platform_tenants
    ADD COLUMN IF NOT EXISTS logo_url TEXT,
    ADD COLUMN IF NOT EXISTS signup_source VARCHAR(40) NOT NULL DEFAULT 'ADMIN';

CREATE TABLE IF NOT EXISTS platform_user_directory (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    email_lower VARCHAR(255) NOT NULL,
    tenant_id UUID NOT NULL REFERENCES platform_tenants(id) ON DELETE CASCADE,
    tenant_user_id UUID NOT NULL,
    full_name VARCHAR(160),
    role_code VARCHAR(60) NOT NULL DEFAULT 'AGENT',
    status VARCHAR(20) NOT NULL DEFAULT 'ACTIVE',
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (email_lower, tenant_id)
);

CREATE INDEX IF NOT EXISTS idx_user_dir_email ON platform_user_directory(email_lower);
CREATE INDEX IF NOT EXISTS idx_user_dir_tenant ON platform_user_directory(tenant_id);

CREATE TABLE IF NOT EXISTS platform_auth_tokens (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    token_hash VARCHAR(128) NOT NULL UNIQUE,
    token_type VARCHAR(30) NOT NULL, -- 'TEAM_INVITE' | 'PASSWORD_RESET'
    tenant_id UUID NOT NULL REFERENCES platform_tenants(id) ON DELETE CASCADE,
    email_lower VARCHAR(255) NOT NULL,
    full_name VARCHAR(160),
    role_code VARCHAR(60),
    invited_by_user_id UUID,
    expires_at TIMESTAMPTZ NOT NULL,
    consumed_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_auth_tokens_lookup ON platform_auth_tokens(token_hash, token_type);
CREATE INDEX IF NOT EXISTS idx_auth_tokens_tenant ON platform_auth_tokens(tenant_id, created_at DESC);

CREATE TABLE IF NOT EXISTS platform_public_enquiries (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    enquiry_type VARCHAR(40) NOT NULL DEFAULT 'demo', -- 'access' | 'demo' | 'business' | 'investor'
    full_name VARCHAR(160) NOT NULL,
    email VARCHAR(255) NOT NULL,
    company_name VARCHAR(200),
    industry VARCHAR(100),
    phone VARCHAR(60),
    interest VARCHAR(160),
    message TEXT,
    ip_address VARCHAR(80),
    status VARCHAR(30) NOT NULL DEFAULT 'NEW',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_public_enquiries_created ON platform_public_enquiries(created_at DESC);
