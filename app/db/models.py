"""SQLAlchemy models for ticket sales system."""

from datetime import date, datetime, time
from typing import Optional

from sqlalchemy import (
    BigInteger,
    Boolean,
    Column,
    Date,
    DateTime,
    Enum,
    ForeignKey,
    Integer,
    JSON,
    String,
    Text,
    Time,
    func,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

from app.db.enums import Coordinator, Destination, DestinationDetail, TransportType, UserRole


class BaseModel(DeclarativeBase):
    """Base model with timestamps."""

    created_at: Mapped[datetime] = mapped_column(
        default=func.now(),
        server_default=func.now(),
        nullable=False,
    )
    updated_at: Mapped[datetime] = mapped_column(
        default=func.now(),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )


# Keep Base alias for compatibility (metadata access)
Base = BaseModel


class User(BaseModel):
    """Telegram user with role."""

    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    telegram_id: Mapped[int] = mapped_column(BigInteger, unique=True, index=True, nullable=False)
    username: Mapped[Optional[str]] = mapped_column(String(64), unique=True, nullable=True)
    role: Mapped[UserRole] = mapped_column(
        Enum(UserRole, native_enum=False, length=16),
        nullable=False,
        default=UserRole.MANAGER,
    )

    # Relationships
    passengers_managed: Mapped[list["Passenger"]] = relationship(
        "Passenger",
        foreign_keys="Passenger.manager_id",
        back_populates="manager",
    )
    passengers_greeted: Mapped[list["Passenger"]] = relationship(
        "Passenger",
        foreign_keys="Passenger.greeter_id",
        back_populates="greeter",
    )

    def __repr__(self) -> str:
        return f"<User id={self.id} telegram_id={self.telegram_id} username={self.username} role={self.role}>"


class Passenger(BaseModel):
    """Passenger record created by managers."""

    __tablename__ = "passengers"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)

    # ФИО
    last_name: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    first_name: Mapped[str] = mapped_column(String(64), nullable=False)
    patronymic: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)

    # Контактный телефон
    phone_number: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)

    # Комментарий
    comment: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    # Фото паспорта(ов) - может быть несколько, храним как JSON массив URL
    passport_photos: Mapped[Optional[list[str]]] = mapped_column(JSON, nullable=True, default=list)

    # Количество человек
    people_count: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default="1")

    # Тип транспорта
    transport_type: Mapped[TransportType] = mapped_column(
        Enum(TransportType, native_enum=False, length=16),
        nullable=False,
    )

    # Даты и время
    departure_date: Mapped[date] = mapped_column(Date, nullable=False)
    arrival_date: Mapped[date] = mapped_column(Date, nullable=False)
    arrival_time: Mapped[time] = mapped_column(Time, nullable=False)  # По местному времени в Благовещенске

    # Данные транспорта
    flight_number: Mapped[Optional[str]] = mapped_column(String(16), nullable=True)  # Для самолёта
    train_number: Mapped[Optional[str]] = mapped_column(String(16), nullable=True)  # Для поезда
    carriage_number: Mapped[Optional[str]] = mapped_column(String(8), nullable=True)  # Для поезда

    # Билет(ы) - может быть несколько, храним как JSON массив URL
    ticket_files: Mapped[Optional[list[str]]] = mapped_column(JSON, nullable=True, default=list)  # Ссылки на файлы билетов (необязательно)

    # Связи с пользователями
    manager_id: Mapped[int] = mapped_column(Integer, ForeignKey("users.id"), nullable=False)
    greeter_id: Mapped[Optional[int]] = mapped_column(Integer, ForeignKey("users.id"), nullable=True)

    # Статус встречи
    is_met: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False, server_default="false")
    met_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    
    # Статус напоминаний
    reminder_3_days_sent: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False, server_default="false")
    reminder_1_day_sent: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False, server_default="false")
    reminder_1_hour_sent: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False, server_default="false")

    # Координатор
    coordinator: Mapped[Optional[Coordinator]] = mapped_column(
        Enum(Coordinator, native_enum=False, length=32),
        nullable=True,
    )

    # Куда едет турист
    destination: Mapped[Optional[Destination]] = mapped_column(
        Enum(Destination, native_enum=False, length=32),
        nullable=True,
    )

    # Детали места назначения (БКМ, 1-ая Поликлиника, СинХуа, Рабочий)
    destination_detail: Mapped[Optional[DestinationDetail]] = mapped_column(
        Enum(DestinationDetail, native_enum=False, length=32),
        nullable=True,
    )

    # Relationships
    manager: Mapped["User"] = relationship(
        "User",
        foreign_keys=[manager_id],
        back_populates="passengers_managed",
    )
    greeter: Mapped[Optional["User"]] = relationship(
        "User",
        foreign_keys=[greeter_id],
        back_populates="passengers_greeted",
    )

    def __repr__(self) -> str:
        return f"<Passenger id={self.id} {self.last_name} {self.first_name} transport={self.transport_type}>"
