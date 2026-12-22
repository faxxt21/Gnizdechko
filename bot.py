import os
import random
import secrets
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import psycopg
import telebot
from telebot import types

BASE = Path(__file__).parent
# секрети живуть у налаштуваннях сервера, а не у файлах
TOKEN = os.environ["BOT_TOKEN"].strip()
DB_URL = os.environ["DATABASE_URL"].strip()
DAYS_TO_HATCH = 3

# код: (назва, шанс)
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


def find_pair(user_id):
    rows = query("SELECT id, code, user1, user2, pet FROM pairs "
                 "WHERE user1 = ? OR user2 = ?", (user_id, user_id))
    return rows[0] if rows else None


def shared_days(pair_id):
    # дні, коли яйце зігріли обоє
    return len(query("SELECT day FROM warms WHERE pair_id = ? "
                     "GROUP BY day HAVING COUNT(*) = 2", (pair_id,)))


def keyboard():
    kb = types.ReplyKeyboardMarkup(resize_keyboard=True)
    kb.add("🔥 Зігріти", "🥚 Наше гніздечко")
    return kb


def send_invite(chat_id, code):
    link = f"https://t.me/{bot.get_me().username}?start={code}"
    bot.send_message(chat_id, f"У тебе є яйце 🥚 Надішли це посилання своїй людині:\n{link}")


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
            bot.send_message(user_id, "Це твоє посилання. Надішли його іншій людині 🙂")
            return
        query("DELETE FROM pairs WHERE user1 = ? AND user2 IS NULL", (user_id,))
        query("UPDATE pairs SET user2 = ? WHERE id = ? AND user2 IS NULL", (user_id, pair_id))
        for uid in (owner, user_id):
            bot.send_message(uid, "Гніздечко готове 🪺 Тепер зігрівайте яйце разом!",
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


def state(user_id):
    pair = find_pair(user_id)
    if pair is None or pair[3] is None:
        return {"paired": False}
    pair_id, _, user1, user2, pet = pair
    partner = user2 if user_id == user1 else user1
    days = shared_days(pair_id)
    hatched = days >= DAYS_TO_HATCH
    return {"paired": True, "days": days, "need": DAYS_TO_HATCH,
            "me": warmed_today(pair_id, user_id),
            "partner": warmed_today(pair_id, partner),
            "pet": PETS[pet][0] if hatched else None}


def warm(user_id):
    before = state(user_id)
    if not before["paired"] or before["pet"] or before["me"]:
        return before
    pair_id, _, user1, user2, _ = find_pair(user_id)
    query("INSERT INTO warms VALUES (?, ?, ?) ON CONFLICT DO NOTHING", (pair_id, user_id, today()))
    after = state(user_id)
    if after["pet"]:
        for uid in (user1, user2):
            bot.send_message(uid, f"🐣 Трісь! З яйця вилупився: {after['pet']}!")
    elif not after["partner"]:
        partner = user2 if user_id == user1 else user1
        bot.send_message(partner, "Твоя пара вже зігріла яйце. Твоя черга 🔥",
                         reply_markup=open_button())
    return after


def open_button():
    if not URL:
        return None
    kb = types.InlineKeyboardMarkup()
    kb.add(types.InlineKeyboardButton("🪺 Відкрити гніздечко", web_app=types.WebAppInfo(URL)))
    return kb


@bot.message_handler(func=lambda m: m.text in ("🔥 Зігріти", "🥚 Наше гніздечко"))
def actions(message):
    user_id = message.from_user.id
    s = warm(user_id) if message.text == "🔥 Зігріти" else state(user_id)
    if not s["paired"]:
        text = "Спочатку потрібна пара. Натисни /start"
    elif s["pet"]:
        text = f"У вашому гніздечку живе {s['pet']} 🤍"
    else:
        text = f"🥚 Спільних теплих днів: {s['days']} з {s['need']}"
    bot.send_message(user_id, text, reply_markup=open_button())