"""PAY-02 exercises the internal service and existing application boundaries."""
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from decimal import Decimal
from threading import Barrier
from types import SimpleNamespace
from unittest import mock, skipUnless
from uuid import uuid4

from django.contrib.auth.models import AnonymousUser
from django.db import DatabaseError, IntegrityError, connection, connections, transaction
from django.db.models.deletion import ProtectedError
from django.test import TransactionTestCase
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied, ValidationError

from accounts.models import CustomUser
from audit.models import AuditLog
from database_management.archive_utils import get_archive_preview, run_archive
from database_management.models import ArchivedViolation
from notifications.models import Notification
from .acknowledgments import PaymentConflict, generate_acknowledgment, inspect_acknowledgment
from .custody import is_paid
from .models import (
    AcknowledgmentRequest, Assessment, PaymentAcknowledgment, TreasuryPersonnel, Violation,
)
from .serializers import AssessmentSerializer, ViolationDetailSerializer
from .test_assessment_payment import PaymentBase, walk_in_payload


class AcknowledgmentTests(PaymentBase):
    def setUp(self):
        self.v = self.processing_violation()
        self.url = f'/api/violations/{self.v.pk}/'
        self.claim(self.v)
        self.key = uuid4()

    def claim(self, v):
        res = self.as_user(self.staff).patch(
            f'/api/violations/{v.pk}/', {'status': 'processing'}, format='json')
        self.assertEqual(res.status_code, 200)
        v.refresh_from_db()
        self.assertEqual(v.locked_by_id, self.staff.pk)

    def issue(self, **changes):
        args = dict(actor=self.staff, violation_id=self.v.pk, expected_updated_at=self.v.updated_at,
                    or_number='  Test-123  ', request_id=self.key)
        return generate_acknowledgment(**{**args, **changes})

    def test_issue_manila_snapshot_and_audit(self):
        person = TreasuryPersonnel.objects.create(full_name='Receiver', position='Cashier')
        doc = self.issue(received_by_personnel=person.pk)
        self.assertEqual(doc.treasury_name_snapshot, person.full_name)
        self.assertEqual(doc.generator_name_snapshot, self.staff.full_name)
        self.assertEqual(doc.generated_by_id, self.staff.pk)
        self.assertEqual(doc.original_violation_id, self.v.pk)
        self.assertEqual(doc.or_number, 'Test-123')
        self.assertTrue(timezone.is_aware(doc.generated_at))
        data = inspect_acknowledgment(actor=self.admin, violation_id=self.v.pk, reference=doc.reference)
        self.assertTrue(data['generated_at'].endswith('+08:00'))
        self.assertEqual(data['received_by'], '')
        self.assertEqual(data['motorist_name'], self.v.violator_name)
        self.assertEqual(data['plate_number'], self.v.plate_number)
        event = AuditLog.objects.get(module='Payment Acknowledgment')
        self.assertEqual(event.details['event'], 'ACKNOWLEDGMENT_GENERATED')
        self.assertNotIn(doc.or_number, str(event.details))
        self.assertNotIn(doc.motorist_name, str(event.details))

    def test_unauthorized(self):
        for user in (AnonymousUser(), self.enforcer_a):
            with self.assertRaises(PermissionDenied):
                self.issue(actor=user)
            with self.assertRaises(PermissionDenied):
                inspect_acknowledgment(actor=user, violation_id=self.v.pk, reference=uuid4())
        CustomUser.objects.filter(pk=self.staff.pk).update(is_active=False)
        with self.assertRaises(PermissionDenied):
            self.issue()

    def test_claim_required_and_no_admin_override(self):
        with self.assertRaises(PaymentConflict):
            self.issue(actor=self.admin)
        unclaimed = self.processing_violation('OTHER')
        with self.assertRaises(PaymentConflict):
            self.issue(violation_id=unclaimed.pk, expected_updated_at=unclaimed.updated_at)

    def test_pending_rejected(self):
        with self.assertRaises(PaymentConflict):
            self.issue(violation_id=self.other_ovr.pk, expected_updated_at=self.other_ovr.updated_at)

    def test_existing_paid_unchanged(self):
        self.assertEqual(self.confirm(self.v).status_code, 200)
        self.v.refresh_from_db()
        before = Assessment.objects.values().get(violation=self.v)
        with self.assertRaises(PaymentConflict):
            self.issue()
        self.assertEqual(Assessment.objects.values().get(violation=self.v), before)
        self.assertFalse(PaymentAcknowledgment.objects.exists())

    def test_receipt_required(self):
        for value in [None, ' ', '', 42, 'x' * 51, 'x\ny']:
            with self.assertRaises(ValidationError):
                self.issue(or_number=value)

    def test_invalid_personnel(self):
        inactive = TreasuryPersonnel.objects.create(full_name='Inactive', is_active=False)
        for pk in [inactive.pk, 'bad', True, -1, 999999, 10**30]:
            with self.assertRaises(ValidationError):
                self.issue(received_by_personnel=pk)

    def test_server_snapshot_wins(self):
        Violation.objects.filter(pk=self.v.pk).update(penalty_amount=1)
        self.assertEqual(self.issue(amount_received='500.00').amount_received, Decimal('500.00'))

    def test_imported_uses_ticket_total(self):
        Violation.objects.filter(pk=self.v.pk).update(source='imported', penalty_amount=123)
        self.assertEqual(self.issue().amount_received, Decimal('123.00'))

    def test_inexact_or_invalid_amount(self):
        for value in ['499.99', '500.01', '500.001', 'NaN', True, 0]:
            with self.assertRaises(ValidationError):
                self.issue(amount_received=value)
        self.v.items.update(penalty_amount_snapshot=0)
        with self.assertRaises(ValidationError):
            self.issue()

    def test_walk_in(self):
        body = walk_in_payload(status='processing', violation_type_ids=[self.vtype.pk])
        res = self.as_user(self.staff).post('/api/violations/create/', body, format='json')
        self.assertEqual(res.status_code, 201)
        self.v = Violation.objects.get(pk=res.data['id'])
        self.assertEqual(self.issue().ovr_number, '')

    def test_identical_retry_and_new_key_reuse(self):
        first = self.issue()
        second = self.issue()
        third = self.issue(request_id=uuid4())
        self.assertEqual(first.pk, second.pk)
        self.assertEqual(first.reference, third.reference)
        self.assertEqual(first.generated_at, third.generated_at)
        self.assertEqual(AcknowledgmentRequest.objects.count(), 2)
        self.assertEqual(AuditLog.objects.filter(module='Payment Acknowledgment').count(), 1)

    def test_conflicting_key(self):
        self.issue()
        with self.assertRaises(PaymentConflict):
            self.issue(or_number='different')
        self.assertEqual(PaymentAcknowledgment.objects.count(), 1)

    def test_shared_or_independent_references(self):
        first = self.issue()
        self.v = self.processing_violation('SECOND')
        self.claim(self.v)
        with self.assertRaises(PaymentConflict):
            self.issue()
        self.assertNotEqual(first.reference, self.issue(request_id=uuid4()).reference)

    def test_revision_keeps_history_and_prevents_revival(self):
        old = self.issue()
        new = self.issue(or_number='Test-2', request_id=uuid4(), expected_revision=1)
        old.refresh_from_db()
        self.assertIsNotNone(old.invalidated_at)
        self.assertEqual(new.revision, 2)
        self.assertNotEqual(new.reference, old.reference)
        self.assertNotEqual(new.fingerprint, old.fingerprint)
        self.assertEqual(AuditLog.objects.filter(module='Payment Acknowledgment').count(), 3)
        data = inspect_acknowledgment(actor=self.staff, violation_id=self.v.pk, reference=old.reference)
        self.assertEqual(data['or_number'], 'Test-123')
        with self.assertRaises(PaymentConflict):
            self.issue()

    def test_edit_invalidates_and_stale_generation_refused(self):
        old = self.issue()
        res = self.as_user(self.staff).patch(self.url, {'plate_number': 'UPDATED'}, format='json')
        self.assertEqual(res.status_code, 200)
        old.refresh_from_db()
        self.assertIsNotNone(old.invalidated_at)
        with self.assertRaises(PaymentConflict):
            self.issue(request_id=uuid4())
        self.v.refresh_from_db()
        self.assertEqual(self.issue(request_id=uuid4()).revision, 2)

    def test_rollback_of_replacement(self):
        old = self.issue()
        with mock.patch('violations.acknowledgments.log_action', side_effect=[None, RuntimeError()]):
            with self.assertRaises(RuntimeError):
                self.issue(request_id=uuid4(), or_number='New', expected_revision=1)
        old.refresh_from_db()
        self.assertIsNone(old.invalidated_at)
        self.assertEqual(PaymentAcknowledgment.objects.count(), 1)
        self.assertEqual(AcknowledgmentRequest.objects.count(), 1)

    def test_no_settlement_or_print_or_custody_effect(self):
        before = Assessment.objects.values().get(violation=self.v)
        stats = '/api/reports/collection/'
        client = self.as_user(self.staff)
        totals = client.get(stats)
        self.assertEqual(totals.status_code, 200)
        self.issue()
        self.issue(or_number='Corrected', request_id=uuid4(), expected_revision=1)
        self.v.refresh_from_db()
        self.assertEqual(self.v.status, 'processing')
        self.assertFalse(is_paid(SimpleNamespace(violation=self.v)))
        self.assertFalse(self.v.is_printed)
        self.assertEqual(client.get(stats).data, totals.data)
        self.assertEqual(Assessment.objects.values().get(violation=self.v), before)
        self.assertFalse(Notification.objects.filter(notif_type='violation_paid').exists())
        self.assertFalse(AuditLog.objects.filter(module='Payment').exists())
        self.assertEqual(client.patch(f'/api/violations/tickets/{self.v.pk}/mark-printed/').status_code, 409)

    def test_stale_document_replacement_is_rejected(self):
        original = self.issue()
        with self.assertRaises(PaymentConflict):
            self.issue(request_id=uuid4(), or_number='Changed', expected_revision=0)
        original.refresh_from_db()
        self.assertIsNone(original.invalidated_at)

    def test_claim_survives_assess_and_releases_on_pending(self):
        self.assertEqual(self.as_user(self.staff).put(
            self.url + 'assess/', {'status': 'processing'}, format='json').status_code, 200)
        self.v.refresh_from_db()
        doc = self.issue()
        self.assertEqual(self.as_user(self.staff).patch(
            self.url + 'assess/', {'status': 'pending'}, format='json').status_code, 200)
        self.v.refresh_from_db()
        doc.refresh_from_db()
        self.assertIsNone(self.v.locked_by_id)
        self.assertIsNotNone(doc.invalidated_at)

    def test_owner_can_confirm_without_document(self):
        self.assertEqual(self.confirm(self.v).status_code, 200)
        self.v.refresh_from_db()
        self.assertEqual(self.v.status, 'paid')
        self.assertIsNone(self.v.locked_by_id)

    def test_history_protected(self):
        doc = self.issue()
        for delete in [doc.delete, PaymentAcknowledgment.objects.all().delete]:
            with self.assertRaises(ValueError):
                delete()
        with self.assertRaises(ProtectedError):
            self.v.delete()
        self.assertEqual(self.as_user(self.staff).delete(self.url).status_code, 409)
        doc.or_number = 'changed'
        with self.assertRaises(ValueError):
            doc.save()
        with self.assertRaises(DatabaseError), transaction.atomic():
            PaymentAcknowledgment._base_manager.filter(pk=doc.pk).update(or_number='changed')

    def test_constraints(self):
        doc = self.issue()
        fields = {f.attname: getattr(doc, f.attname) for f in doc._meta.fields if not f.primary_key}
        now = timezone.now()
        for invalid in [
            {'reference': doc.reference}, {'revision': 1}, {'violation_id': None},
            {'amount_received': 0}, {'verified_by_id': self.staff.pk},
            {'consumed_at': now}, {'invalidated_at': None, 'invalidation_reason': ''},
            {'invalidation_reason': ''}, {'original_violation_id': self.v.pk + 1},
        ]:
            values = dict(fields, reference=uuid4(), revision=2,
                          invalidated_at=now + timedelta(seconds=30), invalidation_reason='test')
            with self.subTest(fields=list(invalid)), self.assertRaises(IntegrityError), transaction.atomic():
                PaymentAcknowledgment.objects.create(**{**values, **invalid})

    def test_legacy_confirmation_and_archival_hold(self):
        doc = self.issue()
        self.issue(or_number='Test-2', request_id=uuid4(), expected_revision=1)
        self.assertEqual(self.confirm(self.v).status_code, 200)
        doc.refresh_from_db()
        self.assertIsNotNone(doc.invalidated_at)
        self.assertIsNone(doc.consumed_at)
        other = self._make_violation(self.enforcer_a, 'SETTLED', status='paid')
        documents = PaymentAcknowledgment.objects.order_by('pk').values()
        requests = AcknowledgmentRequest.objects.order_by('pk').values()
        history = list(documents)
        keys = list(requests)
        self.assertEqual(len(history), 2)
        self.assertEqual(len(keys), 2)
        client = self.as_user(self.admin)
        preview = client.get('/api/database/archive/overview/').data
        self.assertEqual(preview['acknowledgment_hold_count'], 1)
        self.assertEqual(sum(y['acknowledgment_hold'] for y in preview['year_breakdown']), 1)
        self.assertEqual(preview['eligible_count'], 1)
        result = client.post('/api/database/archive/execute/')
        self.assertEqual(result.status_code, 201)
        self.assertEqual(result.data['acknowledgment_hold_count'], 1)
        self.assertEqual(result.data['archived_count'], 1)
        self.assertFalse(Violation.objects.filter(pk=other.pk).exists())
        self.assertTrue(Violation.objects.filter(pk=self.v.pk, status='paid').exists())
        self.assertEqual(ArchivedViolation.objects.get().original_violation_id, other.pk)
        self.assertEqual(list(documents.all()), history)
        self.assertEqual(list(requests.all()), keys)

    def test_all_held_archive_is_successful_noop(self):
        doc = self.issue()
        self.assertEqual(self.confirm(self.v).status_code, 200)
        preview = get_archive_preview()
        self.assertEqual(preview['eligible_count'], 0)
        self.assertEqual(preview['acknowledgment_hold_count'], 1)
        batch = run_archive(self.admin)
        self.assertEqual(batch.status, batch.Status.SUCCESS)
        self.assertEqual(batch.archived_count, 0)
        self.assertEqual(batch.acknowledgment_hold_count, 1)
        self.assertFalse(ArchivedViolation.objects.exists())
        doc.refresh_from_db()
        self.assertEqual(doc.violation_id, self.v.pk)
        self.assertTrue(Violation.objects.filter(pk=self.v.pk).exists())

    def test_unrelated_archive_unchanged(self):
        self.issue()
        other = self._make_violation(self.enforcer_a, 'DONE', status='paid')
        preview = get_archive_preview()
        self.assertEqual(preview['acknowledgment_hold_count'], 0)
        # The base fixture also supplies a pending ticket.
        self.assertEqual(preview['in_progress_count'], 2)
        self.assertEqual(preview['eligible_count'], 1)
        batch = run_archive(self.admin)
        self.assertEqual(batch.acknowledgment_hold_count, 0)
        self.assertEqual(batch.skipped_in_progress_count, 2)
        self.assertEqual(batch.archived_count, 1)
        self.assertTrue(ArchivedViolation.objects.filter(original_violation_id=other.pk).exists())
        self.assertTrue(Violation.objects.filter(pk=self.v.pk).exists())

    def test_owner_enforced_across_mutation_paths(self):
        client = self.as_user(self.admin)
        for method in [client.put, client.patch]:
            for path in ['', 'assess/']:
                data = {'status': 'processing'}
                if method == client.put and not path:
                    data = walk_in_payload(status='processing', ovr_number='OTHER', violation_type_ids=[self.vtype.pk])
                self.assertEqual(method(self.url + path, data, format='json').status_code, 409)
        self.assertEqual(client.patch(self.url + 'assessment/', {'notes': 'changed'}, format='json').status_code, 409)
        self.assertEqual(self.confirm(self.v, user=self.admin).status_code, 409)
        self.v.refresh_from_db()
        self.assertEqual(self.v.locked_by, self.staff)

    def test_stale_serializer_cannot_undo_payment(self):
        context = {'request': SimpleNamespace(user=self.staff)}
        for cls in (AssessmentSerializer, ViolationDetailSerializer):
            serializer = cls(self.v, data={'status': 'processing'}, partial=True, context=context)
            serializer.is_valid(raise_exception=True)
            if cls is AssessmentSerializer:
                self.assertEqual(self.confirm(self.v).status_code, 200)
            with self.assertRaises(PaymentConflict):
                serializer.save()
        self.v.refresh_from_db()
        self.assertEqual(self.v.status, 'paid')
        self.assertEqual(self.as_user(self.staff).patch(self.url, {'plate_number': 'CHANGE'}, format='json').status_code, 409)


@skipUnless(connection.vendor == 'postgresql', 'Requires PostgreSQL row locks')
class PostgreSQLConcurrencyTests(TransactionTestCase):
    def setUp(self):
        self.staff = CustomUser.objects.create_user(
            email='payment@example.test', full_name='Test Staff', id_number='TEST-PAY', role='staff')
        self.v = Violation.objects.create(violator_name='Test', status='processing', locked_by=self.staff,
                                          date_issued=timezone.now(), penalty_amount=100, source='staff_walk_in')

    def race(self, receipts):
        barrier = Barrier(2)

        def worker(receipt):
            try:
                barrier.wait(timeout=10)
                return generate_acknowledgment(
                    actor=self.staff, violation_id=self.v.pk, expected_updated_at=self.v.updated_at,
                    or_number=receipt, request_id=self.key,
                ).pk
            except PaymentConflict:
                return 'conflict'
            finally:
                connections.close_all()

        self.key = uuid4()
        with ThreadPoolExecutor(max_workers=2) as pool:
            return list(pool.map(worker, receipts))

    def test_concurrent_retry(self):
        a, b = self.race(['same', 'same'])
        self.assertEqual(a, b)
        self.assertEqual(PaymentAcknowledgment.objects.count(), 1)

    def test_concurrent_key_conflict(self):
        outcomes = self.race(['first', 'second'])
        self.assertEqual(outcomes.count('conflict'), 1)
        self.assertEqual(PaymentAcknowledgment.objects.count(), 1)
