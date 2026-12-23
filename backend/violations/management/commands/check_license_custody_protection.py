"""Check installed custody protections and optionally probe DDL permissions."""
from django.core.management.base import BaseCommand, CommandError
from django.db import DatabaseError, connection, transaction

CUSTODY = 'violations_licensecustody'
EVENT = 'violations_licensecustodyevent'
BASE_TRIGGERS = {
    'license_custody_event_no_update_delete': EVENT,
    'license_custody_event_no_truncate': EVENT,
    'license_custody_no_delete': CUSTODY,
    'license_custody_guard': CUSTODY,
}
DEFERRED = {
    'custody_receipt_requires_event': CUSTODY,
    'custody_event_requires_receipt': EVENT,
}


class Command(BaseCommand):
    help = 'Check installed custody protections and probe trigger function creation.'

    def add_arguments(self, parser):
        parser.add_argument('--read-only', action='store_true',
                            help='Inspect migration history and catalogs using SELECT only. Skip DDL probes.')

    def handle(self, *args, **opts):
        if connection.vendor != 'postgresql':
            raise CommandError('PostgreSQL is required.')
        problems = []
        with connection.cursor() as cur:
            cur.execute("SELECT to_regclass('django_migrations'), to_regclass(%s), to_regclass(%s)",
                        [CUSTODY, EVENT])
            history, custody, event = cur.fetchone()
            applied = set()
            if history:
                cur.execute("SELECT name FROM django_migrations WHERE app = 'violations'")
                applied = {row[0] for row in cur}
            receipt = '0041_physical_receiving' in applied
            integrity = '0042_receipt_integrity' in applied
            for name, installed in [('0041', receipt), ('0042', integrity)]:
                self.stdout.write(f'{name}: {"applied" if installed else "pending"}')
            if integrity and not receipt:
                problems.append('0042 recorded without 0041')
            expected = {}
            if custody or event or '0034_license_custody' in applied or receipt or integrity:
                expected.update(BASE_TRIGGERS)
            if receipt:
                expected['physical_receipt_guard'] = CUSTODY
            if integrity:
                expected.update(DEFERRED)
            for name, table in expected.items():
                cur.execute("""
                    SELECT tgenabled, tgdeferrable, tginitdeferred, p.proname
                    FROM pg_trigger t JOIN pg_proc p ON p.oid = t.tgfoid
                    WHERE tgrelid = to_regclass(%s) AND tgname = %s AND NOT tgisinternal
                """, [table, name])
                row = cur.fetchone()
                valid = bool(row and row[0] == 'A')
                if valid and name in DEFERRED:
                    valid = row[1] and row[2] and row[3] == 'custody_check_receipt_event'
                if valid and name == 'physical_receipt_guard':
                    valid = row[3] == name
                self.stdout.write(f'  trigger {name}: {"present" if valid else "missing or invalid"}')
                if not valid:
                    problems.append(f'{name} missing, disabled or incorrectly configured')

            checks = ['custody_complete_receipt'] if receipt else []
            if integrity:
                checks.append('custody_license_key_matches')
            for name in checks:
                cur.execute("""
                    SELECT 1 FROM pg_constraint WHERE conrelid = to_regclass(%s)
                    AND conname = %s AND contype = 'c' AND convalidated
                """, [CUSTODY, name])
                if not cur.fetchone():
                    problems.append(f'{name} missing or unvalidated')
                else:
                    self.stdout.write(f'  check {name}: validated')
            if receipt:
                for name, table, column in [('custody_active_license_unique', CUSTODY, 'license_key'),
                                            ('custody_one_receipt', EVENT, 'custody_id')]:
                    cur.execute("""
                        SELECT 1 FROM pg_index i JOIN pg_attribute a
                        ON a.attrelid = i.indrelid AND a.attnum = i.indkey[0]
                        WHERE i.indrelid = to_regclass(%s) AND indexrelid = to_regclass(%s)
                        AND a.attname = %s AND indnkeyatts = 1 AND indpred IS NOT NULL
                        AND indisvalid AND indisready AND indisunique
                    """, [table, name, column])
                    if not cur.fetchone():
                        problems.append(f'{name} missing or invalid')
                    else:
                        self.stdout.write(f'  index {name}: valid')

        if not opts['read_only']:
            try:
                with transaction.atomic():
                    with connection.cursor() as cur:
                        cur.execute("""CREATE FUNCTION license_custody_preflight_probe() RETURNS trigger
                                       LANGUAGE plpgsql AS $f$ BEGIN RETURN NEW; END; $f$""")
                    transaction.set_rollback(True)
                self.stdout.write('trial function create: OK (rolled back)')
            except DatabaseError:
                problems.append('trial function create failed, check schema CREATE privileges')
        if problems:
            raise CommandError('Custody protection check failed: ' + ', '.join(problems))
        self.stdout.write(self.style.SUCCESS('Read-only verification OK.' if opts['read_only'] else 'Preflight OK.'))
