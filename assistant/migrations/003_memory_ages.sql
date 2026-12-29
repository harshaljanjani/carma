ALTER TABLE users ADD COLUMN budget_at TIMESTAMPTZ;
UPDATE users SET budget_at = now() WHERE budget_aed IS NOT NULL;
ALTER TABLE preferences RENAME COLUMN created_at TO last_said_at;
