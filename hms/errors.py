from __future__ import annotations


class HMSError(Exception):
    """User-facing domain error."""


class PermissionDenied(HMSError):
    pass


class NotFound(HMSError):
    pass


class ValidationError(HMSError):
    pass
