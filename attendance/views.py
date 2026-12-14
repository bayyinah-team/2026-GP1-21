from datetime import date

from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from . import rules, services
from .permissions import IsEmployee, IsHR
from .serializers import CorrectionSerializer, WorkdaySettingsSerializer


def bad_request(errors):
    if isinstance(errors, str):
        errors = {'detail': errors}
    return Response(errors, status=status.HTTP_400_BAD_REQUEST)


def not_found(message):
    return Response({'detail': message}, status=status.HTTP_404_NOT_FOUND)


# ---------- Employee ----------

class CheckInView(APIView):
    """POST /api/attendance/check-in/  (Employee only). Uses the server time."""

    permission_classes = [IsEmployee]

    def post(self, request):
        employee = request.user.employee_record
        try:
            services.check_in(employee)
        except services.AttendanceError as error:
            return bad_request(error.args[0])
        return Response(services.today_state(employee), status=status.HTTP_201_CREATED)


class CheckOutView(APIView):
    """POST /api/attendance/check-out/  (Employee only). Uses the server time."""

    permission_classes = [IsEmployee]

    def post(self, request):
        employee = request.user.employee_record
        try:
            services.check_out(employee)
        except services.AttendanceError as error:
            return bad_request(error.args[0])
        return Response(services.today_state(employee))


class TodayView(APIView):
    """GET /api/attendance/today/  Today's state for the home card and the
    navigation bar button."""

    permission_classes = [IsEmployee]

    def get(self, request):
        return Response(services.today_state(request.user.employee_record))


class MyAttendanceView(APIView):
    """GET /api/attendance/me/?month=YYYY-MM  One row per working day of the
    month (no future days) and the Late / Missing check-out / Absent counts."""

    permission_classes = [IsEmployee]

    def get(self, request):
        try:
            start, end = services.parse_month(request.query_params.get('month'))
        except services.AttendanceError as error:
            return bad_request({'month': error.args[0]})
        employee = request.user.employee_record
        rows = services.employee_rows([employee], start, end)[employee.pk]
        return Response({
            'month': start.strftime('%Y-%m'),
            'rows': rows,
            'summary': services.summary(rows),
        })


# ---------- HR ----------

class OrganizationAttendanceView(APIView):
    """GET /api/attendance/?month=YYYY-MM&employee=<id>&department=<name>  (HR only)

    Rows for the employees of the HR user's organization, newest day first.
    late_count_this_month and late_warning are about the current month."""

    permission_classes = [IsHR]

    def get(self, request):
        params = request.query_params
        try:
            start, end = services.parse_month(params.get('month'))
        except services.AttendanceError as error:
            return bad_request({'month': error.args[0]})
        employees = services.org_employees(request.user.org_id)
        if params.get('employee'):
            try:
                employees = employees.filter(pk=int(params['employee']))
            except ValueError:
                return bad_request({'employee': 'Choose a valid employee.'})
        if params.get('department'):
            employees = employees.filter(user__department__iexact=params['department'].strip())
        employees = list(employees.order_by('user__first_name', 'user__last_name'))

        rows = services.employee_rows(employees, start, end)
        late = services.late_counts_this_month(employees)
        people, table = [], []
        for employee in employees:
            user = employee.user
            info = {
                'employee_id': employee.pk,
                'employee_name': user.display_name,
                'department': user.department or '',
                'late_count_this_month': late[employee.pk],
                'late_warning': late[employee.pk] >= services.LATE_WARNING_AT,
            }
            people.append(info)
            table.extend({**info, **row} for row in rows[employee.pk])
        table.sort(key=lambda row: row['employee_name'].casefold())
        table.sort(key=lambda row: row['date'], reverse=True)   # newest day first, names A-Z
        return Response({'month': start.strftime('%Y-%m'), 'employees': people, 'rows': table})


class CorrectAttendanceView(APIView):
    """PATCH /api/attendance/<employee_id>/<YYYY-MM-DD>/  (HR only)

    Sets check_in_time and/or check_out_time; creates the record if the
    employee forgot to check in. The flags are recalculated."""

    permission_classes = [IsHR]

    def patch(self, request, employee_id, day):
        employee = services.org_employees(request.user.org_id).filter(pk=employee_id).first()
        if employee is None:
            return not_found('This employee is not in your organization.')
        try:
            day = date.fromisoformat(day)
        except ValueError:
            return bad_request({'date': 'Enter the date as YYYY-MM-DD.'})
        serializer = CorrectionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            record = services.correct(employee, day, serializer.validated_data)
        except services.AttendanceError as error:
            return bad_request(error.args[0])
        on_leave = services.is_on_leave(employee, day)
        status_text = rules.day_status(day, services.today(), record, on_leave)
        return Response({
            'employee_id': employee.pk,
            'employee_name': employee.user.display_name,
            'department': employee.user.department or '',
            **services.row(day, status_text, record),
        })


class WorkdaySettingsView(APIView):
    """GET / PUT /api/attendance/settings/  (HR only)"""

    permission_classes = [IsHR]

    def get(self, request):
        return Response(WorkdaySettingsSerializer(request.user.org).data)

    def put(self, request):
        serializer = WorkdaySettingsSerializer(request.user.org, data=request.data)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(serializer.data)
