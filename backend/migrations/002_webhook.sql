ALTER TABLE webhook_deliveries ADD COLUMN attempt_started_at timestamptz;
ALTER TABLE webhook_deliveries ADD CONSTRAINT webhook_delivery_state CHECK (
    state IN ('NOT_CONFIGURED', 'PENDING', 'IN_PROGRESS', 'DELIVERED', 'FAILED', 'UNKNOWN', 'DESTINATION_CHANGED')
);
CREATE INDEX webhook_pending ON webhook_deliveries (next_eligible_at) WHERE state = 'PENDING';
CREATE INDEX webhook_expired ON webhook_deliveries (lease_until) WHERE state = 'IN_PROGRESS';
CREATE INDEX webhook_last_attempt ON webhook_deliveries (attempt_started_at DESC) WHERE attempt_started_at IS NOT NULL;
