CREATE TABLE batches (
    id uuid PRIMARY KEY,
    total_rows integer NOT NULL CHECK (total_rows BETWEEN 1 AND 50),
    created_at timestamptz NOT NULL DEFAULT now(),
    finished_at timestamptz
);

CREATE TABLE leads (
    id uuid PRIMARY KEY,
    fingerprint text NOT NULL UNIQUE CHECK (fingerprint ~ '^[0-9a-f]{64}$'),
    source text NOT NULL CHECK (source IN ('email','form','dm','transcript')),
    raw_text text NOT NULL CHECK (char_length(raw_text) BETWEEN 1 AND 4000),
    external_id text CHECK (char_length(external_id) <= 128),
    created_at timestamptz NOT NULL DEFAULT now(),
    finalized_at timestamptz,
    status text CHECK (status IN ('AUTO_QUALIFIED','NEEDS_REVIEW','APPROVED','REJECTED')),
    routing_reason text,
    version integer NOT NULL DEFAULT 1,
    initial jsonb,
    extracted jsonb,
    enrichment jsonb,
    processing_state text NOT NULL DEFAULT 'queued' CHECK (processing_state IN ('queued','running','complete')),
    interactive boolean NOT NULL DEFAULT false,
    next_eligible_at timestamptz NOT NULL DEFAULT now(),
    claim_token uuid,
    lease_until timestamptz,
    recovery_count integer NOT NULL DEFAULT 0,
    checkpoint jsonb,
    CHECK ((processing_state = 'complete') = (initial IS NOT NULL)),
    CHECK ((processing_state = 'running') = (claim_token IS NOT NULL AND lease_until IS NOT NULL))
);
CREATE INDEX leads_list ON leads (created_at DESC, id DESC) WHERE finalized_at IS NOT NULL;
CREATE INDEX leads_status_list ON leads (status, created_at DESC, id DESC) WHERE finalized_at IS NOT NULL;
CREATE INDEX leads_claim ON leads (processing_state, next_eligible_at, created_at)
    WHERE processing_state <> 'complete';

CREATE TABLE submissions (
    id uuid PRIMARY KEY,
    lead_id uuid REFERENCES leads(id),
    batch_id uuid REFERENCES batches(id),
    row_number integer,
    source text CHECK (source IN ('email','form','dm','transcript')),
    external_id text CHECK (char_length(external_id) <= 128),
    raw_text text CHECK (char_length(raw_text) <= 4000),
    state text NOT NULL CHECK (state IN ('queued','running','processed','duplicate','failed')),
    error_code text,
    received_at timestamptz NOT NULL DEFAULT now(),
    CHECK ((batch_id IS NULL) = (row_number IS NULL)),
    CHECK (lead_id IS NOT NULL OR state = 'failed'),
    UNIQUE (batch_id, row_number)
);
CREATE INDEX submissions_by_lead ON submissions (lead_id, received_at, id);

CREATE TABLE trace_events (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    lead_id uuid NOT NULL REFERENCES leads(id),
    submission_id uuid REFERENCES submissions(id),
    stage text NOT NULL,
    outcome text NOT NULL,
    started_at timestamptz NOT NULL,
    finished_at timestamptz NOT NULL,
    duration_ms double precision NOT NULL CHECK (duration_ms >= 0),
    details jsonb NOT NULL
);
CREATE INDEX trace_events_by_lead ON trace_events (lead_id, id);

CREATE TABLE webhook_settings (
    version integer PRIMARY KEY,
    enabled boolean NOT NULL,
    url text,
    destination_origin text,
    updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE webhook_deliveries (
    lead_id uuid PRIMARY KEY REFERENCES leads(id),
    event_id uuid NOT NULL UNIQUE,
    destination_version integer REFERENCES webhook_settings(version),
    payload jsonb NOT NULL,
    state text NOT NULL,
    attempts jsonb NOT NULL DEFAULT '[]'::jsonb,
    next_eligible_at timestamptz NOT NULL DEFAULT now(),
    lease_until timestamptz,
    claim_token uuid
);

CREATE TABLE provider_usage (
    provider text PRIMARY KEY,
    pacific_day date NOT NULL,
    reserved_requests integer NOT NULL DEFAULT 0 CHECK (reserved_requests >= 0),
    minute_reservations jsonb NOT NULL DEFAULT '[]'::jsonb,
    last_request_at timestamptz,
    cooldown_until timestamptz
);
