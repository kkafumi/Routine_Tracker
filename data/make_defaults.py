"""Считает стандартные значения и записывает их в data/defaults.json.

Запуск: python data/make_defaults.py
Медианы берутся из опроса. Допущения помечены отдельно.
"""
import csv
import json
import os
from statistics import median

HERE = os.path.dirname(os.path.abspath(__file__))
SOURCE = os.path.join(HERE, "processed_data", "survey_clean.csv")
TARGET = os.path.join(HERE, "defaults.json")

# --- допущения: в опросе не измерялись ---
BUFFER_MIN = 30        # ожидание транспорта, по худшему случаю
DAY_START = 360        # подъём 06:00 (минуты от полуночи)
DAY_END = 1380         # отбой 23:00
MIN_SLOT_MIN = 45      # окно короче этого в план не берётся
PRIORITY = 2           # обычная очерёдность задачи
MEALS_COUNT = 3        # приёмов пищи в день
MEALS_START = 540      # еду можно ставить с 09:00
MEALS_END = 1260       # и до 21:00
MEAL_GAP_MIN = 180     # не меньше 3 часов между приёмами
CLEAN_START = 780      # уборку можно ставить с 13:00
CLEAN_END = 960        # и до 16:00
REST_START = 1200      # отдых можно ставить с 20:00
REST_END = 1380        # и до 23:00
WORK_CHUNK_MIN = 60    # кусок работы без паузы
BREAK_MIN = 10         # короткая пауза
LONG_BREAK_MIN = 30    # длинная пауза после каждых двух кусков
DAY_WORK_LIMIT = 480   # по умолчанию не больше 8 часов работы в день
MAX_TASKS_PER_DAY = 4  # по умолчанию не больше 4 разных дел в день

REST_COLUMNS = ["walk_min", "hobby_min", "passive_min", "scroll_min"]


def numbers(rows, column):
    """Значения столбца как числа. Пустые и испорченные пропускаем."""
    values = []
    for row in rows:
        try:
            values.append(float(row[column]))
        except (TypeError, ValueError, KeyError):
            continue
    return values


def rest_per_day(rows):
    """Отдых каждого респондента = сумма его занятий отдыхом за день."""
    totals = []
    for row in rows:
        total = 0.0
        for column in REST_COLUMNS:
            try:
                total += float(row[column])
            except (TypeError, ValueError, KeyError):
                continue
        totals.append(total)
    return totals


def med(values, name):
    if not values:
        raise SystemExit(f"В файле нет ни одного значения для «{name}».")
    return round(median(values))


if not os.path.exists(SOURCE):
    raise SystemExit(f"Не найден файл {SOURCE}")

# utf-8-sig убирает BOM, если файл выгружен из Google Forms
with open(SOURCE, encoding="utf-8-sig") as f:
    rows = list(csv.DictReader(f))

defaults = {
    # --- медианы опроса ---
    "task_min": med(numbers(rows, "task_min"), "задача"),
    "road_min": med(numbers(rows, "road_min"), "дорога") // 2,  # в опросе за день
    "food_min": med(numbers(rows, "food_min"), "еда"),
    "house_min": med(numbers(rows, "house_min"), "уборка"),
    "rest_min": med(rest_per_day(rows), "отдых"),
    # --- допущения ---
    "buffer_min": BUFFER_MIN,
    "day_start": DAY_START,
    "day_end": DAY_END,
    "min_slot_min": MIN_SLOT_MIN,
    "priority": PRIORITY,
    "meals_count": MEALS_COUNT,
    "meals_start": MEALS_START,
    "meals_end": MEALS_END,
    "meal_gap_min": MEAL_GAP_MIN,
    "clean_start": CLEAN_START,
    "clean_end": CLEAN_END,
    "rest_start": REST_START,
    "rest_end": REST_END,
    "work_chunk_min": WORK_CHUNK_MIN,
    "break_min": BREAK_MIN,
    "long_break_min": LONG_BREAK_MIN,
    "day_work_limit": DAY_WORK_LIMIT,
    "max_tasks_per_day": MAX_TASKS_PER_DAY,
}

with open(TARGET, "w", encoding="utf-8") as f:
    json.dump(defaults, f, ensure_ascii=False, indent=2)

print(f"Ответов в файле: {len(rows)}")
for key, value in defaults.items():
    print(f"  {key}: {value}")
print(f"Записано: {TARGET}")