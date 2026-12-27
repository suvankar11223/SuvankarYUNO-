-- A response can contain information from any message in its generation, not only its trigger.
ALTER TABLE responses ADD COLUMN is_private INTEGER NOT NULL DEFAULT 0 CHECK (is_private IN (0, 1));
