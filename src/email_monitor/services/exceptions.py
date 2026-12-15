"""Domain service exceptions mapped cleanly by API or CLI callers."""


class ServiceError(Exception):
    """Base domain service exception."""


class NotFoundError(ServiceError):
    """Raised when a requested entity does not exist."""


class ConflictError(ServiceError):
    """Raised on uniqueness or appointment overlap conflicts."""


class DomainValidationError(ServiceError):
    """Raised when input violates business scheduling rules."""
