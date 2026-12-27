CREATE TABLE IF NOT EXISTS property_import_batches (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    import_name VARCHAR(180) NOT NULL,
    original_filename VARCHAR(255) NOT NULL,
    stored_filename VARCHAR(255),
    source_path TEXT,
    duplicate_mode VARCHAR(20) NOT NULL DEFAULT 'SKIP',

    total_rows INTEGER NOT NULL DEFAULT 0,
    valid_rows INTEGER NOT NULL DEFAULT 0,
    imported_rows INTEGER NOT NULL DEFAULT 0,
    updated_rows INTEGER NOT NULL DEFAULT 0,
    skipped_rows INTEGER NOT NULL DEFAULT 0,
    duplicate_rows INTEGER NOT NULL DEFAULT 0,
    invalid_rows INTEGER NOT NULL DEFAULT 0,

    total_media INTEGER NOT NULL DEFAULT 0,
    matched_media INTEGER NOT NULL DEFAULT 0,
    unmatched_media INTEGER NOT NULL DEFAULT 0,
    imported_media INTEGER NOT NULL DEFAULT 0,

    status VARCHAR(30) NOT NULL DEFAULT 'UPLOADED',
    preview_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_by UUID,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    validated_at TIMESTAMPTZ,
    imported_at TIMESTAMPTZ,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    CONSTRAINT chk_property_import_duplicate_mode
        CHECK (duplicate_mode IN ('SKIP','UPDATE','ERROR')),

    CONSTRAINT chk_property_import_status
        CHECK (status IN (
            'UPLOADED',
            'VALIDATING',
            'VALIDATED',
            'IMPORTING',
            'COMPLETED',
            'FAILED'
        ))
);

CREATE INDEX IF NOT EXISTS ix_property_import_batches_created
    ON property_import_batches(created_at DESC);

CREATE INDEX IF NOT EXISTS ix_property_import_batches_status
    ON property_import_batches(status);

CREATE TABLE IF NOT EXISTS property_import_items (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    batch_id UUID NOT NULL
        REFERENCES property_import_batches(id)
        ON DELETE CASCADE,

    row_number INTEGER NOT NULL,
    reference_number VARCHAR(120),
    action VARCHAR(20) NOT NULL DEFAULT 'CREATE',
    validation_status VARCHAR(20) NOT NULL DEFAULT 'VALID',
    property_id UUID
        REFERENCES properties(id)
        ON DELETE SET NULL,

    property_payload JSONB NOT NULL DEFAULT '{}'::jsonb,
    media_manifest JSONB NOT NULL DEFAULT '[]'::jsonb,
    media_count INTEGER NOT NULL DEFAULT 0,
    message TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    imported_at TIMESTAMPTZ,

    CONSTRAINT chk_property_import_item_action
        CHECK (action IN ('CREATE','UPDATE','SKIP','ERROR')),

    CONSTRAINT chk_property_import_item_validation
        CHECK (validation_status IN ('VALID','INVALID','SKIPPED'))
);

CREATE INDEX IF NOT EXISTS ix_property_import_items_batch
    ON property_import_items(batch_id, row_number);

CREATE INDEX IF NOT EXISTS ix_property_import_items_reference
    ON property_import_items(reference_number);

CREATE TABLE IF NOT EXISTS property_import_errors (
    id BIGSERIAL PRIMARY KEY,
    batch_id UUID NOT NULL
        REFERENCES property_import_batches(id)
        ON DELETE CASCADE,

    row_number INTEGER,
    reference_number VARCHAR(120),
    error_code VARCHAR(80),
    error_message TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS ix_property_import_errors_batch
    ON property_import_errors(batch_id, id);
