-- Phase 3: Shareable multi-property viewing schedule links
CREATE TABLE IF NOT EXISTS viewing_share_links (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    token VARCHAR(64) NOT NULL UNIQUE,
    lead_id UUID REFERENCES leads(id) ON DELETE SET NULL,
    customer_name VARCHAR(180),
    customer_phone VARCHAR(60),
    customer_email VARCHAR(220),
    property_ids_json JSONB NOT NULL DEFAULT '[]'::jsonb,
    request_ids_json JSONB NOT NULL DEFAULT '[]'::jsonb,
    preferred_time_text VARCHAR(300),
    delivery_channel VARCHAR(30),
    delivery_status VARCHAR(40) NOT NULL DEFAULT 'CREATED',
    delivery_detail TEXT,
    status VARCHAR(30) NOT NULL DEFAULT 'PENDING',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS ix_viewing_share_links_token
    ON viewing_share_links(token);
