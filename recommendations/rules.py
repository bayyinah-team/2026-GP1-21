"""Recommendation rules as plain functions (no database), so they are easy to test.

Filtering: mandatory conditions. An employee who fails one is excluded, with a reason.
Ranking:   an average score for the employees who passed, with reasons for the manager.
"""
from datetime import timedelta

HOURS_PER_DAY = 8  # the default workday; HR can change it (see workday_hours)
WEEKEND_DAYS = {4, 5}  # Friday, Saturday (Python counts Monday as 0)

# skill_level text -> number. Must match the values stored in employee_skills.
SKILL_LEVELS = {'beginner': 1, 'intermediate': 2, 'advanced': 3, 'expert': 4}
MAX_LEVEL = 4

# The score of an employee with a high burnout level is multiplied by this.
# At most 1 x 0.5, so they can never show more than a 50% match.
HIGH_BURNOUT_MULTIPLIER = 0.5


def level_value(text):
    """'Advanced' -> 3. Empty or unknown counts as the lowest level."""
    return SKILL_LEVELS.get((text or '').strip().lower(), 1)


def working_days(start, end, days_off=()):
    """Working days from start to end, both included, without weekends and days off."""
    days = 0
    day = start
    while day <= end:
        if day.weekday() not in WEEKEND_DAYS and day not in days_off:
            days += 1
        day += timedelta(days=1)
    return days


def workday_hours(workday_start, workday_end):
    """Length of the organization's workday in hours: 8:00 to 16:00 -> 8."""
    minutes = (workday_end.hour * 60 + workday_end.minute) - (workday_start.hour * 60 + workday_start.minute)
    return minutes / 60


def capacity_hours(start, end, days_off=(), hours_per_day=HOURS_PER_DAY):
    """Hours an employee can work in the period. days_off = their approved leave days."""
    return working_days(start, end, days_off) * hours_per_day


def skill_gaps(has, required):
    """has = {skill_id: level number}, required = [(skill_id, name, level number)].
    Only required skills are checked here; optional skills never exclude anyone.
    Returns the problems, e.g. ['missing SQL', 'Python level too low']."""
    gaps = []
    for skill_id, name, needed in required:
        if skill_id not in has:
            gaps.append(f'missing {name}')
        elif has[skill_id] < needed:
            gaps.append(f'{name} level too low')
    return gaps


def remaining_hours(capacity, busy_hours):
    """Free hours left in the period: max(0, capacity - busy)."""
    return max(0.0, float(capacity) - float(busy_hours))


def exclusion_reason(on_leave, gaps, capacity, busy_hours=0, task_hours=None):
    """Why an employee is excluded, or None if they are eligible.
    on_leave = they have approved leave in the period, capacity = their working hours in it,
    busy_hours = hours already taken by tasks and meetings in it,
    task_hours = hours the new task needs. Free time is a hard condition:
    an employee whose free hours do not cover the new task is excluded."""
    if capacity == 0:
        if on_leave:
            return 'On approved leave for the whole task period'
        return 'No working days left in the task period'
    if gaps:
        return 'Skills: ' + ', '.join(gaps)
    free = remaining_hours(capacity, busy_hours)
    if free == 0:
        return 'No free working hours in the task period'
    if task_hours is not None and float(task_hours) > free:
        return f'Insufficient available working hours ({float(task_hours):g}h needed, {free:g}h free)'
    return None


def score(has, required, optional, past_tasks, most_past_tasks, busy_hours, capacity, meaning=None,
          high_burnout_on=None, meaning_known=True):
    """Score between 0 and 1 for an eligible employee, with the reasons behind it.

    Every factor is a number from 0 to 1, and the score is their average
    (all factors count the same). A factor is only counted when there is
    data behind it, so "unknown" never counts as 0 or as a perfect 1:
      skill      = the employee's levels in the listed skills (required and optional)
                   / the highest level. A missing optional skill counts as 0.
                   Only when the manager listed skills.
      experience = their finished tasks with these skills / the most anyone in the team has.
                   Only when skills are listed and someone in the team has such tasks.
      free time  = 1 - (busy hours / their capacity hours), always counted
                   busy = unfinished tasks + meetings, capacity = working days without leave
      meaning    = how similar their past work is to this task (Sentence Transformers),
                   only when there is text to compare. An employee without past
                   work gets the average of the others (meaning_known=False), so
                   everyone is compared on the same factors

    high_burnout_on = the date of their latest well-being survey when it shows a
    high burnout level, otherwise None. It is not a fifth factor: it only lowers
    the average, so nobody gains points from it, and an employee without a
    survey is not affected.
    """
    listed = required + optional
    workload = min(busy_hours / capacity, 1.0) if capacity else 1.0

    factors = [1 - workload]
    if listed:
        factors.append(sum(has.get(s, 0) for s, _, _ in listed) / (len(listed) * MAX_LEVEL))
        if most_past_tasks:
            factors.append(past_tasks / most_past_tasks)
    if meaning is not None:
        factors.append(meaning)
    total = sum(factors) / len(factors)

    reasons = []
    if high_burnout_on is not None:
        lowered = total * HIGH_BURNOUT_MULTIPLIER
        reasons.append(
            f'High burnout level in the latest survey ({high_burnout_on}): match lowered from '
            f'{round(total, 2):.0%} to {round(lowered, 2):.0%}. Check in before adding work'
        )
        total = lowered
    if required:
        reasons.append('Has all required skills: ' + ', '.join(n for _, n, _ in required))
    if optional:
        has_optional = [n for s, n, needed in optional if has.get(s, 0) >= needed]
        reasons.append('Optional skills: ' + (', '.join(has_optional) if has_optional else 'none'))
    if listed:
        reasons.append(f'{past_tasks} finished task(s) using these skills')
    reasons.append(f'Workload {workload:.0%}, {max(capacity - busy_hours, 0):g}h available')
    if meaning is not None and not meaning_known:
        reasons.append(f'No past work to compare, so the average of the other candidates was used ({meaning:.0%})')
    elif meaning is not None:
        reasons.append(f'Past work {meaning:.0%} similar to this task')
    return round(total, 2), reasons


def task_hours_reason(task_hours, free_hours):
    """Whether the employee's free hours in the period cover the new task."""
    needed = float(task_hours)
    free = max(float(free_hours), 0)
    if free >= needed:
        return f'Free time covers this task ({needed:g}h needed)'
    return f'Not enough free time for this task ({needed:g}h needed, {free:g}h free)'
