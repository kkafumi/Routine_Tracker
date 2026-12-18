from datetime import date, datetime, timedelta

min_chunk = 25         #длинные задачи не режутся на куски меньше
free_min_show = 10     #свободные куски короче этого не рисуем в плане
one_task_day_limit = 240   #максимум минут одного дела за день
long_break_every = 2   #длинный перерыв после каждых 2 кусков
plan_days = 7
weekdays = ["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс"]
weekdays_full_names = ["Понедельник", "Вторник", "Среда", "Четверг",
                 "Пятница", "Суббота", "Воскресенье"]
meals_names = ["Завтрак", "Обед", "Ужин", "Перекус", "Дожор"]


def meal_title(index):
    if index < len(meals_names):
        return meals_names[index]
    return f"Приём пищи {index + 1}"


def hm_to_min(text):
    hours, minutes = text.split(":")
    return int(hours) * 60 + int(minutes)


def min_to_hm(minutes):
    minutes %= 1440 #переход через полночь
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


def merge_busy(intervals:list):
    result = []
    for start, end, title in sorted(intervals):
        if result and start < result[-1][1]:
            previous_start, previous_end, previous_title = result[-1]
            title = previous_title if title in previous_title else previous_title + " + " + title
            result[-1] = (previous_start, max(previous_end, end), title)
        else:
            result.append((start, end, title))
    return result


def free_windows(busy:list, day_start, day_end, min_slot):
    windows = []
    cursor = day_start
    for start, end, _ in busy:
        if start > cursor:
            windows.append((cursor, start))
        cursor = max(cursor, end)
    if cursor < day_end:
        windows.append((cursor, day_end))
    return [(a, b) for a, b in windows if b - a >= min_slot]


def day_busy(blocks, weekday, trip): #добавляет дорогу к делам вне дома
    home = [(b.start_min, b.end_min, b.title)
            for b in blocks if b.weekday == weekday and not b.is_out]
    out = [(b.start_min, b.end_min, b.title)
           for b in blocks if b.weekday == weekday and b.is_out]
    raw = list(home)
    for start, end, title in merge_busy(out):
        raw.append((max(0, start - trip), min(1440, end + trip),
                    title + " (с дорогой)"))
    return merge_busy(raw)


def gap_before(index, break_min, long_break_min):
    if index == 0:
        return 0
    if index % long_break_every == 0:
        return long_break_min
    return break_min


def windows_capacity(length, chunk_min, break_min, long_break_min):
    total = 0
    used = 0
    index = 0
    while True:
        gap = gap_before(index, break_min, long_break_min)
        piece = min(chunk_min, length - used - gap)
        if piece < min_chunk:
            break
        used += gap + piece
        total += piece
        index += 1
    return total


def build_plan(user, day_settings, tasks, blocks, holidays, today):
    holiday_map = {h["date"]: h["localName"] for h in holidays}
    horizon_end = today + timedelta(days=plan_days - 1)
    trip = user.road_min + user.buffer_min
    now = datetime.now()
    now_min = now.hour * 60 + now.minute
    late_titles = set()

    done_today = [t.title for t in tasks
                  if t.status == "done" and t.finished_at is not None
                  and t.finished_at.date() == today]

    remaining = {}
    queue = []
    for t in tasks:
        left = max(0, t.estimate_min - t.spent_min)
        if t.status != "done" and left > 0:
            remaining[t.id] = left
            queue.append(t)
    queue.sort(key=lambda t: (t.priority, t.deadline, t.not_before or date.min, t.id))

    days = []
    for offset in range(plan_days):
        day = today + timedelta(days=offset)
        ds = day_settings[day.weekday()]
        label = f"{weekdays[day.weekday()]}, {day.strftime('%d.%m')}"
        holiday = holiday_map.get(day)

        if holiday and not user.work_holidays:
            days.append({"label": label, "holiday": holiday, "work_min": 0, "free_min": 0,
                         "segments": [], "min_slot": ds.min_slot_min,
                         "done_today": done_today if offset == 0 else []})
            continue

        day_start, day_end = ds.day_start, ds.day_end
        if day_end <= day_start:
            day_end += 1440

        busy = day_busy(blocks, day.weekday(), trip)
        if busy:
            day_start = min(day_start, busy[0][0])
            day_end = max(day_end, busy[-1][1])

        place_from = max(day_start, now_min) if offset == 0 else day_start
        windows = free_windows(busy, day_start, day_end, ds.min_slot_min)
        slots = [(max(a, place_from), b) for a, b in windows if b > place_from]
        
        # Конвертируем занятые блоки в словари сразу
        segments = [{"kind": "busy", "title": title, "minutes": end - start,
                     "start": min_to_hm(start), "end": min_to_hm(end)}
                    for start, end, title in busy]

        if not slots:
            days.append({"label": label, "holiday": holiday, "work_min": 0, "free_min": 0,
                         "segments": segments, "min_slot": ds.min_slot_min,
                         "done_today": done_today if offset == 0 else []})
            continue

        caps = [windows_capacity(b - a, ds.work_chunk_min, ds.break_min, ds.long_break_min)
                for a, b in slots]
        total_cap = sum(caps)
        need = min(sum(remaining.values()), ds.day_work_limit)
        
        if total_cap == 0 or need == 0:
            days.append({"label": label, "holiday": holiday, "work_min": 0, "free_min": 0,
                         "segments": segments, "min_slot": ds.min_slot_min,
                         "done_today": done_today if offset == 0 else []})
            continue

        quotas = [min(cap, round(need * cap / total_cap)) for cap in caps]

        work_min = 0
        used = set()
        per_task = {}
        index = 0
        cursors = [a for a, _ in slots]
        chunk_idx = [0] * len(slots)
        placed = [0] * len(slots)

        def fill(windows_index, limit):
            nonlocal index, work_min
            w_start, w_end = slots[windows_index]
            while index < len(queue) and placed[windows_index] < limit:
                task = queue[index]
                left = remaining[task.id]
                if left <= 0:
                    index += 1
                    continue
                if task.not_before and day < task.not_before:
                    index += 1
                    continue
                if task.id not in used and len(used) >= ds.max_tasks_per_day:
                    return
                done_today_min = per_task.get(task.id, 0)
                if one_task_day_limit - done_today_min < min_chunk:
                    index += 1
                    continue
                if ds.day_work_limit - work_min < min_chunk:
                    return
                floor = min_chunk if left > min_chunk else left
                gap = gap_before(chunk_idx[windows_index], ds.break_min, ds.long_break_min)

                if day > task.deadline:
                    late = True
                    space = w_end - cursors[windows_index] - gap
                elif day == task.deadline and cursors[windows_index] + gap >= task.deadline_min:
                    late = True
                    space = w_end - cursors[windows_index] - gap
                else:
                    cap = task.deadline_min if day == task.deadline else w_end
                    space = min(w_end, cap) - cursors[windows_index] - gap
                    late = False
                    if space < floor:
                        late = True
                        space = w_end - cursors[windows_index] - gap

                piece = min(left, ds.work_chunk_min, space, limit - placed[windows_index],
                            ds.day_work_limit - work_min, one_task_day_limit - done_today_min)
                if piece < floor:
                    return

                if gap:
                    kind = "Перерыв" if gap == ds.break_min else "Длинный перерыв"
                    segments.append({"kind": "break", "title": kind, "minutes": gap,
                                     "start": min_to_hm(cursors[windows_index]),
                                     "end": min_to_hm(cursors[windows_index] + gap)})
                    cursors[windows_index] += gap
                if late:
                    late_titles.add(task.title)
                    segments.append({"kind": "late", "title": task.title + " (после дедлайна)",
                                     "minutes": piece,
                                     "start": min_to_hm(cursors[windows_index]),
                                     "end": min_to_hm(cursors[windows_index] + piece)})
                else:
                    segments.append({"kind": "work", "title": task.title, "minutes": piece,
                                     "start": min_to_hm(cursors[windows_index]),
                                     "end": min_to_hm(cursors[windows_index] + piece)})
                cursors[windows_index] += piece
                placed[windows_index] += piece
                chunk_idx[windows_index] += 1
                remaining[task.id] -= piece
                per_task[task.id] = done_today_min + piece
                work_min += piece
                used.add(task.id)
                if remaining[task.id] <= 0:
                    index += 1

        for limit_set in (quotas, caps):
            for windows_index in range(len(slots)):
                fill(windows_index, limit_set[windows_index])

        free_min = 0
        for windows_index, (a, b) in enumerate(slots):
            gap = b - cursors[windows_index]
            if gap <= 0:
                continue
            free_min += gap
            if gap >= free_min_show:
                segments.append({"kind": "free", "title": "Свободно", "minutes": gap,
                                 "start": min_to_hm(cursors[windows_index]),
                                 "end": min_to_hm(b)})

        segments.sort(key=lambda s: s["start"])
        days.append({
            "label": label,
            "holiday": holiday,
            "work_min": work_min,
            "free_min": free_min,
            "min_slot": ds.min_slot_min,
            "done_today": done_today if offset == 0 else [],
            "segments": segments,
        })

    warnings = [{"task": t.title, "need": remaining[t.id], "deadline": t.deadline,
                 "deadline_min": t.deadline_min}
                for t in queue if remaining[t.id] > 0 and t.deadline <= horizon_end]
    return {"days": days, "warnings": warnings, "late": sorted(late_titles)}