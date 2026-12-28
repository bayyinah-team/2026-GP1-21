"""Keeps the ranking a manager saw together with the employee they chose.

The ranking travels through the browser as a signed text, so nothing is stored
for a recommendation that does not end in a task, and the values cannot be
changed on the way."""
from django.core import signing

from accounts.models import Employee

from .models import RecommendationCandidate
from .rules import FACTORS

SALT = 'recommendations.choice'
MAX_AGE = 24 * 60 * 60  # seconds; an older ranking no longer describes the team


def _details(title, description, start, due, hours, skills):
    """The task details the ranking was made for, in a form that can be compared.
    skills = (skill id, level, required) for each skill."""
    return [
        title.strip(), (description or '').strip(), str(start), str(due), f'{float(hours):g}',
        sorted([skill_id, level or '', required] for skill_id, level, required in skills),
    ]


def make_token(manager_user, data, ranking):
    """data = the validated recommendation request."""
    details = _details(
        data['title'], data['description'], data['start_date'], data['due_date'], data['estimated_hours'],
        [(s['skill_id'], s.get('level'), s['required']) for s in data['skills']],
    )
    return signing.dumps(
        {'manager': manager_user.pk, 'details': details, 'ranking': ranking}, salt=SALT, compress=True,
    )


def save_choice(manager_user, token, task):
    """Save the ranking with the new task. Returns the number of saved rows: 0 when
    there is no ranking, or it does not belong to this manager and this task. It
    never stops the task from being created."""
    if not token:
        return 0
    try:
        saved = signing.loads(token, salt=SALT, max_age=MAX_AGE)
    except signing.BadSignature:  # changed or too old
        return 0
    details = _details(
        task.title, task.description, task.start_date, task.due_date, task.estimated_hours,
        list(task.skill_records.values_list('skill_id', 'skill_level', 'is_required')),
    )
    if saved['manager'] != manager_user.pk or saved['details'] != details:
        return 0
    # Someone may have been removed since the list was shown.
    existing = set(
        Employee.objects.filter(pk__in=[row['employee_id'] for row in saved['ranking']]).values_list('pk', flat=True)
    )
    return len(RecommendationCandidate.objects.bulk_create([
        RecommendationCandidate(
            task=task,
            employee_id=row['employee_id'],
            rank=rank,
            score=str(row['score']),
            multiplier=row['multiplier'],
            is_chosen=row['employee_id'] == task.employee_id,
            **{name: row[name] for name in FACTORS},
        )
        for rank, row in enumerate(saved['ranking'], start=1)
        if row['employee_id'] in existing
    ]))
