from datetime import timedelta
from zoneinfo import ZoneInfo

from django.utils import timezone
from rest_framework.test import APIClient

from database_management.archive_utils import run_archive
from .test_license_custody import BASE, PG, release_body
from .test_license_receiving import ReceivingMixin
from .tests import BaseRoleTestCase


@PG
class DirectoryTests(ReceivingMixin, BaseRoleTestCase):
    def test_directory_filters_receipt_and_payment(self):
        self.conf(date_issued=timezone.now() - timedelta(days=15))
        self.assertEqual(self.receive(self.other_ovr).status_code, 200)
        day = timezone.localdate(timezone=ZoneInfo('Asia/Manila')).isoformat()
        r = self.listing(self.staff, received_from=day, received_to=day, payment='unpaid', status='held').data
        self.assertEqual(r['count'], 1)
        row = r['results'][0]
        self.assertEqual(row['payment_status'], 'pending')
        self.assertEqual(row['received_by'], self.staff.full_name)
        self.assertEqual(row['storage_reference'], 'Locker A')
        for term in ('Locker A', f"LC-{row['custody_id']}", 'OVR-B', self.other_ovr.license_number):
            self.assertEqual(self.listing(self.admin, search=term).data['count'], 1)
        self.assertEqual(self.listing(self.staff, payment='paid', received_from=day).data['count'], 0)
        report = self.listing(self.staff, status='reported').data['results'][0]
        self.assertIsNone(report['received_at'])
        self.assertIsNone(report['received_by'])
        self.assertIsNone(report['storage_reference'])
        self.assertEqual(self.listing(self.staff, page_size=1, page=2).data['count'], 2)

    def test_overview_and_release_scope_after_archive(self):
        self.receive(self.other_ovr)
        ready = self.conf(lic='R-01')
        done = self.conf('DONE', lic='R-02')
        for v in (ready, done):
            self.assertEqual(self.receive(v).status_code, 200)
            self.assertEqual(self.ready(self.admin, f'v{v.pk}', 1).status_code, 200)
        self.post(self.staff, f'v{done.pk}', 'release', 2, **release_body())
        self.conf('LEGACY', doc='')
        run_archive(self.admin)
        s = self.as_user(self.admin).get(BASE + 'summary/').data
        self.assertEqual(s['overview'], dict(receipts=3, current=2, ready=1, released=1, legacy=1))
        for metric, count in {**s['overview'], 'reported': s['reported']}.items():
            with self.subTest(metric=metric):
                self.assertEqual(self.listing(self.admin, metric=metric).data['count'], count)
        self.assertEqual(self.listing(self.staff, metric='receipts').data['count'],
                         self.listing(self.staff).data['count'])
        self.assertEqual(self.listing(self.staff, scope='release').data['count'], 3)
        row = self.listing(self.staff, status='ready_for_release', payment='paid').data['results'][0]
        self.assertEqual(row['record_kind'], 'archived')
        detail = self.as_user(self.staff).get(BASE + row['key'] + '/').data
        self.assertEqual(detail['payment_status'], 'paid')
        self.assertEqual(detail['original_violation_id'], ready.id)
        self.assertEqual(detail['receipt']['received_by'], row['received_by'])
        events = self.as_user(self.admin).get(BASE + 'history/').data['events']
        self.assertTrue(events[0]['key'].startswith('a'))

    def test_history_filters_and_pagination(self):
        v = self.conf()
        self.assertEqual(self.receive(v).status_code, 200)
        self.assertEqual(self.ready(self.admin, f'v{v.pk}', 1).status_code, 200)
        self.assertEqual(self.post(self.staff, f'v{v.pk}', 'release', 2, **release_body()).status_code, 200)
        client = self.as_user(self.admin)
        day = timezone.localdate(timezone=ZoneInfo('Asia/Manila')).isoformat()
        r = client.get(BASE + 'history/', {'page_size': 1, 'page': 2}).data
        self.assertEqual(r['count'], 3)
        self.assertEqual(r['events'][0]['operation'], 'mark_ready')
        r = client.get(BASE + 'history/', {'operation': 'release', 'personnel': self.staff.full_name,
            'search': v.ovr_number, 'date_from': day, 'date_to': day}).data
        self.assertEqual(r['count'], 1)
        self.assertEqual(r['events'][0]['current_ticket_number'], v.ovr_number)
        self.assertEqual(client.get(BASE + 'history/', {'search': 'NO-MATCH-123'}).data['count'], 0)
        self.assertEqual(self.as_user(self.staff).get(BASE + 'history/', {'page': 1}).status_code, 403)

    def test_permissions(self):
        for client in (APIClient(), self.as_user(self.enforcer_a)):
            for path in ('', 'summary/', 'history/'):
                self.assertIn(client.get(BASE + path).status_code, (401, 403))
        self.assertNotIn('overview', self.as_user(self.staff).get(BASE + 'summary/').data)
        self.assertEqual(self.as_user(self.staff).get(BASE + 'history/').status_code, 403)
