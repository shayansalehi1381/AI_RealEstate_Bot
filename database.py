"""
مدیریت دیتابیس SQLite — ذخیره و بازیابی اطلاعات املاک.
تمام کوئری‌ها با پارامتر (parameterized) برای جلوگیری از SQL injection.
"""

import sqlite3
import json
from typing import List, Optional

from config import DATABASE_PATH


def get_connection() -> sqlite3.Connection:
    """اتصال به دیتابیس SQLite را برمی‌گرداند."""
    conn = sqlite3.connect(DATABASE_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_database() -> None:
    """جدول properties و user_filters را در صورت نبودن ایجاد می‌کند."""
    with get_connection() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS properties (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                title       TEXT    NOT NULL,
                price       REAL    NOT NULL,
                area        REAL,
                location    TEXT,
                rooms       INTEGER,
                link        TEXT    NOT NULL UNIQUE,
                ai_analysis TEXT
            )
            """
        )
        try:
            conn.execute("ALTER TABLE properties ADD COLUMN ai_analysis TEXT")
        except sqlite3.OperationalError:
            # ستون از قبل وجود دارد
            pass
            
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS user_filters (
                user_id             INTEGER PRIMARY KEY,
                max_budget          REAL,
                min_size            REAL,
                selected_districts  TEXT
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


def update_property_ai_analysis(property_id: int, ai_analysis: str) -> None:
    """تحلیل هوش مصنوعی را برای ملک مشخص‌شده آپدیت می‌کند."""
    with get_connection() as conn:
        conn.execute(
            "UPDATE properties SET ai_analysis = ? WHERE id = ?",
            (ai_analysis, property_id)
        )
        conn.commit()


def get_user_filters(user_id: int) -> dict:
    """فیلترهای کاربر مشخص‌شده را برمی‌گرداند. در صورت نبودن، مقادیر پیش‌فرض ایجاد می‌کند."""
    with get_connection() as conn:
        row = conn.execute(
            "SELECT max_budget, min_size, selected_districts FROM user_filters WHERE user_id = ?",
            (user_id,)
        ).fetchone()
        if row:
            return {
                "max_budget": row["max_budget"],
                "min_size": row["min_size"],
                "selected_districts": json.loads(row["selected_districts"]) if row["selected_districts"] else []
            }
        
        # مقداردهی اولیه با مقادیر پیش‌فرض (بودجه و متراژ بدون محدودیت، همه محله‌ها فعال)
        from config import NEIGHBORHOOD_AVERAGES
        default_districts = list(NEIGHBORHOOD_AVERAGES.keys())
        default_filters = {
            "max_budget": None,
            "min_size": None,
            "selected_districts": default_districts
        }
        conn.execute(
            "INSERT INTO user_filters (user_id, max_budget, min_size, selected_districts) VALUES (?, ?, ?, ?)",
            (user_id, None, None, json.dumps(default_districts, ensure_ascii=False))
        )
        conn.commit()
        return default_filters


def save_user_filters(
    user_id: int,
    max_budget: Optional[float],
    min_size: Optional[float],
    selected_districts: List[str]
) -> None:
    """فیلترهای کاربر مشخص‌شده را در دیتابیس بروزرسانی یا ثبت می‌کند."""
    with get_connection() as conn:
        row = conn.execute("SELECT 1 FROM user_filters WHERE user_id = ?", (user_id,)).fetchone()
        selected_districts_str = json.dumps(selected_districts, ensure_ascii=False)
        if row:
            conn.execute(
                "UPDATE user_filters SET max_budget = ?, min_size = ?, selected_districts = ? WHERE user_id = ?",
                (max_budget, min_size, selected_districts_str, user_id)
            )
        else:
            conn.execute(
                "INSERT INTO user_filters (user_id, max_budget, min_size, selected_districts) VALUES (?, ?, ?, ?)",
                (user_id, max_budget, min_size, selected_districts_str)
            )
        conn.commit()


def get_latest_properties(limit: int = 5) -> List[sqlite3.Row]:
    """
    آخرین املاک اکازیون ثبت‌شده در دیتابیس را برمی‌گرداند.

    Args:
        limit: تعداد املاکی که باید بازگردانده شوند

    Returns:
        لیستی از ردیف‌های دیتابیس
    """
    with get_connection() as conn:
        rows = conn.execute(
            "SELECT title, price, area, location, rooms, link, ai_analysis FROM properties ORDER BY id DESC LIMIT ?",
            (limit,),
        ).fetchall()
        return list(rows)


def get_total_properties_count() -> int:
    """تعداد کل املاک ذخیره شده در دیتابیس را برمی‌گرداند."""
    with get_connection() as conn:
        row = conn.execute("SELECT COUNT(*) FROM properties").fetchone()
        return row[0] if row else 0


# ایجاد خودکار جدول هنگام import ماژول
init_database()
