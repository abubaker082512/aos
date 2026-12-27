-- AgentOS Phase 2D - Generic Tasks + Conversations
-- Safe to run repeatedly in an existing tenant database.

CREATE TABLE IF NOT EXISTS tasks (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    title VARCHAR(220) NOT NULL,
    description TEXT,
    related_type VARCHAR(40),
    related_id UUID,
    assigned_to UUID,
    priority VARCHAR(20) NOT NULL DEFAULT 'NORMAL',
    due_at TIMESTAMPTZ,
    status VARCHAR(30) NOT NULL DEFAULT 'OPEN',
    created_by UUID,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT chk_tasks_priority CHECK (priority IN ('LOW','NORMAL','HIGH','URGENT')),
    CONSTRAINT chk_tasks_status CHECK (status IN ('OPEN','IN_PROGRESS','COMPLETED','CANCELLED'))
);

CREATE INDEX IF NOT EXISTS ix_tasks_status ON tasks(status);
CREATE INDEX IF NOT EXISTS ix_tasks_due_at ON tasks(due_at);
CREATE INDEX IF NOT EXISTS ix_tasks_priority ON tasks(priority);
CREATE INDEX IF NOT EXISTS ix_tasks_related ON tasks(related_type, related_id);

CREATE TABLE IF NOT EXISTS conversations (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    customer_name VARCHAR(180) NOT NULL,
    customer_phone VARCHAR(60),
    customer_email VARCHAR(220),
    channel VARCHAR(30) NOT NULL DEFAULT 'MANUAL',
    status VARCHAR(30) NOT NULL DEFAULT 'OPEN',
    assigned_to UUID,
    last_message_at TIMESTAMPTZ,
    created_by UUID,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT chk_conversation_channel CHECK (channel IN ('MANUAL','WEBSITE','WHATSAPP','VOICE','EMAIL','API')),
    CONSTRAINT chk_conversation_status CHECK (status IN ('OPEN','PENDING','CLOSED'))
);

CREATE INDEX IF NOT EXISTS ix_conversations_status ON conversations(status);
CREATE INDEX IF NOT EXISTS ix_conversations_phone ON conversations(customer_phone);
CREATE INDEX IF NOT EXISTS ix_conversations_email ON conversations(customer_email);
CREATE INDEX IF NOT EXISTS ix_conversations_last_message ON conversations(last_message_at DESC);

CREATE TABLE IF NOT EXISTS conversation_messages (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    conversation_id UUID NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
    sender_type VARCHAR(20) NOT NULL,
    sender_name VARCHAR(180),
    message_text TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT chk_message_sender_type CHECK (sender_type IN ('CUSTOMER','AGENT','AI','SYSTEM'))
);

CREATE INDEX IF NOT EXISTS ix_conversation_messages_conversation
    ON conversation_messages(conversation_id, created_at);

-- Calls workspace: records calls logged by a team member. Actual carrier
-- connection and automatic call events are supplied by a telephony provider.
CREATE TABLE IF NOT EXISTS calls (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    direction VARCHAR(16) NOT NULL,
    customer_name VARCHAR(180) NOT NULL,
    customer_phone VARCHAR(60) NOT NULL,
    status VARCHAR(24) NOT NULL DEFAULT 'COMPLETED',
    started_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    duration_seconds INTEGER NOT NULL DEFAULT 0,
    notes TEXT,
    created_by UUID REFERENCES tenant_users(id) ON DELETE SET NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT chk_calls_direction CHECK (direction IN ('INBOUND','OUTBOUND')),
    CONSTRAINT chk_calls_status CHECK (status IN ('COMPLETED','MISSED','NO_ANSWER','BUSY','IN_PROGRESS')),
    CONSTRAINT chk_calls_duration CHECK (duration_seconds >= 0)
);

CREATE INDEX IF NOT EXISTS ix_calls_started_at ON calls(started_at DESC);
CREATE INDEX IF NOT EXISTS ix_calls_direction_status ON calls(direction,status);
CREATE INDEX IF NOT EXISTS ix_calls_customer_phone ON calls(customer_phone);

ALTER TABLE calls ADD COLUMN IF NOT EXISTS call_sid VARCHAR(160);
ALTER TABLE calls ADD COLUMN IF NOT EXISTS ended_at TIMESTAMPTZ;
ALTER TABLE calls ADD COLUMN IF NOT EXISTS routing_target VARCHAR(180);
ALTER TABLE calls ADD COLUMN IF NOT EXISTS consent_notice_given BOOLEAN NOT NULL DEFAULT FALSE;
ALTER TABLE calls ADD COLUMN IF NOT EXISTS recording_consent_obtained BOOLEAN NOT NULL DEFAULT FALSE;
ALTER TABLE calls ADD COLUMN IF NOT EXISTS disposition VARCHAR(80);
ALTER TABLE calls ADD COLUMN IF NOT EXISTS transcript_text TEXT;
ALTER TABLE calls ADD COLUMN IF NOT EXISTS transcript_segments JSONB NOT NULL DEFAULT '[]'::jsonb;
ALTER TABLE calls ADD COLUMN IF NOT EXISTS transcript_uri TEXT;
ALTER TABLE calls ADD COLUMN IF NOT EXISTS recording_uri TEXT;
ALTER TABLE calls ADD COLUMN IF NOT EXISTS summary TEXT;
ALTER TABLE calls ADD COLUMN IF NOT EXISTS qa_score NUMERIC(5,2);
ALTER TABLE calls ADD COLUMN IF NOT EXISTS retention_until TIMESTAMPTZ;
ALTER TABLE calls ADD COLUMN IF NOT EXISTS redacted_at TIMESTAMPTZ;
ALTER TABLE calls ADD COLUMN IF NOT EXISTS campaign_name VARCHAR(180);
ALTER TABLE calls ADD COLUMN IF NOT EXISTS lead_reference VARCHAR(120);
ALTER TABLE calls ADD COLUMN IF NOT EXISTS dialing_authorized BOOLEAN NOT NULL DEFAULT FALSE;
ALTER TABLE calls ADD COLUMN IF NOT EXISTS dialing_authorization_basis VARCHAR(80);
ALTER TABLE calls ADD COLUMN IF NOT EXISTS dialing_authorized_at TIMESTAMPTZ;
ALTER TABLE calls ADD COLUMN IF NOT EXISTS phone_timezone VARCHAR(80);
ALTER TABLE calls ADD COLUMN IF NOT EXISTS attempt_count INTEGER NOT NULL DEFAULT 0;
ALTER TABLE calls ADD COLUMN IF NOT EXISTS attempt_limit INTEGER NOT NULL DEFAULT 3;
ALTER TABLE calls ADD COLUMN IF NOT EXISTS opt_out BOOLEAN NOT NULL DEFAULT FALSE;
ALTER TABLE calls ADD COLUMN IF NOT EXISTS scheduled_at TIMESTAMPTZ;
ALTER TABLE calls ADD COLUMN IF NOT EXISTS voice_state_json JSONB NOT NULL DEFAULT '{}'::jsonb;
ALTER TABLE calls ADD COLUMN IF NOT EXISTS brain_session_id UUID;

ALTER TABLE calls DROP CONSTRAINT IF EXISTS chk_calls_status;
ALTER TABLE calls ADD CONSTRAINT chk_calls_status CHECK (status IN (
    'QUEUED','SCHEDULED','RINGING','CONNECTED','ON_HOLD','TRANSFERRED',
    'COMPLETED','MISSED','NO_ANSWER','BUSY','FAILED','VOICEMAIL','CANCELLED','IN_PROGRESS'
));
ALTER TABLE calls DROP CONSTRAINT IF EXISTS chk_calls_attempts;
ALTER TABLE calls ADD CONSTRAINT chk_calls_attempts CHECK (attempt_count >= 0 AND attempt_limit BETWEEN 1 AND 20);
ALTER TABLE calls DROP CONSTRAINT IF EXISTS chk_calls_qa_score;
ALTER TABLE calls ADD CONSTRAINT chk_calls_qa_score CHECK (qa_score IS NULL OR qa_score BETWEEN 0 AND 100);

CREATE UNIQUE INDEX IF NOT EXISTS ux_calls_sid ON calls(call_sid) WHERE call_sid IS NOT NULL;
CREATE INDEX IF NOT EXISTS ix_calls_schedule ON calls(scheduled_at) WHERE status IN ('QUEUED','SCHEDULED');
CREATE INDEX IF NOT EXISTS ix_calls_campaign ON calls(campaign_name) WHERE campaign_name IS NOT NULL;
CREATE INDEX IF NOT EXISTS ix_calls_transcript_search ON calls USING GIN (to_tsvector('simple', COALESCE(transcript_text,'')));

CREATE TABLE IF NOT EXISTS call_recording_access_log (
    id BIGSERIAL PRIMARY KEY,
    call_id UUID NOT NULL REFERENCES calls(id) ON DELETE CASCADE,
    user_id UUID REFERENCES tenant_users(id) ON DELETE SET NULL,
    action VARCHAR(24) NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT chk_call_recording_access_action CHECK (action IN ('VIEW','PLAY','DOWNLOAD','REDACT','DELETE'))
);
CREATE INDEX IF NOT EXISTS ix_call_recording_access_call ON call_recording_access_log(call_id,created_at DESC);

CREATE TABLE IF NOT EXISTS call_suppressions (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    phone_normalized VARCHAR(24) NOT NULL UNIQUE,
    phone_display VARCHAR(60) NOT NULL,
    reason VARCHAR(80) NOT NULL DEFAULT 'CUSTOMER_OPT_OUT',
    source_call_id UUID REFERENCES calls(id) ON DELETE SET NULL,
    created_by UUID REFERENCES tenant_users(id) ON DELETE SET NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
