-- AgentOS A11 Client Requirements Stabilization
-- Property map coordinates.
-- Safe to run once per tenant; repeatable for constraints.
--
-- Existing properties without coordinates receive DEMO coordinates near
-- their searchable area. These are intentionally test/demo coordinates and
-- should be replaced with the listing's real coordinates before production.

UPDATE properties
SET
    latitude = COALESCE(
        latitude,
        CASE
            WHEN COALESCE(area,'') ILIKE '%JBR%'
                OR COALESCE(community,'') ILIKE '%Jumeirah Beach Residence%'
            THEN 25.0787000 + ((random() - 0.5) * 0.0040)

            WHEN COALESCE(area,'') ILIKE '%Downtown%'
            THEN 25.1972000 + ((random() - 0.5) * 0.0040)

            WHEN COALESCE(area,'') ILIKE '%Marina%'
            THEN 25.0800000 + ((random() - 0.5) * 0.0040)

            ELSE 25.2048000 + ((random() - 0.5) * 0.0200)
        END
    ),
    longitude = COALESCE(
        longitude,
        CASE
            WHEN COALESCE(area,'') ILIKE '%JBR%'
                OR COALESCE(community,'') ILIKE '%Jumeirah Beach Residence%'
            THEN 55.1338000 + ((random() - 0.5) * 0.0040)

            WHEN COALESCE(area,'') ILIKE '%Downtown%'
            THEN 55.2744000 + ((random() - 0.5) * 0.0040)

            WHEN COALESCE(area,'') ILIKE '%Marina%'
            THEN 55.1400000 + ((random() - 0.5) * 0.0040)

            ELSE 55.2708000 + ((random() - 0.5) * 0.0200)
        END
    )
WHERE
    latitude IS NULL
    OR longitude IS NULL;

ALTER TABLE properties
    DROP CONSTRAINT IF EXISTS chk_properties_latitude_range;

ALTER TABLE properties
    ADD CONSTRAINT chk_properties_latitude_range
    CHECK (latitude BETWEEN -90 AND 90);

ALTER TABLE properties
    DROP CONSTRAINT IF EXISTS chk_properties_longitude_range;

ALTER TABLE properties
    ADD CONSTRAINT chk_properties_longitude_range
    CHECK (longitude BETWEEN -180 AND 180);

ALTER TABLE properties
    ALTER COLUMN latitude SET NOT NULL;

ALTER TABLE properties
    ALTER COLUMN longitude SET NOT NULL;
