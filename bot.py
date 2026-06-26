"""
منطق ربات تلگرام — خوش‌آمدگویی و ارسال آلارم ملک جدید.
بر اساس python-telegram-bot با async/await پیاده‌سازی شده است.
"""

import logging
from typing import Optional, Union

from telegram import Bot, Update
from telegram.ext import Application, CommandHandler, ContextTypes

from config import ADMIN_CHAT_ID, TELEGRAM_BOT_TOKEN

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO,
)
logger = logging.getLogger(__name__)

WELCOME_MESSAGE = (
    "🏠 سلام! به ربات هوشمند املاک خوش آمدید.\n\n"
    "این ربات آگهی‌های جدید را رصد می‌کند و به محض پیدا شدن ملک مناسب، "
    "برای شما پیام آلارم ارسال می‌کند.\n\n"
    "دستورات:\n"
    "• /start — نمایش این پیام"
)


async def start_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """دستور /start — پیام خوش‌آمدگویی فارسی."""
    chat_id = update.effective_chat.id
    text = (
        f"{WELCOME_MESSAGE}\n\n"
        f"🆔 Chat ID شما: <code>{chat_id}</code>\n"
        "این مقدار را در config.py برای ADMIN_CHAT_ID قرار دهید."
    )
    await update.message.reply_text(text, parse_mode="HTML")


def _format_price(price: float) -> str:
    """قیمت را با جداکننده هزارگان فرمت می‌کند."""
    return f"{price:,.0f}"


def _build_alert_message(
    title: str,
    price: float,
    area: Optional[float],
    location: Optional[str],
    rooms: Optional[int],
    link: str,
) -> str:
    """متن پیام آلارم ملک جدید را می‌سازد."""
    lines = [
        "🔔 <b>ملک جدید پیدا شد!</b>",
        "",
        f"📌 <b>{title}</b>",
        f"💰 قیمت: {_format_price(price)} تومان",
    ]
    if area is not None:
        lines.append(f"📐 متراژ: {area:g} متر")
    if location:
        lines.append(f"📍 محله: {location}")
    if rooms is not None:
        lines.append(f"🛏 اتاق: {rooms}")
    lines.append(f'🔗 <a href="{link}">مشاهده آگهی</a>')
    return "\n".join(lines)


async def send_property_alert(
    title: str,
    price: float,
    area: Optional[float],
    location: Optional[str],
    rooms: Optional[int],
    link: str,
    chat_id: Optional[Union[int, str]] = None,
) -> bool:
    """
    به محض پیدا شدن ملک جدید، پیام آلارم به Chat ID مدیر ارسال می‌کند.

    Args:
        title, price, area, location, rooms, link: اطلاعات ملک
        chat_id: Chat ID مقصد (پیش‌فرض: ADMIN_CHAT_ID از config)

    Returns:
        True در صورت ارسال موفق، False در غیر این صورت
    """
    target_chat_id = chat_id or ADMIN_CHAT_ID
    if not target_chat_id:
        logger.warning("ADMIN_CHAT_ID تنظیم نشده — آلارم ارسال نشد.")
        return False

    message = _build_alert_message(title, price, area, location, rooms, link)

    try:
        bot = Bot(token=TELEGRAM_BOT_TOKEN)
        await bot.send_message(
            chat_id=int(target_chat_id),
            text=message,
            parse_mode="HTML",
            disable_web_page_preview=False,
        )
        logger.info("آلارم ملک جدید به chat_id=%s ارسال شد.", target_chat_id)
        return True
    except Exception as exc:
        logger.error("خطا در ارسال آلارم: %s", exc)
        return False


def main() -> None:
    """اجرای ربات با polling."""
    application = (
        Application.builder()
        .token(TELEGRAM_BOT_TOKEN)
        .build()
    )
    application.add_handler(CommandHandler("start", start_command))
    logger.info("ربات در حال اجرا است...")
    application.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
