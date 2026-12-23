from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APITestCase

from accounts.models import CustomUser
from violations.models import Violation, ViolationItem, ViolationType


class ViolationTypeLegalBasisTests(APITestCase):
    def setUp(self):
        self.admin = CustomUser.objects.create_user(
            email='legal-admin@test.local', password='Demo-Test-2026!',
            full_name='Legal Basis Admin', id_number='LEGAL-ADM-1', role='admin',
        )
        self.staff = CustomUser.objects.create_user(
            email='legal-staff@test.local', password='Demo-Test-2026!',
            full_name='Legal Basis Staff', id_number='LEGAL-STF-1', role='staff',
        )
        self.kind = ViolationType.objects.create(code='LEGAL-1', name='Synthetic type')

    def test_admin_can_save_and_edit_legal_basis(self):
        self.client.force_authenticate(self.admin)
        url = reverse('violation-type-detail', kwargs={'pk': self.kind.pk})
        response = self.client.patch(url, {
            'legal_reference': 'Synthetic Ordinance 1',
            'legal_section': 'Section 2',
            'legal_source_url': 'https://example.test/ordinance',
        }, format='json')
        self.assertEqual(response.status_code, 200)
        self.kind.refresh_from_db()
        self.assertEqual(self.kind.legal_reference, 'Synthetic Ordinance 1')
        self.assertEqual(self.kind.legal_section, 'Section 2')
        self.assertEqual(self.kind.legal_source_url, 'https://example.test/ordinance')
        response = self.client.patch(url, {'legal_section': 'Section 3'}, format='json')
        self.assertEqual(response.status_code, 200)
        self.kind.refresh_from_db()
        self.assertEqual(self.kind.legal_section, 'Section 3')

    def test_staff_cannot_create_or_edit_legal_basis(self):
        self.client.force_authenticate(self.staff)
        response = self.client.patch(reverse('violation-type-detail', kwargs={'pk': self.kind.pk}),
                                     {'legal_reference': 'Unapproved'}, format='json')
        self.assertEqual(response.status_code, 403)
        response = self.client.post(reverse('violation-types'), {
            'code': 'LEGAL-2', 'name': 'Synthetic second type', 'legal_reference': 'Unapproved',
        }, format='json')
        self.assertEqual(response.status_code, 403)

    def test_source_url_requires_http_or_https(self):
        self.client.force_authenticate(self.admin)
        response = self.client.patch(reverse('violation-type-detail', kwargs={'pk': self.kind.pk}),
                                     {'legal_source_url': 'ftp://example.test/law'}, format='json')
        self.assertEqual(response.status_code, 400)

    def test_legacy_type_returns_blank_optional_fields(self):
        self.client.force_authenticate(self.staff)
        response = self.client.get(reverse('violation-type-detail', kwargs={'pk': self.kind.pk}))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['legal_reference'], '')
        self.assertEqual(response.data['legal_section'], '')
        self.assertEqual(response.data['legal_source_url'], '')

    def test_pending_review_includes_legal_basis_for_linked_types(self):
        self.kind.legal_reference = 'Synthetic Ordinance 1'
        self.kind.legal_section = 'Section 2'
        self.kind.legal_source_url = 'https://example.test/ordinance'
        self.kind.save()
        violation = Violation.objects.create(
            violator_name='SYNTHETIC TEST PERSON', ovr_number='LEGAL-OVR-1',
            date_issued=timezone.now(), status='pending',
        )
        ViolationItem.objects.create(violation=violation, violation_type=self.kind)
        self.client.force_authenticate(self.staff)
        response = self.client.get(reverse('pending-violations'))
        self.assertEqual(response.status_code, 200)
        item_type = response.data['results'][0]['items'][0]['violation_type']
        self.assertEqual(item_type['legal_reference'], 'Synthetic Ordinance 1')
        self.assertEqual(item_type['legal_section'], 'Section 2')
        self.assertEqual(item_type['legal_source_url'], 'https://example.test/ordinance')
