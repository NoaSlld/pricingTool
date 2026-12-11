BEGIN;
CREATE TABLE IF NOT EXISTS customer_profiles (
    id uuid PRIMARY KEY,
    data jsonb NOT NULL,
    revision integer NOT NULL DEFAULT 1 CHECK (revision > 0)
);
COMMIT;
