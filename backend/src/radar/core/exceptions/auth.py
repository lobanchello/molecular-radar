from .base import ApplicationError, ConflictError


class AuthenticationError(ApplicationError):
    default_code = "UNAUTHORIZED"
    default_message = "Authentication failed."


class ForbiddenError(ApplicationError):
    default_code = "FORBIDDEN"
    default_message = "Access denied."


class UsernameConflictError(ConflictError):
    default_code = "USERNAME_CONFLICT"
    default_message = "Username is already registered."
