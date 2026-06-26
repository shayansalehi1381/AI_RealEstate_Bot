"""
مدیریت دیتابیس SQLite — ذخیره و بازیابی اطلاعات املاک.
تمام کوئری‌ها با پارامتر (parameterized) برای جلوگیری از SQL injection.
"""

import sqlite3
from typing import Optional

from config import DATABASE_PATH


def get_connection() -> sqlite3.Connection:
    """اتصال به دیتابیس SQLite را برمی‌گرداند."""
    conn = sqlite3.connect(DATABASE_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_database() -> None:
    """جدول properties را در صورت نبودن ایجاد می‌کند."""
    with get_connection() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS properties (
                id       INTEGER PRIMARY KEY AUTOINCREMENT,
                title    TEXT    NOT NULL,
                price    REAL    NOT NULL,
                area     REAL,
                location TEXT,
                rooms    INTEGER,
                link     TEXT    NOT NULL UNIQUE
            )
            """
        )
        conn.commit()


def is_duplicate(link: str) -> bool:
    """
    بررسی می‌کند که ملک با این لینک قبلاً ذخیره شده باشد.

    Args:
        link: آدرس URL آگهی ملک

    Returns:
        True اگر ملک تکراری باشد، در غیر این صورت False
    """
    with get_connection() as conn:
        row = conn.execute(
            "SELECT 1 FROM properties WHERE link = ? LIMIT 1",
            (link,),
        ).fetchone()
        return row is not None


def save_property(
    title: str,
    price: float,
    area: Optional[float],
    location: Optional[str],
    rooms: Optional[int],
    link: str,
) -> Optional[int]:
    """
    یک ملک جدید را در دیتابیس ذخیره می‌کند.

    Args:
        title:    عنوان آگهی
        price:    قیمت (تومان یا واحد مورد نظر)
        area:     متراژ (متر مربع)
        location: محله یا منطقه
        rooms:    تعداد اتاق
        link:     لینک آگهی (کلید یکتا برای تشخیص تکراری)

    Returns:
        شناسه (id) ملک ذخیره‌شده، یا None اگر ملک تکراری باشد
    """
    if is_duplicate(link):
        return None

    with get_connection() as conn:
        cursor = conn.execute(
            """
            INSERT INTO properties (title, price, area, location, rooms, link)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (title, price, area, location, rooms, link),
        )
        conn.commit()
        return cursor.lastrowid


# ایجاد خودکار جدول هنگام import ماژول
init_database()
