from uuid import uuid4

from django.test import override_settings

from .models import Violation
from .test_assessment_payment import PaymentBase, walk_in_payload


@override_settings(PAYMENT_ACKNOWLEDGMENTS_ENABLED=True)
class PreparationTests(PaymentBase):
    def setUp(self):
        self.api = self.as_user(self.staff)
        self.url = f'/api/violations/assessment-preparation/{uuid4()}/'

    def post(self, **data):
        return self.api.post(self.url, data, format='json')

    def test_walk_in_replay_recovery_and_generation(self):
        fields = walk_in_payload(violation_type_ids=[self.vtype.pk])
        del fields['source']
        first = self.post(fields=fields)
        self.assertEqual(first.status_code, 200, first.data)
        pk = first.data['id']
        self.assertEqual(self.post(fields=fields).data, first.data)
        self.assertEqual(self.api.get(self.url).data, {'id': pk})
        self.assertEqual(self.post(fields=dict(fields, plate_number='NEW')).status_code, 409)
        v = Violation.objects.get(source='staff_walk_in')
        self.assertEqual((v.pk, v.status, v.locked_by, v.ovr_number), (pk, 'processing', self.staff, ''))
        self.assertEqual(v.assessment.assessed_by, self.staff)
        self.assertIsNone(v.assessment.date_paid)
        root = f'/api/violations/{pk}/acknowledgments/'
        payload = dict(expected_updated_at=first.data['updated_at'], request_id=str(uuid4()), or_number='TEST')
        doc = self.api.post(root, payload, format='json')
        self.assertEqual(doc.status_code, 200, doc.data)
        self.assertFalse(doc.data['print_confirmed'])
        self.assertEqual(self.api.get(root).data, doc.data)
        self.assertEqual(self.confirm(v, acknowledgment={'reference': doc.data['reference']}).status_code, 400)
        v.refresh_from_db()
        self.assertEqual(v.status, 'processing')

    def test_owner_stale_and_attribution(self):
        v = self._make_violation(self.enforcer_a, 'OVR-101')
        self.as_user(self.admin).patch(f'/api/violations/{v.pk}/assess/', {'status': 'processing'})
        self.as_user(self.staff)
        v.refresh_from_db()
        args = dict(violation_id=v.pk, fields={}, expected_updated_at=v.updated_at.isoformat())
        self.assertEqual(self.post(**args).status_code, 409)
        claimed = self.api.patch(f'/api/violations/{v.pk}/', {'status': 'processing'})
        self.assertEqual(self.post(**args).status_code, 409)
        args['expected_updated_at'] = claimed.data['updated_at']
        self.assertEqual(self.post(**args).status_code, 200)
        v.refresh_from_db()
        self.assertEqual(v.assessment.assessed_by, self.admin)
        self.assertEqual(v.locked_by, self.staff)
        self.assertEqual(self.confirm(v).status_code, 409)
        with override_settings(PAYMENT_ACKNOWLEDGMENTS_ENABLED=False):
            self.assertEqual(self.confirm(v).status_code, 200)
        self.assertEqual(self.post(**args).status_code, 409)

    @override_settings(PAYMENT_ACKNOWLEDGMENTS_ENABLED=False)
    def test_rollout(self):
        self.assertEqual(self.post(fields={}).status_code, 404)
        self.assertEqual(self.api.get(self.url).status_code, 404)
