"""FastAPI app: serves the terminal page and runs one game per WebSocket.

Protocol (JSON messages):
  client -> server  {"type": "command", "text": "take lantern"}
                    {"type": "new_game"}
  server -> client  {"type": "output", "lines": [...], "status": {...}}
"""

from __future__ import annotations

import asyncio
import os
import re
from importlib import resources
from pathlib import Path

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from ..assist import make_interpreter
from ..engine import Game, State
from ..loader import load_world
from ..models import World
from .store import Database

PLAYER_ID = re.compile(r"^[A-Za-z0-9-]{8,64}$")
MAX_COMMAND = 200


def create_app(
    db_path: str | Path | None = None,
    world: World | None = None,
    interpreter_factory=None,
) -> FastAPI:
    """interpreter_factory() makes one AI interpreter per connection (tests pass a fake)."""
    interpreter_factory = interpreter_factory or make_interpreter
    db = Database(db_path or os.environ.get("LANTERNFALL_DB", "~/.lanternfall/lanternfall.db"))
    world = world or load_world()
    static = Path(str(resources.files("lanternfall.web").joinpath("static")))

    app = FastAPI(title="Lanternfall", docs_url=None, redoc_url=None)
    app.state.db = db
    app.mount("/static", StaticFiles(directory=static), name="static")

    @app.get("/")
    def index() -> FileResponse:
        return FileResponse(static / "index.html")

    @app.get("/healthz")
    def health() -> dict:
        return {"ok": True}

    @app.websocket("/ws")
    async def play(ws: WebSocket) -> None:
        player = ws.query_params.get("player", "")
        if not PLAYER_ID.match(player):
            await ws.close(code=4400)
            return
        await ws.accept()

        interpreter = interpreter_factory()

        def new_game() -> tuple[Game, list[str]]:
            game = Game(world, saves=db.slots(player), interpreter=interpreter)
            return game, game.start()

        game, lines = new_game()
        saved = db.load_autosave(player)
        if saved:
            try:
                lines = game.resume(State.from_json(saved))
            except Exception:
                db.clear_autosave(player)
        await ws.send_json({"type": "output", "lines": lines, "status": game.status()})

        try:
            while True:
                msg = await ws.receive_json()
                kind = msg.get("type") if isinstance(msg, dict) else None
                if kind == "new_game":
                    db.clear_autosave(player)
                    game, lines = new_game()
                elif kind == "settings" and interpreter is not None:
                    interpreter.enabled = bool(msg.get("assist", True))
                    await ws.send_json({"type": "status", "status": game.status()})
                    continue
                elif kind == "command":
                    text = str(msg.get("text", ""))[:MAX_COMMAND]
                    # The AI assist may call the network, so keep the event loop free.
                    lines = await asyncio.to_thread(game.handle, text)
                    if game.quit_requested:
                        game.quit_requested = False
                        lines += ["", "(Close the tab whenever you like. Your game is saved.)"]
                else:
                    continue
                db.autosave(player, game.state.to_json())
                await ws.send_json({
                    "type": "output",
                    "lines": lines,
                    "status": game.status(),
                    "error": kind == "command" and not game.last_ok,
                })
        except WebSocketDisconnect:
            pass

    return app


def main() -> None:
    import argparse

    import uvicorn

    ap = argparse.ArgumentParser(prog="lanternfall-web", description="Run the Lanternfall web server.")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8000)
    ap.add_argument("--db", default=None, help="SQLite file (default ~/.lanternfall/lanternfall.db)")
    args = ap.parse_args()
    print(f"Lanternfall is running at http://{args.host}:{args.port}")
    uvicorn.run(create_app(args.db), host=args.host, port=args.port, log_level="warning")
