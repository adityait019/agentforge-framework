-- Long-term memory. {dimensions} is filled in from the embedding model you use.
-- No ANN index on purpose: every query is filtered to ONE user's rows, which is small, so an exact
-- scan is fast and always returns the true nearest neighbours (an HNSW index combined with a
-- per-user WHERE can return too few rows). Add one yourself if a single user holds >100k memories.
CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE agentforge_memories (
    id         uuid        PRIMARY KEY DEFAULT gen_random_uuid(),
    app_name   text        NOT NULL,
    user_id    text        NOT NULL,
    content    text        NOT NULL,
    metadata   jsonb       NOT NULL DEFAULT '{}'::jsonb,
    embedding  vector({dimensions}) NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX agentforge_memories_user ON agentforge_memories (app_name, user_id, created_at DESC);
