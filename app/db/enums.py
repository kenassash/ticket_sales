"""Enums for ticket sales domain."""

import enum


class UserRole(str, enum.Enum):
    """User roles in the system."""
    GUEST = "guest"
    MANAGER = "manager"
    GREETER = "greeter"
    ADMIN = "admin"
    OWNER = "owner"


class TransportType(str, enum.Enum):
    """Transport types for passengers."""
    PLANE = "plane"
    TRAIN = "train"

