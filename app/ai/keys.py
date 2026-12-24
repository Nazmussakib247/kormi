"""Keeps API keys unreadable in the database."""

import base64
import hashlib

from cryptography.fernet import Fernet, InvalidToken

from app import config


def box():
    return Fernet(base64.urlsafe_b64encode(hashlib.sha256(config.SECRET_KEY.encode()).digest()))


def lock(text):
    return box().encrypt(text.encode()).decode() if text else ""


def unlock(text):
    """The key, or an empty string when SECRET_KEY has changed since it was saved."""
    if not text:
        return ""
    try:
        return box().decrypt(text.encode()).decode()
    except InvalidToken:
        return ""
