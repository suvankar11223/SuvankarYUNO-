-- Migrations 2 and 3 gave existing reminders, facts and replies the label "not private", even when a
-- private message had produced them. Work the label out again from what each generation was given.
-- The temporary table goes away with the connection.
CREATE TEMP TABLE private_generations AS
SELECT i.generation_id AS id FROM generation_inputs i JOIN messages m ON m.id = i.message_id WHERE m.is_private = 1
UNION
SELECT g.id FROM generations g JOIN messages m ON m.id = g.trigger_message_id
JOIN conversations c ON c.id = g.conversation_id WHERE m.is_private = 1 AND c.kind = 'chat';

UPDATE responses SET is_private = 1 WHERE generation_id IN (SELECT id FROM private_generations);
UPDATE memory_facts SET is_private = 1 WHERE generation_id IN (SELECT id FROM private_generations);
-- Labels only ever tighten. The audit trigger needs a new version for every update.
UPDATE actions SET is_private = 1, version = version + 1
WHERE is_private = 0 AND id IN (
    SELECT action_id FROM action_revisions WHERE generation_id IN (SELECT id FROM private_generations)
);
