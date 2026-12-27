-- AgentOS Phase 2C - Leads, Pipeline and Viewings
-- Safe to run repeatedly on an existing Real Estate tenant database.

CREATE TABLE IF NOT EXISTS pipeline_stages (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    code VARCHAR(40) NOT NULL UNIQUE,
    name VARCHAR(100) NOT NULL,
    display_order INTEGER NOT NULL DEFAULT 0,
    is_closed BOOLEAN NOT NULL DEFAULT FALSE,
    is_won BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

INSERT INTO pipeline_stages(code,name,display_order,is_closed,is_won) VALUES
('NEW','New',10,FALSE,FALSE),
('CONTACTED','Contacted',20,FALSE,FALSE),
('QUALIFIED','Qualified',30,FALSE,FALSE),
('PROPERTY_SHARED','Property Shared',40,FALSE,FALSE),
('VIEWING','Viewing',50,FALSE,FALSE),
('WON','Won',70,TRUE,TRUE),
('LOST','Lost',80,TRUE,FALSE)
ON CONFLICT(code) DO UPDATE SET
    name=EXCLUDED.name,
    display_order=EXCLUDED.display_order,
    is_closed=EXCLUDED.is_closed,
    is_won=EXCLUDED.is_won;

CREATE TABLE IF NOT EXISTS leads (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    full_name VARCHAR(180) NOT NULL,
    phone VARCHAR(60),
    email VARCHAR(220),
    lead_source VARCHAR(100),
    stage_code VARCHAR(40) NOT NULL DEFAULT 'NEW' REFERENCES pipeline_stages(code),
    assigned_to UUID,
    purpose VARCHAR(20),
    preferred_area VARCHAR(160),
    property_type VARCHAR(80),
    bedrooms INTEGER,
    budget_min NUMERIC(18,2),
    budget_max NUMERIC(18,2),
    currency VARCHAR(12) NOT NULL DEFAULT 'AED',
    notes TEXT,
    status VARCHAR(30) NOT NULL DEFAULT 'ACTIVE',
    created_by UUID,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT chk_leads_purpose CHECK (purpose IS NULL OR purpose IN ('SALE','RENT')),
    CONSTRAINT chk_leads_status CHECK (status IN ('ACTIVE','ARCHIVED')),
    CONSTRAINT chk_leads_bedrooms CHECK (bedrooms IS NULL OR bedrooms >= 0),
    CONSTRAINT chk_leads_budget_min CHECK (budget_min IS NULL OR budget_min >= 0),
    CONSTRAINT chk_leads_budget_max CHECK (budget_max IS NULL OR budget_max >= 0)
);

CREATE INDEX IF NOT EXISTS ix_leads_stage ON leads(stage_code);
CREATE INDEX IF NOT EXISTS ix_leads_status ON leads(status);
CREATE INDEX IF NOT EXISTS ix_leads_phone ON leads(phone);
CREATE INDEX IF NOT EXISTS ix_leads_email ON leads(email);
CREATE INDEX IF NOT EXISTS ix_leads_area ON leads(preferred_area);

-- Merge retired stages into the remaining viewing stage before removing them.
UPDATE leads
SET stage_code='VIEWING',updated_at=NOW()
WHERE stage_code IN ('INTERESTED','NEGOTIATION');
UPDATE pipeline_stages SET name='Viewing',display_order=50 WHERE code='VIEWING';
DELETE FROM pipeline_stages WHERE code IN ('INTERESTED','NEGOTIATION');

CREATE TABLE IF NOT EXISTS viewings (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    lead_id UUID NOT NULL REFERENCES leads(id) ON DELETE CASCADE,
    property_id UUID NOT NULL REFERENCES properties(id) ON DELETE RESTRICT,
    scheduled_at TIMESTAMPTZ NOT NULL,
    status VARCHAR(30) NOT NULL DEFAULT 'PROPOSED',
    assigned_user_id UUID REFERENCES tenant_users(id) ON DELETE SET NULL,
    assigned_agent_name VARCHAR(160),
    assigned_agent_phone VARCHAR(60),
    notes TEXT,
    created_by UUID,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT chk_viewing_status CHECK (status IN ('PROPOSED','CONFIRMED','COMPLETED','CANCELLED','NO_SHOW'))
);

CREATE INDEX IF NOT EXISTS ix_viewings_scheduled ON viewings(scheduled_at);
CREATE INDEX IF NOT EXISTS ix_viewings_status ON viewings(status);
CREATE INDEX IF NOT EXISTS ix_viewings_lead ON viewings(lead_id);
CREATE INDEX IF NOT EXISTS ix_viewings_property ON viewings(property_id);
ALTER TABLE viewings ADD COLUMN IF NOT EXISTS assigned_user_id UUID REFERENCES tenant_users(id) ON DELETE SET NULL;
CREATE INDEX IF NOT EXISTS ix_viewings_assigned_user ON viewings(assigned_user_id);
