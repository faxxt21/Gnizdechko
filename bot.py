import os
import random
import secrets
import time
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import psycopg
import telebot
from telebot import types

BASE = Path(__file__).parent
TOKEN = os.environ["BOT_TOKEN"].strip()
DB_URL = os.environ["DATABASE_URL"].strip()
DAYS_TO_HATCH = 5  # поспіль
NEED = (DAYS_TO_HATCH, 12, 24, 24)
STAGES = ("яйце", "малюк", "підліток", "дорослий")
ACTIONS = (
    (("warm", "🔥 Зігріти"), ("sing", "🎵 Заспівати"), ("stroke", "🤲 Погладити")),
    (("milk", "🍼 Погодувати"), ("bath", "🫧 Скупати"), ("sleep", "🌙 Вкласти спати")),
    (("feed", "🍓 Погодувати"), ("play", "⚽ Погратися"), ("teach", "📖 Навчити")),
    (("treat", "🍲 Пригостити"), ("walk", "🧭 Прогулятися"), ("hug", "🤗 Обійняти")),
)

PETS = {
    "cloud_cat": ("🐱 Хмарокіт", 10), "moss_frog": ("🐸 Мохожабка", 10),
    "bun_hamster": ("🐹 Булкохом", 10), "ice_penguin": ("🐧 Крижинка", 10),
    "mush_hedgehog": ("🦔 Грибоїжак", 10), "chick": ("🐥 Пискля", 10),
    "ember_fox": ("🦊 Жаринка", 7), "ink_octopus": ("🐙 Чорнильник", 7),
    "shell_otter": ("🦦 Мушля", 7), "dusk_bat": ("🦇 Сутінка", 7),
    "star_dragon": ("🐉 Зоряний дракончик", 3), "moon_deer": ("🦌 Місячний олень", 3),
    "sky_whale": ("🐋 Небесний кит", 3), "kitsune": ("🦊✨ Кіцуне", 3),
}

URL = os.environ.get("RENDER_EXTERNAL_URL", "").rstrip("/")
bot = telebot.TeleBot(TOKEN, threaded=False)

def query(sql, args=()):
    with psycopg.connect(DB_URL) as con:
        cur = con.execute(sql.replace("?", "%s"), args)
        return cur.fetchall() if cur.description else []

def init_db():
    query("""CREATE TABLE IF NOT EXISTS pairs (
        id SERIAL PRIMARY KEY, code TEXT UNIQUE,
        user1 BIGINT, user2 BIGINT, pet TEXT)""")
    query("""CREATE TABLE IF NOT EXISTS warms (
        pair_id INTEGER, user_id BIGINT, day TEXT,
        UNIQUE (pair_id, user_id, day))""")
    query("""CREATE TABLE IF NOT EXISTS actions (
        pair_id INTEGER, user_id BIGINT, day TEXT, action TEXT,
        UNIQUE (pair_id, user_id, day, action))""")
    query("""CREATE TABLE IF NOT EXISTS letters (
        pair_id INTEGER, author_id BIGINT, body TEXT, updated BIGINT,
        UNIQUE (pair_id, author_id))""")
    query("ALTER TABLE pairs ADD COLUMN IF NOT EXISTS since TEXT")
    query("ALTER TABLE pairs ADD COLUMN IF NOT EXISTS pet_name TEXT")
    query("CREATE TABLE IF NOT EXISTS garden (pair_id INTEGER, pet TEXT, name TEXT, day TEXT)")
    query("CREATE TABLE IF NOT EXISTS reminders (pair_id INTEGER, day TEXT, UNIQUE (pair_id, day))")

def find_pair(user_id):
    rows = query("SELECT id, code, user1, user2, pet FROM pairs "
                 "WHERE user1 = ? OR user2 = ?", (user_id, user_id))
    return rows[0] if rows else None

def shared_days(pair_id):
    return len(query("SELECT day FROM warms WHERE pair_id = ? "
                     "GROUP BY day HAVING COUNT(*) = 2", (pair_id,)))

def keyboard():
    kb = types.ReplyKeyboardMarkup(resize_keyboard=True)
    kb.add("Зігріти", "Наше гніздечко")
    return kb

def send_invite(chat_id, code):
    link = f"https://t.me/{bot.get_me().username}?start={code}"
    bot.send_message(chat_id, f"У тебе є яйце. Надішли це посилання своїй людині:\n{link}")

@bot.message_handler(commands=["start"])
def start(message):
    user_id = message.from_user.id
    parts = message.text.split()
    pair = find_pair(user_id)

    if len(parts) > 1 and (pair is None or pair[3] is None):
        rows = query("SELECT id, user1, user2 FROM pairs WHERE code = ?", (parts[1],))
        if not rows or rows[0][2] is not None:
            bot.send_message(user_id, "Це запрошення вже не діє 🥲")
            return
        pair_id, owner, _ = rows[0]
        if owner == user_id:
            bot.send_message(user_id, "Це твоє посилання. Надішли його іншій людині.")
            return
        query("DELETE FROM pairs WHERE user1 = ? AND user2 IS NULL", (user_id,))
        query("UPDATE pairs SET user2 = ? WHERE id = ? AND user2 IS NULL", (user_id, pair_id))
        for uid in (owner, user_id):
            bot.send_message(uid, "Гніздечко готове. Тепер зігрівайте яйце разом!",
                             reply_markup=keyboard())
        return

    if pair is None:
        code = secrets.token_urlsafe(8)
        weights = [p[1] for p in PETS.values()]
        pet = random.choices(list(PETS), weights=weights)[0]
        query("INSERT INTO pairs (code, user1, pet) VALUES (?, ?, ?)", (code, user_id, pet))
        send_invite(user_id, code)
    elif pair[3] is None:
        send_invite(user_id, pair[1])
    else:
        bot.send_message(user_id, "Ви вже разом у гніздечку 🤍", reply_markup=keyboard())

def today():
    return datetime.now(ZoneInfo("Europe/Kyiv")).date().isoformat()

def warmed_today(pair_id, user_id):
    return bool(query("SELECT 1 FROM warms WHERE pair_id = ? AND user_id = ? AND day = ?",
                      (pair_id, user_id, today())))

def progress(pair_id, since="", log=None):
    days = [date.fromisoformat(r[0]) for r in query(
        "SELECT day FROM warms WHERE pair_id = ? AND day > ? GROUP BY day "
        "HAVING COUNT(*) = 2 ORDER BY day", (pair_id, since))]
    if log is not None and days:
        log.append(["Перший теплий день", str(days[0])])
    now = date.fromisoformat(today())
    streak, last = 0, None
    for i, d in enumerate(days):
        streak = streak + 1 if last and (d - last).days == 1 else 1
        last = d
        if streak == DAYS_TO_HATCH:
            care = len(days) - i - 1
            if log is not None:
                log.append(["Вилуплення", str(d)])
                for need, label in ((NEED[1], "Підліток"), (NEED[1] + NEED[2], "Дорослий")):
                    if care >= need:
                        log.append([label, str(days[i + need])])
            if care < NEED[1]:
                return 1, care
            care -= NEED[1]
            return (2, care) if care < NEED[2] else (3, NEED[3])
    alive = last and (now - last).days <= 1
    return 0, streak if alive else 0

def letters(pair_id, user_id):
    query("DELETE FROM letters WHERE updated < ?", (int(time.time()) - 86400,))
    result = {"mine": "", "partner": ""}
    for author, text in query("SELECT author_id, body FROM letters WHERE pair_id = ?", (pair_id,)):
        result["mine" if author == user_id else "partner"] = text
    return result

def state(user_id):
    pair = find_pair(user_id)
    if pair is None or pair[3] is None:
        return {"paired": False}
    pair_id, _, user1, user2, pet = pair
    partner = user2 if user_id == user1 else user1
    since, name = query("SELECT since, pet_name FROM pairs WHERE id = ?", (pair_id,))[0]
    log = []
    stage, days = progress(pair_id, since or "", log)
    last = query("SELECT MAX(day) FROM warms WHERE pair_id = ?", (pair_id,))[0][0]
    sad = bool(stage and last and (date.fromisoformat(today()) - date.fromisoformat(last)).days >= 2)
    done = {r[0] for r in query(
        "SELECT action FROM actions WHERE pair_id = ? AND user_id = ? AND day = ?",
        (pair_id, user_id, today()))}
    return {"paired": True, "stage": stage, "name": STAGES[stage],
            "days": days, "need": NEED[stage],
            "pet": PETS[pet][0] if stage else None,
            "me": warmed_today(pair_id, user_id),
            "partner": warmed_today(pair_id, partner),
            "actions": [[k, label, k in done] for k, label in ACTIONS[stage]],
            "letters": letters(pair_id, user_id),
            "petName": name or "", "sad": sad, "log": log,
            "total": len(query("SELECT day FROM warms WHERE pair_id = ? GROUP BY day HAVING COUNT(*) = 2", (pair_id,))),
            "garden": query("SELECT pet, name, day FROM garden WHERE pair_id = ? ORDER BY day", (pair_id,)),
            "moveAsked": bool(query("SELECT 1 FROM actions WHERE pair_id = ? AND day = ? AND action = 'move'",
                                    (pair_id, today())))}

def act(user_id, key):
    before = state(user_id)
    if not before["paired"] or key not in [a[0] for a in before["actions"]]:
        return before
    pair_id, _, user1, user2, _ = find_pair(user_id)
    query("INSERT INTO actions VALUES (?, ?, ?, ?) ON CONFLICT DO NOTHING",
          (pair_id, user_id, today(), key))
    if before["me"]:
        return state(user_id)
    query("INSERT INTO warms VALUES (?, ?, ?) ON CONFLICT DO NOTHING", (pair_id, user_id, today()))
    after = state(user_id)
    if after["stage"] > before["stage"]:
        news = (f"🐣 Трісь! З яйця вилупився: {after['pet']}!" if after["stage"] == 1
                else f"🌱 {after['pet']} росте! Тепер це {after['name']}.")
        for uid in (user1, user2):
            bot.send_message(uid, news)
    elif not after["partner"]:
        partner = user2 if user_id == user1 else user1
        bot.send_message(partner, "Твоя пара вже подбала про гніздечко. Твоя черга!",
                         reply_markup=open_button())
    return after

def write_letter(user_id, text):
    pair = find_pair(user_id)
    if pair is None or pair[3] is None:
        return state(user_id)
    pair_id, _, user1, user2, _ = pair
    text = text.strip()[:500]
    old = letters(pair_id, user_id)["mine"]
    if not text:
        query("DELETE FROM letters WHERE pair_id = ? AND author_id = ?", (pair_id, user_id))
    elif text != old:
        query("INSERT INTO letters VALUES (?, ?, ?, ?) ON CONFLICT (pair_id, author_id) "
              "DO UPDATE SET body = EXCLUDED.body, updated = EXCLUDED.updated",
              (pair_id, user_id, text, int(time.time())))
        if not old:
            bot.send_message(user2 if user_id == user1 else user1,
                             "💌 У гніздечку на тебе чекає лист", reply_markup=open_button())
    return state(user_id)

def set_name(user_id, text):
    pair = find_pair(user_id)
    text = text.strip()[:20]
    if pair and pair[3] and text and state(user_id)["stage"]:
        query("UPDATE pairs SET pet_name = ? WHERE id = ?", (text, pair[0]))
        bot.send_message(pair[3] if user_id == pair[2] else pair[2],
                         f"У вашої тваринки тепер ім’я: {text}", reply_markup=open_button())
    return state(user_id)

def move_to_garden(user_id):
    now = state(user_id)
    if not now["paired"] or now["stage"] != 3:
        return now
    pair_id, _, user1, user2, pet = find_pair(user_id)
    query("INSERT INTO actions VALUES (?, ?, ?, 'move') ON CONFLICT DO NOTHING", (pair_id, user_id, today()))
    votes = query("SELECT 1 FROM actions WHERE pair_id = ? AND day = ? AND action = 'move'", (pair_id, today()))
    if len(votes) < 2:
        bot.send_message(user2 if user_id == user1 else user1,
                         "Твоя пара пропонує переселити улюбленця в садочок. Згода сьогодні в щоденнику.",
                         reply_markup=open_button())
        return state(user_id)
    new_pet = random.choices(list(PETS), weights=[p[1] for p in PETS.values()])[0]
    query("INSERT INTO garden VALUES (?, ?, ?, ?)", (pair_id, PETS[pet][0], now["petName"], today()))
    query("UPDATE pairs SET pet = ?, pet_name = NULL, since = ? WHERE id = ?", (new_pet, today(), pair_id))
    for uid in (user1, user2):
        bot.send_message(uid, "Улюбленець тепер живе в садочку, а у гніздечку нове яйце!")
    return state(user_id)

def remind():
    if datetime.now(ZoneInfo("Europe/Kyiv")).hour < 20:
        return
    for pair_id, user1, user2 in query("SELECT id, user1, user2 FROM pairs WHERE user2 IS NOT NULL"):
        if not query("INSERT INTO reminders VALUES (?, ?) ON CONFLICT DO NOTHING RETURNING 1", (pair_id, today())):
            continue
        for uid in (user1, user2):
            if not warmed_today(pair_id, uid):
                try:
                    bot.send_message(uid, "Гніздечко чекає на тебе, загляни до кінця дня!",
                                     reply_markup=open_button())
                except Exception as error:
                    print("Нагадування не надіслано:", type(error).__name__)

def open_button():
    if not URL:
        return None
    kb = types.InlineKeyboardMarkup()
    kb.add(types.InlineKeyboardButton("Відкрити гніздечко", web_app=types.WebAppInfo(URL)))
    return kb

@bot.message_handler(func=lambda m: m.text in ("Зігріти", "Наше гніздечко"))
def actions(message):
    user_id = message.from_user.id
    s = state(user_id)
    if s["paired"] and message.text == "Зігріти":
        s = act(user_id, s["actions"][0][0])
    if not s["paired"]:
        text = "Спочатку потрібна пара. Натисни /start"
    else:
        who = s["pet"] or "Яйце"
        text = f"{who}, {s['name']}: {s['days']} з {s['need']} днів"
    bot.send_message(user_id, text, reply_markup=open_button())
