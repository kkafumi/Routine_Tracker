from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

import database #импорт создаёт таблицы, если их ещё нет
import routes

app = FastAPI(title="Routine Tracker")
app.mount("/static", StaticFiles(directory="static"), name="static") #отдать браузеру статик файл
app.include_router(routes.router)