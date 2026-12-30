"""Ganijanov Shashka — Telegram Mini App server (real-time 2-player + matchmaking).

Serves the static Mini App at / and WebSocket at /ws.
Can run standalone (`python server.py`) or be started by bot.py in the same process.
"""
from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import os
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import parse_qsl

sys.path.insert(0, str(Path(__file__).resolve().parent))

from aiohttp import WSMsgType, web

from checkers import RED, WHITE, CheckersGame, choose_ai_move, parse_move_code
from stats import (
    format_stats, format_users, history_for, leaderboard, record_match,
    register_visitor, stats_for, user_count, weekly_leaderboard,
)

BASE_DIR = Path(__file__).resolve().parent
WEBAPP_DIR = BASE_DIR / "webapp"


# ---------------------------------------------------------------------------
# Telegram WebApp initData validation
# ---------------------------------------------------------------------------

def validate_init_data(init_data: str, bot_token: str, max_age: int = 86400) -> dict | None:
    """Return parsed user dict if Telegram signature is valid, else None."""
    try:
        pairs = parse_qsl(init_data, keep_blank_values=True)
    except ValueError:
        return None
    data = dict(pairs)
    received_hash = data.pop("hash", None)
    if not received_hash:
        return None
    auth_date = int(data.get("auth_date", "0") or 0)
    if max_age and (time.time() - auth_date) > max_age:
        return None
    check_string = "\n".join(f"{k}={v}" for k, v in sorted(data.items()))
    secret = hmac.new(b"WebAppData", bot_token.encode(), hashlib.sha256).digest()
    expected = hmac.new(secret, check_string.encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, received_hash):
        return None
    try:
        user = json.loads(data.get("user", "{}"))
    except ValueError:
        return None
    if not user.get("id"):
        return None
    user["start_param"] = data.get("start_param", "")
    return user


def get_bot_token() -> str:
    token = os.environ.get("BOT_TOKEN", "").strip()
    if not token:
        token_file = BASE_DIR / "token.txt"
        if token_file.exists():
            token = token_file.read_text(encoding="utf-8-sig").strip()
    return token


# ---------------------------------------------------------------------------
# State
# ---------------------------------------------------------------------------

@dataclass
class Client:
    uid: int
    name: str
    username: str
    ws: web.WebSocketResponse
    game_key: str | None = None
    side: str | None = None
    searching: str | None = None       # "random" | "user:<name>" | "join:<uid>"
    dnd: bool = False                  # "Bezovta qilmang" mode


@dataclass
class Room:
    key: str
    red: Client
    white: Client
    game: CheckersGame = field(default_factory=CheckersGame)
    ai: bool = False
    recorded: bool = False
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)


class MiniAppServer:
    def __init__(self, bot_token: str, dev_mode: bool = False, bot=None):
        self.bot_token = bot_token
        self.dev_mode = dev_mode
        self.bot = bot  # optional python-telegram-bot Application for notifications
        self.clients: dict[int, Client] = {}
        self.rooms: dict[str, Room] = {}
        self.random_queue: list[int] = []
        self.search_by_name: dict[str, int] = {}   # lowercase username -> waiting uid
        self.join_by_uid: dict[int, int] = {}      # target uid -> requester uid
        self.runner: web.AppRunner | None = None
        self.site: web.TCPSite | None = None

    # -- helpers ------------------------------------------------------------

    @staticmethod
    async def send(ws: web.WebSocketResponse | None, payload: dict) -> None:
        if ws is None or ws.closed:
            return
        try:
            await ws.send_json(payload)
        except Exception:
            pass

    @staticmethod
    def client_info(c: Client) -> dict:
        return {"id": c.uid, "name": c.name, "username": c.username}

    def online_users(self) -> list[dict]:
        """Players currently in the Mini App and available for an invite."""
        return [
            self.client_info(c) for c in self.clients.values()
            if not c.dnd and c.game_key is None
        ]

    async def broadcast_online(self) -> None:
        payload = {"type": "online", "users": self.online_users()}
        for c in list(self.clients.values()):
            await self.send(c.ws, payload)

    def free_client(self, c: Client) -> bool:
        return c.uid in self.clients and c.game_key is None

    def make_key(self, a: int, b: int) -> str:
        return f"{min(a, b)}:{max(a, b)}"

    def find_client_by_name(self, name: str) -> Client | None:
        name = name.lstrip("@").lower()
        for c in self.clients.values():
            if c.username and c.username.lower() == name:
                return c
        return None

    # -- matchmaking --------------------------------------------------------

    def clear_search(self, c: Client) -> None:
        if c.searching == "random" and c.uid in self.random_queue:
            self.random_queue.remove(c.uid)
        elif c.searching and c.searching.startswith("user:"):
            target = c.searching[5:]
            if self.search_by_name.get(target) == c.uid:
                self.search_by_name.pop(target, None)
        elif c.searching and c.searching.startswith("join:"):
            target = int(c.searching[5:])
            if self.join_by_uid.get(target) == c.uid:
                self.join_by_uid.pop(target, None)
        c.searching = None

    async def try_random(self) -> None:
        available = [
            uid for uid in self.random_queue
            if (c := self.clients.get(uid)) and c.game_key is None and not c.dnd
        ]
        for a_uid, b_uid in zip(available[::2], available[1::2]):
            a, b = self.clients.get(a_uid), self.clients.get(b_uid)
            if a and b and a.game_key is None and b.game_key is None:
                a.searching = b.searching = None
                self.random_queue = [uid for uid in self.random_queue if uid not in (a_uid, b_uid)]
                await self.start_room(a, b)
                return

    async def join_random(self, c: Client) -> None:
        if c.game_key:
            await self.send(c.ws, {"type": "toast", "text": "Siz allaqachon o'yindasiz"})
            return
        if c.dnd:
            await self.send(c.ws, {"type": "toast", "text": "Bezovta qilmang rejimini o'chiring 🔔"})
            return
        self.clear_search(c)
        if c.uid in self.random_queue:
            self.random_queue.remove(c.uid)
        self.random_queue.append(c.uid)
        c.searching = "random"
        await self.send(c.ws, {"type": "queue", "status": "random"})
        await self.try_random()

    async def join_by_username(self, c: Client, target_raw: str) -> None:
        target = target_raw.lstrip("@").lower().strip()
        if not target or len(target) > 64:
            await self.send(c.ws, {"type": "toast", "text": "Username kiriting (masalan @do'stingiz)"})
            return
        if c.game_key:
            await self.send(c.ws, {"type": "toast", "text": "Avval joriy o'yindan chiqing"})
            return
        self.clear_search(c)
        other = self.find_client_by_name(target)
        if other and other.uid != c.uid and self.free_client(other):
            if other.dnd:
                await self.send(c.ws, {"type": "toast", "text": "Bu o'yinchi bezovta qilmang rejimida 🔕"})
                return
            await self.start_room(c, other)
            return
        if other and other.dnd:
            await self.send(c.ws, {"type": "toast", "text": "Bu o'yinchi bezovta qilmang rejimida 🔕"})
            return
        # Remember who is looking for whom: either side searching triggers the match.
        self.search_by_name[target] = c.uid
        c.searching = f"user:{target}"
        await self.send(c.ws, {
            "type": "queue",
            "status": "user",
            "target": "@" + target,
            "text": f"@{target} qidirilmoqda... U botga kirgach avtomatik ulanadi",
        })
        if other and other.uid != c.uid and other.uid in self.clients:
            await self.send(other.ws, {
                "type": "invite",
                "from": self.client_info(c),
                "text": f"{c.name} siz bilan o'ynamoqchi. «Qidirish» tugmasini bosing.",
            })

    async def join_by_uid(self, c: Client, target_uid: int) -> None:
        if c.game_key:
            return
        self.clear_search(c)
        other = self.clients.get(target_uid)
        if other and other.uid != c.uid and self.free_client(other):
            if other.dnd:
                await self.send(c.ws, {"type": "toast", "text": "Bu o'yinchi bezovta qilmang rejimida 🔕"})
                return
            await self.start_room(c, other)
            return
        if other and other.dnd:
            await self.send(c.ws, {"type": "toast", "text": "Bu o'yinchi bezovta qilmang rejimida 🔕"})
            return
        self.join_by_uid[target_uid] = c.uid
        c.searching = f"join:{target_uid}"
        await self.send(c.ws, {"type": "queue", "status": "invite"})
        # Notify the invited player through the bot if possible.
        if self.bot and target_uid:
            try:
                await self.bot.bot.send_message(
                    chat_id=target_uid,
                    text=f"🎮 {c.name} sizni Mini App'da shashka o'ynashga chaqirmoqda! "
                         "«Mini App'da o'ynash» tugmasini bosing.",
                )
            except Exception:
                pass

    async def on_search_triggered(self, c: Client) -> None:
        """When a client becomes available, check if someone was waiting for them."""
        if c.game_key or c.searching or c.dnd:
            return
        target_name = (c.username or "").lower()
        if target_name and target_name in self.search_by_name:
            seeker_uid = self.search_by_name.pop(target_name)
            seeker = self.clients.get(seeker_uid)
            if seeker and self.free_client(seeker):
                seeker.searching = None
                c.searching = None
                await self.start_room(seeker, c)
                return
        if c.uid in self.join_by_uid:
            seeker_uid = self.join_by_uid.pop(c.uid)
            seeker = self.clients.get(seeker_uid)
            if seeker and self.free_client(seeker):
                seeker.searching = None
                c.searching = None
                await self.start_room(seeker, c)
                return
        await self.try_random()

    # -- room lifecycle -----------------------------------------------------

    async def join_ai(self, c: Client) -> None:
        """Start a human (red) vs AI (white) game inside the Mini App."""
        if c.game_key:
            await self.send(c.ws, {"type": "toast", "text": "Avval joriy o'yindan chiqing"})
            return
        self.clear_search(c)
        ai = Client(uid=-1, name="🤖 AI", username="", ws=None)
        await self.start_room(c, ai, ai=True)

    async def start_room(self, a: Client, b: Client, ai: bool = False) -> None:
        """a = red (initiator), b = white."""
        key = f"ai:{a.uid}" if ai else self.make_key(a.uid, b.uid)
        self.rooms.pop(key, None)
        room = Room(key=key, red=a, white=b, ai=ai)
        self.rooms[key] = room
        a.game_key = key
        a.side = RED
        if not ai:
            b.game_key = key
            b.side = WHITE
        await self.send(a.ws, {
            "type": "match",
            "opponent": self.client_info(b),
            "you": RED,
            "ai": ai,
        })
        if not ai:
            await self.send(b.ws, {
                "type": "match",
                "opponent": self.client_info(a),
                "you": WHITE,
                "ai": False,
            })
        await self.broadcast_state(room)

    @staticmethod
    def room_state(room: Room, side: str) -> dict:
        g = room.game
        moves = g.legal_moves()
        return {
            "type": "state",
            "game": {
                "board": ["." if p is None else p for p in g.board],
                "turn": g.turn,
                "winner": g.winner,
                "ply": g.ply,
                "last_move": g.last_move.notation() if g.last_move else None,
                "last_path": list(g.last_move.path) if g.last_move else None,
                "history": g.history[-12:],
            },
            "legal": [{"path": list(m.path), "notation": m.notation()} for m in moves],
            "you": side,
            "ai": room.ai,
        }

    async def broadcast_state(self, room: Room) -> None:
        await self.send(room.red.ws, self.room_state(room, RED))
        await self.send(room.white.ws, self.room_state(room, WHITE))

    def maybe_ai(self, room: Room) -> None:
        """Schedule an AI reply in AI mode when it is White's turn."""
        if room.ai and not room.game.winner and room.game.turn == WHITE:
            asyncio.create_task(self.run_ai(room))

    async def run_ai(self, room: Room) -> None:
        try:
            async with room.lock:
                while room.ai and not room.game.winner and room.game.turn == WHITE:
                    await asyncio.sleep(0.25)
                    move = await asyncio.to_thread(choose_ai_move, room.game, 0.45)
                    if move is None:
                        break
                    room.game.apply(move)
                    await self.broadcast_state(room)
                    if room.game.winner:
                        await self.finish_room(room)
        except Exception:
            pass

    async def finish_room(self, room: Room, winner_override: str | None = None) -> None:
        """Record the finished match (including AI games and forfeits) and push stats."""
        winner = winner_override or room.game.winner
        if room.recorded or not winner:
            return
        room.recorded = True
        try:
            record_match(
                self.client_info(room.red),
                self.client_info(room.white),
                winner,
                mode="miniapp",
                moves=room.game.ply,
            )
        except (OSError, ValueError):
            pass
        for c in (room.red, room.white):
            await self.send(c.ws, {
                "type": "stats",
                "stats": stats_for(c.uid),
                "history": history_for(c.uid, 5),
                "summary": format_stats(c.uid, c.name),
                "visitors": format_users(user_count()),
                "leaderboard": leaderboard(50),
                "weekly_leaderboard": weekly_leaderboard(50),
            })

    # -- websocket handler --------------------------------------------------

    async def ws_handler(self, request: web.Request) -> web.WebSocketResponse:
        ws = web.WebSocketResponse(heartbeat=30)
        await ws.prepare(request)
        client: Client | None = None

        try:
            async for msg in ws:
                if msg.type != WSMsgType.TEXT:
                    continue
                try:
                    data = json.loads(msg.data)
                except ValueError:
                    continue
                typ = data.get("type")

                if typ == "auth":
                    user = None
                    init_data = data.get("initData", "")
                    if init_data and self.bot_token:
                        user = validate_init_data(init_data, self.bot_token)
                    elif init_data and not self.bot_token:
                        await self.send(ws, {"type": "error", "text": "Bot token sozlanmagan"})
                        continue
                    elif self.dev_mode:
                        uid = int(data.get("devUid", 0) or 0)
                        if uid:
                            user = {"id": uid, "first_name": data.get("devName", f"Test{uid}"),
                                    "username": data.get("devUsername", f"test{uid}"),
                                    "start_param": ""}
                    if not user:
                        await self.send(ws, {"type": "error", "text": "Autentifikatsiya xatosi"})
                        continue
                    uid = int(user["id"])
                    old = self.clients.get(uid)
                    if old and not old.ws.closed:
                        await self.send(old.ws, {"type": "toast", "text": "Boshqa qurilmada ochildi"})
                        await old.ws.close()
                    client = Client(
                        uid=uid,
                        name=user.get("first_name") or user.get("username") or "O'yinchi",
                        username=user.get("username") or "",
                        ws=ws,
                    )
                    self.clients[uid] = client
                    try:
                        register_visitor(uid, client.name)
                    except (OSError, ValueError):
                        pass
                    await self.send(ws, {
                        "type": "ready",
                        "user": self.client_info(client),
                        "start_param": user.get("start_param", ""),
                        "stats": stats_for(uid),
                        "history": history_for(uid, 5),
                        "summary": format_stats(uid, client.name),
                        "visitors": format_users(user_count()),
                        "leaderboard": leaderboard(50),
                        "weekly_leaderboard": weekly_leaderboard(50),
                        "online": self.online_users(),
                    })
                    await self.broadcast_online()
                    # Rejoin an active room if one exists.
                    for room in self.rooms.values():
                        if room.red.uid == uid or room.white.uid == uid:
                            if room.game.winner:
                                continue
                            client.game_key = room.key
                            client.side = RED if room.red.uid == uid else WHITE
                            await self.send(ws, {
                                "type": "match",
                                "opponent": self.client_info(room.white if client.side == RED else room.red),
                                "you": client.side,
                            })
                            await self.broadcast_state(room)
                            break
                    await self.on_search_triggered(client)
                    if user.get("start_param", "").startswith("duel_"):
                        try:
                            await self.join_by_uid(client, int(user["start_param"].split("_", 1)[1]))
                        except ValueError:
                            pass
                    continue

                if not client:
                    await self.send(ws, {"type": "error", "text": "Avval autentifikatsiya qiling"})
                    continue

                if typ == "random":
                    await self.join_random(client)
                elif typ in ("ai", "solo"):
                    await self.join_ai(client)
                elif typ == "search":
                    await self.join_by_username(client, str(data.get("target", "")))
                elif typ == "join":
                    try:
                        await self.join_by_uid(client, int(data.get("target", 0)))
                    except (TypeError, ValueError):
                        pass
                elif typ == "cancel":
                    self.clear_search(client)
                    await self.send(client.ws, {"type": "queue", "status": "idle"})
                elif typ == "dnd":
                    client.dnd = bool(data.get("value"))
                    await self.send(client.ws, {"type": "dnd", "value": client.dnd})
                    await self.broadcast_online()
                elif typ == "chat":
                    text = str(data.get("text", "")).strip()[:500]
                    room = self.rooms.get(client.game_key or "")
                    if text and room:
                        other = room.white if client.side == RED else room.red
                        await self.send(other.ws, {
                            "type": "chat", "from": client.name, "text": text,
                            "side": client.side,
                        })
                elif typ in ("move", "tap"):
                    room = self.rooms.get(client.game_key or "")
                    if not room:
                        await self.send(ws, {"type": "toast", "text": "Siz hozir o'yindasiz emassiz"})
                        continue
                    async with room.lock:
                        g = room.game
                        if g.winner:
                            continue
                        if g.turn != client.side:
                            await self.send(ws, {"type": "toast", "text": "Hozir navbat emas ⏳"})
                            continue
                        legal = g.legal_moves()
                        if "path" in data:
                            path = tuple(int(x) for x in data["path"])
                            move = next((m for m in legal if m.path == path), None)
                        else:
                            move = parse_move_code(g, str(data.get("code", "")))
                        if move is None:
                            await self.send(ws, {"type": "toast", "text": "Noto'g'ri yurish"})
                            await self.send(ws, self.room_state(room, client.side))
                            continue
                        g.apply(move)
                        await self.broadcast_state(room)
                        if g.winner:
                            await self.finish_room(room)
                        else:
                            self.maybe_ai(room)
                elif typ == "rematch":
                    room = self.rooms.get(client.game_key or "")
                    if room and room.game.winner:
                        room.game = CheckersGame()
                        room.recorded = False
                        await self.broadcast_state(room)
                        self.maybe_ai(room)
                elif typ == "leave":
                    await self.disconnect(client)
                    break
        finally:
            if client:
                await self.disconnect(client)
        return ws

    async def disconnect(self, client: Client) -> None:
        self.clear_search(client)
        if client.uid in self.clients and self.clients[client.uid] is client:
            self.clients.pop(client.uid, None)
        await self.broadcast_online()
        key = client.game_key
        side = client.side
        client.game_key = None
        client.side = None
        room = self.rooms.get(key or "")
        if room:
            self.rooms.pop(key, None)
            other = room.white if client.uid == room.red.uid else room.red
            # Leaving before the game ends counts as a forfeit (loss for leaver).
            if not room.game.winner and side in (RED, WHITE):
                winner = WHITE if side == RED else RED
                await self.finish_room(room, winner_override=winner)
            if other.uid in self.clients and other.game_key == key:
                other.game_key = None
                other.side = None
                await self.send(other.ws, {
                    "type": "opponent_left",
                    "text": f"{client.name} o'yindan chiqdi",
                })
                await self.on_search_triggered(other)

    # -- aiohttp app --------------------------------------------------------

    def make_app(self) -> web.Application:
        app = web.Application()
        app.router.add_get("/ws", self.ws_handler)

        async def index(request: web.Request) -> web.Response:
            return web.FileResponse(WEBAPP_DIR / "index.html", headers={
                "Cache-Control": "no-store",
            })

        async def health(request: web.Request) -> web.Response:
            return web.json_response({"ok": True, "service": "ganijanov-shashka"})

        app.router.add_get("/health", health)
        app.router.add_get("/", index)
        app.router.add_static("/static", WEBAPP_DIR, show_index=False)
        return app

    async def start(self, port: int = 8080, host: str = "0.0.0.0") -> None:
        self.runner = web.AppRunner(self.make_app())
        await self.runner.setup()
        self.site = web.TCPSite(self.runner, host, port)
        await self.site.start()

    async def stop(self) -> None:
        if self.runner:
            await self.runner.cleanup()
            self.runner = None


def start_in_loop(bot_token: str, port: int, dev_mode: bool = False, bot=None) -> MiniAppServer:
    """Create and start the Mini App server on the running asyncio loop."""
    server = MiniAppServer(bot_token=bot_token, dev_mode=dev_mode, bot=bot)
    asyncio.get_running_loop().create_task(server.start(port=port))
    return server


def main() -> None:
    token = get_bot_token()
    port = int(os.environ.get("PORT", "8080"))
    dev = os.environ.get("DEV_MODE", "0") == "1"
    server = MiniAppServer(token, dev_mode=dev)

    async def run() -> None:
        await server.start(port=port)
        print(f"Mini App server: http://localhost:{port}  (DEV_MODE={dev})", flush=True)
        try:
            await asyncio.Future()
        except asyncio.CancelledError:
            pass
        finally:
            await server.stop()

    try:
        asyncio.run(run())
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
