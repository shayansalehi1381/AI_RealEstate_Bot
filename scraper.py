"""
ماژول اسکرپر پیشرفته و تحلیل قیمت املاک از طریق API دیوار.
"""

import asyncio
import logging
import random
import re
import time
import json
from dataclasses import dataclass
from typing import Any, Dict, List, Optional

import requests
from bs4 import BeautifulSoup

from ai_analyzer import analyze_property_details
from bot import send_property_alert
from database import save_property, update_property_ai_analysis, get_user_filters
from config import NEIGHBORHOOD_AVERAGES

# تنظیمات لاگر برای این ماژول
logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO,
)
logger = logging.getLogger(__name__)

# آدرس API مخفی دیوار برای جستجوی آگهی‌های املاک در تهران
DIVAR_API_URL = "https://api.divar.ir/v8/web-search/tehran/real-estate"

# مخزن User-Agent های مختلف برای شبیه‌سازی مرورگرهای متنوع
USER_AGENTS: List[str] = [
    # Chrome Windows
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
    # Firefox Windows
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:126.0) Gecko/20100101 Firefox/126.0",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:125.0) Gecko/20100101 Firefox/125.0",
    # Chrome macOS
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36",
    # Safari macOS
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_4_1) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.4.1 Safari/605.1.15",
    # Edge
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36 Edg/125.0.0.0",
]


@dataclass
class ScraperConfig:
    """
    پیکربندی اسکرپر.
    """
    url: str = DIVAR_API_URL
    delay_min: float = 1.0
    delay_max: float = 3.0
    retries: int = 3


def get_random_user_agent() -> str:
    """یک User-Agent تصادفی از لیست انتخاب می‌کند."""
    return random.choice(USER_AGENTS)


def build_request_headers(referer: Optional[str] = None) -> Dict[str, str]:
    """
    یک دیکشنری هدر HTTP واقعی‌نما می‌سازد که شبیه یک مرورگر معمولی است.
    """
    headers = {
        "User-Agent": get_random_user_agent(),
        "Accept": "application/json, text/plain, */*",
        "Accept-Language": "fa-IR,fa;q=0.9,en-US;q=0.8,en;q=0.7",
        "Connection": "keep-alive",
        "Sec-Fetch-Dest": "empty",
        "Sec-Fetch-Mode": "cors",
        "Sec-Fetch-Site": "same-site",
    }
    if referer:
        headers["Referer"] = referer
    return headers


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


def extract_number(text: str) -> Optional[float]:
    """تمام کاراکترهای غیرعددی را حذف کرده و اولین عدد معتبر را برمی‌گرداند."""
    if not text:
        return None
    cleaned = persian_to_english_digits(text).replace(",", "").replace("،", "")
    match = re.search(r"\d+(\.\d+)?", cleaned)
    return float(match.group()) if match else None


def _parse_divar_price(text: Optional[str]) -> Optional[float]:
    """
    رشته قیمت دیوار (مثلاً '۱.۵ میلیارد تومان' یا '۸۵۰ میلیون تومان') را
    به عدد صحیح به تومان تبدیل می‌کند.
    """
    if not text:
        return None
    text = persian_to_english_digits(text).replace(",", "").replace("،", "")
    try:
        if "توافق" in text or "تماس" in text:
            return None
        number_match = re.search(r"[\d.]+", text)
        if not number_match:
            return None
        number = float(number_match.group())
        if "میلیارد" in text:
            return number * 1_000_000_000
        elif "میلیون" in text:
            return number * 1_000_000
        else:
            return number
    except Exception:
        return None


def fetch_divar_listings(
    sort: str = "sort_date",
    retries: int = 3,
    delay_min: float = 1.0,
    delay_max: float = 3.0,
) -> Dict[str, Any]:
    """
    یک درخواست POST به API دیوار فرستاده و نتایج جستجوی املاک مسکونی در تهران را می‌خواند.
    """
    payload = {
        "city_ids": ["1"],           # تهران
        "category": "residential-sell",  # املاک مسکونی
        "sort": sort,
        "pagination_data": {
            "@type": "type.googleapis.com/post.v1.CursorBasedPaginationData",
            "page_token": "",
        },
        "search_data": {
            "form_data": {
                "data": {
                    "category": {
                        "str": {"value": "residential-sell"}
                    }
                }
            }
        }
    }

    headers = {
        **build_request_headers(referer="https://divar.ir/s/tehran/real-estate"),
        "Content-Type": "application/json;charset=UTF-8",
        "Origin": "https://divar.ir",
    }

    for attempt in range(1, retries + 1):
        try:
            if attempt > 1:
                sleep_time = random.uniform(delay_min, delay_max)
                logger.info("تأخیر %.1fs قبل از تلاش %d/%d...", sleep_time, attempt, retries)
                time.sleep(sleep_time)

            logger.info("ارسال درخواست به API دیوار (تلاش %d/%d) با UA: %s...",
                        attempt, retries, headers["User-Agent"][:50])

            resp = requests.post(
                DIVAR_API_URL,
                json=payload,
                headers=headers,
                timeout=15,
            )
            resp.raise_for_status()
            data = resp.json()
            logger.info("پاسخ API دیوار دریافت شد — HTTP %d", resp.status_code)
            return data

        except requests.exceptions.HTTPError as e:
            logger.warning("خطای HTTP از API دیوار در تلاش %d/%d: %s", attempt, retries, e)
            continue
        except requests.exceptions.ConnectionError:
            logger.warning("خطای اتصال به API دیوار در تلاش %d/%d", attempt, retries)
            continue
        except requests.exceptions.Timeout:
            logger.warning("تایم‌اوت API دیوار در تلاش %d/%d", attempt, retries)
            continue
        except Exception as exc:
            logger.error("خطای غیرمنتظره در API دیوار: %s", exc)
            break

    logger.error("تمام تلاش‌ها برای دریافت دیتا از API دیوار شکست خوردند.")
    return {}


def parse_divar_response(data: Dict[str, Any]) -> List[Dict[str, Any]]:
    """
    پارس پاسخ JSON دیوار بر اساس فیلدهای درخواستی و استخراج لیست آگهی‌ها.
    """
    items = []
    # اولویت با مسیر data -> items
    if isinstance(data, dict):
        if "data" in data and isinstance(data["data"], dict) and "items" in data["data"]:
            items = data["data"]["items"]
        elif "items" in data:
            items = data["items"]
        elif "list_widgets" in data:
            items = data["list_widgets"]
        elif "widget_list" in data:
            items = data["widget_list"]

    if not items:
        logger.warning("هیچ آگهی یافت نشد یا ساختار JSON با مسیرهای تعریف شده همخوانی ندارد.")
        return []

    listings = []
    for item in items:
        try:
            # استخراج دیکشنری داده
            item_data = item.get("data") if isinstance(item, dict) and "data" in item else item
            if not isinstance(item_data, dict):
                continue

            web_info = item_data.get("web_info", {})

            # استخراج فیلدها با منطق فالبک مشخص شده توسط کاربر
            # Title: مسیر data -> title
            title = item_data.get("title") or web_info.get("title") or "بدون عنوان"

            # Total Price: مسیر data -> price یا از داخل web_info -> price
            price_raw = item_data.get("price") or web_info.get("price") or item_data.get("middle_description_text")

            # District: مسیر data -> district
            district = item_data.get("district") or web_info.get("district_persian") or item_data.get("location") or "نامشخص"

            # Description: مسیر data -> description
            description = item_data.get("description") or title

            # متراژ: از بخش web_info -> meterage
            meterage_raw = web_info.get("meterage") or item_data.get("area") or item_data.get("meterage")

            # استخراج توکن آگهی برای ایجاد لینک
            token = item_data.get("token") or item_data.get("post_token") or (
                item_data.get("action", {}).get("payload", {}).get("token") if "action" in item_data else None
            )
            if not token:
                continue
            link = f"https://divar.ir/v/{token}"

            # نرمال‌سازی عددی فیلدها
            price = None
            if price_raw is not None:
                if isinstance(price_raw, (int, float)):
                    price = float(price_raw)
                elif isinstance(price_raw, str):
                    price = _parse_divar_price(price_raw) or extract_number(price_raw)
                elif isinstance(price_raw, dict):
                    price = price_raw.get("value") or price_raw.get("price")
                    if isinstance(price, str):
                        price = _parse_divar_price(price) or extract_number(price)

            area = None
            if meterage_raw is not None:
                if isinstance(meterage_raw, (int, float)):
                    area = float(meterage_raw)
                elif isinstance(meterage_raw, str):
                    area = extract_number(meterage_raw)

            # فالبک برای استخراج متراژ از عنوان در صورت عدم وجود در بخش‌های دیگر
            if not area:
                area_match = re.search(r"(\d+)\s*متر", title)
                if area_match:
                    area = float(area_match.group(1))

            # تعداد اتاق
            rooms_raw = item_data.get("rooms") or web_info.get("rooms") or item_data.get("rooms_count")
            rooms = None
            if rooms_raw is not None:
                try:
                    rooms = int(extract_number(str(rooms_raw)))
                except Exception:
                    rooms = None

            if not price or not area or area <= 0:
                logger.debug("آگهی به دلیل نبود قیمت یا متراژ رد شد: %s", title)
                continue

            listings.append({
                "title": title,
                "price": price,
                "area": area,
                "location": district,
                "rooms": rooms,
                "link": link,
                "description": description,
            })
        except Exception as e:
            logger.debug("خطا در پارس آیتم آگهی: %s", e)
            continue

    return listings


def fetch_listings_from_html() -> List[Dict[str, Any]]:
    """
    فالبک در صورت بلاک شدن API: دریافت HTML صفحه جستجو و پارس آگهی‌ها از INITIAL_STATE.
    """
    url = "https://divar.ir/s/tehran/real-estate"
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36",
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
    }
    
    try:
        logger.info("در حال اجرای فالبک HTML برای دریافت آگهی‌ها...")
        resp = requests.get(url, headers=headers, timeout=15)
        resp.raise_for_status()
        
        soup = BeautifulSoup(resp.text, "html.parser")
        state_data = {}
        for script in soup.find_all("script"):
            text = script.string or script.text or ""
            if "INITIAL_STATE" in text or "initialState" in text or "window.__" in text:
                match = re.search(r'(?:window\.__INITIAL_STATE__|window\.__state)\s*=\s*(\{.*\});?', text)
                if not match:
                    match = re.search(r'(\{.*\})', text)
                if match:
                    state_data = json.loads(match.group(1).rstrip(";"))
                    break
        
        widgets = state_data.get("nb", {}).get("listWidgets", [])
        if not widgets:
            logger.warning("هیچ ابزارکی در فالبک HTML یافت نشد.")
            return []
            
        listings = []
        for w in widgets:
            dto = w.get("data", {}).get("dto", {})
            if dto.get("widget_type") == "POST_ROW":
                w_data = dto.get("data", {})
                token = w_data.get("token")
                title = w_data.get("title") or "بدون عنوان"
                district = w_data.get("action", {}).get("payload", {}).get("web_info", {}).get("district_persian", "نامشخص")
                price_text = w_data.get("middle_description_text", "")
                
                area = None
                area_match = re.search(r"(\d+)\s*متر", title)
                if area_match:
                    area = float(area_match.group(1))
                    
                price = _parse_divar_price(price_text)
                
                if not price or not area:
                    continue
                    
                listings.append({
                    "title": title,
                    "price": price,
                    "area": area,
                    "location": district,
                    "rooms": None,
                    "link": f"https://divar.ir/v/{token}",
                    "description": title,
                })
        logger.info("%d آگهی از فالبک HTML استخراج شد.", len(listings))
        return listings
    except Exception as e:
        logger.error("خطا در اجرای فالبک HTML: %s", e)
        return []


async def _analyze_and_alert(prop: Dict[str, Any], user_filters: Optional[dict] = None) -> None:
    """
    تحلیل، فیلتر، ذخیره در دیتابیس و ارسال آلارم تلگرام برای املاک اکازیون.
    """
    title = prop["title"]
    price = prop["price"]
    area = prop["area"]
    location = prop["location"]
    rooms = prop.get("rooms")
    link = prop["link"]
    description = prop.get("description", "")

    if not location or location not in NEIGHBORHOOD_AVERAGES:
        logger.warning("محله '%s' در لیست میانگین‌ها نیست → رد شد.", location)
        return

    if not area or area <= 0:
        return

    # فیلتر کردن آگهی‌های فیک، پیش‌پرداخت اجاره یا توافقی
    if price < 100_000_000:
        logger.info("قیمت کل زیر ۱۰۰ میلیون تومان است (%s تومان) → به عنوان قیمت توافقی، فیک یا پیش‌پرداخت رد شد.", f"{price:,.0f}")
        return

    price_per_meter = price / area
    if price_per_meter < 10_000_000:
        logger.info("قیمت هر متر زیر ۱۰ میلیون تومان است (%s تومان) → به عنوان قیمت فیک یا نامعتبر رد شد.", f"{price_per_meter:,.0f}")
        return

    # اعمال فیلترهای پویای کاربر
    if user_filters:
        # فیلتر محله‌های انتخابی کاربر
        selected_districts = user_filters.get("selected_districts", [])
        if selected_districts and location not in selected_districts:
            logger.info("محله '%s' در لیست محله‌های انتخابی کاربر نیست → رد شد.", location)
            return
            
        # فیلتر سقف بودجه
        max_budget = user_filters.get("max_budget")
        if max_budget and max_budget > 0 and price > max_budget:
            logger.info("قیمت کل ملک (%s) از سقف بودجه کاربر (%s) بیشتر است → رد شد.", f"{price:,.0f}", f"{max_budget:,.0f}")
            return
            
        # فیلتر حداقل متراژ
        min_size = user_filters.get("min_size")
        if min_size and min_size > 0 and area < min_size:
            logger.info("متراژ ملک (%s) از حداقل متراژ انتخابی کاربر (%s) کمتر است → رد شد.", f"{area:g}", f"{min_size:g}")
            return

    avg_price_per_meter = NEIGHBORHOOD_AVERAGES[location]
    price_diff_pct = ((avg_price_per_meter - price_per_meter) / avg_price_per_meter) * 100

    logger.info(
        "[%s] قیمت/متر: %s | میانگین: %s | اختلاف: %.2f%%",
        location, f"{price_per_meter:,.0f}", f"{avg_price_per_meter:,.0f}", price_diff_pct
    )

    if price_diff_pct < 10.0:
        logger.info("ملک معمولی — شرایط اکازیون ندارد.")
        return

    logger.info("🎯 اکازیون شناسایی شد: %s", title)

    property_id = save_property(
        title=title, price=price, area=area,
        location=location, rooms=rooms, link=link,
    )

    if property_id is None:
        logger.info("ملک تکراری است → آلارم ارسال نمی‌شود.")
        return

    logger.info("ملک با شناسه %d ذخیره شد. تحلیل هوش مصنوعی...", property_id)
    ai_text = description or (
        f"فروش آپارتمان در {location}. عنوان: {title}. "
        f"قیمت: {price:,.0f} تومان، متراژ: {area} متر."
    )
    ai_analysis = analyze_property_details(ai_text)
    logger.info("تحلیل AI: امتیاز %s/10", ai_analysis.get("score", "نامشخص"))

    # ذخیره تحلیل هوش مصنوعی در دیتابیس
    try:
        ai_analysis_str = json.dumps(ai_analysis, ensure_ascii=False)
        update_property_ai_analysis(property_id, ai_analysis_str)
        logger.info("تحلیل هوش مصنوعی در دیتابیس ذخیره شد.")
    except Exception as db_err:
        logger.error("خطا در ذخیره تحلیل هوش مصنوعی در دیتابیس: %s", db_err)

    alert_sent = await send_property_alert(
        title=title, price=price, area=area,
        location=location, rooms=rooms, link=link,
        ai_analysis=ai_analysis,
    )
    if alert_sent:
        logger.info("آلارم تلگرام ارسال شد.")
    else:
        logger.error("خطا در ارسال آلارم.")


async def fetch_and_analyze_properties(config: Optional[ScraperConfig] = None) -> None:
    """
    تابع اصلی اسکرپر برای هماهنگی دریافت آگهی‌ها از API و اجرای منطق تحلیل و اطلاع‌رسانی.
    """
    if config is None:
        config = ScraperConfig()

    logger.info("شروع فرآیند وب‌اسکرپینگ از API دیوار...")
    
    # دریافت فیلترهای پویای ادمین
    from config import ADMIN_CHAT_ID
    user_filters = None
    if ADMIN_CHAT_ID:
        try:
            user_filters = get_user_filters(int(ADMIN_CHAT_ID))
            logger.info("فیلترهای کاربر لود شدند: سقف بودجه: %s، حداقل متراژ: %s، تعداد محله‌ها: %d",
                        f"{user_filters.get('max_budget'):,.0f} تومان" if user_filters.get('max_budget') else "بدون محدودیت",
                        f"{user_filters.get('min_size'):g} متر" if user_filters.get('min_size') else "بدون محدودیت",
                        len(user_filters.get('selected_districts', [])))
        except Exception as fe:
            logger.error("خطا در بارگذاری فیلترهای ادمین: %s", fe)
    
    # دریافت داده خام از API دیوار
    raw_data = fetch_divar_listings(
        retries=config.retries,
        delay_min=config.delay_min,
        delay_max=config.delay_max,
    )

    # پارس اطلاعات
    listings = parse_divar_response(raw_data)

    # سیستم فالبک در صورت عدم دریافت داده از API (مثلا به خاطر بلاک یا بروزرسانی)
    if not listings:
        logger.warning("دیتایی از API دریافت نشد. تلاش برای استفاده از فالبک HTML...")
        listings = fetch_listings_from_html()

    if not listings:
        logger.error("خطا: هیچ آگهی ملکی دریافت نشد.")
        return

    logger.info("%d آگهی از دیوار استخراج شد. شروع فرآیند تحلیل...", len(listings))
    for i, prop in enumerate(listings, start=1):
        logger.info("--- بررسی ملک %d از %d: %s ---", i, len(listings), prop["title"])
        await _analyze_and_alert(prop, user_filters=user_filters)
        logger.info("-" * 60)

        # تأخیر تصادفی بین پردازش هر ملک
        if i < len(listings):
            await asyncio.sleep(random.uniform(config.delay_min / 2, config.delay_max / 2))

    logger.info("پایان کل فرآیند اسکرپ و تحلیل املاک دیوار.")


if __name__ == "__main__":
    import sys

    # همخوانی با آرگومان‌های خط فرمان قبلی
    config_params = {}
    if "--divar" in sys.argv:
        logger.info("اجرا با تنظیمات دیفالت دیوار...")
        
    asyncio.run(fetch_and_analyze_properties(config=ScraperConfig(**config_params)))
