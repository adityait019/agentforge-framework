-- Sessions, their events, the audit log, background jobs, and bookkeeping.

CREATE TABLE agentforge_meta (
    key   text PRIMARY KEY,
    value jsonb NOT NULL
);

CREATE TABLE agentforge_sessions (
    app_name   text        NOT NULL,
    user_id    text        NOT NULL,
    session_id text        NOT NULL,
    state      jsonb       NOT NULL DEFAULT '{}'::jsonb,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (app_name, user_id, session_id)
);
CREATE INDEX agentforge_sessions_recent ON agentforge_sessions (app_name, user_id, updated_at DESC);

-- One row per event. (session, seq) is the primary key: two runs that try to append the same
-- position collide, which is how concurrent writers are detected.
CREATE TABLE agentforge_events (
    app_name   text        NOT NULL,
    user_id    text        NOT NULL,
    session_id text        NOT NULL,
    seq        integer     NOT NULL,
    event_id   text        NOT NULL,
    kind       text        NOT NULL,
    author     text        NOT NULL,
    event      jsonb       NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (app_name, user_id, session_id, seq),
    FOREIGN KEY (app_name, user_id, session_id)
        REFERENCES agentforge_sessions (app_name, user_id, session_id) ON DELETE CASCADE
);
CREATE INDEX agentforge_events_kind ON agentforge_events (kind, created_at);

-- Append-only record of decisions. Lengths and hashes, never conversation text.
CREATE TABLE agentforge_audit_log (
    id         bigserial   PRIMARY KEY,
    ts         timestamptz NOT NULL,
    app_name   text        NOT NULL,
    user_id    text        NOT NULL,
    session_id text        NOT NULL,
    agent      text        NOT NULL,
    kind       text        NOT NULL,
    event_id   text        NOT NULL,
    summary    jsonb       NOT NULL
);
CREATE INDEX agentforge_audit_user    ON agentforge_audit_log (user_id, ts);
CREATE INDEX agentforge_audit_session ON agentforge_audit_log (app_name, session_id, id);
CREATE INDEX agentforge_audit_kind    ON agentforge_audit_log (kind, ts);

CREATE FUNCTION agentforge_audit_immutable() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'agentforge_audit_log is append-only (% is not allowed)', TG_OP;
END $$;
CREATE TRIGGER agentforge_audit_no_change BEFORE UPDATE OR DELETE ON agentforge_audit_log
    FOR EACH ROW EXECUTE FUNCTION agentforge_audit_immutable();
CREATE TRIGGER agentforge_audit_no_truncate BEFORE TRUNCATE ON agentforge_audit_log
    FOR EACH STATEMENT EXECUTE FUNCTION agentforge_audit_immutable();

-- Background jobs. `worker_id` + `lease_until` say which process owns a running job.
CREATE TABLE agentforge_jobs (
    job_id      text        PRIMARY KEY,
    app_name    text        NOT NULL,
    user_id     text        NOT NULL,
    session_id  text        NOT NULL,
    task        text        NOT NULL,
    arguments   jsonb       NOT NULL DEFAULT '{}'::jsonb,
    status      text        NOT NULL,
    result_text text,
    error       text,
    attempts    integer     NOT NULL DEFAULT 0,
    worker_id   text,
    lease_until timestamptz,
    created_at  timestamptz NOT NULL,
    started_at  timestamptz,
    finished_at timestamptz
);
CREATE INDEX agentforge_jobs_orphans ON agentforge_jobs (lease_until) WHERE status IN ('queued', 'running');
CREATE INDEX agentforge_jobs_user    ON agentforge_jobs (user_id, created_at DESC);
