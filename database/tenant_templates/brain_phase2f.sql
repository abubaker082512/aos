CREATE EXTENSION IF NOT EXISTS pgcrypto;

CREATE TABLE IF NOT EXISTS brain_settings (
    id SMALLINT PRIMARY KEY DEFAULT 1 CHECK (id=1),
    enabled BOOLEAN NOT NULL DEFAULT TRUE,
    provider VARCHAR(30) NOT NULL DEFAULT 'ollama',
    model VARCHAR(180) NOT NULL DEFAULT 'qwen3:1.7b',
    api_key_cipher TEXT,
    ollama_url TEXT NOT NULL DEFAULT 'http://127.0.0.1:11434/api/generate',
    temperature NUMERIC(4,3) NOT NULL DEFAULT 0.35,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

INSERT INTO brain_settings(id)
VALUES(1)
ON CONFLICT(id) DO NOTHING;

CREATE TABLE IF NOT EXISTS brain_sessions (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    created_by UUID,
    customer_name VARCHAR(180),
    channel VARCHAR(30) NOT NULL DEFAULT 'TEST',
    state_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS ix_brain_sessions_updated
    ON brain_sessions(updated_at DESC);

CREATE TABLE IF NOT EXISTS brain_messages (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    session_id UUID NOT NULL REFERENCES brain_sessions(id) ON DELETE CASCADE,
    role VARCHAR(20) NOT NULL,
    content TEXT NOT NULL,
    metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT chk_brain_message_role
      CHECK(role IN ('CUSTOMER','ASSISTANT','SYSTEM','TOOL'))
);

CREATE INDEX IF NOT EXISTS ix_brain_messages_session
    ON brain_messages(session_id, created_at);

INSERT INTO permissions(code,module,name,description) VALUES
('brain.view','AI Brain','Use AI Brain','Open the Brain console and test customer conversations'),
('brain.manage','AI Brain','Configure AI Brain','Change model provider, model and AI Brain settings')
ON CONFLICT(code) DO UPDATE SET
    module=EXCLUDED.module,
    name=EXCLUDED.name,
    description=EXCLUDED.description;

INSERT INTO role_permissions(role_id, permission_code)
SELECT r.id,p.code
FROM roles r
JOIN permissions p ON p.code IN ('brain.view','brain.manage')
WHERE r.code='OWNER'
ON CONFLICT DO NOTHING;

INSERT INTO role_permissions(role_id, permission_code)
SELECT r.id,p.code
FROM roles r
JOIN permissions p ON p.code='brain.view'
WHERE r.code='MANAGER'
ON CONFLICT DO NOTHING;
