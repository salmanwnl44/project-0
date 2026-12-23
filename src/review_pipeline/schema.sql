CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE IF NOT EXISTS review_revision (
    revision text PRIMARY KEY,
    source_id text NOT NULL,
    email_id text NOT NULL,
    extraction_revision text NOT NULL,
    embedding_model text NOT NULL,
    page_count integer NOT NULL CHECK (page_count > 0),
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (source_id, revision)
);

CREATE TABLE IF NOT EXISTS review_page (
    revision text NOT NULL REFERENCES review_revision(revision),
    number integer NOT NULL CHECK (number > 0),
    render_sha256 text NOT NULL,
    details jsonb NOT NULL,
    PRIMARY KEY (revision, number)
);

CREATE TABLE IF NOT EXISTS review_unit (
    revision text NOT NULL REFERENCES review_revision(revision),
    id text NOT NULL,
    kind text NOT NULL,
    page integer,
    text_content text NOT NULL,
    details jsonb NOT NULL,
    PRIMARY KEY (revision, id),
    FOREIGN KEY (revision, page) REFERENCES review_page(revision, number)
);

CREATE TABLE IF NOT EXISTS review_chunk (
    revision text NOT NULL,
    id text NOT NULL,
    text_content text NOT NULL,
    terms tsvector GENERATED ALWAYS AS (to_tsvector('simple', text_content)) STORED,
    embedding vector(384) NOT NULL,
    PRIMARY KEY (revision, id),
    FOREIGN KEY (revision, id) REFERENCES review_unit(revision, id)
);
CREATE INDEX IF NOT EXISTS review_chunk_terms ON review_chunk USING gin (terms);

CREATE TABLE IF NOT EXISTS review_active (
    source_id text PRIMARY KEY,
    revision text NOT NULL,
    FOREIGN KEY (source_id, revision) REFERENCES review_revision(source_id, revision)
);

CREATE TABLE IF NOT EXISTS review_answer (
    id text PRIMARY KEY,
    revision text NOT NULL REFERENCES review_revision(revision),
    question text NOT NULL,
    result jsonb NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS review_fact (
    revision text NOT NULL,
    unit_id text NOT NULL,
    ordinal integer NOT NULL CHECK (ordinal >= 0),
    scope text,
    period text,
    value numeric NOT NULL,
    measure text NOT NULL,
    raw text NOT NULL,
    PRIMARY KEY (revision, unit_id, ordinal),
    FOREIGN KEY (revision, unit_id) REFERENCES review_unit(revision, id)
);
CREATE INDEX IF NOT EXISTS review_fact_context ON review_fact (revision, scope, period);
