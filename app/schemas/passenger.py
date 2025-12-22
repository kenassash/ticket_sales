"""Pydantic schemas for passengers."""

from datetime import date, time
from typing import Optional

from pydantic import BaseModel, Field

from app.db.enums import TransportType


class PassengerCreate(BaseModel):
    """Schema for creating passengers from the Mini App."""

    last_name: Optional[str] = Field(default=None, max_length=64)
    first_name: str = Field(..., min_length=1, max_length=64)
    patronymic: Optional[str] = Field(default=None, max_length=64)

    transport_type: TransportType

    departure_date: date
    arrival_date: date
    arrival_time: time

    flight_number: Optional[str] = Field(default=None, max_length=16)
    train_number: Optional[str] = Field(default=None, max_length=16)
    carriage_number: Optional[str] = Field(default=None, max_length=8)

    manager_telegram_id: int
    greeter_telegram_id: Optional[int] = None
    comment: Optional[str] = Field(default=None, max_length=500)


class PassengerUpdate(BaseModel):
    """Schema for updating passenger data."""

    last_name: Optional[str] = Field(default=None, min_length=1, max_length=64)
    first_name: Optional[str] = Field(default=None, min_length=1, max_length=64)
    patronymic: Optional[str] = Field(default=None, max_length=64)

    transport_type: Optional[TransportType] = None

    departure_date: Optional[date] = None
    arrival_date: Optional[date] = None
    arrival_time: Optional[time] = None

    flight_number: Optional[str] = Field(default=None, max_length=16)
    train_number: Optional[str] = Field(default=None, max_length=16)
    carriage_number: Optional[str] = Field(default=None, max_length=8)

    comment: Optional[str] = Field(default=None, max_length=500)

