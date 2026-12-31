"""两个独立的本地密码校验值。部署前由维护人员在源码目录更换。"""

import hashlib
import hmac
import secrets
from pathlib import Path
import json

RECORDS_PATH = Path(__file__).resolve().parent / "data" / "access.json"
ACCOUNT = "angel"
_ROUNDS = 600_000


def _derive(text, salt):
    return hashlib.pbkdf2_hmac("sha256", text.encode("utf-8"), salt, _ROUNDS, dklen=32)


def encode(password):
    salt = secrets.token_bytes(16)
    return {"salt": salt.hex(), "digest": _derive(password, salt).hex()}


def check_password(password, record):
    salt = bytes.fromhex(record["salt"])
    digest = bytes.fromhex(record["digest"])
    if len(salt) != 16 or len(digest) != 32:
        raise ValueError("无效的密码配置")
    candidate = _derive(password, salt)
    return bool(password) and hmac.compare_digest(candidate, digest)


def read_records():
    return json.loads(RECORDS_PATH.read_text(encoding="utf-8"))


def authenticate(password, *, username=None):
    project = username is None
    record = read_records()["project" if project else "login"]
    valid = check_password(password, record)
    return valid and (project or username == ACCOUNT)
