-- foreign_keys: off
-- Rebuilds `actions` (SQLite cannot alter a CHECK) and adds what the product needs to explain itself.

ALTER TABLE users ADD COLUMN cloud_enabled INTEGER NOT NULL DEFAULT 0 CHECK (cloud_enabled IN (0, 1));

-- 'controls' holds one user's direct UI operations, so they take their place in the same user_seq order.
ALTER TABLE conversations ADD COLUMN kind TEXT NOT NULL DEFAULT 'chat' CHECK (kind IN ('chat', 'controls'));
CREATE UNIQUE INDEX one_controls_conversation ON conversations (user_id) WHERE kind = 'controls';

-- What each model run cost and why it went where it did.
ALTER TABLE attempts ADD COLUMN provider TEXT;
ALTER TABLE attempts ADD COLUMN model TEXT;
ALTER TABLE attempts ADD COLUMN route_reason TEXT;
ALTER TABLE attempts ADD COLUMN first_token_ms INTEGER;
ALTER TABLE attempts ADD COLUMN latency_ms INTEGER;
ALTER TABLE attempts ADD COLUMN input_tokens INTEGER;
ALTER TABLE attempts ADD COLUMN output_tokens INTEGER;
CREATE INDEX attempts_running ON attempts (deadline_at) WHERE status = 'running';
CREATE INDEX generations_by_user ON generations (user_id, created_at);
CREATE INDEX generations_by_trigger ON generations (trigger_message_id);

DROP TRIGGER action_transition;

CREATE TABLE actions_new (
    id                TEXT PRIMARY KEY,
    user_id           TEXT NOT NULL REFERENCES users (id),
    origin_message_id TEXT NOT NULL,
    origin_ordinal    INTEGER NOT NULL,
    status            TEXT NOT NULL DEFAULT 'scheduled' CHECK (status IN (
                          'scheduled', 'delivering', 'delivered', 'completed', 'cancelled', 'failed')),
    current_revision  INTEGER NOT NULL DEFAULT 1,
    version           INTEGER NOT NULL DEFAULT 1,
    changed_by        TEXT NOT NULL REFERENCES messages (id),
    claim_id          TEXT,
    lease_until       INTEGER,
    claim_count       INTEGER NOT NULL DEFAULT 0,
    is_private        INTEGER NOT NULL DEFAULT 0 CHECK (is_private IN (0, 1)),
    updated_at        INTEGER NOT NULL,
    UNIQUE (origin_message_id, origin_ordinal),
    UNIQUE (id, user_id),
    FOREIGN KEY (origin_message_id, user_id) REFERENCES messages (id, user_id),
    FOREIGN KEY (id, current_revision) REFERENCES action_revisions (action_id, revision)
        DEFERRABLE INITIALLY DEFERRED,
    CHECK ((status = 'delivering') = (lease_until IS NOT NULL))
) STRICT;

INSERT INTO actions_new (id, user_id, origin_message_id, origin_ordinal, status, current_revision,
                         version, changed_by, claim_id, lease_until, claim_count, is_private, updated_at)
SELECT a.id, a.user_id, a.origin_message_id, a.origin_ordinal, a.status, a.current_revision,
       a.version, COALESCE(a.cancelled_by, r.source_message_id), a.claim_id, a.lease_until,
       a.claim_count, a.is_private, m.created_at
FROM actions a
JOIN action_revisions r ON r.action_id = a.id AND r.revision = a.current_revision
JOIN messages m ON m.id = COALESCE(a.cancelled_by, r.source_message_id);

DROP TABLE actions;
ALTER TABLE actions_new RENAME TO actions;
CREATE INDEX actions_by_user ON actions (user_id, status);

-- Backstop for yuno.domain.ACTION_TRANSITIONS; a test keeps the two identical.
CREATE TRIGGER action_transition BEFORE UPDATE OF status ON actions
WHEN OLD.status <> NEW.status AND NOT (
    (OLD.status = 'scheduled'  AND NEW.status IN ('delivering', 'cancelled', 'completed')) OR
    (OLD.status = 'delivering' AND NEW.status IN ('scheduled', 'delivered', 'failed')) OR
    (OLD.status = 'delivered'  AND NEW.status = 'completed') OR
    (OLD.status = 'failed'     AND NEW.status IN ('scheduled', 'cancelled'))
)
BEGIN
    SELECT RAISE(ABORT, 'invalid action transition');
END;

-- Audit trail. Triggers write it, so no code path can change a reminder without leaving a row.
CREATE TABLE action_events (
    action_id  TEXT NOT NULL REFERENCES actions (id),
    version    INTEGER NOT NULL,
    user_id    TEXT NOT NULL,
    status     TEXT NOT NULL,
    revision   INTEGER NOT NULL,
    changed_by TEXT NOT NULL,
    at         INTEGER NOT NULL,
    PRIMARY KEY (action_id, version)
) STRICT, WITHOUT ROWID;

INSERT INTO action_events SELECT id, version, user_id, status, current_revision, changed_by, updated_at FROM actions;

CREATE TRIGGER action_created AFTER INSERT ON actions
BEGIN
    INSERT INTO action_events VALUES
        (NEW.id, NEW.version, NEW.user_id, NEW.status, NEW.current_revision, NEW.changed_by, NEW.updated_at);
END;
CREATE TRIGGER action_changed AFTER UPDATE ON actions
BEGIN
    INSERT INTO action_events VALUES
        (NEW.id, NEW.version, NEW.user_id, NEW.status, NEW.current_revision, NEW.changed_by, NEW.updated_at);
END;
