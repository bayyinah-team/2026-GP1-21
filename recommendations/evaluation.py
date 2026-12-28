"""Compares the recommendations with the employees the managers chose.

For each task created after a recommendation: at which rank was the chosen employee?
  Top-1 = share of tasks where the first recommendation was chosen
  Top-5 = share of tasks where one of the five shown employees was chosen
  MRR   = average of 1 / rank of the chosen employee (0 when not in the ranking)
The same tasks are ranked again with other weights, to see which weights are
closest to the managers. Only totals are returned, never one person's result."""
from .models import RecommendationCandidate
from .rules import FACTORS, combine
from .services import TOP_N

EQUAL = dict.fromkeys(FACTORS, 1)
# Correia et al. (2026): competency 0.30, availability 0.30, workload 0.25, expertise 0.15.
# Our availability factor covers their availability and workload; they have no text similarity.
CORREIA = {'availability': 0.55, 'skill': 0.30, 'experience': 0.15, 'similarity': 0}

WEIGHTS = {
    'Equal weights (used)': EQUAL,
    'Weights of Correia et al.': CORREIA,
    **{f'Without {name}': {**EQUAL, name: 0} for name in FACTORS},
}


def measures(ranks):
    """ranks = the rank of the chosen employee in each task, None = not in the ranking."""
    if not ranks:
        return None
    count = len(ranks)
    return {
        'top_1': sum(rank == 1 for rank in ranks) / count,
        'top_5': sum(rank is not None and rank <= TOP_N for rank in ranks) / count,
        'mrr': sum(1 / rank for rank in ranks if rank) / count,
    }


def rank_with(rows, weights):
    """The rank of the chosen employee when the rows of one task are ranked with
    these weights. Equal scores keep the order the manager saw."""
    def new_score(row):
        return combine({name: getattr(row, name) for name in FACTORS}, weights) * row.multiplier

    ordered = sorted(rows, key=lambda row: (-round(new_score(row), 2), row.rank))
    return next((rank for rank, row in enumerate(ordered, start=1) if row.is_chosen), None)


def evaluate(org_id=None):
    """{'tasks': number of tasks, 'shown': measures of the ranking the managers saw,
    'weights': {name: measures}}"""
    rows = RecommendationCandidate.objects.order_by('task_id', 'rank')
    if org_id is not None:
        rows = rows.filter(employee__user__org_id=org_id)
    tasks = {}
    for row in rows:
        tasks.setdefault(row.task_id, []).append(row)
    groups = list(tasks.values())
    return {
        'tasks': len(groups),
        'shown': measures([next((r.rank for r in group if r.is_chosen), None) for group in groups]),
        'weights': {
            name: measures([rank_with(group, weights) for group in groups])
            for name, weights in WEIGHTS.items()
        },
    }
