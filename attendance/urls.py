from django.urls import path

from .views import (
    CheckInView,
    CheckOutView,
    CorrectAttendanceView,
    MyAttendanceView,
    OrganizationAttendanceView,
    TodayView,
    WorkdaySettingsView,
)

urlpatterns = [
    path('', OrganizationAttendanceView.as_view(), name='attendance-list'),
    path('check-in/', CheckInView.as_view(), name='attendance-check-in'),
    path('check-out/', CheckOutView.as_view(), name='attendance-check-out'),
    path('today/', TodayView.as_view(), name='attendance-today'),
    path('me/', MyAttendanceView.as_view(), name='attendance-me'),
    path('settings/', WorkdaySettingsView.as_view(), name='attendance-settings'),
    path('<int:employee_id>/<str:day>/', CorrectAttendanceView.as_view(), name='attendance-correct'),
]
