from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from types import SimpleNamespace
from unittest import mock, skipUnless
from uuid import uuid4

from django.db import connection, connections
from django.test import TransactionTestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import CustomUser
from audit.models import AuditLog
from database_management.archive_utils import ArchiveReconciliationError, run_archive
from database_management.models import ArchivedViolation
from notifications.models import Notification
from .custody import is_paid
from .custody_models import LicenseCustody
from .models import (AcknowledgmentPrintEvent, Assessment, PaymentAcknowledgment, PaymentConfirmation,
                     TreasuryPersonnel, Violation)
from .test_assessment_payment import PaymentBase


class Flow:
    def issue(self, receipt='OR-1', revision=0, **kwargs):
        self.v.refresh_from_db()
        self.root = f'/api/violations/{self.v.pk}/'
        self.api = APIClient()
        self.api.force_authenticate(self.staff)
        res = self.api.post(self.root + 'acknowledgments/', dict(
            request_id=str(uuid4()), expected_updated_at=self.v.updated_at.isoformat(),
            or_number=receipt, expected_revision=revision, **kwargs), format='json')
        self.assertEqual(res.status_code, 200, res.data)
        self.doc = res.data
        self.url = self.root + 'acknowledgments/' + self.doc['reference'] + '/'
        self.proof = dict(reference=self.doc['reference'], revision=self.doc['revision'],
                          signed_slip_verified=True, treasury_verified=True, request_id=str(uuid4()))
        self.body = dict(or_number=receipt, acknowledgment=self.proof, amount_paid=self.doc['amount_received'],
                         received_by_personnel=self.doc['received_by_personnel'])

    def printed(self):
        key = str(uuid4())
        for event in ('requested', 'closed', 'confirmed'):
            res = self.api.post(self.url + 'print-events/', dict(
                revision=self.doc['revision'], attempt_id=key, event=event), format='json')
            self.assertEqual(res.status_code, 200, res.data)

    def pay(self, **overrides):
        return self.api.post(self.root + 'confirm-payment/', {**self.body, **overrides}, format='json')


@override_settings(PAYMENT_ACKNOWLEDGMENTS_ENABLED=True)
class SettlementTests(Flow, PaymentBase):
    def setUp(self):
        self.v = self.processing_violation()
        self.as_user(self.staff).patch(f'/api/violations/{self.v.pk}/', {'status': 'processing'})
        self.issue()

    def unpaid(self):
        self.v.refresh_from_db()
        self.assertEqual((self.v.status, self.v.locked_by), ('processing', self.staff))
        self.assertFalse(PaymentConfirmation.objects.exists())
        self.assertFalse(PaymentAcknowledgment.objects.filter(verified_at__isnull=False).exists())
        self.assertFalse(AuditLog.objects.filter(module='Payment').exists())
        self.assertFalse(Notification.objects.filter(notif_type='violation_paid').exists())
        self.assertIsNone(self.v.assessment.date_paid)

    def test_prerequisites(self):
        self.assertEqual(self.confirm(self.v).status_code, 409)
        self.assertEqual(self.pay().status_code, 409)
        self.printed()
        for field in ('treasury_verified', 'signed_slip_verified'):
            for value in (False, 1, 'true'):
                self.assertEqual(self.pay(acknowledgment=dict(self.proof, **{field: value})).status_code, 400)
        for body in ({'or_number': ''}, {'amount_paid': '1000'}, {'amount_paid': '1.00'},
                     {'acknowledgment': dict(self.proof, request_id='bad')}):
            self.assertEqual(self.pay(**body).status_code, 400)
        self.assertEqual(self.pay(or_number='other').status_code, 409)
        self.assertEqual(self.pay(acknowledgment=dict(self.proof, revision=2)).status_code, 409)
        self.assertEqual(self.confirm(self.v, self.admin, **self.body).status_code, 409)
        self.assertEqual(self.confirm(self.v, self.enforcer_a, **self.body).status_code, 403)
        self.unpaid()

    def test_wrong_ticket_and_expired_revision(self):
        self.printed()
        other = self.processing_violation('OTHER')
        Violation.objects.filter(pk=other.pk).update(locked_by=self.staff)
        self.assertEqual(self.confirm(other, **self.body).status_code, 409)
        self.api.post(self.url + 'invalidate/', {'revision': 1})
        self.assertEqual(self.pay().status_code, 409)
        self.unpaid()

    def test_stale_data_and_inactive_personnel(self):
        p = TreasuryPersonnel.objects.create(full_name='Receiver', position='Cashier')
        self.issue('OR-2', 1, received_by_personnel=p.pk)
        self.printed()
        TreasuryPersonnel.objects.filter(pk=p.pk).update(is_active=False)
        self.assertEqual(self.pay().status_code, 400)
        TreasuryPersonnel.objects.filter(pk=p.pk).update(is_active=True)
        self.v.items.update(penalty_amount_snapshot=750)
        self.assertEqual(self.pay().status_code, 409)
        self.v.items.update(penalty_amount_snapshot=500)
        Violation.objects.filter(pk=self.v.pk).update(plate_number='CHANGED')
        self.assertEqual(self.pay().status_code, 409)
        self.unpaid()

    def test_atomic_retries_and_collections(self):
        path = '/api/reports/collection/'
        before = self.api.get(path).data
        self.printed()
        self.assertEqual(self.api.get(path).data, before)
        self.assertFalse(is_paid(SimpleNamespace(violation=self.v)))
        with self.captureOnCommitCallbacks(execute=True):
            response = self.pay()
            self.assertEqual(response.status_code, 200, response.data)
            self.assertFalse(Notification.objects.filter(notif_type='violation_paid').exists())
            self.assertEqual(self.pay().json(), response.json())
        self.assertEqual(self.pay(or_number='conflict').status_code, 409)
        self.assertEqual(self.pay(acknowledgment=dict(self.proof, request_id=str(uuid4()))).status_code, 409)
        self.assertEqual(self.api.get(self.root + 'confirm-payment/', {'request_id': self.proof['request_id']}).json(),
                         response.json())
        self.v.refresh_from_db()
        self.assertEqual(self.v.assessment.amount_paid, 500)
        self.assertEqual(self.v.assessment.payment_confirmed_by, self.staff)
        self.assertEqual(self.v.assessment.assessed_by, self.staff)
        self.assertIsNone(self.v.locked_by)
        self.assertFalse(self.v.is_printed)
        self.assertTrue(is_paid(SimpleNamespace(violation=self.v)))
        self.assertFalse(LicenseCustody.objects.filter(status='released').exists())
        after = self.api.get(path).data
        self.assertEqual(after['total_collected'] - before['total_collected'], 500)
        self.assertEqual(before['pending_payments'] - after['pending_payments'], 500)
        self.assertEqual(Notification.objects.filter(notif_type='violation_paid').count(), 2)
        for event in ('ACKNOWLEDGMENT_VERIFIED', 'ACKNOWLEDGMENT_CONSUMED', 'PAYMENT_CONFIRMED'):
            self.assertEqual(AuditLog.objects.filter(details__event=event).count(), 1)
        doc = PaymentAcknowledgment.objects.get()
        self.assertEqual(doc.verified_by, self.staff)
        self.assertEqual(doc.consumed_at, doc.verified_at)
        self.assertEqual(doc.generated_at.isoformat(), self.v.payment_acknowledgments.get().generated_at.isoformat())

    def test_recovery_is_actor_scoped_and_short_reference_is_stable(self):
        self.assertRegex(self.doc['display_reference'], r'^TMEO-ACK-\d{4}-\d{6,}$')
        self.printed()
        result = self.pay()
        self.assertEqual(result.status_code, 200)
        key = {'request_id': self.proof['request_id']}
        self.assertEqual(self.as_user(self.admin).get(self.root + 'confirm-payment/', key).status_code, 404)
        self.assertEqual(self.as_user(self.enforcer_a).get(self.root + 'confirm-payment/', key).status_code, 403)
        self.assertEqual(self.as_user(self.staff).get(self.root + 'confirm-payment/', key).json(), result.json())
        self.assertEqual(self.api.get(self.url).data['display_reference'], self.doc['display_reference'])

    def test_existing_print_history_backfill_does_not_invent_confirmation(self):
        from importlib import import_module
        from django.apps import apps
        from audit.utils import log_action
        attempt = str(uuid4())
        acknowledgment = PaymentAcknowledgment.objects.get()
        for event in ('ACKNOWLEDGMENT_PRINT_REQUESTED', 'ACKNOWLEDGMENT_PRINT_DIALOG_CLOSED'):
            log_action(user=self.staff, action='UPDATE', module='Payment Acknowledgment',
                       description=event, target_type='PaymentAcknowledgment', target_id=acknowledgment.pk,
                       details={'attempt_id': attempt, 'event': event, 'at': timezone.now().isoformat()})
        migration = import_module('violations.migrations.0040_payment_settlement')
        migration.backfill(apps, SimpleNamespace(connection=connection))
        self.assertEqual(AcknowledgmentPrintEvent.objects.filter(acknowledgment=acknowledgment).count(), 2)
        self.assertFalse(self.api.get(self.url).data['print_confirmed'])
        self.assertEqual(self.pay().status_code, 409)
        self.unpaid()

    @override_settings(PAYMENT_ACKNOWLEDGMENTS_ENABLED=False)
    def test_disabled_rollout_rejects_acknowledgment_payload(self):
        self.assertEqual(self.pay().status_code, 409)
        self.unpaid()

    def test_complete_rollback(self):
        self.printed()
        for target in ('violations.settlement._audit', 'violations.models.Assessment.save',
                       'violations.models.Violation.save', 'violations.settlement.Settlement.save_result'):
            with self.subTest(target=target), self.captureOnCommitCallbacks(execute=True):
                with mock.patch(target, side_effect=RuntimeError('payment interrupted')), self.assertRaises(RuntimeError):
                    self.pay()
                self.unpaid()
        self.assertEqual(self.pay().status_code, 200)

    @override_settings(PAYMENT_ACKNOWLEDGMENT_ARCHIVE_ENABLED=True)
    def test_archived_history_and_replay(self):
        self.printed()
        original = self.url
        self.issue('OR-2', 1)
        self.printed()
        paid = self.pay()
        self.assertEqual(paid.status_code, 200)
        self._make_violation(self.enforcer_a, 'UNRELATED', status='paid')
        self.assertEqual(run_archive(self.admin).archived_count, 2)
        archive = ArchivedViolation.objects.get(original_violation_id=self.v.pk)
        self.assertEqual(archive.payment_acknowledgments.count(), 2)
        self.assertEqual(self.api.get(original).data['status'], 'invalidated')
        saved = self.api.get(self.url).data
        self.assertEqual(saved['status'], 'consumed')
        self.assertEqual(saved['generated_at'], self.doc['generated_at'])
        self.assertEqual(self.pay().json(), paid.json())
        self.printed()
        self.assertEqual(AcknowledgmentPrintEvent.objects.count(), 9)
        self.assertEqual(self.as_user(self.enforcer_a).get(self.url).status_code, 403)

    @override_settings(PAYMENT_ACKNOWLEDGMENT_ARCHIVE_ENABLED=True)
    def test_archive_rollback(self):
        self.printed()
        self.assertEqual(self.pay().status_code, 200)
        with mock.patch('database_management.archive_utils._verify_acknowledgments',
                        side_effect=ArchiveReconciliationError('failure')), self.assertRaises(ArchiveReconciliationError):
            run_archive(self.admin)
        self.assertEqual(PaymentAcknowledgment.objects.get().violation_id, self.v.pk)
        self.assertTrue(Violation.objects.filter(pk=self.v.pk, status='paid').exists())
        self.assertFalse(ArchivedViolation.objects.exists())


@skipUnless(connection.vendor == 'postgresql', 'Requires PostgreSQL row locks')
@override_settings(PAYMENT_ACKNOWLEDGMENTS_ENABLED=True)
class ConcurrentSettlement(Flow, TransactionTestCase):
    def setUp(self):
        self.staff = CustomUser.objects.create_user(
            email='staff@example.test', full_name='Test Staff', id_number='TEST-PAY', role='staff')
        self.v = Violation.objects.create(violator_name='Test', status='processing', locked_by=self.staff,
                                          date_issued=timezone.now(), penalty_amount=100, source='staff_walk_in')
        self.issue()
        self.printed()

    def race(self, same):
        barrier = Barrier(2)

        def worker(index):
            try:
                client = APIClient()
                client.force_authenticate(self.staff)
                body = self.body if same or not index else dict(
                    self.body, acknowledgment=dict(self.proof, request_id=str(uuid4())))
                barrier.wait(timeout=10)
                return client.post(self.root + 'confirm-payment/', body, format='json')
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as pool:
            responses = list(pool.map(worker, [0, 1]))
        self.assertEqual(sorted(r.status_code for r in responses), [200, 200 if same else 409])
        if same:
            self.assertEqual(responses[0].json(), responses[1].json())
        self.assertEqual(Assessment.objects.count(), 1)
        self.assertEqual(PaymentConfirmation.objects.count(), 1)
        self.assertEqual(AuditLog.objects.filter(module='Payment').count(), 1)
        self.assertEqual(Notification.objects.filter(notif_type='violation_paid').count(), 2)

    def test_identical(self):
        self.race(True)

    def test_competing_keys(self):
        self.race(False)
