CREATE EXTENSION IF NOT EXISTS pgcrypto;

CREATE TABLE IF NOT EXISTS roles (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    code VARCHAR(80) NOT NULL UNIQUE,
    name VARCHAR(120) NOT NULL,
    description TEXT,
    is_system BOOLEAN NOT NULL DEFAULT FALSE,
    status VARCHAR(20) NOT NULL DEFAULT 'ACTIVE',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS permissions (
    code VARCHAR(120) PRIMARY KEY,
    module VARCHAR(80) NOT NULL,
    name VARCHAR(160) NOT NULL,
    description TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS role_permissions (
    role_id UUID NOT NULL REFERENCES roles(id) ON DELETE CASCADE,
    permission_code VARCHAR(120) NOT NULL REFERENCES permissions(code) ON DELETE CASCADE,
    PRIMARY KEY(role_id, permission_code)
);

ALTER TABLE tenant_users
ADD COLUMN IF NOT EXISTS role_id UUID REFERENCES roles(id);

ALTER TABLE tenant_users
ADD COLUMN IF NOT EXISTS updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW();

INSERT INTO permissions(code,module,name,description) VALUES
('dashboard.view','Dashboard','View dashboard','View tenant dashboard and summary metrics'),

('properties.view','Properties','View properties','View property inventory'),
('properties.manage','Properties','Manage properties','Create, edit and archive properties'),

('leads.view','Leads','View leads','View leads and lead profiles'),
('leads.manage','Leads','Manage leads','Create, edit and move leads'),

('pipeline.view','Pipeline','View pipeline','View opportunity pipeline'),
('pipeline.manage','Pipeline','Manage pipeline','Move opportunities between stages'),

('viewings.view','Viewings','View viewings','View property viewings'),
('viewings.manage','Viewings','Manage viewings','Create and edit viewings'),

('conversations.view','Conversations','View conversations','View customer conversations'),
('conversations.manage','Conversations','Manage conversations','Create conversations and reply'),

('calls.view','Calls','View calls','View inbound and outbound call activity'),
('calls.manage','Calls','Manage calls','Queue, log and update call activity'),
('call_recordings.view','Call recordings','Review recordings','View permitted recordings, transcripts and call summaries'),
('call_recordings.manage','Call recordings','Manage recordings','Redact and manage call recordings and retention'),

('tasks.view','Tasks','View tasks','View follow-up tasks'),
('tasks.manage','Tasks','Manage tasks','Create and update tasks'),

('users.view','Administration','View users','View tenant users'),
('users.manage','Administration','Manage users','Create users, reset passwords and change status'),

('roles.view','Administration','View roles','View roles and permissions'),
('roles.manage','Administration','Manage roles','Create and edit custom roles'),

('settings.view','Settings','View settings','View tenant settings'),
('settings.manage','Settings','Manage settings','Update tenant settings')
ON CONFLICT(code) DO UPDATE SET
    module=EXCLUDED.module,
    name=EXCLUDED.name,
    description=EXCLUDED.description;

INSERT INTO roles(code,name,description,is_system) VALUES
('OWNER','Owner','Full tenant administration access',TRUE),
('MANAGER','Manager','Business manager with broad operational access',TRUE),
('AGENT','Agent','Sales agent access for customer and property workflows',TRUE),
('VIEWER','Viewer','Read-only operational access',TRUE)
ON CONFLICT(code) DO UPDATE SET
    name=EXCLUDED.name,
    description=EXCLUDED.description;

-- OWNER: every permission
INSERT INTO role_permissions(role_id, permission_code)
SELECT r.id, p.code
FROM roles r
CROSS JOIN permissions p
WHERE r.code='OWNER'
ON CONFLICT DO NOTHING;

-- MANAGER
INSERT INTO role_permissions(role_id, permission_code)
SELECT r.id, p.code
FROM roles r
JOIN permissions p ON p.code IN (
    'dashboard.view',
    'properties.view','properties.manage',
    'leads.view','leads.manage',
    'pipeline.view','pipeline.manage',
    'viewings.view','viewings.manage',
    'conversations.view','conversations.manage',
    'calls.view','calls.manage',
    'call_recordings.view','call_recordings.manage',
    'tasks.view','tasks.manage',
    'users.view',
    'settings.view'
)
WHERE r.code='MANAGER'
ON CONFLICT DO NOTHING;

-- AGENT
INSERT INTO role_permissions(role_id, permission_code)
SELECT r.id, p.code
FROM roles r
JOIN permissions p ON p.code IN (
    'dashboard.view',
    'properties.view',
    'leads.view','leads.manage',
    'pipeline.view','pipeline.manage',
    'viewings.view','viewings.manage',
    'conversations.view','conversations.manage',
    'calls.view','calls.manage',
    'tasks.view','tasks.manage'
)
WHERE r.code='AGENT'
ON CONFLICT DO NOTHING;

-- VIEWER
INSERT INTO role_permissions(role_id, permission_code)
SELECT r.id, p.code
FROM roles r
JOIN permissions p ON p.code IN (
    'dashboard.view',
    'properties.view',
    'leads.view',
    'pipeline.view',
    'viewings.view',
    'conversations.view',
    'calls.view',
    'tasks.view'
)
WHERE r.code='VIEWER'
ON CONFLICT DO NOTHING;

-- Map existing tenant users to roles by legacy role code.
UPDATE tenant_users u
SET role_id = r.id,
    updated_at = NOW()
FROM roles r
WHERE u.role_id IS NULL
  AND UPPER(COALESCE(u.role,'OWNER')) = r.code;

-- Any unmatched legacy account becomes Viewer, except first account in empty legacy data where role is OWNER.
UPDATE tenant_users u
SET role_id = r.id,
    role = r.code,
    updated_at = NOW()
FROM roles r
WHERE u.role_id IS NULL
  AND r.code='VIEWER';
