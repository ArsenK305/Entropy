"""Small database-backed accounts for the private Entropy workspace."""

from __future__ import annotations

import base64
import hashlib
import hmac
import os
import re
import secrets
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import Engine, text


AVAILABLE_SKILLS = frozenset(
    {"chat", "career", "applications", "tasks", "memory", "argus", "miniapp", "angel_paint"}
)
# Non-admin accounts can be assigned only features with isolated user data.
RELEASED_USER_SKILLS = frozenset({"angel_paint"})
USERNAME_PATTERN = re.compile(r"^[a-zA-Z0-9_.-]{3,32}$")
EMAIL_USERNAME_PATTERN = re.compile(
    r"^[a-zA-Z0-9.!#$%&'*+/=?^_`{|}~-]+@"
    r"[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?"
    r"(?:\.[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?)+$"
)
PASSWORD_MAX_LENGTH = 256
SESSION_COOKIE = "entropy_session"


class AuthError(ValueError):
    """A safe validation or account error suitable for an HTTP response."""


def utc_now() -> datetime:
    return datetime.now(timezone.utc).replace(microsecond=0)


def timestamp(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat(timespec="seconds")


def normalize_username(value: object) -> str:
    if not isinstance(value, str):
        raise AuthError("Имя пользователя должно быть текстом.")
    username = value.strip().lower()
    if not (
        USERNAME_PATTERN.fullmatch(username)
        or (len(username) <= 32 and EMAIL_USERNAME_PATTERN.fullmatch(username))
    ):
        raise AuthError("Логин: 3–32 символа; можно использовать email.")
    return username


def validate_password(value: object) -> str:
    if not isinstance(value, str) or not 10 <= len(value) <= PASSWORD_MAX_LENGTH:
        raise AuthError("Пароль должен содержать от 10 до 256 символов.")
    if "\x00" in value:
        raise AuthError("Пароль содержит недопустимый символ.")
    return value


def normalize_skills(value: object) -> tuple[str, ...]:
    if not isinstance(value, (list, tuple, set, frozenset)):
        raise AuthError("Список модулей имеет неверный формат.")
    skills = {item for item in value if isinstance(item, str)}
    unknown = skills - AVAILABLE_SKILLS
    if unknown:
        raise AuthError("Выбран неизвестный модуль.")
    if skills - RELEASED_USER_SKILLS:
        raise AuthError("Этот модуль пока нельзя подключить отдельному аккаунту.")
    return tuple(sorted(skills))


def hash_password(password: str, *, salt: bytes | None = None) -> str:
    salt = salt or secrets.token_bytes(16)
    digest = hashlib.scrypt(
        password.encode("utf-8"), salt=salt, n=2**14, r=8, p=1, dklen=32
    )
    return "$scrypt$16384$8$1$" + base64.urlsafe_b64encode(salt).decode() + "$" + base64.urlsafe_b64encode(digest).decode()


def verify_password(password: str, encoded: str) -> bool:
    try:
        algorithm, name, n, r, p, salt_part, digest_part = encoded.split("$")
        if (algorithm, name) != ("", "scrypt"):
            return False
        if (int(n), int(r), int(p)) != (2**14, 8, 1):
            return False
        salt = base64.urlsafe_b64decode(salt_part.encode())
        expected = base64.urlsafe_b64decode(digest_part.encode())
        actual = hashlib.scrypt(
            password.encode("utf-8"), salt=salt, n=2**14, r=8, p=1, dklen=len(expected)
        )
        return hmac.compare_digest(actual, expected)
    except (ValueError, TypeError, UnicodeError):
        return False


class AuthService:
    def __init__(self, engine: Engine):
        self.engine = engine

    @staticmethod
    def enabled() -> bool:
        return os.environ.get("ENTROPY_AUTH_ENABLED", "0").strip().lower() in {"1", "true", "yes", "on"}

    @staticmethod
    def cookie_secure() -> bool:
        return os.environ.get("ENTROPY_AUTH_COOKIE_SECURE", "0").strip().lower() in {"1", "true", "yes", "on"}

    @staticmethod
    def session_ttl() -> timedelta:
        try:
            hours = int(os.environ.get("ENTROPY_AUTH_SESSION_HOURS", "168"))
        except ValueError:
            hours = 168
        return timedelta(hours=max(1, min(hours, 720)))

    def create_user(
        self,
        username: object,
        password: object,
        skills: object = (),
        *,
        is_admin: bool = False,
    ) -> dict:
        normalized = normalize_username(username)
        secret = validate_password(password)
        selected = normalize_skills(skills)
        user_id = str(uuid.uuid4())
        created_at = timestamp(utc_now())
        try:
            with self.engine.begin() as db:
                db.execute(
                    text("INSERT INTO users (id, username, password_hash, is_admin, enabled, created_at) VALUES (:id, :username, :password_hash, :is_admin, TRUE, :created_at)"),
                    {"id": user_id, "username": normalized, "password_hash": hash_password(secret), "is_admin": bool(is_admin), "created_at": created_at},
                )
                if selected:
                    db.execute(
                        text("INSERT INTO user_skills (user_id, skill, enabled) VALUES (:user_id, :skill, TRUE)"),
                        [{"user_id": user_id, "skill": skill} for skill in selected],
                    )
        except Exception as error:
            if "unique" in str(error).lower() or "duplicate" in str(error).lower():
                raise AuthError("Пользователь с таким именем уже существует.") from error
            raise
        return {"id": user_id, "username": normalized, "is_admin": bool(is_admin), "skills": list(selected)}

    def list_users(self) -> list[dict]:
        with self.engine.connect() as db:
            users = db.execute(text("SELECT id, username, is_admin FROM users WHERE enabled=TRUE ORDER BY username")).mappings().all()
            rows = db.execute(text("SELECT user_id, skill FROM user_skills WHERE enabled=TRUE ORDER BY skill")).all()
        skills_by_user: dict[str, list[str]] = {}
        for user_id, skill in rows:
            skills_by_user.setdefault(user_id, []).append(skill)
        return [{"id": row["id"], "username": row["username"], "is_admin": bool(row["is_admin"]), "skills": skills_by_user.get(row["id"], []) if not row["is_admin"] else sorted(AVAILABLE_SKILLS)} for row in users]

    def update_skills(self, user_id: str, skills: object) -> None:
        selected = normalize_skills(skills)
        lock_clause = " FOR UPDATE" if self.engine.dialect.name == "postgresql" else ""
        with self.engine.begin() as db:
            user = db.execute(
                text(
                    "SELECT is_admin FROM users WHERE id=:id AND enabled=TRUE"
                    + lock_clause
                ),
                {"id": user_id},
            ).first()
            if not user:
                raise AuthError("Пользователь не найден.")
            if user[0]:
                raise AuthError("Навыки администратора нельзя ограничить.")
            db.execute(text("DELETE FROM user_skills WHERE user_id=:id"), {"id": user_id})
            if selected:
                db.execute(text("INSERT INTO user_skills (user_id, skill, enabled) VALUES (:user_id, :skill, TRUE)"), [{"user_id": user_id, "skill": skill} for skill in selected])
            # Match the account-row lock used during login so no in-flight login
            # can issue a session based on the previous module grants.
            db.execute(text("DELETE FROM auth_sessions WHERE user_id=:id"), {"id": user_id})

    def reset_password(self, username: object, password: object) -> None:
        normalized = normalize_username(username)
        secret = validate_password(password)
        password_hash = hash_password(secret)
        with self.engine.begin() as db:
            user = db.execute(
                text("SELECT id FROM users WHERE username=:username AND enabled=TRUE"),
                {"username": normalized},
            ).first()
            if not user:
                raise AuthError("Активный пользователь с таким логином не найден.")
            user_id = user[0]
            db.execute(
                text("UPDATE users SET password_hash=:password_hash WHERE id=:id"),
                {"password_hash": password_hash, "id": user_id},
            )
            # Revoke every browser session in the same transaction as the reset.
            db.execute(text("DELETE FROM auth_sessions WHERE user_id=:id"), {"id": user_id})

    def change_password(
        self,
        user_id: object,
        current_password: object,
        new_password: object,
    ) -> bool:
        """Change only the signed-in account password and revoke all its sessions.

        The current hash is checked while the account row is locked on PostgreSQL,
        so concurrent password changes cannot both succeed against the same old
        credential. A missing account and an incorrect current password share the
        same false result to avoid exposing account state.
        """
        if not isinstance(user_id, str) or not user_id:
            return False
        secret = validate_password(new_password)
        if not isinstance(current_password, str) or len(current_password) > PASSWORD_MAX_LENGTH:
            return False

        lock_clause = " FOR UPDATE" if self.engine.dialect.name == "postgresql" else ""
        with self.engine.begin() as db:
            user = db.execute(
                text(
                    "SELECT password_hash FROM users "
                    "WHERE id=:id AND enabled=TRUE" + lock_clause
                ),
                {"id": user_id},
            ).mappings().first()
            if user is None or not verify_password(current_password, user["password_hash"]):
                return False

            db.execute(
                text("UPDATE users SET password_hash=:password_hash WHERE id=:id"),
                {"password_hash": hash_password(secret), "id": user_id},
            )
            # Require every device to sign in again after a credential change.
            db.execute(text("DELETE FROM auth_sessions WHERE user_id=:id"), {"id": user_id})
        return True

    def login(self, username: object, password: object) -> tuple[str, dict] | None:
        try:
            normalized = normalize_username(username)
            secret = validate_password(password)
        except AuthError:
            # Invalid names/passwords still pay the same scrypt work as a missing user.
            normalized = ""
            secret = str(password)[:PASSWORD_MAX_LENGTH] if isinstance(password, str) else ""
            hashlib.scrypt(secret.encode(), salt=b"entropy-auth-dummy", n=2**14, r=8, p=1, dklen=32)
            return None
        with self.engine.connect() as db:
            row = db.execute(text("SELECT id, username, password_hash, is_admin FROM users WHERE username=:username AND enabled=TRUE"), {"username": normalized}).mappings().first()
            if row is None:
                hashlib.scrypt(secret.encode(), salt=b"entropy-auth-dummy", n=2**14, r=8, p=1, dklen=32)
                return None
            valid = verify_password(secret, row["password_hash"])
            if not valid:
                return None
        token = secrets.token_urlsafe(32)
        now = utc_now()
        lock_clause = " FOR UPDATE" if self.engine.dialect.name == "postgresql" else ""
        with self.engine.begin() as db:
            # A reset can commit after the password check above but before this
            # transaction begins. PostgreSQL locks the account row; all supported
            # databases re-check its hash before issuing a session.
            current_user = db.execute(
                text(
                    "SELECT id, username, password_hash, is_admin FROM users "
                    "WHERE id=:id AND enabled=TRUE" + lock_clause
                ),
                {"id": row["id"]},
            ).mappings().first()
            if current_user is None or not hmac.compare_digest(
                str(current_user["password_hash"]), str(row["password_hash"])
            ):
                return None
            skill_rows = db.execute(
                text(
                    "SELECT skill FROM user_skills "
                    "WHERE user_id=:id AND enabled=TRUE ORDER BY skill"
                ),
                {"id": current_user["id"]},
            ).scalars().all()
            db.execute(text("DELETE FROM auth_sessions WHERE expires_at<=:now"), {"now": timestamp(now)})
            db.execute(text("INSERT INTO auth_sessions (token_hash, user_id, created_at, expires_at, last_seen_at) VALUES (:token_hash, :user_id, :created_at, :expires_at, :last_seen_at)"), {"token_hash": self._token_hash(token), "user_id": current_user["id"], "created_at": timestamp(now), "expires_at": timestamp(now + self.session_ttl()), "last_seen_at": timestamp(now)})
        user = self._user_payload(current_user, skill_rows)
        return token, user

    def session(self, token: str | None) -> dict | None:
        if not token or len(token) > 128:
            return None
        now = timestamp(utc_now())
        with self.engine.connect() as db:
            row = db.execute(text("SELECT u.id, u.username, u.is_admin FROM auth_sessions s JOIN users u ON u.id=s.user_id WHERE s.token_hash=:token_hash AND s.expires_at>:now AND u.enabled=TRUE"), {"token_hash": self._token_hash(token), "now": now}).mappings().first()
            if row is None:
                return None
            skills = db.execute(text("SELECT skill FROM user_skills WHERE user_id=:id AND enabled=TRUE ORDER BY skill"), {"id": row["id"]}).scalars().all()
        return self._user_payload(row, skills)

    def logout(self, token: str | None) -> None:
        if not token or len(token) > 128:
            return
        with self.engine.begin() as db:
            db.execute(text("DELETE FROM auth_sessions WHERE token_hash=:token_hash"), {"token_hash": self._token_hash(token)})

    @staticmethod
    def _token_hash(token: str) -> str:
        return hashlib.sha256(token.encode("ascii")).hexdigest()

    @staticmethod
    def _user_payload(row: object, skills: object) -> dict:
        admin = bool(row["is_admin"])
        return {"id": row["id"], "username": row["username"], "is_admin": admin, "skills": sorted(AVAILABLE_SKILLS) if admin else list(skills)}
