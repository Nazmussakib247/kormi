"""Small settings the owner enters in the app, such as bot tokens. All of them are stored encrypted."""

from app.ai.keys import lock, unlock
from app.db import Setting


def get(db, key):
    item = db.get(Setting, key)
    return unlock(item.value) if item else ""


def put(db, key, value):
    db.merge(Setting(key=key, value=lock(str(value))))


def drop(db, *keys):
    for key in keys:
        item = db.get(Setting, key)
        if item:
            db.delete(item)
