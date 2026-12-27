CREATE EXTENSION IF NOT EXISTS pgcrypto;

CREATE TABLE IF NOT EXISTS platform_admins (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    full_name VARCHAR(160) NOT NULL,
    email VARCHAR(255) NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    role VARCHAR(40) NOT NULL DEFAULT 'SUPER_ADMIN',
    status VARCHAR(20) NOT NULL DEFAULT 'ACTIVE',
    last_login_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS industry_catalog (
    code VARCHAR(60) PRIMARY KEY,
    display_name VARCHAR(120) NOT NULL,
    description TEXT,
    enabled BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

INSERT INTO industry_catalog(code, display_name, description) VALUES
('real_estate', 'Real Estate', 'Property sales, rentals and brokerage'),
('medical', 'Medical / Clinic', 'Clinics, doctors and appointments'),
('general', 'General Business', 'Generic tenant workspace')
ON CONFLICT (code) DO NOTHING;

CREATE TABLE IF NOT EXISTS subscription_plans (
    code VARCHAR(50) PRIMARY KEY,
    name VARCHAR(100) NOT NULL,
    monthly_price NUMERIC(12,2) NOT NULL DEFAULT 0,
    tenant_user_limit INTEGER,
    status VARCHAR(20) NOT NULL DEFAULT 'ACTIVE',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

INSERT INTO subscription_plans(code, name, monthly_price, tenant_user_limit) VALUES
('trial', 'Trial', 0, 5),
('starter', 'Starter', 99, 10),
('growth', 'Growth', 249, 50),
('enterprise', 'Enterprise', 0, NULL)
ON CONFLICT (code) DO NOTHING;

CREATE TABLE IF NOT EXISTS platform_tenants (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    slug VARCHAR(100) NOT NULL UNIQUE,
    business_name VARCHAR(200) NOT NULL,
    industry_code VARCHAR(60) NOT NULL REFERENCES industry_catalog(code),
    owner_name VARCHAR(160) NOT NULL,
    owner_email VARCHAR(255) NOT NULL,
    owner_phone VARCHAR(60),
    company_email VARCHAR(255),
    company_phone VARCHAR(60),
    country VARCHAR(100),
    city VARCHAR(100),
    timezone VARCHAR(100) NOT NULL DEFAULT 'Asia/Dubai',
    plan_code VARCHAR(50) NOT NULL DEFAULT 'trial' REFERENCES subscription_plans(code),
    status VARCHAR(30) NOT NULL DEFAULT 'PENDING',
    subscription_status VARCHAR(30) NOT NULL DEFAULT 'TRIAL',
    database_status VARCHAR(30) NOT NULL DEFAULT 'NOT_PROVISIONED',
    notes TEXT,
    created_by UUID REFERENCES platform_admins(id),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    activated_at TIMESTAMPTZ
);

CREATE INDEX IF NOT EXISTS idx_platform_tenants_status ON platform_tenants(status);
CREATE INDEX IF NOT EXISTS idx_platform_tenants_industry ON platform_tenants(industry_code);
CREATE INDEX IF NOT EXISTS idx_platform_tenants_created ON platform_tenants(created_at DESC);

CREATE TABLE IF NOT EXISTS tenant_databases (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL UNIQUE REFERENCES platform_tenants(id) ON DELETE CASCADE,
    database_name VARCHAR(160) NOT NULL UNIQUE,
    database_host VARCHAR(200) NOT NULL,
    database_port INTEGER NOT NULL DEFAULT 5432,
    database_user VARCHAR(160) NOT NULL,
    database_password_cipher TEXT,
    schema_version VARCHAR(40) NOT NULL DEFAULT 'phase1',
    status VARCHAR(30) NOT NULL DEFAULT 'NOT_PROVISIONED',
    provisioned_at TIMESTAMPTZ,
    last_health_check_at TIMESTAMPTZ,
    last_health_status VARCHAR(30),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS platform_provision_jobs (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL REFERENCES platform_tenants(id) ON DELETE CASCADE,
    job_type VARCHAR(50) NOT NULL DEFAULT 'CREATE_DATABASE',
    status VARCHAR(30) NOT NULL DEFAULT 'PENDING',
    attempts INTEGER NOT NULL DEFAULT 0,
    message TEXT,
    started_at TIMESTAMPTZ,
    finished_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS platform_audit_logs (
    id BIGSERIAL PRIMARY KEY,
    admin_id UUID REFERENCES platform_admins(id),
    action VARCHAR(100) NOT NULL,
    entity_type VARCHAR(80),
    entity_id VARCHAR(120),
    details JSONB NOT NULL DEFAULT '{}'::jsonb,
    ip_address VARCHAR(80),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_platform_audit_created ON platform_audit_logs(created_at DESC);

CREATE TABLE IF NOT EXISTS platform_settings (
    key VARCHAR(120) PRIMARY KEY,
    value_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS platform_agent_guide_versions (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    version INTEGER NOT NULL UNIQUE,
    file_name VARCHAR(255) NOT NULL,
    content TEXT NOT NULL,
    status VARCHAR(20) NOT NULL DEFAULT 'DRAFT'
        CHECK (status IN ('DRAFT', 'PUBLISHED', 'ARCHIVED')),
    created_by UUID REFERENCES platform_admins(id) ON DELETE SET NULL,
    published_by UUID REFERENCES platform_admins(id) ON DELETE SET NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    published_at TIMESTAMPTZ
);

CREATE UNIQUE INDEX IF NOT EXISTS idx_platform_agent_guide_single_published
    ON platform_agent_guide_versions(status)
    WHERE status = 'PUBLISHED';

CREATE INDEX IF NOT EXISTS idx_platform_agent_guide_versions_created
    ON platform_agent_guide_versions(created_at DESC);
