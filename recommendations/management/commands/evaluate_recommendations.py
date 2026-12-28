from django.core.management.base import BaseCommand

from recommendations.evaluation import evaluate


class Command(BaseCommand):
    help = "Compares the recommendations with the managers' choices (totals only)."

    def add_arguments(self, parser):
        parser.add_argument('--org', type=int, help='Only this organization (its id).')

    def handle(self, *args, **options):
        result = evaluate(options['org'])
        self.stdout.write(f"Tasks created after a recommendation: {result['tasks']}")
        if not result['tasks']:
            return
        lines = [('Ranking the managers saw', result['shown']), *result['weights'].items()]
        self.stdout.write(f"{'':<28}{'Top-1':>8}{'Top-5':>8}{'MRR':>8}")
        for name, values in lines:
            self.stdout.write(f"{name:<28}{values['top_1']:>8.0%}{values['top_5']:>8.0%}{values['mrr']:>8.2f}")
