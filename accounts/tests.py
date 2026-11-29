from datetime import date
from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from django.conf import settings
from django.core.exceptions import ValidationError as DjangoValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db.models import Q
from django.test import SimpleTestCase
from rest_framework import serializers as drf_serializers
from rest_framework.test import APIRequestFactory, APITestCase, force_authenticate
from rest_framework_simplejwt.tokens import RefreshToken

from .models import (
    AttendanceRecord,
    BurnoutPrediction,
    BurnoutSurvey,
    Employee,
    EmployeeSkill,
    Goal,
    LeaveRequest,
    LeaveType,
    Manager,
    MeetingSchedule,
    Organization,
    PredictionFactor,
    Project,
    Skill,
    Task,
    TaskGoal,
    TaskSkill,
    User,
)
from .permissions import IsHRProfessional
from .views import (
    _invitation_pending,
    CSVEmployeeImportView,
    CSVImportInviteAllView,
    EmployeeDetailView,
    LoginView,
    PasswordResetConfirmView,
    PasswordResetRequestView,
    OrganizationSetupSerializer,
    SetPasswordView,
    TeamInviteView,
    _change_password,
    _create_account,
    _employees_visible_to,
    _send_invitation_email,
    _send_password_reset_email,
)


class SchemaTests(SimpleTestCase):
    def test_models_match_the_supplied_business_tables(self):
        expected = {
            'organization',
            'bayyinah_user',
            'employee',
            'manager',
            'project',
            'task',
            'skills',
            'employee_skills',
            'task_skills',
            'attendancerecord',
            'leavetype',
            'leaverequest',
            'meetingschedule',
            'goal',
            'task_goal',
            'predictionfactor',
            'burnoutsurvey',
            'burnoutprediction',
        }
        models = (
            Organization,
            User,
            Employee,
            Manager,
            Project,
            Task,
            Skill,
            EmployeeSkill,
            TaskSkill,
            AttendanceRecord,
            LeaveType,
            LeaveRequest,
            MeetingSchedule,
            Goal,
            TaskGoal,
            PredictionFactor,
            BurnoutSurvey,
            BurnoutPrediction,
        )
        self.assertEqual({model._meta.db_table for model in models}, expected)

    def test_user_stores_first_and_last_names_only(self):
        field_names = {field.name for field in User._meta.fields}
        self.assertIn('first_name', field_names)
        self.assertIn('last_name', field_names)
        self.assertNotIn('full_name', field_names)

    def test_user_display_name_uses_first_and_last_name(self):
        user = User(first_name='Raghad', last_name='Almutairi')
        self.assertEqual(user.display_name, 'Raghad Almutairi')

    def test_hire_date_belongs_to_the_employee_and_manager_only(self):
        for model in (Employee, Manager):
            with self.subTest(model=model.__name__):
                hire_date = model._meta.get_field('hire_date')
                self.assertFalse(hire_date.null)
                self.assertFalse(hire_date.blank)
        self.assertNotIn(
            'hire_date',
            {field.name for field in User._meta.fields},
        )

    def test_job_title_is_free_text_not_the_role(self):
        job_title = User._meta.get_field('job_title')
        self.assertFalse(job_title.choices)
        self.assertEqual(User(job_title='Senior Network Engineer').role, 'HR')

    def test_role_comes_from_the_employee_system_role(self):
        for role in ('HR', 'Employee'):
            with self.subTest(role=role):
                user = User(user_id=1)
                user.employee_record = Employee(system_role=role)
                self.assertEqual(user.role, role)

    def test_manager_role_comes_from_the_manager_table(self):
        user = User()
        user.manager_record = Manager()
        self.assertEqual(user.role, 'Manager')

    def test_employee_system_role_holds_hr_and_employee_only(self):
        choices = dict(Employee._meta.get_field('system_role').choices)
        self.assertEqual(set(choices), {'HR', 'Employee'})

    def test_organization_setup_requires_separate_names(self):
        serializer = OrganizationSetupSerializer(
            data={
                'organization_name': 'Example Org',
                'first_name': 'Raghad',
                'last_name': 'Almutairi',
                'email': 'raghad@example.com',
                'password': 'ValidPassword123!',
                'job_title': 'HR Manager',
                'gender': 'Female',
                'seniority_level': 'Senior',
                'hire_date': '2024-01-15',
            },
        )
        with (
            patch('accounts.views.User.objects.filter') as filter_users,
            patch('accounts.views.validate_password'),
        ):
            filter_users.return_value.exists.return_value = False
            self.assertTrue(serializer.is_valid(), serializer.errors)
        self.assertEqual(serializer.validated_data['first_name'], 'Raghad')
        self.assertEqual(serializer.validated_data['last_name'], 'Almutairi')
        self.assertEqual(serializer.validated_data['job_title'], 'HR Manager')
        self.assertEqual(serializer.validated_data['gender'], 'Female')
        self.assertEqual(serializer.validated_data['seniority_level'], 'Senior')
        self.assertEqual(str(serializer.validated_data['hire_date']), '2024-01-15')

    def test_organization_setup_requires_hr_profile_fields(self):
        serializer = OrganizationSetupSerializer(
            data={
                'organization_name': 'Example Org',
                'first_name': 'Raghad',
                'last_name': 'Almutairi',
                'email': 'raghad@example.com',
                'password': 'ValidPassword123!',
            },
        )
        with (
            patch('accounts.views.User.objects.filter') as filter_users,
            patch('accounts.views.validate_password'),
        ):
            filter_users.return_value.exists.return_value = False
            self.assertFalse(serializer.is_valid())
        for field in ('job_title', 'gender', 'seniority_level', 'hire_date'):
            self.assertIn(field, serializer.errors)

    def test_organization_setup_rejects_combined_name_field(self):
        serializer = OrganizationSetupSerializer(
            data={
                'organization_name': 'Example Org',
                'full_name': 'Raghad Almutairi',
                'email': 'raghad@example.com',
                'password': 'ValidPassword123!',
                'hire_date': '2024-01-15',
            },
        )
        with patch('accounts.views.User.objects.filter') as filter_users:
            filter_users.return_value.exists.return_value = False
            self.assertFalse(serializer.is_valid())
        self.assertIn('first_name', serializer.errors)
        self.assertIn('last_name', serializer.errors)

    def test_burnout_survey_has_no_prediction_factor_relationship(self):
        field_names = {field.name for field in BurnoutSurvey._meta.get_fields()}
        self.assertNotIn('factor_name', field_names)
        self.assertIn('contribution', {field.name for field in PredictionFactor._meta.fields})

    def test_prediction_factor_is_a_weak_entity_of_the_prediction(self):
        # primary key = predictionID + factorName, and a foreign key to the prediction
        self.assertEqual(
            [field.name for field in PredictionFactor._meta.pk.fields],
            ['prediction', 'factor_name'],
        )
        self.assertEqual(PredictionFactor._meta.get_field('prediction').related_model, BurnoutPrediction)

    def test_burnout_survey_stores_the_answers_used_by_the_model(self):
        names = {field.name for field in BurnoutSurvey._meta.fields}
        self.assertTrue({
            'stress_score', 'work_life_balance_score', 'meetings_per_day', 'sleep_hours_per_night',
            'vacation_days_taken', 'social_support_score', 'manager_support_score',
            'exercise_days_per_week', 'autonomy_score', 'ai_tools_daily',
        } <= names)
        for name in ('stress_score', 'ai_tools_daily'):
            self.assertTrue(BurnoutSurvey._meta.get_field(name).null)


class AccountApiTests(SimpleTestCase):
    def setUp(self):
        self.factory = APIRequestFactory()

    def hr_user(self):
        return SimpleNamespace(
            is_authenticated=True,
            role='HR',
            org_id=12,
            org=SimpleNamespace(pk=12),
            department='People',
        )

    def test_hr_permission_requires_authenticated_hr_role(self):
        permission = IsHRProfessional()
        view = SimpleNamespace()
        hr = SimpleNamespace(is_authenticated=True, role='HR')
        manager = SimpleNamespace(is_authenticated=True, role='Manager')
        anonymous = SimpleNamespace(is_authenticated=False, role='HR')

        self.assertTrue(permission.has_permission(SimpleNamespace(user=hr), view))
        self.assertFalse(permission.has_permission(SimpleNamespace(user=manager), view))
        self.assertFalse(permission.has_permission(SimpleNamespace(user=anonymous), view))

    def test_employee_visibility_is_scoped_by_role(self):
        cases = (
            (SimpleNamespace(role='HR', org_id=12, pk=1), (), {'org_id': 12}),
            (
                SimpleNamespace(role='Manager', org_id=12, department='People', pk=2),
                (Q(employee_record__manager_id=2) | Q(pk=2),),
                {'org_id': 12},
            ),
            (SimpleNamespace(role='Employee', org_id=12, pk=3), (), {'user_id': 3}),
        )

        for user, expected_args, expected_kwargs in cases:
            with self.subTest(role=user.role):
                with patch('accounts.views.User.objects.filter') as filter_users:
                    result = _employees_visible_to(user)
                filter_users.return_value.select_related.assert_called_once_with(
                    'employee_record',
                    'employee_record__manager__user',
                    'manager_record',
                    'org',
                )
                filter_users.return_value.select_related.return_value.filter.assert_called_once_with(
                    *expected_args,
                    **expected_kwargs,
                )
                self.assertIs(
                    result,
                    filter_users.return_value.select_related.return_value.filter.return_value,
                )

    def test_employee_data_tells_whether_the_invitation_is_still_pending(self):
        waiting = SimpleNamespace(has_usable_password=lambda: False)
        active = SimpleNamespace(has_usable_password=lambda: True)

        self.assertTrue(_invitation_pending(waiting))
        self.assertFalse(_invitation_pending(active))

    def test_login_rejects_invalid_credentials(self):
        request = self.factory.post(
            '/api/accounts/login/',
            {'email': 'person@example.com', 'password': 'incorrect'},
            format='json',
        )
        with patch('accounts.views.authenticate', return_value=None):
            response = LoginView.as_view()(request)
        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.data['detail'], 'Invalid email or password.')

    def test_login_rejects_invalid_email_format(self):
        request = self.factory.post(
            '/api/accounts/login/',
            {'email': 'not-an-email', 'password': 'SomePassword1'},
            format='json',
        )
        response = LoginView.as_view()(request)
        self.assertEqual(response.status_code, 400)
        self.assertIn('email', response.data)

    def test_password_requires_uppercase_letter_and_number(self):
        serializer = OrganizationSetupSerializer()
        with self.assertRaises(DjangoValidationError) as no_uppercase:
            serializer.validate_password('lowercase123')
        self.assertIn('uppercase', str(no_uppercase.exception).lower())

        with self.assertRaises(DjangoValidationError) as no_number:
            serializer.validate_password('UppercaseOnly')
        self.assertIn('number', str(no_number.exception).lower())

    def test_password_reset_rejects_the_current_password(self):
        user = MagicMock()
        user.has_usable_password.return_value = True
        user.check_password.return_value = True
        data = {'uid': 'NQ', 'token': 'valid', 'password': 'ExistingPassword1'}
        with (
            patch('accounts.views._user_from_password_link', return_value=user),
            patch('accounts.views.validate_password') as validate_password,
        ):
            changed_user, error = _change_password(data)

        self.assertIsNone(changed_user)
        self.assertIn('different', error['password'][0])
        user.set_password.assert_not_called()
        validate_password.assert_not_called()

    def test_jwt_uses_the_new_user_primary_key(self):
        user = User(user_id=27, email='person@example.com', password='password-hash')

        token = RefreshToken.for_user(user)

        self.assertEqual(settings.SIMPLE_JWT['USER_ID_FIELD'], 'user_id')
        self.assertEqual(token['user_id'], '27')

    def test_password_reset_request_has_same_response_for_unknown_address(self):
        request = self.factory.post(
            '/api/accounts/password-reset/',
            {'email': 'unknown@example.com'},
            format='json',
        )
        with (
            patch('accounts.views.User.objects.filter') as filter_users,
            patch('accounts.views._send_password_reset_email') as send_email,
        ):
            filter_users.return_value.first.return_value = None
            response = PasswordResetRequestView.as_view()(request)

        self.assertEqual(response.status_code, 200)
        self.assertIn('If an account exists', response.data['detail'])
        send_email.assert_not_called()

    def test_password_reset_request_sends_message_to_existing_account(self):
        request = self.factory.post(
            '/api/accounts/password-reset/',
            {'email': 'person@example.com'},
            format='json',
        )
        user = SimpleNamespace(email='person@example.com')
        with (
            patch('accounts.views.User.objects.filter') as filter_users,
            patch('accounts.views._send_password_reset_email') as send_email,
        ):
            filter_users.return_value.first.return_value = user
            response = PasswordResetRequestView.as_view()(request)

        self.assertEqual(response.status_code, 200)
        send_email.assert_called_once_with(user)

    def test_reset_email_uses_reset_wording_and_link(self):
        user = SimpleNamespace(
            pk=5,
            email='person@example.com',
            display_name='Person One',
        )
        with (
            patch('accounts.views.settings.BAYYINAH_FRONTEND_URL', 'http://localhost:5173'),
            patch('accounts.views.default_token_generator.make_token', return_value='token-value'),
            patch('accounts.views.send_mail') as send_mail,
        ):
            _send_password_reset_email(user)

        email = send_mail.call_args.kwargs
        self.assertEqual(email['subject'], 'Password reset requested - Bayyinah')
        self.assertIn('Here is the link to reset your password:', email['message'])
        self.assertIn(
            'http://localhost:5173/reset-password?uid=NQ&token=token-value',
            email['message'],
        )
        self.assertNotIn('You have been added to the Bayyinah HR platform', email['message'])

    def test_invitation_email_uses_account_setup_link(self):
        user = SimpleNamespace(
            pk=5,
            email='person@example.com',
            display_name='Person One',
            invited_at=None,
            save=MagicMock(),
        )
        with (
            patch('accounts.views.settings.BAYYINAH_FRONTEND_URL', 'http://localhost:5173'),
            patch('accounts.views.default_token_generator.make_token', return_value='token-value'),
            patch('accounts.views.send_mail') as send_mail,
        ):
            _send_invitation_email(user)

        # The time of the invitation is saved, so the import can no longer be cancelled.
        self.assertIsNotNone(user.invited_at)
        user.save.assert_called_once_with(update_fields=['invited_at'])

        email = send_mail.call_args.kwargs
        self.assertIn('finish setting up your account', email['message'])
        self.assertIn(
            'http://localhost:5173/set-password?uid=NQ&token=token-value',
            email['message'],
        )
        self.assertNotIn('Here is the link to reset your password', email['message'])

    def test_invalid_reset_token_does_not_change_password(self):
        request = self.factory.post(
            '/api/accounts/password-reset/confirm/',
            {'uid': 'NQ', 'token': 'invalid', 'password': 'Strong-password-2026!'},
            format='json',
        )
        user = MagicMock()
        with (
            patch('accounts.views.urlsafe_base64_decode', return_value=b'5'),
            patch('accounts.views.User.objects.get', return_value=user),
            patch('accounts.views.default_token_generator.check_token', return_value=False),
            patch('accounts.views.validate_password') as validate_password,
        ):
            response = PasswordResetConfirmView.as_view()(request)

        self.assertEqual(response.status_code, 400)
        user.set_password.assert_not_called()
        validate_password.assert_not_called()

    def test_valid_invitation_token_sets_password(self):
        request = self.factory.post(
            '/api/accounts/set-password/',
            {'uid': 'NQ', 'token': 'valid', 'password': 'Strong-password-2026!'},
            format='json',
        )
        with patch(
            'accounts.views._change_password',
            return_value=(SimpleNamespace(), None),
        ) as change_password:
            response = SetPasswordView.as_view()(request)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['detail'], 'Password set successfully.')
        change_password.assert_called_once()

    def test_non_hr_cannot_import_csv(self):
        request = self.factory.post(
            '/api/accounts/import-csv/',
            {},
            format='multipart',
        )
        force_authenticate(
            request,
            user=SimpleNamespace(is_authenticated=True, role='Manager'),
        )
        response = CSVEmployeeImportView.as_view()(request)
        self.assertEqual(response.status_code, 403)

    def test_csv_import_adds_account_ids_for_separate_invite_step(self):
        upload = SimpleUploadedFile(
            'employees.csv',
            (
                b'email,first_name,last_name,role,job_title,seniority_level,gender,department,hire_date,allowed_absence_days,manager_email\n'
                b'person@example.com,Person,One,Employee,Software Engineer,Mid,female,People,2024-01-15,21,boss@example.com\n'
            ),
            content_type='text/csv',
        )
        request = self.factory.post(
            '/api/accounts/import-csv/',
            {'file': upload},
            format='multipart',
        )
        force_authenticate(request, user=self.hr_user())
        created_user = SimpleNamespace(pk=33)
        boss = SimpleNamespace(pk=7)
        with (
            patch('accounts.views.User.objects.filter') as filter_users,
            patch('accounts.views.Manager.objects.filter') as filter_managers,
            patch('accounts.views._create_account', return_value=(created_user, MagicMock())) as create_account,
            patch('accounts.views.transaction.atomic', return_value=nullcontext()),
        ):
            filter_users.return_value.exists.return_value = False
            filter_managers.return_value.first.return_value = boss
            response = CSVEmployeeImportView.as_view()(request)

        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.data['pending_invitation_ids'], [33])
        self.assertEqual(response.data['summary']['employees_added'], 1)
        self.assertEqual(response.data['summary']['departments'][0]['name'], 'People')
        self.assertEqual(create_account.call_args.kwargs['gender'], 'Female')
        self.assertEqual(create_account.call_args.kwargs['seniority_level'], 'Mid')
        self.assertEqual(create_account.call_args.kwargs['allowed_absence_days'], 21)
        self.assertIs(create_account.call_args.kwargs['manager'], boss)
        self.assertEqual(create_account.call_args.kwargs['first_name'], 'Person')
        self.assertEqual(create_account.call_args.kwargs['last_name'], 'One')
        self.assertEqual(
            str(create_account.call_args.kwargs['hire_date']),
            '2024-01-15',
        )

    def test_csv_import_requires_hire_date_column(self):
        upload = SimpleUploadedFile(
            'employees.csv',
            b'email,first_name,last_name,role\nperson@example.com,Person,One,Employee\n',
            content_type='text/csv',
        )
        request = self.factory.post(
            '/api/accounts/import-csv/',
            {'file': upload},
            format='multipart',
        )
        force_authenticate(request, user=self.hr_user())
        response = CSVEmployeeImportView.as_view()(request)
        self.assertEqual(response.status_code, 400)
        self.assertIn('hire date', response.data['file'])

    def test_csv_import_rejects_blank_hire_date(self):
        upload = SimpleUploadedFile(
            'employees.csv',
            b'email,first_name,last_name,role,job_title,hire_date\nperson@example.com,Person,One,Employee,Software Engineer,\n',
            content_type='text/csv',
        )
        request = self.factory.post(
            '/api/accounts/import-csv/',
            {'file': upload},
            format='multipart',
        )
        force_authenticate(request, user=self.hr_user())
        with patch('accounts.views.User.objects.filter') as filter_users:
            filter_users.return_value.exists.return_value = False
            response = CSVEmployeeImportView.as_view()(request)
        self.assertEqual(response.status_code, 201)
        self.assertEqual(len(response.data['errors']), 1)
        self.assertEqual(response.data['pending_invitation_ids'], [])

    def test_csv_import_accepts_and_counts_hr_rows(self):
        upload = SimpleUploadedFile(
            'hr.csv',
            (
                b'email,first_name,last_name,role,job_title,seniority_level,gender,hire_date\n'
                b'hr@example.com,Human,Resources,HR,HR Specialist,Senior,Female,2020-01-15\n'
                b'hr2@example.com,Another,Professional,hr professional,HR Manager,Lead,Male,2021-02-16\n'
            ),
            content_type='text/csv',
        )
        request = self.factory.post(
            '/api/accounts/import-csv/',
            {'file': upload},
            format='multipart',
        )
        force_authenticate(request, user=self.hr_user())
        users = [SimpleNamespace(pk=41), SimpleNamespace(pk=42)]
        with (
            patch('accounts.views.User.objects.filter') as filter_users,
            patch(
                'accounts.views._create_account',
                side_effect=[(user, MagicMock()) for user in users],
            ) as create_account,
            patch('accounts.views.transaction.atomic', return_value=nullcontext()),
        ):
            filter_users.return_value.exists.return_value = False
            response = CSVEmployeeImportView.as_view()(request)

        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.data['pending_invitation_ids'], [41, 42])
        self.assertEqual(response.data['summary']['hr_added'], 2)
        self.assertEqual(response.data['summary']['employees_added'], 0)
        self.assertEqual(response.data['summary']['managers_added'], 0)
        self.assertEqual(create_account.call_args_list[0].kwargs['role'], 'HR')
        self.assertEqual(create_account.call_args_list[1].kwargs['role'], 'HR')
        self.assertEqual(response.data['errors'], [])

    def test_csv_import_rejects_combined_name_column(self):
        upload = SimpleUploadedFile(
            'employees.csv',
            b'email,full_name,role\nperson@example.com,Person One,Employee\n',
            content_type='text/csv',
        )
        request = self.factory.post(
            '/api/accounts/import-csv/',
            {'file': upload},
            format='multipart',
        )
        force_authenticate(request, user=self.hr_user())

        response = CSVEmployeeImportView.as_view()(request)

        self.assertEqual(response.status_code, 400)
        self.assertIn('unsupported columns', response.data['file'])

    def test_team_invite_uses_separate_name_fields(self):
        request = self.factory.post(
            '/api/accounts/team-invite/',
            {
                'email': 'person@example.com',
                'first_name': 'Person',
                'last_name': 'One',
                'role': 'Employee',
                'job_title': 'Software Engineer',
                'manager_id': 7,
                'hire_date': '2024-01-15',
                'gender': 'Female',
                'allowed_absence_days': 21,
                'seniority_level': 'Mid',
                'department': 'Engineering',
            },
            format='json',
        )
        force_authenticate(request, user=self.hr_user())
        user = SimpleNamespace(email='person@example.com')
        boss = SimpleNamespace(pk=7)
        with (
            patch('accounts.views._find_manager', return_value=boss),
            patch('accounts.views.User.objects.filter') as filter_users,
            patch(
                'accounts.views._create_account',
                return_value=(user, MagicMock()),
            ) as create_account,
            patch('accounts.views.transaction.atomic', return_value=nullcontext()),
            patch('accounts.views._send_invitation_email'),
        ):
            filter_users.return_value.exists.return_value = False
            response = TeamInviteView.as_view()(request)

        self.assertEqual(response.status_code, 201)
        self.assertEqual(create_account.call_args.kwargs['first_name'], 'Person')
        self.assertEqual(create_account.call_args.kwargs['last_name'], 'One')
        self.assertEqual(
            str(create_account.call_args.kwargs['hire_date']),
            '2024-01-15',
        )
        self.assertEqual(
            create_account.call_args.kwargs['job_title'],
            'Software Engineer',
        )
        self.assertIs(create_account.call_args.kwargs['manager'], boss)
        self.assertEqual(create_account.call_args.kwargs['gender'], 'Female')
        self.assertEqual(create_account.call_args.kwargs['allowed_absence_days'], 21)

    def test_team_invite_requires_a_manager_for_employees(self):
        request = self.factory.post(
            '/api/accounts/team-invite/',
            {
                'email': 'person@example.com',
                'first_name': 'Person',
                'last_name': 'One',
                'role': 'Employee',
                'job_title': 'Software Engineer',
                'hire_date': '2024-01-15',
            },
            format='json',
        )
        force_authenticate(request, user=self.hr_user())
        with (
            patch('accounts.views._find_manager', return_value=None),
            patch('accounts.views.User.objects.filter') as filter_users,
        ):
            filter_users.return_value.exists.return_value = False
            response = TeamInviteView.as_view()(request)
        self.assertEqual(response.status_code, 400)
        self.assertIn('manager_id', response.data)

    def test_team_invite_accepts_hr_professional_role(self):
        request = self.factory.post(
            '/api/accounts/team-invite/',
            {
                'email': 'hr2@example.com',
                'first_name': 'Another',
                'last_name': 'Professional',
                'role': 'HR Professional',
                'job_title': 'HR Specialist',
                'hire_date': '2024-01-15',
                'gender': 'Female',
                'seniority_level': 'Senior',
            },
            format='json',
        )
        force_authenticate(request, user=self.hr_user())
        user = SimpleNamespace(email='hr2@example.com')
        with (
            patch('accounts.views.User.objects.filter') as filter_users,
            patch(
                'accounts.views._create_account',
                return_value=(user, MagicMock()),
            ) as create_account,
            patch('accounts.views.transaction.atomic', return_value=nullcontext()),
            patch('accounts.views._send_invitation_email'),
        ):
            filter_users.return_value.exists.return_value = False
            response = TeamInviteView.as_view()(request)

        self.assertEqual(response.status_code, 201)
        self.assertEqual(create_account.call_args.kwargs['role'], 'HR')

    def test_team_invite_manager_needs_department_and_absence_days(self):
        request = self.factory.post(
            '/api/accounts/team-invite/',
            {
                'email': 'boss@example.com',
                'first_name': 'Boss',
                'last_name': 'One',
                'role': 'Manager',
                'job_title': 'Engineering Manager',
                'hire_date': '2024-01-15',
                'gender': 'Male',
                'seniority_level': 'Manager',
            },
            format='json',
        )
        force_authenticate(request, user=self.hr_user())
        with patch('accounts.views.User.objects.filter') as filter_users:
            filter_users.return_value.exists.return_value = False
            response = TeamInviteView.as_view()(request)
        self.assertEqual(response.status_code, 400)
        self.assertIn('department', response.data)
        self.assertIn('allowed_absence_days', response.data)

    def test_team_invite_requires_gender_and_seniority_for_hr(self):
        request = self.factory.post(
            '/api/accounts/team-invite/',
            {
                'email': 'hr2@example.com',
                'first_name': 'Another',
                'last_name': 'Professional',
                'role': 'HR Professional',
                'job_title': 'HR Specialist',
                'hire_date': '2024-01-15',
            },
            format='json',
        )
        force_authenticate(request, user=self.hr_user())
        with patch('accounts.views.User.objects.filter') as filter_users:
            filter_users.return_value.exists.return_value = False
            response = TeamInviteView.as_view()(request)
        self.assertEqual(response.status_code, 400)
        self.assertIn('gender', response.data)
        self.assertIn('seniority_level', response.data)
        self.assertNotIn('department', response.data)
        self.assertNotIn('allowed_absence_days', response.data)

    def test_csv_import_employee_row_needs_manager_email(self):
        upload = SimpleUploadedFile(
            'employees.csv',
            (
                b'email,first_name,last_name,role,job_title,seniority_level,gender,department,hire_date,allowed_absence_days\n'
                b'person@example.com,Person,One,Employee,Software Engineer,Mid,Female,People,2024-01-15,21\n'
            ),
            content_type='text/csv',
        )
        request = self.factory.post(
            '/api/accounts/import-csv/',
            {'file': upload},
            format='multipart',
        )
        force_authenticate(request, user=self.hr_user())
        with patch('accounts.views.User.objects.filter') as filter_users:
            filter_users.return_value.exists.return_value = False
            response = CSVEmployeeImportView.as_view()(request)
        self.assertEqual(response.data['pending_invitation_ids'], [])
        self.assertEqual(len(response.data['errors']), 1)
        self.assertIn('manager_email', str(response.data['errors'][0]['detail']))

    def test_team_invite_requires_job_title(self):
        request = self.factory.post(
            '/api/accounts/team-invite/',
            {
                'email': 'person@example.com',
                'first_name': 'Person',
                'last_name': 'One',
                'role': 'Employee',
                'manager_id': 7,
                'hire_date': '2024-01-15',
            },
            format='json',
        )
        force_authenticate(request, user=self.hr_user())
        with (
            patch('accounts.views._find_manager', return_value=SimpleNamespace(pk=7)),
            patch('accounts.views.User.objects.filter') as filter_users,
        ):
            filter_users.return_value.exists.return_value = False
            response = TeamInviteView.as_view()(request)
        self.assertEqual(response.status_code, 400)
        self.assertIn('job_title', response.data)

    def test_team_invite_requires_hire_date(self):
        request = self.factory.post(
            '/api/accounts/team-invite/',
            {
                'email': 'person@example.com',
                'first_name': 'Person',
                'last_name': 'One',
                'role': 'Employee',
            },
            format='json',
        )
        force_authenticate(request, user=self.hr_user())
        response = TeamInviteView.as_view()(request)
        self.assertEqual(response.status_code, 400)
        self.assertIn('detail', response.data)

    def test_manager_account_has_only_a_manager_row(self):
        user = SimpleNamespace(pk=33)
        with (
            patch('accounts.views.User.objects.create_user', return_value=user) as create_user,
            patch('accounts.views.Employee.objects.create') as create_employee,
            patch('accounts.views.Manager.objects.create') as create_manager,
        ):
            created_user, employee = _create_account(
                email='manager@example.com',
                first_name='Manage',
                last_name='Person',
                password='Password123!',
                role='Manager',
                organization=SimpleNamespace(pk=12),
                hire_date='2024-01-15',
                job_title='Cyber Security Manager',
            )

        self.assertIs(created_user, user)
        create_user.assert_called_once()
        self.assertEqual(
            create_user.call_args.kwargs['job_title'],
            'Cyber Security Manager',
        )
        self.assertNotIn('hire_date', create_user.call_args.kwargs)
        create_employee.assert_not_called()
        create_manager.assert_called_once_with(user=user, hire_date='2024-01-15')
        self.assertIs(employee, create_manager.return_value)

    def test_clean_seniority_accepts_levels_in_any_case_and_blank(self):
        from .views import _clean_seniority
        self.assertIsNone(_clean_seniority(None))
        self.assertIsNone(_clean_seniority('  '))
        self.assertEqual(_clean_seniority('senior'), 'Senior')
        self.assertEqual(_clean_seniority(' LEAD '), 'Lead')
        with self.assertRaises(drf_serializers.ValidationError):
            _clean_seniority('Boss')

    def test_seniority_level_is_optional_on_the_user(self):
        field = User._meta.get_field('seniority_level')
        self.assertTrue(field.null)
        self.assertTrue(field.blank)
        self.assertEqual(
            [value for value, _ in field.choices],
            ['Junior', 'Mid', 'Senior', 'Lead', 'Principal', 'Manager'],
        )

    def test_employee_update_saves_hire_date_on_employee(self):
        request = self.factory.patch(
            '/api/accounts/employees/33/',
            {'hire_date': '2024-01-15', 'job_title': 'Senior Network Engineer'},
            format='json',
        )
        force_authenticate(request, user=self.hr_user())
        employee_record = SimpleNamespace(hire_date=None, save=MagicMock())
        user = SimpleNamespace(
            pk=33,
            email='person@example.com',
            first_name='Person',
            last_name='One',
            role='Employee',
            job_title='Analyst',
            seniority_level=None,
            gender='',
            employee_record=employee_record,
            allowed_absence_days=0,
            department=None,
            save=MagicMock(),
            get_role_display=lambda: 'Employee',
        )
        with patch.object(EmployeeDetailView, 'get_object', return_value=user):
            response = EmployeeDetailView.as_view()(request, employee_id=33)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(str(employee_record.hire_date), '2024-01-15')
        employee_record.save.assert_called_once_with(update_fields=['hire_date'])
        self.assertEqual(user.job_title, 'Senior Network Engineer')
        user.save.assert_called_once()

    def test_hr_can_change_the_manager_of_an_employee(self):
        request = self.factory.patch(
            '/api/accounts/employees/33/',
            {'manager_id': 7},
            format='json',
        )
        force_authenticate(request, user=self.hr_user())
        boss = SimpleNamespace(pk=7, user=SimpleNamespace(display_name='Mona Manager'))
        employee_record = SimpleNamespace(hire_date=None, manager=None, save=MagicMock())
        user = SimpleNamespace(
            pk=33, email='person@example.com', first_name='Person', last_name='One',
            role='Employee', job_title='Analyst', seniority_level=None, gender='', employee_record=employee_record,
            allowed_absence_days=0, department=None, save=MagicMock(),
            get_role_display=lambda: 'Employee',
        )
        with (
            patch.object(EmployeeDetailView, 'get_object', return_value=user),
            patch('accounts.views._find_manager', return_value=boss),
        ):
            response = EmployeeDetailView.as_view()(request, employee_id=33)

        self.assertEqual(response.status_code, 200)
        self.assertIs(employee_record.manager, boss)
        employee_record.save.assert_called_once_with(update_fields=['manager'])
        self.assertEqual(response.data['manager'], {'id': 7, 'name': 'Mona Manager'})

    def person(self, role, **values):
        fields = dict(
            pk=33, email='person@example.com', first_name='Person', last_name='One',
            role=role, job_title='Analyst', seniority_level='Mid', gender='Female',
            employee_record=SimpleNamespace(hire_date=None, manager=None, save=MagicMock()),
            allowed_absence_days=21, department='IT', save=MagicMock(),
            get_role_display=lambda: role,
        )
        fields.update(values)
        return SimpleNamespace(**fields)

    def patch_person(self, user, body):
        request = self.factory.patch('/api/accounts/employees/33/', body, format='json')
        force_authenticate(request, user=self.hr_user())
        with patch.object(EmployeeDetailView, 'get_object', return_value=user):
            return EmployeeDetailView.as_view()(request, employee_id=33)

    def test_edit_keeps_the_required_fields_of_employees_and_managers(self):
        for role in ('Employee', 'Manager'):
            user = self.person(role)
            response = self.patch_person(user, {
                'department': '', 'allowed_absence_days': None,
                'seniority_level': '', 'gender': '',
            })
            self.assertEqual(response.status_code, 400, role)
            for field in ('department', 'allowed_absence_days', 'seniority_level', 'gender'):
                self.assertIn(field, response.data)
            user.save.assert_not_called()

    def test_edit_lets_hr_leave_department_and_absence_days_empty(self):
        user = self.person('HR')
        response = self.patch_person(user, {'department': '', 'allowed_absence_days': None})
        self.assertEqual(response.status_code, 200)
        self.assertIsNone(user.department)
        self.assertIsNone(user.allowed_absence_days)
        self.assertIsNone(response.data['allowed_absence_days'])  # empty, not 0

    def test_edit_accepts_only_male_or_female(self):
        self.assertEqual(self.patch_person(self.person('Employee'), {'gender': 'x'}).status_code, 400)
        user = self.person('Employee')
        self.assertEqual(self.patch_person(user, {'gender': 'male'}).status_code, 200)
        self.assertEqual(user.gender, 'Male')

    def test_a_manager_cannot_change_who_an_employee_reports_to(self):
        request = self.factory.patch(
            '/api/accounts/employees/33/',
            {'manager_id': 7},
            format='json',
        )
        force_authenticate(
            request,
            user=SimpleNamespace(is_authenticated=True, role='Manager', org_id=12, pk=2),
        )
        user = SimpleNamespace(pk=33, role='Employee')
        with patch.object(EmployeeDetailView, 'get_object', return_value=user):
            response = EmployeeDetailView.as_view()(request, employee_id=33)
        self.assertEqual(response.status_code, 403)

    def test_invite_all_uses_ids_without_a_batch_table(self):
        request = self.factory.post(
            '/api/accounts/import-csv/invite-all/',
            {'employee_ids': [33]},
            format='json',
        )
        force_authenticate(request, user=self.hr_user())
        user = MagicMock()
        user.pk = 33
        user.org_id = 12
        user.has_usable_password.return_value = False
        with (
            patch('accounts.views.User.objects.filter') as filter_users,
            patch('accounts.views._send_invitation_email') as send_email,
        ):
            filter_users.return_value.first.return_value = user
            response = CSVImportInviteAllView.as_view()(request)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['invited'], 1)
        self.assertEqual(response.data['remaining_ids'], [])
        filter_users.assert_called_once()
        self.assertEqual(
            filter_users.call_args.kwargs,
            {'user_id': 33, 'org_id': 12},
        )
        send_email.assert_called_once_with(user)


class CancelCsvImportTests(APITestCase):
    """Cancel import: removes the people a CSV import added, only before any invitation."""

    @classmethod
    def setUpTestData(cls):
        cls.org = Organization.objects.create(name='Acme')
        cls.hr, _ = _create_account(
            email='hr@acme.test', first_name='Hana', last_name='HR', password='Pass12345!x',
            role='HR', organization=cls.org, hire_date=date(2020, 1, 1),
        )

    def setUp(self):
        # What one CSV import creates: a manager, their employee and an HR professional,
        # all without passwords and not invited yet.
        def person(email, role, manager=None):
            user, _ = _create_account(
                email=email, first_name='A', last_name='B', password=None, role=role,
                organization=self.org, hire_date=date(2024, 1, 1), manager=manager,
            )
            return user

        self.manager = person('manager@acme.test', 'Manager')
        self.employee = person('employee@acme.test', 'Employee', self.manager.manager_record)
        self.second_hr = person('hr2@acme.test', 'HR')
        self.ids = [self.manager.pk, self.employee.pk, self.second_hr.pk]

    def cancel(self, ids=None, user=None):
        self.client.force_authenticate(user or self.hr)
        return self.client.post(
            '/api/accounts/import-csv/cancel/', {'employee_ids': ids or self.ids}, format='json',
        )

    def test_cancel_removes_everyone_the_import_added(self):
        response = self.cancel()
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data['removed'], 3)
        self.assertFalse(User.objects.filter(pk__in=self.ids).exists())
        self.assertFalse(Employee.objects.filter(pk__in=self.ids).exists())
        self.assertFalse(Manager.objects.filter(pk=self.manager.pk).exists())
        self.assertTrue(User.objects.filter(pk=self.hr.pk).exists())

    def test_sending_an_invitation_sets_the_invitation_time(self):
        with patch('accounts.views.send_mail'):
            _send_invitation_email(self.employee)
        self.employee.refresh_from_db()
        self.assertIsNotNone(self.employee.invited_at)

    def test_no_cancel_once_an_invitation_was_sent(self):
        with patch('accounts.views.send_mail'):
            _send_invitation_email(self.employee)
        response = self.cancel()
        self.assertEqual(response.status_code, 400)
        self.assertIn('already sent', response.data['detail'])
        self.assertEqual(User.objects.filter(pk__in=self.ids).count(), 3)  # nobody removed

    def test_no_cancel_once_someone_set_a_password(self):
        self.employee.set_password('Pass12345!x')
        self.employee.save()
        self.assertEqual(self.cancel().status_code, 400)
        self.assertEqual(User.objects.filter(pk__in=self.ids).count(), 3)

    def test_no_cancel_when_a_manager_already_has_other_employees(self):
        other, _ = _create_account(
            email='other@acme.test', first_name='O', last_name='T', password=None, role='Employee',
            organization=self.org, hire_date=date(2024, 1, 1), manager=self.manager.manager_record,
        )
        self.assertEqual(self.cancel().status_code, 400)
        self.assertEqual(User.objects.filter(pk__in=self.ids).count(), 3)
        other.refresh_from_db()
        self.assertEqual(other.employee_record.manager_id, self.manager.pk)

    def test_no_cancel_when_someone_already_has_work(self):
        Task.objects.create(title='t', employee=self.employee.employee_record)
        self.assertEqual(self.cancel().status_code, 400)
        self.assertEqual(User.objects.filter(pk__in=self.ids).count(), 3)

    def test_only_people_of_this_organization(self):
        outsider_org = Organization.objects.create(name='Other')
        outsider, _ = _create_account(
            email='x@other.test', first_name='X', last_name='Y', password=None, role='Employee',
            organization=outsider_org, hire_date=date(2024, 1, 1),
        )
        self.assertEqual(self.cancel(self.ids + [outsider.pk]).status_code, 400)
        self.assertEqual(self.cancel([self.hr.pk]).status_code, 400)  # not your own account
        self.assertTrue(User.objects.filter(pk=outsider.pk).exists())
        self.assertEqual(User.objects.filter(pk__in=self.ids).count(), 3)

    def test_only_hr_can_cancel(self):
        self.manager.set_password('Pass12345!x')
        self.manager.save()
        self.assertEqual(self.cancel([self.employee.pk], user=self.manager).status_code, 403)
        self.assertTrue(User.objects.filter(pk=self.employee.pk).exists())
