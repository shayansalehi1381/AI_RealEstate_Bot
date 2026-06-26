"""
مدیریت و اجرای همزمان ربات تلگرام و اسکرپر دیوار.
این ماژول ربات تلگرام را به عنوان یک پروسه پس‌زمینه (Daemon) اجرا کرده و اسکرپر را هر ۵ دقیقه یک‌بار اجرا می‌کند.
همچنین شامل سیستم نظارتی برای راه‌اندازی مجدد ربات در صورت کرش کردن است.
"""

import os
import sys
import time
import subprocess
import signal
import logging
from typing import Optional

# تنظیمات لاگر
logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO,
)
logger = logging.getLogger("MainCoordinator")

# مسیر فایل‌های پایتون
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
BOT_PATH = os.path.join(BASE_DIR, "bot.py")
SCRAPER_PATH = os.path.join(BASE_DIR, "scraper.py")

# پروسه‌های فرزند
bot_process: Optional[subprocess.Popen] = None
scraper_process: Optional[subprocess.Popen] = None
keep_running = True

def terminate_processes(signum=None, frame=None):
    """خاتمه دادن به تمام پروسه‌های فرزند به صورت امن."""
    global keep_running, bot_process, scraper_process
    keep_running = False
    logger.info("در حال دریافت سیگنال خروج، متوقف کردن پروسه‌ها...")
    
    if scraper_process and scraper_process.poll() is None:
        logger.info("در حال بستن اسکرپر...")
        try:
            scraper_process.terminate()
            scraper_process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            scraper_process.kill()
            logger.warning("اسکرپر به اجبار متوقف شد.")
            
    if bot_process and bot_process.poll() is None:
        logger.info("در حال بستن ربات تلگرام...")
        try:
            bot_process.terminate()
            bot_process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            bot_process.kill()
            logger.warning("ربات تلگرام به اجبار متوقف شد.")
            
    logger.info("تمام پروسه‌ها متوقف شدند. خروج.")
    sys.exit(0)

# ثبت سیگنال‌های سیستم برای خروج امن (برای یونیکس و ویندوز تا جایی که امکان دارد)
signal.signal(signal.SIGINT, terminate_processes)
signal.signal(signal.SIGTERM, terminate_processes)

def start_bot() -> subprocess.Popen:
    """اجرای پروسه ربات تلگرام."""
    logger.info("در حال اجرای ربات تلگرام...")
    # از مفسر پایتون فعلی برای اجرا استفاده می‌کنیم
    return subprocess.Popen(
        [sys.executable, BOT_PATH],
        cwd=BASE_DIR
    )

def run_scraper() -> subprocess.Popen:
    """اجرای پروسه اسکرپر دیوار."""
    logger.info("در حال اجرای اسکرپر دیوار...")
    return subprocess.Popen(
        [sys.executable, SCRAPER_PATH, "--divar"],
        cwd=BASE_DIR
    )

def main():
    global bot_process, scraper_process, keep_running
    
    logger.info("شروع به کار هماهنگ‌کننده اصلی ربات و اسکرپر...")
    
    # اجرای اولیه ربات
    bot_process = start_bot()
    
    last_scrape_time = 0.0
    scrape_interval = 300.0  # ۵ دقیقه به ثانیه
    
    try:
        while keep_running:
            # ۱. نظارت بر پروسه ربات تلگرام
            if bot_process.poll() is not None:
                # پروسه ربات متوقف شده است، دوباره راه‌اندازی شود
                exit_code = bot_process.returncode
                logger.warning("ربات تلگرام با کد خروج %d متوقف شده است. راه‌اندازی مجدد در ۵ ثانیه دیگر...", exit_code)
                time.sleep(5)
                if keep_running:
                    bot_process = start_bot()
            
            # ۲. مدیریت اجرای دوره‌ای اسکرپر
            current_time = time.time()
            if current_time - last_scrape_time >= scrape_interval:
                # بررسی اینکه آیا اسکرپر قبلی هنوز در حال اجرا است یا خیر
                if scraper_process is None or scraper_process.poll() is not None:
                    last_scrape_time = current_time
                    scraper_process = run_scraper()
                else:
                    logger.warning("اسکرپر قبلی هنوز در حال اجراست؛ اجرا در این دوره نادیده گرفته شد.")
            
            # خوابیدن کوتاه مدت برای جلوگیری از مصرف زیاد پردازنده
            time.sleep(1)
            
    except KeyboardInterrupt:
        logger.info("دریافت KeyboardInterrupt...")
        terminate_processes()
    except Exception as e:
        logger.error("خطای غیرمنتظره در حلقه اصلی: %s", e)
        terminate_processes()

if __name__ == "__main__":
    main()
