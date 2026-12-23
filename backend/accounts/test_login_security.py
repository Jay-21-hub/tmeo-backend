from django.urls import reverse
from rest_framework.test import APITestCase

from accounts.models import CustomUser
from accounts.serializers import AdminCreateUserSerializer


class PasswordStorageTests(APITestCase):
    def test_manager_and_admin_account_creation_hash_passwords(self):
        direct = CustomUser.objects.create_user(
            email='direct@security.test', password='DirectPassword!1',
            full_name='Direct User', id_number='SEC-DIRECT', role='staff',
        )
        self.assertNotEqual(direct.password, 'DirectPassword!1')
        self.assertTrue(direct.check_password('DirectPassword!1'))

        serializer = AdminCreateUserSerializer(data={
            'last_name': 'Test', 'first_name': 'Created', 'email': 'created@security.test',
            'address': 'Lucena', 'date_of_birth': '1990-01-01', 'civil_status': 'single',
            'role': 'staff', 'hired_year': direct.hired_year, 'password': 'CreatedPassword!1',
        })
        self.assertTrue(serializer.is_valid(), serializer.errors)
        created = serializer.save()
        self.assertNotEqual(created.password, 'CreatedPassword!1')
        self.assertTrue(created.check_password('CreatedPassword!1'))

    def test_password_change_uses_django_hash(self):
        user = CustomUser.objects.create_user(
            email='change@security.test', password='OldPassword!1',
            full_name='Change User', id_number='SEC-CHANGE', role='staff',
        )
        self.client.force_authenticate(user)
        response = self.client.post(reverse('change_password'), {
            'old_password': 'OldPassword!1', 'new_password': 'NewPassword!2',
            'confirm_password': 'NewPassword!2',
        }, format='json')
        self.assertEqual(response.status_code, 200, response.data)
        user.refresh_from_db()
        self.assertNotEqual(user.password, 'NewPassword!2')
        self.assertTrue(user.check_password('NewPassword!2'))


class LoginEnumerationTests(APITestCase):
    def test_unknown_wrong_password_and_restricted_account_have_same_message(self):
        restricted = CustomUser.objects.create_user(
            email='restricted@security.test', password='ValidPassword!1',
            full_name='Restricted User', id_number='SEC-RESTRICTED', role='staff',
            employment_status=CustomUser.EmploymentStatus.RESIGNED,
        )
        cases = [
            {'id_number': 'SEC-UNKNOWN', 'password': 'wrong'},
            {'id_number': restricted.id_number, 'password': 'wrong'},
            {'id_number': restricted.id_number, 'password': 'ValidPassword!1'},
        ]
        responses = [self.client.post(reverse('login'), data, format='json') for data in cases]
        self.assertEqual([r.status_code for r in responses], [400, 400, 400])
        self.assertEqual([r.data for r in responses], [responses[0].data] * 3)
        self.assertEqual(responses[0].data['non_field_errors'][0], 'Invalid ID number or password.')
