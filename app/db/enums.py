"""Enums for ticket sales domain."""

import enum


class UserRole(str, enum.Enum):
    """User roles in the system."""
    GUEST = "guest"
    MANAGER = "manager"  # Обычный менеджер - видит только своих пассажиров
    SENIOR_MANAGER = "senior_manager"  # Старший менеджер - видит всех пассажиров
    GREETER = "greeter"
    ADMIN = "admin"
    OWNER = "owner"


class TransportType(str, enum.Enum):
    """Transport types for passengers."""
    PLANE = "plane"
    TRAIN = "train"
    SELF_CAR = "self_car"  # Самостоятельно на машине
    SELF = "self"  # Самостоятельно


class Coordinator(str, enum.Enum):
    """Coordinators in the system."""
    SVETLANA = "Светлана"
    ALINA = "Алина"
    EVGENIA = "Евгения"
    IGOR = "Игорь"


class Destination(str, enum.Enum):
    """Destination cities."""
    HEIHE = "Хэйхэ"
    UDALYANCHI = "Удалянчи"


class DestinationDetail(str, enum.Enum):
    """Destination details."""
    # Для Хэйхэ
    BKM = "БКМ"
    POLYCLINIC_1 = "1-ая Поликлиника"
    # Для Удалянчи
    SINHUA = "СинХуа"
    RABOCHIY = "Рабочий"

