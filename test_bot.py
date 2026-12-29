"""Integration tests for bot handlers with a fake Telegram API. Run: python test_bot.py"""
import asyncio
import sys
import types
import unittest
from pathlib import Path
from unittest.mock import patch

import bot
from checkers import RED, WHITE, parse_square


class FakeUser:
    def __init__(self, id, name, username=None):
        self.id = id
        self.full_name = name
        self.username = username


class FakeChat:
    def __init__(self, id, type="private"):
        self.id = id
        self.type = type


CURRENT_BOT = None


class FakeMessage:
    def __init__(self, chat, text="", user=None, message_id=None):
        self.chat = chat
        self.text = text
        self.from_user = user
        self.message_id = message_id or 1000 + chat.id
        self.chat_id = chat.id

    async def reply_text(self, text, **kwargs):
        return await CURRENT_BOT.send_message(self.chat.id, text, **kwargs)


class FakeUpdate:
    def __init__(self, chat, text="", user=None, message_id=None):
        self.effective_chat = chat
        self.effective_user = user or FakeUser(1, "Aziz", "aziz")
        self.message = FakeMessage(chat, text, self.effective_user, message_id)
        self.callback_query = None


class FakeCallbackQuery:
    def __init__(self, update, data):
        self.from_user = update.effective_user
        self.message = update.message
        self.data = data
        self.answered = []

    async def answer(self, text="", show_alert=False):
        self.answered.append((text, show_alert))


class FakeBot:
    def __init__(self):
        self.sent = []
        self.edited = []
        self.counter = 5000

    async def send_message(self, chat_id, text, reply_markup=None, **kwargs):
        self.counter += 1
        self.sent.append((chat_id, text, reply_markup))
        msg = types.SimpleNamespace(message_id=self.counter, chat_id=chat_id)
        return msg

    async def edit_message_text(self, chat_id, message_id, text, reply_markup=None, **kwargs):
        self.edited.append((chat_id, message_id, text, reply_markup))


class FakeContext:
    def __init__(self, args=None):
        global CURRENT_BOT
        self.bot = FakeBot()
        CURRENT_BOT = self.bot
        self.args = args or []


def sq_code(sq):
    from checkers import rc, square_name
    return square_name(sq)


class TestBotFlow(unittest.TestCase):
    def setUp(self):
        bot.USERS.clear()
        bot.SESSIONS.clear()
        bot.LOCKS.clear()
        bot.DATA_FILE = Path(__file__).with_name("test_games.json")
        if bot.DATA_FILE.exists():
            bot.DATA_FILE.unlink()

    def tearDown(self):
        if bot.DATA_FILE.exists():
            bot.DATA_FILE.unlink()

    def test_solo_move_by_buttons(self):
        ctx = FakeContext()
        upd = FakeUpdate(FakeChat(100), user=FakeUser(100, "Aziz", "aziz"))
        asyncio.run(bot.cmd_solo(upd, ctx))
        key = f"solo:100:100"
        session = bot.SESSIONS[key]
        self.assertEqual(session["mode"], "solo")
        self.assertEqual(len(session["messages"]), 1)

        # Tap red piece c3 (r=5, c=2), then destination d4 (r=4, c=3)
        for r, c in [(5, 2), (4, 3)]:
            u = FakeUpdate(FakeChat(100), user=upd.effective_user)
            u.callback_query = FakeCallbackQuery(u, f"s:{r}:{c}")
            asyncio.run(bot.on_button(u, ctx))
            self.assertEqual(len(u.callback_query.answered), 1)

        game = bot.game_of(session)
        self.assertEqual(game.ply, 2)  # player + AI reply
        self.assertEqual(game.turn, RED)
        self.assertIsNone(game.board[parse_square("c3")])

    def test_move_code(self):
        ctx = FakeContext(["c3-d4"])
        upd = FakeUpdate(FakeChat(200), user=FakeUser(200, "Bob", "bob"))
        asyncio.run(bot.cmd_solo(upd, ctx))
        asyncio.run(bot.cmd_move(upd, ctx))
        session = bot.SESSIONS["solo:200:200"]
        self.assertEqual(bot.game_of(session).ply, 2)

    def test_start_shows_visitor_counter(self):
        import stats
        stats.STATS_FILE = Path(__file__).with_name("test_visitors.json")
        if stats.STATS_FILE.exists():
            stats.STATS_FILE.unlink()
        try:
            ctx = FakeContext()
            asyncio.run(bot.cmd_start(
                FakeUpdate(FakeChat(900), user=FakeUser(900, "Aziz", "aziz")), ctx))
            self.assertIn("👥 1 users", ctx.bot.sent[-1][1])
            asyncio.run(bot.cmd_start(
                FakeUpdate(FakeChat(900), user=FakeUser(900, "Aziz", "aziz")), ctx))
            self.assertIn("👥 1 users", ctx.bot.sent[-1][1])
            asyncio.run(bot.cmd_start(
                FakeUpdate(FakeChat(901), user=FakeUser(901, "Bob", "bob")), ctx))
            self.assertIn("👥 2 users", ctx.bot.sent[-1][1])
            self.assertEqual(stats.format_users(93902), "93 902")
        finally:
            if stats.STATS_FILE.exists():
                stats.STATS_FILE.unlink()

    def test_duel_stats_and_history(self):
        import stats
        stats.STATS_FILE = Path(__file__).with_name("test_stats.json")
        if stats.STATS_FILE.exists():
            stats.STATS_FILE.unlink()
        try:
            ctx = FakeContext(["@guest"])
            red = FakeUser(40, "Red", "red")
            white = FakeUser(41, "White", "guest")
            bot.remember_user(red)
            bot.remember_user(white)
            asyncio.run(bot.cmd_duel(FakeUpdate(FakeChat(40), user=red), ctx))
            session = bot.SESSIONS["duel:40:41"]

            # Craft a one-capture win for Red: c3 captures d4 -> e5, White has no moves.
            board = [None] * 64
            board[parse_square("c3")] = "r"
            board[parse_square("d4")] = "w"
            session["game"]["board"] = board
            session["game"]["turn"] = "r"
            session["game"]["winner"] = None

            asyncio.run(bot.cmd_move(
                FakeUpdate(FakeChat(40), "c3:e5", user=red),
                FakeContext(["c3:e5"]),
            ))
            self.assertEqual(bot.game_of(session).winner, "r")
            self.assertTrue(session["recorded"])

            s_red = stats.stats_for(40)
            s_white = stats.stats_for(41)
            self.assertEqual(s_red["wins"], 1)
            self.assertEqual(s_white["losses"], 1)

            stat_ctx = FakeContext()
            asyncio.run(bot.cmd_stat(FakeUpdate(FakeChat(40), user=red), stat_ctx))
            self.assertIn("Yutdi: 1", stat_ctx.bot.sent[-1][1])
            hist_ctx = FakeContext()
            asyncio.run(bot.cmd_history(FakeUpdate(FakeChat(41), user=white), hist_ctx))
            self.assertIn("Yutqazdi", hist_ctx.bot.sent[-1][1])
        finally:
            if stats.STATS_FILE.exists():
                stats.STATS_FILE.unlink()

    def test_group_join_and_chat(self):
        ctx = FakeContext()
        host = FakeUser(10, "Host", "host")
        guest = FakeUser(11, "Guest", "guest")
        chat = FakeChat(-100, "group")
        asyncio.run(bot.cmd_newgame(FakeUpdate(chat, user=host), ctx))
        session = bot.SESSIONS["g:-100"]
        self.assertIsNone(session["players"][WHITE])

        u = FakeUpdate(chat, user=guest)
        u.callback_query = FakeCallbackQuery(u, "join")
        asyncio.run(bot.on_button(u, ctx))
        self.assertEqual(session["players"][WHITE]["id"], 11)
        self.assertEqual(bot.side_of(session, 10), RED)
        self.assertEqual(bot.side_of(session, 11), WHITE)

        # Red makes a move via code, guest's board perspective updates to WHITE
        ctx2 = FakeContext(["c3-d4"])
        asyncio.run(bot.cmd_move(FakeUpdate(chat, "/move c3-d4", user=host), ctx2))
        edited = ctx.bot.edited or ctx2.bot.edited
        self.assertTrue(any(e[0] == -100 for e in edited))

    def test_duel_chat_relay(self):
        ctx = FakeContext(["@guest"])
        red = FakeUser(20, "Red", "red")
        white = FakeUser(21, "White", "guest")
        bot.remember_user(red)
        bot.remember_user(white)
        asyncio.run(bot.cmd_duel(FakeUpdate(FakeChat(20), user=red), ctx))
        key = "duel:20:21"
        session = bot.SESSIONS[key]
        self.assertEqual(session["mode"], "duel")
        self.assertEqual(len(session["messages"]), 2)

        sent_before = len(ctx.bot.sent)
        asyncio.run(bot.on_message(FakeUpdate(FakeChat(20), "Salom sherik!", user=red), ctx))
        self.assertGreater(len(ctx.bot.sent), sent_before)
        self.assertTrue(any("Salom sherik!" in s[1] and s[0] == 21 for s in ctx.bot.sent))

    def test_top_league(self):
        import stats
        stats.STATS_FILE = Path(__file__).with_name("test_league.json")
        if stats.STATS_FILE.exists():
            stats.STATS_FILE.unlink()
        try:
            stats.record_match({"id": 70, "name": "Aziz"}, {"id": 71, "name": "Bob"}, "r")
            stats.record_match({"id": 71, "name": "Bob"}, {"id": 70, "name": "Aziz"}, "draw")
            ctx = FakeContext()
            asyncio.run(bot.cmd_top(FakeUpdate(FakeChat(70), user=FakeUser(70, "Aziz")), ctx))
            text = ctx.bot.sent[-1][1]
            self.assertIn("Liga jadvali", text)
            self.assertIn("Aziz", text)
            self.assertIn("4 pts", text)
        finally:
            if stats.STATS_FILE.exists():
                stats.STATS_FILE.unlink()

    def test_restart(self):
        ctx = FakeContext()
        upd = FakeUpdate(FakeChat(300), user=FakeUser(300, "Aziz", "aziz"))
        asyncio.run(bot.cmd_solo(upd, ctx))
        session = bot.SESSIONS["solo:300:300"]
        asyncio.run(bot.cmd_move(FakeUpdate(FakeChat(300), "c3-d4", user=upd.effective_user),
                                 FakeContext(["c3-d4"])))
        self.assertEqual(bot.game_of(session).ply, 2)
        asyncio.run(bot.cmd_restart(upd, ctx))
        self.assertEqual(bot.game_of(session).ply, 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
