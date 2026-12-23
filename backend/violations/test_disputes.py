from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from unittest import skipUnless

from django.db import IntegrityError, connection, connections, transaction
from django.test import TransactionTestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import CustomUser
from audit.models import AuditLog
from database_management.archive_utils import run_archive
from notifications.models import Notification
from reports.services.builders import build_outstanding, build_status
from reports.services.filters import ReportFilters
from .models import Assessment, LicenseCustody, PaymentAcknowledgment, Violation, ViolationDispute
from .test_assessment_payment import PaymentBase
from .test_settlement import Flow
from .test_license_receiving import ReceivingMixin


def url(v):
    return f'/api/violations/{v.pk}/disputes/'


@override_settings(PAYMENT_ACKNOWLEDGMENTS_ENABLED=False)
class DisputeTests(ReceivingMixin, Flow, PaymentBase):
    def submit(self, v, user=None):
        response = self.as_user(user or self.staff).post(
            url(v), {'complaint_reason': 'Incorrect plate', 'remarks': 'See ticket photograph'})
        self.assertEqual(response.status_code, 201, response.data)
        return url(v) + str(response.data['id']) + '/resolve/'

    def resolve(self, action, decision='declined', actor=None):
        return self.as_user(actor or self.admin).post(action, {
            'decision': decision, 'resolution_reason': 'Reviewed evidence'})

    def test_permissions_validation_and_confidentiality(self):
        v = self.other_ovr
        self.assertIn(APIClient().get(url(v)).status_code, (401, 403))
        self.assertEqual(self.as_user(self.enforcer_a).get(url(v)).status_code, 403)
        self.assertEqual(self.as_user(self.enforcer_a).post(url(v), {}).status_code, 403)
        self.assertEqual(self.as_user(self.admin).post(url(v), {'complaint_reason': '  '}).status_code, 400)
        action = self.submit(v)
        for actor in (self.staff, self.enforcer_a):
            self.assertEqual(self.resolve(action, actor=actor).status_code, 403)
        for body in ({'decision': 'declined', 'resolution_reason': ' '},
                     {'decision': 'paid', 'resolution_reason': 'wrong'}):
            self.assertEqual(self.as_user(self.admin).post(action, body).status_code, 400)
        self.assertEqual(self.as_user(self.admin).post(url(v), {'complaint_reason': 'Duplicate'}).status_code, 409)
        with self.assertRaises(IntegrityError), transaction.atomic():
            ViolationDispute.objects.create(violation=v, submitted_by=self.staff, complaint_reason='Duplicate')
        review = self.as_user(self.admin).get(url(v))
        self.assertEqual(review.data['history'][0]['submitted_by_name'], self.staff.full_name)
        rows = self.as_user(self.admin).get('/api/violations/?dispute_status=open').data['results']
        self.assertEqual([(r['id'], r['dispute_status']) for r in rows], [(v.pk, 'open')])
        public = APIClient().get('/api/violations/public/')
        self.assertEqual(public.status_code, 200)
        for private in (b'Incorrect plate', b'complaint_reason', b'dispute_status'):
            self.assertNotIn(private, public.content)

    def test_decline_preserves_history_and_excludes_fine(self):
        v = self.processing_violation()
        action = self.submit(v, self.admin)
        ticket = f'/api/violations/{v.pk}/'
        self.assertEqual(self.confirm(v).status_code, 409)
        self.assertEqual(self.as_user(self.admin).delete(ticket).status_code, 409)
        self.assertEqual(self.resolve(action).status_code, 200)
        self.assertEqual(self.resolve(action, 'upheld').status_code, 409)
        self.assertEqual(self.confirm(v).status_code, 409)
        self.assertEqual(self.as_user(self.admin).delete(ticket).status_code, 409)
        self.assertEqual(self.as_user(self.staff).patch(ticket, {'location': 'Changed'}).status_code, 409)
        self.assertEqual(self.as_user(self.staff).post(url(v), {'complaint_reason': 'Another'}).status_code, 409)
        self.assertTrue(Violation.objects.filter(pk=v.pk, status='processing', penalty_amount=v.penalty_amount,
                                                 enforcer=v.enforcer, ovr_number=v.ovr_number).exists())
        self.assertFalse(any(r['ovr_number'] == v.ovr_number for r in
                             build_outstanding(ReportFilters('outstanding', {}))['rows']))
        self.assertEqual(build_status(ReportFilters('status', {}))['summary']['total_tickets'],
                         Violation.objects.count())
        case = v.disputes.get()
        self.assertEqual(case.reviewed_by, self.admin)
        self.assertGreaterEqual(case.resolved_at, case.submitted_at)
        logs = AuditLog.objects.filter(target_type='ViolationDispute').order_by('pk')
        self.assertEqual([(a.user_id, a.details['before'], a.details['after']) for a in logs],
                         [(self.admin.pk, 'none', 'open'), (self.admin.pk, 'open', 'declined')])
        self.assertEqual(Notification.objects.filter(notif_type='violation_dispute').count(), 4)

    def test_decline_preserves_evidence_and_cannot_start_custody(self):
        v = self.other_ovr
        photo = v.evidence.create(captured_by=self.enforcer_a, image='evidence/test.jpg',
                                  captured_at=timezone.now())
        action = self.submit(v)
        evidence = self.as_user(self.admin).get(url(v)).data['evidence']
        self.assertEqual(evidence[0]['id'], photo.pk)
        self.assertEqual(self.resolve(action).status_code, 200)
        self.assertEqual(self.receive(v).status_code, 409)
        other = self._make_violation(self.enforcer_a, 'OTHER-TICKET')
        moved = self.as_user(self.admin).patch(f'/api/violations/evidence/{photo.pk}/',
                                                {'violation': other.pk})
        self.assertEqual(moved.status_code, 409)
        photo.refresh_from_db()
        self.assertEqual(photo.violation_id, v.pk)

    def test_pending_and_historical_fines(self):
        v = self.other_ovr
        report = '/api/violations/stats/'
        before = self.as_user(self.admin).get(report).data
        action = self.submit(v)
        pending = self.as_user(self.staff).get('/api/violations/pending/').data['results']
        self.assertEqual(next(r for r in pending if r['id'] == v.pk)['dispute_status'], 'open')
        self.assertEqual(self.resolve(action).status_code, 200)
        after = self.as_user(self.admin).get(report).data
        self.assertEqual(before['total'], after['total'])
        self.assertEqual(before['total_penalty'] - after['total_penalty'], float(v.penalty_amount))
        pending = self.as_user(self.staff).get('/api/violations/pending/').data['results']
        self.assertFalse(any(r['id'] == v.pk for r in pending))

    def test_uphold_resumes_and_allows_later_review(self):
        v = self.processing_violation()
        first = self.submit(v)
        self.assertEqual(self.resolve(first, 'upheld').status_code, 200)
        second = self.submit(v)
        self.assertEqual(self.resolve(first, 'declined').status_code, 409)
        self.assertEqual(self.resolve(second, 'upheld').status_code, 200)
        self.assertEqual(self.confirm(v).status_code, 200)
        self.assertEqual(Assessment.objects.filter(violation=v).count(), 1)

    def test_paid_complaint_holds_archive_and_upheld_history_follows_ticket(self):
        v = self.processing_violation()
        self.assertEqual(self.confirm(v).status_code, 200)
        action = self.submit(v)
        self.assertEqual(self.resolve(action).status_code, 409)
        run_archive(self.admin)
        self.assertTrue(Violation.objects.filter(pk=v.pk, status='paid').exists())
        self.assertEqual(self.resolve(action, 'upheld').status_code, 200)
        run_archive(self.admin)
        self.assertTrue(ViolationDispute.objects.filter(archived_violation__original_violation_id=v.pk,
                                                       violation=None, decision='upheld').exists())

    def test_physical_custody_is_not_released(self):
        v = self.other_ovr
        self.assertEqual(self.receive(v).status_code, 200)
        c = LicenseCustody.objects.get(violation=v)
        original = c.received_at
        action = self.submit(v)
        self.assertEqual(self.resolve(action).status_code, 409)
        c.refresh_from_db()
        self.assertIsNone(c.released_at)
        self.assertEqual(c.received_at, original)
        self.assertEqual(c.events.count(), 1)
        self.assertEqual(v.disputes.get().status, 'open')

    @override_settings(PAYMENT_ACKNOWLEDGMENTS_ENABLED=True)
    def test_printed_slip_invalidated_new_revision_can_settle_after_uphold(self):
        self.v = self.processing_violation()
        self.as_user(self.staff).patch(f'/api/violations/{self.v.pk}/', {'status': 'processing'})
        self.issue()
        self.printed()
        action = self.submit(self.v)
        self.assertEqual(PaymentAcknowledgment.objects.get().invalidation_reason, 'dispute_opened')
        self.assertEqual(self.pay().status_code, 409)
        self.assertEqual(self.resolve(action, 'upheld').status_code, 200)
        self.assertEqual(self.pay().status_code, 409)
        self.issue(revision=1)
        self.printed()
        self.assertEqual(self.pay().status_code, 200)
        self.assertEqual(Assessment.objects.filter(violation=self.v).count(), 1)


@skipUnless(connection.vendor == 'postgresql', 'Requires PostgreSQL row locks')
@override_settings(PAYMENT_ACKNOWLEDGMENTS_ENABLED=False)
class DisputeRaceTests(TransactionTestCase):
    def setUp(self):
        self.staff = CustomUser.objects.create_user(email='staff@vio.test', full_name='Staff',
                                                     id_number='VIO-1', role='staff')
        self.admin = CustomUser.objects.create_user(email='admin@vio.test', full_name='Admin',
                                                     id_number='VIO-2', role='admin')
        self.v = Violation.objects.create(violator_name='Test', status='processing', locked_by=self.staff,
                                          date_issued=timezone.now(), penalty_amount=100, source='staff_walk_in')
        self.complaint = (self.staff, url(self.v), {'complaint_reason': 'Review'})
        self.payment = (self.staff, f'/api/violations/{self.v.pk}/confirm-payment/', {})

    def race(self, *operations):
        barrier = Barrier(2)

        def send(op):
            user, path, body = op
            try:
                client = APIClient()
                client.force_authenticate(user)
                barrier.wait(timeout=10)
                return client.post(path, body, format='json').status_code
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as pool:
            return list(pool.map(send, operations))

    def test_simultaneous_submissions(self):
        self.assertEqual(sorted(self.race(self.complaint, self.complaint)), [201, 409])
        self.assertEqual(self.v.disputes.count(), 1)

    def test_payment_and_registration(self):
        submitted, payment = self.race(self.complaint, self.payment)
        self.assertEqual(submitted, 201)
        self.v.refresh_from_db()
        self.assertIn((payment, self.v.status), [(200, 'paid'), (409, 'processing')])
        self.assertEqual(self.v.disputes.get().status, 'open')

    def test_payment_and_decline(self):
        case = self.v.disputes.create(submitted_by=self.staff, complaint_reason='Review')
        decline = (self.admin, url(self.v) + f'{case.pk}/resolve/',
                   {'decision': 'declined', 'resolution_reason': 'Confirmed'})
        self.assertEqual(self.race(self.payment, decline), [409, 200])
        self.v.refresh_from_db()
        self.assertEqual(self.v.status, 'processing')
        self.assertEqual(self.v.disputes.get().decision, 'declined')
