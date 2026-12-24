from datetime import time

from django.contrib.auth.models import AbstractBaseUser, BaseUserManager
from django.core.validators import MaxValueValidator
from django.db import models
from django.db.models.functions import Lower
from django.utils import timezone


class Organization(models.Model):
    # How often the burnout survey opens. HR chooses it. With 'manual' the
    # survey opens only when HR sends it (survey_opened_on = the day it was sent).
    SURVEY_FREQUENCIES = [
        ('monthly', 'Every month'),
        ('quarterly', 'Every 3 months'),
        ('semiannual', 'Every 6 months'),
        ('manual', 'Manual (HR sends it)'),
    ]

    id = models.AutoField(primary_key=True)
    name = models.CharField(max_length=255)
    survey_frequency = models.CharField(
        max_length=20, choices=SURVEY_FREQUENCIES, default='quarterly',
    )
    survey_opened_on = models.DateField(blank=True, null=True)
    # Workday settings, chosen by HR and used by attendance (Saudi Arabia time).
    # A check-in after workday_start + grace_minutes is late; a check-out before
    # workday_end - grace_minutes is an early leave.
    workday_start = models.TimeField(default=time(8, 0))
    workday_end = models.TimeField(default=time(16, 0))
    grace_minutes = models.PositiveSmallIntegerField(
        default=15, validators=[MaxValueValidator(120)],
    )

    class Meta:
        db_table = 'organization'
        constraints = [
            models.CheckConstraint(
                condition=models.Q(workday_end__gt=models.F('workday_start')),
                name='organization_workday_end_after_start',
            ),
            models.CheckConstraint(
                condition=models.Q(grace_minutes__lte=120),
                name='organization_grace_minutes_max_120',
            ),
        ]

    def __str__(self):
        return self.name


class UserManager(BaseUserManager):
    def create_user(
        self,
        email,
        password=None,
        org=None,
        first_name=None,
        last_name=None,
        department=None,
        gender=None,
        job_title=None,
        seniority_level=None,
    ):
        if not email:
            raise ValueError('Users must have an email address.')
        if not first_name or not first_name.strip():
            raise ValueError('Users must have a first name.')
        if not last_name or not last_name.strip():
            raise ValueError('Users must have a last name.')
        first_name = first_name.strip()
        last_name = last_name.strip()
        if len(first_name) > 255 or len(last_name) > 255:
            raise ValueError('Names must be 255 characters or fewer.')

        user = self.model(
            email=self.normalize_email(email),
            org=org,
            first_name=first_name,
            last_name=last_name,
            department=department,
            gender=gender,
            job_title=job_title,
            seniority_level=seniority_level,
        )
        if password:
            user.set_password(password)
        else:
            user.set_unusable_password()
        user.save(using=self._db)
        return user


# Chosen by HR. Same values as the burnout dataset, used as a model input.
SENIORITY_LEVELS = [
    ('Junior', 'Junior'),
    ('Mid', 'Mid'),
    ('Senior', 'Senior'),
    ('Lead', 'Lead'),
    ('Principal', 'Principal'),
    ('Manager', 'Manager'),
]


class User(AbstractBaseUser):
    user_id = models.AutoField(primary_key=True)
    password = models.CharField(max_length=255, db_column='password_hash')
    last_login = None
    email = models.EmailField(max_length=255, unique=True)
    first_name = models.CharField(max_length=255, blank=True, null=True)
    last_name = models.CharField(max_length=255, blank=True, null=True)
    gender = models.CharField(max_length=50, blank=True, null=True)
    job_title = models.CharField(max_length=255, blank=True, null=True)
    seniority_level = models.CharField(
        max_length=20,
        choices=SENIORITY_LEVELS,
        blank=True,
        null=True,
    )
    department = models.CharField(max_length=255, blank=True, null=True)
    # When the last invitation email was sent (null = never). A CSV import can
    # only be cancelled while none of its people has been invited.
    invited_at = models.DateTimeField(blank=True, null=True)
    org = models.ForeignKey(
        Organization,
        on_delete=models.PROTECT,
        db_column='org_id',
        related_name='users',
    )

    objects = UserManager()

    USERNAME_FIELD = 'email'
    REQUIRED_FIELDS = ['org']

    class Meta:
        db_table = 'bayyinah_user'

    @property
    def role(self):
        # Employees and HR are stored in the employee table, told apart by
        # system_role. Managers are stored only in the manager table.
        try:
            return self.employee_record.system_role   # 'HR' or 'Employee'
        except Employee.DoesNotExist:
            pass
        if hasattr(self, 'manager_record'):
            return 'Manager'
        return 'HR'

    def get_role_display(self):
        if self.role == 'HR':
            return 'HR Professional'
        return self.role

    @property
    def is_active(self):
        return True

    @property
    def display_name(self):
        return f'{self.first_name or ""} {self.last_name or ""}'.strip()

    def get_full_name(self):
        return self.display_name

    def get_short_name(self):
        return self.first_name or self.email

    def __str__(self):
        return self.email


class Employee(models.Model):
    """Employees and HR professionals (told apart by system_role).
    Managers are not stored here; they are in the manager table."""

    user = models.OneToOneField(
        User,
        primary_key=True,
        on_delete=models.CASCADE,
        db_column='user_id',
        related_name='employee_record',
    )
    system_role = models.CharField(
        max_length=100,
        choices=[
            ('HR', 'HR Professional'),
            ('Employee', 'Employee'),
        ],
    )
    hire_date = models.DateField()

    manager = models.ForeignKey(
    'Manager',
    on_delete=models.SET_NULL,
    db_column='manager_id',
    related_name='managed_employees',
    blank=True,
    null=True,
)

    class Meta:
        db_table = 'employee'


class Manager(models.Model):
    user = models.OneToOneField(
        User,
        primary_key=True,
        on_delete=models.CASCADE,
        db_column='user_id',
        related_name='manager_record',
    )

    class Meta:
        db_table = 'manager'


class Project(models.Model):
    project_id = models.AutoField(primary_key=True)
    title = models.CharField(max_length=255)
    description = models.TextField(blank=True, null=True)
    manager = models.ForeignKey(
        Manager,
        on_delete=models.PROTECT,
        db_column='manager_id',
        related_name='projects',
    )
        # Set automatically when a project is created. Projects created before this
    # field existed have no date (null) and show "—" in the projects table.
    created_at = models.DateTimeField(auto_now_add=True, null=True, blank=True)
    class Meta:
        db_table = 'project'


class Task(models.Model):
    task_id = models.AutoField(primary_key=True)
    title = models.CharField(max_length=255)
    description = models.TextField(blank=True, null=True)
    priority = models.CharField(max_length=50, blank=True, null=True)
    start_date = models.DateField(blank=True, null=True)
    due_date = models.DateField(blank=True, null=True)
    feedback = models.TextField(blank=True, null=True)
    estimated_hours = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        blank=True,
        null=True,
    )
    created_at = models.DateTimeField(blank=True, null=True)
    privacy = models.CharField(max_length=50, blank=True, null=True)
    status = models.CharField(max_length=50, default='todo')
    project = models.ForeignKey(
        Project,
        on_delete=models.PROTECT,
        db_column='project_id',
        related_name='tasks',
        null=True,
        blank=True
    )
    employee = models.ForeignKey(
        Employee,
        on_delete=models.PROTECT,
        db_column='employee_id',
        related_name='tasks',
    )

    class Meta:
        db_table = 'task'


class Skill(models.Model):
    skill_id = models.AutoField(primary_key=True)
    name = models.CharField(max_length=255)

    class Meta:
        db_table = 'skills'


class EmployeeSkill(models.Model):
    pk = models.CompositePrimaryKey('employee', 'skill')
    employee = models.ForeignKey(
        Employee,
        on_delete=models.CASCADE,
        db_column='employee_id',
        related_name='skill_records',
    )
    skill = models.ForeignKey(
        Skill,
        on_delete=models.CASCADE,
        db_column='skill_id',
        related_name='employee_records',
    )
    skill_level = models.CharField(max_length=50, blank=True, null=True)

    class Meta:
        db_table = 'employee_skills'


class TaskSkill(models.Model):
    pk = models.CompositePrimaryKey('task', 'skill')
    task = models.ForeignKey(
        Task,
        on_delete=models.CASCADE,
        db_column='task_id',
        related_name='skill_records',
    )
    skill = models.ForeignKey(
        Skill,
        on_delete=models.CASCADE,
        db_column='skill_id',
        related_name='task_records',
    )
    skill_level = models.CharField(max_length=50, blank=True, null=True)
    # True = required skill (excludes people without it), False = optional (ranking only).
    is_required = models.BooleanField(default=True)

    class Meta:
        db_table = 'task_skills'


class AttendanceRecord(models.Model):
    pk = models.CompositePrimaryKey('employee', 'attendance_date')
    employee = models.ForeignKey(
        Employee,
        on_delete=models.CASCADE,
        db_column='employee_id',
        related_name='attendance_records',
    )
    attendance_date = models.DateField()
    check_in_time = models.TimeField(blank=True, null=True)
    check_out_time = models.TimeField(blank=True, null=True)
    # Saved when the employee checks in / out (or HR corrects the times), using
    # the organization's workday settings at that moment, so later changes to
    # the settings do not change past records. The displayed status is derived
    # (attendance.services.day_status) and is not stored; leave is read from
    # LeaveRequest and is never written here.
    is_late = models.BooleanField(default=False)
    left_early = models.BooleanField(default=False)

    class Meta:
        db_table = 'attendancerecord'


class LeaveType(models.Model):
    """A kind of leave that HR offers in its organization, with a yearly limit
    in working days. The annual leave type is created by the system: the
    employee's limit depends on the hire date (Saudi Labor Law, art. 109):
    limit_days before five full years of service and
    limit_days_after_five_years from then on. HR may raise both, but not
    below the legal minimums of 21 and 30 days."""

    leave_type_id = models.AutoField(primary_key=True)
    name = models.CharField(max_length=255)
    limit_days = models.IntegerField(blank=True, null=True)
    limit_days_after_five_years = models.IntegerField(blank=True, null=True)
    is_annual = models.BooleanField(default=False)
    org = models.ForeignKey(
        Organization,
        on_delete=models.CASCADE,
        db_column='org_id',
        related_name='leave_types',
    )

    class Meta:
        db_table = 'leavetype'
        constraints = [
            models.UniqueConstraint(
                Lower('name'), 'org', name='leavetype_unique_name_per_org',
            ),
            models.UniqueConstraint(
                fields=['org'], condition=models.Q(is_annual=True),
                name='leavetype_one_annual_per_org',
            ),
            models.CheckConstraint(
                condition=models.Q(limit_days__gte=0) | models.Q(limit_days__isnull=True),
                name='leavetype_limit_days_not_negative',
            ),
            models.CheckConstraint(
                condition=models.Q(is_annual=False) | (
                    models.Q(limit_days__gte=21) & models.Q(limit_days_after_five_years__gte=30)
                ),
                name='leavetype_annual_not_below_labor_law',
            ),
            models.CheckConstraint(
                condition=models.Q(is_annual=True) | models.Q(limit_days_after_five_years__isnull=True),
                name='leavetype_after_five_years_only_for_annual',
            ),
        ]

    def __str__(self):
        return self.name


class LeaveRequest(models.Model):
    PENDING = 'Pending'
    APPROVED = 'Approved'
    REJECTED = 'Rejected'
    STATUSES = [(PENDING, PENDING), (APPROVED, APPROVED), (REJECTED, REJECTED)]

    request_id = models.AutoField(primary_key=True)
    start_date = models.DateField()
    end_date = models.DateField()
    note = models.TextField(blank=True, null=True)
    status = models.CharField(max_length=50, choices=STATUSES, default=PENDING)
    submitted_at = models.DateTimeField(default=timezone.now)
    employee = models.ForeignKey(
        Employee,
        on_delete=models.PROTECT,
        db_column='employee_id',
        related_name='leave_requests',
    )
    leave_type = models.ForeignKey(
        LeaveType,
        on_delete=models.PROTECT,
        db_column='leave_type_id',
        related_name='requests',
    )

    class Meta:
        db_table = 'leaverequest'
        constraints = [
            models.CheckConstraint(
                condition=models.Q(end_date__gte=models.F('start_date')),
                name='leaverequest_end_not_before_start',
            ),
        ]


class MeetingSchedule(models.Model):
    meeting_id = models.AutoField(primary_key=True)
    google_event_id = models.CharField(max_length=255, blank=True, null=True)
    starts_at = models.TimeField(blank=True, null=True)
    ends_at = models.TimeField(blank=True, null=True)
    date = models.DateField(blank=True, null=True)
    employee = models.ForeignKey(
        Employee,
        on_delete=models.CASCADE,
        db_column='employee_id',
        related_name='meetings',
    )

    class Meta:
        db_table = 'meetingschedule'


class Goal(models.Model):
    goal_id = models.AutoField(primary_key=True)
    name = models.CharField(max_length=255)
    description = models.TextField(blank=True, null=True)
    type = models.CharField(max_length=50, blank=True, null=True)
    weight = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        blank=True,
        null=True,
    )
    # Period code of the goal: annual, Q1-Q4 or M1-M12 (the start and end dates are derived from it and the year).
    time_period = models.CharField(max_length=100, blank=True, null=True)
    rating = models.DecimalField(
        max_digits=3,
        decimal_places=2,
        blank=True,
        null=True,
    )
    manager = models.ForeignKey(
        Manager,
        on_delete=models.PROTECT,
        db_column='manager_id',
        related_name='goals',
    )
    # --- KPI fields (goals feature) ---
    # target_value / actual_value are numbers so progress and rating can be calculated.
    employee = models.ForeignKey(
        Employee,
        on_delete=models.PROTECT,
        db_column='employee_id',
        related_name='goals',
        blank=True,
        null=True,
    )
    evaluation_year = models.PositiveSmallIntegerField(blank=True, null=True)
    # Derived (/overallScore): the employee's overall score for this year, calculated
    # from the goal ratings and refreshed whenever a goal or a linked task changes.
    overall_score = models.DecimalField(
        max_digits=5, decimal_places=2, blank=True, null=True,
    )
    target_value = models.DecimalField(
        max_digits=10, decimal_places=2, blank=True, null=True,
    )
    actual_value = models.DecimalField(
        max_digits=10, decimal_places=2, blank=True, null=True,
    )
    # Manager approval of the employee's evaluation for a finished year. It is set
    # on every goal of that employee and year at once; until then the year is
    # "pending approval" and the employee does not see the ratings.
    approved_at = models.DateTimeField(blank=True, null=True)
    approved_by = models.ForeignKey(
        Manager,
        on_delete=models.SET_NULL,
        db_column='approved_by_id',
        related_name='approved_goals',
        blank=True,
        null=True,
    )

    class Meta:
        db_table = 'goal'

    @property
    def period_start(self):
        """Derived: first day of the period (not stored)."""
        return self._period()[0]

    @property
    def period_end(self):
        """Derived: last day of the period (not stored)."""
        return self._period()[1]

    def _period(self):
        from goals import rules

        if not self.time_period or self.evaluation_year is None:
            return None, None
        return rules.period_dates(self.time_period, self.evaluation_year)


class TaskGoal(models.Model):
    pk = models.CompositePrimaryKey('task', 'goal')
    task = models.ForeignKey(
        Task,
        on_delete=models.CASCADE,
        db_column='task_id',
        related_name='goal_records',
    )
    goal = models.ForeignKey(
        Goal,
        on_delete=models.CASCADE,
        db_column='goal_id',
        related_name='task_records',
    )

    class Meta:
        db_table = 'task_goal'




class BurnoutSurvey(models.Model):
    survey_id = models.AutoField(primary_key=True)
    submission_date = models.DateField(blank=True, null=True)
    exhaustion_score = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        blank=True,
        null=True,
    )
    mental_distance_score = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        blank=True,
        null=True,
    )
    cognitive_impairment_score = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        blank=True,
        null=True,
    )
    emotional_impairment_score = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        blank=True,
        null=True,
    )
    overall_score = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        blank=True,
        null=True,
    )
    # Answers to the questions used by the burnout prediction model. They are
    # asked in the same well-being survey as the BAT-12; all are required in the
    # form, the columns are nullable so a row can exist without them.
    stress_score = models.PositiveSmallIntegerField(blank=True, null=True)
    work_life_balance_score = models.PositiveSmallIntegerField(blank=True, null=True)
    meetings_per_day = models.PositiveSmallIntegerField(blank=True, null=True)
    sleep_hours_per_night = models.DecimalField(max_digits=3, decimal_places=1, blank=True, null=True)
    vacation_days_taken = models.PositiveSmallIntegerField(blank=True, null=True)
    social_support_score = models.PositiveSmallIntegerField(blank=True, null=True)
    manager_support_score = models.PositiveSmallIntegerField(blank=True, null=True)
    exercise_days_per_week = models.PositiveSmallIntegerField(blank=True, null=True)
    autonomy_score = models.PositiveSmallIntegerField(blank=True, null=True)
    ai_tools_daily = models.BooleanField(blank=True, null=True)
    employee = models.ForeignKey(
        Employee,
        on_delete=models.PROTECT,
        db_column='employee_id',
        related_name='burnout_surveys',
    )

    class Meta:
        db_table = 'burnoutsurvey'


class BurnoutPrediction(models.Model):
    predicted_id = models.AutoField(primary_key=True, db_column='predictedID')
    prediction_date = models.DateField(db_column='predictiondate')
    risk_score = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        db_column='riskscore',
    )
    risk_level = models.CharField(max_length=50, db_column='risklevel')
    employee = models.ForeignKey(
        Employee,
        on_delete=models.PROTECT,
        db_column='employee_id',
        related_name='burnout_predictions',
    )
    # the survey this prediction was made from (one prediction per survey)
    survey = models.OneToOneField(
        'BurnoutSurvey',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        db_column='survey_id',
        related_name='prediction',
    )
    # inputs the model had to estimate because they were missing, comma separated
    missing_inputs = models.CharField(max_length=500, blank=True, default='', db_column='missinginputs')

    class Meta:
        db_table = 'burnoutprediction'


class PredictionFactor(models.Model):
    """One of the main factors behind one burnout prediction.

    Weak entity: it is identified by the prediction it explains together with
    its own factor name (primary key: predictionID + factorName)."""

    pk = models.CompositePrimaryKey('prediction', 'factor_name')
    prediction = models.ForeignKey(
        BurnoutPrediction,
        on_delete=models.CASCADE,
        db_column='predictionID',
        related_name='factors',
    )
    factor_name = models.CharField(max_length=255)
    contribution = models.DecimalField(max_digits=5, decimal_places=2)

    class Meta:
        db_table = 'predictionfactor'