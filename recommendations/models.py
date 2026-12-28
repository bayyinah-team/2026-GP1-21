from django.db import models

from accounts.models import Employee, Task


class RecommendationCandidate(models.Model):
    """One eligible employee in the ranking the manager saw before creating a task.

    Saved together with the task, for every eligible employee (rank 1 to 5 were
    shown). is_chosen marks the employee the manager gave the task to; no chosen
    row means the manager took someone outside the ranking. Used only to compare
    the recommendations with the managers' choices (evaluation.py)."""

    pk = models.CompositePrimaryKey('task', 'employee')
    task = models.ForeignKey(
        Task, on_delete=models.CASCADE, db_column='task_id', related_name='recommendation_candidates',
    )
    employee = models.ForeignKey(
        Employee, on_delete=models.CASCADE, db_column='employee_id', related_name='recommendation_records',
    )
    rank = models.PositiveSmallIntegerField()
    score = models.DecimalField(max_digits=3, decimal_places=2)
    # The factor scores, 0 to 1. Null = the factor had no data and was not counted.
    availability = models.FloatField()
    skill = models.FloatField(blank=True, null=True)
    experience = models.FloatField(blank=True, null=True)
    similarity = models.FloatField(blank=True, null=True)
    # 1 = not lowered; below 1 = lowered because of a high burnout level.
    multiplier = models.FloatField(default=1)
    is_chosen = models.BooleanField(default=False)

    class Meta:
        db_table = 'recommendation_candidates'
        constraints = [
            models.UniqueConstraint(
                fields=['task'], condition=models.Q(is_chosen=True), name='one_chosen_candidate_per_task',
            ),
        ]
