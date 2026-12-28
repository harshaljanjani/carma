ALTER TABLE bookings
    ADD COLUMN decision TEXT CHECK (decision IN ('confirmed', 'declined')),
    ADD COLUMN reason TEXT,
    ADD COLUMN decided_at TIMESTAMPTZ,
    ADD COLUMN customer_told_at TIMESTAMPTZ;

CREATE INDEX viewings_to_decide ON bookings (starts_at) WHERE decision IS NULL AND cancelled_at IS NULL;
CREATE INDEX decisions_to_tell ON bookings (user_id) WHERE decision IS NOT NULL AND customer_told_at IS NULL;
