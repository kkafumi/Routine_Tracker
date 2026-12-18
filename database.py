import json
import os
from datetime import datetime

import sqlalchemy as sqlal
from sqlalchemy import orm

default_values_file = os.path.join("data", "defaults.json")

if not os.path.exists(default_values_file):
    raise SystemExit("нет data/defaults.json.  выполни в терминале python data/make_defaults.py")

with open(default_values_file, encoding="utf-8") as f:
    default_values = json.load(f)

mandatory_columns = (
    "task_min", "road_min", "food_min", "house_min", "rest_min", "buffer_min",
    "day_start", "day_end", "min_slot_min", "priority", "meals_count",
    "meals_start", "meals_end", "meal_gap_min", "clean_start", "clean_end",
    "rest_start", "rest_end", "work_chunk_min", "break_min", "long_break_min",
    "day_work_limit", "max_tasks_per_day",
)
_missing = [column for column in mandatory_columns if column not in default_values]
if _missing:
    raise SystemExit("в data/defaults.json не хватает: " + ", ".join(_missing)
                     + ". выполни: python data/make_defaults.py")

engine = sqlal.create_engine(
    "sqlite:///routine.db",
    echo=False,
    connect_args={"check_same_thread": False},
)
SessionLocal = orm.sessionmaker(bind=engine, expire_on_commit=False) #после commit объект остаётся пригодным вне сессии
Base = orm.declarative_base()


def create_session():
    return SessionLocal()


class User(Base):
    __tablename__ = "users"

    id = sqlal.Column(sqlal.Integer, primary_key=True)
    username = sqlal.Column(sqlal.String(50), unique=True, nullable=False)
    password_hash = sqlal.Column(sqlal.String(200), nullable=False)
    road_min = sqlal.Column(sqlal.Integer, default=default_values["road_min"], nullable=False)
    buffer_min = sqlal.Column(sqlal.Integer, default=default_values["buffer_min"], nullable=False)
    work_holidays = sqlal.Column(sqlal.Boolean, default=False, nullable=False)
    day_start = sqlal.Column(sqlal.Integer, default=default_values["day_start"], nullable=False)
    day_end = sqlal.Column(sqlal.Integer, default=default_values["day_end"], nullable=False)
    min_slot_min = sqlal.Column(sqlal.Integer, default=default_values["min_slot_min"], nullable=False)
    food_min = sqlal.Column(sqlal.Integer, default=default_values["food_min"], nullable=False)
    house_min = sqlal.Column(sqlal.Integer, default=default_values["house_min"], nullable=False)
    rest_min = sqlal.Column(sqlal.Integer, default=default_values["rest_min"], nullable=False)
    meals_count = sqlal.Column(sqlal.Integer, default=default_values["meals_count"], nullable=False)
    meals_start = sqlal.Column(sqlal.Integer, default=default_values["meals_start"], nullable=False)
    meals_end = sqlal.Column(sqlal.Integer, default=default_values["meals_end"], nullable=False)
    meal_gap_min = sqlal.Column(sqlal.Integer, default=default_values["meal_gap_min"], nullable=False)
    clean_start = sqlal.Column(sqlal.Integer, default=default_values["clean_start"], nullable=False)
    clean_end = sqlal.Column(sqlal.Integer, default=default_values["clean_end"], nullable=False)
    rest_start = sqlal.Column(sqlal.Integer, default=default_values["rest_start"], nullable=False)
    rest_end = sqlal.Column(sqlal.Integer, default=default_values["rest_end"], nullable=False)


class DaySetting(Base):

    __tablename__ = "day_settings"
    __table_args__ = (sqlal.UniqueConstraint("user_id", "weekday"),)

    id = sqlal.Column(sqlal.Integer, primary_key=True)
    user_id = sqlal.Column(sqlal.Integer, sqlal.ForeignKey("users.id"), nullable=False)
    weekday = sqlal.Column(sqlal.Integer, nullable=False)  # 0 = понедельник
    day_start = sqlal.Column(sqlal.Integer, default=default_values["day_start"], nullable=False)
    day_end = sqlal.Column(sqlal.Integer, default=default_values["day_end"], nullable=False)
    min_slot_min = sqlal.Column(sqlal.Integer, default=default_values["min_slot_min"], nullable=False)
    food_min = sqlal.Column(sqlal.Integer, default=default_values["food_min"], nullable=False)
    meals_count = sqlal.Column(sqlal.Integer, default=default_values["meals_count"], nullable=False)
    meals_start = sqlal.Column(sqlal.Integer, default=default_values["meals_start"], nullable=False)
    meals_end = sqlal.Column(sqlal.Integer, default=default_values["meals_end"], nullable=False)
    meal_gap_min = sqlal.Column(sqlal.Integer, default=default_values["meal_gap_min"], nullable=False)
    house_min = sqlal.Column(sqlal.Integer, default=default_values["house_min"], nullable=False)
    clean_start = sqlal.Column(sqlal.Integer, default=default_values["clean_start"], nullable=False)
    clean_end = sqlal.Column(sqlal.Integer, default=default_values["clean_end"], nullable=False)
    rest_min = sqlal.Column(sqlal.Integer, default=default_values["rest_min"], nullable=False)
    rest_start = sqlal.Column(sqlal.Integer, default=default_values["rest_start"], nullable=False)
    rest_end = sqlal.Column(sqlal.Integer, default=default_values["rest_end"], nullable=False)
    work_chunk_min = sqlal.Column(sqlal.Integer, default=default_values["work_chunk_min"], nullable=False)
    break_min = sqlal.Column(sqlal.Integer, default=default_values["break_min"], nullable=False)
    long_break_min = sqlal.Column(sqlal.Integer, default=default_values["long_break_min"], nullable=False)
    # пределы нагрузки: 1440 и 10 = фактически выключены
    day_work_limit = sqlal.Column(sqlal.Integer, default=default_values["day_work_limit"], nullable=False)
    max_tasks_per_day = sqlal.Column(sqlal.Integer, default=default_values["max_tasks_per_day"], nullable=False)


class Session(Base): #Сессия входа — случайный токен в cookie пользователя

    __tablename__ = "sessions"

    token = sqlal.Column(sqlal.String(64), primary_key=True)
    user_id = sqlal.Column(sqlal.Integer, sqlal.ForeignKey("users.id"), nullable=False)
    created_at = sqlal.Column(sqlal.DateTime, default=datetime.now)


class Task(Base):

    __tablename__ = "tasks"

    id = sqlal.Column(sqlal.Integer, primary_key=True)
    user_id = sqlal.Column(sqlal.Integer, sqlal.ForeignKey("users.id"), nullable=False)
    title = sqlal.Column(sqlal.String(200), nullable=False)
    subject = sqlal.Column(sqlal.String(100), nullable=False)
    deadline = sqlal.Column(sqlal.Date, nullable=False)
    deadline_min = sqlal.Column(sqlal.Integer, default=1439, nullable=False) #время дедлайна, 1439 = конец суток
    not_before = sqlal.Column(sqlal.Date)
    priority = sqlal.Column(sqlal.Integer, default=default_values["priority"], nullable=False)
    estimate_min = sqlal.Column(sqlal.Integer, nullable=False)
    spent_min = sqlal.Column(sqlal.Integer, default=0, nullable=False)
    started_at = sqlal.Column(sqlal.DateTime)
    finished_at = sqlal.Column(sqlal.DateTime)
    status = sqlal.Column(sqlal.String(20), default="todo", nullable=False)
    created_at = sqlal.Column(sqlal.DateTime, default=datetime.now)


class Block(Base):

    __tablename__ = "blocks"

    id = sqlal.Column(sqlal.Integer, primary_key=True)
    user_id = sqlal.Column(sqlal.Integer, sqlal.ForeignKey("users.id"), nullable=False)
    weekday = sqlal.Column(sqlal.Integer, nullable=False)
    start_min = sqlal.Column(sqlal.Integer, nullable=False)
    end_min = sqlal.Column(sqlal.Integer, nullable=False)
    title = sqlal.Column(sqlal.String(100), nullable=False)
    is_out = sqlal.Column(sqlal.Boolean, default=False, nullable=False) #нужна поездка
    is_generated = sqlal.Column(sqlal.Boolean, default=False, nullable=False)  #создан автоматически/вручную


# Колонки, появившиеся после 1 версии таблиц
new_columns = {
    "tasks": {
        "priority": f"INTEGER NOT NULL DEFAULT {default_values['priority']}",
        "finished_at": "DATETIME",
        "deadline_min": "INTEGER NOT NULL DEFAULT 1439",
    },
    "users": {
        "meals_count": f"INTEGER NOT NULL DEFAULT {default_values['meals_count']}",
        "meals_start": f"INTEGER NOT NULL DEFAULT {default_values['meals_start']}",
        "meals_end": f"INTEGER NOT NULL DEFAULT {default_values['meals_end']}",
        "meal_gap_min": f"INTEGER NOT NULL DEFAULT {default_values['meal_gap_min']}",
        "clean_start": f"INTEGER NOT NULL DEFAULT {default_values['clean_start']}",
        "clean_end": f"INTEGER NOT NULL DEFAULT {default_values['clean_end']}",
        "rest_start": f"INTEGER NOT NULL DEFAULT {default_values['rest_start']}",
        "rest_end": f"INTEGER NOT NULL DEFAULT {default_values['rest_end']}",
    },
    "blocks": {
        "is_generated": "BOOLEAN NOT NULL DEFAULT 0",
    },
    "day_settings": {
        "day_work_limit": f"INTEGER NOT NULL DEFAULT {default_values['day_work_limit']}",
        "max_tasks_per_day": f"INTEGER NOT NULL DEFAULT {default_values['max_tasks_per_day']}",
    },
}


def add_missing_columns():
    with engine.connect() as conn:
        for table, columns in new_columns.items():
            info = conn.exec_driver_sql(f"PRAGMA table_info({table})")
            existing = {row[1] for row in info}
            for name, definition in columns.items():
                if name not in existing:
                    conn.exec_driver_sql(f"ALTER TABLE {table} ADD COLUMN {name} {definition}")
        conn.commit()


Base.metadata.create_all(engine)
add_missing_columns()