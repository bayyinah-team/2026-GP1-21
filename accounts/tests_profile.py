from datetime import date

from django.test import TestCase, override_settings
from django.urls import reverse
from rest_framework.test import APIClient

from .models import Employee, Manager, Organization
from .views import _create_account


@override_settings(ROOT_URLCONF='accounts.urls')
class ProfilePageTests(TestCase):
    """The profile page reads /employees/<own id>/ for every role."""

    def setUp(self):
        self.org = Organization.objects.create(name='Bayyinah Co')
        self.hr, _ = _create_account(
            email='hr@co.test', first_name='Hala', last_name='HR', password='Pass12345',
            role='HR', organization=self.org, hire_date=date(2024, 1, 1), job_title='HR Lead')
        self.manager, manager_record = _create_account(
            email='m@co.test', first_name='Majed', last_name='M', password='Pass12345',
            role='Manager', organization=self.org, hire_date=date(2024, 1, 1), job_title='Team Lead')
        self.employee, _ = _create_account(
            email='e@co.test', first_name='Eman', last_name='E', password='Pass12345',
            role='Employee', organization=self.org, hire_date=date(2024, 2, 1), job_title='Developer',
            manager=self.manager.manager_record)

    def own_profile(self, user):
        client = APIClient()
        client.force_authenticate(user)
        return client.get(reverse('employee-detail', args=[user.pk]))

    def test_every_role_sees_their_own_profile(self):
        for user in (self.hr, self.manager, self.employee):
            response = self.own_profile(user)
            self.assertEqual(response.status_code, 200, user.email)
            self.assertEqual(response.data['email'], user.email)

    def test_employee_profile_shows_the_manager(self):
        self.assertEqual(self.own_profile(self.employee).data['manager']['id'], self.manager.pk)

@override_settings(ROOT_URLCONF='accounts.urls')
class ManagerStorageTests(TestCase):
    """Managers are stored only in the manager table; employees and HR in the
    employee table, told apart by system_role (as in the ER diagram)."""

    def setUp(self):
        self.org = Organization.objects.create(name='Bayyinah Co')
        self.hr, _ = _create_account(
            email='hr@co.test', first_name='Hala', last_name='HR', password='Pass12345',
            role='HR', organization=self.org, hire_date=date(2024, 1, 1), job_title='HR Lead')
        self.manager, _ = _create_account(
            email='m@co.test', first_name='Majed', last_name='M', password='Pass12345',
            role='Manager', organization=self.org, hire_date=date(2023, 5, 1), job_title='Team Lead')
        self.employee, _ = _create_account(
            email='e@co.test', first_name='Eman', last_name='E', password='Pass12345',
            role='Employee', organization=self.org, hire_date=date(2024, 2, 1), job_title='Developer',
            manager=self.manager.manager_record)

    def test_each_person_is_stored_in_one_table(self):
        self.assertFalse(Employee.objects.filter(pk=self.manager.pk).exists())
        self.assertEqual(Manager.objects.get(pk=self.manager.pk).hire_date, date(2023, 5, 1))
        self.assertEqual(
            dict(Employee.objects.values_list('pk', 'system_role')),
            {self.hr.pk: 'HR', self.employee.pk: 'Employee'},
        )
        self.assertFalse(Manager.objects.filter(pk__in=[self.hr.pk, self.employee.pk]).exists())
        self.assertEqual(
            [self.hr.role, self.manager.role, self.employee.role],
            ['HR', 'Manager', 'Employee'],
        )

    def test_manager_hire_date_is_shown_and_can_be_changed_by_hr(self):
        client = APIClient()
        client.force_authenticate(self.hr)
        url = reverse('employee-detail', args=[self.manager.pk])
        self.assertEqual(str(client.get(url).data['hire_date']), '2023-05-01')
        response = client.patch(url, {'hire_date': '2022-03-01'}, format='json')
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(Manager.objects.get(pk=self.manager.pk).hire_date, date(2022, 3, 1))
