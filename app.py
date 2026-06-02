import json
import os
import shutil
import threading
from datetime import datetime

from flask import Flask, jsonify, send_from_directory

# ----------------------------------------------------------------------------
# נתיבים. ב-Railway מצמידים Volume קבוע ל-DATA_DIR כדי שהתוכן יישמר בין הפעלות
# (מערכת הקבצים הרגילה ב-Railway היא ארעית ונמחקת בכל deploy).
# ----------------------------------------------------------------------------
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.environ.get("DATA_DIR", BASE_DIR)
POSTS_FILE = os.path.join(DATA_DIR, "posts.json")
SEED_FILE = os.path.join(BASE_DIR, "seed_posts.json")

app = Flask(__name__, static_folder=None)
_write_lock = threading.Lock()


def ensure_posts_file():
    """מוודא שקיים posts.json. אם לא - מאתחל מהקובץ seed_posts.json."""
    os.makedirs(DATA_DIR, exist_ok=True)
    if not os.path.exists(POSTS_FILE):
        shutil.copyfile(SEED_FILE, POSTS_FILE)
        print(f"[init] נוצר posts.json חדש מתוך seed ב-{POSTS_FILE}")


def load_posts():
    ensure_posts_file()
    with open(POSTS_FILE, "r", encoding="utf-8") as f:
        return json.load(f)


@app.route("/")
def index():
    return send_from_directory(BASE_DIR, "index.html")


@app.route("/api/posts")
def api_posts():
    try:
        data = load_posts()
    except Exception as e:  # נפילה לקובץ ה-seed אם משהו השתבש
        print(f"[error] קריאת posts.json נכשלה: {e}")
        with open(SEED_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
    resp = jsonify(data)
    resp.headers["Cache-Control"] = "no-store"
    return resp


@app.route("/api/health")
def health():
    return jsonify({"status": "ok", "time": datetime.now().isoformat()})


def _run_generation():
    """מריץ את מחולל התוכן ברקע, מוגן בנעילה כדי למנוע כתיבה כפולה."""
    from generator import generate_daily_update

    with _write_lock:
        try:
            generate_daily_update(POSTS_FILE)
            print("[scheduler] עדכון תוכן יומי הסתיים בהצלחה")
        except Exception as e:
            print(f"[scheduler] עדכון תוכן יומי נכשל: {e}")


def start_scheduler():
    """מריץ ג'וב יומי ב-08:00 (שעון ישראל) שמחדש את התוכן."""
    if os.environ.get("DISABLE_SCHEDULER") == "1":
        print("[scheduler] מתוזמן מושבת (DISABLE_SCHEDULER=1)")
        return
    from apscheduler.schedulers.background import BackgroundScheduler

    scheduler = BackgroundScheduler(timezone="Asia/Jerusalem")
    scheduler.add_job(_run_generation, "cron", hour=8, minute=0, id="daily_update")
    scheduler.start()
    print("[scheduler] מתוזמן הופעל - עדכון יומי ב-08:00 שעון ישראל")


def generate_if_stale():
    """ביציאה לאוויר: אם אין מפתח API - מדלגים. אם התוכן מהיום - מדלגים.
    אחרת מריצים פעם אחת ברקע כדי שהאתר יעלה מיד עם תוכן עדכני."""
    if not os.environ.get("ANTHROPIC_API_KEY"):
        print("[startup] אין ANTHROPIC_API_KEY - מציג תוכן קיים בלבד")
        return
    try:
        data = load_posts()
        if data.get("marketPost", {}).get("updated") == datetime.now().strftime("%Y-%m-%d"):
            print("[startup] התוכן כבר מעודכן להיום")
            return
    except Exception:
        pass
    threading.Thread(target=_run_generation, daemon=True).start()
    print("[startup] הופעל עדכון תוכן ראשוני ברקע")


ensure_posts_file()
start_scheduler()
generate_if_stale()


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 8000))
    app.run(host="0.0.0.0", port=port)
