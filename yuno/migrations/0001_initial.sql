-- Times are integer milliseconds since the Unix epoch, UTC.

CREATE TABLE users (
    id               TEXT PRIMARY KEY,
    timezone         TEXT NOT NULL,
    last_message_seq INTEGER NOT NULL DEFAULT 0,
    created_at       INTEGER NOT NULL
) STRICT;

CREATE TABLE conversations (
    id                  TEXT PRIMARY KEY,
    user_id             TEXT NOT NULL REFERENCES users (id),
    generation_revision INTEGER NOT NULL DEFAULT 0,
    created_at          INTEGER NOT NULL,
    UNIQUE (id, user_id)
) STRICT;

-- One accepted user instruction. user_seq orders everything the user has said, across conversations.
CREATE TABLE messages (
    id                TEXT PRIMARY KEY,
    user_id           TEXT NOT NULL,
    conversation_id   TEXT NOT NULL,
    user_seq          INTEGER NOT NULL,
    client_request_id TEXT NOT NULL,
    payload_digest    TEXT NOT NULL,
    text              TEXT NOT NULL,
    is_private        INTEGER NOT NULL CHECK (is_private IN (0, 1)),
    status            TEXT NOT NULL DEFAULT 'pending' CHECK (status IN (
                          'pending', 'awaiting_clarification',
                          'acted', 'answered', 'replaced', 'abandoned')),
    replaced_by       TEXT REFERENCES messages (id),
    created_at        INTEGER NOT NULL,
    UNIQUE (user_id, user_seq),
    UNIQUE (conversation_id, client_request_id),
    UNIQUE (id, user_id),
    FOREIGN KEY (conversation_id, user_id) REFERENCES conversations (id, user_id),
    CHECK ((status = 'replaced') = (replaced_by IS NOT NULL))
) STRICT;

CREATE INDEX messages_open ON messages (conversation_id, user_seq)
    WHERE status IN ('pending', 'awaiting_clarification');

-- One effort to answer the open instructions of a conversation. A newer revision replaces it.
CREATE TABLE generations (
    id                 TEXT PRIMARY KEY,
    user_id            TEXT NOT NULL,
    conversation_id    TEXT NOT NULL,
    revision           INTEGER NOT NULL,
    trigger_message_id TEXT NOT NULL,
    status             TEXT NOT NULL DEFAULT 'active' CHECK (status IN (
                           'active', 'committed', 'superseded', 'stopped', 'failed')),
    commit_digest      TEXT,
    created_at         INTEGER NOT NULL,
    UNIQUE (conversation_id, revision),
    UNIQUE (id, user_id),
    FOREIGN KEY (conversation_id, user_id) REFERENCES conversations (id, user_id),
    FOREIGN KEY (trigger_message_id, user_id) REFERENCES messages (id, user_id),
    CHECK ((status = 'committed') = (commit_digest IS NOT NULL))
) STRICT;

CREATE UNIQUE INDEX one_active_generation ON generations (conversation_id) WHERE status = 'active';

-- The instructions a generation is responsible for, fixed when it starts.
CREATE TABLE generation_inputs (
    generation_id TEXT NOT NULL REFERENCES generations (id),
    message_id    TEXT NOT NULL REFERENCES messages (id),
    PRIMARY KEY (generation_id, message_id)
) STRICT, WITHOUT ROWID;

-- One model run for a generation. A retry is a new attempt, never a new instruction.
CREATE TABLE attempts (
    id            TEXT PRIMARY KEY,
    generation_id TEXT NOT NULL REFERENCES generations (id),
    number        INTEGER NOT NULL,
    status        TEXT NOT NULL DEFAULT 'running' CHECK (status IN (
                      'running', 'committed', 'superseded', 'stopped', 'failed')),
    error         TEXT,
    deadline_at   INTEGER NOT NULL,
    created_at    INTEGER NOT NULL,
    UNIQUE (generation_id, number)
) STRICT;

CREATE UNIQUE INDEX one_running_attempt ON attempts (generation_id) WHERE status = 'running';

-- Final replies only. Text streamed by an uncommitted generation never gets a row here.
CREATE TABLE responses (
    generation_id TEXT PRIMARY KEY REFERENCES generations (id),
    text          TEXT NOT NULL,
    created_at    INTEGER NOT NULL
) STRICT;

-- A reminder's identity. (origin_message_id, origin_ordinal) makes creating it idempotent.
CREATE TABLE actions (
    id                TEXT PRIMARY KEY,
    user_id           TEXT NOT NULL REFERENCES users (id),
    origin_message_id TEXT NOT NULL,
    origin_ordinal    INTEGER NOT NULL,
    status            TEXT NOT NULL DEFAULT 'scheduled' CHECK (status IN (
                          'scheduled', 'delivering', 'delivered', 'cancelled', 'failed')),
    current_revision  INTEGER NOT NULL DEFAULT 1,
    version           INTEGER NOT NULL DEFAULT 1,
    cancelled_by      TEXT REFERENCES messages (id),
    claim_id          TEXT,
    lease_until       INTEGER,
    claim_count       INTEGER NOT NULL DEFAULT 0,
    UNIQUE (origin_message_id, origin_ordinal),
    UNIQUE (id, user_id),
    FOREIGN KEY (origin_message_id, user_id) REFERENCES messages (id, user_id),
    FOREIGN KEY (id, current_revision) REFERENCES action_revisions (action_id, revision)
        DEFERRABLE INITIALLY DEFERRED,
    CHECK ((status = 'delivering') = (lease_until IS NOT NULL)),
    CHECK ((status = 'cancelled') = (cancelled_by IS NOT NULL))
) STRICT;

-- What the reminder says. A correction adds a row; earlier rows are the superseded revisions.
CREATE TABLE action_revisions (
    action_id         TEXT NOT NULL,
    revision          INTEGER NOT NULL,
    user_id           TEXT NOT NULL,
    title             TEXT NOT NULL,
    due_at            INTEGER NOT NULL,
    timezone          TEXT NOT NULL,
    source_message_id TEXT NOT NULL,
    generation_id     TEXT NOT NULL REFERENCES generations (id),
    PRIMARY KEY (action_id, revision),
    FOREIGN KEY (action_id, user_id) REFERENCES actions (id, user_id),
    FOREIGN KEY (source_message_id, user_id) REFERENCES messages (id, user_id)
) STRICT, WITHOUT ROWID;

-- Backstop for yuno.domain.ACTION_TRANSITIONS; a test keeps the two identical.
CREATE TRIGGER action_transition BEFORE UPDATE OF status ON actions
WHEN OLD.status <> NEW.status AND NOT (
    (OLD.status = 'scheduled'  AND NEW.status IN ('delivering', 'cancelled')) OR
    (OLD.status = 'delivering' AND NEW.status IN ('scheduled', 'delivered', 'failed'))
)
BEGIN
    SELECT RAISE(ABORT, 'invalid action transition');
END;

-- The durable in-app reminder. At most one per action revision.
CREATE TABLE notifications (
    action_id  TEXT NOT NULL,
    revision   INTEGER NOT NULL,
    user_id    TEXT NOT NULL,
    claim_id   TEXT NOT NULL,
    created_at INTEGER NOT NULL,
    PRIMARY KEY (action_id, revision),
    FOREIGN KEY (action_id, revision) REFERENCES action_revisions (action_id, revision),
    FOREIGN KEY (action_id, user_id) REFERENCES actions (id, user_id)
) STRICT, WITHOUT ROWID;

-- Versioned user facts. A deleted fact keeps a row without a value, so a late write can't restore it.
CREATE TABLE memory_facts (
    id                INTEGER PRIMARY KEY,
    user_id           TEXT NOT NULL,
    attribute         TEXT NOT NULL,
    topic             TEXT NOT NULL,
    status            TEXT NOT NULL CHECK (status IN ('current', 'superseded', 'deleted')),
    value             TEXT,
    quote             TEXT,
    source_message_id TEXT NOT NULL,
    generation_id     TEXT NOT NULL REFERENCES generations (id),
    created_at        INTEGER NOT NULL,
    FOREIGN KEY (source_message_id, user_id) REFERENCES messages (id, user_id),
    CHECK (status <> 'deleted' OR value IS NULL),
    CHECK (status <> 'current' OR value IS NOT NULL)
) STRICT;

CREATE UNIQUE INDEX one_latest_fact ON memory_facts (user_id, attribute, topic)
    WHERE status <> 'superseded';
