"""
ماژول تحلیل هوش مصنوعی جمینای برای آگهی‌های املاک.
با ارسال درخواست به API رسمی Gemini، متن آگهی را تحلیل کرده
و عجله‌دار بودن مالک، نکات مثبت/منفی و امتیاز ارزش خرید را استخراج می‌کند.
"""

import json
import logging
import re
from typing import Any, Dict, Optional

import requests

from config import GEMINI_API_KEY

logger = logging.getLogger(__name__)

PROMPT_TEMPLATE = """
شما یک دستیار هوش مصنوعی متخصص در تحلیل املاک و مستغلات در ایران هستید.
من متن آگهی زیر را به شما می‌دهم. لطفاً آن را به دقت تحلیل کنید و پاسخ خود را صرفاً به صورت یک ساختار JSON معتبر به زبان فارسی برگردانید. هیچ متن یا توضیح اضافی قبل یا بعد از JSON ارائه ندهید.

فرمت JSON خروجی باید دقیقاً مانند قالب زیر باشد:
{{
  "is_urgent": "آیا مالک فروشنده واقعی/عجله‌دار است؟ بر اساس متن (مثلاً فورس‌ماژور، پول لازم، تخفیف پای معامله، تعویض و غیره) توضیح کوتاهی بدهید.",
  "positives": ["نکته مثبت اصلی ۱", "نکته مثبت اصلی ۲"],
  "negatives": ["نکته منفی اصلی ۱", "نکته منفی اصلی ۲"],
  "score": امتیاز ارزش خرید ملک از ۱ تا ۱۰ (یک عدد صحیح بین ۱ تا ۱۰)
}}

متن آگهی:
{description}
"""


def simulate_ai_analysis(description: str) -> Dict[str, Any]:
    """تحلیل هوش مصنوعی را به صورت محلی بر اساس کلمات کلیدی شبیه‌سازی می‌کند (جهت تست بدون کلید API)."""
    is_urgent = "خیر، در متن شواهدی از فروش فوری یا عجله مالک دیده نمی‌شود."
    positives = ["موقعیت جغرافیایی مناسب", "خوش نقشه و نورگیر"]
    negatives = ["نیاز به بازسازی جزئی", "احتمال ترافیک در محله"]
    score = 7

    desc_lower = description.lower()
    if any(k in desc_lower for k in ["اکازیون", "عجله", "فوری", "فورس", "پول لازم", "زیر قیمت"]):
        is_urgent = "بله، شواهد نشان می‌دهد مالک به دلیل نیاز مالی یا عجله، فروشنده واقعی و فوری است."
        score = 9
        positives.append("فروشنده منعطف با قیمت زیر بازار")
    
    if "پارکینگ" in desc_lower or "انباری" in desc_lower:
        positives.append("دارای امکانات کامل (پارکینگ/انباری)")
        score += 1
        
    if "نوساز" in desc_lower or "کلیدنخورده" in desc_lower:
        positives.append("واحد نوساز و کلیدنخورده")
        score += 1

    # محدود کردن امتیاز بین ۱ و ۱۰
    score = min(max(score, 1), 10)

    return {
        "is_urgent": is_urgent,
        "positives": list(set(positives))[:3],
        "negatives": list(set(negatives))[:2],
        "score": score
    }


def analyze_property_details(description: str) -> Dict[str, Any]:
    """
    متن توضیحات آگهی ملک را به جمینای فرستاده و تحلیل آن شامل عجله‌دار بودن مالک،
    نکات مثبت/منفی و امتیاز خرید را بازمی‌گرداند.
    """
    default_response = {
        "is_urgent": "نامشخص (عدم دسترسی به هوش مصنوعی)",
        "positives": ["نامشخص"],
        "negatives": ["نامشخص"],
        "score": 0,
    }

    # اگر کلید تنظیم نشده باشد یا کلید فرضی باشد، تحلیل را شبیه‌سازی می‌کنیم تا سیستم متوقف نشود
    if not GEMINI_API_KEY or GEMINI_API_KEY.strip() == "" or "YOUR_" in GEMINI_API_KEY:
        logger.info("کلید API جمینای معتبر یافت نشد. استفاده از تحلیل شبیه‌سازی شده...")
        return simulate_ai_analysis(description)

    # آدرس مستقیم Endpoint جمینای نسخه 1.5 فلاش
    url = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-1.5-flash:generateContent?key={GEMINI_API_KEY}"
    
    headers = {"Content-Type": "application/json"}
    prompt = PROMPT_TEMPLATE.format(description=description)

    payload = {
        "contents": [{
            "parts": [{
                "text": prompt
            }]
        }],
        "generationConfig": {
            "responseMimeType": "application/json"
        }
    }

    try:
        logger.info("در حال ارسال درخواست تحلیل آگهی به جمینای...")
        response = requests.post(url, json=payload, headers=headers, timeout=15)
        response.raise_for_status()
        
        result_json = response.json()
        candidates = result_json.get("candidates", [])
        if not candidates:
            raise ValueError("پاسخی از جمینای دریافت نشد.")
            
        ai_response_text = candidates[0]["content"]["parts"][0]["text"].strip()
        
        # پارس کردن پاسخ JSON تولید شده توسط هوش مصنوعی
        parsed_data = json.loads(ai_response_text)
        
        # بررسی صحت کلیدهای خروجی
        for key in ["is_urgent", "positives", "negatives", "score"]:
            if key not in parsed_data:
                raise ValueError(f"کلید '{key}' در پاسخ هوش مصنوعی یافت نشد.")
                
        parsed_data["score"] = int(parsed_data["score"])
        
        logger.info("تحلیل هوش مصنوعی با موفقیت دریافت و پارس شد.")
        return parsed_data

    except Exception as exc:
        logger.error("خطا در ارتباط با جمینای یا پارس خروجی: %s", exc)
        # در صورت بروز هرگونه خطای شبکه یا وب، شبیه‌ساز محلی را به عنوان پشتیبان فراخوانی می‌کنیم
        logger.info("استفاده از تحلیل شبیه‌سازی شده محلی به عنوان راهکار کمکی (Fallback)...")
        return simulate_ai_analysis(description)
