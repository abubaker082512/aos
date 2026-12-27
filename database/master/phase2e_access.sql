ALTER TABLE platform_tenants
ADD COLUMN IF NOT EXISTS user_limit_override INTEGER;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1
        FROM pg_constraint
        WHERE conname = 'chk_platform_tenants_user_limit_override'
    ) THEN
        ALTER TABLE platform_tenants
        ADD CONSTRAINT chk_platform_tenants_user_limit_override
        CHECK (user_limit_override IS NULL OR user_limit_override >= 1);
    END IF;
END $$;
