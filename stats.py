"""Ganijanov Shashka — duel statistics and match history.

Stored in stats.json next to this file (atomic writes).
"""
from __future__ import annotations

import json
import time
from datetime import datetime
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
STATS_FILE = BASE_DIR / "stats.json"
MAX_HISTORY = 200


def empty_stats() -> dict:
    return {"users": {}, "history": [], "visitors": {}}


def load_stats() -> dict:
    if STATS_FILE.exists():
        try:
            data = json.loads(STATS_FILE.read_text(encoding="utf-8"))
            if isinstance(data, dict) and isinstance(data.get("users"), dict) \
                    and isinstance(data.get("history"), list):
                if not isinstance(data.get("visitors"), dict):
                    data["visitors"] = {}
                return data
        except (OSError, ValueError):
            pass
    return empty_stats()


def save_stats(data: dict) -> None:
    tmp = STATS_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    tmp.replace(STATS_FILE)


def _user(data: dict, uid: int, name: str) -> dict:
    key = str(int(uid))
    u = data["users"].setdefault(key, {
        "name": name, "wins": 0, "losses": 0, "draws": 0, "games": 0,
    })
    if name:
        u["name"] = name
    return u


def record_match(red: dict, white: dict, winner: str, mode: str = "duel", moves: int = 0) -> dict:
    """Record one finished match (human or AI). winner: 'r', 'w', or 'draw'."""
    data = load_stats()
    r = _user(data, red["id"], red.get("name", "O'yinchi")) if int(red["id"]) > 0 else None
    w = _user(data, white["id"], white.get("name", "O'yinchi")) if int(white["id"]) > 0 else None
    for u in (r, w):
        if u is not None:
            u["games"] = u.get("games", 0) + 1
    if winner == "draw":
        for u in (r, w):
            if u is not None:
                u["draws"] = u.get("draws", 0) + 1
    elif winner == "r":
        if r is not None:
            r["wins"] = r.get("wins", 0) + 1
        if w is not None:
            w["losses"] = w.get("losses", 0) + 1
    elif winner == "w":
        if w is not None:
            w["wins"] = w.get("wins", 0) + 1
        if r is not None:
            r["losses"] = r.get("losses", 0) + 1
    else:
        return data

    data["history"].append({
        "ts": int(time.time()),
        "red": {"id": int(red["id"]), "name": red.get("name", "O'yinchi")},
        "white": {"id": int(white["id"]), "name": white.get("name", "O'yinchi")},
        "winner": winner,
        "mode": mode,
        "moves": int(moves or 0),
    })
    data["history"] = data["history"][-MAX_HISTORY:]
    save_stats(data)
    return data


def register_visitor(uid: int, name: str | None = None) -> int:
    """Register a unique user who opened the bot/Mini App; return total visitors."""
    if not uid or int(uid) < 0:
        return user_count()
    data = load_stats()
    key = str(int(uid))
    if key not in data["visitors"]:
        data["visitors"][key] = {"name": name or "", "ts": int(time.time())}
        save_stats(data)
        return len(data["visitors"])
    return len(data["visitors"])


def user_count() -> int:
    return len(load_stats().get("visitors", {}))


def format_users(count: int) -> str:
    """Readable number with space thousands separator, like '93 902'."""
    return f"{int(count):,}".replace(",", " ")


def stats_for(uid: int) -> dict:
    data = load_stats()
    return dict(data["users"].get(str(int(uid)), {
        "wins": 0, "losses": 0, "draws": 0, "games": 0,
    }))


def history_for(uid: int, limit: int = 8) -> list[dict]:
    uid = int(uid)
    out = []
    for item in reversed(load_stats()["history"]):
        if item["red"]["id"] == uid or item["white"]["id"] == uid:
            out.append(item)
            if len(out) >= limit:
                break
    return out


def outcome_for(uid: int, item: dict) -> str:
    winner = item.get("winner")
    if winner == "draw":
        return "🤝 Durang"
    my_side = "r" if item["red"]["id"] == int(uid) else "w"
    return "🏆 Yutdi" if winner == my_side else "❌ Yutqazdi"


def format_stats(uid: int, name: str | None = None) -> str:
    s = stats_for(uid)
    total = s.get("games", 0)
    if total:
        pct = round(100 * s.get("wins", 0) / total)
    else:
        pct = 0
    lines = [
        f"📊 {name or 'Siz'}ning duel statistikasi",
        f"🏆 Yutdi: {s.get('wins', 0)}   ❌ Yutqazdi: {s.get('losses', 0)}   🤝 Durang: {s.get('draws', 0)}",
        f"🎮 Jami duellar: {total}   ·   Yutish foizi: {pct}%",
    ]
    hist = history_for(uid, 5)
    if hist:
        lines.append("")
        lines.append("🕘 Oxirgi duellar:")
        for item in hist:
            opp = item["white"] if item["red"]["id"] == int(uid) else item["red"]
            when = datetime.fromtimestamp(item["ts"]).strftime("%d.%m %H:%M")
            lines.append(f"• {when} · {opp['name']} — {outcome_for(uid, item)}")
    else:
        lines.append("Hali duel o'ynalmagan. Mini App'da o'ynab boshlang!")
    lines.append(f"👥 {format_users(user_count())} users")
    return "\n".join(lines)


def leaderboard(limit: int = 50) -> list[dict]:
    """Top players ranked by league points (3 per win, 1 per draw)."""
    users = load_stats().get("users", {})
    rows = []
    for uid, u in users.items():
        wins = int(u.get("wins", 0))
        losses = int(u.get("losses", 0))
        draws = int(u.get("draws", 0))
        games = int(u.get("games", 0))
        points = wins * 3 + draws
        rows.append({
            "id": int(uid),
            "name": u.get("name") or f"O'yinchi {uid}",
            "games": games, "wins": wins, "losses": losses,
            "draws": draws, "points": points,
        })
    rows.sort(key=lambda x: (-x["points"], -x["wins"], x["games"], x["name"].lower()))
    return [{"rank": i + 1, **r} for i, r in enumerate(rows[:limit])]


def week_start_ts() -> int:
    """Unix timestamp of the current week's Monday 00:00 (local time)."""
    now = datetime.now()
    monday = now.replace(hour=0, minute=0, second=0, microsecond=0)
    from datetime import timedelta
    monday -= timedelta(days=monday.weekday())
    return int(monday.timestamp())


def weekly_leaderboard(limit: int = 50) -> list[dict]:
    """Top players ranked by points earned since Monday 00:00."""
    since = week_start_ts()
    scores: dict[int, dict] = {}
    for item in load_stats().get("history", []):
        if int(item.get("ts", 0)) < since:
            continue
        winner = item.get("winner")
        red = item.get("red", {})
        white = item.get("white", {})
        for part in (red, white):
            uid = int(part.get("id", 0))
            if uid <= 0:
                continue
            row = scores.setdefault(uid, {
                "id": uid, "name": part.get("name") or f"O'yinchi {uid}",
                "wins": 0, "losses": 0, "draws": 0, "points": 0,
            })
            if part.get("name"):
                row["name"] = part["name"]
        if winner == "draw":
            for uid in (int(red.get("id", 0)), int(white.get("id", 0))):
                if uid in scores:
                    scores[uid]["draws"] += 1
                    scores[uid]["points"] += 1
        elif winner in ("r", "w"):
            win_uid = int(red.get("id", 0)) if winner == "r" else int(white.get("id", 0))
            lose_uid = int(white.get("id", 0)) if winner == "r" else int(red.get("id", 0))
            if win_uid in scores:
                scores[win_uid]["wins"] += 1
                scores[win_uid]["points"] += 3
            if lose_uid in scores:
                scores[lose_uid]["losses"] += 1
    rows = list(scores.values())
    rows.sort(key=lambda x: (-x["points"], -x["wins"], x["name"].lower()))
    return [{"rank": i + 1, **r} for i, r in enumerate(rows[:limit])]


def format_leaderboard(limit: int = 50) -> str:
    rows = leaderboard(limit)
    if not rows:
        return "🏆 Liga hali bo'sh. Birinchi bo'lib o'ynang!"
    medals = {1: "🥇", 2: "🥈", 3: "🥉"}
    lines = [f"🏆 Liga jadvali (Top {limit})", "‑" * 24]
    for r in rows:
        lines.append(
            f"{medals.get(r['rank'], str(r['rank']) + '.')} {r['name']} — "
            f"{r['points']} pts · 🏆{r['wins']} ❌{r['losses']} 🤝{r['draws']}"
        )
    return "\n".join(lines)


def format_history(uid: int, limit: int = 10) -> str:
    hist = history_for(uid, limit)
    if not hist:
        return "📜 Hali duel tarixi yo'q. Avval o'yin o'ynang."
    lines = [f"📜 Duel tarixi (oxirgi {len(hist)} ta):"]
    for item in hist:
        opp = item["white"] if item["red"]["id"] == int(uid) else item["red"]
        when = datetime.fromtimestamp(item["ts"]).strftime("%d.%m.%Y %H:%M")
        color = "🔴" if item["red"]["id"] == int(uid) else "⚪"
        lines.append(
            f"• {when} · {color} vs {opp['name']} — {outcome_for(uid, item)}"
            + (f" ({item['moves']} yurish)" if item.get("moves") else "")
        )
    return "\n".join(lines)
