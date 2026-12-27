-- AgentOS Phase 2B - Real Estate inventory foundation
-- Safe to run repeatedly on an existing tenant database.

CREATE TABLE IF NOT EXISTS properties (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    reference_number VARCHAR(120) NOT NULL,
    title VARCHAR(240) NOT NULL,
    description TEXT,
    purpose VARCHAR(20) NOT NULL DEFAULT 'SALE',
    property_type VARCHAR(80) NOT NULL,
    area VARCHAR(160),
    community VARCHAR(160),
    building VARCHAR(160),
    bedrooms INTEGER,
    bathrooms NUMERIC(5,1),
    price NUMERIC(18,2),
    currency VARCHAR(12) NOT NULL DEFAULT 'AED',
    size NUMERIC(18,2),
    size_unit VARCHAR(20) NOT NULL DEFAULT 'sqft',
    furnishing VARCHAR(40),
    status VARCHAR(30) NOT NULL DEFAULT 'ACTIVE',
    agent_name VARCHAR(160),
    agent_phone VARCHAR(60),
    latitude NUMERIC(10,7) NOT NULL,
    longitude NUMERIC(10,7) NOT NULL,
    source VARCHAR(60) NOT NULL DEFAULT 'MANUAL',
    created_by UUID,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_properties_reference UNIQUE(reference_number),
    CONSTRAINT chk_properties_purpose CHECK (purpose IN ('SALE','RENT')),
    CONSTRAINT chk_properties_status CHECK (status IN ('ACTIVE','INACTIVE','SOLD','RENTED','DRAFT','ARCHIVED')),
    CONSTRAINT chk_properties_bedrooms CHECK (bedrooms IS NULL OR bedrooms >= 0),
    CONSTRAINT chk_properties_price CHECK (price IS NULL OR price >= 0),
    CONSTRAINT chk_properties_size CHECK (size IS NULL OR size >= 0),
    CONSTRAINT chk_properties_latitude_range
        CHECK (latitude BETWEEN -90 AND 90),
    CONSTRAINT chk_properties_longitude_range
        CHECK (longitude BETWEEN -180 AND 180)
);

CREATE INDEX IF NOT EXISTS ix_properties_status ON properties(status);
CREATE INDEX IF NOT EXISTS ix_properties_purpose ON properties(purpose);
CREATE INDEX IF NOT EXISTS ix_properties_area ON properties(area);
CREATE INDEX IF NOT EXISTS ix_properties_property_type ON properties(property_type);
CREATE INDEX IF NOT EXISTS ix_properties_bedrooms ON properties(bedrooms);
CREATE INDEX IF NOT EXISTS ix_properties_price ON properties(price);

CREATE TABLE IF NOT EXISTS property_media (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    property_id UUID NOT NULL REFERENCES properties(id) ON DELETE CASCADE,
    media_type VARCHAR(30) NOT NULL DEFAULT 'IMAGE',
    file_url TEXT NOT NULL,
    caption VARCHAR(240),
    display_order INTEGER NOT NULL DEFAULT 0,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT chk_property_media_type CHECK (media_type IN ('IMAGE','VIDEO','FLOORPLAN','BROCHURE','PDF','VIRTUAL_TOUR'))
);

CREATE INDEX IF NOT EXISTS ix_property_media_property ON property_media(property_id, display_order);
