from rest_framework.response import Response
from rest_framework.views import APIView

from goals.permissions import IsManager

from . import choices, services
from .serializers import RecommendRequestSerializer


class RecommendEmployeesView(APIView):
    """POST: the manager sends the task details and required skills, and gets
    back the eligible team members ranked, plus the excluded ones with reasons.
    Nothing is saved here: the manager still picks the assignee and creates the
    task. The answer holds a signed copy of the ranking (choice_token); the task
    form sends it back with the new task, and only then the ranking and the
    manager's choice are saved (see choices.py)."""

    permission_classes = [IsManager]

    def post(self, request):
        serializer = RecommendRequestSerializer(
            data=request.data, context={'manager': request.user},
        )
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        recommended, excluded, ranking = services.recommend(
            manager_user=request.user,
            skills=data['skills'],
            start=data['start_date'],
            end=data['due_date'],
            task_text=f"{data['title']}. {data['description']}".strip(' .'),
            new_task_hours=data.get('estimated_hours'),
        )
        return Response({
            'eligible_found': bool(recommended),
            'recommended': recommended,
            'excluded': excluded,
            'choice_token': choices.make_token(request.user, data, ranking),
        })


class SkillListView(APIView):
    """GET: the skills catalogue, to choose the skills a task needs."""

    permission_classes = [IsManager]

    def get(self, request):
        skills = services.catalogue_skills().order_by('name').values_list('skill_id', 'name')
        return Response([{'id': skill_id, 'name': name} for skill_id, name in skills])