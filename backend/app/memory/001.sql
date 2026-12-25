CREATE TABLE rp7.runs (
 id uuid PRIMARY KEY, scope text NOT NULL, commit_sha text NOT NULL,
 status text NOT NULL, sandbox boolean NOT NULL, attempts int NOT NULL DEFAULT 0,
 started_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now(),
 finished_at timestamptz, error_code text, recalled int NOT NULL DEFAULT 0,
 revision integer NOT NULL DEFAULT 0
);
CREATE INDEX runs_recent ON rp7.runs(started_at DESC,id);
CREATE INDEX runs_scope ON rp7.runs(scope,started_at DESC);
CREATE TABLE rp7.events (
 run_id uuid REFERENCES rp7.runs ON DELETE CASCADE, seq integer NOT NULL,
 agent text NOT NULL, attempt integer NOT NULL, outcome text NOT NULL,
 execution jsonb NOT NULL, recorded_at timestamptz NOT NULL DEFAULT now(),
 PRIMARY KEY(run_id,seq)
);
CREATE TABLE rp7.lessons (
 run_id uuid PRIMARY KEY REFERENCES rp7.runs ON DELETE CASCADE,
 scope text NOT NULL, terms text[] NOT NULL, paths text[] NOT NULL,
 created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX lesson_scope ON rp7.lessons(scope,created_at DESC);
CREATE INDEX lesson_terms ON rp7.lessons USING gin(terms);
