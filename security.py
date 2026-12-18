import hashlib
import hmac
import secrets

from sqlalchemy import select

import database as db

iterations = 200000
cookie = "session"
cookie_age = 60 * 60 * 24 * 30  #30 дней


def hash_password(password):
    additive = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), additive, iterations)
    return additive.hex() + "$" + digest.hex()


def check_password(password, stored): #сравнивает уже записанный пароль с введённым через хэш
    try:
        additive_hex, digest_hex = stored.split("$")
        additive = bytes.fromhex(additive_hex)
    except ValueError:
        return False
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), additive, iterations)
    return hmac.compare_digest(digest.hex(), digest_hex)


def create_token(user_id): #cоздаёт токен и кладёт его в таблицу sessions
    token = secrets.token_urlsafe(32)
    with db.create_session() as s:
        s.add(db.Session(token=token, user_id=user_id))
        s.commit()
    return token


def delete_token(token):
    with db.create_session() as s:
        row = s.get(db.Session, token) # найти сессию по токену
        if row is not None:
            s.delete(row)
            s.commit()


def get_current_user(request): #cookie -> токен -> строка sessions -> пользователь. иначе none
    token = request.cookies.get(cookie)
    if not token:
        return None
    with db.create_session() as s:
        row = s.get(db.Session, token)
        if row is None:
            return None
        return s.scalar(select(db.User).where(db.User.id == row.user_id))