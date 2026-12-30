"""Integration tests for the Telegram Mini App server. Run: python test_webapp.py"""
import asyncio
import hashlib
import hmac
import json
import time
import unittest
from pathlib import Path
from urllib.parse import urlencode

from aiohttp import ClientSession
from aiohttp.test_utils import TestServer

import server
from checkers import RED, WHITE, parse_square


def sign_init_data(user: dict, token: str, auth_date: int | None = None) -> str:
    data = {
        "auth_date": str(auth_date or int(time.time())),
        "user": json.dumps(user, separators=(",", ":")),
    }
    check = "\n".join(f"{k}={v}" for k, v in sorted(data.items()))
    secret = hmac.new(b"WebAppData", token.encode(), hashlib.sha256).digest()
    data["hash"] = hmac.new(secret, check.encode(), hashlib.sha256).hexdigest()
    return urlencode(data)


class TestMiniApp(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.app_server = server.MiniAppServer("TEST_TOKEN", dev_mode=True)
        self.test_server = TestServer(self.app_server.make_app())
        await self.test_server.start_server()
        self.session = ClientSession()
        self.url = str(self.test_server.make_url("/ws"))
        self.http = self.test_server.make_url("/")

    async def asyncTearDown(self):
        await self.session.close()
        await self.test_server.close()

    async def connect(self, uid, name, username=None):
        ws = await self.session.ws_connect(self.url)
        await ws.send_json({
            "type": "auth", "devUid": uid, "devName": name,
            "devUsername": username or f"user{uid}",
        })
        ready = await ws.receive_json()
        assert ready["type"] == "ready", ready
        self.assertIn("visitors", ready)
        return ws

    async def recv_type(self, ws, typ, timeout=3):
        deadline = time.perf_counter() + timeout
        while time.perf_counter() < deadline:
            msg = await asyncio.wait_for(ws.receive_json(), timeout=max(0.1, deadline - time.perf_counter()))
            if msg.get("type") == typ:
                return msg
        raise AssertionError(f"did not receive {typ}")

    async def recv_state(self, ws, predicate, timeout=5):
        deadline = time.perf_counter() + timeout
        while time.perf_counter() < deadline:
            msg = await asyncio.wait_for(
                ws.receive_json(), timeout=max(0.1, deadline - time.perf_counter()))
            if msg.get("type") == "state" and predicate(msg):
                return msg
        raise AssertionError("state predicate not met")

    def test_init_data_validation(self):
        user = {"id": 42, "first_name": "Aziz", "username": "aziz"}
        good = sign_init_data(user, "MY_TOKEN")
        self.assertEqual(server.validate_init_data(good, "MY_TOKEN")["id"], 42)
        self.assertIsNone(server.validate_init_data(good, "OTHER_TOKEN"))
        stale = sign_init_data(user, "MY_TOKEN", auth_date=int(time.time()) - 90000)
        self.assertIsNone(server.validate_init_data(stale, "MY_TOKEN"))

    async def test_http_static(self):
        async with self.session.get(self.http) as r:
            self.assertEqual(r.status, 200)
            self.assertIn("Ganijanov Shashka", await r.text())
        async with self.session.get(self.http.with_path("/static/app.js")) as r:
            self.assertEqual(r.status, 200)
            self.assertIn("WebSocket", await r.text())

    async def test_random_match_move_and_chat(self):
        a = await self.connect(1, "Aziz", "aziz")
        b = await self.connect(2, "Bob", "bob")
        await a.send_json({"type": "random"})
        await b.send_json({"type": "random"})
        m1 = await self.recv_type(a, "match")
        m2 = await self.recv_type(b, "match")
        self.assertEqual(m1["you"], RED)
        self.assertEqual(m2["you"], WHITE)
        st1 = await self.recv_type(a, "state")
        st2 = await self.recv_type(b, "state")
        self.assertEqual(len(st1["game"]["board"]), 64)
        self.assertEqual(len(st2["legal"]), 7)

        # c3-d4 (r=5,c=2 -> r=4,c=3)
        path = [parse_square("c3"), parse_square("d4")]
        await a.send_json({"type": "move", "path": path})
        s_a = await self.recv_state(a, lambda m: m["game"]["ply"] == 1)
        s_b = await self.recv_state(b, lambda m: m["game"]["ply"] == 1)
        self.assertEqual(s_a["game"]["turn"], WHITE)
        self.assertEqual(s_b["game"]["turn"], WHITE)
        self.assertEqual(s_a["game"]["last_move"], "c3-d4")

        await b.send_json({"type": "chat", "text": "Salom!"})
        chat = await self.recv_type(a, "chat")
        self.assertEqual(chat["text"], "Salom!")

        # Removed features must be ignored: no auto play, no hints.
        await b.send_json({"type": "auto"})
        await b.send_json({"type": "hint"})
        await asyncio.sleep(0.3)
        self.assertEqual(self.app_server.rooms["1:2"].game.ply, 1)

        await a.send_json({"type": "leave"})
        left = await self.recv_type(b, "opponent_left")
        self.assertIn("Aziz", left["text"])
        await b.close()

    async def test_finished_match_records_stats(self):
        import stats
        stats.STATS_FILE = Path(__file__).with_name("test_stats_web.json")
        if stats.STATS_FILE.exists():
            stats.STATS_FILE.unlink()
        try:
            a = await self.connect(31, "Aziz", "aziz")
            b = await self.connect(32, "Bob", "bob")
            await a.send_json({"type": "random"})
            await b.send_json({"type": "random"})
            await self.recv_type(a, "match")
            await self.recv_type(b, "match")

            room = self.app_server.rooms["31:32"]
            board = [None] * 64
            board[parse_square("c3")] = "r"
            board[parse_square("d4")] = "w"
            room.game.board = tuple(board)
            room.game.turn = RED
            room.game.winner = None
            await asyncio.sleep(0.05)

            await a.send_json({"type": "move", "path": [parse_square("c3"), parse_square("e5")]})
            st = await self.recv_state(a, lambda m: m["game"]["winner"] is not None)
            self.assertEqual(st["game"]["winner"], RED)
            s1 = await self.recv_type(a, "stats")
            s2 = await self.recv_type(b, "stats")
            self.assertEqual(s1["stats"]["wins"], 1)
            self.assertEqual(s2["stats"]["losses"], 1)
            await a.close()
            await b.close()
        finally:
            if stats.STATS_FILE.exists():
                stats.STATS_FILE.unlink()

    async def test_ai_game_replies_and_hides_chat(self):
        a = await self.connect(51, "Aziz", "aziz")
        await a.send_json({"type": "ai"})
        await self.recv_type(a, "match")
        st0 = await self.recv_type(a, "state")
        self.assertTrue(st0["ai"])
        self.assertEqual(st0["game"]["turn"], RED)

        path = [parse_square("c3"), parse_square("d4")]
        await a.send_json({"type": "move", "path": path})
        st1 = await self.recv_state(a, lambda m: m["game"]["ply"] == 2)
        self.assertEqual(st1["game"]["turn"], RED)
        self.assertEqual(st1["ai"], True)
        await a.close()

    async def test_ai_game_counts_in_stats_and_league(self):
        import stats
        stats.STATS_FILE = Path(__file__).with_name("test_stats_ai.json")
        if stats.STATS_FILE.exists():
            stats.STATS_FILE.unlink()
        try:
            a = await self.connect(61, "Aziz", "aziz")
            await a.send_json({"type": "ai"})
            await self.recv_type(a, "match")
            await self.recv_type(a, "state")
            room = self.app_server.rooms["ai:61"]
            board = [None] * 64
            board[parse_square("c3")] = "r"
            board[parse_square("d4")] = "w"
            room.game.board = tuple(board)
            room.game.turn = RED
            room.game.winner = None
            await a.send_json({"type": "move", "path": [parse_square("c3"), parse_square("e5")]})
            st = await self.recv_state(a, lambda m: m["game"]["winner"] is not None)
            self.assertEqual(st["game"]["winner"], RED)
            s = await self.recv_type(a, "stats")
            self.assertEqual(s["stats"]["wins"], 1)
            self.assertEqual(s["stats"]["losses"], 0)
            board_rows = s["leaderboard"]
            self.assertTrue(any(r["id"] == 61 and r["points"] == 3 for r in board_rows))
            await a.close()
        finally:
            if stats.STATS_FILE.exists():
                stats.STATS_FILE.unlink()

    async def test_leave_midgame_counts_as_loss(self):
        import stats
        stats.STATS_FILE = Path(__file__).with_name("test_stats_forfeit.json")
        if stats.STATS_FILE.exists():
            stats.STATS_FILE.unlink()
        try:
            a = await self.connect(81, "Aziz", "aziz")
            b = await self.connect(82, "Bob", "bob")
            await a.send_json({"type": "random"})
            await b.send_json({"type": "random"})
            await self.recv_type(a, "match")
            await self.recv_type(b, "match")
            await a.send_json({"type": "leave"})
            s = await self.recv_type(b, "stats")
            self.assertEqual(s["stats"]["wins"], 1)
            left = await self.recv_type(b, "opponent_left")
            self.assertIn("Aziz", left["text"])
            self.assertEqual(stats.stats_for(81)["losses"], 1)
            self.assertEqual(stats.stats_for(82)["wins"], 1)
            await b.close()
        finally:
            if stats.STATS_FILE.exists():
                stats.STATS_FILE.unlink()

    async def test_online_list_and_dnd(self):
        a = await self.connect(91, "Aziz", "aziz")
        on = await self.recv_type(a, "online")
        self.assertIn(91, [u["id"] for u in on["users"]])
        b = await self.connect(92, "Bob", "bob")
        on2 = await self.recv_type(a, "online")
        self.assertIn(92, [u["id"] for u in on2["users"]])
        await b.send_json({"type": "dnd", "value": True})
        on3 = await self.recv_type(a, "online")
        self.assertNotIn(92, [u["id"] for u in on3["users"]])
        await a.send_json({"type": "search", "target": "@bob"})
        blocked = await self.recv_type(a, "toast")
        self.assertIn("bezovta qilmang", blocked["text"])
        await a.close()
        await b.close()

    async def test_weekly_leaderboard_in_ready(self):
        import stats
        stats.STATS_FILE = Path(__file__).with_name("test_stats_week.json")
        if stats.STATS_FILE.exists():
            stats.STATS_FILE.unlink()
        try:
            stats.record_match({"id": 95, "name": "Aziz"}, {"id": 96, "name": "Bob"}, "r")
            ws = await self.session.ws_connect(self.url)
            await ws.send_json({"type": "auth", "devUid": 95, "devName": "Aziz", "devUsername": "aziz"})
            ready = await self.recv_type(ws, "ready")
            self.assertTrue(any(r["id"] == 95 and r["points"] == 3 for r in ready["weekly_leaderboard"]))
            self.assertIn("online", ready)
            await ws.close()
        finally:
            if stats.STATS_FILE.exists():
                stats.STATS_FILE.unlink()

    async def test_search_by_username(self):
        a = await self.connect(10, "Aziz", "aziz")
        b = await self.connect(11, "Bob", "bob")
        await a.send_json({"type": "search", "target": "@bob"})
        m1 = await self.recv_type(a, "match")
        m2 = await self.recv_type(b, "match")
        self.assertEqual(m1["opponent"]["username"], "bob")
        self.assertEqual(m2["opponent"]["username"], "aziz")
        self.assertEqual(list(self.app_server.rooms)[0], "10:11")
        await a.close()
        await b.close()

    async def test_search_then_target_arrives(self):
        a = await self.connect(20, "Aziz", "aziz")
        await a.send_json({"type": "search", "target": "later"})
        q = await self.recv_type(a, "queue")
        self.assertEqual(q["status"], "user")
        b = await self.connect(21, "Later", "later")
        m = await self.recv_type(a, "match")
        m2 = await self.recv_type(b, "match")
        self.assertEqual(m["opponent"]["username"], "later")
        self.assertEqual(m2["opponent"]["username"], "aziz")
        await a.close()
        await b.close()


if __name__ == "__main__":
    unittest.main(verbosity=2)
