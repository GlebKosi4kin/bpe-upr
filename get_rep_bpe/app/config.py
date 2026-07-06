"""
Configuration module for the application
"""
import os
import inspect
import logging
from pathlib import Path
from dotenv import load_dotenv, find_dotenv

logger = logging.getLogger("yandex_exam_processor")

def load_env_with_fallback(logger=None) -> bool:
    """
    Пытается загрузить .env сперва в UTF-8, затем CP1251.
    Если у вашей версии python-dotenv нет параметра `encoding`,
    вызываем без него. Возвращает True, если что-то загрузили.
    """
    dotenv_path = find_dotenv(usecwd=True)
    if not dotenv_path:
        if logger:
            logger.warning(".env не найден; используем только os.environ")
        return False

    supports_encoding = "encoding" in inspect.signature(load_dotenv).parameters
    loaded = False

    if supports_encoding:
        for enc in ("utf-8", "cp1251"):
            try:
                if load_dotenv(dotenv_path=dotenv_path, override=True, encoding=enc):
                    loaded = True
                    break
            except Exception:
                # пробуем следующий энкодинг
                pass
        # если оба энкодинга не помогли — финальная попытка без encoding
        if not loaded:
            try:
                loaded = load_dotenv(dotenv_path=dotenv_path, override=True)
            except Exception:
                pass
    else:
        # старая версия python-dotenv — просто без encoding
        try:
            loaded = load_dotenv(dotenv_path=dotenv_path, override=True)
        except Exception:
            pass

    if not loaded and logger:
        logger.warning("Не удалось корректно загрузить .env; используем только os.environ")

    return loaded

# Загружаем переменные из .env
load_env_with_fallback(logger)

def env(key: str, default: str | None = None) -> str | None:
    return os.environ.get(key, default)

def get_database_url() -> str:
    # 1) Если дан готовый DATABASE_URL — используем его
    url = os.environ.get("DATABASE_URL")
    if url:
        return url
    # 2) Сборка из POSTGRES_* (надёжнее для пароля с нестандартными символами)
    pg_host = os.environ.get("POSTGRES_HOST")
    pg_port = os.environ.get("POSTGRES_PORT", "5432")
    pg_user = os.environ.get("POSTGRES_USER")
    pg_password = os.environ.get("POSTGRES_PASSWORD")
    pg_db = os.environ.get("POSTGRES_DB")
    if pg_host and pg_user and pg_password and pg_db:
        from urllib.parse import quote_plus
        return (
            f"postgresql+psycopg2://{quote_plus(pg_user)}:{quote_plus(pg_password)}@"
            f"{pg_host}:{pg_port}/{quote_plus(pg_db)}"
        )
    # 3) Фоллбэк на SQLite, чтобы приложение не падало при отсутствии настроек
    return "sqlite:///app.db"

# Configuration constants
DATABASE_URL = get_database_url()
REMOTE_DATABASE_URL = env("REMOTE_DATABASE_URL", "")
ALLOWED_SENDER = env("ALLOWED_SENDER", "info@sdo-safety.ru")
SUBJECT_KEYWORD = env("SUBJECT_KEYWORD", "завершил сдачу экзамена")
IMAP_BOXES = [s.strip() for s in env("IMAP_BOXES", "INBOX").split(",") if s.strip()]
IMAP_HOST = env("IMAP_HOST", "imap.yandex.com")
IMAP_PORT = int(env("IMAP_PORT", "993"))
IMAP_USER = env("IMAP_USER", "")
IMAP_PASSWORD = env("IMAP_PASSWORD", "")
BASE_RESULTS_DIR = Path(env("BASE_RESULTS_DIR", "./Результаты")).resolve()
POLL_SECONDS = int(env("POLL_SECONDS", "60"))