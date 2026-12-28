from datetime import date, time
from io import StringIO
from decimal import Decimal
from unittest.mock import patch

from django.core.management import call_command
from django.test import SimpleTestCase, override_settings
from django.urls import reverse
from rest_framework.test import APIClient, APITestCase

from accounts.models import (
    BurnoutPrediction, BurnoutSurvey, Employee, EmployeeSkill, LeaveRequest, LeaveType, Manager, MeetingSchedule, Organization,
    Skill, Task, TaskSkill, User,
)

from . import choices, evaluation, rules, semantic
from .models import RecommendationCandidate

# A Sunday, so the period Sun -> Tue has 3 working days = 24 hours.
START = date(2026, 11, 1)
END = date(2026, 11, 3)
# The tests run as if today were the Thursday before that Sunday.
TODAY = date(2026, 10, 29)


def set_today(test, day=TODAY):
    patcher = patch('recommendations.services.today', return_value=day)
    patcher.start()
    test.addCleanup(patcher.stop)


class RulesTests(SimpleTestCase):
    def test_level_value(self):
        self.assertEqual(rules.level_value('Advanced'), 3)
        self.assertEqual(rules.level_value(' expert '), 4)
        self.assertEqual(rules.level_value(None), 1)   # missing = lowest
        self.assertEqual(rules.level_value('guru'), 1)  # unknown = lowest

    def test_weekend_is_not_working_time(self):
        self.assertEqual(rules.working_days(START, END), 3)
        friday, saturday = date(2026, 11, 6), date(2026, 11, 7)
        self.assertEqual(rules.working_days(friday, saturday), 0)
        self.assertEqual(rules.capacity_hours(START, END), 24)

    def test_skill_gaps(self):
        required = [(1, 'Python', 2), (2, 'SQL', 1)]
        self.assertEqual(rules.skill_gaps({1: 3, 2: 1}, required), [])
        self.assertEqual(rules.skill_gaps({1: 1, 2: 1}, required), ['Python level too low'])
        self.assertEqual(rules.skill_gaps({}, required), ['missing Python', 'missing SQL'])

    def test_exclusion_reasons(self):
        self.assertIn('leave', rules.exclusion_reason(True, [], 0))
        self.assertIn('No working days', rules.exclusion_reason(False, [], 0))
        self.assertIn('Skills', rules.exclusion_reason(False, ['missing SQL'], 24))
        self.assertIsNone(rules.exclusion_reason(True, [], 8))  # partial leave: still eligible

    def test_free_hours_are_a_hard_condition(self):
        self.assertEqual(rules.remaining_hours(24, 30), 0)  # never below 0
        # Fully busy: excluded even when the new task's hours are not known.
        self.assertIn('No free working hours', rules.exclusion_reason(False, [], 40, busy_hours=40))
        self.assertEqual(rules.exclusion_reason(False, [], 40, busy_hours=35, task_hours=10),
                         'Insufficient available working hours (10h needed, 5h free)')
        self.assertIsNone(rules.exclusion_reason(False, [], 40, busy_hours=30, task_hours=10))  # exactly 10h
        # Partial leave with enough time left is still eligible.
        self.assertIsNone(rules.exclusion_reason(True, [], 16, busy_hours=0, task_hours=10))
        # Missing skills are reported first.
        self.assertIn('Skills', rules.exclusion_reason(False, ['missing SQL'], 40, 40, 10))

    def test_score_is_between_0_and_1_and_comes_with_reasons(self):
        required = [(1, 'Python', 2)]
        best, reasons = rules.score({1: 4}, required, [], 5, 5, 0, 24)
        worst, _ = rules.score({1: 1}, required, [], 0, 5, 24, 24)
        self.assertEqual(best, 1.0)
        self.assertGreaterEqual(worst, 0)
        self.assertEqual(len(reasons), 3)

    def test_meaning_adds_a_factor_and_a_reason(self):
        required = [(1, 'Python', 2)]
        without, reasons = rules.score({1: 3}, required, [], 1, 2, 0, 24)
        similar, more_reasons = rules.score({1: 3}, required, [], 1, 2, 0, 24, meaning=0.9)
        unrelated, _ = rules.score({1: 3}, required, [], 1, 2, 0, 24, meaning=0.0)
        self.assertGreater(similar, unrelated)
        self.assertEqual(len(more_reasons), len(reasons) + 1)
        self.assertIn('90% similar', more_reasons[-1])

    def test_no_listed_skills_means_skill_and_experience_are_not_counted(self):
        # Nothing to compare against: only free time decides, not a made-up 1 or 0.
        score, reasons = rules.score({}, [], [], 0, 0, 6, 24)
        self.assertEqual(score, 0.75)  # 1 - 6/24
        self.assertFalse(any('finished task' in reason for reason in reasons))

    def test_experience_is_left_out_when_nobody_in_the_team_has_any(self):
        required = [(1, 'Python', 2)]
        score, _ = rules.score({1: 4}, required, [], 0, 0, 0, 24)
        self.assertEqual(score, 1.0)  # skill 4/4 and free time 1; experience unknown

    def test_lighter_workload_ranks_higher_when_all_else_is_equal(self):
        required = [(1, 'Python', 2)]
        free, _ = rules.score({1: 3}, required, [], 1, 2, 0, 24)
        busy, _ = rules.score({1: 3}, required, [], 1, 2, 18, 24)
        self.assertGreater(free, busy)

    def test_burnout_multiplier_is_the_bat_scale_turned_around(self):
        self.assertEqual([rules.burnout_multiplier(n) for n in (1, 3, 5)], [1, 0.5, 0])

    def test_high_burnout_lowers_the_score_and_says_why(self):
        required = [(1, 'Python', 2)]
        normal, reasons = rules.score({1: 4}, required, [], 5, 5, 0, 24)
        high, more = rules.score({1: 4}, required, [], 5, 5, 0, 24, high_burnout=('2026-10-01', 3.0))
        higher, _ = rules.score({1: 4}, required, [], 5, 5, 0, 24, high_burnout=('2026-10-01', 4.2))
        self.assertEqual((normal, high, higher), (1.0, 0.5, 0.2))  # a worse result lowers it more
        self.assertIn('from 100% to 50%', more[0])  # shown first
        self.assertEqual(more[1:], reasons)

    def test_weights_skip_unknown_factors(self):
        factors = {'availability': 1.0, 'skill': 0.5, 'experience': None, 'similarity': None}
        self.assertEqual(rules.combine(factors), 0.75)
        self.assertEqual(rules.combine(factors, {'availability': 3, 'skill': 1, 'experience': 9, 'similarity': 9}), 0.875)
        self.assertEqual(rules.combine({'similarity': None}), 0)


class SemanticTests(SimpleTestCase):
    def test_nothing_to_compare_gives_no_scores(self):
        self.assertEqual(semantic.similarities('', {1: 'Built a report'}), {})
        self.assertEqual(semantic.similarities('Sales report', {1: '   '}), {})

    def test_missing_model_does_not_break_the_recommendation(self):
        with patch.object(semantic, 'get_model', side_effect=ImportError):
            self.assertEqual(semantic.similarities('Sales report', {1: 'Built a report'}), {})

    def test_failed_encoding_does_not_break_the_recommendation(self):
        class BrokenModel:
            def encode(self, *args, **kwargs):
                raise RuntimeError('out of memory')

        with patch.object(semantic, 'get_model', return_value=BrokenModel()):
            self.assertEqual(semantic.similarities('Sales report', {1: 'Built a report'}), {})


def make_user(org, email, role, department='IT'):
    return User.objects.create_user(
        email=email, password='Pass12345', org=org,
        first_name=email.split('@')[0].title(), last_name='Test', job_title=f'{role} title',
        department=department,
    )


class RecommendTeam:
    """manager1's team (IT department): sara, huda, noura, maha, reem.
    manager2's team (Sales department): other."""

    @classmethod
    def setUpTestData(cls):
        org = Organization.objects.create(name='Acme')
        cls.manager1 = make_user(org, 'manager1@acme.test', 'Manager')
        cls.manager2 = make_user(org, 'manager2@acme.test', 'Manager', 'Sales')
        cls.hr = make_user(org, 'hr@acme.test', 'HR')
        boss1 = Manager.objects.create(user=cls.manager1)
        boss2 = Manager.objects.create(user=cls.manager2)

        def employee(name, boss, department='IT'):
            user = make_user(org, f'{name}@acme.test', 'Employee', department)
            return Employee.objects.create(user=user, system_role='Employee', hire_date=date(2024, 1, 1), manager=boss)

        cls.sara = employee('sara', boss1)
        cls.huda = employee('huda', boss1)
        cls.noura = employee('noura', boss1)
        cls.maha = employee('maha', boss1)
        cls.reem = employee('reem', boss1)
        cls.other = employee('other', boss2, 'Sales')

        cls.python = Skill.objects.create(name='Python')
        cls.react = Skill.objects.create(name='React')
        for person, level in [(cls.sara, 'advanced'), (cls.huda, 'intermediate'),
                              (cls.noura, 'expert'), (cls.reem, 'expert'), (cls.other, 'expert')]:
            EmployeeSkill.objects.create(employee=person, skill=cls.python, skill_level=level)
        EmployeeSkill.objects.create(employee=cls.maha, skill=cls.react, skill_level='expert')

        def task(person, hours, status='todo', start=START, end=END):
            return Task.objects.create(title='t', employee=person, estimated_hours=hours,
                                       status=status, start_date=start, due_date=end)

        task(cls.noura, 22)            # 2h left in the period
        task(cls.sara, 10)             # busier than huda
        task(cls.huda, 40, status='completed')                   # finished: not workload
        task(cls.huda, 40, start=date(2026, 12, 1), end=date(2026, 12, 5))  # other period
        for _ in range(3):             # huda's experience with Python
            done = task(cls.huda, 2, status='completed', start=date(2026, 9, 1), end=date(2026, 9, 2))
            TaskSkill.objects.create(task=done, skill=cls.python)

        annual = LeaveType.objects.create(name='Annual', org=org)
        LeaveRequest.objects.create(employee=cls.reem, leave_type=annual, status='Approved',
                                    start_date=date(2026, 10, 30), end_date=date(2026, 11, 5))
        LeaveRequest.objects.create(employee=cls.sara, leave_type=annual, status='Pending',
                                    start_date=START, end_date=END)  # not approved: ignored

    def setUp(self):
        set_today(self)

    def ask(self, user, **changes):
        self.client.force_authenticate(user)
        body = {
            'skills': [{'skill_id': self.python.pk, 'level': 'intermediate'}],
            'start_date': str(START), 'due_date': str(END),
            'estimated_hours': 1,
        }
        body.update(changes)
        return self.client.post(reverse('recommend-employees'), body, format='json')


@override_settings(ROOT_URLCONF='recommendations.urls')
class RecommendApiTests(RecommendTeam, APITestCase):
    def test_manager_gets_eligible_team_members_ranked(self):
        response = self.ask(self.manager1)
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.data['eligible_found'])
        names = [r['first_name'] for r in response.data['recommended']]
        self.assertEqual(names, ['Huda', 'Sara', 'Noura'])  # huda: free + more experience; noura: almost full
        self.assertTrue(all(r['reasons'] for r in response.data['recommended']))

    def test_excluded_members_come_with_the_reason(self):
        excluded = {e['first_name']: e['reason'] for e in self.ask(self.manager1).data['excluded']}
        self.assertIn('missing Python', excluded['Maha'])
        self.assertIn('leave', excluded['Reem'])

    def test_only_the_managers_own_team_is_considered(self):
        data = self.ask(self.manager1).data
        everyone = [p['first_name'] for p in data['recommended'] + data['excluded']]
        self.assertNotIn('Other', everyone)
        data = self.ask(self.manager2).data
        self.assertEqual([r['first_name'] for r in data['recommended']], ['Other'])

    def test_finished_tasks_and_other_periods_are_not_workload(self):
        huda = self.ask(self.manager1).data['recommended'][0]
        self.assertIn('Workload 0%', huda['reasons'][2])

    def test_higher_level_excludes_lower_skilled_members(self):
        data = self.ask(self.manager1, skills=[
            {'skill_id': self.python.pk, 'level': 'advanced'},
        ]).data
        excluded = {e['first_name']: e['reason'] for e in data['excluded']}
        self.assertIn('Python level too low', excluded['Huda'])

    def test_similar_past_work_raises_the_score(self):
        # Pretend Sentence Transformers found sara's past work very close to the task.
        before = {r['first_name']: r['score'] for r in self.ask(self.manager1).data['recommended']}
        fake = {self.sara.pk: 1.0, self.huda.pk: 0.0}
        with patch('recommendations.services.semantic.similarities', return_value=fake) as similarities:
            data = self.ask(self.manager1, title='Sales dashboard', description='Charts of revenue').data
        after = {r['first_name']: r for r in data['recommended']}
        self.assertEqual(similarities.call_args.args[0], 'Sales dashboard. Charts of revenue')
        self.assertGreater(after['Sara']['score'], before['Sara'])
        self.assertLess(after['Huda']['score'], before['Huda'])
        self.assertIn('100% similar', ' | '.join(after['Sara']['reasons']))

    def test_new_employee_without_past_work_gets_the_average_similarity(self):
        # Cold start: Huda has no past work to compare. She is not counted as
        # unrelated (0) and gains nothing either: she gets the others' average.
        fake = {self.sara.pk: 0.8, self.noura.pk: 0.4}
        with patch('recommendations.services.semantic.similarities', return_value=fake):
            data = self.ask(self.manager1, title='Sales dashboard').data
        with patch('recommendations.services.semantic.similarities', return_value={**fake, self.huda.pk: 0.6}):
            same = self.ask(self.manager1, title='Sales dashboard').data
        huda = {r['first_name']: r for r in data['recommended']}['Huda']
        self.assertEqual(self.scores(data), self.scores(same))
        self.assertIn('No past work to compare, so the average of the other candidates was used (60%)',
                      huda['reasons'])

    def test_similar_past_work_never_ranks_below_an_equal_colleague_without_past_work(self):
        # Two equal employees; only the second one has past work, 60% similar.
        boss = Manager.objects.get(user=self.manager2)
        for name in ('newcomer', 'similar'):
            person = Employee.objects.create(
                user=make_user(self.maha.user.org, f'{name}@acme.test', 'Employee'),
                system_role='Employee', hire_date=date(2024, 1, 1), manager=boss)
            EmployeeSkill.objects.create(employee=person, skill=self.python, skill_level='advanced')
        with patch('recommendations.services.semantic.similarities', return_value={person.pk: 0.6}):
            data = self.ask(self.manager2, title='Sales dashboard').data
        names = [r['first_name'] for r in data['recommended']]
        self.assertLess(names.index('Similar'), names.index('Newcomer'))

    def test_only_people_the_manager_can_assign_are_recommended(self):
        # Maha now reports to manager2, so she leaves the Assignee list
        # of manager1's task form: she must not be recommended either.
        self.maha.manager = Manager.objects.get(user=self.manager2)
        self.maha.save()
        data = self.ask(self.manager1).data
        names = [r['first_name'] for r in data['recommended'] + data['excluded']]
        self.assertNotIn('Maha', names)
        self.assertIn('Huda', names)

    def test_employee_added_through_the_website_is_recommended(self):
        # HR adds Lina through the website with manager1 as her direct manager:
        # she is in manager1's Assignee list, so she must be recommended too.
        user = make_user(self.maha.user.org, 'lina@acme.test', 'Employee')
        lina = Employee.objects.create(user=user, system_role='Employee', hire_date=date(2024, 1, 1),
                                       manager=Manager.objects.get(user=self.manager1))
        EmployeeSkill.objects.create(employee=lina, skill=self.python, skill_level='advanced')
        names = [r['first_name'] for r in self.ask(self.manager1).data['recommended']]
        self.assertIn('Lina', names)

    def test_not_enough_free_hours_excludes_the_employee(self):
        data = self.ask(self.manager1, estimated_hours=10).data
        reasons = {r['first_name']: r['reasons'] for r in data['recommended']}
        excluded = {r['first_name']: r['reason'] for r in data['excluded']}
        # Huda has 24h free in the period, Noura only 2h.
        self.assertIn('Free time covers this task (10h needed)', reasons['Huda'])
        self.assertNotIn('Noura', reasons)
        self.assertEqual(excluded['Noura'], 'Insufficient available working hours (10h needed, 2h free)')

    def test_fully_busy_employee_is_excluded(self):
        Task.objects.create(title='full', employee=self.huda, estimated_hours=24,
                            status='in_progress', start_date=START, due_date=END)
        data = self.ask(self.manager1).data
        excluded = {r['first_name']: r['reason'] for r in data['excluded']}
        self.assertEqual(excluded['Huda'], 'No free working hours in the task period')
        self.assertNotIn('Huda', [r['first_name'] for r in data['recommended']])

    def test_new_task_hours_are_required_and_fit_the_period(self):
        # START -> END holds 3 working days, so 24 hours at most.
        self.assertEqual(self.ask(self.manager1, estimated_hours=24).status_code, 200)
        too_many = self.ask(self.manager1, estimated_hours=24.5)
        self.assertEqual(too_many.status_code, 400)
        self.assertIn('at most 24 hours', str(too_many.data['estimated_hours']))
        for bad in (0, 25, 2.25, None, ''):
            self.assertEqual(self.ask(self.manager1, estimated_hours=bad).status_code, 400, bad)
        self.client.force_authenticate(self.manager1)
        body = {'start_date': str(START), 'due_date': str(END)}
        self.assertEqual(self.client.post(reverse('recommend-employees'), body, format='json').status_code, 400)

    def test_overdue_unfinished_tasks_count_in_full(self):
        # Due before the period and still not finished: all 20h are still owed.
        Task.objects.create(title='late', employee=self.huda, estimated_hours=20,
                            status='todo', start_date=date(2026, 10, 20), due_date=date(2026, 10, 25))
        Task.objects.create(title='old done', employee=self.huda, estimated_hours=20,
                            status='completed', start_date=date(2026, 10, 20), due_date=date(2026, 10, 25))
        data = self.ask(self.manager1).data
        huda = next(r for r in data['recommended'] if r['first_name'] == 'Huda')
        self.assertTrue(any('4h available' in reason for reason in huda['reasons']))  # 24h - 20h

    def huda_reasons(self, **changes):
        data = self.ask(self.manager1, **changes).data
        return ' | '.join(next(r for r in data['recommended'] if r['first_name'] == 'Huda')['reasons'])

    def test_task_due_before_the_period_but_not_yet_due_is_not_overdue(self):
        # Today is 29 Oct; the task is due today, before the period starts.
        Task.objects.create(title='soon', employee=self.huda, estimated_hours=24,
                            status='todo', start_date=date(2026, 10, 27), due_date=TODAY)
        self.assertIn('Workload 0%, 24h available', self.huda_reasons())

    def test_days_before_today_are_not_free_time(self):
        # Sun -> Thu, but today is already Wednesday: 2 days are left.
        set_today(self, date(2026, 11, 4))
        self.assertIn('16h available', self.huda_reasons(due_date='2026-11-05'))
        data = self.ask(self.manager1, due_date='2026-11-05', estimated_hours=20).data
        excluded = {r['first_name']: r['reason'] for r in data['excluded']}
        self.assertEqual(excluded['Huda'], 'Insufficient available working hours (20h needed, 16h free)')

    def test_a_period_that_has_ended_is_refused(self):
        set_today(self, date(2026, 11, 4))
        response = self.ask(self.manager1)
        self.assertEqual(response.status_code, 400)
        self.assertIn('already passed', str(response.data['due_date']))
        set_today(self, END)  # the last day still counts
        self.assertIn('8h available', self.huda_reasons())

    def test_capacity_uses_the_workday_set_by_hr(self):
        org = self.manager1.org
        org.workday_start, org.workday_end = time(8), time(14, 30)
        org.save()
        self.manager1.refresh_from_db()
        self.assertIn('19.5h available', self.huda_reasons())  # 3 days x 6.5h
        too_many = self.ask(self.manager1, estimated_hours=20)
        self.assertEqual(too_many.status_code, 400)
        self.assertIn('at most 19.5 hours (3 working day(s) x 6.5)', str(too_many.data['estimated_hours']))

    def test_hours_of_a_leave_day_move_to_the_other_days_of_the_task(self):
        # 20h from Sunday to Thursday with leave Sunday to Tuesday: all 20h are
        # left for Wednesday and Thursday (16h), so there is no free time.
        annual = LeaveType.objects.get(name='Annual')
        LeaveRequest.objects.create(employee=self.huda, leave_type=annual, status='Approved',
                                    start_date=START, end_date=END)
        task = Task.objects.create(title='week', employee=self.huda, estimated_hours=20,
                                   status='todo', start_date=START, due_date=date(2026, 11, 5))
        period = {'start_date': '2026-11-04', 'due_date': '2026-11-05'}
        excluded = {r['first_name']: r['reason'] for r in self.ask(self.manager1, **period).data['excluded']}
        self.assertEqual(excluded['Huda'], 'No free working hours in the task period')
        task.estimated_hours = 10
        task.save()
        self.assertIn('6h available', self.huda_reasons(**period))

    def test_tasks_without_estimated_hours_are_reported(self):
        Task.objects.create(title='no estimate', employee=self.huda, estimated_hours=None,
                            status='todo', start_date=START, due_date=END)
        data = self.ask(self.manager1).data
        reasons = {r['first_name']: r['reasons'] for r in data['recommended']}
        self.assertIn('1 open task(s) without estimated hours, so the real workload may be higher',
                      reasons['Huda'])
        self.assertFalse(any('without estimated hours' in reason for reason in reasons['Sara']))

    def test_same_department_without_reporting_to_the_manager_is_not_recommended(self):
        # Rana is in manager1's department but does not report to manager1, so she
        # is not in the Assignee list and must not be recommended.
        user = make_user(self.maha.user.org, 'rana@acme.test', 'Employee')
        rana = Employee.objects.create(user=user, system_role='Employee', hire_date=date(2024, 1, 1))
        EmployeeSkill.objects.create(employee=rana, skill=self.python, skill_level='expert')
        data = self.ask(self.manager1).data
        names = [r['first_name'] for r in data['recommended'] + data['excluded']]
        self.assertNotIn('Rana', names)

    def test_without_the_model_ranking_still_works(self):
        with patch.object(semantic, 'get_model', side_effect=ImportError):
            data = self.ask(self.manager1, title='Sales dashboard').data
        self.assertEqual([r['first_name'] for r in data['recommended']], ['Huda', 'Sara', 'Noura'])

    def test_partial_leave_only_removes_those_days(self):
        annual = LeaveType.objects.get(name='Annual')
        LeaveRequest.objects.create(employee=self.huda, leave_type=annual, status='approved',
                                    start_date=date(2026, 11, 2), end_date=date(2026, 11, 3))
        data = self.ask(self.manager1).data  # huda keeps Sunday: 8h
        huda = next(r for r in data['recommended'] if r['first_name'] == 'Huda')
        self.assertIn('8h available', ' | '.join(huda['reasons']))

    def test_long_tasks_only_count_their_share_of_the_period(self):
        # 40h spread over 10 working days (Nov 1-12) = 4h a day; Nov 1-3 holds 3 days = 12h.
        Task.objects.create(title='long', employee=self.huda, estimated_hours=40,
                            status='todo', start_date=START, due_date=date(2026, 11, 12))
        huda = self.ask(self.manager1).data['recommended'][0]
        self.assertIn('12h available', ' | '.join(huda['reasons']))  # 24h - 12h

    def test_meetings_count_as_busy_time(self):
        MeetingSchedule.objects.create(employee=self.huda, date=START,
                                       starts_at=time(9, 0), ends_at=time(13, 0))
        huda = self.ask(self.manager1).data['recommended'][0]
        self.assertIn('20h available', ' | '.join(huda['reasons']))

    def test_weekend_meetings_are_not_counted(self):
        # Nov 6, 2026 is a Friday: not working time.
        MeetingSchedule.objects.create(employee=self.huda, date=date(2026, 11, 6),
                                       starts_at=time(9, 0), ends_at=time(13, 0))
        data = self.ask(self.manager1, due_date='2026-11-07').data  # Sun -> Sat: 5 working days
        huda = next(r for r in data['recommended'] if r['first_name'] == 'Huda')
        self.assertTrue(any('40h available' in reason for reason in huda['reasons']))

    def test_overlapping_meetings_are_counted_once(self):
        MeetingSchedule.objects.create(employee=self.huda, date=START,
                                       starts_at=time(9, 0), ends_at=time(11, 0))
        MeetingSchedule.objects.create(employee=self.huda, date=START,
                                       starts_at=time(10, 0), ends_at=time(12, 0))
        MeetingSchedule.objects.create(employee=self.huda, date=START,
                                       starts_at=time(14, 0), ends_at=time(15, 0))
        data = self.ask(self.manager1).data
        huda = next(r for r in data['recommended'] if r['first_name'] == 'Huda')
        self.assertTrue(any('20h available' in reason for reason in huda['reasons']))  # 24 - (3 + 1)

    def test_meetings_on_leave_days_are_not_counted_twice(self):
        annual = LeaveType.objects.get(name='Annual')
        LeaveRequest.objects.create(employee=self.huda, leave_type=annual, status='approved',
                                    start_date=date(2026, 11, 2), end_date=date(2026, 11, 2))
        MeetingSchedule.objects.create(employee=self.huda, date=date(2026, 11, 2),
                                       starts_at=time(9, 0), ends_at=time(11, 0))
        huda = self.ask(self.manager1).data['recommended'][0]
        self.assertIn('16h available', ' | '.join(huda['reasons']))  # 24h - one leave day, no meeting

    def test_optional_skills_rank_but_never_exclude(self):
        EmployeeSkill.objects.create(employee=self.huda, skill=self.react, skill_level='advanced')
        data = self.ask(self.manager1, skills=[
            {'skill_id': self.python.pk, 'level': 'intermediate'},
            {'skill_id': self.react.pk, 'required': False},
        ]).data
        reasons = {r['first_name']: r['reasons'] for r in data['recommended']}
        self.assertIn('Optional skills: React', reasons['Huda'])
        self.assertIn('Optional skills: none', reasons['Sara'])  # still recommended
        only_optional = self.ask(self.manager1, skills=[{'skill_id': self.react.pk, 'required': False}]).data
        names = [r['first_name'] for r in only_optional['recommended']]
        self.assertIn('Sara', names)  # has no React, but it is optional

    def test_only_the_top_5_are_recommended(self):
        for i in range(6):  # 6 more free Python developers: 8 eligible in total
            person = Employee.objects.create(
                user=make_user(self.maha.user.org, f'dev{i}@acme.test', 'Employee'),
                system_role='Employee', hire_date=date(2024, 1, 1),
                manager=Manager.objects.get(user=self.manager1))
            EmployeeSkill.objects.create(employee=person, skill=self.python, skill_level='expert')
        data = self.ask(self.manager1).data
        self.assertEqual(len(data['recommended']), 5)
        scores = [r['score'] for r in data['recommended']]
        self.assertEqual(scores, sorted(scores, reverse=True))

    def survey(self, person, score, day=date(2026, 10, 1)):
        return BurnoutSurvey.objects.create(employee=person, submission_date=day, overall_score=Decimal(score))

    def scores(self, data):
        return {r['first_name']: r['score'] for r in data['recommended']}

    def test_high_burnout_lowers_the_rank_but_does_not_exclude(self):
        before = self.ask(self.manager1).data
        self.assertEqual(before['recommended'][0]['first_name'], 'Huda')
        self.survey(self.huda, '4.20')
        data = self.ask(self.manager1).data
        names = [r['first_name'] for r in data['recommended']]
        self.assertEqual(names, ['Sara', 'Noura', 'Huda'])
        self.assertLessEqual(self.scores(data)['Huda'], 0.5)
        self.assertEqual(self.scores(data)['Sara'], self.scores(before)['Sara'])  # others keep their score
        huda = next(r for r in data['recommended'] if r['first_name'] == 'Huda')
        self.assertIn('High burnout level in the latest survey (2026-10-01)', huda['reasons'][0])

    def test_only_a_high_survey_result_lowers_the_score(self):
        before = self.scores(self.ask(self.manager1).data)
        survey = self.survey(self.huda, '2.95')  # highest value that is still orange
        # A high model prediction with a lower survey is only "Monitor".
        BurnoutPrediction.objects.create(employee=self.huda, survey=survey, prediction_date=date(2026, 10, 1),
                                         risk_score=Decimal('8.00'), risk_level='Severe')
        self.assertEqual(self.scores(self.ask(self.manager1).data), before)

    def test_only_the_latest_survey_counts(self):
        before = self.scores(self.ask(self.manager1).data)
        self.survey(self.huda, '4.20', date(2026, 7, 1))
        self.survey(self.huda, '1.50', date(2026, 10, 1))  # recovered
        self.assertEqual(self.scores(self.ask(self.manager1).data), before)

    def test_no_eligible_member_means_manual_assignment(self):
        # Nobody has Python at expert level AND React: no one is eligible.
        data = self.ask(self.manager1, skills=[
            {'skill_id': self.python.pk, 'level': 'expert'},
            {'skill_id': self.react.pk},
        ]).data
        self.assertFalse(data['eligible_found'])
        self.assertEqual(data['recommended'], [])

    def test_bad_input_is_refused(self):
        bad = [
            {'due_date': '2026-10-01'},
            {'skills': [{'skill_id': self.python.pk, 'level': 'guru'}]},
            {'skills': [{'skill_id': 999999}]},
            {'skills': [{'skill_id': self.python.pk}, {'skill_id': self.python.pk}]},
        ]
        for changes in bad:
            self.assertEqual(self.ask(self.manager1, **changes).status_code, 400, changes)

    def test_only_managers_can_ask(self):
        self.assertEqual(self.ask(self.sara.user).status_code, 403)
        self.assertEqual(self.ask(self.hr).status_code, 403)
        response = APIClient().post(reverse('recommend-employees'), {}, format='json')
        self.assertIn(response.status_code, (401, 403))

    def test_skills_come_from_the_shared_catalogue(self):
        # Every catalogue skill can be required, even if no one in the team has it yet.
        sql = Skill.objects.create(name='SQL')
        self.client.force_authenticate(self.manager1)
        names = [s['name'] for s in self.client.get(reverse('recommend-skills')).data]
        self.assertIn('SQL', names)
        self.assertEqual(self.ask(self.manager1, skills=[{'skill_id': sql.pk}]).status_code, 200)

    def test_unknown_skill_is_refused(self):
        self.assertEqual(self.ask(self.manager1, skills=[{'skill_id': 999999}]).status_code, 400)

    def test_employees_of_another_company_are_never_recommended(self):
        # The catalogue is shared, but people stay inside their own company.
        other_org = Organization.objects.create(name='Other Co')
        stranger = Employee.objects.create(
            user=make_user(other_org, 'x@other.test', 'Employee'), system_role='Employee', hire_date=date(2024, 1, 1))
        EmployeeSkill.objects.create(employee=stranger, skill=self.python, skill_level='expert')
        response = self.ask(self.manager1, skills=[{'skill_id': self.python.pk}])
        self.assertEqual(response.status_code, 200)
        names = [p['first_name'] for p in response.data['recommended'] + response.data['excluded']]
        self.assertNotIn(stranger.user.first_name, names)

    def test_manager_gets_the_skill_list(self):
        self.client.force_authenticate(self.manager1)
        response = self.client.get(reverse('recommend-skills'))
        self.assertEqual(response.status_code, 200)
        self.assertEqual([s['name'] for s in response.data], ['Python', 'React'])
        self.client.force_authenticate(self.sara.user)
        self.assertEqual(self.client.get(reverse('recommend-skills')).status_code, 403)


class SkillsSavedWithTaskTests(APITestCase):
    """A task created with skills counts as experience once it is completed."""

    def setUp(self):
        set_today(self)

    def test_completed_task_with_saved_skill_counts_as_experience(self):
        org = Organization.objects.create(name='Acme')
        boss = make_user(org, 'boss@acme.test', 'Manager')
        boss_record = Manager.objects.create(user=boss)
        lina = Employee.objects.create(user=make_user(org, 'lina@acme.test', 'Employee'),
                                       system_role='Employee', hire_date=date(2024, 1, 1),
                                       manager=boss_record)
        sql = Skill.objects.create(name='SQL')
        EmployeeSkill.objects.create(employee=lina, skill=sql, skill_level='advanced')
        self.client.force_authenticate(boss)

        created = self.client.post('/api/workspace/tasks/', {
            'title': 'Sales report', 'assignee': lina.pk, 'estimated_hours': 6,
            'start_date': '2026-09-01', 'due_date': '2026-09-03',
            'skills': [{'skill': sql.pk, 'level': 'intermediate'}],
        }, format='json')
        self.assertEqual(created.status_code, 201, created.data)
        task = Task.objects.get(title='Sales report')
        self.assertEqual(list(task.skill_records.values_list('skill__name', 'skill_level')),
                         [('SQL', 'intermediate')])

        Task.objects.filter(pk=task.pk).update(status='completed')
        response = self.client.post('/api/recommendations/', {
            'skills': [{'skill_id': sql.pk}], 'start_date': str(START), 'due_date': str(END),
            'estimated_hours': 2,
        }, format='json')
        self.assertIn('1 finished task(s) using these skills', response.data['recommended'][0]['reasons'])

    def test_required_and_optional_flags_are_saved_with_the_task(self):
        org = Organization.objects.create(name='Acme')
        boss = make_user(org, 'boss@acme.test', 'Manager')
        lina = Employee.objects.create(user=make_user(org, 'lina@acme.test', 'Employee'),
                                       system_role='Employee', hire_date=date(2024, 1, 1),
                                       manager=Manager.objects.create(user=boss))
        sql = Skill.objects.create(name='SQL')
        excel = Skill.objects.create(name='Excel')
        self.client.force_authenticate(boss)

        created = self.client.post('/api/workspace/tasks/', {
            'title': 'Sales report', 'assignee': lina.pk, 'estimated_hours': 6,
            'start_date': '2026-09-01', 'due_date': '2026-09-03',
            'skills': [{'skill': sql.pk, 'level': 'intermediate', 'required': True},
                       {'skill': excel.pk, 'required': False}],
        }, format='json')
        self.assertEqual(created.status_code, 201, created.data)
        saved = dict(Task.objects.get(title='Sales report')
                     .skill_records.values_list('skill__name', 'is_required'))
        self.assertEqual(saved, {'SQL': True, 'Excel': False})


class ManagerChoiceTests(RecommendTeam, APITestCase):
    """The ranking is saved with the new task, next to the employee the manager chose."""

    def create(self, assignee, token, **changes):
        body = {
            'title': 'API work', 'description': 'Build it', 'assignee': assignee.pk,
            'start_date': str(START), 'due_date': str(END), 'estimated_hours': 1,
            'skills': [{'skill': self.python.pk, 'level': 'intermediate', 'required': True}],
            'choice_token': token,
        }
        body.update(changes)
        return self.client.post(reverse('task-list'), body, format='json')

    def token(self, user=None):
        return self.ask(user or self.manager1, title='API work', description='Build it').data['choice_token']

    def test_the_ranking_and_the_choice_are_saved_with_the_task(self):
        token = self.token()
        self.assertFalse(RecommendationCandidate.objects.exists())  # nothing before the task exists
        response = self.create(self.sara, token)
        self.assertEqual(response.status_code, 201, response.data)
        rows = RecommendationCandidate.objects.order_by('rank')
        self.assertEqual([(r.employee_id, r.rank, r.is_chosen) for r in rows],
                         [(self.huda.pk, 1, False), (self.sara.pk, 2, True), (self.noura.pk, 3, False)])
        self.assertEqual(rows[0].multiplier, 1)
        self.assertEqual(rows[0].experience, 1)

    def test_a_task_without_a_recommendation_saves_no_ranking(self):
        self.client.force_authenticate(self.manager1)
        self.assertEqual(self.create(self.sara, '').status_code, 201)
        self.assertFalse(RecommendationCandidate.objects.exists())

    def test_a_ranking_of_other_details_is_not_saved_but_the_task_is(self):
        token = self.token()
        for changes in ({'title': 'Another task'}, {'estimated_hours': 2}, {'skills': []},
                        {'choice_token': token + 'x'}):
            self.assertEqual(self.create(self.sara, token, **changes).status_code, 201)
        self.assertFalse(RecommendationCandidate.objects.exists())

    def test_a_ranking_of_another_manager_is_not_saved(self):
        token = self.token(self.manager2)
        self.client.force_authenticate(self.manager1)
        self.assertEqual(self.create(self.sara, token).status_code, 201)
        self.assertFalse(RecommendationCandidate.objects.exists())

    def test_an_old_ranking_is_not_saved(self):
        token = self.token()
        with patch.object(choices, 'MAX_AGE', -1):
            self.assertEqual(self.create(self.sara, token).status_code, 201)
        self.assertFalse(RecommendationCandidate.objects.exists())

    def test_measures(self):
        result = evaluation.measures([1, 2, 6, None])
        self.assertEqual((result['top_1'], result['top_5']), (0.25, 0.5))
        self.assertAlmostEqual(result['mrr'], (1 + 1 / 2 + 1 / 6) / 4)
        self.assertIsNone(evaluation.measures([]))

    def test_evaluation_compares_the_choices_with_the_ranking(self):
        self.create(self.huda, self.token())   # rank 1
        # Huda now has an hour of work more, but stays first.
        self.create(self.sara, self.token())   # rank 2
        self.create(self.maha, self.token())   # not eligible: outside the ranking
        result = evaluation.evaluate()
        self.assertEqual(result['tasks'], 3)
        self.assertAlmostEqual(result['shown']['top_1'], 1 / 3)
        self.assertAlmostEqual(result['shown']['top_5'], 2 / 3)
        self.assertAlmostEqual(result['shown']['mrr'], 0.5)
        self.assertEqual(result['weights']['Equal weights (used)'], result['shown'])
        self.assertEqual(evaluation.evaluate(org_id=0)['tasks'], 0)

    def test_the_command_prints_totals_only(self):
        self.create(self.huda, self.token())
        out = StringIO()
        call_command('evaluate_recommendations', stdout=out)
        self.assertIn('Tasks created after a recommendation: 1', out.getvalue())
        self.assertIn('Correia', out.getvalue())
        self.assertNotIn('huda', out.getvalue().lower())
