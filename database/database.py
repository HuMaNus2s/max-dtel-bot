import sqlite3
import os
from contextlib import contextmanager
import logging
import time
import hashlib

logger = logging.getLogger(__name__)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, "dtel_database.db")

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
    """Контекстный менеджер для соединения с БД"""
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
    finally:
        conn.close()


def check_db_status() -> bool:
    """
    Проверяет наличие БД и таблиц.
    При отсутствии автоматически создаёт их.
    """
    db_exists = os.path.exists(DB_PATH)

    try:
        with get_connection() as conn:
            cursor = conn.cursor()

            if not db_exists:
                logger.warning("Database not found. Creating new database...")

            cursor.execute("PRAGMA foreign_keys = ON;")

            for sql in CREATE_TABLES_SQL:
                cursor.execute(sql)

            conn.commit()

            logger.info("Database initialized and ready")
            return True

    except sqlite3.Error as e:
        logger.exception(f"SQLite error during DB init: {e}")
        return False
    except Exception as e:
        logger.exception(f"Unexpected error during DB init: {e}")
        return False

class Database:

    @staticmethod
    def get_chat_ids_for_group(group_name: str) -> list[int]:
        """
        Возвращает все max_chat_id для данной мнемонической группы
        """
        with get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute(
                """
                SELECT mg.max_id
                FROM max_groups mg
                JOIN groups g ON mg.group_id = g.id
                WHERE g.group_name = ?
                """,
                (group_name,)
            )
            return [row["max_id"] for row in cursor.fetchall()]

    @staticmethod
    def is_key_allowed_for_group(api_key: str, group_name: str) -> bool:
        """
        Проверяет, имеет ли ключ доступ к указанной группе
        """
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
                (api_key, group_name)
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
