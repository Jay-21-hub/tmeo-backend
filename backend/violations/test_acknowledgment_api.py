from uuid import uuid4

from django.test import override_settings

from audit.models import AuditLog
from .custody import is_paid
from .models import Assessment, PaymentAcknowledgment, Violation
from .test_assessment_payment import PaymentBase
from types import SimpleNamespace


@override_settings(PAYMENT_ACKNOWLEDGMENTS_ENABLED=True)
class AcknowledgmentApiTests(PaymentBase):
    def setUp(self):
        self.v = self.processing_violation()
        self.api = self.as_user(self.staff)
        self.root = f'/api/violations/{self.v.pk}/acknowledgments/'
        self.api.patch(f'/api/violations/{self.v.pk}/', {'status': 'processing'}, format='json')
        self.v.refresh_from_db()
        self.payload = dict(expected_updated_at=self.v.updated_at.isoformat(),
                            request_id=str(uuid4()), or_number='T-100')

    def issue(self, **changes):
        response = self.api.post(self.root, {**self.payload, **changes}, format='json')
        self.assertEqual(response.status_code, 200, response.data)
        self.url = self.root + response.data['reference'] + '/'
        return response.data

    def send(self, event, attempt, status=200, revision=1):
        response = self.api.post(self.url + 'print-events/', dict(
            event=event, attempt_id=attempt, revision=revision), format='json')
        self.assertEqual(response.status_code, status, response.data)
        return response.data

    @override_settings(PAYMENT_ACKNOWLEDGMENTS_ENABLED=False)
    def test_disabled(self):
        self.assertEqual(self.api.post(self.root, self.payload).status_code, 404)

    def test_roles_and_owner(self):
        self.issue()
        for user, status in [(self.admin, 409), (self.enforcer_a, 403)]:
            client = self.as_user(user)
            self.assertEqual(client.get(self.url).status_code, status)
            self.assertEqual(client.post(self.root, self.payload).status_code, status)
            self.send('requested', str(uuid4()), status)
        self.client.force_authenticate(user=None)
        self.assertIn(self.client.get(self.url).status_code, (401, 403))

    def test_generation_and_scope(self):
        doc = self.issue()
        self.assertEqual(doc, self.issue())
        self.assertEqual(doc, self.issue(request_id=str(uuid4())))
        self.assertEqual(PaymentAcknowledgment.objects.count(), 1)
        self.assertEqual(self.api.get(self.root).data, doc)
        self.assertEqual(self.api.get(self.url).data, doc)
        wrong = self.url.replace(f'/{self.v.pk}/', f'/{self.other_ovr.pk}/')
        self.assertEqual(self.api.get(wrong).status_code, 404)
        self.assertEqual(self.api.post(self.root, dict(self.payload, or_number='changed')).status_code, 409)
        self.assertEqual(self.api.post(self.root, {}).status_code, 400)

    def test_revisions_and_invalidation(self):
        self.issue()
        old = self.url
        self.issue(request_id=str(uuid4()), or_number='new', expected_revision=1)
        self.assertEqual(self.api.get(old).data['status'], 'invalidated')
        self.assertEqual(self.api.get(self.root).data['revision'], 2)
        self.send('requested', str(uuid4()), 409)
        self.assertEqual(self.api.post(self.url + 'invalidate/', {'revision': 2}).data['status'], 'invalidated')
        self.send('requested', str(uuid4()), 409, revision=2)
        self.assertEqual(self.api.get(self.root).status_code, 404)
        self.assertEqual(self.api.post(self.url + 'invalidate/', {'revision': 2}).status_code, 409)

    def test_attempt_order_retries_audit_and_non_interference(self):
        before = Assessment.objects.values().get(violation=self.v)
        ticket = Violation.objects.values().get(pk=self.v.pk)
        totals = self.api.get('/api/reports/collection/').data
        doc = self.issue()
        for result in ('cancelled', 'confirmed'):
            key = str(uuid4())
            self.send('closed', key, 409)
            self.send('requested', key)
            self.send('requested', key)
            self.send('confirmed', key, 409)
            self.send('closed', key)
            self.send('closed', key)
            saved = self.send(result, key)
            self.send(result, key)
            self.send('failed', key, 409)
            self.assertEqual(saved, dict(doc, print_requested=True, print_confirmed=result == 'confirmed'))
            self.assertEqual(self.api.get(self.root).data, saved)
        logs = AuditLog.objects.filter(module='Payment Acknowledgment').order_by('pk')
        self.assertEqual([row.details['event'] for row in logs], ['ACKNOWLEDGMENT_' + e for e in (
            'GENERATED', 'PRINT_REQUESTED', 'PRINT_DIALOG_CLOSED', 'PRINT_CANCELLED',
            'REPRINT_REQUESTED', 'PRINT_DIALOG_CLOSED', 'PRINT_CONFIRMED')])
        for row in logs:
            self.assertEqual(row.user, self.staff)
            self.assertEqual(row.details['reference'], doc['reference'])
            self.assertEqual(row.details['revision'], 1)
            self.assertTrue(row.details['at'])
        self.assertFalse(AuditLog.objects.filter(module='Payment').exists())
        self.assertEqual(Assessment.objects.values().get(violation=self.v), before)
        self.assertEqual(Violation.objects.values().get(pk=self.v.pk), ticket)
        self.assertEqual(self.api.get('/api/reports/collection/').data, totals)
        self.v.refresh_from_db()
        self.assertFalse(self.v.is_printed)
        self.assertFalse(is_paid(SimpleNamespace(violation=self.v)))

    def test_legacy_payment_and_stale_print(self):
        self.issue()
        self.assertEqual(self.confirm(self.v).status_code, 409)
        with override_settings(PAYMENT_ACKNOWLEDGMENTS_ENABLED=False):
            self.assertEqual(self.confirm(self.v).status_code, 200)
        self.assertEqual(self.api.get(self.url).data['status'], 'invalidated')
        self.send('requested', str(uuid4()), 409)
        self.assertEqual(self.api.post(self.root, self.payload).status_code, 409)
        self.v.refresh_from_db()
        self.assertEqual(self.v.status, 'paid')
