from datetime import date, datetime, timedelta
from urllib.parse import quote

from fastapi import APIRouter, Form, Request
from fastapi.responses import RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy import select

import analytics
import database as db
import holidays
import planner
import security

router = APIRouter()
templates = Jinja2Templates(directory="templates")

PRIORITIES = {1: "важно и срочно", 2: "важно и не срочно",
              3: "не важно и срочно", 4: "не важно и не срочно"}
DAY_FIELDS = ("day_start", "day_end", "min_slot_min", "food_min", "meals_count",
              "meals_start", "meals_end", "meal_gap_min", "house_min",
              "clean_start", "clean_end", "rest_min", "rest_start", "rest_end",
              "work_chunk_min", "break_min", "long_break_min",
              "day_work_limit", "max_tasks_per_day")
TIME_FIELDS = {"day_start", "day_end", "meals_start", "meals_end",
               "clean_start", "clean_end", "rest_start", "rest_end"}
DAY_LIMITS = {
    "min_slot_min": (15, 240), "food_min": (0, 480), "meals_count": (1, 6),
    "meal_gap_min": (0, 480), "house_min": (0, 480), "rest_min": (0, 600),
    "work_chunk_min": (25, 180), "break_min": (0, 60), "long_break_min": (0, 180),
    "day_work_limit": (60, 1440), "max_tasks_per_day": (1, 10),
}
END_OF_DAY = 1439  # «время дедлайна» не указано — значит, до конца суток


def render(request, name, user=None, active="", **extra):
    context = {"user": user, "active": active, "flashes": [],
               "error": None, "username": ""}
    context.update(extra)
    return templates.TemplateResponse(request, name, context)


def flashes_from(request):
    message = request.query_params.get("msg")
    kind = request.query_params.get("kind", "success")
    return [{"kind": kind, "text": message}] if message else []


def back(url="/", message="", kind="success"):
    if message:
        sep = "&" if "?" in url else "?"
        return RedirectResponse(f"{url}{sep}msg={quote(message)}&kind={kind}", status_code=303)
    return RedirectResponse(url, status_code=303)


def to_int(text, default, low, high):
    try:
        value = int(text)
    except (TypeError, ValueError):
        return default
    return max(low, min(high, value))


def parse_date(text, today):
    try:
        value = date.fromisoformat(text)
    except ValueError:
        return None
    if not (today.year - 1 <= value.year <= today.year + 5):
        return None
    return value


def parse_day_time(text):
    if not text.strip():
        return END_OF_DAY
    try:
        return planner.hm_to_min(text)
    except ValueError:
        return None


def deadline_text(task):
    text = task.deadline.strftime("%d.%m.%Y")
    if task.deadline_min < END_OF_DAY:
        text += " " + planner.min_to_hm(task.deadline_min)
    return text


def find_task(session, task_id, user_id):
    return session.scalar(select(db.Task).where(db.Task.id == task_id,
                                                db.Task.user_id == user_id))


def user_tasks(session, user_id):
    return list(session.scalars(select(db.Task).where(db.Task.user_id == user_id)))


def ensure_day_settings(session, user):
    rows = list(session.scalars(select(db.DaySetting)
                                .where(db.DaySetting.user_id == user.id)))
    by_day = {row.weekday: row for row in rows}
    created = False
    for weekday in range(7):
        if weekday not in by_day:
            row = db.DaySetting(user_id=user.id, weekday=weekday)
            for field in DAY_FIELDS:
                setattr(row, field, getattr(user, field, db.default_values[field]))
            session.add(row)
            by_day[weekday] = row
            created = True
    if created:
        session.commit()
    return by_day


def day_view(row):
    view = {"weekday": row.weekday}
    for field in DAY_FIELDS:
        value = getattr(row, field)
        key = field + "_hm" if field in TIME_FIELDS else field
        view[key] = planner.min_to_hm(value) if field in TIME_FIELDS else value
    return view


def wrap_end(begin, finish):
    if finish <= begin:
        finish += 1440
    return finish


def place_free(busy, win_start, win_end, duration): #первый свободный промежуток внутри окна, куда влезает кусок
    if duration <= 0 or win_end <= win_start:
        return None
    for a, b in planner.free_windows(busy, win_start, win_end, 0):
        if b - a >= duration:
            return a, a + duration
    return None


def rebuild_household(session, user, by_day, weekdays):
    trip = user.road_min + user.buffer_min
    placed = 0
    missed = []
    for wd in weekdays:
        ds = by_day[wd]
        day_start, day_end = ds.day_start, ds.day_end
        if day_end <= day_start:
            day_end += 1440

        old = list(session.scalars(select(db.Block).where(
            db.Block.user_id == user.id, db.Block.weekday == wd,
            db.Block.is_generated.is_(True))))
        for b in old:
            session.delete(b)
        session.flush()

        manual = list(session.scalars(select(db.Block).where(
            db.Block.user_id == user.id, db.Block.weekday == wd)))
        busy = planner.day_busy(manual, wd, trip)

        count = ds.meals_count
        duration = max(15, ds.food_min // count)
        meals_end = min(wrap_end(ds.meals_start, ds.meals_end), day_end)
        search_from = ds.meals_start
        for i in range(count):
            spot = place_free(busy, search_from, meals_end, duration)
            if spot is None:
                missed.append(f"{planner.weekdays[wd]}: {planner.meal_title(i).lower()}")
                continue
            title = planner.meal_title(i)
            busy = planner.merge_busy(busy + [(spot[0], spot[1], title)])
            session.add(db.Block(user_id=user.id, weekday=wd, start_min=spot[0],
                                 end_min=spot[1], title=title, is_generated=True))
            placed += 1
            search_from = spot[1] + ds.meal_gap_min

        big = [("Отдых", ds.rest_start, wrap_end(ds.rest_start, ds.rest_end), ds.rest_min),
               ("Уборка", ds.clean_start, wrap_end(ds.clean_start, ds.clean_end), ds.house_min)]
        big = [(t, b, min(f, day_end), m) for t, b, f, m in big]
        big.sort(key=lambda item: -item[3])
        for title, begin, finish, minutes in big:
            spot = place_free(busy, begin, finish, minutes)
            if spot is None:
                if minutes > 0:
                    missed.append(f"{planner.weekdays[wd]}: {title.lower()}")
                continue
            busy = planner.merge_busy(busy + [(spot[0], spot[1], title)])
            session.add(db.Block(user_id=user.id, weekday=wd, start_min=spot[0],
                                 end_min=spot[1], title=title, is_generated=True))
            placed += 1
    return placed, missed


@router.get("/login")
def login_page(request: Request):
    if security.get_current_user(request):
        return RedirectResponse("/", status_code=303)
    return render(request, "login.html", flashes=flashes_from(request))


@router.post("/login")
def login(request: Request, username: str = Form(...), password: str = Form(...)):
    name = username.strip()
    with db.create_session() as s:
        user = s.scalar(select(db.User).where(db.User.username == name))
    if user is None or not security.check_password(password, user.password_hash):
        return render(request, "login.html", error="Неверный ник или пароль.", username=name)
    response = RedirectResponse("/", status_code=303)
    response.set_cookie(security.cookie, security.create_token(user.id),
                        max_age=security.cookie_age, httponly=True, samesite="lax")
    return response


@router.get("/register")
def register_page(request: Request):
    if security.get_current_user(request):
        return RedirectResponse("/", status_code=303)
    return render(request, "register.html", flashes=flashes_from(request))


@router.post("/register")
def register(request: Request, username: str = Form(...), password: str = Form(...)):
    name = username.strip()
    if len(name) < 3 or len(name) > 50:
        return render(request, "register.html", error="Ник от 3 до 50 символов.", username=name)
    if len(password) < 6:
        return render(request, "register.html", error="Пароль не короче 6 символов.", username=name)
    with db.create_session() as s:
        if s.scalar(select(db.User).where(db.User.username == name)) is not None:
            return render(request, "register.html", error="Такой ник уже занят.", username=name)
        user = db.User(username=name, password_hash=security.hash_password(password))
        s.add(user)
        s.commit()
        user_id = user.id
        by_day = ensure_day_settings(s, user)
        rebuild_household(s, user, by_day, range(7))
        s.commit()
    response = back("/settings", "Аккаунт создан. Настройте свои дни.")
    response.set_cookie(security.cookie, security.create_token(user_id),
                        max_age=security.cookie_age, httponly=True, samesite="lax")
    return response


@router.post("/logout")
def logout(request: Request):
    token = request.cookies.get(security.cookie)
    if token:
        security.delete_token(token)
    response = RedirectResponse("/login", status_code=303)
    response.delete_cookie(security.cookie)
    return response


@router.get("/")
def index(request: Request, q: str = "", subject: str = "", sort: str = "deadline"):
    user = security.get_current_user(request)
    if user is None:
        return RedirectResponse("/login", status_code=303)
    today = date.today()
    with db.create_session() as s:
        tasks = user_tasks(s, user.id)

    subjects = sorted({t.subject for t in tasks})
    shown = [t for t in tasks
             if q.lower() in t.title.lower() and (not subject or t.subject == subject)]
    if sort == "subject":
        shown.sort(key=lambda t: (t.subject, t.deadline))
    elif sort == "estimate":
        shown.sort(key=lambda t: -t.estimate_min)
    elif sort == "priority":
        shown.sort(key=lambda t: (t.priority, t.deadline))
    else:
        shown.sort(key=lambda t: (t.deadline, t.id))

    view = []
    for t in shown:
        view.append({
            "id": t.id, "title": t.title, "subject": t.subject,
            "deadline": t.deadline, "deadline_text": deadline_text(t),
            "not_before": t.not_before,
            "estimate_min": t.estimate_min, "spent_min": t.spent_min, "status": t.status,
            "priority": t.priority,
            "priority_name": PRIORITIES.get(t.priority, "важно и не срочно"),
            "percent": min(100, round(t.spent_min / t.estimate_min * 100)) if t.estimate_min else 0,
            "overdue": t.status != "done" and t.deadline < today,
            "due_today": t.status != "done" and t.deadline == today,
        })

    return render(request, "index.html", user=user, active="tasks", tasks=view,
                  subjects=subjects, q=q, subject_filter=subject, sort=sort,
                  stats=analytics.summary(tasks, today), today=today,
                  flashes=flashes_from(request))


@router.post("/tasks/add")
def add_task(request: Request, title: str = Form(...), subject: str = Form(...),
             deadline: str = Form(...), deadline_time: str = Form(""),
             estimate_min: str = Form(""), not_before: str = Form(""),
             priority: str = Form("2")):
    user = security.get_current_user(request)
    if user is None:
        return RedirectResponse("/login", status_code=303)

    title, subject = title.strip(), subject.strip()
    if not title or not subject:
        return back("/", "Название и предмет обязательны.", "danger")

    today = date.today()
    due = parse_date(deadline, today)
    if due is None:
        return back("/", f"Проверьте срок: год от {today.year - 1} до {today.year + 5}.", "danger")
    due_time = parse_day_time(deadline_time)
    if due_time is None:
        return back("/", "Неверное время дедлайна.", "danger")

    start_from = None
    if not_before:
        start_from = parse_date(not_before, today)
        if start_from is None:
            return back("/", "Проверьте дату «не раньше чем».", "danger")

    with db.create_session() as s:
        if estimate_min.strip():
            estimate = to_int(estimate_min, 0, 1, 1440)
            if estimate == 0:
                return back("/", "Оценка должна быть от 1 до 1440 минут.", "danger")
        else:
            estimate = (analytics.average_for_subject(user_tasks(s, user.id), subject)
                        or db.DEFAULTS["task_min"])
        s.add(db.Task(user_id=user.id, title=title, subject=subject, deadline=due,
                      deadline_min=due_time, not_before=start_from,
                      estimate_min=estimate, priority=to_int(priority, 2, 1, 4)))
        s.commit()
    return back("/", f"Задача добавлена. Оценка {estimate} мин.")


@router.get("/tasks/{task_id}/edit")
def edit_page(request: Request, task_id: int):
    user = security.get_current_user(request)
    if user is None:
        return RedirectResponse("/login", status_code=303)
    with db.create_session() as s:
        task = find_task(s, task_id, user.id)
        if task is None:
            return back("/", "Задача не найдена.", "danger")
        subjects = sorted({t.subject for t in user_tasks(s, user.id)})
    deadline_time = "" if task.deadline_min >= END_OF_DAY else planner.min_to_hm(task.deadline_min)
    return render(request, "edit.html", user=user, active="tasks",
                  task=task, subjects=subjects, deadline_time=deadline_time,
                  flashes=flashes_from(request))


@router.post("/tasks/{task_id}/edit")
def edit_task(request: Request, task_id: int, title: str = Form(...),
              subject: str = Form(...), deadline: str = Form(...),
              deadline_time: str = Form(""), estimate_min: str = Form(...),
              not_before: str = Form(""), priority: str = Form("2")):
    user = security.get_current_user(request)
    if user is None:
        return RedirectResponse("/login", status_code=303)

    today = date.today()
    due = parse_date(deadline, today)
    if due is None:
        return back(f"/tasks/{task_id}/edit",
                    f"Проверьте срок: год от {today.year - 1} до {today.year + 5}.", "danger")
    due_time = parse_day_time(deadline_time)
    if due_time is None:
        return back(f"/tasks/{task_id}/edit", "Неверное время дедлайна.", "danger")
    start_from = None
    if not_before:
        start_from = parse_date(not_before, today)
        if start_from is None:
            return back(f"/tasks/{task_id}/edit", "Проверьте дату «не раньше чем».", "danger")

    estimate = to_int(estimate_min, 0, 1, 1440)
    if not title.strip() or not subject.strip() or estimate == 0:
        return back(f"/tasks/{task_id}/edit", "Проверьте название, предмет и оценку.", "danger")

    with db.create_session() as s:
        task = find_task(s, task_id, user.id)
        if task is None:
            return back("/", "Задача не найдена.", "danger")
        task.title, task.subject = title.strip(), subject.strip()
        task.deadline, task.not_before = due, start_from
        task.deadline_min = due_time
        task.estimate_min = estimate
        task.priority = to_int(priority, 2, 1, 4)
        s.commit()
    return back("/", "Задача изменена.")


@router.post("/tasks/{task_id}/delete")
def delete_task(request: Request, task_id: int):
    user = security.get_current_user(request)
    if user is None:
        return RedirectResponse("/login", status_code=303)
    with db.create_session() as s:
        task = find_task(s, task_id, user.id)
        if task is None:
            return back("/", "Задача не найдена.", "danger")
        s.delete(task)
        s.commit()
    return back("/", "Задача удалена.")


@router.post("/tasks/{task_id}/start")
def start_task(request: Request, task_id: int):
    user = security.get_current_user(request)
    if user is None:
        return RedirectResponse("/login", status_code=303)
    with db.create_session() as s:
        task = find_task(s, task_id, user.id)
        if task is None:
            return back("/", "Задача не найдена.", "danger")
        if task.status == "done":
            return back("/", "Задача уже завершена.", "warning")
        task.started_at = datetime.now()
        task.status = "in_progress"
        s.commit()
    return back("/", "Отсчёт пошёл.")


@router.post("/tasks/{task_id}/pause")
def pause_task(request: Request, task_id: int):
    user = security.get_current_user(request)
    if user is None:
        return RedirectResponse("/login", status_code=303)
    with db.create_session() as s:
        task = find_task(s, task_id, user.id)
        if task is None:
            return back("/", "Задача не найдена.", "danger")
        if task.started_at is None:
            return back("/", "Дело не запущено.", "warning")
        minutes = max(1, round((datetime.now() - task.started_at).total_seconds() / 60))
        task.spent_min += minutes
        task.started_at = None
        task.status = "todo"
        s.commit()
    return back("/", f"Пауза. Записано {minutes} мин, дело не завершено.")


@router.post("/tasks/{task_id}/postpone")
def postpone_task(request: Request, task_id: int):
    user = security.get_current_user(request)
    if user is None:
        return RedirectResponse("/login", status_code=303)
    tomorrow = date.today() + timedelta(days=1)
    with db.create_session() as s:
        task = find_task(s, task_id, user.id)
        if task is None:
            return back("/", "Задача не найдена.", "danger")
        if task.status == "done":
            return back("/", "Задача уже завершена.", "warning")
        if task.deadline < tomorrow:
            return back("/", "Срок раньше завтра — откладывать некуда.", "warning")
        if task.started_at is not None:
            seconds = (datetime.now() - task.started_at).total_seconds()
            task.spent_min += max(1, round(seconds / 60))
            task.started_at = None
        task.status = "todo"
        task.not_before = tomorrow
        s.commit()
    return back("/", "Отложено на завтра.")


@router.post("/tasks/{task_id}/finish")
def finish_task(request: Request, task_id: int):
    user = security.get_current_user(request)
    if user is None:
        return RedirectResponse("/login", status_code=303)
    with db.create_session() as s:
        task = find_task(s, task_id, user.id)
        if task is None:
            return back("/", "Задача не найдена.", "danger")
        if task.started_at is None:
            return back("/", "Сначала нажмите «Начать».", "warning")
        minutes = max(1, round((datetime.now() - task.started_at).total_seconds() / 60))
        task.spent_min += minutes
        task.started_at = None
        task.finished_at = datetime.now()
        task.status = "done"
        s.commit()
    return back("/", f"Завершено. Записано {minutes} мин.")


@router.get("/settings")
def settings_page(request: Request, day: int = 0):
    user = security.get_current_user(request)
    if user is None:
        return RedirectResponse("/login", status_code=303)
    day = max(0, min(6, day))
    today = date.today()
    with db.create_session() as s:
        by_day = ensure_day_settings(s, user)
        blocks = list(s.scalars(select(db.Block).where(db.Block.user_id == user.id)
                                .order_by(db.Block.start_min)))
    day_blocks = [{"id": b.id, "title": b.title, "is_out": b.is_out,
                   "is_generated": b.is_generated,
                   "start_hm": planner.min_to_hm(b.start_min),
                   "end_hm": planner.min_to_hm(b.end_min)}
                  for b in blocks if b.weekday == day]
    return render(request, "settings.html", user=user, active="settings",
                  day=day, day_name=planner.weekdays_full_names[day],
                  settings=day_view(by_day[day]),
                  weekdays=planner.weekdays, weekdays_full=planner.weekdays_full_names,
                  blocks=day_blocks,
                  holidays=holidays.get_holidays(today.year), holidays_year=today.year,
                  flashes=flashes_from(request))


@router.post("/settings")
def save_general(request: Request, road_min: str = Form(""), buffer_min: str = Form(""),
                 work_holidays: str = Form(""), day: str = Form("0")):
    user = security.get_current_user(request)
    if user is None:
        return RedirectResponse("/login", status_code=303)
    wd = to_int(day, 0, 0, 6)
    with db.create_session() as s:
        row = s.get(db.User, user.id)
        row.road_min = to_int(road_min, row.road_min, 0, 240)
        row.buffer_min = to_int(buffer_min, row.buffer_min, 0, 120)
        row.work_holidays = work_holidays == "on"
        s.commit()
    return back(f"/settings?day={wd}", "Сохранено.")


@router.post("/settings/day") #cохраняет настройки дня и сразу пересоздаёт блоки быта по этим нормам
def save_day(request: Request, weekday: str = Form(...), apply_all: str = Form(""),
             day_start: str = Form(""), day_end: str = Form(""),
             min_slot_min: str = Form(""), food_min: str = Form(""),
             meals_count: str = Form(""), meals_start: str = Form(""),
             meals_end: str = Form(""), meal_gap_min: str = Form(""),
             house_min: str = Form(""), clean_start: str = Form(""),
             clean_end: str = Form(""), rest_min: str = Form(""),
             rest_start: str = Form(""), rest_end: str = Form(""),
             work_chunk_min: str = Form(""), break_min: str = Form(""),
             long_break_min: str = Form(""), day_work_limit: str = Form(""),
             max_tasks_per_day: str = Form("")):
    user = security.get_current_user(request)
    if user is None:
        return RedirectResponse("/login", status_code=303)
    wd = to_int(weekday, 0, 0, 6)
    values = {
        "day_start": day_start, "day_end": day_end, "min_slot_min": min_slot_min,
        "food_min": food_min, "meals_count": meals_count, "meals_start": meals_start,
        "meals_end": meals_end, "meal_gap_min": meal_gap_min, "house_min": house_min,
        "clean_start": clean_start, "clean_end": clean_end, "rest_min": rest_min,
        "rest_start": rest_start, "rest_end": rest_end,
        "work_chunk_min": work_chunk_min, "break_min": break_min,
        "long_break_min": long_break_min, "day_work_limit": day_work_limit,
        "max_tasks_per_day": max_tasks_per_day,
    }
    with db.create_session() as s:
        by_day = ensure_day_settings(s, user)
        parsed = {}
        for field, text in values.items():
            row = by_day[wd]
            if field in TIME_FIELDS:
                try:
                    parsed[field] = planner.hm_to_min(text)
                except ValueError:
                    return back(f"/settings?day={wd}", "Неверный формат времени.", "danger")
            else:
                low, high = DAY_LIMITS[field]
                parsed[field] = to_int(text, getattr(row, field), low, high)
        if parsed["day_start"] == parsed["day_end"]:
            return back(f"/settings?day={wd}", "Подъём и отбой не могут совпадать.", "danger")
        targets = list(by_day.values()) if apply_all == "on" else [by_day[wd]]
        for row in targets:
            for field, value in parsed.items():
                setattr(row, field, value)
        s.commit()
        placed, missed = rebuild_household(
            s, user, by_day, range(7) if apply_all == "on" else [wd])
        s.commit()

    text = f"Сохранено. Блоков быта пересоздано: {placed}."
    if apply_all == "on":
        text = "Настройки применены ко всем дням. " + text
    if missed:
        return back(f"/settings?day={wd}",
                    text + " Не нашлось места для: " + ", ".join(missed) + ".", "warning")
    return back(f"/settings?day={wd}", text)


@router.post("/blocks/add")
def add_block(request: Request, weekday: str = Form(...), start: str = Form(...),
              end: str = Form(...), title: str = Form(...), is_out: str = Form("")):
    user = security.get_current_user(request)
    if user is None:
        return RedirectResponse("/login", status_code=303)
    wd = to_int(weekday, 0, 0, 6)
    try:
        start_min, end_min = planner.hm_to_min(start), planner.hm_to_min(end)
    except ValueError:
        return back(f"/settings?day={wd}", "Неверный формат времени.", "danger")
    if end_min <= start_min:
        return back(f"/settings?day={wd}", "Конец должен быть позже начала.", "danger")
    if not title.strip():
        return back(f"/settings?day={wd}", "Укажите название.", "danger")
    with db.create_session() as s:
        s.add(db.Block(user_id=user.id, weekday=wd, start_min=start_min, end_min=end_min,
                       title=title.strip(), is_out=is_out == "on"))
        s.commit()
        by_day = ensure_day_settings(s, user)
        rebuild_household(s, user, by_day, [wd])
        s.commit()
    return back(f"/settings?day={wd}", "Блок добавлен, быт переставлен.")


@router.post("/blocks/{block_id}/delete")
def delete_block(request: Request, block_id: int, day: str = Form("0")):
    user = security.get_current_user(request)
    if user is None:
        return RedirectResponse("/login", status_code=303)
    wd = to_int(day, 0, 0, 6)
    with db.create_session() as s:
        block = s.scalar(select(db.Block).where(db.Block.id == block_id,
                                              db.Block.user_id == user.id))
        if block is None:
            return back(f"/settings?day={wd}", "Блок не найден.", "danger")
        wd = block.weekday
        s.delete(block)
        s.commit()
        by_day = ensure_day_settings(s, user)
        rebuild_household(s, user, by_day, [wd])
        s.commit()
    return back(f"/settings?day={wd}", "Блок удалён, быт переставлен.")


@router.get("/plan")
def plan_page(request: Request):
    user = security.get_current_user(request)
    if user is None:
        return RedirectResponse("/login", status_code=303)
    today = date.today()
    with db.create_session() as s:
        by_day = ensure_day_settings(s, user)
        tasks = user_tasks(s, user.id)
        blocks = list(s.scalars(select(db.Block).where(db.Block.user_id == user.id)))
    result = planner.build_plan(user, by_day, tasks, blocks,
                                holidays.get_holidays(today.year), today)
    return render(request, "plan.html", user=user, active="plan",
                  days=result["days"], warnings=result["warnings"],
                  flashes=flashes_from(request))