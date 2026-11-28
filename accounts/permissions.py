from rest_framework.permissions import BasePermission


class HasRole(BasePermission):
    """Allow the request only when the logged-in user's role is in `roles`."""

    roles: tuple[str, ...] = ()
    message = "Your role does not allow this action."

    def has_permission(self, request, view):
        user = request.user
        return bool(user and user.is_authenticated and user.role in self.roles)


class IsAdmin(HasRole):
    roles = ("admin",)


class CanOperateStock(HasRole):
    roles = ("admin", "technician")


class CanAudit(HasRole):
    roles = ("admin", "auditor")
