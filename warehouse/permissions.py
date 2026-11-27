from rest_framework.permissions import BasePermission

from .models import User


class _HasRole(BasePermission):
    allowed_roles: tuple[str, ...] = ()

    def has_permission(self, request, view) -> bool:
        user = request.user
        return bool(
            user
            and user.is_authenticated
            and getattr(user, "role", None) in self.allowed_roles
        )


class IsAdmin(_HasRole):
    allowed_roles = (User.Role.ADMIN,)


class IsTechnicianOrAdmin(_HasRole):
    allowed_roles = (User.Role.TECHNICIAN, User.Role.ADMIN)


class IsAuditorOrAdmin(_HasRole):
    allowed_roles = (User.Role.AUDITOR, User.Role.ADMIN)

