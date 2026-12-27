"""Ganijanov Shashka — Telegram bot (Russian draughts 8x8 + chat + auto-AI).

Setup:
    pip install -r requirements.txt
    Put your BotFather token in BOT_TOKEN env var or in token.txt next to bot.py
    python bot.py
"""
from __future__ import annotations

import asyncio
import copy
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from telegram import BotCommand, InlineKeyboardButton, InlineKeyboardMarkup, Update, WebAppInfo
from telegram.ext import (
    Application,
    ApplicationBuilder,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

from checkers import (
    DARK_SQUARES, RED, WHITE, CheckersGame, Move, choose_ai_move, is_dark,
    parse_move_code, rc, square_name,
)
from server import start_in_loop

BASE_DIR = Path(__file__).resolve().parent
DATA_FILE = BASE_DIR / "games.json"
TOKEN_FILE = BASE_DIR / "token.txt"
WEBAPP_URL_FILE = BASE_DIR / "webapp_url.txt"

USERS: dict[str, dict] = {}       # lowercase username -> {chat_id, name}
SESSIONS: dict[str, dict] = {}    # key -> session dict
LOCKS: dict[str, asyncio.Lock] = {}
MINIAPP_SERVER = None


def get_webapp_url() -> str:
    """Public HTTPS URL of the Mini App (env, file, or Render/Railway auto-detection)."""
    file_val = ""
    if WEBAPP_URL_FILE.exists():
        file_val = WEBAPP_URL_FILE.read_text(encoding="utf-8-sig").strip()
    for val in (
        os.environ.get("WEBAPP_URL", "").strip(),
        os.environ.get("RENDER_EXTERNAL_URL", "").strip(),
        ("https://" + os.environ["RAILWAY_PUBLIC_DOMAIN"].strip()) if os.environ.get("RAILWAY_PUBLIC_DOMAIN") else "",
        file_val,
    ):
        if val.startswith("https://"):
            return val.rstrip("/")
    return ""


# ---------------------------------------------------------------------------
# Persistence
# ---------------------------------------------------------------------------

def load_state() -> None:
    global USERS, SESSIONS
    if DATA_FILE.exists():
        try:
            data = json.loads(DATA_FILE.read_text(encoding="utf-8"))
            USERS = data.get("users", {})
            SESSIONS = data.get("sessions", {})
        except (OSError, ValueError):
            USERS, SESSIONS = {}, {}


def save_state() -> None:
    tmp = DATA_FILE.with_suffix(".tmp")
    tmp.write_text(
        json.dumps({"users": USERS, "sessions": SESSIONS}, ensure_ascii=False),
        encoding="utf-8",
    )
    tmp.replace(DATA_FILE)


def get_lock(key: str) -> asyncio.Lock:
    if key not in LOCKS:
        LOCKS[key] = asyncio.Lock()
    return LOCKS[key]


def game_of(session: dict) -> CheckersGame:
    return CheckersGame.from_dict(session["game"])


def put_game(session: dict, game: CheckersGame) -> None:
    session["game"] = game.to_dict()


def serialize_move(m: Move) -> dict:
    return {"path": list(m.path), "captured": list(m.captured), "promoted": m.promoted}


def deserialize_move(d: dict) -> Move:
    return Move(tuple(d["path"]), tuple(d["captured"]), d["promoted"])


def user_info(user) -> dict:
    return {
        "id": user.id,
        "name": user.full_name or (f"@{user.username}" if user.username else "O'yinchi"),
        "username": user.username,
    }


def remember_user(user) -> None:
    if user.username:
        USERS[user.username.lower()] = {"chat_id": user.id, "name": user.full_name or user.username}


def side_of(session: dict, user_id: int) -> str | None:
    for side in (RED, WHITE):
        p = session["players"].get(side)
        if p and p.get("id") == user_id:
            return side
    return None


def find_session_for_user(user_id: int, chat_id: int) -> dict | None:
    """Prefer a session matching this chat, then any active session of the user."""
    for s in SESSIONS.values():
        if s.get("chat_id") == chat_id and side_of(s, user_id):
            return s
    for s in SESSIONS.values():
        if side_of(s, user_id) and not game_of(s).winner:
            return s
    return None


def find_session_by_chat(chat_id: int) -> dict | None:
    for s in SESSIONS.values():
        if s.get("chat_id") == chat_id:
            return s
    return None


def find_session_by_message(chat_id: int, message_id: int, user_id: int) -> dict | None:
    for s in SESSIONS.values():
        for m in s["messages"]:
            if m["chat_id"] == chat_id and m["message_id"] == message_id:
                return s
    return find_session_by_chat(chat_id)


def make_session(
    key: str, mode: str, chat_id: int, red: dict | None, white: dict | None,
    solo_ai: bool = False,
) -> dict:
    session = {
        "key": key,
        "mode": mode,
        "chat_id": chat_id,
        "players": {"r": red, "w": white},
        "auto": {"r": False, "w": False},
        "solo_ai": solo_ai,
        "partials": {"r": None, "w": None},
        "messages": [],   # list of {"chat_id": int, "message_id": int, "perspective": "r"/"w"}
        "game": CheckersGame().to_dict(),
        "moves": [],
    }
    SESSIONS[key] = session
    save_state()
    return session


# ---------------------------------------------------------------------------
# Board rendering
# ---------------------------------------------------------------------------

PIECE_SYMBOLS = {"r": "🔴", "R": "♚", "w": "⚪", "W": "♔"}
COL_LETTERS = "abcdefgh"


def next_targets(session: dict, side: str) -> tuple[set[int], bool]:
    partial = session["partials"].get(side)
    if not partial:
        return set(), False
    step = len(partial["path"])
    targets = {m["path"][step] for m in partial["candidates"] if len(m["path"]) > step}
    is_capture = any(m["captured"] for m in partial["candidates"])
    return targets, is_capture


def render_board(session: dict, perspective: str = RED) -> tuple[str, InlineKeyboardMarkup]:
    game = game_of(session)
    red = session["players"].get(RED)
    white = session["players"].get(WHITE)
    red_name = red["name"] if red else "…"
    white_name = white["name"] if white else "👤 Kutilyapti"
    flip = perspective == WHITE
    partial = session["partials"].get(perspective)
    targets, target_is_capture = next_targets(session, perspective)

    lines = [
        "🏁 Ganijanov Shashka  ·  Rus 8×8",
        f"🔴 {red_name}   vs   ⚪ {white_name}",
    ]
    if game.winner == "draw":
        lines.append("🤝 Durang!")
    elif game.winner:
        win_name = red_name if game.winner == RED else white_name
        lines.append(f"🏆 G'olib: {win_name}!")
    else:
        turn_name = red_name if game.turn == RED else white_name
        lines.append(f"▶️ Navbat: {'🔴' if game.turn == RED else '⚪'} {turn_name}")
    rm, rk, wm, wk = game.counts()
    lines.append(f"Shashkalar: 🔴 {rm + rk} ({rk} dama) · ⚪ {wm + wk} ({wk} dama)")
    if game.last_move:
        lines.append(f"Oxirgi yurish: `{game.last_move.notation()}`")
    if session["auto"].get(RED) or session["auto"].get(WHITE):
        autos = []
        if session["auto"].get(RED):
            autos.append("🔴")
        if session["auto"].get(WHITE):
            autos.append("⚪")
        lines.append(f"🤖 Avto-AI: {' '.join(autos)} o'rnida o'ynaydi")
    if session["partials"].get(RED) or session["partials"].get(WHITE):
        lines.append("🎯 Yutishni davom ettiring / katakni tanlang")
    lines.append("")
    lines.append("Katakka bosing yoki kod yozing: c3-d4, c3:e5:g7")

    keyboard: list[list[InlineKeyboardButton]] = []
    # Column header row
    cols = list(reversed(COL_LETTERS)) if flip else list(COL_LETTERS)
    keyboard.append([InlineKeyboardButton(c.upper(), callback_data="noop") for c in cols])

    for dr in range(8):
        row = []
        for dc in range(8):
            r, c = (7 - dr, 7 - dc) if flip else (dr, dc)
            sq = r * 8 + c
            if not is_dark(r, c):
                row.append(InlineKeyboardButton("▫️", callback_data="noop"))
                continue
            piece = game.board[sq]
            symbol = PIECE_SYMBOLS.get(piece, "·")
            if partial and partial["start"] == sq:
                symbol = "🟠" if perspective == RED else "🟡"
            elif sq in targets:
                symbol = "🎯" if target_is_capture else "🟢"
            row.append(InlineKeyboardButton(symbol, callback_data=f"s:{r}:{c}"))
        keyboard.append(row)

    auto_on = session["auto"].get(perspective, False)
    controls: list[InlineKeyboardButton] = [
        InlineKeyboardButton(f"🤖 Avto: {'ON' if auto_on else 'OFF'}", callback_data="auto"),
        InlineKeyboardButton("💡 Maslahat", callback_data="hint"),
    ]
    if white is None and session["mode"] == "group":
        controls.append(InlineKeyboardButton("⚪ Oq bo'lib o'ynash", callback_data="join"))
    else:
        controls.append(InlineKeyboardButton("🔄 Yangi", callback_data="new"))
    keyboard.append(controls)
    return "\n".join(lines), InlineKeyboardMarkup(keyboard)


async def redraw(session: dict, context: ContextTypes.DEFAULT_TYPE) -> None:
    game = game_of(session)
    for msg in session["messages"]:
        text, markup = render_board(session, msg["perspective"])
        try:
            if game.winner:
                # Remove inline keyboard when the game is over to prevent stale taps.
                await context.bot.edit_message_text(
                    chat_id=msg["chat_id"],
                    message_id=msg["message_id"],
                    text=text,
                    reply_markup=None,
                )
            else:
                await context.bot.edit_message_text(
                    chat_id=msg["chat_id"],
                    message_id=msg["message_id"],
                    text=text,
                    reply_markup=markup,
                )
        except Exception:
            pass  # message edited by user or too old — ignore


async def send_board(
    session: dict, chat_id: int, perspective: str, context: ContextTypes.DEFAULT_TYPE
) -> None:
    text, markup = render_board(session, perspective)
    msg = await context.bot.send_message(
        chat_id=chat_id, text=text, reply_markup=markup
    )
    session["messages"].append(
        {"chat_id": chat_id, "message_id": msg.message_id, "perspective": perspective}
    )
    save_state()


async def notify_chat(session: dict, text: str, context: ContextTypes.DEFAULT_TYPE) -> None:
    """In duel mode, relay messages/moves between the two private chats."""
    if session["mode"] != "duel":
        return
    for side in (RED, WHITE):
        p = session["players"].get(side)
        if p:
            try:
                await context.bot.send_message(chat_id=p["id"], text=text)
            except Exception:
                pass


# ---------------------------------------------------------------------------
# Move application + auto AI
# ---------------------------------------------------------------------------

async def apply_move(
    session: dict, move: Move, context: ContextTypes.DEFAULT_TYPE
) -> None:
    game = game_of(session)
    actor = "🔴" if game.turn == RED else "⚪"
    game.apply(move)
    put_game(session, game)
    session["partials"] = {"r": None, "w": None}
    session["moves"].append(move.notation())
    save_state()
    await notify_chat(session, f"{actor} {move.notation()}", context)
    await redraw(session, context)
    if game.winner:
        result = "🤝 Durang!" if game.winner == "draw" else "🏆 G'olib " + (
            "🔴" if game.winner == RED else "⚪"
        )
        await notify_chat(session, result + " Yangi o'yin: /newgame yoki /solo", context)
    await maybe_auto(session, context)


async def maybe_auto(session: dict, context: ContextTypes.DEFAULT_TYPE) -> None:
    for _ in range(80):
        game = game_of(session)
        if game.winner:
            return
        side = game.turn
        is_ai = (session["solo_ai"] and side == WHITE) or session["auto"].get(side, False)
        if not is_ai:
            return
        await asyncio.sleep(0.3)
        move = await asyncio.to_thread(choose_ai_move, game, 0.55)
        if move is None:
            return
        await apply_move(session, move, context)


# ---------------------------------------------------------------------------
# Handlers
# ---------------------------------------------------------------------------

HELP_TEXT = """👋 Ganijanov Shashka botiga xush kelibsiz!

Rus shashkasi (8×8), internet orqali ikki kishi o'ynaydi va ichida chat bor.

🎮 Mini App: bot ichidagi ilovada random o'yinchi toping yoki do'stingizni @username bilan qidiring — katakli taxta, chat va Avto-AI shu yerda ishlaydi.

Sherigingiz bilan o'ynash:
• Guruhda: botni guruhga qo'shing va /newgame yozing — ikkinchi kishi «⚪ Oq bo'lib o'ynash» tugmasini bosadi. Guruh chatining o'zi chat vazifasini bajaradi.
• Shaxsiy chatda: ikkalangiz /start qiling, keyin /duel @sherig_username yozing. Bot har biringizga taxtani yuboradi, yozgan xabarlaringiz raqibga yetib boradi.

Avto-AI (siz o'rnida yutadi):
• /auto — AI sizning navbatingizda o'zingiz o'rnida eng kuchli yurishni qiladi.
• /hint — eng yaxshi yurishni ko'rsatadi.
• /move c3-d4 yoki shunchaki c3-d4 — kod bilan yurish.
• /solo — AI'ga qarshi yolg'iz mashq.
• /rules — qoidalar.

Taxtadagi kataklarni bosib ham yurish mumkin: avval shashkani, keyin katakni tanlang."""

RULES_TEXT = """📜 Rus shashkasi qoidalari (8×8)
• Oddiy shashka faqat oldinga yuradi, lekin oldinga ham, orqaga ham yuta oladi.
• Dama (♚ / ♔) diagonal bo'ylab istalgan masofaga yuradi va uzoqdan yutadi.
• Yutish majburiy. Bir necha imkon bo'lsa, eng ko'p shashka yutadigan yo'l tanlanadi.
• Ko'p yutish boshlansa, oxirigacha davom ettirish shart.
• Oxirgi qatorga yetgan shashka damaga aylanadi va yurish tugaydi.
• Raqib yurish qila olmasa — yutqazdi.

Yurish kodlari: c3-d4 (oddiy), c3:e5:g7 (ko'p yutish), yoki qisqa c3:g7."""

BOT_USERNAME: str | None = None


def miniapp_markup() -> InlineKeyboardMarkup | None:
    url = get_webapp_url()
    if not url:
        return None
    return InlineKeyboardMarkup([[
        InlineKeyboardButton("🎮 Mini App'da o'ynash", web_app=WebAppInfo(url=url))
    ]])


async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    remember_user(user)
    await update.message.reply_text(HELP_TEXT, parse_mode=None, reply_markup=miniapp_markup())
    args = context.args or []
    if args and args[0].startswith("duel_"):
        try:
            inviter_id = int(args[0].split("_", 1)[1])
            sender = user.full_name or "Do'stingiz"
            await context.bot.send_message(
                chat_id=inviter_id,
                text=f"🎮 {sender} sizning taklifingiz orqali Mini App'ga kirdi! "
                     "Mini App'ni ochib, u bilan o'ynang.",
                reply_markup=miniapp_markup(),
            )
        except Exception:
            pass
    if update.effective_chat.type == "private" and user.username:
        global BOT_USERNAME
        if BOT_USERNAME:
            await update.message.reply_text(
                f"🔗 Sherigingizga ulanish havolasi: https://t.me/{BOT_USERNAME}?start=duel\n"
                "U `/start` bosgach, siz `/duel @unin_username` yozing."
            )


async def cmd_help(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.message.reply_text(HELP_TEXT, parse_mode=None, reply_markup=miniapp_markup())


async def cmd_rules(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.message.reply_text(RULES_TEXT, parse_mode=None)


async def cmd_newgame(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    chat = update.effective_chat
    remember_user(user)
    key = f"g:{chat.id}"
    existing = SESSIONS.get(key)
    if existing and not game_of(existing).winner and existing["players"].get(WHITE):
        await update.message.reply_text(
            "Bu guruhda o'yin davom etmoqda. Yangi o'yin uchun /restart yozing."
        )
        return
    if existing:
        SESSIONS.pop(key, None)
    session = make_session(key, "group", chat.id, user_info(user), None)
    await send_board(session, chat.id, RED, context)
    await update.message.reply_text(
        "🎮 Yangi partiya! Ikkinchi o'yinchi «⚪ Oq bo'lib o'ynash» tugmasini bossin.\n"
        "AI bilan yolg'iz o'ynash uchun: /solo"
    )


async def cmd_solo(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    chat = update.effective_chat
    remember_user(user)
    key = f"solo:{chat.id}:{user.id}"
    SESSIONS.pop(key, None)
    session = make_session(
        key, "solo", chat.id, user_info(user),
        {"id": -1, "name": "🤖 AI", "username": None}, solo_ai=True,
    )
    await send_board(session, chat.id, RED, context)
    await update.message.reply_text(
        "🤖 Siz 🔴 qizil, AI ⚪ oq tomonda. /auto bilan AI o'zingiz o'rnida ham o'ynay oladi."
    )


async def cmd_duel(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    remember_user(user)
    args = context.args or []
    if not args:
        await update.message.reply_text(
            "Sherigingizni kiriting: `/duel @username`\n"
            "Ikkalangiz avval botni /start qilgan bo'lishingiz kerak.",
            parse_mode=None,
        )
        return
    target_name = args[0].lstrip("@").lower()
    target = USERS.get(target_name)
    if not target:
        await update.message.reply_text(
            f"@{target_name} hozircha botni /start qilmagan. "
            "Unga bot havolasini yuboring, so'ng qayta urining."
        )
        return
    if target["chat_id"] == user.id:
        await update.message.reply_text("O'zingiz bilan emas, /solo dan foydalaning 😊")
        return
    key = f"duel:{min(user.id, target['chat_id'])}:{max(user.id, target['chat_id'])}"
    SESSIONS.pop(key, None)
    red_info = user_info(user)
    white_info = {"id": target["chat_id"], "name": target["name"], "username": target_name}
    session = make_session(key, "duel", user.id, red_info, white_info)
    await send_board(session, red_info["id"], RED, context)
    await send_board(session, white_info["id"], WHITE, context)
    await context.bot.send_message(
        chat_id=red_info["id"],
        text="🎮 Duel boshlandi! Siz 🔴 qizil tomondasiz. Yozgan xabarlaringiz raqibga yuboriladi. "
             "Avto-AI: /auto",
    )
    await context.bot.send_message(
        chat_id=white_info["id"],
        text="🎮 Duel boshlandi! Siz ⚪ oq tomondasiz. Yozgan xabarlaringiz raqibga yuboriladi. "
             "Avto-AI: /auto",
    )


async def cmd_auto(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    session = find_session_for_user(user.id, update.effective_chat.id)
    if not session:
        await update.message.reply_text("Avval /newgame, /duel yoki /solo bilan o'yin boshlang.")
        return
    side = side_of(session, user.id)
    if not side:
        await update.message.reply_text("Siz bu partiyada o'ynamayapsiz.")
        return
    session["auto"][side] = not session["auto"][side]
    save_state()
    enabled = session["auto"][side]
    await update.message.reply_text(
        f"🤖 Avto-AI {'YOQILDI' if enabled else 'O‘CHIRILDI'}: "
        + ("endi AI siz o'rnida yuradi va yutishga harakat qiladi ✅" if enabled
           else "endi o'zingiz yurishingiz mumkin")
    )
    await redraw(session, context)
    if enabled and game_of(session).turn == side:
        async with get_lock(session["key"]):
            await maybe_auto(session, context)


async def cmd_hint(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    session = find_session_for_user(update.effective_user.id, update.effective_chat.id)
    if not session:
        await update.message.reply_text("Avval o'yin boshlang.")
        return
    game = game_of(session)
    if game.winner:
        await update.message.reply_text("O'yin tugagan.")
        return
    move = await asyncio.to_thread(choose_ai_move, game, 0.6)
    if move:
        await update.message.reply_text(
            f"💡 Eng yaxshi yurish: `{move.notation()}`"
            + (" (yutish!)" if move.captured else ""),
            parse_mode=None,
        )


async def cmd_restart(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    session = find_session_for_user(update.effective_user.id, update.effective_chat.id) \
        or find_session_by_chat(update.effective_chat.id)
    if not session:
        await update.message.reply_text("Yangi o'yin uchun /newgame yozing.")
        return
    session["game"] = CheckersGame().to_dict()
    session["partials"] = {"r": None, "w": None}
    session["moves"] = []
    save_state()
    await redraw(session, context)
    await notify_chat(session, "🔄 Yangi partiya boshlandi!", context)
    await maybe_auto(session, context)


async def cmd_board(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    session = find_session_for_user(user.id, update.effective_chat.id)
    if not session:
        await update.message.reply_text("Avval /newgame yoki /duel bilan o'yin boshlang.")
        return
    perspective = side_of(session, user.id) or RED
    await send_board(session, update.effective_chat.id, perspective, context)


def handle_square_sync(session: dict, side: str, sq: int) -> str:
    """Mutate session for a board tap; returns feedback message (empty = ok)."""
    game = game_of(session)
    if game.winner:
        return "O'yin tugagan. Yangisi: /restart"
    if game.turn != side:
        return "Hozir raqibingiz navbati ⏳"
    moves = game.legal_moves()
    partial = session["partials"].get(side)

    if not partial:
        cands = [serialize_move(m) for m in moves if m.path[0] == sq]
        if not cands:
            if any(m.captured for m in moves):
                return "⚠️ Majburiy yutish kerak! 🎯 belgilangan katakni bosing."
            return "Bu shashka hozir yura olmaydi."
        if len(cands) == 1 and len(cands[0]["path"]) == 2 and not cands[0]["captured"]:
            return ""  # apply immediately below
        session["partials"][side] = {"start": sq, "path": [sq], "candidates": cands}
        save_state()
        return ""

    step = len(partial["path"])
    cands = [m for m in partial["candidates"] if len(m["path"]) > step and m["path"][step] == sq]
    if not cands:
        return "Noto'g'ri katak. 🟢 yoki 🎯 belgilangan katakni tanlang."
    partial["path"].append(sq)
    partial["candidates"] = cands
    finished = [m for m in cands if len(m["path"]) == len(partial["path"])]
    if finished:
        session["partials"][side] = None
        save_state()
        return ""
    save_state()
    return "Yutishni davom ettiring! 🎯"


async def on_button(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    user = query.from_user
    remember_user(user)
    data = query.data or ""
    await query.answer()

    if data == "noop":
        return

    session = find_session_by_message(
        query.message.chat_id, query.message.message_id, user.id
    )
    if not session:
        await query.answer("Bu o'yin eskirgan. /newgame bilan yangisini boshlang.", show_alert=True)
        return

    async with get_lock(session["key"]):
        if data == "join":
            if session["players"].get(WHITE):
                await query.answer("Oq tomon allaqachon band.", show_alert=True)
                return
            session["players"][WHITE] = user_info(user)
            save_state()
            await redraw(session, context)
            await query.answer("⚪ Oq tomonda o'ynashni boshladingiz!")
            return

        side = side_of(session, user.id)
        if not side:
            await query.answer("Siz bu partiyada o'ynamayapsiz.", show_alert=True)
            return

        if data == "auto":
            session["auto"][side] = not session["auto"][side]
            save_state()
            await redraw(session, context)
            if session["auto"][side] and game_of(session).turn == side:
                await maybe_auto(session, context)
            return

        if data == "hint":
            move = await asyncio.to_thread(choose_ai_move, game_of(session), 0.6)
            if move:
                await query.answer(f"💡 Eng yaxshi yurish: {move.notation()}", show_alert=True)
            return

        if data == "new":
            session["game"] = CheckersGame().to_dict()
            session["partials"] = {"r": None, "w": None}
            session["moves"] = []
            save_state()
            await redraw(session, context)
            await notify_chat(session, "🔄 Yangi partiya boshlandi!", context)
            await maybe_auto(session, context)
            return

        if data.startswith("s:"):
            _, r_s, c_s = data.split(":")
            sq = int(r_s) * 8 + int(c_s)
            game = game_of(session)
            prev_partial = copy.deepcopy(session["partials"].get(side))
            feedback = handle_square_sync(session, side, sq)
            chosen = None
            if not feedback:
                if prev_partial is None:
                    # Piece had exactly one quiet destination: move applied immediately.
                    cands = [
                        m for m in game.legal_moves()
                        if m.path[0] == sq and len(m.path) == 2 and not m.captured
                    ]
                    if len(cands) == 1:
                        chosen = cands[0]
                else:
                    path = tuple(prev_partial["path"]) + (sq,)
                    for m in game.legal_moves():
                        if m.path == path:
                            chosen = m
                            break
            if chosen is not None:
                await apply_move(session, chosen, context)
            else:
                await redraw(session, context)
            if feedback:
                await query.answer(feedback, show_alert=False)


async def on_message(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    chat = update.effective_chat
    remember_user(user)
    text = (update.message.text or "").strip()
    if not text:
        return

    session = find_session_for_user(user.id, chat.id)
    if not session:
        if chat.type == "private":
            await update.message.reply_text(
                "Yordam uchun /help • Sherigingiz bilan o'ynash: /duel @username • "
                "AI'ga qarshi: /solo"
            )
        return

    side = side_of(session, user.id)
    if not side:
        return

    async with get_lock(session["key"]):
        game = game_of(session)
        # In duel mode, plain text always relays to the partner (even off-turn / after game).
        if session["mode"] == "duel" and not text.startswith("/") and not parse_move_code(game, text):
            partner = WHITE if side == RED else RED
            sender = user.full_name or "O'yinchi"
            try:
                await context.bot.send_message(
                    chat_id=session["players"][partner]["id"],
                    text=f"💬 {sender}: {text}",
                )
            except Exception:
                pass
            return
        if game.winner:
            await update.message.reply_text("O'yin tugagan. /restart bilan yangi o'yin boshlang.")
            return
        if game.turn != side:
            if session["auto"].get(side):
                await update.message.reply_text("AI siz o'rnida yurishni tayyorlamoqda ⏳")
            else:
                await update.message.reply_text("Hozir raqibingiz navbati ⏳")
            return
        move = parse_move_code(game, text)
        if move:
            await apply_move(session, move, context)
            return
        if text.startswith("/"):
            return
        await update.message.reply_text(
            "Yurish kodi yozing (masalan c3-d4), yoki taxtadagi kataklarni bosing. "
            "Guruhda oddiy chat uchun guruh xabaridan foydalaning.",
        )


async def cmd_move(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    session = find_session_for_user(user.id, update.effective_chat.id)
    if not session:
        await update.message.reply_text("Avval /newgame yoki /duel bilan o'yin boshlang.")
        return
    side = side_of(session, user.id)
    if not side:
        await update.message.reply_text("Siz bu partiyada o'ynamayapsiz.")
        return
    code = " ".join(context.args or [])
    async with get_lock(session["key"]):
        game = game_of(session)
        if game.winner:
            await update.message.reply_text("O'yin tugagan.")
            return
        if game.turn != side:
            await update.message.reply_text("Hozir raqibingiz navbati ⏳")
            return
        move = parse_move_code(game, code)
        if not move:
            await update.message.reply_text(
                "Kod noto'g'ri. Masalan: c3-d4 yoki c3:e5:g7"
            )
            return
        await apply_move(session, move, context)


async def post_init(app: Application) -> None:
    global BOT_USERNAME, MINIAPP_SERVER
    BOT_USERNAME = (await app.bot.get_me()).username
    port = int(os.environ.get("PORT", "8080"))
    MINIAPP_SERVER = start_in_loop(
        get_token(), port, dev_mode=os.environ.get("DEV_MODE", "0") == "1", bot=app
    )
    print(f"Mini App server: http://localhost:{port} | URL: {get_webapp_url() or 'sozlanmagan'}", flush=True)
    await app.bot.set_my_commands([
        BotCommand("start", "Boshlash va yo'riqnoma"),
        BotCommand("newgame", "Guruhda yangi o'yin"),
        BotCommand("duel", "Shaxsiy duel: /duel @username"),
        BotCommand("solo", "AI'ga qarshi o'ynash"),
        BotCommand("auto", "Avto-AI ni yoqish/o'chirish"),
        BotCommand("hint", "Eng yaxshi yurish"),
        BotCommand("move", "Kod bilan yurish: /move c3-d4"),
        BotCommand("board", "Taxtani qayta yuborish"),
        BotCommand("restart", "Partiyani qayta boshlash"),
        BotCommand("rules", "Qoidalar"),
        BotCommand("help", "Yordam"),
    ])


def get_token() -> str:
    token = os.environ.get("BOT_TOKEN", "").strip()
    if not token and TOKEN_FILE.exists():
        token = TOKEN_FILE.read_text(encoding="utf-8-sig").strip()
    if not token:
        raise RuntimeError(
            "BOT_TOKEN topilmadi. @BotFather'dan token olib, BOT_TOKEN muhit o'zgaruvchisiga "
            "yoki token.txt fayliga yozing."
        )
    return token


async def post_shutdown(app: Application) -> None:
    global MINIAPP_SERVER
    if MINIAPP_SERVER:
        await MINIAPP_SERVER.stop()
        MINIAPP_SERVER = None


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    load_state()
    app = (ApplicationBuilder().token(get_token())
           .post_init(post_init).post_shutdown(post_shutdown).build())
    app.add_handler(CommandHandler("start", cmd_start))
    app.add_handler(CommandHandler("help", cmd_help))
    app.add_handler(CommandHandler("rules", cmd_rules))
    app.add_handler(CommandHandler("newgame", cmd_newgame))
    app.add_handler(CommandHandler("play", cmd_newgame))
    app.add_handler(CommandHandler("solo", cmd_solo))
    app.add_handler(CommandHandler("duel", cmd_duel))
    app.add_handler(CommandHandler("auto", cmd_auto))
    app.add_handler(CommandHandler("hint", cmd_hint))
    app.add_handler(CommandHandler("restart", cmd_restart))
    app.add_handler(CommandHandler("board", cmd_board))
    app.add_handler(CommandHandler("move", cmd_move))
    app.add_handler(CallbackQueryHandler(on_button))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, on_message))
    print("Ganijanov Shashka boti ishga tushdi ✅")
    app.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
