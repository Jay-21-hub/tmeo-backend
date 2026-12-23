from django.db import DatabaseError, transaction
from django.test import TransactionTestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from database_management.archive_utils import run_archive
from . import test_license_custody as ledger
from .custody_models import LicenseCustody, LicenseCustodyEvent
from .tests import BaseRoleTestCase
from .test_settlement import Flow
from .test_assessment_payment import PaymentBase


class ReceivingMixin(ledger.CustodyMixin):
    def review(self, v, actor=None):
        return self.as_user(actor or self.staff).get(f'{ledger.BASE}v{v.pk}/review/').data

    def receive(self, v, actor=None, review=None, **changes):
        actor = actor or self.staff
        review = review or self.review(v, actor)
        fields = dict(review_token=review['review_token'], physical_confirmation=True,
                      storage_reference='Locker A', receiving_remarks='Sealed')
        fields.update(changes)
        return self.post(actor, f'v{v.pk}', 'receive', review['version'], **fields)


@ledger.PG
class ReceivingTests(ReceivingMixin, BaseRoleTestCase):
    def test_search_selection_and_autofill(self):
        v = self.other_ovr
        self.conf()
        for actor in (self.admin, self.staff):
            for term, count in [('cruz', 2), ('OVR-B', 1), ('D07-25', 1)]:
                r = self.as_user(actor).get(ledger.BASE + 'search/', {'search': term})
                self.assertEqual(len(r.data['results']), count)
            d = self.review(v, actor)
            self.assertEqual([d[k] for k in ('owner_name', 'license_number', 'ticket_number', 'plate_number',
                                              'date_issued', 'enforcer', 'payment_status', 'status', 'violations')],
                             [v.violator_name, v.license_number, v.ovr_number, v.plate_number,
                              v.date_issued.isoformat(), self.enforcer_b.full_name, 'Pending', None, [self.vtype.name]])
            self.assertEqual(d['receiver'], actor.full_name)
        self.assertFalse(LicenseCustody.objects.exists())

    def test_denied(self):
        for client in [APIClient(), self.as_user(self.enforcer_a)]:
            for result in (client.get(ledger.BASE + 'search/?search=test'),
                           client.get(f'{ledger.BASE}v{self.other_ovr.pk}/review/'),
                           client.post(f'{ledger.BASE}v{self.other_ovr.pk}/receive/', {})):
                self.assertIn(result.status_code, (401, 403))

    def test_validation(self):
        self.assertEqual(self.as_user(self.staff).get(ledger.BASE + 'search/').status_code, 400)
        for fields in [dict(physical_confirmation=False), dict(storage_reference='  '),
                       dict(missing_license_number='ABC123'), dict(received_by=9), dict(review_token='x')]:
            self.assertEqual(self.receive(self.other_ovr, **fields).status_code, 400)
        self.assertFalse(LicenseCustody.objects.exists())

    def test_receipt_assessment_and_payment_gate(self):
        v = self.other_ovr
        start = timezone.now()
        r = self.receive(v)
        self.assertEqual(r.status_code, 200, r.data)
        c = LicenseCustody.objects.get()
        self.assertTrue(start <= c.received_at <= timezone.now())
        self.assertEqual(c.received_by, self.staff)
        self.assertEqual(c.events.get().operation, 'receive')
        self.assertEqual(self.ready(self.admin, f'v{v.pk}', 1).data['code'], 'payment_required')
        self.assertEqual(self.listing(self.staff).data['results'][0]['key'], f'v{v.pk}')
        detail = self.as_user(self.staff).get(f'/api/violations/{v.pk}/').data
        self.assertTrue(detail['custody_info']['received_at'])
        self.assertEqual(detail['license_status'], 'not_confiscated')
        with self.assertRaises(DatabaseError), transaction.atomic():
            LicenseCustody.objects.update(storage_reference='Changed')

    def test_missing_number_is_audited_and_never_rewrites_violation(self):
        v = self.conf(lic='')
        for number in ['', '???', 'UNKNOWN']:
            self.assertEqual(self.receive(v, missing_license_number=number).status_code, 400)
        r = self.receive(v, self.admin, missing_license_number='N02-123')
        self.assertEqual(r.data['license_number'], 'N02-123')
        self.assertTrue(LicenseCustodyEvent.objects.get().details['number_from_physical_license'])
        v.refresh_from_db()
        self.assertEqual(v.license_number, '')
        self.assertEqual(self.listing(self.staff, search='N02').data['count'], 1)

    def test_stale_review(self):
        v = self.other_ovr
        d = self.review(v)
        v.plate_number = 'Changed'
        v.save()
        self.assertEqual(self.receive(v, review=d).status_code, 409)
        self.assertFalse(LicenseCustody.objects.exists())

    def test_replay_duplicate_archive_and_release(self):
        v = self.conf()
        other = self.conf('SECOND', lic='d011234567')
        d, request_id = self.review(v), ledger.rid()
        self.assertEqual(self.receive(v, review=d, request_id=request_id).status_code, 200)
        self.assertEqual(self.receive(v).status_code, 409)
        self.assertEqual(self.receive(other).data['code'], 'duplicate_license')
        self.assertEqual(LicenseCustody.objects.count(), 1)
        run_archive(self.admin)
        r = self.receive(v, review=d, request_id=request_id)
        self.assertTrue(r.data['replayed'])
        self.assertEqual(r.data['record_kind'], 'archived')
        self.assertEqual(LicenseCustodyEvent.objects.count(), 1)
        key = r.data['key']
        self.assertEqual(self.ready(self.staff, key, 1).status_code, 200)
        self.assertEqual(self.post(self.admin, key, 'release', 2, **ledger.release_body()).status_code, 200)

    def test_legacy_report_and_release_do_not_invent_receipts(self):
        v = self.conf()
        key = f'v{v.pk}'
        self.assertIsNone(self.as_user(self.admin).get(ledger.BASE + key + '/').data['receipt'])
        self.ready(self.staff, key)
        self.post(self.admin, key, 'release', 1, **ledger.release_body())
        self.assertEqual(self.receive(v).status_code, 409)
        self.assertIsNone(LicenseCustody.objects.get().received_at)
        self.assertFalse(LicenseCustodyEvent.objects.filter(operation='receive').exists())


@ledger.PG
@override_settings(PAYMENT_ACKNOWLEDGMENTS_ENABLED=True)
class ReceivingSettlementTests(ReceivingMixin, Flow, PaymentBase):
    def test_printed_acknowledgment_survives_receipt_and_payment(self):
        self.v = self.processing_violation()
        self.as_user(self.staff).patch(f'/api/violations/{self.v.pk}/', {'status': 'processing'})
        self.issue()
        self.printed()
        number = {} if self.v.license_number else {'missing_license_number': 'AB-123'}
        self.assertEqual(self.receive(self.v, **number).status_code, 200)
        self.assertEqual(self.pay().status_code, 200)
        self.assertEqual(LicenseCustody.objects.get().status, 'confiscated')
        self.assertEqual(self.ready(self.staff, f'v{self.v.pk}', 1).status_code, 200)


@ledger.PG
class ReceivingConcurrencyTests(ReceivingMixin, TransactionTestCase):
    setUp = ledger.ConcurrencyTests.setUp
    as_user = ledger.ConcurrencyTests.as_user
    run_threads = ledger.ConcurrencyTests.run_threads

    def test_two_tickets_same_license(self):
        a, b = self.conf(), self.conf('SECOND')
        results = self.run_threads([lambda: self.receive(a), lambda: self.receive(b, self.admin)])
        self.assertEqual(sorted(r.status_code for r in results), [200, 409])
        self.assertEqual(LicenseCustody.objects.count(), 1)

    def test_simultaneous_retry(self):
        v = self.conf()
        review, request_id = self.review(v), ledger.rid()
        results = self.run_threads([lambda: self.receive(v, review=review, request_id=request_id)] * 2)
        self.assertEqual(sorted(r.data['replayed'] for r in results), [False, True])
        self.assertEqual(LicenseCustodyEvent.objects.count(), 1)
