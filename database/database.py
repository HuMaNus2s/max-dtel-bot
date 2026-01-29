import sqlite3
import os
from contextlib import contextmanager
import logging
from os import getenv
from urllib.parse import urlparse
from dotenv import load_dotenv
import time
import hashlib

load_dotenv()

logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)
if not logger.hasHandlers():
    handler = logging.StreamHandler()
    formatter = logging.Formatter("%(asctime)s | %(levelname)s | %(message)s")
    handler.setFormatter(formatter)
    logger.addHandler(handler)


raw_path = getenv("DATABASE_PATH")
if not raw_path:
    raise ValueError("DATABASE_PATH is not specified in .env")

parsed = urlparse(raw_path)

if parsed.scheme in ("http", "https"):
    DATABASE_PATH = raw_path
elif parsed.scheme == "sqlite":
    DATABASE_PATH = parsed.path.lstrip("/")
else:
    project_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    if not os.path.isabs(raw_path):
        DATABASE_PATH = os.path.join(project_root, raw_path)
    else:
        DATABASE_PATH = raw_path

logger.info(f"Database path: {DATABASE_PATH}")


CREATE_TABLES_SQL = [
    """
    CREATE TABLE IF NOT EXISTS groups (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        group_name TEXT UNIQUE NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS max_groups (
        max_id INTEGER NOT NULL,
        group_id INTEGER NOT NULL,
        FOREIGN KEY (group_id) REFERENCES groups(id)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS keys (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        api_key TEXT UNIQUE NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS group_api_keys (
        key_id INTEGER NOT NULL,
        group_id INTEGER NOT NULL,
        FOREIGN KEY (key_id) REFERENCES keys(id),
        FOREIGN KEY (group_id) REFERENCES groups(id)
    )
    """
]

@contextmanager
def get_connection():
    """
    Открывает подключение к базе данных и потом закрывает его.
    Используется через "with".
    """
    if DATABASE_PATH.startswith("http"):
        raise ValueError("HTTP/HTTPS база не поддерживается SQLite")
    conn = sqlite3.connect(DATABASE_PATH)
    conn.row_factory = sqlite3.Row 
    try:
        yield conn
    finally:
        conn.close()

def check_db_status() -> bool:
    """
    Проверяет базу данных и создаёт таблицы, если их нет.
    Возвращает True, если БД готова.
    """
    if DATABASE_PATH.startswith("http"):
        return True

    os.makedirs(os.path.dirname(DATABASE_PATH), exist_ok=True)

    db_exists = os.path.exists(DATABASE_PATH)

    try:
        with get_connection() as conn:
            cursor = conn.cursor()

            cursor.execute("PRAGMA foreign_keys = ON;")

            if not db_exists:
                logger.warning(f"Database file not found. Creating new database at {DATABASE_PATH}")

            for sql in CREATE_TABLES_SQL:
                cursor.execute(sql)

            conn.commit()
            logger.info("Database initialized and ready")
            return True

    except sqlite3.Error as e:
        logger.exception(f"SQLite ошибка при инициализации: {e}")
        return False
    except Exception as e:
        logger.exception(f"Неожиданная ошибка при инициализации: {e}")
        return False

class Database:

    @staticmethod
    def get_chat_ids_for_group(group_name: str) -> list[int]:
        with get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute(
                """
                SELECT mg.max_id
                FROM max_groups mg
                JOIN groups g ON mg.group_id = g.id
                WHERE g.group_name = ?
                """,
                (group_name,),
            )
            return [row["max_id"] for row in cursor.fetchall()]

    @staticmethod
    def is_key_allowed_for_group(api_key: str, group_name: str) -> bool:
        with get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute(
                """
                SELECT 1
                FROM group_api_keys gak
                JOIN keys k ON gak.key_id = k.id
                JOIN groups g ON gak.group_id = g.id
                WHERE k.api_key = ? AND g.group_name = ?
                """,
                (api_key, group_name),
            )
            return cursor.fetchone() is not None

    @staticmethod
    def add_group(group_name: str) -> int:
        with get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute(
                "INSERT INTO groups (group_name) VALUES (?)",
                (group_name,)
            )
            conn.commit()
            return cursor.lastrowid

    @staticmethod
    def create_api_key() -> str:
        raw = f"{time.time()}"
        api_key = hashlib.sha256(raw.encode()).hexdigest()

        with get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute(
                "INSERT INTO keys (api_key) VALUES (?)",
                (api_key,)
            )
            conn.commit()
        return api_key

    @staticmethod
    def link_group_to_max_chat(group_id: int, max_chat_id: int) -> None:
        with get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute(
                """
                INSERT INTO max_groups (max_id, group_id)
                VALUES (?, ?)
                """,
                (max_chat_id, group_id)
            )
            conn.commit()

    @staticmethod
    def link_key_to_group(api_key: str, group_name: str) -> None:
        with get_connection() as conn:
            cursor = conn.cursor()

            cursor.execute("SELECT id FROM keys WHERE api_key = ?", (api_key,))
            key_row = cursor.fetchone()
            if not key_row:
                raise ValueError("API key not found")

            cursor.execute("SELECT id FROM groups WHERE group_name = ?", (group_name,))
            group_row = cursor.fetchone()
            if not group_row:
                raise ValueError("Group not found")

            cursor.execute(
                """
                INSERT INTO group_api_keys (key_id, group_id)
                VALUES (?, ?)
                """,
                (key_row["id"], group_row["id"])
            )
            conn.commit()
