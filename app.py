import hashlib
import hmac
import json
import time
from urllib.parse import parse_qsl
import telebot
from flask import Flask, abort, jsonify, request, send_file
from bot import BASE, TOKEN, URL, bot, init_db, act, state, types, write_letter, choose, invite_link, leave_nest, open_nests, remember, move_to_garden, remind, set_name
app = Flask(__name__)
SECRET = hashlib.sha256(TOKEN.encode()).hexdigest()
init_db()

def current_user():
    data = dict(parse_qsl(request.headers.get("X-Init-Data", "")))
    received = data.pop("hash", "")
    check = "\n".join(f"{k}={v}" for k, v in sorted(data.items()))
    key = hmac.new(b"WebAppData", TOKEN.encode(), hashlib.sha256).digest()
    expected = hmac.new(key, check.encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, received):
        abort(403)
    if time.time() - int(data["auth_date"]) > 86400:
        abort(403)
    user = json.loads(data["user"])
    remember(user["id"], user.get("first_name", ""))
    return user["id"]

@app.get("/")
def index():
    return send_file(BASE / "index.html")

@app.get("/api/state")
def api_state():
    return jsonify(state(current_user()))

@app.post("/api/act/<key>")
def api_act(key):
    return jsonify(act(current_user(), key))

@app.post("/api/letter")
def api_letter():
    user_id = current_user()
    data = request.get_json(silent=True) or {}
    return jsonify(write_letter(user_id, str(data.get("text", ""))))

@app.post("/api/name")
def api_name():
    user_id = current_user()
    data = request.get_json(silent=True) or {}
    return jsonify(set_name(user_id, str(data.get("text", ""))))

@app.post("/api/move")
def api_move():
    return jsonify(move_to_garden(current_user()))

@app.get("/remind")
def api_remind():
    remind()
    return "ok"

@app.post("/api/nest/<action>")
def api_nest(action):
    user_id = current_user()
    if action == "new":
        return jsonify(state(user_id) | {"invite": invite_link(user_id)})
    if action == "leave":
        return jsonify(leave_nest(user_id))
    if action.isdigit() and int(action) in [n[0] for n in open_nests(user_id)]:
        choose(user_id, int(action))
    return jsonify(state(user_id))

@app.post("/webhook")
def webhook():
    if request.headers.get("X-Telegram-Bot-Api-Secret-Token") != SECRET:
        abort(403)
    bot.process_new_updates([telebot.types.Update.de_json(request.get_data(as_text=True))])
    return "ok"

if URL:
    bot.set_webhook(url=f"{URL}/webhook", secret_token=SECRET)
    bot.set_chat_menu_button(menu_button=types.MenuButtonWebApp(
        "Гніздечко", types.WebAppInfo(URL)))
