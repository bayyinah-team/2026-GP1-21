from datetime import date
from unittest.mock import patch

from django.test import SimpleTestCase
from django.urls import reverse
from rest_framework.test import APITestCase

from accounts.models import Employee, LeaveRequest, LeaveType, Manager, Organization, User
from attendance import rules as attendance_rules
from attendance import services as attendance_services

from . import rules, services

# December 2026: Sun 13 ... Thu 17, Fri 18, Sat 19, Sun 20.
TODAY = date(2026, 12, 13)


def make_user(org, email):
    return User.objects.create_user(
        email=email, password='Pass12345', org=org,
        first_name=email.split('@')[0].title(), last_name='Test', department='IT',
    )


def make_employee(org, email, manager=None, role='Employee', hired=date(2024, 1, 1)):
    return Employee.objects.create(
        user=make_user(org, email), system_role=role, hire_date=hired, manager=manager,
    )


class AnnualEntitlementTests(SimpleTestCase):
    """Saudi Labor Law, art. 109: 21 days, 30 after five consecutive years."""

    def test_21_days_before_five_full_years_and_30_from_the_fifth_anniversary(self):
        hired = date(2020, 3, 10)
        self.assertEqual(rules.annual_entitlement(hired, date(2020, 3, 10)), 21)
        self.assertEqual(rules.annual_entitlement(hired, date(2025, 3, 9)), 21)    # 4 years, 364 days
        self.assertEqual(rules.annual_entitlement(hired, date(2025, 3, 10)), 30)   # 5 full years
        self.assertEqual(rules.annual_entitlement(hired, date(2031, 1, 1)), 30)

    def test_service_year_runs_from_one_anniversary_to_the_day_before_the_next(self):
        hired = date(2023, 5, 1)
        self.assertEqual(rules.service_year(hired, date(2026, 12, 13)), (date(2026, 5, 1), date(2027, 4, 30)))
        self.assertEqual(rules.service_year(hired, date(2026, 4, 30)), (date(2025, 5, 1), date(2026, 4, 30)))
        self.assertEqual(rules.service_year(hired, hired), (date(2023, 5, 1), date(2024, 4, 30)))

    def test_hired_on_29_february(self):
        hired = date(2024, 2, 29)
        self.assertEqual(rules.completed_years(hired, date(2025, 2, 27)), 0)
        self.assertEqual(rules.completed_years(hired, date(2025, 2, 28)), 1)
        self.assertEqual(rules.service_year(hired, date(2025, 6, 1)), (date(2025, 2, 28), date(2026, 2, 27)))

    def test_leave_counts_working_days_only(self):
        # Sun 13 to Sun 20 December: Fri 18 and Sat 19 are not counted.
        self.assertEqual(len(rules.leave_working_days(date(2026, 12, 13), date(2026, 12, 20))), 6)
        self.assertEqual(rules.leave_working_days(date(2026, 12, 18), date(2026, 12, 19)), [])

    def test_days_are_split_by_service_year(self):
        hired = date(2024, 12, 15)
        days = rules.leave_working_days(date(2026, 12, 13), date(2026, 12, 17))
        groups = rules.days_by_service_year(hired, days)
        self.assertEqual(len(groups[date(2025, 12, 15)]), 2)   # Sun 13, Mon 14
        self.assertEqual(len(groups[date(2026, 12, 15)]), 3)   # Tue 15 - Thu 17


@patch.object(services, 'today', return_value=TODAY)
class LeaveApiTests(APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.org = Organization.objects.create(name='Acme')
        cls.boss_user = make_user(cls.org, 'boss@acme.test')
        cls.boss = Manager.objects.create(user=cls.boss_user)
        cls.other_boss = Manager.objects.create(user=make_user(cls.org, 'boss2@acme.test'))
        cls.sara = make_employee(cls.org, 'sara@acme.test', cls.boss, hired=date(2024, 1, 1))
        cls.huda = make_employee(cls.org, 'huda@acme.test', cls.boss, hired=date(2019, 6, 1))
        cls.noura = make_employee(cls.org, 'noura@acme.test', cls.other_boss)
        cls.hr = make_employee(cls.org, 'hr@acme.test', role='HR').user

        cls.other_org = Organization.objects.create(name='Other')
        cls.other_hr = make_employee(cls.other_org, 'hr@other.test', role='HR').user

    def as_user(self, user):
        self.client.force_authenticate(user)

    def annual(self):
        return services.annual_leave_type(self.org)

    def submit(self, start, end, leave_type=None, user=None, note=''):
        self.as_user(user or self.sara.user)
        return self.client.post(reverse('leave-me'), {
            'leave_type_id': (leave_type or self.annual()).pk,
            'start_date': start.isoformat(), 'end_date': end.isoformat(), 'note': note,
        }, format='json')

    # ----- leave types (backlog 59) -----

    def test_every_organization_gets_an_annual_leave_type_with_the_legal_minimums(self, _today):
        self.as_user(self.sara.user)
        response = self.client.get(reverse('leave-types'))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data[0]['name'], 'Annual leave')
        self.assertTrue(response.data[0]['is_annual'])
        self.assertEqual(response.data[0]['limit_days'], 21)
        self.assertEqual(response.data[0]['limit_days_after_five_years'], 30)
        self.assertEqual(LeaveType.objects.filter(org=self.org, is_annual=True).count(), 1)

    def test_leave_types_need_a_signed_in_user(self, _today):
        self.assertEqual(self.client.get(reverse('leave-types')).status_code, 401)
        self.assertEqual(self.client.post(reverse('leave-types'), {}, format='json').status_code, 401)

    def test_hr_adds_a_leave_type_with_a_yearly_limit(self, _today):
        self.as_user(self.hr)
        response = self.client.post(reverse('leave-types'), {'name': 'Marriage leave', 'limit_days': 5}, format='json')
        self.assertEqual(response.status_code, 201)
        self.assertEqual(LeaveType.objects.get(pk=response.data['id']).org, self.org)

    def test_leave_type_name_must_be_new_and_limit_not_negative(self, _today):
        self.as_user(self.hr)
        self.client.post(reverse('leave-types'), {'name': 'Sick leave', 'limit_days': 30}, format='json')
        duplicate = self.client.post(reverse('leave-types'), {'name': ' sick LEAVE ', 'limit_days': 3}, format='json')
        self.assertIn('name', duplicate.data)
        empty = self.client.post(reverse('leave-types'), {'name': '', 'limit_days': -1}, format='json')
        self.assertEqual(empty.status_code, 400)
        self.assertIn('name', empty.data)
        self.assertIn('limit_days', empty.data)

    def test_the_same_name_is_allowed_in_another_organization(self, _today):
        self.as_user(self.other_hr)
        response = self.client.post(reverse('leave-types'), {'name': 'Annual leave 2', 'limit_days': 1}, format='json')
        self.assertEqual(response.status_code, 201)
        self.as_user(self.hr)
        response = self.client.post(reverse('leave-types'), {'name': 'Annual leave 2', 'limit_days': 1}, format='json')
        self.assertEqual(response.status_code, 201)

    def test_only_hr_adds_leave_types(self, _today):
        self.as_user(self.sara.user)
        response = self.client.post(reverse('leave-types'), {'name': 'Extra', 'limit_days': 99}, format='json')
        self.assertEqual(response.status_code, 403)

    def edit_annual(self, body):
        self.as_user(self.hr)
        return self.client.patch(reverse('leave-type-detail', args=[self.annual().pk]), body, format='json')

    def test_hr_can_raise_annual_leave_and_employees_get_the_new_days(self, _today):
        response = self.edit_annual({'limit_days': 25, 'limit_days_after_five_years': 35})
        self.assertEqual(response.status_code, 200)
        self.assertEqual((response.data['limit_days'], response.data['limit_days_after_five_years']), (25, 35))
        sara = next(b for b in services.balances(self.sara) if b['is_annual'])   # 2 full years
        huda = next(b for b in services.balances(self.huda) if b['is_annual'])   # 7 full years
        self.assertEqual((sara['limit_days'], huda['limit_days']), (25, 35))

    def test_annual_leave_cannot_go_below_the_labor_law_minimums(self, _today):
        response = self.edit_annual({'limit_days': 20, 'limit_days_after_five_years': 29})
        self.assertEqual(response.status_code, 400)
        self.assertIn('21', response.data['limit_days'])
        self.assertIn('30', response.data['limit_days_after_five_years'])
        annual = self.annual()
        annual.refresh_from_db()
        self.assertEqual((annual.limit_days, annual.limit_days_after_five_years), (21, 30))

    def test_annual_leave_after_five_years_cannot_be_less_than_before(self, _today):
        response = self.edit_annual({'limit_days': 32, 'limit_days_after_five_years': 30})
        self.assertEqual(response.status_code, 400)
        self.assertIn('limit_days_after_five_years', response.data)

    def test_only_annual_leave_has_a_limit_after_five_years(self, _today):
        sick = LeaveType.objects.create(org=self.org, name='Sick leave', limit_days=5)
        self.as_user(self.hr)
        response = self.client.patch(reverse('leave-type-detail', args=[sick.pk]),
                                     {'limit_days_after_five_years': 40}, format='json')
        self.assertEqual(response.status_code, 400)

    def test_entitlement_never_goes_below_the_legal_minimum(self, _ignored=None):
        hired = date(2020, 3, 10)
        self.assertEqual(rules.annual_entitlement(hired, date(2024, 1, 1), 10, 10), 21)
        self.assertEqual(rules.annual_entitlement(hired, date(2026, 1, 1), 10, 10), 30)

    def test_hr_cannot_edit_another_organizations_type(self, _today):
        self.as_user(self.other_hr)
        response = self.client.patch(reverse('leave-type-detail', args=[self.annual().pk]), {'name': 'X'}, format='json')
        self.assertEqual(response.status_code, 404)

    def test_a_new_limit_applies_to_requests_submitted_after_the_change(self, _today):
        sick = LeaveType.objects.create(org=self.org, name='Sick leave', limit_days=5)
        self.assertEqual(self.submit(date(2026, 12, 13), date(2026, 12, 17), sick).status_code, 201)  # 5 days
        self.as_user(self.hr)
        self.client.patch(reverse('leave-type-detail', args=[sick.pk]), {'limit_days': 3}, format='json')
        self.assertTrue(LeaveRequest.objects.filter(leave_type=sick, status='Pending').exists())  # unchanged
        self.assertEqual(self.submit(date(2026, 12, 20), date(2026, 12, 20), sick).status_code, 400)

    # ----- submitting (backlog 60) -----

    def test_a_valid_request_is_saved_as_pending(self, _today):
        response = self.submit(date(2026, 12, 13), date(2026, 12, 20), note='Family trip')
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.data['status'], 'Pending')
        self.assertEqual(response.data['working_days'], 6)
        self.assertEqual(response.data['note'], 'Family trip')

    def test_end_date_before_start_date_is_rejected(self, _today):
        response = self.submit(date(2026, 12, 15), date(2026, 12, 14))
        self.assertEqual(response.status_code, 400)
        self.assertIn('end_date', response.data)

    def test_missing_fields_are_reported(self, _today):
        self.as_user(self.sara.user)
        response = self.client.post(reverse('leave-me'), {}, format='json')
        self.assertEqual(response.status_code, 400)
        for field in ('leave_type_id', 'start_date', 'end_date'):
            self.assertIn(field, response.data)

    def test_a_period_with_only_a_weekend_is_rejected(self, _today):
        response = self.submit(date(2026, 12, 18), date(2026, 12, 19))
        self.assertEqual(response.status_code, 400)
        self.assertIn('no working days', response.data['end_date'])

    def test_overlapping_requests_are_rejected(self, _today):
        self.submit(date(2026, 12, 13), date(2026, 12, 15))
        response = self.submit(date(2026, 12, 15), date(2026, 12, 16))
        self.assertEqual(response.status_code, 400)
        self.assertIn('overlaps', response.data['detail'])

    def test_a_rejected_request_does_not_block_the_same_dates(self, _today):
        LeaveRequest.objects.create(employee=self.sara, leave_type=self.annual(), status='Rejected',
                                    start_date=date(2026, 12, 13), end_date=date(2026, 12, 15))
        self.assertEqual(self.submit(date(2026, 12, 13), date(2026, 12, 15)).status_code, 201)

    def test_annual_leave_cannot_go_over_21_days_before_five_years(self, _today):
        # Sara: hired 1 Jan 2024, service year 1 Jan 2026 - 31 Dec 2026, 21 days.
        LeaveRequest.objects.create(employee=self.sara, leave_type=self.annual(), status='Approved',
                                    start_date=date(2026, 3, 1), end_date=date(2026, 3, 26))   # 20 working days
        self.assertEqual(self.submit(date(2026, 12, 13), date(2026, 12, 14)).status_code, 400)   # 2 days
        self.assertEqual(self.submit(date(2026, 12, 13), date(2026, 12, 13)).status_code, 201)   # 1 day

    def test_annual_leave_is_30_days_after_five_years(self, _today):
        # Huda: hired 1 Jun 2019, so 7 full years: 30 days.
        self.as_user(self.huda.user)
        balances = self.client.get(reverse('leave-me')).data['balances']
        annual = next(b for b in balances if b['is_annual'])
        self.assertEqual(annual['limit_days'], 30)
        self.assertEqual(annual['year_start'], '2026-06-01')
        sara = next(b for b in services.balances(self.sara) if b['is_annual'])
        self.assertEqual(sara['limit_days'], 21)

    def test_the_balance_is_checked_for_each_service_year(self, _today):
        # Sara's new service year starts on 1 Jan 2027: a request that crosses it
        # takes the days of 2026 from the old year only.
        LeaveRequest.objects.create(employee=self.sara, leave_type=self.annual(), status='Approved',
                                    start_date=date(2026, 3, 1), end_date=date(2026, 3, 26))   # 20 of 21
        response = self.submit(date(2026, 12, 31), date(2027, 1, 7))   # Thu 31 Dec + 4 days of 2027
        self.assertEqual(response.status_code, 201)

    def test_pending_requests_hold_their_days(self, _today):
        LeaveRequest.objects.create(employee=self.sara, leave_type=self.annual(), status='Pending',
                                    start_date=date(2026, 3, 1), end_date=date(2026, 3, 26))
        self.assertEqual(self.submit(date(2026, 12, 13), date(2026, 12, 14)).status_code, 400)

    def test_leave_cannot_start_before_the_hire_date(self, _today):
        response = self.submit(date(2023, 12, 31), date(2024, 1, 2))
        self.assertEqual(response.status_code, 400)
        self.assertIn('start_date', response.data)

    def test_leave_type_of_another_organization_is_rejected(self, _today):
        other = services.annual_leave_type(self.other_org)
        response = self.submit(date(2026, 12, 13), date(2026, 12, 13), other)
        self.assertEqual(response.status_code, 400)
        self.assertIn('leave_type_id', response.data)

    def test_only_employees_submit_requests(self, _today):
        for user in (self.boss_user, self.hr):
            self.assertEqual(self.submit(date(2026, 12, 13), date(2026, 12, 13), user=user).status_code, 403)

    # ----- viewing and cancelling (backlog 61) -----

    def test_employee_sees_only_their_requests_and_statuses(self, _today):
        self.submit(date(2026, 12, 13), date(2026, 12, 13))
        self.submit(date(2026, 12, 14), date(2026, 12, 14), user=self.huda.user)
        self.as_user(self.sara.user)
        data = self.client.get(reverse('leave-me')).data
        self.assertEqual(len(data['requests']), 1)
        self.assertEqual(data['requests'][0]['status'], 'Pending')
        annual = next(b for b in data['balances'] if b['is_annual'])
        self.assertEqual((annual['used_days'], annual['remaining_days']), (1, 20))

    def test_a_pending_request_can_be_cancelled_but_not_a_reviewed_one(self, _today):
        pending = self.submit(date(2026, 12, 13), date(2026, 12, 13)).data['id']
        approved = LeaveRequest.objects.create(employee=self.sara, leave_type=self.annual(), status='Approved',
                                               start_date=date(2026, 12, 20), end_date=date(2026, 12, 20))
        self.as_user(self.sara.user)
        self.assertEqual(self.client.delete(reverse('leave-me-detail', args=[pending])).status_code, 204)
        self.assertEqual(self.client.delete(reverse('leave-me-detail', args=[approved.pk])).status_code, 400)
        self.as_user(self.huda.user)
        self.assertEqual(self.client.delete(reverse('leave-me-detail', args=[approved.pk])).status_code, 404)

    # ----- reviewing (backlog 62) -----

    def test_manager_sees_team_requests_with_balance_and_who_else_is_away(self, _today):
        self.submit(date(2026, 12, 13), date(2026, 12, 15), note='Trip')
        self.submit(date(2026, 12, 14), date(2026, 12, 14), user=self.huda.user)
        self.submit(date(2026, 12, 14), date(2026, 12, 14), user=self.noura.user)   # another team
        self.as_user(self.boss_user)
        rows = self.client.get(reverse('leave-team')).data
        self.assertEqual(len(rows), 2)
        sara = next(r for r in rows if r['employee_name'].startswith('Sara'))
        self.assertEqual(sara['note'], 'Trip')
        self.assertEqual(sara['balance']['remaining_days'], 18)
        self.assertEqual([a['employee_name'] for a in sara['team_absences']], ['Huda Test'])

    def test_manager_approves_or_rejects_a_pending_request(self, _today):
        first = self.submit(date(2026, 12, 13), date(2026, 12, 13)).data['id']
        second = self.submit(date(2026, 12, 14), date(2026, 12, 14)).data['id']
        self.as_user(self.boss_user)
        approve = self.client.post(reverse('leave-review', args=[first]), {'decision': 'approve'}, format='json')
        reject = self.client.post(reverse('leave-review', args=[second]), {'decision': 'reject'}, format='json')
        self.assertEqual(approve.data['status'], 'Approved')
        self.assertEqual(reject.data['status'], 'Rejected')
        again = self.client.post(reverse('leave-review', args=[first]), {'decision': 'reject'}, format='json')
        self.assertEqual(again.status_code, 400)

    def test_only_the_employees_manager_reviews(self, _today):
        leave = self.submit(date(2026, 12, 13), date(2026, 12, 13)).data['id']
        self.as_user(self.other_boss.user)
        response = self.client.post(reverse('leave-review', args=[leave]), {'decision': 'approve'}, format='json')
        self.assertEqual(response.status_code, 404)
        self.as_user(self.hr)
        response = self.client.post(reverse('leave-review', args=[leave]), {'decision': 'approve'}, format='json')
        self.assertEqual(response.status_code, 403)

    def test_approved_leave_shows_as_on_leave_in_attendance(self, _today):
        leave = self.submit(date(2026, 12, 10), date(2026, 12, 10)).data['id']
        self.as_user(self.boss_user)
        self.client.post(reverse('leave-review', args=[leave]), {'decision': 'approve'}, format='json')
        with patch.object(attendance_services, 'today', return_value=TODAY):
            rows = attendance_services.employee_rows([self.sara], date(2026, 12, 10), date(2026, 12, 10))
        self.assertEqual(rows[self.sara.pk][0]['status'], attendance_rules.ON_LEAVE)
