"""Exception and warning tree for mspcrosswalk."""

from __future__ import annotations


class CrosswalkError(Exception):
    """Base class for every mspcrosswalk error."""


class NotFoundError(CrosswalkError):
    """An entity or platform reference is not in the store."""


class MappingConflictError(CrosswalkError):
    """A platform reference is already linked to a different entity."""


class ValidationError(CrosswalkError):
    """Input data failed validation (bad kind, empty IDs, malformed payload)."""


class IdentityConflictWarning(UserWarning):
    """Linked platforms disagree on an identity field (serial, MAC, primary domain).

    That usually means two different things were linked by mistake: a linking problem,
    not a precedence problem. The lookup still returns the anchor's value.
    """
