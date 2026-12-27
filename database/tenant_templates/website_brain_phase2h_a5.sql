-- AgentOS Phase 2H-A5
-- Website contact identity + CRM lead linkage.
-- Safe to run repeatedly.

ALTER TABLE brain_sessions
    ADD COLUMN IF NOT EXISTS linked_lead_id UUID;

ALTER TABLE brain_sessions
    ADD COLUMN IF NOT EXISTS contact_capture_status VARCHAR(30)
    NOT NULL DEFAULT 'NOT_REQUESTED';

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1
        FROM pg_constraint
        WHERE conname = 'fk_brain_sessions_linked_lead'
    ) THEN
        ALTER TABLE brain_sessions
            ADD CONSTRAINT fk_brain_sessions_linked_lead
            FOREIGN KEY (linked_lead_id)
            REFERENCES leads(id)
            ON DELETE SET NULL;
    END IF;
END $$;

CREATE INDEX IF NOT EXISTS ix_brain_sessions_linked_lead
    ON brain_sessions(linked_lead_id);

CREATE INDEX IF NOT EXISTS ix_brain_sessions_contact_capture
    ON brain_sessions(contact_capture_status);

CREATE TABLE IF NOT EXISTS customer_identity_links (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),

    lead_id UUID NOT NULL
        REFERENCES leads(id)
        ON DELETE CASCADE,

    identity_type VARCHAR(20) NOT NULL,
    identity_value VARCHAR(255) NOT NULL,
    normalized_value VARCHAR(255) NOT NULL,

    source_channel VARCHAR(30) NOT NULL DEFAULT 'WEBSITE',

    first_seen_session_id UUID
        REFERENCES brain_sessions(id)
        ON DELETE SET NULL,

    last_seen_session_id UUID
        REFERENCES brain_sessions(id)
        ON DELETE SET NULL,

    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    CONSTRAINT chk_customer_identity_type
        CHECK (identity_type IN ('PHONE','EMAIL')),

    CONSTRAINT uq_customer_identity_normalized
        UNIQUE(identity_type, normalized_value)
);

CREATE INDEX IF NOT EXISTS ix_customer_identity_lead
    ON customer_identity_links(lead_id);

CREATE INDEX IF NOT EXISTS ix_customer_identity_phone
    ON customer_identity_links(normalized_value)
    WHERE identity_type='PHONE';

CREATE INDEX IF NOT EXISTS ix_customer_identity_email
    ON customer_identity_links(normalized_value)
    WHERE identity_type='EMAIL';
