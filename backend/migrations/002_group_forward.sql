-- Group forwarding & station sign-off subsystem (Solo-BingwuYear-11 variant).
-- The in-process ledger is the default execution path and needs no database;
-- these tables provide the durable fallback used by src/groupforward/sql_store.py.

CREATE TABLE IF NOT EXISTS gf_cases (
    case_id text PRIMARY KEY,
    name text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);

-- Immutable original manuscripts ("原稿仍可回读"). Payload is never updated.
CREATE TABLE IF NOT EXISTS gf_originals (
    draft_id text PRIMARY KEY,
    case_id text NOT NULL REFERENCES gf_cases(case_id),
    station_id text NOT NULL,
    checksum char(64) NOT NULL,
    payload jsonb NOT NULL CHECK (jsonb_typeof(payload) = 'object'),
    created_at timestamptz NOT NULL DEFAULT now()
);

-- Signed groupings, including withdrawn receipts/groups: withdrawal never
-- deletes a row because withdrawn groupings still count as seen history.
CREATE TABLE IF NOT EXISTS gf_receipts (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    case_id text REFERENCES gf_cases(case_id),
    station_id text NOT NULL,
    receipt_id text NOT NULL,
    seq integer NOT NULL CHECK (seq >= 0),
    withdrawn boolean NOT NULL DEFAULT false,
    withdrawn_group_ids jsonb NOT NULL DEFAULT '[]'::jsonb CHECK (jsonb_typeof(withdrawn_group_ids) = 'array'),
    actor text,
    payload jsonb NOT NULL CHECK (jsonb_typeof(payload) = 'object'),
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (station_id, receipt_id)
);

CREATE INDEX IF NOT EXISTS gf_receipts_station_order ON gf_receipts (station_id, seq, receipt_id);

CREATE TABLE IF NOT EXISTS gf_journal (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    seq bigint NOT NULL UNIQUE,
    action text NOT NULL,
    resource text NOT NULL,
    details jsonb NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);

-- Idempotency-Key replay records: same key + same fingerprint replays the first
-- response; same key + different fingerprint is rejected by the service.
CREATE TABLE IF NOT EXISTS gf_idempotency (
    idempotency_key text PRIMARY KEY,
    fingerprint char(64) NOT NULL,
    response jsonb NOT NULL CHECK (jsonb_typeof(response) = 'object'),
    created_at timestamptz NOT NULL DEFAULT now()
);
