CREATE TABLE turns (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    session_id TEXT NOT NULL REFERENCES sessions ON DELETE CASCADE,
    at TIMESTAMPTZ NOT NULL DEFAULT now(),
    release TEXT NOT NULL,
    intent TEXT NOT NULL,
    degraded BOOLEAN NOT NULL,
    dropped TEXT[] NOT NULL,
    first_text_ms INTEGER NOT NULL,
    total_ms INTEGER NOT NULL,
    model_calls INTEGER NOT NULL,
    prompt_tokens INTEGER NOT NULL,
    cached_tokens INTEGER NOT NULL,
    written_tokens INTEGER NOT NULL,
    helpful BOOLEAN
);

CREATE INDEX turns_by_time ON turns (at);
