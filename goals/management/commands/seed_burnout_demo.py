"""Demo data for trying the burnout prediction end to end.

    python manage.py seed_burnout_demo             # create it
    python manage.py seed_burnout_demo --remove    # delete only this demo data

Everything is created in its own organization ("Bayyinah Burnout Demo"), so real
data is never changed. It does not change the database structure (no migrations).
Password for every account: Demo12345

Accounts:
    burn.hr@demo.test
    burn.manager@demo.test    (manager of ALL 40 employees)
    burn.emp01@demo.test ... burn.emp40@demo.test

    emp01-emp25  already sent the monthly survey, so they have a REAL prediction:
                 the survey was saved through the same code the website uses and the
                 model was run on it. A few of them also have older months.
    emp26-emp40  (15 employees) did NOT send the survey: no prediction yet.

The 25 who answered are in five groups, so every "overall reading" appears:
    healthy, moderate, burnt out, model high / BAT low, BAT high / model low
"""
import random
from datetime import date, timedelta

from django.core.management.base import BaseCommand
from django.db import connection, transaction
from django.utils import timezone

from accounts.models import (
    BurnoutPrediction, BurnoutSurvey, Employee, EmployeeSkill, Goal, Manager, Organization,
    Project, Task, TaskSkill, User,
)
from burnout import services as burnout_services
from burnout import surveys
from goals import services as goal_services
from goals.management.commands.seed_full_demo import Command as FullDemo
from recommendations import rules as work_rules

ORG_NAME = 'Bayyinah Burnout Demo'
PASSWORD = 'Demo12345'

FIRST_F = ['Layla', 'Reem', 'Dana', 'Nada', 'Hessa', 'Joud', 'Rana', 'Sara', 'Noura', 'Maha',
           'Lama', 'Aisha', 'Ghada', 'Haifa', 'Abeer', 'Shahd', 'Jood', 'Razan', 'Arwa', 'Lujain']
FIRST_M = ['Omar', 'Fahad', 'Yousef', 'Saud', 'Talal', 'Majed', 'Badr', 'Khalid', 'Nasser', 'Faisal',
           'Salman', 'Turki', 'Abdullah', 'Waleed', 'Rayan', 'Hamad', 'Sultan', 'Ziyad', 'Anas', 'Mazen']
LAST = ['Alharbi', 'Alotaibi', 'Alqahtani', 'Alghamdi', 'Alzahrani', 'Alshehri', 'Aldosari', 'Almutairi',
        'Alsubaie', 'Aljuhani', 'Alanazi', 'Alshammari', 'Alenezi', 'Almalki', 'Alsaedi', 'Alruwaili']
DEPARTMENTS = ['Engineering', 'Operations', 'Design', 'Support', 'Finance']
TITLES = {
    'Engineering': ['Software Engineer', 'QA Engineer', 'DevOps Engineer'],
    'Operations': ['Operations Analyst', 'Project Coordinator', 'Logistics Officer'],
    'Design': ['UX Designer', 'Graphic Designer', 'Product Designer'],
    'Support': ['Support Specialist', 'Customer Success Agent', 'Technical Support'],
    'Finance': ['Accountant', 'Financial Analyst', 'Budget Officer'],
}
SENIORITY = ['Junior', 'Mid', 'Senior', 'Lead']
SKILLS = ['Python', 'SQL', 'Communication', 'Excel', 'Design', 'Project Management']

# group -> how many of the 25 employees who answered
GROUPS = (['healthy'] * 7 + ['moderate'] * 6 + ['burnt_out'] * 5
          + ['model_high_bat_low'] * 4 + ['bat_high_model_low'] * 3)

# group -> (BAT answer range, model answers, workload)
#   model answers: (low, high) for each question, drawn at random inside the range
HEALTHY = dict(stress=(2, 4), wlb=(2, 4), meetings=(2, 4), sleep=(6.5, 8.0), vacation=(12, 25),
               social=(6, 9), manager=(6, 9), exercise=(2, 5), autonomy=(6, 9))
MODERATE = dict(stress=(5, 8), wlb=(5, 8), meetings=(4, 7), sleep=(5.5, 7.0), vacation=(4, 12),
                social=(3, 6), manager=(3, 6), exercise=(0, 2), autonomy=(3, 6))
BAD = dict(stress=(8, 10), wlb=(8, 10), meetings=(6, 9), sleep=(4.5, 5.6), vacation=(0, 4),
           social=(1, 4), manager=(1, 4), exercise=(0, 1), autonomy=(1, 4))
PROFILE = {
    'healthy': dict(bat=(1, 2), model=HEALTHY, hours=(30, 40), close=0.0, tasks=3),
    'moderate': dict(bat=(2, 3), model=MODERATE, hours=(40, 46), close=0.3, tasks=4),
    'burnt_out': dict(bat=(4, 5), model=BAD, hours=(52, 62), close=0.9, tasks=6),
    'model_high_bat_low': dict(bat=(1, 2), model=BAD, hours=(50, 60), close=0.8, tasks=5),
    'bat_high_model_low': dict(bat=(4, 5), model=HEALTHY, hours=(34, 40), close=0.1, tasks=3),
    'no_survey': dict(bat=None, model=None, hours=(32, 50), close=0.3, tasks=4),
}


class Command(FullDemo):
    help = 'Create (or with --remove, delete) demo data for the burnout prediction.'

    def add_arguments(self, parser):
        parser.add_argument('--remove', action='store_true', help='Delete the demo data.')

    @transaction.atomic
    def handle(self, *args, **options):
        self.stdout.write(f'Database: {connection.settings_dict["NAME"]}')
        if options['remove']:
            return self.remove()
        return self.create()

    # ---------- remove ----------

    def remove(self):
        org = Organization.objects.filter(name=ORG_NAME).first()
        if org is None:
            self.stdout.write('No demo data found.')
            return
        users = User.objects.filter(org=org)
        employees = Employee.objects.filter(user__in=users)
        BurnoutPrediction.objects.filter(employee__in=employees).delete()   # its factors go with it
        BurnoutSurvey.objects.filter(employee__in=employees).delete()
        Goal.objects.filter(manager__user__in=users).delete()
        TaskSkill.objects.filter(task__employee__in=employees).delete()
        Task.objects.filter(employee__in=employees).delete()
        EmployeeSkill.objects.filter(employee__in=employees).delete()
        Project.objects.filter(manager__user__in=users).delete()
        users.delete()
        org.delete()
        self.stdout.write(self.style.SUCCESS('Burnout demo data deleted.'))

    # ---------- create ----------

    def create(self):
        if Organization.objects.filter(name=ORG_NAME).exists():
            self.stdout.write('The burnout demo already exists. Run with --remove first to rebuild it.')
            return
        self.rng = random.Random(2026)
        self.today = timezone.localdate()
        self.year = self.today.year
        self.skills = {}
        self.org = Organization.objects.create(name=ORG_NAME)

        hr = self.user('burn.hr', 'Hala', 'Alsaud', 'HR Specialist', 'People', 'Female')
        Employee.objects.create(user=hr, system_role='HR', hire_date=date(2015, 1, 1))

        boss = self.user('burn.manager', 'Khalid', 'Alsubaie', 'Head of Delivery', 'Engineering', 'Male')
        boss.seniority_level = 'Manager'
        boss.save()
        Employee.objects.create(user=boss, system_role='Manager', hire_date=date(2016, 1, 1))
        manager = Manager.objects.create(user=boss)
        self.projects = [Project.objects.create(title=f'{d} Programme', manager=manager) for d in DEPARTMENTS]

        groups = GROUPS[:]
        self.rng.shuffle(groups)
        groups += ['no_survey'] * 15
        self.rows = []
        for number, group in enumerate(groups, start=1):
            female = number % 2 == 1
            first = self.rng.choice(FIRST_F if female else FIRST_M)
            last = self.rng.choice(LAST)
            department = DEPARTMENTS[number % len(DEPARTMENTS)]
            user = self.user(f'burn.emp{number:02d}', first, last, self.rng.choice(TITLES[department]),
                             department, 'Female' if female else 'Male')
            user.seniority_level = self.rng.choice(SENIORITY)
            user.save()
            Employee.objects.create(
                user=user, system_role='Employee', manager=manager,
                hire_date=self.today - timedelta(days=self.rng.randint(120, 2500)),
            )
            employee = Employee.objects.get(pk=user.pk)
            for name in self.rng.sample(SKILLS, 2):
                EmployeeSkill.objects.create(employee=employee, skill=self.skill(name), skill_level='intermediate')
            self.rows.append((number, group, employee))

        for number, group, employee in self.rows:
            profile = PROFILE[group]
            self.make_tasks(employee, profile, self.projects[number % len(self.projects)])
            self.make_goals(employee, group)
            if profile['bat'] is not None:
                self.answer_survey(employee, profile, months_back=3 if number % 4 == 0 else 0)

        for employee_id, year in set(Goal.objects.values_list('employee_id', 'evaluation_year')):
            goal_services.refresh_overall_score(employee_id, year, self.today)
        self.report()

    # ---------- tasks and KPIs ----------

    def make_tasks(self, employee, profile, project):
        """Open tasks sized so that the planned hours of this week match the
        profile, and a share of them are overdue or due within 3 days."""
        week_start = self.today - timedelta(days=(self.today.weekday() + 1) % 7)
        week_end = week_start + timedelta(days=6)
        count = profile['tasks']
        weekly = self.rng.uniform(*profile['hours'])
        close_count = round(count * profile['close'])
        for index in range(count):
            if index < close_count:
                # overdue or due soon, but not before this week (older tasks add no hours to it)
                due = self.today + timedelta(days=self.rng.randint(max((week_start - self.today).days, -4), 2))
            else:
                due = self.today + timedelta(days=self.rng.randint(8, 25))
            start = min(week_start, due - timedelta(days=3))
            all_days = max(work_rules.working_days(start, due), 1)
            in_week = work_rules.working_days(max(start, week_start), min(due, week_end))
            hours = (weekly / count) * all_days / in_week if in_week else 4
            status = self.rng.choice(['todo', 'in_progress', 'in_progress', 'in_review'])
            Task.objects.create(
                title=f'Open task {index + 1}', status=status, project=project, employee=employee,
                start_date=start, due_date=due, priority=self.rng.choice(['medium', 'high']),
                estimated_hours=round(min(hours, 150), 1), privacy='public',
                created_at=timezone.now(), description='Demo task',
            )
        for index in range(3):                                    # finished work, for the KPIs
            due = self.today - timedelta(days=self.rng.randint(15, 120))
            self.task(employee, project, f'Finished task {index + 1}', 'completed', due, hours=6)

    def make_goals(self, employee, group):
        bad = group in ('burnt_out', 'model_high_bat_low')
        reached = self.rng.uniform(0.45, 0.8) if bad else self.rng.uniform(0.9, 1.2)
        self.goal(employee, 'Delivery quality', 'Manual', 'annual', 50, 10, round(10 * reached, 1))
        goal = self.goal(employee, 'Completed tasks', 'Task-based', 'annual', 50, 3)
        self.link(goal, self.tasks_in(employee, goal))

    # ---------- the monthly survey and the real prediction ----------

    def answer_survey(self, employee, profile, months_back):
        """Save the survey with the same code as the website, then run the model.
        `months_back` older months are saved too, so the history has several rows."""
        for back in range(months_back, -1, -1):
            day = self.today if back == 0 else self.today.replace(day=15) - timedelta(days=30 * back)
            bat_answers = [self.rng.randint(*profile['bat']) for _ in range(12)]
            ranges = profile['model']
            answers = {
                'stress_score': self.rng.randint(*ranges['stress']),
                'work_life_balance_score': self.rng.randint(*ranges['wlb']),
                'meetings_per_day': self.rng.randint(*ranges['meetings']),
                'sleep_hours_per_night': round(self.rng.uniform(*ranges['sleep']) * 2) / 2,
                'vacation_days_taken': self.rng.randint(*ranges['vacation']),
                'social_support_score': self.rng.randint(*ranges['social']),
                'manager_support_score': self.rng.randint(*ranges['manager']),
                'exercise_days_per_week': self.rng.randint(*ranges['exercise']),
                'autonomy_score': self.rng.randint(*ranges['autonomy']),
                'ai_tools_daily': self.rng.random() < 0.5,
            }
            surveys.submit(employee, bat_answers, answers, today=day)
            survey = BurnoutSurvey.objects.filter(employee_id=employee.pk).order_by('-survey_id').first()
            burnout_services.run_prediction(employee, survey=survey, today=day)

    # ---------- report ----------

    def report(self):
        self.stdout.write(self.style.SUCCESS(f'Burnout demo created in "{ORG_NAME}". Password for all: {PASSWORD}'))
        self.stdout.write('\nHR       burn.hr@demo.test')
        self.stdout.write('Manager  burn.manager@demo.test  (manager of all 40 employees)\n')
        self.stdout.write('Employee   group                  model            BAT      overall reading')
        for number, group, employee in self.rows:
            email = f'burn.emp{number:02d}@demo.test'
            if group == 'no_survey':
                self.stdout.write(f'{email}  {group:<22} - no survey, no prediction yet')
                continue
            prediction = burnout_services.predict(employee)
            extra = burnout_services.assessment(employee, prediction)
            combined = extra['combined']['label'] if extra['combined'] else '-'
            self.stdout.write(
                f"{email}  {group:<22} {prediction['level']:<8} {prediction['score']:>4.1f}"
                f"   {extra['bat']['zone']:<7}  {combined}"
            )
