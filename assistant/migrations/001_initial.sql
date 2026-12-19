CREATE TABLE users (
    user_id TEXT PRIMARY KEY,
    name TEXT,
    budget_aed INTEGER,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE accounts (
    name_key TEXT PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES users ON DELETE CASCADE,
    passcode_hash TEXT NOT NULL
);

CREATE TABLE preferences (
    user_id TEXT NOT NULL REFERENCES users ON DELETE CASCADE,
    preference TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (user_id, preference)
);

CREATE TABLE liked_listings (
    user_id TEXT NOT NULL REFERENCES users ON DELETE CASCADE,
    listing_id INTEGER NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (user_id, listing_id)
);

CREATE TABLE sessions (
    session_id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES users ON DELETE CASCADE,
    state JSONB NOT NULL DEFAULT '{}',
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE bookings (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES users ON DELETE CASCADE,
    listing_id INTEGER NOT NULL,
    starts_at TIMESTAMPTZ NOT NULL,
    budget_aed INTEGER,
    requirements TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    cancelled_at TIMESTAMPTZ
);

CREATE UNIQUE INDEX one_viewing_per_car_and_slot ON bookings (listing_id, starts_at) WHERE cancelled_at IS NULL;
CREATE UNIQUE INDEX one_viewing_per_user_and_slot ON bookings (user_id, starts_at) WHERE cancelled_at IS NULL;
