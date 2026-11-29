from datetime import date
from decimal import Decimal
from types import SimpleNamespace

from django.test import SimpleTestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APITestCase

from accounts.models import (
    Employee, Goal, Manager, Organization, Project, Skill, Task, TaskGoal, User,
)

from .permissions import PRIVATE, PUBLIC
from .views import employee_can_set_status, progress_of, review_error, task_data


class TaskDataTests(SimpleTestCase):
    def make_task(self, status='todo'):
        return SimpleNamespace(
            pk=1,
            title='Write report',
            description='',
            project_id=3,
            project=SimpleNamespace(title='Website'),
            employee_id=5,
            employee=SimpleNamespace(
                user=SimpleNamespace(first_name='Sara', last_name='Ali'),
            ),
            start_date=date(2026, 10, 1),
            due_date=date(2026, 10, 9),
            priority='high',
            estimated_hours=Decimal('6.5'),
            privacy='public',
            status=status,
            feedback='Fix the totals',
            created_at=date(2026, 9, 30),
        )

    def test_task_comes_with_project_assignee_privacy_and_feedback(self):
        data = task_data(self.make_task(), SimpleNamespace(pk=5, role='Employee'))
        self.assertEqual(data['project'], {'id': 3, 'name': 'Website'})
        self.assertEqual(
            data['assignee'],
            {'id': 5, 'first_name': 'Sara', 'last_name': 'Ali'},
        )
        self.assertEqual(data['privacy'], 'public')
        self.assertEqual(data['estimated_hours'], 6.5)
        self.assertEqual(data['feedback'], 'Fix the totals')
        self.assertEqual(data['status'], 'todo')

    def test_is_mine_only_for_the_assignee(self):
        task = self.make_task()
        self.assertTrue(task_data(task, SimpleNamespace(pk=5, role='Employee'))['is_mine'])
        self.assertFalse(task_data(task, SimpleNamespace(pk=6, role='Employee'))['is_mine'])

    def test_next_status_only_offered_to_the_assignee(self):
        assignee = SimpleNamespace(pk=5, role='Employee')
        colleague = SimpleNamespace(pk=6, role='Employee')
        self.assertEqual(task_data(self.make_task(), assignee)['next_status'], 'in_progress')
        self.assertIsNone(task_data(self.make_task(), colleague)['next_status'])

    def test_next_status_follows_the_review_flow(self):
        assignee = SimpleNamespace(pk=5, role='Employee')
        expected = {
            'todo': 'in_progress',
            'in_progress': 'in_review',
            'in_review': None,
            'changes_requested': 'in_progress',
            'completed': None,
        }
        for current, next_status in expected.items():
            data = task_data(self.make_task(status=current), assignee)
            self.assertEqual(data['next_status'], next_status)

    def test_only_the_manager_can_review_a_submitted_task(self):
        manager = SimpleNamespace(pk=9, role='Manager')
        employee = SimpleNamespace(pk=5, role='Employee')
        submitted = self.make_task(status='in_review')
        self.assertTrue(task_data(submitted, manager)['can_review'])
        self.assertFalse(task_data(submitted, employee)['can_review'])
        self.assertFalse(task_data(self.make_task(status='todo'), manager)['can_review'])

    def test_completed_tasks_cannot_be_edited(self):
        manager = SimpleNamespace(pk=9, role='Manager')
        employee = SimpleNamespace(pk=5, role='Employee')
        for current in ('todo', 'in_progress', 'in_review', 'changes_requested'):
            self.assertTrue(task_data(self.make_task(status=current), manager)['can_edit'], current)
        self.assertFalse(task_data(self.make_task(status='completed'), manager)['can_edit'])
        self.assertFalse(task_data(self.make_task(), employee)['can_edit'])

    def test_linked_goals_default_to_empty(self):
        manager = SimpleNamespace(pk=9, role='Manager')
        self.assertEqual(task_data(self.make_task(), manager)['linked_goals'], [])


class EmployeeStatusTests(SimpleTestCase):
    def test_employee_moves_one_step_forward_and_submits_for_review(self):
        self.assertTrue(employee_can_set_status('todo', 'in_progress'))
        self.assertTrue(employee_can_set_status('in_progress', 'in_review'))

    def test_employee_restarts_work_after_changes_are_requested(self):
        self.assertTrue(employee_can_set_status('changes_requested', 'in_progress'))

    def test_employee_cannot_skip_steps_or_go_back(self):
        self.assertFalse(employee_can_set_status('todo', 'in_review'))
        self.assertFalse(employee_can_set_status('in_progress', 'todo'))
        self.assertFalse(employee_can_set_status('changes_requested', 'in_review'))

    def test_employee_cannot_complete_a_task(self):
        self.assertFalse(employee_can_set_status('in_progress', 'completed'))
        self.assertFalse(employee_can_set_status('in_review', 'completed'))
        self.assertFalse(employee_can_set_status('in_review', 'changes_requested'))

    def test_nothing_moves_after_completion(self):
        self.assertFalse(employee_can_set_status('completed', 'todo'))
        self.assertFalse(employee_can_set_status('completed', 'in_progress'))


class ManagerReviewTests(SimpleTestCase):
    def test_manager_can_approve_a_submitted_task(self):
        self.assertIsNone(review_error('in_review', 'completed', ''))

    def test_manager_can_request_changes_with_feedback(self):
        self.assertIsNone(review_error('in_review', 'changes_requested', 'Fix the totals'))

    def test_requesting_changes_needs_feedback(self):
        self.assertIn('feedback', review_error('in_review', 'changes_requested', ''))

    def test_only_submitted_tasks_can_be_reviewed(self):
        for current in ('todo', 'in_progress', 'changes_requested', 'completed'):
            self.assertIn('status', review_error(current, 'completed', ''))

    def test_review_only_accepts_the_two_decisions(self):
        self.assertIn('status', review_error('in_review', 'in_progress', 'x'))
        self.assertIn('status', review_error('in_review', 'todo', 'x'))


class ProgressTests(SimpleTestCase):
    def test_progress_percent(self):
        tasks = [SimpleNamespace(status='completed'), SimpleNamespace(status='todo')]
        self.assertEqual(progress_of(tasks)['percent'], 50)
        self.assertEqual(progress_of([])['percent'], 0)

    def test_only_completed_tasks_count_as_done(self):
        tasks = [SimpleNamespace(status='completed'), SimpleNamespace(status='in_review')]
        self.assertEqual(progress_of(tasks)['completed_tasks'], 1)

def make_user(org, email, role=None, manager=False):
    """role=None gives a user without an employee record, which is how HR is told apart."""
    user = User.objects.create_user(
        email=email,
        password='pass12345',
        org=org,
        first_name=email.split('@')[0].title(),
        last_name='Test',
        job_title=f'{role or "HR"} title',
    )
    if role in {'HR', 'Employee'}:
        Employee.objects.create(
            user=user,
            system_role=role,
            hire_date='2020-01-01',
        )
    if manager or role == 'Manager':
        Manager.objects.create(user=user, hire_date='2020-01-01')
    return user


def ids(response):
    return {item['id'] for item in response.data}


@override_settings(ROOT_URLCONF='workspace.urls')
class WorkspaceApiTestCase(APITestCase):
    """Shared data.

    Project 'Website' (manager1):
        emp1: pub1 (public), priv1 (private)
        emp2: pub2 (public), priv2 (private), legacy (privacy not set)
    Project 'Mobile' (manager2):
        emp3: other (public)
    idle has no tasks at all. outsider works for another organization.
    """

    @classmethod
    def setUpTestData(cls):
        org = Organization.objects.create(name='Acme')
        other_org = Organization.objects.create(name='Other Co')

        cls.hr = make_user(org, 'hr@acme.test')
        cls.hr_with_record = make_user(org, 'hr2@acme.test', role='HR')
        cls.manager1 = make_user(org, 'manager1@acme.test', role='Manager', manager=True)
        cls.manager2 = make_user(org, 'manager2@acme.test', role='Manager', manager=True)
        cls.emp1 = make_user(org, 'emp1@acme.test', role='Employee')
        cls.emp2 = make_user(org, 'emp2@acme.test', role='Employee')
        cls.emp3 = make_user(org, 'emp3@acme.test', role='Employee')
        cls.idle = make_user(org, 'idle@acme.test', role='Employee')
        cls.outsider = make_user(other_org, 'outsider@other.test', role='Employee')

        cls.website = Project.objects.create(title='Website', manager=cls.manager1.manager_record)
        cls.mobile = Project.objects.create(title='Mobile', manager=cls.manager2.manager_record)

        def add(project, user, privacy, title):
            return Task.objects.create(
                title=title,
                project=project,
                employee=user.employee_record,
                privacy=privacy,
                created_at=timezone.now(),
            )

        cls.pub1 = add(cls.website, cls.emp1, PUBLIC, 'pub1')
        cls.priv1 = add(cls.website, cls.emp1, PRIVATE, 'priv1')
        cls.pub2 = add(cls.website, cls.emp2, PUBLIC, 'pub2')
        cls.priv2 = add(cls.website, cls.emp2, PRIVATE, 'priv2')
        cls.legacy = add(cls.website, cls.emp2, None, 'legacy')
        cls.other = add(cls.mobile, cls.emp3, PUBLIC, 'other')

    def login(self, user):
        self.client.force_authenticate(user=user)

    def task_url(self, task):
        return reverse('task-detail', args=[task.pk])

    def project_url(self, project):
        return reverse('project-detail', args=[project.pk])


class TaskVisibilityTests(WorkspaceApiTestCase):
    def list_ids(self, user):
        self.login(user)
        response = self.client.get(reverse('task-list'))
        self.assertEqual(response.status_code, 200)
        return ids(response)

    def test_employee_sees_own_tasks_and_public_tasks_of_their_projects(self):
        # emp1 is assigned in Website: own pub1 and priv1, plus emp2's public task.
        self.assertEqual(
            self.list_ids(self.emp1),
            {self.pub1.pk, self.priv1.pk, self.pub2.pk},
        )

    def test_employee_never_sees_other_peoples_private_or_unmarked_tasks(self):
        seen = self.list_ids(self.emp1)
        for task in (self.priv2, self.legacy):
            self.assertNotIn(task.pk, seen)
        # And the other way round.
        seen = self.list_ids(self.emp2)
        self.assertIn(self.priv2.pk, seen)
        self.assertIn(self.legacy.pk, seen)
        self.assertNotIn(self.priv1.pk, seen)

    def test_employee_does_not_see_projects_they_have_no_task_in(self):
        self.assertEqual(self.list_ids(self.emp3), {self.other.pk})
        self.assertEqual(self.list_ids(self.idle), set())
        self.assertEqual(self.list_ids(self.outsider), set())

    def test_manager_sees_every_task_of_their_own_projects_only(self):
        self.assertEqual(
            self.list_ids(self.manager1),
            {self.pub1.pk, self.priv1.pk, self.pub2.pk, self.priv2.pk, self.legacy.pk},
        )
        self.assertEqual(self.list_ids(self.manager2), {self.other.pk})

    def test_direct_url_follows_the_same_rules(self):
        cases = [
            (self.emp1, self.pub2, 200),
            (self.emp1, self.priv1, 200),
            (self.emp1, self.priv2, 404),
            (self.emp1, self.legacy, 404),
            (self.emp3, self.pub1, 404),
            (self.idle, self.pub1, 404),
            (self.manager1, self.priv2, 200),
            (self.manager2, self.pub1, 404),
        ]
        for user, task, expected in cases:
            self.login(user)
            response = self.client.get(self.task_url(task))
            self.assertEqual(response.status_code, expected, f'{user.email} -> {task.title}')

    def test_task_response_carries_privacy_and_project(self):
        self.login(self.emp1)
        data = self.client.get(self.task_url(self.pub1)).data
        self.assertEqual(data['privacy'], PUBLIC)
        self.assertEqual(data['project'], {'id': self.website.pk, 'name': 'Website'})
        self.assertTrue(data['is_mine'])


class EmployeeCannotWriteTests(WorkspaceApiTestCase):
    def test_employee_cannot_create_a_task(self):
        self.login(self.emp1)
        before = Task.objects.count()
        response = self.client.post(
            reverse('task-list'),
            {'title': 'Sneaky', 'project': self.website.pk, 'assignee': self.emp1.pk},
            format='json',
        )
        self.assertEqual(response.status_code, 403)
        self.assertEqual(Task.objects.count(), before)

    def test_employee_cannot_edit_any_task_even_their_own(self):
        self.login(self.emp1)
        # 403 for tasks the employee can see, 404 for tasks they cannot see.
        expected = {self.pub1: 403, self.pub2: 403, self.priv2: 404, self.other: 404}
        for task, code in expected.items():
            response = self.client.patch(self.task_url(task), {'title': 'Hacked'}, format='json')
            self.assertEqual(response.status_code, code, task.title)
            task.refresh_from_db()
            self.assertNotEqual(task.title, 'Hacked')

    def test_employee_cannot_delete_any_task_even_their_own(self):
        self.login(self.emp1)
        before = Task.objects.count()
        for task in (self.pub1, self.priv2, self.other):
            response = self.client.delete(self.task_url(task))
            self.assertEqual(response.status_code, 403, task.title)
        missing = reverse('task-detail', args=[999999])
        self.assertEqual(self.client.delete(missing).status_code, 403)
        self.assertEqual(Task.objects.count(), before)

    def test_employee_moves_only_their_own_task_one_step(self):
        self.login(self.emp1)
        url = self.task_url(self.pub1)
        response = self.client.patch(url, {'status': 'in_review'}, format='json')
        self.assertEqual(response.status_code, 400)  # cannot skip a step
        response = self.client.patch(url, {'status': 'in_progress'}, format='json')
        self.assertEqual(response.status_code, 200)
        response = self.client.patch(url, {'status': 'completed'}, format='json')
        self.assertEqual(response.status_code, 400)  # only the manager completes
        # emp2's public task is visible to emp1, but it is not theirs
        response = self.client.patch(
            self.task_url(self.pub2), {'status': 'in_progress'}, format='json'
        )
        self.assertEqual(response.status_code, 403)

    def test_employee_cannot_create_or_edit_projects_or_manage_members(self):
        self.login(self.emp1)
        response = self.client.post(reverse('project-list'), {'name': 'Mine'}, format='json')
        self.assertEqual(response.status_code, 403)
        response = self.client.patch(self.project_url(self.website), {'name': 'Mine'}, format='json')
        self.assertEqual(response.status_code, 403)
        self.assertFalse(Project.objects.filter(title='Mine').exists())

    def test_employee_writes_are_refused_on_every_endpoint(self):
        # Including methods the views do not implement: 403, never a 405 or a 2xx.
        self.login(self.emp1)
        calls = [
            self.client.put(self.task_url(self.pub1), {}, format='json'),
            self.client.put(reverse('task-list'), {}, format='json'),
            self.client.delete(reverse('task-list')),
            self.client.delete(self.project_url(self.website)),
            self.client.put(self.project_url(self.website), {}, format='json'),
        ]
        for response in calls:
            self.assertEqual(response.status_code, 403)
        self.assertTrue(Project.objects.filter(pk=self.website.pk).exists())

    def test_anonymous_requests_are_refused(self):
        for url in (reverse('task-list'), self.task_url(self.pub1), reverse('project-list')):
            self.assertIn(self.client.get(url).status_code, (401, 403))


class HrIsSeparateTests(WorkspaceApiTestCase):
    def test_hr_is_refused_everywhere(self):
        for hr in (self.hr, self.hr_with_record):
            self.login(hr)
            task_url = self.task_url(self.pub1)
            project_url = self.project_url(self.website)
            calls = [
                self.client.get(reverse('task-list')),
                self.client.get(task_url),
                self.client.post(reverse('task-list'), {'title': 'x'}, format='json'),
                self.client.patch(task_url, {'title': 'x'}, format='json'),
                self.client.delete(task_url),
                self.client.get(reverse('project-list')),
                self.client.get(project_url),
                self.client.post(reverse('project-list'), {'name': 'x'}, format='json'),
                self.client.patch(project_url, {'name': 'x'}, format='json'),
            ]
            for response in calls:
                self.assertEqual(response.status_code, 403, hr.email)
        self.assertTrue(Task.objects.filter(pk=self.pub1.pk, title='pub1').exists())


class ManagerTaskTests(WorkspaceApiTestCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        # emp1 and emp2 report to manager1 (they are in manager1's Assignee list).
        for person in (cls.emp1, cls.emp2):
            person.employee_record.manager = cls.manager1.manager_record
            person.employee_record.save(update_fields=['manager'])

    def post_task(self, user, **overrides):
        self.login(user)
        payload = {
            'title': 'New task', 'project': self.website.pk, 'assignee': self.emp1.pk,
            'estimated_hours': 4,
            # Sunday to Thursday: 5 working days, so at most 40 hours.
            'start_date': '2026-11-01', 'due_date': '2026-11-05',
        }
        payload.update(overrides)
        return self.client.post(reverse('task-list'), payload, format='json')

    def test_manager_creates_a_task_in_their_own_project(self):
        response = self.post_task(self.manager1, privacy=PUBLIC, priority='high')
        self.assertEqual(response.status_code, 201)
        task = Task.objects.get(pk=response.data['id'])
        self.assertEqual(task.project_id, self.website.pk)
        self.assertEqual(task.employee_id, self.emp1.pk)
        self.assertEqual(task.privacy, PUBLIC)
        self.assertIsNotNone(task.created_at)

    def test_new_task_is_private_unless_marked_public(self):
        response = self.post_task(self.manager1)
        self.assertEqual(response.status_code, 201)
        self.assertEqual(Task.objects.get(pk=response.data['id']).privacy, PRIVATE)

    def test_manager_cannot_create_a_task_in_someone_elses_project(self):
        response = self.post_task(self.manager1, project=self.mobile.pk)
        self.assertEqual(response.status_code, 400)
        self.assertIn('project', response.data)

    def test_assignee_must_be_an_employee_of_the_managers_organization(self):
        for person in (self.outsider, self.manager2, self.hr):
            response = self.post_task(self.manager1, assignee=person.pk)
            self.assertEqual(response.status_code, 400, person.email)
        self.assertFalse(Task.objects.filter(title='New task').exists())

    def test_estimated_hours_are_required_and_saved(self):
        response = self.post_task(self.manager1, estimated_hours=1.5)
        self.assertEqual(response.status_code, 201)
        self.assertEqual(Task.objects.get(pk=response.data['id']).estimated_hours, Decimal('1.5'))
        self.assertEqual(response.data['estimated_hours'], 1.5)
        self.login(self.manager1)
        missing = self.client.post(
            reverse('task-list'),
            {'title': 'No hours', 'project': self.website.pk, 'assignee': self.emp1.pk,
             'start_date': '2026-11-01', 'due_date': '2026-11-05'},
            format='json',
        )
        self.assertEqual(missing.status_code, 400)
        self.assertIn('estimated_hours', missing.data)

    def test_estimated_hours_must_be_at_least_1_in_half_hours(self):
        for bad in (0, 0.5, 1.25):
            response = self.post_task(self.manager1, estimated_hours=bad)
            self.assertEqual(response.status_code, 400, bad)
            self.assertIn('estimated_hours', response.data)

    def test_estimated_hours_fit_the_working_days_of_the_period(self):
        # Sun Nov 1 -> Thu Nov 5 = 5 working days = 40h at most.
        self.assertEqual(self.post_task(self.manager1, estimated_hours=40).status_code, 201)
        too_many = self.post_task(self.manager1, estimated_hours=40.5)
        self.assertEqual(too_many.status_code, 400)
        self.assertIn('at most 40 hours (5 working day(s) x 8)', str(too_many.data['estimated_hours']))
        # Sun Nov 1 -> Sat Nov 7: the weekend adds no hours.
        self.assertEqual(self.post_task(self.manager1, estimated_hours=41,
                                        due_date='2026-11-07').status_code, 400)
        # Ten working weeks (50 working days) allow 400 hours.
        self.assertEqual(self.post_task(self.manager1, estimated_hours=400,
                                        due_date='2027-01-07').status_code, 201)
        # One working day: 8 hours.
        self.assertEqual(self.post_task(self.manager1, estimated_hours=9,
                                        due_date='2026-11-01').status_code, 400)
        # Only Friday and Saturday: no working days at all.
        weekend = self.post_task(self.manager1, start_date='2026-11-06', due_date='2026-11-07')
        self.assertEqual(weekend.status_code, 400)
        self.assertIn('no working days', str(weekend.data['estimated_hours']))

    def test_start_and_due_dates_are_required(self):
        for field in ('start_date', 'due_date'):
            response = self.post_task(self.manager1, **{field: None})
            self.assertEqual(response.status_code, 400, field)
            self.assertIn(field, response.data)

    def test_editing_dates_or_hours_keeps_the_hours_within_the_period(self):
        task = Task.objects.get(pk=self.post_task(self.manager1, estimated_hours=30).data['id'])
        # Shorter period: Nov 1-2 = 16h, but the task keeps its 30 hours.
        shorter = self.client.patch(self.task_url(task), {'due_date': '2026-11-02'}, format='json')
        self.assertEqual(shorter.status_code, 400)
        self.assertIn('estimated_hours', shorter.data)
        more = self.client.patch(self.task_url(task), {'estimated_hours': 41}, format='json')
        self.assertEqual(more.status_code, 400)
        both = self.client.patch(self.task_url(task), {'due_date': '2026-11-02', 'estimated_hours': 16},
                                 format='json')
        self.assertEqual(both.status_code, 200)

    def test_manager_can_change_the_estimated_hours(self):
        task = Task.objects.get(pk=self.post_task(self.manager1).data['id'])
        response = self.client.patch(self.task_url(task), {'estimated_hours': 7.5}, format='json')
        self.assertEqual(response.status_code, 200)
        task.refresh_from_db()
        self.assertEqual(task.estimated_hours, Decimal('7.5'))

    def test_priority_and_skill_level_use_the_form_choices(self):
        self.assertEqual(self.post_task(self.manager1, priority='someday').status_code, 400)
        skill = Skill.objects.create(name='Excel')
        bad_level = self.post_task(self.manager1, skills=[{'skill': skill.pk, 'level': 'guru'}])
        self.assertEqual(bad_level.status_code, 400)
        good = self.post_task(self.manager1, priority='urgent', skills=[{'skill': skill.pk, 'level': 'expert'}])
        self.assertEqual(good.status_code, 201)

    def test_assignee_must_report_to_the_manager(self):
        # emp3 works in the same organization but does not report to manager1.
        response = self.post_task(self.manager1, assignee=self.emp3.pk)
        self.assertEqual(response.status_code, 400)
        self.assertIn('assignee', response.data)
        self.assertFalse(Task.objects.filter(title='New task').exists())

    def test_bad_privacy_and_bad_dates_are_rejected(self):
        self.assertEqual(self.post_task(self.manager1, privacy='secret').status_code, 400)
        response = self.post_task(
            self.manager1, start_date='2026-10-10', due_date='2026-10-01'
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn('due_date', response.data)

    def test_manager_edits_their_own_task(self):
        self.login(self.manager1)
        response = self.client.patch(
            self.task_url(self.priv1), {'title': 'Renamed', 'privacy': PUBLIC}, format='json'
        )
        self.assertEqual(response.status_code, 200)
        self.priv1.refresh_from_db()
        self.assertEqual(self.priv1.title, 'Renamed')
        self.assertEqual(self.priv1.privacy, PUBLIC)

    def test_making_a_task_public_shares_it_with_the_project_team(self):
        self.login(self.manager1)
        self.client.patch(self.task_url(self.priv2), {'privacy': PUBLIC}, format='json')
        self.login(self.emp1)
        self.assertEqual(self.client.get(self.task_url(self.priv2)).status_code, 200)

    def test_manager_cannot_move_a_task_into_someone_elses_project(self):
        self.login(self.manager1)
        response = self.client.patch(
            self.task_url(self.pub1), {'project': self.mobile.pk}, format='json'
        )
        self.assertEqual(response.status_code, 400)

    def test_manager_cannot_edit_or_delete_another_managers_task(self):
        self.login(self.manager1)
        response = self.client.patch(self.task_url(self.other), {'title': 'Mine now'}, format='json')
        self.assertEqual(response.status_code, 404)
        self.assertEqual(self.client.delete(self.task_url(self.other)).status_code, 404)
        self.other.refresh_from_db()
        self.assertEqual(self.other.title, 'other')

    def test_manager_deletes_their_own_task(self):
        self.login(self.manager1)
        response = self.client.delete(self.task_url(self.priv1))
        self.assertEqual(response.status_code, 204)
        self.assertFalse(Task.objects.filter(pk=self.priv1.pk).exists())

    def test_manager_reviews_a_submitted_task(self):
        Task.objects.filter(pk=self.pub1.pk).update(status='in_review')
        self.login(self.manager1)
        url = self.task_url(self.pub1)
        response = self.client.patch(url, {'status': 'changes_requested'}, format='json')
        self.assertEqual(response.status_code, 400)  # feedback is required
        response = self.client.patch(
            url, {'status': 'changes_requested', 'feedback': 'Fix totals'}, format='json'
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['feedback'], 'Fix totals')
        # a manager cannot review another manager's task
        response = self.client.patch(
            self.task_url(self.other), {'status': 'completed'}, format='json'
        )
        self.assertEqual(response.status_code, 404)


class ProjectTests(WorkspaceApiTestCase):
    def test_project_lists_follow_participation(self):
        self.login(self.emp1)
        self.assertEqual(ids(self.client.get(reverse('project-list'))), {self.website.pk})
        self.login(self.emp3)
        self.assertEqual(ids(self.client.get(reverse('project-list'))), {self.mobile.pk})
        self.login(self.idle)
        self.assertEqual(ids(self.client.get(reverse('project-list'))), set())
        self.login(self.manager1)
        self.assertEqual(ids(self.client.get(reverse('project-list'))), {self.website.pk})

    def test_project_detail_only_lists_tasks_the_user_may_see(self):
        self.login(self.emp1)
        response = self.client.get(self.project_url(self.website))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            {task['id'] for task in response.data['tasks']},
            {self.pub1.pk, self.priv1.pk, self.pub2.pk},
        )

    def test_manager_sees_every_task_in_their_project_detail(self):
        self.login(self.manager1)
        response = self.client.get(self.project_url(self.website))
        self.assertEqual(len(response.data['tasks']), 5)
        self.assertEqual(response.data['name'], 'Website')

    def test_project_detail_by_direct_url_is_limited(self):
        for user in (self.emp3, self.idle, self.manager2):
            self.login(user)
            response = self.client.get(self.project_url(self.website))
            self.assertEqual(response.status_code, 404, user.email)

    def test_manager_creates_and_edits_their_project(self):
        self.login(self.manager1)
        response = self.client.post(reverse('project-list'), {'name': 'Fresh'}, format='json')
        self.assertEqual(response.status_code, 201)
        project = Project.objects.get(pk=response.data['id'])
        self.assertEqual(project.title, 'Fresh')
        self.assertEqual(project.manager_id, self.manager1.pk)
        self.assertIsNotNone(project.created_at)  # set automatically
        self.assertIsNotNone(response.data['created_at'])  # and sent to the projects table
        response = self.client.patch(self.project_url(project), {'name': 'Fresher'}, format='json')
        self.assertEqual(response.status_code, 200)
        project.refresh_from_db()
        self.assertEqual(project.title, 'Fresher')

    def test_project_needs_a_name(self):
        self.login(self.manager1)
        response = self.client.post(reverse('project-list'), {'name': ''}, format='json')
        self.assertEqual(response.status_code, 400)

    def test_manager_cannot_edit_another_managers_project(self):
        self.login(self.manager2)
        response = self.client.patch(self.project_url(self.website), {'name': 'Mine'}, format='json')
        self.assertEqual(response.status_code, 404)
        self.website.refresh_from_db()
        self.assertEqual(self.website.title, 'Website')


class GoalLinkedTaskTests(WorkspaceApiTestCase):
    """Edit/delete of tasks and projects when tasks count toward goals (KPIs)."""

    def setUp(self):
        year = timezone.localdate().year
        Task.objects.filter(pk=self.pub1.pk).update(status='completed', due_date=date(year, 6, 1))
        self.goal = Goal.objects.create(
            name='Deliver features', type='Task-based', time_period='annual',
            weight=Decimal('100'), target_value=Decimal('1'), evaluation_year=year,
            manager=self.manager1.manager_record, employee=self.emp1.employee_record,
        )
        TaskGoal.objects.create(task=self.pub1, goal=self.goal)
        Goal.objects.filter(pk=self.goal.pk).update(overall_score=Decimal('4.00'))  # 1 of 1 done

    def test_manager_sees_the_goals_a_task_counts_toward(self):
        self.login(self.manager1)
        rows = {row['id']: row for row in self.client.get(reverse('task-list')).data}
        self.assertEqual(
            rows[self.pub1.pk]['linked_goals'],
            [{'id': self.goal.pk, 'name': 'Deliver features'}],
        )
        self.assertEqual(rows[self.priv1.pk]['linked_goals'], [])
        detail = self.client.get(self.project_url(self.website)).data
        in_project = {row['id']: row for row in detail['tasks']}
        self.assertEqual(len(in_project[self.pub1.pk]['linked_goals']), 1)

    def test_employees_do_not_see_goal_links(self):
        for user in (self.emp1, self.emp2):  # the assignee, and a colleague seeing a public task
            self.login(user)
            data = self.client.get(self.task_url(self.pub1)).data
            self.assertEqual(data['linked_goals'], [])

    def test_completed_task_cannot_be_edited_or_deleted(self):
        self.login(self.manager1)
        url = self.task_url(self.pub1)
        self.assertFalse(self.client.get(url).data['can_edit'])
        response = self.client.patch(url, {'title': 'Changed'}, format='json')
        self.assertEqual(response.status_code, 400)
        self.pub1.refresh_from_db()
        self.assertEqual(self.pub1.title, 'pub1')
        self.assertTrue(self.client.get(self.task_url(self.priv1)).data['can_edit'])
        # A completed task counts toward KPI progress and experience history: it is kept.
        response = self.client.delete(url)
        self.assertEqual(response.status_code, 400)
        self.assertIn('completed', response.data['detail'])
        self.assertTrue(Task.objects.filter(pk=self.pub1.pk).exists())

    def test_deleting_a_linked_task_keeps_the_goal_and_refreshes_its_score(self):
        self.login(self.manager1)
        # Only a task that is not completed can be deleted; make the linked one pending.
        Task.objects.filter(pk=self.pub1.pk).update(status='in_progress')
        response = self.client.delete(self.task_url(self.pub1))
        self.assertEqual(response.status_code, 204)
        self.assertFalse(Task.objects.filter(pk=self.pub1.pk).exists())
        self.assertFalse(TaskGoal.objects.filter(goal=self.goal).exists())
        self.goal.refresh_from_db()  # the goal itself stays
        self.assertEqual(self.goal.overall_score, Decimal('1.00'))  # 0 of 1 done -> rating 1

    def test_project_detail_reports_how_many_tasks_would_be_deleted(self):
        self.login(self.manager1)
        progress = self.client.get(self.project_url(self.website)).data['progress']
        self.assertEqual(progress['total_tasks'], 5)

    def test_a_project_with_completed_tasks_cannot_be_deleted(self):
        self.login(self.manager1)
        response = self.client.delete(self.project_url(self.website))
        self.assertEqual(response.status_code, 400)
        self.assertIn('completed tasks', response.data['detail'])
        self.assertTrue(Project.objects.filter(pk=self.website.pk).exists())
        self.assertEqual(Task.objects.filter(project=self.website).count(), 5)

    def test_deleting_a_project_without_completed_tasks_deletes_its_tasks_and_refreshes_goal_scores(self):
        Task.objects.filter(project=self.website).update(status='todo')
        self.login(self.manager1)
        response = self.client.delete(self.project_url(self.website))
        self.assertEqual(response.status_code, 204)
        self.assertFalse(Project.objects.filter(pk=self.website.pk).exists())
        self.assertFalse(Task.objects.filter(project_id=self.website.pk).exists())
        self.assertTrue(Task.objects.filter(pk=self.other.pk).exists())  # other projects untouched
        self.goal.refresh_from_db()
        self.assertEqual(self.goal.overall_score, Decimal('1.00'))

    def test_only_the_owning_manager_can_delete_a_project(self):
        self.login(self.manager2)
        self.assertEqual(self.client.delete(self.project_url(self.website)).status_code, 404)
        self.login(self.emp1)
        self.assertEqual(self.client.delete(self.project_url(self.website)).status_code, 403)
        self.assertEqual(Task.objects.filter(project=self.website).count(), 5)