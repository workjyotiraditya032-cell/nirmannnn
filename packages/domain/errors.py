"""Domain errors for AFTERSHOCK."""


class AftershockDomainError(Exception):
    """Base error for domain validation and model invariants."""


class InvalidModelError(AftershockDomainError):
    """Raised when an asset, dependency, scenario, or district fixture is invalid."""


class InvalidScenarioError(AftershockDomainError):
    """Raised when a scenario violates bounds or schema constraints."""


class InvalidInterventionError(AftershockDomainError):
    """Raised when an intervention references unknown assets or invalid parameters."""
