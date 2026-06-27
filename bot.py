"""
منطق ربات تلگرام — خوش‌آمدگویی، منوی دکمه‌های شیشه‌ای و ارسال آلارم ملک جدید به همراه تحلیل هوش مصنوعی.
بر اساس python-telegram-bot با async/await پیاده‌سازی شده است.
"""

import logging
import json
import re
from typing import Optional, Union
from telegram.request import HTTPXRequest
from config import ADMIN_CHAT_ID, TELEGRAM_BOT_TOKEN, NEIGHBORHOOD_AVERAGES, PROXY_URL
from telegram import Bot, InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    ConversationHandler,
    MessageHandler,
    filters,
)

from config import PROXY_URL, ADMIN_CHAT_ID, TELEGRAM_BOT_TOKEN, NEIGHBORHOOD_AVERAGES
from database import (
    get_latest_properties,
    get_total_properties_count,
    get_user_filters,
    save_user_filters,
)

# وضعیت‌های گفتگوی تنظیمات فیلتر
SELECTING_SETTING, TYPING_BUDGET, TYPING_SIZE = range(3)

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO,
)
logger = logging.getLogger(__name__)

WELCOME_MESSAGE = (
    "🏠 <b>سلام! به ربات هوشمند املاک خوش آمدید.</b>\n\n"
    "این ربات آگهی‌های جدید را رصد می‌کند و به محض پیدا شدن ملک مناسب و اکازیون، "
    "پس از تحلیل هوش مصنوعی، برای شما پیام آلارم ارسال می‌کند.\n\n"
    "از منوی زیر برای تعامل با ربات استفاده کنید:"
)


async def start_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """دستور /start — نمایش منوی دکمه‌های شیشه‌ای."""
    chat_id = update.effective_chat.id
    
    # ساخت دکمه‌های شیشه‌ای
    keyboard = [
        [
            InlineKeyboardButton("🔍 مشاهده آخرین ملک‌های اکازیون", callback_data="view_latest"),
        ],
        [
            InlineKeyboardButton("⚙️ تنظیم فیلترهای من", callback_data="manage_filters"),
        ],
        [
            InlineKeyboardButton("📊 وضعیت سیستم", callback_data="system_status"),
            InlineKeyboardButton("⚙️ تنظیمات", callback_data="settings"),
        ]
    ]
    reply_markup = InlineKeyboardMarkup(keyboard)

    text = (
        f"{WELCOME_MESSAGE}\n\n"
        f"🆔 Chat ID شما: <code>{chat_id}</code>\n"
        "این مقدار را در config.py برای ADMIN_CHAT_ID قرار دهید."
    )
    
    await update.message.reply_text(text, parse_mode="HTML", reply_markup=reply_markup)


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
    ai_analysis: Optional[dict] = None,
) -> str:
    """متن پیام آلارم ملک جدید به همراه بخش تحلیل هوش مصنوعی را می‌سازد."""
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

    if ai_analysis:
        lines.append("")
        lines.append("🤖 <b>تحلیل هوش مصنوعی جمینای:</b>")
        lines.append(f"🚨 فوریت فروش: {ai_analysis.get('is_urgent', 'نامشخص')}")
        
        positives = ai_analysis.get('positives', [])
        if positives:
            lines.append("🟢 نکات مثبت:")
            for pos in positives:
                lines.append(f"  • {pos}")
                
        negatives = ai_analysis.get('negatives', [])
        if negatives:
            lines.append("🔴 نکات منفی:")
            for neg in negatives:
                lines.append(f"  • {neg}")
                
        score = ai_analysis.get('score', 0)
        lines.append(f"⭐️ امتیاز ارزش خرید: <b>{score}/10</b>")

    return "\n".join(lines)

async def send_property_alert(
    title: str,
    price: float,
    area: Optional[float],
    location: Optional[str],
    rooms: Optional[int],
    link: str,
    chat_id: Optional[Union[int, str]] = None,
    ai_analysis: Optional[dict] = None,
) -> bool:
    """
    به محض پیدا شدن ملک جدید، پیام آلارم به همراه تحلیل AI را به Chat ID مدیر ارسال می‌کند.

    Args:
        title, price, area, location, rooms, link: اطلاعات ملک
        chat_id: Chat ID مقصد (پیش‌فرض: ADMIN_CHAT_ID از config)
        ai_analysis: خروجی تحلیل هوش مصنوعی جمینای

    Returns:
        True در صورت ارسال موفق، False در غیر این صورت
    """
    target_chat_id = chat_id or ADMIN_CHAT_ID
    if not target_chat_id:
        logger.warning("ADMIN_CHAT_ID تنظیم نشده — آلارم ارسال نشد.")
        return False

    message = _build_alert_message(title, price, area, location, rooms, link, ai_analysis=ai_analysis)

    try:
        # ایجاد تنظیمات پروکسی برای اتصال امن به تلگرام
        req = HTTPXRequest(proxy=PROXY_URL)
        bot = Bot(token=TELEGRAM_BOT_TOKEN, request=req)
        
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

async def menu_callback_handler(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """پاسخ به کلیک روی دکمه‌های شیشه‌ای منو (یکپارچه‌سازی و رفع تداخل)."""
    query = update.callback_query
    await query.answer()

    if query.data == "view_latest":
        latest_props = get_latest_properties(limit=5)
        
        if not latest_props:
            await query.message.reply_text("❌ در حال حاضر هیچ ملکی در دیتابیس ثبت نشده است.")
            return

        await query.message.reply_text("🔍 <b>۵ ملک آخر اکازیون ثبت‌شده:</b>", parse_mode="HTML")
        for prop in latest_props:
            # دسترسی ایمن با استفاده از نام ستون‌ها در شیء Row دیتابیس
            title = prop["title"]
            price = prop["price"]
            area = prop["area"]
            location = prop["location"]
            rooms = prop["rooms"]
            link = prop["link"]
            
            ai_analysis_str = prop["ai_analysis"] if "ai_analysis" in prop.keys() else None
            ai_analysis = None
            if ai_analysis_str:
                try:
                    ai_analysis = json.loads(ai_analysis_str)
                except Exception as e:
                    logger.error("خطا در پارس جی‌سون تحلیل هوش مصنوعی: %s", e)

            message = _build_alert_message(
                title=title,
                price=price,
                area=area,
                location=location,
                rooms=rooms,
                link=link,
                ai_analysis=ai_analysis,
            )
            await query.message.reply_text(message, parse_mode="HTML")

    elif query.data == "system_status":
        total_count = get_total_properties_count()
        text = (
            "📊 <b>وضعیت سیستم:</b>\n\n"
            f"🏠 تعداد کل ملک‌های اکازیون ذخیره شده در دیتابیس: <code>{total_count}</code>\n"
            "🟢 وضعیت اسکرپر: آماده به کار\n"
            "🟢 وضعیت ربات: فعال و در حال رصد"
        )
        await query.message.reply_text(text, parse_mode="HTML")

    elif query.data == "settings":
        text = (
            "⚙️ <b>تنظیمات سیستم:</b>\n\n"
            "تنظیمات فعلی در فایل <code>config.py</code> پیکربندی شده‌اند:\n"
            f"• شناسه چت ادمین: <code>{ADMIN_CHAT_ID}</code>\n"
            "• فیلتر اکازیون: ۱۰٪ زیر قیمت میانگین محله\n\n"
            "امکان تغییر پویای تنظیمات از این بخش در فازهای بعدی فعال خواهد شد."
        )
        await query.message.reply_text(text, parse_mode="HTML")


def persian_to_english_digits(text: str) -> str:
    """اعداد فارسی و عربی را به اعداد انگلیسی تبدیل می‌کند."""
    persian_digits = "۰۱۲۳۴۵۶۷۸۹"
    arabic_digits = "٠١٢٣٤٥٦٧٨٩"
    english_digits = "0123456789"
    translation_table = str.maketrans(
        persian_digits + arabic_digits,
        english_digits + english_digits
    )
    return text.translate(translation_table)


def parse_budget_text(text: str) -> Optional[float]:
    """پارس بودجه ارسالی کاربر و تبدیل به عدد به تومان."""
    cleaned = text.strip().replace(",", "").replace("،", "")
    if cleaned == "0" or "حذف" in cleaned or "لغو" in cleaned or "انصراف" in cleaned:
        return 0.0  # برای حذف فیلتر
        
    cleaned = persian_to_english_digits(cleaned)
    
    # الگوهای میلیارد و میلیون
    milliard_match = re.search(r"([\d.]+)\s*(میلیارد|ملیارد)", cleaned)
    million_match = re.search(r"([\d.]+)\s*(میلیون|ملیون)", cleaned)
    
    try:
        if milliard_match:
            num = float(milliard_match.group(1))
            return num * 1_000_000_000
        elif million_match:
            num = float(million_match.group(1))
            return num * 1_000_000
        else:
            digits_only = re.search(r"[\d.]+", cleaned)
            if digits_only:
                return float(digits_only.group())
    except Exception:
        pass
    return None


def parse_size_text(text: str) -> Optional[float]:
    """پارس متراژ ارسالی کاربر."""
    cleaned = text.strip().replace(",", "").replace("،", "")
    if cleaned == "0" or "حذف" in cleaned or "لغو" in cleaned or "انصراف" in cleaned:
        return 0.0  # برای حذف فیلتر
        
    cleaned = persian_to_english_digits(cleaned)
    
    try:
        digits_only = re.search(r"[\d.]+", cleaned)
        if digits_only:
            return float(digits_only.group())
    except Exception:
        pass
    return None


def _build_districts_keyboard(user_filters: dict) -> InlineKeyboardMarkup:
    selected = set(user_filters.get("selected_districts", []))
    keyboard = []
    districts = list(NEIGHBORHOOD_AVERAGES.keys())
    
    # جدول محله‌ها در قالب دو ستون
    row = []
    for dist in districts:
        status = "✅" if dist in selected else "❌"
        button = InlineKeyboardButton(f"{status} {dist}", callback_data=f"toggle_dist_{dist}")
        row.append(button)
        if len(row) == 2:
            keyboard.append(row)
            row = []
    if row:
        keyboard.append(row)
        
    keyboard.append([
        InlineKeyboardButton("🟢 فعال کردن همه", callback_data="dist_select_all"),
        InlineKeyboardButton("🔴 غیرفعال کردن همه", callback_data="dist_deselect_all")
    ])
    keyboard.append([
        InlineKeyboardButton("🔙 بازگشت", callback_data="dist_back")
    ])
    return InlineKeyboardMarkup(keyboard)


def _build_filters_keyboard(user_filters: dict) -> InlineKeyboardMarkup:
    keyboard = [
        [
            InlineKeyboardButton("💰 تنظیم سقف بودجه", callback_data="set_budget"),
            InlineKeyboardButton("📐 تنظیم حداقل متراژ", callback_data="set_size")
        ],
        [
            InlineKeyboardButton("📍 مدیریت محله‌ها", callback_data="manage_districts_list")
        ],
        [
            InlineKeyboardButton("🔙 بازگشت به منوی اصلی", callback_data="back_to_main")
        ]
    ]
    return InlineKeyboardMarkup(keyboard)


def _build_filters_status_text(user_filters: dict) -> str:
    max_budget = user_filters.get("max_budget")
    min_size = user_filters.get("min_size")
    selected_districts = user_filters.get("selected_districts", [])
    total_districts = len(NEIGHBORHOOD_AVERAGES)
    
    budget_str = f"{max_budget:,.0f} تومان" if max_budget else "بدون محدودیت"
    size_str = f"{min_size:g} متر مربع" if min_size else "بدون محدودیت"
    dist_str = f"{len(selected_districts)} محله فعال از {total_districts}"
    
    text = (
        "⚙️ <b>منوی تنظیمات فیلترهای خرید شما:</b>\n\n"
        f"💰 <b>سقف بودجه:</b> <code>{budget_str}</code>\n"
        f"📐 <b>حداقل متراژ:</b> <code>{size_str}</code>\n"
        f"📍 <b>وضعیت محله‌ها:</b> <code>{dist_str}</code>\n\n"
        "یکی از گزینه‌های زیر را برای ویرایش فیلترها انتخاب کنید:"
    )
    return text


async def manage_filters_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """شروع گفتگوی تنظیمات فیلتر و نمایش منوی اصلی تنظیمات."""
    query = update.callback_query
    await query.answer()
    
    user_id = update.effective_user.id
    user_filters = get_user_filters(user_id)
    
    text = _build_filters_status_text(user_filters)
    reply_markup = _build_filters_keyboard(user_filters)
    
    await query.message.edit_text(text, parse_mode="HTML", reply_markup=reply_markup)
    return SELECTING_SETTING


async def set_budget_prompt(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """درخواست وارد کردن سقف بودجه."""
    query = update.callback_query
    await query.answer()
    
    keyboard = [[InlineKeyboardButton("❌ انصراف", callback_data="dist_back")]]
    reply_markup = InlineKeyboardMarkup(keyboard)
    
    await query.message.edit_text(
        "💰 <b>تنظیم سقف بودجه:</b>\n\n"
        "لطفاً سقف بودجه مدنظر خود را به <b>تومان</b> وارد کنید.\n"
        "مثال: <code>5500000000</code> یا <code>5.5 میلیارد</code> یا <code>5.5 میلیارد تومان</code>\n"
        "جهت <b>حذف فیلتر بودجه</b>، عدد <code>0</code> یا عبارت <code>حذف</code> را ارسال کنید.",
        parse_mode="HTML",
        reply_markup=reply_markup
    )
    return TYPING_BUDGET


async def save_budget_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """دریافت، پارس و ذخیره سقف بودجه وارد شده."""
    text = update.message.text
    user_id = update.effective_user.id
    
    if text.strip() in ["انصراف", "لغو", "cancel"]:
        user_filters = get_user_filters(user_id)
        reply_markup = _build_filters_keyboard(user_filters)
        await update.message.reply_text(
            _build_filters_status_text(user_filters),
            parse_mode="HTML",
            reply_markup=reply_markup
        )
        return SELECTING_SETTING

    budget = parse_budget_text(text)
    if budget is None:
        keyboard = [[InlineKeyboardButton("❌ انصراف", callback_data="dist_back")]]
        reply_markup = InlineKeyboardMarkup(keyboard)
        await update.message.reply_text(
            "❌ فرمت وارد شده صحیح نیست. لطفاً مجدداً تلاش کنید یا دکمه انصراف را بزنید:",
            reply_markup=reply_markup
        )
        return TYPING_BUDGET
        
    user_filters = get_user_filters(user_id)
    max_budget = None if budget == 0 else budget
    save_user_filters(
        user_id=user_id,
        max_budget=max_budget,
        min_size=user_filters.get("min_size"),
        selected_districts=user_filters.get("selected_districts")
    )
    
    status_msg = "فیلتر سقف بودجه با موفقیت حذف شد." if budget == 0 else f"سقف بودجه به {budget:,.0f} تومان تغییر یافت."
    await update.message.reply_text(f"✅ {status_msg}")
    
    updated_filters = get_user_filters(user_id)
    reply_markup = _build_filters_keyboard(updated_filters)
    await update.message.reply_text(
        _build_filters_status_text(updated_filters),
        parse_mode="HTML",
        reply_markup=reply_markup
    )
    return SELECTING_SETTING


async def set_size_prompt(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """درخواست وارد کردن حداقل متراژ."""
    query = update.callback_query
    await query.answer()
    
    keyboard = [[InlineKeyboardButton("❌ انصراف", callback_data="dist_back")]]
    reply_markup = InlineKeyboardMarkup(keyboard)
    
    await query.message.edit_text(
        "📐 <b>تنظیم حداقل متراژ:</b>\n\n"
        "لطفاً حداقل متراژ مدنظر خود را به <b>متر مربع</b> وارد کنید.\n"
        "مثال: <code>80</code> یا <code>120</code>\n"
        "جهت <b>حذف فیلتر متراژ</b>، عدد <code>0</code> یا عبارت <code>حذف</code> را ارسال کنید.",
        parse_mode="HTML",
        reply_markup=reply_markup
    )
    return TYPING_SIZE


async def save_size_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """دریافت، پارس و ذخیره حداقل متراژ وارد شده."""
    text = update.message.text
    user_id = update.effective_user.id
    
    if text.strip() in ["انصراف", "لغو", "cancel"]:
        user_filters = get_user_filters(user_id)
        reply_markup = _build_filters_keyboard(user_filters)
        await update.message.reply_text(
            _build_filters_status_text(user_filters),
            parse_mode="HTML",
            reply_markup=reply_markup
        )
        return SELECTING_SETTING

    size = parse_size_text(text)
    if size is None:
        keyboard = [[InlineKeyboardButton("❌ انصراف", callback_data="dist_back")]]
        reply_markup = InlineKeyboardMarkup(keyboard)
        await update.message.reply_text(
            "❌ فرمت وارد شده صحیح نیست. لطفاً یک عدد معتبر ارسال کنید یا دکمه انصراف را بزنید:",
            reply_markup=reply_markup
        )
        return TYPING_SIZE
        
    user_filters = get_user_filters(user_id)
    min_size = None if size == 0 else size
    save_user_filters(
        user_id=user_id,
        max_budget=user_filters.get("max_budget"),
        min_size=min_size,
        selected_districts=user_filters.get("selected_districts")
    )
    
    status_msg = "فیلتر حداقل متراژ با موفقیت حذف شد." if size == 0 else f"حداقل متراژ به {size:g} متر مربع تغییر یافت."
    await update.message.reply_text(f"✅ {status_msg}")
    
    updated_filters = get_user_filters(user_id)
    reply_markup = _build_filters_keyboard(updated_filters)
    await update.message.reply_text(
        _build_filters_status_text(updated_filters),
        parse_mode="HTML",
        reply_markup=reply_markup
    )
    return SELECTING_SETTING


async def manage_districts_list_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """نمایش لیست محله‌ها برای مدیریت تکی."""
    query = update.callback_query
    await query.answer()
    
    user_id = update.effective_user.id
    user_filters = get_user_filters(user_id)
    
    reply_markup = _build_districts_keyboard(user_filters)
    await query.message.edit_text(
        "📍 <b>مدیریت محله‌های خرید:</b>\n\n"
        "بر روی هر محله کلیک کنید تا وضعیت آن تغییر کند:\n"
        "✅ = فعال (آلارم ارسال می‌شود)\n"
        "❌ = غیرفعال (آلارم ارسال نمی‌شود)",
        parse_mode="HTML",
        reply_markup=reply_markup
    )
    return SELECTING_SETTING


async def toggle_district_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """فعال یا غیرفعال کردن یک محله به صورت تکی."""
    query = update.callback_query
    await query.answer()
    
    district_name = query.data.replace("toggle_dist_", "")
    user_id = update.effective_user.id
    user_filters = get_user_filters(user_id)
    
    selected_districts = user_filters.get("selected_districts", [])
    if district_name in selected_districts:
        selected_districts.remove(district_name)
    else:
        selected_districts.append(district_name)
        
    save_user_filters(
        user_id=user_id,
        max_budget=user_filters.get("max_budget"),
        min_size=user_filters.get("min_size"),
        selected_districts=selected_districts
    )
    
    reply_markup = _build_districts_keyboard(user_filters)
    await query.message.edit_reply_markup(reply_markup=reply_markup)
    return SELECTING_SETTING


async def districts_select_all_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """فعال کردن همه محله‌ها."""
    query = update.callback_query
    await query.answer()
    
    user_id = update.effective_user.id
    user_filters = get_user_filters(user_id)
    
    all_districts = list(NEIGHBORHOOD_AVERAGES.keys())
    save_user_filters(
        user_id=user_id,
        max_budget=user_filters.get("max_budget"),
        min_size=user_filters.get("min_size"),
        selected_districts=all_districts
    )
    
    user_filters["selected_districts"] = all_districts
    reply_markup = _build_districts_keyboard(user_filters)
    await query.message.edit_reply_markup(reply_markup=reply_markup)
    return SELECTING_SETTING


async def districts_deselect_all_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """غیرفعال کردن همه محله‌ها."""
    query = update.callback_query
    await query.answer()
    
    user_id = update.effective_user.id
    user_filters = get_user_filters(user_id)
    
    save_user_filters(
        user_id=user_id,
        max_budget=user_filters.get("max_budget"),
        min_size=user_filters.get("min_size"),
        selected_districts=[]
    )
    
    user_filters["selected_districts"] = []
    reply_markup = _build_districts_keyboard(user_filters)
    await query.message.edit_reply_markup(reply_markup=reply_markup)
    return SELECTING_SETTING


async def districts_back_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """بازگشت از لیست محله‌ها به منوی اصلی تنظیمات فیلتر."""
    query = update.callback_query
    await query.answer()
    
    user_id = update.effective_user.id
    user_filters = get_user_filters(user_id)
    
    text = _build_filters_status_text(user_filters)
    reply_markup = _build_filters_keyboard(user_filters)
    
    await query.message.edit_text(text, parse_mode="HTML", reply_markup=reply_markup)
    return SELECTING_SETTING


async def back_to_main_menu_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """بازگشت به منوی اصلی ربات و اتمام گفتگوی تنظیمات."""
    query = update.callback_query
    await query.answer()
    
    keyboard = [
        [
            InlineKeyboardButton("🔍 مشاهده آخرین ملک‌های اکازیون", callback_data="view_latest"),
        ],
        [
            InlineKeyboardButton("⚙️ تنظیم فیلترهای من", callback_data="manage_filters"),
        ],
        [
            InlineKeyboardButton("📊 وضعیت سیستم", callback_data="system_status"),
            InlineKeyboardButton("⚙️ تنظیمات", callback_data="settings"),
        ]
    ]
    reply_markup = InlineKeyboardMarkup(keyboard)

    chat_id = update.effective_chat.id
    text = (
        f"{WELCOME_MESSAGE}\n\n"
        f"🆔 Chat ID شما: <code>{chat_id}</code>\n"
        "این مقدار را در config.py برای ADMIN_CHAT_ID قرار دهید."
    )
    
    await query.message.edit_text(text, parse_mode="HTML", reply_markup=reply_markup)
    return ConversationHandler.END


def main() -> None:
    """اجرای ربات با polling."""
    
    # تنظیم همه تایم‌اوت‌ها به صورت یکجا داخل آبجکت ریکوئست
    req = HTTPXRequest(
        proxy=PROXY_URL,
        connect_timeout=60.0,  # افزایش زمان اتصال اولیه برای شبکه تور
        read_timeout=60.0,     # افزایش زمان خواندن داده‌ها برای شبکه تور
        write_timeout=60.0
    )
    
    # ساخت اپلیکیشن بدون متد pool_timeout که خطا می‌داد
    application = (
        Application.builder()
        .token(TELEGRAM_BOT_TOKEN)
        .request(req)
        .get_updates_request(req)  # اعمال همان تنظیمات صبورانه برای دریافت پیام‌ها
        .build()
    )
    
    # بقیه کدهای تابع main (مثل add_handlerها) دست‌نخورده باقی بمانند...
    
    # بقیه کدهای ربات...

    # ثبت هندلرهای دستورات و دکمه‌ها (فقط یک هندلر برای CallbackQueryHandler جهت جلوگیری از تداخل)
    application.add_handler(CommandHandler("start", start_command))
    
    # هندلر گفتگوی تنظیم فیلترها (باید قبل از CallbackQueryHandler عمومی ثبت شود)
    filters_conv = ConversationHandler(
        entry_points=[
            CallbackQueryHandler(manage_filters_start, pattern="^manage_filters$")
        ],
        states={
            SELECTING_SETTING: [
                CallbackQueryHandler(set_budget_prompt, pattern="^set_budget$"),
                CallbackQueryHandler(set_size_prompt, pattern="^set_size$"),
                CallbackQueryHandler(manage_districts_list_callback, pattern="^manage_districts_list$"),
                CallbackQueryHandler(toggle_district_callback, pattern="^toggle_dist_"),
                CallbackQueryHandler(districts_select_all_callback, pattern="^dist_select_all$"),
                CallbackQueryHandler(districts_deselect_all_callback, pattern="^dist_deselect_all$"),
                CallbackQueryHandler(districts_back_callback, pattern="^dist_back$"),
                CallbackQueryHandler(back_to_main_menu_callback, pattern="^back_to_main$"),
            ],
            TYPING_BUDGET: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, save_budget_callback)
            ],
            TYPING_SIZE: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, save_size_callback)
            ],
        },
        fallbacks=[
            CallbackQueryHandler(back_to_main_menu_callback, pattern="^back_to_main$"),
            CommandHandler("cancel", back_to_main_menu_callback),
        ]
    )
    application.add_handler(filters_conv)
    application.add_handler(CallbackQueryHandler(menu_callback_handler))
    
    logger.info("ربات در حال اجرا است...")
    application.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
