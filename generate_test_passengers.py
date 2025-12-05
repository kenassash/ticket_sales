"""Script to generate test passengers for testing purposes."""

import asyncio
import random
from datetime import date, datetime, time, timedelta
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.enums import TransportType, UserRole
from app.db.models import Passenger, User
from app.db.session import create_session_pool
from app.db.config.env.postgres import PostgresConfig

# Список русских фамилий, имен и отчеств для генерации
SURNAMES = [
    "Иванов", "Петров", "Сидоров", "Смирнов", "Кузнецов", "Попов", "Васильев",
    "Петров", "Соколов", "Михайлов", "Новikov", "Федоров", "Морозов", "Волков",
    "Алексеев", "Лебедев", "Семенов", "Егоров", "Павлов", "Козлов", "Степанов",
    "Николаев", "Орлов", "Андреев", "Макаров", "Никитин", "Захаров", "Зайцев",
    "Соловьев", "Борисов", "Яковлев", "Григорьев", "Романов", "Воробьев",
]

FIRST_NAMES = [
    "Александр", "Дмитрий", "Максим", "Сергей", "Андрей", "Алексей", "Артем",
    "Илья", "Кирилл", "Михаил", "Никита", "Матвей", "Роман", "Егор", "Арсений",
    "Иван", "Денис", "Евгений", "Данил", "Тимур", "Владислав", "Игорь",
    "Владимир", "Павел", "Руслан", "Марк", "Лев", "Николай", "Константин",
]

PATRONYMICS = [
    "Александрович", "Дмитриевич", "Максимович", "Сергеевич", "Андреевич",
    "Алексеевич", "Артемович", "Ильич", "Кириллович", "Михайлович", "Никитич",
    "Матвеевич", "Романович", "Егорович", "Арсеньевич", "Иванович", "Денисович",
    "Евгеньевич", "Данилович", "Тимурович", "Владиславович", "Игоревич",
    "Владимирович", "Павлович", "Русланович", "Маркович", "Львович", "Николаевич",
]

FEMALE_SURNAMES = [
    "Иванова", "Петрова", "Сидорова", "Смирнова", "Кузнецова", "Попова", "Васильева",
    "Соколова", "Михайлова", "Новикова", "Федорова", "Морозова", "Волкова",
    "Алексеева", "Лебедева", "Семенова", "Егорова", "Павлова", "Козлова", "Степанова",
]

FEMALE_FIRST_NAMES = [
    "Анна", "Мария", "Елена", "Ольга", "Татьяна", "Наталья", "Ирина", "Светлана",
    "Екатерина", "Юлия", "Анастасия", "Дарья", "Александра", "Марина", "Виктория",
    "Полина", "София", "Валентина", "Вера", "Людмила", "Галина", "Лариса",
]

FEMALE_PATRONYMICS = [
    "Александровна", "Дмитриевна", "Максимовна", "Сергеевна", "Андреевна",
    "Алексеевна", "Артемовна", "Ильинична", "Кирилловна", "Михайловна", "Никитична",
    "Матвеевна", "Романовна", "Егоровна", "Арсеньевна", "Ивановна", "Денисовна",
    "Евгеньевна", "Даниловна", "Тимуровна", "Владиславовна", "Игоревна",
]


async def generate_test_passengers():
    """Generate test passengers."""
    # Получаем конфигурацию БД
    postgres_config = PostgresConfig()
    db_url = postgres_config.build_url()
    
    # Создаем сессию
    session_pool = create_session_pool(url=db_url, echo=False)
    
    async with session_pool() as session:
        # Получаем всех менеджеров
        result = await session.execute(
            select(User).where(User.role == UserRole.MANAGER)
        )
        managers = result.scalars().all()
        
        if not managers:
            print("❌ Нет менеджеров в базе. Создайте хотя бы одного менеджера.")
            return
        
        print(f"✅ Найдено менеджеров: {len(managers)}")
        
        # Создаем папку для билетов, если её нет
        uploads_dir = Path("static/uploads")
        uploads_dir.mkdir(parents=True, exist_ok=True)
        
        # Генерируем тестовый файл билета (пустой файл для теста)
        test_ticket_path = uploads_dir / "test_ticket.jpg"
        if not test_ticket_path.exists():
            test_ticket_path.write_bytes(b"test ticket file")
        
        # Генерируем пассажиров
        today = date.today()
        current_month = today.replace(day=1)
        next_month = (current_month + timedelta(days=32)).replace(day=1)
        
        # Генерируем пассажиров на каждый день месяца
        passengers_to_create = []
        passenger_id = 1
        
        # Количество пассажиров на день (случайное от 1 до 10)
        for day_offset in range(0, 31):  # Весь месяц
            target_date = current_month + timedelta(days=day_offset)
            if target_date >= next_month:
                break
            
            num_passengers = random.randint(1, 10)
            
            for _ in range(num_passengers):
                # Случайно выбираем пол
                is_female = random.choice([True, False])
                
                if is_female:
                    surname = random.choice(FEMALE_SURNAMES)
                    first_name = random.choice(FEMALE_FIRST_NAMES)
                    patronymic = random.choice(FEMALE_PATRONYMICS) if random.random() > 0.2 else None
                else:
                    surname = random.choice(SURNAMES)
                    first_name = random.choice(FIRST_NAMES)
                    patronymic = random.choice(PATRONYMICS) if random.random() > 0.2 else None
                
                # Случайный тип транспорта
                transport_type = random.choice([TransportType.PLANE, TransportType.TRAIN])
                
                # Генерируем данные транспорта
                if transport_type == TransportType.PLANE:
                    flight_number = f"SU{random.randint(100, 9999)}"
                    train_number = None
                    carriage_number = None
                else:
                    flight_number = None
                    train_number = f"{random.randint(1, 999)}"
                    carriage_number = f"{random.randint(1, 20)}"
                
                # Случайные даты (от 1 до 30 дней назад до даты прибытия)
                days_before = random.randint(1, 30)
                departure_date = target_date - timedelta(days=days_before)
                
                # Случайное время прибытия
                arrival_time = time(
                    hour=random.randint(6, 23),
                    minute=random.choice([0, 15, 30, 45])
                )
                
                # Случайный менеджер
                manager = random.choice(managers)
                
                # Случайный статус (30% встреченных)
                is_met = random.random() < 0.3
                met_at = datetime.now() - timedelta(days=random.randint(0, 5)) if is_met else None
                
                # Создаем пассажира
                passenger = Passenger(
                    last_name=surname,
                    first_name=first_name,
                    patronymic=patronymic,
                    transport_type=transport_type,
                    departure_date=departure_date,
                    arrival_date=target_date,
                    arrival_time=arrival_time,
                    flight_number=flight_number,
                    train_number=train_number,
                    carriage_number=carriage_number,
                    ticket_url=f"/static/uploads/test_ticket.jpg",
                    manager_id=manager.id,
                    greeter_id=None,
                    is_met=is_met,
                    met_at=met_at,
                )
                
                passengers_to_create.append(passenger)
                passenger_id += 1
        
        # Добавляем всех пассажиров в сессию
        print(f"📝 Создаю {len(passengers_to_create)} пассажиров...")
        session.add_all(passengers_to_create)
        await session.commit()
        
        print(f"✅ Успешно создано {len(passengers_to_create)} тестовых пассажиров!")
        print(f"📅 Период: {current_month.strftime('%d.%m.%Y')} - {next_month - timedelta(days=1)}")


if __name__ == "__main__":
    asyncio.run(generate_test_passengers())

