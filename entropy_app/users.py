"""Interactive local account administration commands."""

from __future__ import annotations

import getpass
import sys
from pathlib import Path

from entropy_app.auth import AuthError, AuthService
from entropy_app.database import create_database_engine
from entropy_app.dotenv import load_env_file

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def create_admin() -> int:
    engine = create_database_engine()
    try:
        auth = AuthService(engine)
        if auth.list_users():
            print("В базе уже есть пользователи. Создай следующий аккаунт через Angel Paint.", file=sys.stderr)
            return 2
        username = input("Имя администратора (3–32 символа): ").strip()
        password = getpass.getpass("Пароль (10–256 символов): ")
        confirmation = getpass.getpass("Повтори пароль: ")
        if password != confirmation:
            print("Пароли не совпадают.", file=sys.stderr)
            return 2
        user = auth.create_user(username, password, (), is_admin=True)
        print(
            f"Создан администратор {user['username']}. "
            "Проверь, что в окружении backend включён ENTROPY_AUTH_ENABLED=1."
        )
        return 0
    except AuthError as error:
        print(str(error), file=sys.stderr)
        return 2
    finally:
        engine.dispose()


def reset_password() -> int:
    engine = create_database_engine()
    try:
        username = input("Логин аккаунта: ").strip()
        password = getpass.getpass("Новый пароль (10–256 символов): ")
        confirmation = getpass.getpass("Повтори новый пароль: ")
        if password != confirmation:
            print("Пароли не совпадают.", file=sys.stderr)
            return 2
        AuthService(engine).reset_password(username, password)
        print("Пароль обновлён; все активные сессии этого аккаунта отозваны.")
        return 0
    except AuthError as error:
        print(str(error), file=sys.stderr)
        return 2
    finally:
        engine.dispose()


def main() -> int:
    load_env_file(PROJECT_ROOT / ".env")
    if len(sys.argv) == 2 and sys.argv[1] == "create-admin":
        return create_admin()
    if len(sys.argv) == 2 and sys.argv[1] == "reset-password":
        return reset_password()
    print("Использование:", file=sys.stderr)
    print("  python -m entropy_app.users create-admin", file=sys.stderr)
    print("  python -m entropy_app.users reset-password", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
