from datetime import date, datetime, time
from unittest.mock import patch

from django.test import SimpleTestCase
from django.urls import reverse
from rest_framework.test import APIClient, APITestCase

from accounts.models import (
    AttendanceRecord, Employee, LeaveRequest, LeaveType, Manager, Organization, User,
)

from . import rules, services

# December 2026: Sun 6 ... Thu 10, Fri 11, Sat 12, Sun 13.
SUNDAY = date(2026, 12, 13)
MONDAY = date(2026, 12, 14)
THURSDAY = date(2026, 12, 10)
FRIDAY = date(2026, 12, 11)
SATURDAY = date(2026, 12, 12)


def at(day, hour, minute=0):
    """Patch the server clock to this Saudi Arabia date and time."""
    moment = datetime(day.year, day.month, day.day, hour, minute, tzinfo=services.RIYADH)
    return patch.object(services, 'now', return_value=moment)


def make_user(org, email, department='IT'):
    return User.objects.create_user(
        email=email, password='Pass12345', org=org,
        first_name=email.split('@')[0].title(), last_name='Test', department=department,
    )


def make_employee(org, email, department='IT', role='Employee', hired=date(2024, 1, 1)):
    user = make_user(org, email, department)
    return Employee.objects.create(user=user, system_role=role, hire_date=hired)


class RulesTests(SimpleTestCase):
    def test_late_only_after_start_plus_grace(self):
        start = time(8, 0)
        self.assertFalse(rules.is_late(time(8, 15), start, 15))
        self.assertTrue(rules.is_late(time(8, 15, 1), start, 15))
        self.assertTrue(rules.is_late(time(8, 1), start, 0))
        self.assertFalse(rules.is_late(None, start, 15))

    def test_early_leave_only_before_end_minus_grace(self):
        end = time(16, 0)
        self.assertFalse(rules.left_early(time(15, 45), end, 15))
        self.assertTrue(rules.left_early(time(15, 44, 59), end, 15))
        self.assertFalse(rules.left_early(None, end, 15))

    def test_working_days_are_sunday_to_thursday(self):
        self.assertTrue(rules.is_working_day(SUNDAY))
        self.assertTrue(rules.is_working_day(THURSDAY))
        self.assertFalse(rules.is_working_day(FRIDAY))
        self.assertFalse(rules.is_working_day(SATURDAY))
        self.assertEqual(len(list(rules.working_days(date(2026, 12, 6), SUNDAY))), 6)

    def test_displayed_statuses(self):
        def record(check_in=time(8), check_out=time(16), late=False, early=False):
            return AttendanceRecord(check_in_time=check_in, check_out_time=check_out,
                                    is_late=late, left_early=early)

        past, today = THURSDAY, SUNDAY
        status = rules.day_status
        self.assertEqual(status(past, today, record(), on_leave=True), rules.ON_LEAVE)
        self.assertEqual(status(past, today, None), rules.ABSENT)
        self.assertEqual(status(today, today, record(check_out=None)), rules.CHECKED_IN)
        self.assertEqual(status(past, today, record(check_out=None)), rules.MISSING_CHECK_OUT)
        self.assertEqual(status(past, today, record()), rules.ON_TIME)
        self.assertEqual(status(past, today, record(late=True)), rules.LATE)
        self.assertEqual(status(past, today, record(early=True)), rules.EARLY_LEAVE)
        self.assertEqual(status(past, today, record(late=True, early=True)), 'Late, Early leave')
        self.assertIsNone(status(MONDAY, today, None))   # future days are not shown


class AttendanceApiTests(APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.org = Organization.objects.create(name='Acme')   # 08:00-16:00, 15 min grace
        cls.sara = make_employee(cls.org, 'sara@acme.test')
        cls.huda = make_employee(cls.org, 'huda@acme.test', department='Sales')
        cls.hr = make_employee(cls.org, 'hr@acme.test', department='HR', role='HR').user
        cls.manager = make_user(cls.org, 'boss@acme.test')
        Manager.objects.create(user=cls.manager)

        cls.other_org = Organization.objects.create(name='Other')
        cls.outsider = make_employee(cls.other_org, 'out@other.test')
        cls.other_hr = make_employee(cls.other_org, 'hr@other.test', role='HR').user

        cls.annual = LeaveType.objects.create(name='Annual', org=cls.org)

    def as_user(self, user):
        self.client.force_authenticate(user)

    def post(self, name, user=None):
        self.as_user(user or self.sara.user)
        return self.client.post(reverse(name))

    def get(self, name, user=None, **params):
        self.as_user(user or self.sara.user)
        return self.client.get(reverse(name), params)

    def record(self, day, check_in=time(8), check_out=time(16), late=False, early=False,
               employee=None):
        return AttendanceRecord.objects.create(
            employee=employee or self.sara, attendance_date=day, check_in_time=check_in,
            check_out_time=check_out, is_late=late, left_early=early,
        )

    def leave(self, start, end, status='Approved', employee=None):
        return LeaveRequest.objects.create(employee=employee or self.sara, leave_type=self.annual,
                                           status=status, start_date=start, end_date=end)

    # ----- check-in -----

    def test_check_in_creates_one_record_and_a_second_check_in_is_rejected(self):
        with at(SUNDAY, 8, 5):
            first = self.post('attendance-check-in')
            second = self.post('attendance-check-in')
        self.assertEqual(first.status_code, 201)
        self.assertEqual(first.data['state'], 'checked_in')
        self.assertEqual(first.data['check_in_time'], '08:05')
        self.assertEqual(second.status_code, 400)
        self.assertIn('already checked in', second.data['detail'])
        self.assertEqual(AttendanceRecord.objects.filter(employee=self.sara).count(), 1)

    def test_check_in_uses_the_server_time_not_the_client(self):
        with at(SUNDAY, 9, 0):
            self.as_user(self.sara.user)
            self.client.post(reverse('attendance-check-in'), {'check_in_time': '07:00'})
        record = AttendanceRecord.objects.get(employee=self.sara)
        self.assertEqual(record.check_in_time, time(9, 0))
        self.assertTrue(record.is_late)

    def test_check_in_on_friday_and_saturday_is_rejected(self):
        for day in (FRIDAY, SATURDAY):
            with at(day, 9):
                response = self.post('attendance-check-in')
            self.assertEqual(response.status_code, 400)
            self.assertEqual(response.data['detail'], rules.WEEKEND_MESSAGE)
        self.assertFalse(AttendanceRecord.objects.exists())

    def test_check_in_on_approved_leave_is_rejected(self):
        self.leave(date(2026, 12, 13), date(2026, 12, 15))
        with at(MONDAY, 8):
            response = self.post('attendance-check-in')
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.data['detail'], 'You are on approved leave today.')

    def test_pending_leave_does_not_block_check_in(self):
        self.leave(SUNDAY, SUNDAY, status='Pending')
        with at(SUNDAY, 8):
            self.assertEqual(self.post('attendance-check-in').status_code, 201)

    def test_is_late_only_after_start_plus_grace(self):
        with at(SUNDAY, 8, 15):
            self.post('attendance-check-in')
        with at(SUNDAY, 8, 16):
            self.post('attendance-check-in', self.huda.user)
        self.assertFalse(AttendanceRecord.objects.get(employee=self.sara).is_late)
        self.assertTrue(AttendanceRecord.objects.get(employee=self.huda).is_late)

    # ----- check-out -----

    def test_left_early_only_before_end_minus_grace(self):
        with at(SUNDAY, 8):
            self.post('attendance-check-in')
            self.post('attendance-check-in', self.huda.user)
        with at(SUNDAY, 15, 45):
            self.post('attendance-check-out')
        with at(SUNDAY, 15, 44):
            self.post('attendance-check-out', self.huda.user)
        self.assertFalse(AttendanceRecord.objects.get(employee=self.sara).left_early)
        self.assertTrue(AttendanceRecord.objects.get(employee=self.huda).left_early)

    def test_check_out_without_check_in_is_rejected(self):
        with at(SUNDAY, 16):
            response = self.post('attendance-check-out')
        self.assertEqual(response.status_code, 400)
        self.assertIn('check in before', response.data['detail'])

    def test_second_check_out_is_rejected(self):
        with at(SUNDAY, 8):
            self.post('attendance-check-in')
        with at(SUNDAY, 16):
            first = self.post('attendance-check-out')
        with at(SUNDAY, 17):
            second = self.post('attendance-check-out')
        self.assertEqual(first.status_code, 200)
        self.assertEqual(first.data['state'], 'checked_out')
        self.assertEqual(second.status_code, 400)
        self.assertEqual(AttendanceRecord.objects.get(employee=self.sara).check_out_time, time(16))

    def test_yesterdays_check_in_does_not_allow_check_out_today(self):
        self.record(THURSDAY, check_out=None)
        with at(SUNDAY, 16):
            self.assertEqual(self.post('attendance-check-out').status_code, 400)

    # ----- today -----

    def test_today_states(self):
        with at(SUNDAY, 7, 50):
            self.assertEqual(self.get('attendance-today').data['state'], 'not_checked_in')
            self.assertTrue(self.get('attendance-today').data['can_check_in'])
            self.post('attendance-check-in')
            data = self.get('attendance-today').data
            self.assertEqual(data['state'], 'checked_in')
            self.assertTrue(data['can_check_out'])
            self.assertEqual(data['status'], rules.CHECKED_IN)
        with at(SUNDAY, 16):
            self.post('attendance-check-out')
            data = self.get('attendance-today').data
            self.assertEqual(data['state'], 'checked_out')
            self.assertFalse(data['can_check_in'] or data['can_check_out'])
        with at(FRIDAY, 10):
            data = self.get('attendance-today').data
            self.assertEqual(data['state'], 'weekend')
            self.assertTrue(data['is_weekend'])
        self.leave(MONDAY, MONDAY)
        with at(MONDAY, 10):
            data = self.get('attendance-today').data
            self.assertEqual(data['state'], 'on_leave')
            self.assertTrue(data['on_leave'])
            self.assertFalse(data['can_check_in'])

    def test_today_includes_the_workday_hours(self):
        with at(SUNDAY, 7):
            data = self.get('attendance-today').data
        self.assertEqual((data['workday_start'], data['workday_end'], data['grace_minutes']),
                         ('08:00', '16:00', 15))

    # ----- monthly view -----

    def test_month_rows_statuses_and_summary(self):
        # Sun 6 .. Thu 10 last week, today is Sun 13 at 10:00.
        self.leave(date(2026, 12, 6), date(2026, 12, 6))                    # Sun 6: leave
        # Mon 7: no record -> Absent
        self.record(date(2026, 12, 8), check_in=time(9), late=True)          # Tue 8: Late
        self.record(date(2026, 12, 9), check_in=time(9), check_out=None, late=True)  # Wed 9
        self.record(THURSDAY, early=True)                                    # Thu 10: Early leave
        self.record(date(2026, 12, 3), late=True, early=True)                # Thu 3: both
        self.record(date(2026, 12, 2))                                       # Wed 2: On time
        self.record(SUNDAY, check_out=None)                                  # today
        with at(SUNDAY, 10):
            data = self.get('attendance-me', month='2026-12').data
        statuses = {row['date']: row['status'] for row in data['rows']}
        self.assertEqual(statuses['2026-12-06'], rules.ON_LEAVE)
        self.assertEqual(statuses['2026-12-07'], rules.ABSENT)
        self.assertEqual(statuses['2026-12-08'], rules.LATE)
        self.assertEqual(statuses['2026-12-09'], rules.MISSING_CHECK_OUT)
        self.assertEqual(statuses['2026-12-10'], rules.EARLY_LEAVE)
        self.assertEqual(statuses['2026-12-03'], 'Late, Early leave')
        self.assertEqual(statuses['2026-12-02'], rules.ON_TIME)
        self.assertEqual(statuses['2026-12-13'], rules.CHECKED_IN)
        self.assertEqual(statuses['2026-12-01'], rules.ABSENT)
        # Working days only, and nothing after today.
        self.assertNotIn('2026-12-11', statuses)
        self.assertNotIn('2026-12-14', statuses)
        self.assertEqual(len(data['rows']), 9)   # Tue 1 - Thu 3, Sun 6 - Thu 10, Sun 13
        # Late: 8, 9, 3. Missing check-out: 9. Absent: 1, 7.
        self.assertEqual(data['summary'], {'late': 3, 'missing_check_out': 1, 'absent': 2})

    def test_month_defaults_to_the_current_month_and_rejects_bad_values(self):
        with at(SUNDAY, 10):
            self.assertEqual(self.get('attendance-me').data['month'], '2026-12')
            self.assertEqual(self.get('attendance-me', month='2026-13').status_code, 400)
            self.assertEqual(self.get('attendance-me', month='abc').status_code, 400)
            self.assertEqual(self.get('attendance-me', month='2027-01').data['rows'], [])

    def test_days_before_the_hire_date_are_not_absent(self):
        self.sara.hire_date = date(2026, 12, 10)
        self.sara.save()
        with at(SUNDAY, 10):
            rows = self.get('attendance-me', month='2026-12').data['rows']
        self.assertEqual([row['date'] for row in rows], ['2026-12-10', '2026-12-13'])

    def test_leave_comes_from_leave_request_and_is_not_written_to_attendance(self):
        self.leave(THURSDAY, THURSDAY)
        with at(SUNDAY, 10):
            rows = self.get('attendance-me', month='2026-12').data['rows']
        self.assertEqual(next(r for r in rows if r['date'] == '2026-12-10')['status'], rules.ON_LEAVE)
        self.assertFalse(AttendanceRecord.objects.exists())
        field_names = {field.name for field in AttendanceRecord._meta.get_fields()}
        self.assertFalse(field_names & {'status', 'on_leave', 'leave', 'leave_request'})

    # ----- settings -----

    def test_changing_settings_does_not_change_existing_flags(self):
        with at(SUNDAY, 8, 20):
            self.post('attendance-check-in')   # late with 15 min grace
        self.as_user(self.hr)
        response = self.client.put(reverse('attendance-settings'),
                                   {'workday_start': '09:00', 'workday_end': '17:00', 'grace_minutes': 30},
                                   format='json')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data, {'workday_start': '09:00', 'workday_end': '17:00', 'grace_minutes': 30})
        self.assertTrue(AttendanceRecord.objects.get(employee=self.sara).is_late)

    def test_settings_validation(self):
        self.as_user(self.hr)
        url = reverse('attendance-settings')
        self.assertEqual(self.client.get(url).data,
                         {'workday_start': '08:00', 'workday_end': '16:00', 'grace_minutes': 15})
        bad = [
            {'workday_start': '16:00', 'workday_end': '08:00', 'grace_minutes': 15},
            {'workday_start': '08:00', 'workday_end': '08:00', 'grace_minutes': 15},
            {'workday_start': '08:00', 'workday_end': '16:00', 'grace_minutes': 121},
            {'workday_start': '08:00', 'workday_end': '16:00', 'grace_minutes': -1},
            {'workday_start': 'soon', 'workday_end': '16:00', 'grace_minutes': 15},
        ]
        for body in bad:
            self.assertEqual(self.client.put(url, body, format='json').status_code, 400, body)
        self.org.refresh_from_db()
        self.assertEqual(self.org.workday_end, time(16))

    # ----- HR correction -----

    def correct(self, employee, day, body, user=None):
        self.as_user(user or self.hr)
        url = reverse('attendance-correct', args=[employee.pk, day.isoformat()])
        return self.client.patch(url, body, format='json')

    def test_hr_correction_recalculates_flags(self):
        self.record(THURSDAY, check_in=time(9), check_out=time(12), late=True, early=True)
        with at(SUNDAY, 10):
            response = self.correct(self.sara, THURSDAY, {'check_in_time': '08:00', 'check_out_time': '16:00'})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['status'], rules.ON_TIME)
        record = AttendanceRecord.objects.get(employee=self.sara, attendance_date=THURSDAY)
        self.assertFalse(record.is_late or record.left_early)

    def test_hr_correction_uses_current_settings(self):
        self.record(THURSDAY, check_in=time(8, 20), late=True)
        Organization.objects.filter(pk=self.org.pk).update(grace_minutes=30)
        with at(SUNDAY, 10):
            self.correct(self.sara, THURSDAY, {'check_in_time': '08:20'})
        self.assertFalse(AttendanceRecord.objects.get(employee=self.sara, attendance_date=THURSDAY).is_late)

    def test_hr_correction_rejects_check_out_before_check_in(self):
        self.record(THURSDAY)
        with at(SUNDAY, 10):
            response = self.correct(self.sara, THURSDAY, {'check_out_time': '07:00'})
            same = self.correct(self.sara, THURSDAY, {'check_in_time': '10:00', 'check_out_time': '10:00'})
        self.assertEqual(response.status_code, 400)
        self.assertIn('check_out_time', response.data)
        self.assertEqual(same.status_code, 400)
        self.assertEqual(AttendanceRecord.objects.get(employee=self.sara).check_out_time, time(16))

    def test_hr_correction_creates_a_missing_record(self):
        with at(SUNDAY, 10):
            response = self.correct(self.sara, THURSDAY, {'check_in_time': '08:30', 'check_out_time': '16:00'})
            missing_in = self.correct(self.huda, THURSDAY, {'check_out_time': '16:00'})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['status'], rules.LATE)
        record = AttendanceRecord.objects.get(employee=self.sara, attendance_date=THURSDAY)
        self.assertTrue(record.is_late)
        self.assertEqual(missing_in.status_code, 400)
        self.assertFalse(AttendanceRecord.objects.filter(employee=self.huda).exists())

    def test_hr_correction_rejects_weekends_future_days_and_bad_dates(self):
        with at(SUNDAY, 10):
            self.assertEqual(self.correct(self.sara, FRIDAY, {'check_in_time': '08:00'}).status_code, 400)
            self.assertEqual(self.correct(self.sara, MONDAY, {'check_in_time': '08:00'}).status_code, 400)
            self.assertEqual(self.correct(self.sara, THURSDAY, {}).status_code, 400)
            self.as_user(self.hr)
            bad = self.client.patch(f'/api/attendance/{self.sara.pk}/2026-02-30/', {'check_in_time': '08:00'},
                                    format='json')
            self.assertEqual(bad.status_code, 400)

    # ----- HR list -----

    def test_hr_list_with_filters(self):
        self.record(THURSDAY)
        self.record(THURSDAY, employee=self.huda, late=True)
        with at(SUNDAY, 10):
            everyone = self.get('attendance-list', self.hr, month='2026-12').data
            sales = self.get('attendance-list', self.hr, month='2026-12', department='sales').data
            sara = self.get('attendance-list', self.hr, month='2026-12', employee=self.sara.pk).data
        self.assertEqual({p['employee_id'] for p in everyone['employees']}, {self.sara.pk, self.huda.pk})
        self.assertEqual({row['employee_id'] for row in sales['rows']}, {self.huda.pk})
        self.assertEqual({row['employee_id'] for row in sara['rows']}, {self.sara.pk})
        row = next(r for r in everyone['rows'] if r['employee_id'] == self.huda.pk and r['date'] == '2026-12-10')
        self.assertEqual((row['employee_name'], row['department'], row['status']), ('Huda Test', 'Sales', rules.LATE))
        self.assertEqual(everyone['rows'][0]['date'], '2026-12-13')   # newest first

    def test_late_warning_at_three_late_days_in_the_month(self):
        for day in (date(2026, 12, 1), date(2026, 12, 2)):
            self.record(day, late=True)
        self.record(date(2026, 11, 30), late=True)   # last month: not counted
        with at(SUNDAY, 10):
            before = self.get('attendance-list', self.hr).data['employees']
            self.record(date(2026, 12, 3), late=True)
            after = self.get('attendance-list', self.hr).data['employees']
        sara_before = next(p for p in before if p['employee_id'] == self.sara.pk)
        sara_after = next(p for p in after if p['employee_id'] == self.sara.pk)
        self.assertEqual((sara_before['late_count_this_month'], sara_before['late_warning']), (2, False))
        self.assertEqual((sara_after['late_count_this_month'], sara_after['late_warning']), (3, True))

    # ----- permissions -----

    def test_employees_cannot_use_hr_endpoints(self):
        self.as_user(self.sara.user)
        self.assertEqual(self.client.get(reverse('attendance-list')).status_code, 403)
        self.assertEqual(self.client.get(reverse('attendance-settings')).status_code, 403)
        self.assertEqual(self.correct(self.sara, THURSDAY, {'check_in_time': '08:00'}, user=self.sara.user).status_code, 403)

    def test_hr_cannot_see_or_change_another_organization(self):
        self.record(THURSDAY, employee=self.outsider)
        with at(SUNDAY, 10):
            data = self.get('attendance-list', self.hr, employee=self.outsider.pk).data
            response = self.correct(self.outsider, THURSDAY, {'check_in_time': '10:00'})
        self.assertEqual(data['rows'], [])
        self.assertEqual(response.status_code, 404)
        self.assertEqual(AttendanceRecord.objects.get(employee=self.outsider).check_in_time, time(8))
        # Settings changes stay in the HR user's own organization.
        self.as_user(self.other_hr)
        self.client.put(reverse('attendance-settings'),
                        {'workday_start': '07:00', 'workday_end': '15:00', 'grace_minutes': 0}, format='json')
        self.org.refresh_from_db()
        self.assertEqual(self.org.workday_start, time(8))

    def test_managers_and_hr_get_403_on_employee_endpoints(self):
        for user in (self.manager, self.hr):
            self.as_user(user)
            for name in ('attendance-check-in', 'attendance-check-out'):
                self.assertEqual(self.client.post(reverse(name)).status_code, 403)
            for name in ('attendance-today', 'attendance-me'):
                self.assertEqual(self.client.get(reverse(name)).status_code, 403)
        self.as_user(self.manager)
        self.assertEqual(self.client.get(reverse('attendance-list')).status_code, 403)
        self.assertEqual(self.client.get(reverse('attendance-settings')).status_code, 403)

    def test_anonymous_users_are_refused(self):
        self.assertEqual(APIClient().get(reverse('attendance-today')).status_code, 401)

    # ----- check-in window: from workday_start - 2h until workday_end (06:00-16:00 by default) -----

    def test_check_in_before_the_window_is_rejected(self):
        with at(SUNDAY, 0, 36):
            response = self.post('attendance-check-in')
            today = self.get('attendance-today').data
        self.assertEqual(response.status_code, 400)
        self.assertIn('Check-in opens at 06:00', response.data['detail'])
        self.assertFalse(AttendanceRecord.objects.exists())
        self.assertEqual(today['state'], 'too_early')
        self.assertFalse(today['can_check_in'])
        self.assertIn('06:00', today['message'])

    def test_check_in_at_the_window_edges(self):
        with at(SUNDAY, 6, 0):
            self.assertEqual(self.post('attendance-check-in').status_code, 201)
        with at(SUNDAY, 15, 59):
            self.assertEqual(self.post('attendance-check-in', self.huda.user).status_code, 201)

    def test_check_in_after_the_workday_ended_is_rejected(self):
        with at(SUNDAY, 16, 0):
            response = self.post('attendance-check-in')
            today = self.get('attendance-today').data
        self.assertEqual(response.status_code, 400)
        self.assertIn('closed for today', response.data['detail'])
        self.assertEqual(today['state'], 'check_in_closed')
        self.assertFalse(today['can_check_in'])

    def test_check_out_after_the_workday_is_still_allowed(self):
        with at(SUNDAY, 8):
            self.post('attendance-check-in')
        with at(SUNDAY, 18):
            response = self.post('attendance-check-out')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['status'], rules.ON_TIME)

    def test_window_follows_the_settings_and_never_goes_before_midnight(self):
        Organization.objects.filter(pk=self.org.pk).update(workday_start=time(1, 0))
        self.sara.user.org.refresh_from_db()
        self.assertEqual(rules.check_in_opens_at(time(1, 0)), time(0, 0))
        self.assertEqual(rules.check_in_opens_at(time(9, 30)), time(7, 30))
        with at(SUNDAY, 0, 5):
            self.assertEqual(self.post('attendance-check-in').status_code, 201)
