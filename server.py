"""Optional live-sync server for INSERT PIXEN (Pixels Mini Event).

Run with: python server.py
Serves index.html on http://localhost:8080 and syncs players, balances,
and organizer refunds across all connected devices on the same network.
"""

from __future__ import annotations

import json
import socket
import threading
import time
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

BASE_DIR = Path(__file__).resolve().parent
DATA_FILE = BASE_DIR / "pixen_data.json"
LOCK = threading.Lock()

DEFAULT_DATA: dict[str, Any] = {
    "welcomeBonus": 50,
    "showDemoButtons": True,
    "games": [
        {"id": "cyclone", "name": "Cyclone", "cost": 10, "icon": "🌀", "desc": "Stop the spinning light right on the target!"},
        {"id": "simon-says", "name": "Simon Says", "cost": 10, "icon": "🎨", "desc": "Repeat the glowing color & sound sequence"},
        {"id": "laser-shooting", "name": "Laser Shooting", "cost": 15, "icon": "🎯", "desc": "Aim fast and hit the laser targets"},
        {"id": "scrolling-game", "name": "Scrolling Game", "cost": 10, "icon": "🎮", "desc": "Dodge obstacles in the pixel side-scroller"},
        {"id": "crack-the-code", "name": "Crack the Code", "cost": 15, "icon": "🔒", "desc": "Break the secret digital lock code"},
        {"id": "self-balancing-robot", "name": "Self-Balancing Robot", "cost": 15, "icon": "🤖", "desc": "Steer and stabilize the balancing bot"},
        {"id": "wire-loop", "name": "Wire Loop", "cost": 10, "icon": "🔌", "desc": "Guide the loop without touching the wire"},
        {"id": "reaction-game", "name": "Reaction Game", "cost": 10, "icon": "⚡", "desc": "Test your lightning-fast reflexes"},
        {"id": "whack-a-mole", "name": "Whack-a-Mole", "cost": 10, "icon": "🐹", "desc": "Smash the popping pixel moles in time!"},
    ],
    "players": {},
    "claimedTokens": [],
}


def load_data() -> dict[str, Any]:
    if not DATA_FILE.exists():
        save_data(DEFAULT_DATA)
        return json.loads(json.dumps(DEFAULT_DATA))
    with DATA_FILE.open("r", encoding="utf-8") as f:
        return json.load(f)


def save_data(data: dict[str, Any]) -> None:
    tmp = DATA_FILE.with_suffix(".tmp")
    with tmp.open("w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    tmp.replace(DATA_FILE)


class PixenHandler(SimpleHTTPRequestHandler):
    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, directory=str(BASE_DIR), **kwargs)

    def _send_json(self, payload: dict[str, Any], status: int = 200) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _read_json(self) -> dict[str, Any]:
        length = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(length) if length > 0 else b"{}"
        return json.loads(raw.decode("utf-8"))

    def do_GET(self) -> None:
        if self.path.split("?")[0] == "/api/state":
            with LOCK:
                data = load_data()
            self._send_json(data)
            return
        super().do_GET()

    def do_POST(self) -> None:
        path = self.path.split("?")[0]
        try:
            body = self._read_json()
        except Exception:
            self._send_json({"ok": False, "error": "Invalid JSON"}, status=400)
            return

        with LOCK:
            data = load_data()

            if path == "/api/checkin":
                name = str(body.get("name", "")).strip()
                bonus = int(body.get("bonus", data.get("welcomeBonus", 50)))
                if not name:
                    self._send_json({"ok": False, "error": "Name required"}, status=400)
                    return
                pid = f"p_{int(time.time() * 1000)}"
                player = {
                    "id": pid,
                    "name": name,
                    "balance": bonus,
                    "plays": 0,
                    "gameCounts": {},
                    "history": [
                        {
                            "id": f"tx_{int(time.time() * 1000)}",
                            "delta": bonus,
                            "label": "Welcome Check-In QR",
                            "time": time.strftime("%H:%M"),
                        }
                    ],
                }
                data["players"][pid] = player
                save_data(data)
                self._send_json({"ok": True, "player": player})
                return

            if path == "/api/tx":
                pid = str(body.get("playerId", ""))
                delta = int(body.get("delta", 0))
                label = str(body.get("label", "Transaction"))
                game_id = body.get("gameId")
                tx_token = body.get("txToken")

                player = data["players"].get(pid)
                if not player:
                    self._send_json({"ok": False, "error": "Player not found"}, status=404)
                    return

                if tx_token:
                    claimed = data.setdefault("claimedTokens", [])
                    if tx_token in claimed:
                        self._send_json({"ok": False, "error": "Reward QR already claimed!"}, status=409)
                        return
                    claimed.append(tx_token)

                if player["balance"] + delta < 0:
                    self._send_json({"ok": False, "error": "Not enough PIXEN!"}, status=400)
                    return

                player["balance"] += delta
                if game_id and delta < 0:
                    player["plays"] = player.get("plays", 0) + 1
                    counts = player.setdefault("gameCounts", {})
                    counts[game_id] = counts.get(game_id, 0) + 1

                player.setdefault("history", []).insert(
                    0,
                    {
                        "id": f"tx_{int(time.time() * 1000)}",
                        "delta": delta,
                        "label": label,
                        "time": time.strftime("%H:%M"),
                    },
                )
                save_data(data)
                self._send_json({"ok": True, "player": player})
                return

            if path == "/api/config":
                if isinstance(body.get("games"), list):
                    data["games"] = body["games"]
                if isinstance(body.get("welcomeBonus"), int):
                    data["welcomeBonus"] = body["welcomeBonus"]
                if isinstance(body.get("showDemoButtons"), bool):
                    data["showDemoButtons"] = body["showDemoButtons"]
                save_data(data)
                self._send_json({"ok": True})
                return

        self._send_json({"ok": False, "error": "Unknown endpoint"}, status=404)


def get_lan_ip() -> str:
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return "127.0.0.1"


if __name__ == "__main__":
    port = 8080
    server = ThreadingHTTPServer(("0.0.0.0", port), PixenHandler)
    lan_ip = get_lan_ip()
    print(f"INSERT PIXEN server running:")
    print(f"  Local:   http://localhost:{port}")
    print(f"  Network: http://{lan_ip}:{port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nServer stopped.")
        server.server_close()
