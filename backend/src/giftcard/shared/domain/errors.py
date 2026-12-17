"""Domain failures, independent of HTTP and persistence."""


class DomainError(Exception):
    """Base class for expected business-rule failures."""


class InvariantViolation(DomainError):
    """A proposed value or change violates a business invariant."""


class InvalidTransition(DomainError):
    """An operation is not allowed in the current lifecycle state."""
