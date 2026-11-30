from .base import NotFoundError


class EventNotFoundError(NotFoundError):
    default_code = "EVENT_NOT_FOUND"
    default_message = "Event not found."


class EventNotInRunError(EventNotFoundError):
    default_code = "EVENT_NOT_IN_RUN"
    default_message = "Event not found in the run."
