ALTER TABLE brain_sessions
    ADD COLUMN IF NOT EXISTS outcome_status VARCHAR(30)
    NOT NULL DEFAULT 'CONTINUE';

ALTER TABLE brain_sessions
    ADD COLUMN IF NOT EXISTS handoff_requested_at TIMESTAMPTZ;

ALTER TABLE brain_sessions
    ADD COLUMN IF NOT EXISTS ended_at TIMESTAMPTZ;

CREATE INDEX IF NOT EXISTS ix_brain_sessions_outcome_status
    ON brain_sessions(outcome_status);
