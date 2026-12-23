"""Validate existing receipts and enforce both sides of the append-only ledger."""
from django.db import migrations


INSTALL = """
LOCK TABLE violations_licensecustody, violations_licensecustodyevent
    IN SHARE ROW EXCLUSIVE MODE;

ALTER TABLE violations_licensecustody ADD CONSTRAINT custody_license_key_matches
CHECK (
    received_at IS NULL OR license_key COLLATE "C" = upper(regexp_replace(
        coalesce(nullif(corrected_license_number, ''), received_license_number)
            COLLATE "C", '[^A-Za-z0-9]', '', 'g'
    ))
);

-- 0041 already enforces at most one receive event per custody.
DO $$
BEGIN
    IF EXISTS (
        SELECT 1 FROM violations_licensecustody c
        WHERE (c.received_at IS NOT NULL) <> EXISTS (
            SELECT 1 FROM violations_licensecustodyevent e
            WHERE e.custody_id = c.id AND e.operation = 'receive'
        )
    ) THEN
        RAISE EXCEPTION 'Existing receipts and receive events disagree'
            USING ERRCODE = '23514';
    END IF;
END $$;

CREATE FUNCTION custody_check_receipt_event() RETURNS trigger
LANGUAGE plpgsql SET search_path FROM CURRENT AS $$
DECLARE
    target_id bigint;
BEGIN
    IF TG_ARGV[0] = 'event' THEN
        target_id := NEW.custody_id;
    ELSE
        target_id := NEW.id;
    END IF;
    -- Read the final row, not an intermediate NEW image queued at insert.
    IF EXISTS (
        SELECT 1 FROM violations_licensecustody c
        WHERE c.id = target_id AND (c.received_at IS NOT NULL) <> EXISTS (
            SELECT 1 FROM violations_licensecustodyevent e
            WHERE e.custody_id = c.id AND e.operation = 'receive'
        )
    ) THEN
        RAISE EXCEPTION 'Physical receipt and receive event must agree'
            USING ERRCODE = '23514', CONSTRAINT = 'custody_receipt_event_consistency';
    END IF;
    RETURN NULL;
END $$;

CREATE CONSTRAINT TRIGGER custody_receipt_requires_event
AFTER INSERT OR UPDATE OF received_at ON violations_licensecustody
DEFERRABLE INITIALLY DEFERRED FOR EACH ROW
EXECUTE FUNCTION custody_check_receipt_event('custody');

-- 0034 blocks event updates, deletes and truncation.
CREATE CONSTRAINT TRIGGER custody_event_requires_receipt
AFTER INSERT ON violations_licensecustodyevent
DEFERRABLE INITIALLY DEFERRED FOR EACH ROW WHEN (NEW.operation = 'receive')
EXECUTE FUNCTION custody_check_receipt_event('event');

ALTER TABLE violations_licensecustody
    ENABLE ALWAYS TRIGGER custody_receipt_requires_event;
ALTER TABLE violations_licensecustodyevent
    ENABLE ALWAYS TRIGGER custody_event_requires_receipt;
"""

REMOVE = """
DROP TRIGGER custody_event_requires_receipt ON violations_licensecustodyevent;
DROP TRIGGER custody_receipt_requires_event ON violations_licensecustody;
DROP FUNCTION custody_check_receipt_event();
ALTER TABLE violations_licensecustody DROP CONSTRAINT custody_license_key_matches;
"""


def install(apps, schema_editor):
    if schema_editor.connection.vendor == 'postgresql':
        schema_editor.execute(INSTALL)


def remove(apps, schema_editor):
    if schema_editor.connection.vendor == 'postgresql':
        schema_editor.execute(REMOVE)


class Migration(migrations.Migration):
    dependencies = [('violations', '0041_physical_receiving')]
    operations = [migrations.RunPython(install, remove)]
