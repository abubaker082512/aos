CREATE EXTENSION IF NOT EXISTS pgcrypto;

-- Keep this migration safe for both existing and fresh tenant databases.
CREATE TABLE IF NOT EXISTS brain_sessions (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    created_by UUID,
    customer_name VARCHAR(180),
    channel VARCHAR(30) NOT NULL DEFAULT 'TEST',
    state_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS brain_messages (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    session_id UUID NOT NULL REFERENCES brain_sessions(id) ON DELETE CASCADE,
    role VARCHAR(20) NOT NULL,
    content TEXT NOT NULL,
    metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

ALTER TABLE brain_sessions
    ADD COLUMN IF NOT EXISTS visitor_id UUID;

ALTER TABLE brain_sessions
    ADD COLUMN IF NOT EXISTS direction VARCHAR(20);

ALTER TABLE brain_sessions
    ADD COLUMN IF NOT EXISTS public_token_hash CHAR(64);

ALTER TABLE brain_sessions
    ADD COLUMN IF NOT EXISTS status VARCHAR(20) NOT NULL DEFAULT 'ACTIVE';

ALTER TABLE brain_sessions
    ADD COLUMN IF NOT EXISTS identity_json JSONB NOT NULL DEFAULT '{}'::jsonb;

ALTER TABLE brain_sessions
    ADD COLUMN IF NOT EXISTS last_message_at TIMESTAMPTZ;

ALTER TABLE brain_sessions
    ADD COLUMN IF NOT EXISTS expires_at TIMESTAMPTZ;

CREATE INDEX IF NOT EXISTS ix_brain_sessions_visitor
    ON brain_sessions(visitor_id);

CREATE INDEX IF NOT EXISTS ix_brain_sessions_channel_direction
    ON brain_sessions(channel, direction);

CREATE INDEX IF NOT EXISTS ix_brain_sessions_status
    ON brain_sessions(status);

CREATE INDEX IF NOT EXISTS ix_brain_messages_session_created
    ON brain_messages(session_id, created_at);

-- Existing internal Brain sessions remain valid.
-- Public Website sessions are distinguished by:
--   channel   = WEBSITE
--   direction = INBOUND
--   public_token_hash IS NOT NULL
