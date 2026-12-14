from rest_framework.permissions import BasePermission

from goals.permissions import IsHR  # noqa: F401  (HR endpoints use the shared check)
from workspace.permissions import is_employee


class IsEmployee(BasePermission):
    """Only users with the Employee role record attendance."""

    message = 'Only employees can record and view their own attendance.'

    def has_permission(self, request, view):
        user = request.user
        return bool(user and user.is_authenticated and is_employee(user))
