-- Campaign coordination data. Channel execution remains owned by messaging/calling services.
CREATE EXTENSION IF NOT EXISTS pgcrypto;

CREATE TABLE IF NOT EXISTS campaign_audiences (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name VARCHAR(160) NOT NULL,
    description TEXT,
    is_demo BOOLEAN NOT NULL DEFAULT FALSE,
    source VARCHAR(20) NOT NULL DEFAULT 'CSV' CHECK(source IN ('CSV','LEADS')),
    filter_conditions JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_by UUID REFERENCES tenant_users(id) ON DELETE SET NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS campaign_audience_contacts (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    audience_id UUID NOT NULL REFERENCES campaign_audiences(id) ON DELETE CASCADE,
    full_name VARCHAR(180) NOT NULL,
    phone VARCHAR(60),
    email VARCHAR(220),
    whatsapp_consent BOOLEAN NOT NULL DEFAULT FALSE,
    whatsapp_consent_at TIMESTAMPTZ,
    calling_consent BOOLEAN NOT NULL DEFAULT FALSE,
    calling_consent_at TIMESTAMPTZ,
    consent_source VARCHAR(240),
    suppressed BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE(audience_id, phone),
    UNIQUE(audience_id, email)
);

CREATE TABLE IF NOT EXISTS campaigns (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name VARCHAR(180) NOT NULL,
    objective VARCHAR(500),
    channel VARCHAR(20) NOT NULL CHECK(channel IN ('WHATSAPP','AI_CALL')),
    status VARCHAR(30) NOT NULL DEFAULT 'DRAFT',
    is_demo BOOLEAN NOT NULL DEFAULT FALSE,
    audience_id UUID REFERENCES campaign_audiences(id) ON DELETE SET NULL,
    agent_id UUID REFERENCES tenant_users(id) ON DELETE SET NULL,
    content TEXT NOT NULL,
    timezone VARCHAR(80) NOT NULL DEFAULT 'UTC',
    scheduled_at TIMESTAMPTZ,
    budget_limit NUMERIC(14,2) CHECK(budget_limit IS NULL OR budget_limit >= 0),
    daily_limit INTEGER CHECK(daily_limit IS NULL OR daily_limit > 0),
    estimated_cost NUMERIC(14,2) NOT NULL DEFAULT 0 CHECK(estimated_cost >= 0),
    actual_cost NUMERIC(14,2) NOT NULL DEFAULT 0 CHECK(actual_cost >= 0),
    created_by UUID REFERENCES tenant_users(id) ON DELETE SET NULL,
    approved_by UUID REFERENCES tenant_users(id) ON DELETE SET NULL,
    approved_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

DO $$ BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint c
        JOIN pg_class t ON t.oid=c.conrelid
        WHERE t.relname='campaigns'
          AND c.contype='c'
          AND pg_get_constraintdef(c.oid) ILIKE '%REJECTED%'
    ) THEN
        ALTER TABLE campaigns DROP CONSTRAINT IF EXISTS campaigns_status_check;
        ALTER TABLE campaigns ADD CONSTRAINT campaigns_status_check
            CHECK(status IN ('DRAFT','PENDING_APPROVAL','APPROVED','SCHEDULED','RUNNING','PAUSED','COMPLETED','CANCELLED','FAILED','REJECTED'));
    END IF;
END $$;

ALTER TABLE campaign_audiences ADD COLUMN IF NOT EXISTS is_demo BOOLEAN NOT NULL DEFAULT FALSE;
ALTER TABLE campaign_audiences ADD COLUMN IF NOT EXISTS source VARCHAR(20) NOT NULL DEFAULT 'CSV';
ALTER TABLE campaign_audiences ADD COLUMN IF NOT EXISTS filter_conditions JSONB NOT NULL DEFAULT '{}'::jsonb;
ALTER TABLE campaigns ADD COLUMN IF NOT EXISTS is_demo BOOLEAN NOT NULL DEFAULT FALSE;
UPDATE campaign_audiences SET is_demo=TRUE WHERE name LIKE 'DEMO · %';
UPDATE campaigns SET is_demo=TRUE WHERE name LIKE 'DEMO · %';

CREATE TABLE IF NOT EXISTS campaign_recipients (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    campaign_id UUID NOT NULL REFERENCES campaigns(id) ON DELETE CASCADE,
    contact_id UUID REFERENCES campaign_audience_contacts(id) ON DELETE SET NULL,
    lead_id UUID,
    full_name VARCHAR(180) NOT NULL,
    address VARCHAR(220),
    eligibility VARCHAR(20) NOT NULL CHECK(eligibility IN ('ELIGIBLE','SKIPPED','OPTED_OUT')),
    eligibility_reason VARCHAR(240),
    attempts INTEGER NOT NULL DEFAULT 0 CHECK(attempts >= 0),
    outcome VARCHAR(40),
    last_attempt_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE(campaign_id, contact_id)
);

ALTER TABLE campaign_recipients ADD COLUMN IF NOT EXISTS lead_id UUID;
ALTER TABLE conversations ADD COLUMN IF NOT EXISTS campaign_id UUID REFERENCES campaigns(id) ON DELETE SET NULL;
ALTER TABLE conversations ADD COLUMN IF NOT EXISTS campaign_recipient_id UUID REFERENCES campaign_recipients(id) ON DELETE SET NULL;
CREATE UNIQUE INDEX IF NOT EXISTS ix_conversations_campaign_recipient
    ON conversations(campaign_recipient_id) WHERE campaign_recipient_id IS NOT NULL;

CREATE TABLE IF NOT EXISTS campaign_outbound_messages (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    campaign_id UUID NOT NULL REFERENCES campaigns(id) ON DELETE CASCADE,
    recipient_id UUID NOT NULL REFERENCES campaign_recipients(id) ON DELETE CASCADE,
    channel VARCHAR(20) NOT NULL CHECK(channel IN ('WHATSAPP')),
    to_address VARCHAR(60) NOT NULL,
    body TEXT NOT NULL,
    status VARCHAR(20) NOT NULL DEFAULT 'READY' CHECK(status IN ('READY','SENDING','SENT','DELIVERED','FAILED','REPLIED')),
    provider_message_id VARCHAR(180) UNIQUE,
    failure_code VARCHAR(80),
    sent_at TIMESTAMPTZ,
    delivered_at TIMESTAMPTZ,
    replied_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE(campaign_id,recipient_id)
);
CREATE INDEX IF NOT EXISTS ix_campaign_outbound_status ON campaign_outbound_messages(status,created_at);
CREATE INDEX IF NOT EXISTS ix_campaign_outbound_to ON campaign_outbound_messages(to_address,created_at DESC);

CREATE TABLE IF NOT EXISTS campaign_inbound_webhook_events (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    provider VARCHAR(40) NOT NULL,
    provider_message_id VARCHAR(180) NOT NULL UNIQUE,
    campaign_id UUID REFERENCES campaigns(id) ON DELETE SET NULL,
    recipient_id UUID REFERENCES campaign_recipients(id) ON DELETE SET NULL,
    conversation_id UUID REFERENCES conversations(id) ON DELETE SET NULL,
    event_type VARCHAR(30) NOT NULL,
    received_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- Consent is stored against the existing tenant lead, not copied into campaign contacts.
CREATE TABLE IF NOT EXISTS lead_marketing_consents (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    lead_id UUID NOT NULL,
    channel VARCHAR(24) NOT NULL CHECK(channel IN ('WHATSAPP','SMS','EMAIL','MARKETING_CALL')),
    consent_given BOOLEAN NOT NULL DEFAULT FALSE,
    consent_at TIMESTAMPTZ,
    consent_source VARCHAR(240),
    revoked_at TIMESTAMPTZ,
    revoked_reason VARCHAR(240),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE(lead_id,channel),
    CHECK(NOT consent_given OR (consent_at IS NOT NULL AND consent_source IS NOT NULL AND LENGTH(BTRIM(consent_source)) > 0))
);
CREATE INDEX IF NOT EXISTS ix_lead_marketing_consents_active ON lead_marketing_consents(lead_id,channel) WHERE consent_given=TRUE AND revoked_at IS NULL;
CREATE INDEX IF NOT EXISTS ix_campaign_recipients_lead ON campaign_recipients(lead_id);

CREATE TABLE IF NOT EXISTS campaign_events (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    campaign_id UUID NOT NULL REFERENCES campaigns(id) ON DELETE CASCADE,
    recipient_id UUID REFERENCES campaign_recipients(id) ON DELETE SET NULL,
    actor_user_id UUID REFERENCES tenant_users(id) ON DELETE SET NULL,
    event_type VARCHAR(60) NOT NULL,
    details JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS ix_campaigns_status ON campaigns(status);
CREATE INDEX IF NOT EXISTS ix_campaigns_created ON campaigns(created_at DESC);
CREATE INDEX IF NOT EXISTS ix_campaign_recipients_campaign ON campaign_recipients(campaign_id);
CREATE INDEX IF NOT EXISTS ix_campaign_events_campaign ON campaign_events(campaign_id, created_at DESC);

INSERT INTO permissions(code,module,name,description) VALUES
('campaigns.view','Campaigns','View campaigns','View campaigns, audiences and campaign reports'),
('campaigns.manage','Campaigns','Manage campaigns','Prepare outbound messages and pause or stop campaigns'),
('campaigns.submit','Campaigns','Submit campaigns','Create campaigns and audiences and submit drafts for manager review'),
('campaigns.approve','Campaigns','Approve campaigns','Approve campaigns for a separately configured channel executor')
ON CONFLICT(code) DO UPDATE SET module=EXCLUDED.module,name=EXCLUDED.name,description=EXCLUDED.description;

INSERT INTO role_permissions(role_id,permission_code)
SELECT r.id,p.code FROM roles r CROSS JOIN permissions p
WHERE r.code IN ('OWNER','MANAGER') AND p.code IN ('campaigns.view','campaigns.manage','campaigns.submit')
ON CONFLICT DO NOTHING;
DELETE FROM role_permissions rp USING roles r
WHERE rp.role_id=r.id AND r.code<>'MANAGER' AND rp.permission_code='campaigns.approve';
INSERT INTO role_permissions(role_id,permission_code)
SELECT r.id,'campaigns.approve' FROM roles r WHERE r.code='MANAGER'
ON CONFLICT DO NOTHING;
INSERT INTO role_permissions(role_id,permission_code)
SELECT r.id,p.code FROM roles r JOIN permissions p ON p.code='campaigns.view'
WHERE r.code IN ('AGENT','VIEWER') ON CONFLICT DO NOTHING;
INSERT INTO role_permissions(role_id,permission_code)
SELECT r.id,'campaigns.submit' FROM roles r
ON CONFLICT DO NOTHING;
