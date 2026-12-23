"""PostgreSQL regression coverage for the LIC-05 receipt invariants."""
from io import StringIO

from django.core.management import call_command, CommandError
from django.db import IntegrityError, connection, transaction
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from audit.models import AuditLog
from .custody import license_key
from .custody_models import LicenseCustody, LicenseCustodyEvent
from .test_license_receiving import ReceivingMixin, BaseRoleTestCase, ledger


@ledger.PG
class ReceiptIntegrityTests(ReceivingMixin, BaseRoleTestCase):
    def setUp(self):
        self.v = self.conf(lic='ab-123')
        self.key = f'v{self.v.pk}'
        self.c = LicenseCustody.objects.create(
            violation=self.v, original_violation_id=self.v.pk,
        )
        self.rows = LicenseCustody.objects.filter(pk=self.c.pk)

    def flush_checks(self):
        # Django TestCase wraps each test in a transaction. Force the commit
        # checks inside the savepoint so a rejected write can be inspected.
        with connection.cursor() as cur:
            cur.execute('SET CONSTRAINTS custody_receipt_requires_event, '
                        'custody_event_requires_receipt IMMEDIATE')
            cur.execute('SET CONSTRAINTS custody_receipt_requires_event, '
                        'custody_event_requires_receipt DEFERRED')

    def counts(self):
        return (self.c.events.count(),
                AuditLog.objects.filter(target_type='LicenseCustody', target_id=self.c.pk).count())

    def snapshot(self):
        return self.rows.values_list('received_at', 'received_by_id', 'received_license_number',
                                     'storage_reference', 'receiving_remarks').get()

    def test_legacy_and_missing_event(self):
        self.flush_checks()
        self.assertEqual(self.counts(), (0, 0))
        with self.assertRaises(IntegrityError) as error, transaction.atomic():
            self.rows.update(received_at=timezone.now(), received_by=self.staff,
                             received_license_number='ab-123', license_key='AB123',
                             storage_reference='A')
            self.assertTrue(self.rows.filter(received_at__isnull=False).exists())
            self.flush_checks()
        self.assertEqual(error.exception.__cause__.diag.constraint_name, 'custody_receipt_event_consistency')
        self.assertIsNone(self.rows.get().received_at)

    def test_event_without_receipt(self):
        with self.assertRaises(IntegrityError) as error, transaction.atomic():
            LicenseCustodyEvent.objects.create(custody=self.c, actor=self.staff,
                                               operation='receive', event_type='license_received')
            self.assertEqual(self.c.events.count(), 1)
            self.flush_checks()
        self.assertEqual(error.exception.__cause__.diag.constraint_name, 'custody_receipt_event_consistency')
        self.assertFalse(self.c.events.exists())

    def test_normalization_and_stale_key_rejected(self):
        self.assertEqual(self.receive(self.v).status_code, 200)
        self.flush_checks()
        for number, expected in [('a-B 123', 'AB123'), ('i.9_ßıé', 'I9')]:
            with self.subTest(number=number):
                self.assertEqual(license_key(number), expected)
                self.rows.update(corrected_license_number=number, license_key=expected)
                self.flush_checks()
        for change in [{'license_key': 'WRONG'}, {'corrected_license_number': 'NEW-123'}]:
            with self.assertRaises(IntegrityError) as error, transaction.atomic():
                self.rows.update(**change)
            self.assertEqual(error.exception.__cause__.diag.constraint_name, 'custody_license_key_matches')
        self.assertEqual(self.rows.get().license_key, 'I9')

    def test_correction_conflict_replay_and_original_receipt(self):
        review, request_id = self.review(self.v), ledger.rid()
        for replay in (False, True):
            result = self.receive(self.v, review=review, request_id=request_id)
            self.assertEqual(result.status_code, 200)
            self.assertEqual(bool(result.data.get('replayed')), replay)
        self.assertEqual(self.counts(), (1, 1))
        original = self.snapshot()
        self.assertEqual(original[1:], (self.staff.pk, 'ab-123', 'Locker A', 'Sealed'))
        other = self.conf('OTHER', lic='XY-456')
        self.assertEqual(self.receive(other, self.admin).status_code, 200)
        self.flush_checks()
        conflict = self.post(self.admin, self.key, 'correct', 1,
                             license_number='xy 456', reason='Conflict')
        self.assertEqual(conflict.status_code, 409)
        self.assertEqual(conflict.data['code'], 'duplicate_license')
        self.c.refresh_from_db()
        self.assertEqual((self.c.version, self.c.license_key, self.c.corrected_license_number),
                         (1, 'AB123', ''))
        self.assertEqual(self.snapshot(), original)
        self.assertEqual(self.counts(), (1, 1))

        correction_id = ledger.rid()
        for replay in (False, True):
            result = self.post(self.admin, self.key, 'correct', 1, request_id=correction_id,
                               license_number='cd-789', reason='Transcription')
            self.assertEqual(result.status_code, 200)
            self.assertEqual(bool(result.data.get('replayed')), replay)
        self.flush_checks()
        self.c.refresh_from_db()
        self.assertEqual((self.c.version, self.c.license_key), (2, 'CD789'))
        self.assertEqual(self.snapshot(), original)
        self.assertEqual(self.counts(), (2, 2))
        self.assertEqual(self.c.events.filter(operation='receive').count(), 1)
        event = self.c.events.get(operation='correct')
        self.assertEqual(event.actor, self.admin)
        self.assertEqual(event.details['before']['license_number'], 'ab-123')
        self.assertEqual(event.details['after']['license_number'], 'cd-789')
        self.assertEqual(self.ready(self.staff, self.key, 2).status_code, 200)
        self.assertEqual(self.post(self.admin, self.key, 'release', 3,
                                   **ledger.release_body()).status_code, 200)
        self.flush_checks()
        self.assertEqual(self.snapshot(), original)
        self.assertEqual(self.counts(), (4, 4))

    def test_read_only_verification(self):
        out = StringIO()
        with CaptureQueriesContext(connection) as queries:
            call_command('check_license_custody_protection', '--read-only', stdout=out)
        self.assertTrue(queries)
        self.assertTrue(all(q['sql'].strip().upper().startswith('SELECT') for q in queries))
        for name in ('physical_receipt_guard', 'custody_receipt_requires_event',
                     'custody_event_requires_receipt', 'custody_license_key_matches',
                     'custody_complete_receipt', 'custody_active_license_unique', 'custody_one_receipt'):
            self.assertIn(name, out.getvalue())

    def test_checker_detects_disabled_trigger(self):
        self.flush_checks()
        with self.assertRaisesMessage(CommandError, 'custody_event_requires_receipt'), transaction.atomic():
            with connection.cursor() as cur:
                cur.execute('ALTER TABLE violations_licensecustodyevent '
                            'DISABLE TRIGGER custody_event_requires_receipt')
            call_command('check_license_custody_protection', '--read-only', stdout=StringIO())
