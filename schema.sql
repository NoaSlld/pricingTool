BEGIN;
CREATE TABLE IF NOT EXISTS offers (
    id uuid PRIMARY KEY,
    code text NOT NULL,
    data jsonb NOT NULL,
    revision integer NOT NULL DEFAULT 1 CHECK (revision > 0),
    deleted boolean NOT NULL DEFAULT false
);
CREATE UNIQUE INDEX IF NOT EXISTS offers_active_code ON offers (lower(code)) WHERE NOT deleted;
CREATE TABLE IF NOT EXISTS offer_history (
    event_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    offer_id uuid NOT NULL REFERENCES offers(id),
    revision integer NOT NULL,
    action text NOT NULL,
    data jsonb NOT NULL,
    happened_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (offer_id, revision)
);
COMMIT;
