import json
import os
import secrets
import time
from aiohttp import web, WSMsgType

PORT = 8080
WEB_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "web")

# In-memory rooms: code -> { host_id, clients: { client_id: { ws, name, status } } }
ROOMS: dict[str, dict] = {}


def gen_code() -> str:
    return secrets.token_hex(3).upper()


def clean_text(s: str, max_len: int) -> str:
    return "".join(ch for ch in s if ch >= " ").strip()[:max_len]


@web.middleware
async def headers_middleware(request: web.Request, handler):
    resp = await handler(request)
    resp.headers["Cache-Control"] = "no-store"
    return resp


async def broadcast(room: dict, payload: dict):
    txt = json.dumps(payload)
    dead = []
    for cid, c in room["clients"].items():
        try:
            await c["ws"].send_str(txt)
        except Exception:
            dead.append(cid)
    for cid in dead:
        room["clients"].pop(cid, None)


def room_players(room: dict) -> list[dict]:
    return [
        {"id": cid, "name": c["name"], "status": c["status"]}
        for cid, c in room["clients"].items()
    ]


def music_sync_payload(room: dict) -> dict:
    return {
        "type": "music_sync",
        "queue": room.get("queue", []),
        "now_playing": room.get("now_playing"),
    }


async def ws_handler(request: web.Request):
    ws = web.WebSocketResponse()
    await ws.prepare(request)

    client_id = secrets.token_hex(6)
    current_room: str | None = None
    last_chat_at = 0.0

    async def leave_room():
        nonlocal current_room
        if not current_room:
            return
        room = ROOMS.get(current_room)
        if room and client_id in room["clients"]:
            room["clients"].pop(client_id, None)
            if not room["clients"]:
                ROOMS.pop(current_room, None)
            else:
                if room["host_id"] == client_id:
                    room["host_id"] = next(iter(room["clients"]))
                await broadcast(room, {"type": "players", "players": room_players(room), "host_id": room["host_id"]})
        current_room = None

    try:
        async for msg in ws:
            if msg.type != WSMsgType.TEXT:
                continue
            try:
                data = json.loads(msg.data)
            except Exception:
                await ws.send_str(json.dumps({"type": "error", "message": "Invalid JSON"}))
                continue

            kind = data.get("type")
            if kind == "create":
                await leave_room()
                code = gen_code()
                name = clean_text(str(data.get("name", "Scholar")), 24) or "Scholar"
                status = clean_text(str(data.get("status", "Studying")), 24) or "Studying"
                ROOMS[code] = {
                    "host_id": client_id,
                    "clients": {client_id: {"ws": ws, "name": name, "status": status}},
                    "queue": [
                        {
                            "id": "default_spotify",
                            "title": "Study Together Spotify Playlist",
                            "sourceType": "Spotify",
                            "uri": "https://open.spotify.com/embed/playlist/06tCWiOWTnuTfoKwHB8Byl",
                            "orig": "https://open.spotify.com/playlist/06tCWiOWTnuTfoKwHB8Byl?si=nYFpWJIBQn27V5xShxaxDA",
                            "addedBy": name,
                        }
                    ],
                    "now_playing": {
                        "id": "default_spotify",
                        "title": "Study Together Spotify Playlist",
                        "sourceType": "Spotify",
                        "uri": "https://open.spotify.com/embed/playlist/06tCWiOWTnuTfoKwHB8Byl",
                        "orig": "https://open.spotify.com/playlist/06tCWiOWTnuTfoKwHB8Byl?si=nYFpWJIBQn27V5xShxaxDA",
                        "addedBy": name,
                    },
                }
                current_room = code
                await ws.send_str(json.dumps({
                    "type": "joined",
                    "code": code,
                    "self_id": client_id,
                    "host_id": client_id,
                    "players": room_players(ROOMS[code]),
                    "queue": ROOMS[code]["queue"],
                    "now_playing": ROOMS[code]["now_playing"],
                }))
            elif kind == "join":
                await leave_room()
                code = clean_text(str(data.get("code", "")), 12).upper()
                room = ROOMS.get(code)
                if not room:
                    await ws.send_str(json.dumps({"type": "error", "message": f"Room '{code}' not found."}))
                    continue
                if len(room["clients"]) >= 16:
                    await ws.send_str(json.dumps({"type": "error", "message": "Room is full."}))
                    continue
                name = clean_text(str(data.get("name", "Scholar")), 24) or "Scholar"
                status = clean_text(str(data.get("status", "Studying")), 24) or "Studying"
                room["clients"][client_id] = {"ws": ws, "name": name, "status": status}
                current_room = code
                await ws.send_str(json.dumps({
                    "type": "joined",
                    "code": code,
                    "self_id": client_id,
                    "host_id": room["host_id"],
                    "players": room_players(room),
                    "queue": room.get("queue", []),
                    "now_playing": room.get("now_playing"),
                }))
                await broadcast(room, {"type": "players", "players": room_players(room), "host_id": room["host_id"]})
            elif kind == "leave":
                await leave_room()
            elif kind == "status" and current_room in ROOMS:
                room = ROOMS[current_room]
                if client_id in room["clients"]:
                    room["clients"][client_id]["status"] = clean_text(str(data.get("status", "Studying")), 24) or "Studying"
                    await broadcast(room, {"type": "players", "players": room_players(room), "host_id": room["host_id"]})
            elif kind == "chat" and current_room in ROOMS:
                now = time.monotonic()
                if now - last_chat_at < 0.6:
                    await ws.send_str(json.dumps({"type": "error", "message": "Slow down a little."}))
                    continue
                last_chat_at = now
                text = clean_text(str(data.get("text", "")), 240)
                if not text:
                    continue
                room = ROOMS[current_room]
                sender = room["clients"].get(client_id, {}).get("name", "Guest")
                await broadcast(room, {
                    "type": "chat",
                    "sender": sender,
                    "text": text,
                    "time": time.strftime("%H:%M"),
                })
            elif kind == "reaction" and current_room in ROOMS:
                emoji = clean_text(str(data.get("emoji", "👋")), 8)
                room = ROOMS[current_room]
                sender = room["clients"].get(client_id, {}).get("name", "Guest")
                await broadcast(room, {"type": "reaction", "sender": sender, "emoji": emoji})
            elif kind == "queue_add" and current_room in ROOMS:
                room = ROOMS[current_room]
                track = data.get("track")
                if isinstance(track, dict) and len(room["queue"]) < 50:
                    sender = room["clients"].get(client_id, {}).get("name", "Guest")
                    track["addedBy"] = sender
                    room["queue"].append(track)
                    if room.get("now_playing") is None:
                        room["now_playing"] = track
                    await broadcast(room, music_sync_payload(room))
            elif kind == "queue_remove" and current_room in ROOMS:
                room = ROOMS[current_room]
                idx = data.get("index")
                if isinstance(idx, int) and 0 <= idx < len(room["queue"]):
                    room["queue"].pop(idx)
                    await broadcast(room, music_sync_payload(room))
            elif kind == "queue_play" and current_room in ROOMS:
                room = ROOMS[current_room]
                idx = data.get("index")
                if isinstance(idx, int) and 0 <= idx < len(room["queue"]):
                    room["now_playing"] = room["queue"][idx]
                    await broadcast(room, music_sync_payload(room))
    finally:
        await leave_room()

    return ws


async def index_handler(_request: web.Request):
    return web.FileResponse(os.path.join(WEB_DIR, "index.html"))


def main():
    app = web.Application(middlewares=[headers_middleware])
    app.router.add_get("/ws", ws_handler)
    app.router.add_get("/", index_handler)
    app.router.add_static("/", WEB_DIR, show_index=False)
    print(f"Serving Virtual Cottage 1.5.4 + Study Together WS at http://0.0.0.0:{PORT}/")
    web.run_app(app, host="0.0.0.0", port=PORT)


if __name__ == "__main__":
    main()
