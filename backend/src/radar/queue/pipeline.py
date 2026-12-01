"""The real clinical pipeline is injected later, not fabricated here."""

from importlib import import_module

from radar.core.config import settings
from radar.core.exceptions.tasks import PermanentError


def load_factory():
    spec = settings.pipeline_factory
    if not spec:
        return None
    module, separator, name = spec.partition(":")
    if not separator or not module or not name:
        raise ValueError("PIPELINE_FACTORY must be module:callable")
    factory = getattr(import_module(module), name)
    if not callable(factory):
        raise TypeError("PIPELINE_FACTORY must be callable")
    return factory


def make_executor(attempt):
    factory = load_factory()
    if factory is None:
        raise PermanentError("Pipeline is not configured")
    # The factory receives a fenced AttemptContext, never an HTTP request/session.
    return factory(attempt)
