
def subject_rows(tasks): #Среднее время по предметам на основе завершённых задач
    groups = {}
    for t in tasks:
        if t.status == "done" and t.spent_min > 0:
            groups.setdefault(t.subject, []).append(t)

    rows = []
    for subject, items in groups.items():
        fact = round(sum(i.spent_min for i in items) / len(items))
        plan = round(sum(i.estimate_min for i in items) / len(items))
        rows.append({
            "subject": subject, "avg": fact, "count": len(items),
            "plan": plan, "fact": fact, "delta": fact - plan,
        })

    rows.sort(key=lambda r: -r["avg"])
    top = rows[0]["avg"] if rows else 0
    for r in rows:
        r["share"] = round(r["avg"] / top * 100) if top else 0
    return rows


def summary(tasks, today): #для главной
    total = len(tasks)
    done = sum(1 for t in tasks if t.status == "done")
    rows = subject_rows(tasks)
    return {
        "total": total,
        "done": done,
        "overdue": sum(1 for t in tasks if t.status != "done" and t.deadline < today),
        "today": sum(1 for t in tasks if t.status != "done" and t.deadline == today),
        "percent": round(done / total * 100) if total else 0,
        "by_subject": rows,
        "fact": rows,
    }


def average_for_subject(tasks, subject):
    values = [t.spent_min for t in tasks
              if t.subject == subject and t.status == "done" and t.spent_min > 0]
    return round(sum(values) / len(values)) if values else None