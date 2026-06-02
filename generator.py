"""מחולל תוכן יומי - מושך נתוני שוק אמיתיים מהאינטרנט ומעדכן את posts.json.

מייצר:
  1. פוסט "עדכון השוק היומי" עם נתונים אמיתיים (חיפוש אינטרנט).
  2. פוסט חינוכי/טיפים חדש אחד שמתווסף למאגר.

דורש משתנה סביבה ANTHROPIC_API_KEY (מוגדר ב-Variables של Railway, לעולם לא ב-git).
"""

import json
import os
import re
from datetime import datetime

from anthropic import Anthropic

MODEL = "claude-opus-4-7"
MAX_POOL = 25
PROTECTED_IDS = {f"p{i}" for i in range(1, 11)}  # p1-p10 לעולם לא נמחקים

WEB_SEARCH_TOOL = {"type": "web_search_20260209", "name": "web_search"}

HEB_MONTHS = [
    "ינואר", "פברואר", "מרץ", "אפריל", "מאי", "יוני",
    "יולי", "אוגוסט", "ספטמבר", "אוקטובר", "נובמבר", "דצמבר",
]


def _today_he():
    now = datetime.now()
    return f"{now.day} ב{HEB_MONTHS[now.month - 1]} {now.year}"


def _build_prompt(existing_titles):
    titles_list = "\n".join(f"- {t}" for t in existing_titles)
    today_iso = datetime.now().strftime("%Y-%m-%d")
    today_he = _today_he()
    return f"""אתה עורך תוכן פיננסי לקבוצת וואטסאפ ישראלית בנושא שוק ההון.
התאריך היום: {today_he} ({today_iso}).

המשימה שלך מורכבת משני חלקים:

== חלק 1: פוסט עדכון שוק יומי ==
חפש באינטרנט נתונים *אמיתיים ועדכניים* מהיום או מהיום האחרון של מסחר על:
- מדדי ת"א (ת"א 35, ת"א 125)
- וול סטריט (S&P 500, Nasdaq, Dow Jones)
- שער הדולר/שקל
- מחיר הנפט (Brent / WTI)
- ריבית בנק ישראל

חוקים מחייבים:
- אסור בהחלט להמציא מספרים. השתמש רק בנתונים שמצאת בחיפוש.
- אם לא מצאת נתון מסוים - אל תכלול אותו, אל תנחש.
- כתוב בעברית, בפורמט וואטסאפ: *טקסט מודגש* בכוכביות, _טקסט נטוי_ בקו תחתון.
- אורך: 150-250 מילים. סגנון: חם, מקצועי, נגיש.
- חתום בסוף בשורה: _*אין באמור משום ייעוץ או המלצה להשקעה*_

== חלק 2: פוסט חינוכי/טיפים חדש ==
כתוב פוסט מקורי אחד בנושא חינוך פיננסי או טיפ השקעות מתקדם.
הפוסט חייב להיות *שונה לחלוטין* מהפוסטים הקיימים הבאים:
{titles_list}

חוקים: עברית, פורמט וואטסאפ (*מודגש*, _נטוי_), 150-300 מילים, מסתיים ב-_*אין באמור משום ייעוץ השקעות*_.
בחר category אחד מ: "education" (תווית "חינוך פיננסי") או "tips" (תווית "טיפים מתקדמים").

== פלט ==
לאחר שסיימת את החיפושים, החזר *אך ורק* בלוק JSON אחד (בתוך ```json ... ```), במבנה המדויק הבא,
בלי שום טקסט נוסף לפני או אחרי:

```json
{{
  "marketPost": {{
    "title": "עדכון חם משוק ההון | {today_he}",
    "updated": "{today_iso}",
    "text": "<טקסט הפוסט המלא בפורמט וואטסאפ עם \\n לשורות חדשות>"
  }},
  "newPoolPost": {{
    "category": "education",
    "categoryLabel": "חינוך פיננסי",
    "title": "<כותרת קצרה>",
    "text": "<טקסט הפוסט המלא בפורמט וואטסאפ עם \\n לשורות חדשות>"
  }}
}}
```"""


def _extract_json(text):
    """מחלץ את בלוק ה-JSON מתוך תשובת המודל."""
    m = re.search(r"```json\s*(\{.*?\})\s*```", text, re.DOTALL)
    raw = m.group(1) if m else None
    if not raw:
        m = re.search(r"(\{.*\})", text, re.DOTALL)
        raw = m.group(1) if m else None
    if not raw:
        raise ValueError("לא נמצא JSON בתשובת המודל")
    return json.loads(raw)


def _collect_text(content_blocks):
    return "".join(b.text for b in content_blocks if getattr(b, "type", None) == "text")


def _call_model(client, prompt):
    """קורא למודל עם כלי חיפוש אינטרנט, מטפל ב-pause_turn עד לסיום."""
    messages = [{"role": "user", "content": prompt}]
    for _ in range(10):  # תקרת בטיחות נגד לולאה אינסופית
        resp = client.messages.create(
            model=MODEL,
            max_tokens=4096,
            thinking={"type": "adaptive"},
            tools=[WEB_SEARCH_TOOL],
            messages=messages,
        )
        if resp.stop_reason == "pause_turn":
            messages.append({"role": "assistant", "content": resp.content})
            continue
        return _collect_text(resp.content)
    raise RuntimeError("המודל לא סיים אחרי מספר סבבים מרבי")


def generate_daily_update(posts_file):
    """נקודת הכניסה הראשית. מעדכן את posts_file במקום."""
    api_key = os.environ.get("ANTHROPIC_API_KEY")
    if not api_key:
        raise RuntimeError("ANTHROPIC_API_KEY לא מוגדר")

    with open(posts_file, "r", encoding="utf-8") as f:
        data = json.load(f)

    existing_titles = [p.get("title", "") for p in data.get("poolPosts", [])]

    client = Anthropic(api_key=api_key)
    raw_text = _call_model(client, _build_prompt(existing_titles))
    result = _extract_json(raw_text)

    # --- עדכון פוסט השוק ---
    market = result.get("marketPost")
    if market and market.get("text"):
        market.setdefault("updated", datetime.now().strftime("%Y-%m-%d"))
        data["marketPost"] = market

    # --- הוספת פוסט חדש למאגר ---
    new_post = result.get("newPoolPost")
    if new_post and new_post.get("text"):
        new_post["id"] = "gen-" + datetime.now().strftime("%Y-%m-%d")
        new_post.setdefault("category", "education")
        new_post.setdefault("categoryLabel", "חינוך פיננסי")
        pool = data.get("poolPosts", [])
        # הימנעות מכפילות מזהה אם הג'וב רץ פעמיים באותו יום
        pool = [p for p in pool if p.get("id") != new_post["id"]]
        pool.append(new_post)
        # גיזום למקסימום, תוך שמירה על הפוסטים המקוריים p1-p10
        if len(pool) > MAX_POOL:
            removable = [p for p in pool if p.get("id") not in PROTECTED_IDS]
            keep_protected = [p for p in pool if p.get("id") in PROTECTED_IDS]
            overflow = len(pool) - MAX_POOL
            removable = removable[overflow:]  # מסירים את הישנים ביותר
            pool = keep_protected + removable
        data["poolPosts"] = pool

    tmp = posts_file + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(tmp, posts_file)
    print(f"[generator] posts.json עודכן - {len(data.get('poolPosts', []))} פוסטים במאגר")


if __name__ == "__main__":
    target = os.environ.get("POSTS_FILE", os.path.join(os.path.dirname(__file__), "posts.json"))
    if not os.path.exists(target):
        import shutil
        shutil.copyfile(os.path.join(os.path.dirname(__file__), "seed_posts.json"), target)
    generate_daily_update(target)
