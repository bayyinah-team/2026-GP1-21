from rest_framework import serializers, status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.models import LeaveRequest, LeaveType
from attendance.permissions import IsEmployee
from goals.permissions import IsHR, IsManager

from . import services


def bad_request(errors):
    if isinstance(errors, str):
        errors = {'detail': errors}
    return Response(errors, status=status.HTTP_400_BAD_REQUEST)


def not_found(message):
    return Response({'detail': message}, status=status.HTTP_404_NOT_FOUND)


class LeaveRequestSerializer(serializers.Serializer):
    leave_type_id = serializers.IntegerField(required=False, allow_null=True)
    start_date = serializers.DateField(required=False, allow_null=True)
    end_date = serializers.DateField(required=False, allow_null=True)
    note = serializers.CharField(required=False, allow_blank=True, allow_null=True)


# ---------- HR: leave types (backlog 59) ----------

class LeaveTypesView(APIView):
    """GET /api/leave/types/  Leave types of the organization (any signed-in user).
    POST /api/leave/types/  {name, limit_days}  (HR only)."""

    permission_classes = [IsAuthenticated]

    def get_permissions(self):
        if self.request.method == 'POST':
            return [IsHR()]
        return super().get_permissions()

    def get(self, request):
        return Response([services.type_json(t) for t in services.leave_types(request.user.org)])

    def post(self, request):
        try:
            leave_type = services.create_type(
                request.user.org, request.data.get('name'), request.data.get('limit_days'),
            )
        except services.LeaveError as error:
            return bad_request(error.args[0])
        return Response(services.type_json(leave_type), status=status.HTTP_201_CREATED)


class LeaveTypeDetailView(APIView):
    """PATCH /api/leave/types/<id>/  {name?, limit_days?, limit_days_after_five_years?}  (HR only).
    limit_days_after_five_years is only for annual leave."""

    permission_classes = [IsHR]

    def patch(self, request, type_id):
        leave_type = LeaveType.objects.filter(pk=type_id, org_id=request.user.org_id).first()
        if leave_type is None:
            return not_found('This leave type was not found.')
        try:
            services.update_type(leave_type, request.data)
        except services.LeaveError as error:
            return bad_request(error.args[0])
        return Response(services.type_json(leave_type))


# ---------- Employee: own requests (backlog 60, 61) ----------

class MyLeaveView(APIView):
    """GET /api/leave/me/  The employee's requests and balances.
    POST /api/leave/me/  {leave_type_id, start_date, end_date, note}"""

    permission_classes = [IsEmployee]

    def get(self, request):
        employee = request.user.employee_record
        requests = (
            LeaveRequest.objects.filter(employee=employee)
            .select_related('leave_type').order_by('-start_date', '-pk')
        )
        return Response({
            'requests': [services.request_json(r) for r in requests],
            'balances': services.balances(employee),
        })

    def post(self, request):
        serializer = LeaveRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        employee = request.user.employee_record
        try:
            leave = services.submit(
                employee, data.get('leave_type_id'), data.get('start_date'),
                data.get('end_date'), data.get('note'),
            )
        except services.LeaveError as error:
            return bad_request(error.args[0])
        return Response(services.request_json(leave), status=status.HTTP_201_CREATED)


class MyLeaveDetailView(APIView):
    """DELETE /api/leave/me/<id>/  Cancel a pending request."""

    permission_classes = [IsEmployee]

    def delete(self, request, request_id):
        try:
            services.cancel(request.user.employee_record, request_id)
        except LookupError as error:
            return not_found(error.args[0])
        except services.LeaveError as error:
            return bad_request(error.args[0])
        return Response(status=status.HTTP_204_NO_CONTENT)


# ---------- Manager: review (backlog 62) ----------

class TeamLeaveView(APIView):
    """GET /api/leave/team/  Requests of the manager's direct reports. A
    pending request also shows the employee's balance for that leave type and
    who else in the team is away in the same period."""

    permission_classes = [IsManager]

    def get(self, request):
        manager = request.user.manager_record
        rows = []
        for leave in services.team_requests(manager):
            row = services.request_json(leave, with_employee=True)
            if leave.status == LeaveRequest.PENDING:
                row['balance'] = services.balance(leave.employee, leave.leave_type, leave.start_date)
                row['team_absences'] = services.team_absences(manager, leave)
            rows.append(row)
        return Response(rows)


class ReviewLeaveView(APIView):
    """POST /api/leave/team/<id>/review/  {decision: approve | reject}"""

    permission_classes = [IsManager]

    def post(self, request, request_id):
        try:
            leave = services.review(request.user.manager_record, request_id, request.data.get('decision'))
        except LookupError as error:
            return not_found(error.args[0])
        except services.LeaveError as error:
            return bad_request(error.args[0])
        return Response(services.request_json(leave, with_employee=True))
