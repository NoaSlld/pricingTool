BEGIN;
CREATE TABLE IF NOT EXISTS workspace_data (
    kind text NOT NULL,
    id text NOT NULL,
    revision integer NOT NULL DEFAULT 1,
    data jsonb NOT NULL,
    PRIMARY KEY (kind, id)
);
CREATE TABLE IF NOT EXISTS workspace_history (
    event_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    kind text NOT NULL,
    id text NOT NULL,
    revision integer NOT NULL,
    data jsonb NOT NULL,
    recorded_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (kind,id,revision)
);
COMMIT;
